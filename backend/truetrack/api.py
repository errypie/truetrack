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
from .auth_mtls import AuthConfig, AuthError, Requester, authenticate, load_auth_config
from .compare import compare
from .demo import DEMO_RELEASE, DEMO_RELEASES, DemoJira, DemoTracker
from .jira import (SEARCH_RESULTS, JiraClient, JiraError, JiraServer, JiraUnauthorized, issue_to_task, load_servers,
                   parse_query)
from .journal import Journal
from .parsing import KEY, ParseError, load_release
from .sbertrack import SberTrackClient, SessionExpired, TrackerError, Unauthorized, check_ca_file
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
    auth_requester: Requester | None = None
    auth_app_transport: httpx.BaseTransport | None = None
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
    ca_error: str | None = None
    lock: Lock = field(default_factory=Lock)
    jira_lock: Lock = field(default_factory=Lock)
    auth_lock: Lock = field(default_factory=Lock)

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


class AuthIn(BaseModel):
    keycloakOnly: bool | None = None


class LoadIn(BaseModel):
    release: str = Field(max_length=80)
    refresh: bool = False
    # sbertrack · jira (все серверы) · jira:<название сервера>; без него «Обновить» берёт источник последнего снимка
    source: str | None = Field(default=None, max_length=200)


class PromptIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=20_000)
    original: str | None = None


class GigaCodeIn(BaseModel):
    base: str = Field(max_length=300)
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

    def auth_config() -> AuthConfig:
        return load_auth_config(config.home, fallback_ca=getattr(state.tracker, "ca_file", None))

    def perform_auth(*, keycloak_only: bool | None = None) -> None:
        if state.demo:
            raise ApiError(400, "В деморежиме авторизация СберТрека не нужна.")
        cfg = auth_config()
        if not cfg.configured:
            raise ApiError(400, f"mTLS-авторизация не настроена: добавь TRUETRACK_AUTH_* в {config.home / '.env'}.")
        if cfg.error:
            raise ApiError(400, cfg.error)
        if not state.auth_lock.acquire(blocking=False):
            raise ApiError(409, "Вход через TPM (mTLS) уже выполняется.")
        try:
            result = authenticate(
                cfg,
                keycloak_only=keycloak_only,
                tracker_origin=state.tracker.origin,
                journal=journal,
                requester=config.auth_requester,
                app_transport=config.auth_app_transport,
            )
            state.tracker.set_cookie(result.cookie_header, source=result.source, updated_at=result.updated_at)
        except AuthError as error:
            raise ApiError(502, str(error)) from None
        finally:
            state.auth_lock.release()

    def status() -> dict:
        tracker = state.tracker
        return {
            "mode": "demo" if state.demo else "live",
            "tracker": {
                "origin": tracker.origin,
                "tenant": tracker.tenant,
                "hasCookie": bool(tracker.cookie),
                "cookieSource": getattr(tracker, "cookie_source", None),
                "cookieNames": getattr(tracker, "cookie_names", []),
                "cookieUpdatedAt": getattr(tracker, "cookie_updated_at", None),
                "caFile": getattr(tracker, "ca_file", None),
                "caError": state.ca_error,
            },
            "auth": auth_config().info(config.home / ".env"),
            "demoRelease": DEMO_RELEASE if state.demo else None,
            "gigacode": {"base": store.get_setting("gigacode_base", DEFAULT_BASE), "hasToken": bool(state.gigacode_token)},
            "jira": jira_status(),
        }

    # --- Jira: серверы только из конфига (<home>/.env и переменные окружения) -----------
    def jira_servers() -> list[JiraServer]:
        servers = load_servers(config.home, check_ca_file)
        if not servers and state.demo:
            return [JiraServer(id="demo", name="Jira (демо)", base=DemoJira.base, token="demo", release_jql='fixVersion = "{release}"')]
        return servers

    def jira_status() -> dict:
        servers = jira_servers()
        return {"servers": [s.info() for s in servers], "demo": any(s.id == "demo" for s in servers),
                "envFile": str(config.home / ".env")}

    def jira_client(server: JiraServer) -> JiraClient | DemoJira:
        if server.id == "demo":
            return DemoJira(journal)
        return JiraClient(server.base, server.token, journal=journal,
                          ca_file=server.ca_file or getattr(state.tracker, "ca_file", None), transport=config.jira_transport)

    def jira_error(server: JiraServer, error: JiraError) -> str:
        message = f"{server.name}: {error}"
        journal.add("Приложение", message, failed=True)
        return message

    def route(servers: list[JiraServer], keys: list[str]) -> list[tuple[JiraServer, list[str]]]:
        """Ключ идёт на сервер, где указан его проект; ключи без своего сервера — на первый, ненайденные — дальше по списку."""
        plan = {s.id: [k for k in keys if s.serves(k)] for s in servers}
        claimed = {k for ks in plan.values() for k in ks}
        free = [k for k in keys if k not in claimed]
        return [(s, plan[s.id]) for s in servers], free

    def jira_view(data: dict, errors: list[str] | None = None) -> dict:
        servers = [s for s in jira_servers() if not s.error]
        keys = sorted({k for t in data["tasks"] for k in t["jiraKeys"]})
        base = {"servers": [s.info() for s in jira_servers()], "keys": keys, "errors": errors or []}
        if not servers:
            return {**base, "enabled": False, "demo": False, "issues": {}, "release": None}
        releases = [(s, r) for s in servers if (r := store.jira_release(s.base, data["release"]))]
        wanted = keys + [k for _, r in releases for k in r["keys"] if k not in keys]
        issues: dict[str, dict] = {}
        for server in servers:  # найденная карточка важнее «нет такого ключа» с другого сервера
            for key, issue in store.jira_issues(server.base, wanted).items():
                issue = {**issue, "server": server.name}
                if key not in issues or (issues[key]["missing"] and not issue["missing"]):
                    issues[key] = issue
        release = None
        if releases:
            release = {"jql": "; ".join(f"{s.name}: {r['jql']}" if len(servers) > 1 else r["jql"] for s, r in releases),
                       "keys": list(dict.fromkeys(k for _, r in releases for k in r["keys"])),
                       "fetchedAt": max(r["fetchedAt"] for _, r in releases)}
        return {**base, "enabled": True, "demo": servers[0].id == "demo", "issues": issues, "release": release}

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
            state.tracker.set_cookie(body.cookie, source="manual")
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        journal.add("Приложение", "Cookie обновлён вручную")
        return status()

    @app.delete("/api/tracker/cookie")
    def delete_cookie():
        if not state.demo:
            state.tracker.clear_cookie()
            journal.add("Приложение", "Cookie удалён из памяти")
        return status()

    @app.post("/api/tracker/auth")
    def auth_tracker(body: AuthIn | None = None):
        perform_auth(keycloak_only=body.keycloakOnly if body else None)
        return status()

    @app.get("/api/releases")
    def releases():
        return store.releases(*state.scope())

    @app.post("/api/releases/load")
    def load(body: LoadIn):
        release = body.release.strip().upper()
        if not KEY.fullmatch(release):
            raise ApiError(400, "Введи ключ релиза в формате PROJECT-123.")
        source = (body.source or "sbertrack").strip()
        if source.startswith("jira"):
            return load_from_jira(release, body.refresh, source.partition(":")[2])
        with state.lock:
            origin, tenant = state.scope()
            if not body.refresh and (latest := store.latest_snapshot_id(origin, tenant, release)):
                journal.add("Приложение", f"{release}: открыт сохранённый снимок #{latest}")
                return {"snapshotId": latest, "cached": True}
            if state.demo:
                count = len(next((r["snapshots"] for r in store.releases(origin, tenant) if r["release"] == release and r["source"] == "sbertrack"), []))
                state.tracker.variant = min(count, 2)
            cfg = None if state.demo else auth_config()
            can_auto = bool(cfg and cfg.ready and cfg.auto)
            if not state.demo and not state.tracker.cookie and can_auto:
                journal.add("Приложение", f"{release}: Cookie отсутствует — вхожу через TPM (mTLS)")
                perform_auth()
            journal.add("Приложение", f"{release}: загрузка из СберТрека")
            retried = False
            while True:
                try:
                    tasks, stats = load_release(state.tracker.post, release)
                    break
                except (Unauthorized, SessionExpired) as error:
                    if not state.demo:
                        state.tracker.clear_cookie()
                    if not retried and can_auto:
                        retried = True
                        journal.add("Приложение", f"{release}: сессия истекла — обновляю Cookie через TPM (mTLS)")
                        perform_auth()
                        continue
                    journal.add("Приложение", str(error), failed=True)
                    raise ApiError(401 if isinstance(error, Unauthorized) else 502, str(error)) from None
                except (TrackerError, ParseError) as error:
                    journal.add("Приложение", str(error), failed=True)
                    raise ApiError(502, str(error)) from None
            snapshot_id = store.add_snapshot(origin, tenant, release, tasks, stats)
            journal.add("Приложение", f"{release}: снимок #{snapshot_id}, задач {len(tasks)}")
        return {"snapshotId": snapshot_id, "cached": False}

    def load_from_jira(release: str, refresh: bool, only: str) -> dict:
        """Релиз из Jira: карточка с ключом релиза и задачи, связанные с ней (Issue Links и подзадачи)."""
        origin, tenant = state.scope()
        if not refresh and (latest := store.latest_snapshot_id(origin, tenant, release, "jira")):
            journal.add("Приложение", f"{release}: открыт сохранённый снимок из Jira #{latest}")
            return {"snapshotId": latest, "cached": True, "source": "jira"}
        servers = [s for s in jira_servers() if not s.error and (not only or s.name == only)]
        if not servers:
            raise ApiError(400, f"Сервер Jira «{only}» не настроен или с ошибкой в конфиге." if only
                           else "Jira не настроена — серверы задаются в конфиге, шаблон в настройках.")
        if not state.jira_lock.acquire(blocking=False):
            raise ApiError(409, "Jira уже обновляется — подожди пару секунд.")
        tasks: dict[str, dict] = {}
        found_on, errors, links = [], [], 0
        try:
            for server in servers:
                client = jira_client(server)
                try:
                    found = client.release(release)
                    if found is None:
                        continue
                    _, keys = found
                    found_on.append(server.name)
                    links += len(keys)
                    issues = client.issues(keys) if keys else {}
                    store.save_jira_issues(server.base, [i for i in issues.values() if not i["missing"]])
                    for key, issue in issues.items():
                        if key not in tasks or tasks[key]["missing"]:
                            tasks[key] = issue_to_task({**issue, "server": server.name}, server.name)
                except JiraError as error:
                    errors.append(jira_error(server, error))
                finally:
                    client.close()
        finally:
            state.jira_lock.release()
        where = f"«{only}»" if only else ("Jira" if len(servers) == 1 else "ни одной Jira")
        if not found_on:
            raise ApiError(502 if errors else 404, "; ".join(errors) if errors else f"Задача релиза {release} не найдена в {where}.")
        rows = sorted(tasks.values(), key=lambda t: t["key"])
        stats = {"links": links, "deleted": 0, "unique": len(rows), "missing": sum(t["missing"] for t in rows),
                 "jiraServer": only, "foundOn": found_on, "errors": errors}
        snapshot_id = store.add_snapshot(origin, tenant, release, rows, stats, source="jira")
        journal.add("Приложение", f"{release}: снимок из Jira #{snapshot_id} ({', '.join(found_on)}), задач {len(rows)}")
        return {"snapshotId": snapshot_id, "cached": False, "source": "jira"}

    @app.delete("/api/releases/{release}")
    def delete_release(release: str, source: str = "sbertrack"):
        store.delete_release(*state.scope(), release.upper(), source)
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
            if task.get("source") != "jira":
                task["url"] = state.tracker.unit_url(task["key"])
        return data

    @app.get("/api/compare")
    def compare_snapshots(base: int, target: int):
        old, new = get_snapshot(base), get_snapshot(target)
        if old["release"] != new["release"] or old["source"] != new["source"]:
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

    @app.post("/api/jira/check")
    def check_jira():
        result = []
        for server in jira_servers():
            item = {"id": server.id, "name": server.name, "base": server.base, "ok": False, "user": None, "error": server.error}
            if not server.error:
                client = jira_client(server)
                try:
                    item.update(ok=True, user=client.myself()["displayName"])
                except JiraError as error:
                    item["error"] = str(error)
                finally:
                    client.close()
            result.append(item)
        if not result:
            raise ApiError(400, f"Jira не настроена: добавь TRUETRACK_JIRA_URL и TRUETRACK_JIRA_TOKEN в {config.home / '.env'}.")
        return result

    @app.get("/api/jira/search")
    def search_jira(q: str, server: str = ""):
        """Живой поиск в Jira: по тексту (text ~) или по ключам, на всех серверах или на одном (по названию)."""
        try:
            keys, jql = parse_query(q[:300])
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        servers = [s for s in jira_servers() if not s.error and (not server or s.name == server)]
        if not servers:
            raise ApiError(400, "Нет доступных серверов Jira — проверь конфиг в настройках.")
        results = []
        for s in servers:
            item = {"server": s.name, "issues": [], "error": None}
            client = jira_client(s)
            try:
                found = ([i for i in client.issues(keys).values() if not i["missing"]] if keys
                         else client.search(jql, SEARCH_RESULTS))
                store.save_jira_issues(s.base, found)
                item["issues"] = [{**i, "server": s.name} for i in found]
            except JiraError as error:
                item["error"] = jira_error(s, error)
            finally:
                client.close()
            results.append(item)
        keys_found = {i["key"] for r in results for i in r["issues"]}
        links = {k: v for k, v in store.jira_links(*state.scope()).items() if k in keys_found}
        return {"query": jql or " ".join(keys), "results": results, "links": links}

    @app.get("/api/snapshots/{snapshot_id}/jira")
    def snapshot_jira(snapshot_id: int):
        return jira_view(get_snapshot(snapshot_id))

    @app.post("/api/snapshots/{snapshot_id}/jira")
    def refresh_jira(snapshot_id: int):
        """Карточки по ключам из br_jira со всех серверов и задачи по JQL релиза там, где он задан."""
        data = get_snapshot(snapshot_id)
        keys = sorted({k for t in data["tasks"] for k in t["jiraKeys"]})
        servers = [s for s in jira_servers() if not s.error]
        if not servers:
            problems = "; ".join(f"{s.name}: {s.error}" for s in jira_servers())
            raise ApiError(400, problems or f"Jira не настроена: добавь TRUETRACK_JIRA_URL и TRUETRACK_JIRA_TOKEN в {config.home / '.env'}.")
        if not keys and not any(s.release_jql for s in servers):
            raise ApiError(400, "В задачах релиза нет ссылок на Jira, а JQL релиза не задан ни для одного сервера.")
        if not state.jira_lock.acquire(blocking=False):
            raise ApiError(409, "Jira уже обновляется.")
        errors: list[str] = []
        unauthorized = False
        try:
            plan, pending = route(servers, keys)
            found: set[str] = set()
            for server, own in plan:
                client = jira_client(server)
                try:
                    # свои проекты + ещё не найденные ключи без явного сервера
                    asked = own + [k for k in pending if k not in found]
                    linked = client.issues(asked) if asked else {}
                    hits = [i for k, i in linked.items() if not i["missing"]]
                    found |= {i["key"] for i in hits}
                    # «нет такого ключа» храним только для своих проектов или с последнего сервера
                    last = server is plan[-1][0]
                    store.save_jira_issues(server.base, hits + [i for k, i in linked.items() if i["missing"] and (k in own or last)])
                    if server.release_jql:
                        jql = server.release_jql.replace("{release}", data["release"])
                        by_jql = client.search(jql)
                        store.save_jira_issues(server.base, by_jql)
                        store.save_jira_release(server.base, data["release"], jql, [i["key"] for i in by_jql])
                except JiraUnauthorized as error:
                    unauthorized = True
                    errors.append(jira_error(server, error))
                except JiraError as error:
                    errors.append(jira_error(server, error))
                finally:
                    client.close()
            if len(errors) == len(servers):
                raise ApiError(401 if unauthorized and len(servers) == 1 else 502, "; ".join(errors))
            journal.add("Приложение", f"{data['release']}: из Jira найдено {len(found & set(keys))} из {len(keys)} связанных"
                        + (f" · ошибки: {len(errors)}" if errors else ""))
        finally:
            state.jira_lock.release()
        return jira_view(data, errors)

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
