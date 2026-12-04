"""JSON API и раздача собранного фронтенда."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .analysis import DEFAULT_BASE, SERVICE_RETRY_DELAYS, Analyzer, normalize_base
from .compare import compare
from .demo import DEMO_RELEASE, DEMO_RELEASES, DemoJira, DemoTracker
from .jira import ENV_TOKEN, ENV_URL, JiraClient, JiraError, JiraUnauthorized, read_env
from .jira import normalize_base as normalize_jira_base
from .journal import Journal
from .parsing import KEY, ParseError, load_release
from .sbertrack import SberTrackClient, TrackerError, Unauthorized, check_ca_file
from .store import Store
from .summaries import Summarizer, digest

WEB_DIST = Path(__file__).resolve().parent.parent.parent / "web" / "dist"


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


@dataclass
class Config:
    home: Path
    origin: str | None = None
    tenant: str = "default"
    ca_file: str | None = None
    web_dist: Path | None = WEB_DIST
    tracker_transport: httpx.BaseTransport | None = None
    gigacode_transport: httpx.BaseTransport | None = None
    jira_transport: httpx.BaseTransport | None = None
    gigacode_retry_delays: tuple[float, ...] = SERVICE_RETRY_DELAYS


@dataclass
class State:
    config: Config
    store: Store
    journal: Journal
    analyzer: Analyzer
    summarizer: Summarizer
    tracker: SberTrackClient | DemoTracker | None = None
    gigacode_token: str | None = None
    jira_token: str | None = None
    ca_error: str | None = None
    lock: Lock = field(default_factory=Lock)
    jira_lock: Lock = field(default_factory=Lock)

    @property
    def demo(self) -> bool:
        return isinstance(self.tracker, DemoTracker)

    def scope(self) -> tuple[str, str]:
        return self.tracker.origin, self.tracker.tenant


class TrackerIn(BaseModel):
    origin: str = Field(max_length=300)
    tenant: str = Field(default="default", max_length=100)
    caFile: str | None = Field(default=None, max_length=1000)


class CookieIn(BaseModel):
    cookie: str = Field(max_length=20_000)


class LoadIn(BaseModel):
    release: str = Field(max_length=80)
    refresh: bool = False


class PromptIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=20_000)
    original: str | None = None


class GigaCodeIn(BaseModel):
    base: str = Field(max_length=300)
    token: str | None = Field(default=None, max_length=4000)
    clearToken: bool = False


class JiraIn(BaseModel):
    base: str = Field(default="", max_length=300)
    caFile: str | None = Field(default=None, max_length=1000)
    releaseJql: str = Field(default="", max_length=1000)
    token: str | None = Field(default=None, max_length=4000)
    clearToken: bool = False


class SummariesIn(BaseModel):
    snapshotId: int
    keys: list[str] | None = None
    force: bool = False


class SystemIn(BaseModel):
    name: str = Field(max_length=120)


class RunIn(BaseModel):
    snapshotId: int
    prompt: str
    keys: list[str] | None = None


def seed_demo(state: State) -> None:
    origin, tenant = state.scope()
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    for release in reversed(DEMO_RELEASES):  # DEMO-42 последним — он первый в списке
        if state.store.latest_snapshot_id(origin, tenant, release):
            continue
        for variant, stamp in ((0, week_ago), (1, None)):
            state.tracker.variant = variant
            tasks, stats = load_release(state.tracker.post, release)
            state.store.add_snapshot(origin, tenant, release, tasks, stats, stamp)
    if not state.store.get_setting("systems"):
        state.store.set_setting("systems", {"UVZ": "Платёжный шлюз", "KALITA": "Кассовое обслуживание"})


def create_app(config: Config) -> FastAPI:
    journal = Journal()
    store = Store(config.home / "truetrack.sqlite3")
    analyzer = Analyzer(store, journal, config.gigacode_transport, config.gigacode_retry_delays)
    state = State(config, store, journal, analyzer, Summarizer(store, journal, analyzer))

    def use_demo() -> None:
        state.tracker = DemoTracker(journal)
        seed_demo(state)

    def use_tracker(origin: str, tenant: str, ca_file: str | None) -> None:
        state.tracker = SberTrackClient(origin, tenant, journal=journal, ca_file=ca_file,
                                        transport=config.tracker_transport)
        state.ca_error = None

    def start_tracker(origin: str, tenant: str, ca_file: str | None) -> None:
        """При запуске битый путь к CA не мешает открыть интерфейс: ошибка видна в настройках."""
        ca_error = None
        if ca_file:
            try:
                ca_file = check_ca_file(ca_file)
            except ValueError as error:
                ca_file, ca_error = None, str(error)
                journal.add("Приложение", f"Сертификат не подключён: {error}", failed=True)
        use_tracker(origin, tenant, ca_file)
        state.ca_error = ca_error

    journal.add("Приложение", "TrueTrack запущен")
    saved = store.get_setting("tracker")
    saved_ca = (saved or {}).get("caFile")
    if config.origin:
        start_tracker(config.origin, config.tenant, config.ca_file or saved_ca)
    elif saved:
        start_tracker(saved["origin"], saved["tenant"], config.ca_file or saved_ca)
    else:
        use_demo()
    journal.add("Приложение", "Деморежим" if state.demo else f"Подключение: {state.tracker.origin}")

    app = FastAPI(title="TrueTrack", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Собственный заголовок нельзя отправить с чужого сайта без CORS — это защита от CSRF.
        if request.method not in {"GET", "HEAD"} and request.headers.get("x-truetrack") != "1":
            return JSONResponse({"error": {"message": "Запрос отклонён."}}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError):
        return JSONResponse({"error": {"message": error.message}}, status_code=error.status)

    def status() -> dict:
        tracker = state.tracker
        return {
            "mode": "demo" if state.demo else "live",
            "tracker": {"origin": tracker.origin, "tenant": tracker.tenant, "hasCookie": bool(tracker.cookie),
                        "caFile": getattr(tracker, "ca_file", None), "caError": state.ca_error},
            "demoRelease": DEMO_RELEASE if state.demo else None,
            "gigacode": {"base": store.get_setting("gigacode_base", DEFAULT_BASE), "hasToken": bool(state.gigacode_token)},
            "jira": jira_status(),
        }

    # --- Jira --------------------------------------------------------------------
    def jira_settings() -> dict:
        return {"base": None, "caFile": None, "releaseJql": "", **(store.get_setting("jira") or {})}

    def jira_status() -> dict:
        settings, env = jira_settings(), read_env(config.home)
        token_source = "memory" if state.jira_token else "env" if env.get(ENV_TOKEN) else None
        base = settings["base"] or env.get(ENV_URL) or None
        return {"base": base, "baseFromEnv": bool(base and not settings["base"]), "caFile": settings["caFile"],
                "releaseJql": settings["releaseJql"], "hasToken": bool(token_source), "tokenSource": token_source,
                "demo": state.demo and not base}

    def jira_base() -> str | None:
        """Адрес, к которому привязан кэш: настроенная Jira или демо."""
        info = jira_status()
        if info["demo"]:
            return DemoJira.base
        try:
            return normalize_jira_base(info["base"]) if info["base"] else None
        except ValueError:
            return None

    def jira_client() -> JiraClient | DemoJira:
        info = jira_status()
        if info["demo"]:
            return DemoJira(journal)
        if not info["base"]:
            raise ApiError(400, "Jira не настроена: укажи адрес в настройках.")
        token = state.jira_token or read_env(config.home).get(ENV_TOKEN)
        if not token:
            raise ApiError(400, f"Нет токена Jira: задай {ENV_TOKEN} в {config.home / '.env'} или введи токен в настройках.")
        ca_file = info["caFile"] or getattr(state.tracker, "ca_file", None)
        try:
            return JiraClient(info["base"], token, journal=journal, ca_file=ca_file, transport=config.jira_transport)
        except (ValueError, OSError) as error:
            raise ApiError(400, str(error)) from None

    def jira_call(fn):
        client = jira_client()
        try:
            return fn(client)
        except JiraUnauthorized as error:
            if state.jira_token:
                state.jira_token = None
                journal.add("Приложение", "Токен Jira удалён из памяти после 401", failed=True)
            raise ApiError(401, str(error)) from None
        except JiraError as error:
            journal.add("Приложение", str(error), failed=True)
            raise ApiError(502, str(error)) from None
        finally:
            client.close()

    def jira_view(data: dict) -> dict:
        base = jira_base()
        keys = sorted({k for t in data["tasks"] for k in t["jiraKeys"]})
        if base is None:
            return {"enabled": False, "demo": False, "base": None, "keys": keys, "issues": {}, "release": None}
        release = store.jira_release(base, data["release"])
        wanted = keys + [k for k in (release or {}).get("keys", []) if k not in keys]
        return {"enabled": True, "demo": base == DemoJira.base, "base": base, "keys": keys,
                "issues": store.jira_issues(base, wanted), "release": release}

    @app.get("/api/status")
    def get_status():
        return status()

    @app.put("/api/tracker")
    def put_tracker(body: TrackerIn):
        with state.lock:
            ca_file = (body.caFile or "").strip() or None
            try:
                use_tracker(body.origin, body.tenant, ca_file)
            except ValueError as error:
                raise ApiError(400, str(error)) from None
            tracker = state.tracker
            store.set_setting("tracker", {"origin": tracker.origin, "tenant": tracker.tenant, "caFile": tracker.ca_file})
            journal.add("Приложение", f"Подключение: {tracker.origin} · tenant {tracker.tenant}"
                        + (f" · CA {tracker.ca_file}" if tracker.ca_file else ""))
        return status()

    @app.delete("/api/tracker")
    def delete_tracker():
        with state.lock:
            store.set_setting("tracker", None)
            use_demo()
            journal.add("Приложение", "Включён деморежим")
        return status()

    @app.put("/api/tracker/cookie")
    def put_cookie(body: CookieIn):
        if state.demo:
            raise ApiError(400, "В деморежиме Cookie не нужен.")
        try:
            state.tracker.set_cookie(body.cookie)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        journal.add("Приложение", "Cookie обновлён")
        return status()

    @app.delete("/api/tracker/cookie")
    def delete_cookie():
        if not state.demo:
            state.tracker.cookie = None
            journal.add("Приложение", "Cookie удалён из памяти")
        return status()

    @app.get("/api/releases")
    def releases():
        return store.releases(*state.scope())

    @app.post("/api/releases/load")
    def load(body: LoadIn):
        release = body.release.strip().upper()
        if not KEY.fullmatch(release):
            raise ApiError(400, "Введи ключ релиза в формате PROJECT-123.")
        with state.lock:
            origin, tenant = state.scope()
            if not body.refresh and (latest := store.latest_snapshot_id(origin, tenant, release)):
                journal.add("Приложение", f"{release}: открыт сохранённый снимок #{latest}")
                return {"snapshotId": latest, "cached": True}
            if state.demo:
                count = len(next((r["snapshots"] for r in store.releases(origin, tenant) if r["release"] == release), []))
                state.tracker.variant = min(count, 2)
            journal.add("Приложение", f"{release}: загрузка из СберТрека")
            try:
                tasks, stats = load_release(state.tracker.post, release)
            except Unauthorized as error:
                state.tracker.cookie = None
                journal.add("Приложение", str(error), failed=True)
                raise ApiError(401, str(error)) from None
            except (TrackerError, ParseError) as error:
                journal.add("Приложение", str(error), failed=True)
                raise ApiError(502, str(error)) from None
            snapshot_id = store.add_snapshot(origin, tenant, release, tasks, stats)
            journal.add("Приложение", f"{release}: снимок #{snapshot_id}, задач {len(tasks)}")
        return {"snapshotId": snapshot_id, "cached": False}

    @app.delete("/api/releases/{release}")
    def delete_release(release: str):
        store.delete_release(*state.scope(), release.upper())
        return {"ok": True}

    def get_snapshot(snapshot_id: int) -> dict:
        snapshot = store.snapshot(snapshot_id, *state.scope())
        if snapshot is None:
            raise ApiError(404, "Снимок не найден для текущего подключения.")
        return snapshot

    @app.get("/api/snapshots/{snapshot_id}")
    def snapshot(snapshot_id: int):
        data = get_snapshot(snapshot_id)
        for task in data["tasks"]:
            task["url"] = state.tracker.unit_url(task["key"])
        return data

    @app.get("/api/compare")
    def compare_snapshots(base: int, target: int):
        old, new = get_snapshot(base), get_snapshot(target)
        if old["release"] != new["release"]:
            raise ApiError(400, "Сравнивать можно только снимки одного релиза.")
        return {"base": {k: old[k] for k in ("id", "fetchedAt")}, "target": {k: new[k] for k in ("id", "fetchedAt")},
                **compare(old["tasks"], new["tasks"])}

    @app.get("/api/prompts")
    def prompts():
        return store.prompts()

    @app.put("/api/prompts")
    def save_prompt(body: PromptIn):
        name, text = body.name.strip(), body.body.strip()
        if not name or not text:
            raise ApiError(400, "Введи название и текст промпта.")
        if body.original != name and store.prompt_exists(name):
            raise ApiError(409, "Промпт с таким названием уже есть.")
        store.save_prompt(name, text, body.original)
        return store.prompts()

    @app.delete("/api/prompts/{name}")
    def delete_prompt(name: str):
        store.delete_prompt(name)
        return store.prompts()

    @app.put("/api/gigacode")
    def put_gigacode(body: GigaCodeIn):
        try:
            store.set_setting("gigacode_base", normalize_base(body.base))
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        if body.clearToken:
            state.gigacode_token = None
        elif body.token and body.token.strip():
            state.gigacode_token = body.token.strip()
        return status()

    @app.put("/api/jira")
    def put_jira(body: JiraIn):
        base = body.base.strip()
        try:
            base = normalize_jira_base(base) if base else None
            ca_file = check_ca_file(body.caFile) if (body.caFile or "").strip() else None
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        jql = body.releaseJql.strip()
        if jql and "{release}" not in jql:
            raise ApiError(400, "В JQL нужен шаблон {release} — на его место подставится ключ релиза.")
        store.set_setting("jira", {"base": base, "caFile": ca_file, "releaseJql": jql})
        if body.clearToken:
            state.jira_token = None
        elif body.token and body.token.strip():
            state.jira_token = body.token.strip()
        journal.add("Приложение", f"Jira: {base or 'адрес не задан'}" + (" · JQL релиза задан" if jql else ""))
        return status()

    @app.post("/api/jira/check")
    def check_jira():
        user = jira_call(lambda client: client.myself())
        return {"user": user["displayName"], "base": jira_base()}

    @app.get("/api/snapshots/{snapshot_id}/jira")
    def snapshot_jira(snapshot_id: int):
        return jira_view(get_snapshot(snapshot_id))

    @app.post("/api/snapshots/{snapshot_id}/jira")
    def refresh_jira(snapshot_id: int):
        """Карточки Jira по ключам из br_jira и, если задан JQL, все задачи Jira по релизу."""
        data = get_snapshot(snapshot_id)
        keys = sorted({k for t in data["tasks"] for k in t["jiraKeys"]})
        template = jira_settings()["releaseJql"]
        if not keys and not template:
            raise ApiError(400, "В задачах релиза нет ссылок на Jira, а JQL релиза не задан в настройках.")
        if not state.jira_lock.acquire(blocking=False):
            raise ApiError(409, "Jira уже обновляется.")
        try:
            def fetch(client):
                linked = client.issues(keys) if keys else {}
                found = client.search(template.replace("{release}", data["release"])) if template else None
                return client.base, linked, found
            base, linked, found = jira_call(fetch)
            store.save_jira_issues(base, list(linked.values()) + (found or []))
            if found is not None:
                store.save_jira_release(base, data["release"], template.replace("{release}", data["release"]), [i["key"] for i in found])
            journal.add("Приложение", f"{data['release']}: из Jira {sum(not i['missing'] for i in linked.values())} из {len(keys)} связанных"
                        + (f", по JQL {len(found)}" if found is not None else ""))
        finally:
            state.jira_lock.release()
        return jira_view(data)

    def get_run(run_id: int) -> dict:
        # Флаг читаем раньше базы: анализатор пишет итог до снятия флага, поэтому неактивный запуск
        # никогда не покажется в состоянии «Идёт».
        active = state.analyzer.is_running(run_id)
        found = store.runs(*state.scope(), run_id=run_id)
        if not found:
            raise ApiError(404, "Запуск не найден.")
        return {**found[0], "active": active}

    def launch(run_id: int, tasks: list[dict], prompt_body: str) -> None:
        base = store.get_setting("gigacode_base", DEFAULT_BASE)
        if not state.analyzer.start(run_id, tasks, base, state.gigacode_token, prompt_body):
            raise ApiError(409, "Этот запуск уже идёт.")

    @app.post("/api/runs")
    def start_run(body: RunIn):
        snapshot = get_snapshot(body.snapshotId)
        prompt = next((p for p in store.prompts() if p["name"] == body.prompt), None)
        if prompt is None:
            raise ApiError(400, "Выбери промпт.")
        tasks = [t for t in snapshot["tasks"] if not t["missing"] and (body.keys is None or t["key"] in body.keys)]
        if not tasks:
            raise ApiError(400, "Нет карточек для анализа.")
        run_id = store.create_run(snapshot["id"], prompt["name"], prompt["body"], [t["key"] for t in tasks])
        launch(run_id, tasks, prompt["body"])
        return {"runId": run_id}

    @app.post("/api/runs/{run_id}/resume")
    def resume_run(run_id: int):
        """Досылает только карточки без успешного ответа: неразобранные и с ошибкой."""
        run = get_run(run_id)
        if run["active"]:
            raise ApiError(409, "Этот запуск уже идёт.")
        snapshot = get_snapshot(run["snapshotId"])
        keys, prompt_body, done = store.run_plan(run_id)
        if prompt_body is None:  # запуск из прошлой версии: промпт берём по имени
            prompt_body = next((p["body"] for p in store.prompts() if p["name"] == run["prompt"]), None)
            if prompt_body is None:
                raise ApiError(400, f"Промпт «{run['prompt']}» удалён — продолжить нельзя. Запусти анализ заново.")
        wanted = set(keys) if keys is not None else None
        tasks = [t for t in snapshot["tasks"]
                 if not t["missing"] and t["key"] not in done and (wanted is None or t["key"] in wanted)]
        if not tasks:
            store.set_run_state(run_id, "done")
            raise ApiError(400, "Все карточки этого запуска уже разобраны.")
        journal.add("GigaCode", f"Анализ #{run_id}: продолжение, осталось {len(tasks)}")
        launch(run_id, tasks, prompt_body)
        return get_run(run_id)

    @app.post("/api/runs/{run_id}/stop")
    def stop_run(run_id: int):
        get_run(run_id)
        if not state.analyzer.stop(run_id):
            raise ApiError(409, "Запуск сейчас не идёт.")
        return {"ok": True}

    @app.get("/api/runs")
    def runs():
        return store.runs(*state.scope())

    @app.get("/api/runs/{run_id}")
    def run(run_id: int):
        found = get_run(run_id)
        snapshot = get_snapshot(found["snapshotId"])
        titles = {t["key"]: t["title"] for t in snapshot["tasks"]}
        keys, _, _ = store.run_plan(run_id)
        order = {k: i for i, k in enumerate(keys or [])}
        answers = sorted(store.answers(run_id), key=lambda a: order.get(a["key"], len(order)))
        return {**found, "answers": [{**a, "title": titles.get(a["key"], "")} for a in answers]}

    # --- избранное, названия систем, саммари историй и оценки по задачам ------------
    @app.get("/api/favorites")
    def favorites():
        return store.favorites(*state.scope())

    @app.put("/api/favorites/{key}")
    def add_favorite(key: str):
        if not KEY.fullmatch(key):
            raise ApiError(400, "Неверный ключ задачи.")
        store.set_favorite(*state.scope(), key, True)
        return store.favorites(*state.scope())

    @app.delete("/api/favorites/{key}")
    def remove_favorite(key: str):
        store.set_favorite(*state.scope(), key, False)
        return store.favorites(*state.scope())

    @app.get("/api/systems")
    def systems():
        return store.get_setting("systems", {})

    @app.put("/api/systems/{code}")
    def put_system(code: str, body: SystemIn):
        code = code.strip().upper()
        if not code or len(code) > 40:
            raise ApiError(400, "Неверный код системы.")
        names = store.get_setting("systems", {})
        if body.name.strip():
            names[code] = body.name.strip()
        else:
            names.pop(code, None)
        store.set_setting("systems", names)
        return names

    @app.get("/api/snapshots/{snapshot_id}/insights")
    def insights(snapshot_id: int):
        data = get_snapshot(snapshot_id)
        origin, tenant = state.scope()
        job = state.summarizer.status(origin, tenant, data["release"])  # до чтения базы — см. get_run
        stories = {t["key"]: digest(t) for t in data["tasks"] if t["category"] == "story" and not t["missing"]}
        summaries = {k: {**v, "current": v["digest"] == stories[k]}
                     for k, v in store.summaries(origin, tenant, list(stories)).items()}
        return {"analysis": store.latest_analysis(origin, tenant, data["release"]), "summaries": summaries,
                "stories": len(stories), "job": job}

    @app.post("/api/summaries")
    def start_summaries(body: SummariesIn):
        """Только истории. Без force — те, у которых нет актуального саммари; с force — заново указанные."""
        data = get_snapshot(body.snapshotId)
        origin, tenant = state.scope()
        stories = [t for t in data["tasks"] if t["category"] == "story" and not t["missing"]
                   and (body.keys is None or t["key"] in body.keys)]
        if not body.force:
            known = store.summaries(origin, tenant, [t["key"] for t in stories])
            stories = [t for t in stories if known.get(t["key"], {}).get("digest") != digest(t)]
        if not stories:
            raise ApiError(400, "Саммари по всем историям уже собраны." if body.keys is None else "Это не история.")
        base = store.get_setting("gigacode_base", DEFAULT_BASE)
        if not state.summarizer.start(origin, tenant, data["release"], stories, base, state.gigacode_token):
            raise ApiError(409, "Саммари уже собираются — дождись окончания или останови.")
        return state.summarizer.status(origin, tenant)

    @app.post("/api/summaries/stop")
    def stop_summaries():
        if not state.summarizer.stop():
            raise ApiError(409, "Саммари сейчас не собираются.")
        return {"ok": True}

    @app.get("/api/journal")
    def journal_events(after: int = 0):
        return journal.since(after)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
    def not_found(rest: str):
        raise ApiError(404, "Неизвестный адрес API.")

    dist = config.web_dist
    if dist and (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
