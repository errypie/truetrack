"""Jira Server / Data Center: карточки задач по Personal Access Token (Authorization: Bearer).

Токен не пишется в базу: он берётся из переменной TRUETRACK_JIRA_TOKEN, из файла <home>/.env
или вводится в настройках и живёт только в памяти процесса."""
import os
import re
import ssl
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from urllib.parse import quote, urlsplit

import httpx

from .journal import Journal, preview

TIMEOUT = 20.0
BATCH = 50
SEARCH_LIMIT = 500
COMMENTS = 5
FIELDS = ("summary,status,issuetype,priority,assignee,reporter,created,updated,resolution,"
          "fixVersions,labels,components,description,issuelinks,comment")
ENV_PREFIX = "TRUETRACK_JIRA"
# TRUETRACK_JIRA_URL — сервер без номера; TRUETRACK_JIRA_<ID>_URL — любой следующий (ID: 1, 2, MAIN, SEC…).
_VAR = re.compile(r"^TRUETRACK_JIRA_(?:([A-Z0-9]+)_)?(URL|TOKEN|NAME|PROJECTS|JQL|CA)$")


class JiraError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class JiraUnauthorized(JiraError):
    pass


def normalize_base(url: str) -> str:
    """https://jira.example или https://host/jira — без параметров, логина и завершающего слеша."""
    parsed = urlsplit(url.strip())
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment):
        raise ValueError("Укажи HTTPS-адрес Jira без параметров, например https://jira.example или https://host/jira.")
    path = re.sub(r"/(browse|secure|rest)(/.*)?$", "", parsed.path.rstrip("/"))
    return f"https://{parsed.netloc}{path}"


def read_env(home: Path) -> dict[str, str]:
    """Переменные TRUETRACK_JIRA* из окружения поверх <home>/.env (строки KEY=VALUE, # — комментарий)."""
    values: dict[str, str] = {}
    try:
        lines = (home / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        if value[:1] in "\"'" and value[:1] and value.endswith(value[0]) and len(value) > 1:
            value = value[1:-1]
        elif " #" in value:  # комментарий в конце строки без кавычек
            value = value.split(" #", 1)[0].rstrip()
        values[name.strip().removeprefix("export ").strip()] = value
    values.update({k: v for k, v in os.environ.items() if k.startswith(ENV_PREFIX) and v})
    return values


@dataclass
class JiraServer:
    id: str
    name: str
    base: str
    token: str | None = field(default=None, repr=False)
    projects: tuple[str, ...] = ()
    release_jql: str = ""
    ca_file: str | None = None
    error: str | None = None

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "base": self.base, "projects": list(self.projects),
                "releaseJql": self.release_jql, "caFile": self.ca_file, "hasToken": bool(self.token), "error": self.error}

    def serves(self, key: str) -> bool:
        return key.rsplit("-", 1)[0] in self.projects


def load_servers(home: Path, check_ca=None) -> list[JiraServer]:
    """Серверы Jira из конфига. Сервер с ошибкой в настройках попадает в список с error и не опрашивается."""
    grouped: dict[str, dict[str, str]] = {}
    for name, value in read_env(home).items():
        if m := _VAR.match(name):
            grouped.setdefault(m.group(1) or "", {})[m.group(2)] = value.strip()
    servers = []
    for sid in sorted(grouped, key=lambda i: (i != "", i.zfill(8))):
        conf = grouped[sid]
        if not conf.get("URL"):
            continue
        label = f"TRUETRACK_JIRA_{sid + '_' if sid else ''}"
        server = JiraServer(id=sid or "default", name=conf.get("NAME") or (f"Jira {sid}" if sid else "Jira"),
                            base=conf["URL"], token=conf.get("TOKEN") or None,
                            projects=tuple(p.strip().upper() for p in re.split(r"[,\s;]+", conf.get("PROJECTS", "")) if p.strip()),
                            release_jql=conf.get("JQL", ""))
        try:
            server.base = normalize_base(server.base)
            if conf.get("CA"):
                server.ca_file = check_ca(conf["CA"]) if check_ca else conf["CA"]
            if server.release_jql and "{release}" not in server.release_jql:
                raise ValueError(f"В {label}JQL нужен шаблон {{release}}.")
            if not server.token:
                raise ValueError(f"Нет токена: задай {label}TOKEN.")
        except ValueError as error:
            server.error = str(error)
        servers.append(server)
    return servers


# --- разбор ответа -----------------------------------------------------------

_WIKI_LINK = re.compile(r"\[([^\[\]|]+)\|([^\[\]]+)\]")
_WIKI_BARE = re.compile(r"\[((?:https?://|mailto:)[^\[\]]+)\]")
_WIKI_MACRO = re.compile(r"\{(?:color(?::[^}]*)?|panel(?::[^}]*)?|quote|noformat|code(?::[^}]*)?)\}")


def wiki_to_text(text: str) -> str:
    """Wiki-разметку Jira — в простой текст, который понимает экран описания."""
    out = []
    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _WIKI_MACRO.sub("", line)
        line = _WIKI_LINK.sub(lambda m: m.group(1) if m.group(1).strip() == m.group(2).strip() else f"{m.group(1)} ({m.group(2)})", line)
        line = _WIKI_BARE.sub(r"\1", line)
        if heading := re.match(r"^\s*h[1-6]\.\s*(.*)$", line):
            title = heading.group(1).strip()
            line = title if title.endswith(":") or len(title) > 59 else title + ":"
        elif bullet := re.match(r"^\s*[*#-]+\s+(.*)$", line):
            line = "- " + bullet.group(1)
        out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _name(value) -> str:
    return (value or {}).get("name") or "" if isinstance(value, dict) else ""


def _person(value) -> str:
    if not isinstance(value, dict):
        return ""
    return value.get("displayName") or value.get("name") or ""


def normalize_issue(raw: dict, base: str) -> dict:
    fields = raw.get("fields") or {}
    key = raw.get("key") or ""
    status = fields.get("status") or {}
    links = []
    for link in fields.get("issuelinks") or []:
        kind = link.get("type") or {}
        if link.get("outwardIssue"):
            other, label = link["outwardIssue"], kind.get("outward") or kind.get("name") or ""
        elif link.get("inwardIssue"):
            other, label = link["inwardIssue"], kind.get("inward") or kind.get("name") or ""
        else:
            continue
        other_fields = other.get("fields") or {}
        links.append({"key": other.get("key") or "", "label": label, "summary": other_fields.get("summary") or "",
                      "status": _name(other_fields.get("status")), "type": _name(other_fields.get("issuetype"))})
    comment = fields.get("comment") or {}
    comments = comment.get("comments") or []
    return {
        "key": key,
        "summary": fields.get("summary") or "",
        "type": _name(fields.get("issuetype")),
        "status": status.get("name") or "",
        "statusCategory": (status.get("statusCategory") or {}).get("key") or "",
        "priority": _name(fields.get("priority")),
        "assignee": _person(fields.get("assignee")),
        "reporter": _person(fields.get("reporter")),
        "created": fields.get("created") or "",
        "updated": fields.get("updated") or "",
        "resolution": _name(fields.get("resolution")),
        "fixVersions": [_name(v) for v in fields.get("fixVersions") or [] if _name(v)],
        "labels": [str(v) for v in fields.get("labels") or []],
        "components": [_name(v) for v in fields.get("components") or [] if _name(v)],
        "description": wiki_to_text(fields.get("description") or ""),
        "links": links,
        "comments": [{"author": _person(c.get("author")), "created": c.get("created") or "",
                      "body": wiki_to_text(c.get("body") or "")} for c in comments[-COMMENTS:]],
        "commentCount": comment.get("total", len(comments)),
        "url": f"{base}/browse/{key}",
        "missing": False,
    }


_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")
_LUCENE = re.compile(r'[+\-&|!(){}\[\]^~*?\\:"/]')
SEARCH_RESULTS = 30


def parse_query(query: str) -> tuple[list[str], str]:
    """Поисковая строка → (ключи, JQL). Если строка — только ключи задач, ищем по ключам; иначе по тексту."""
    words = query.replace(",", " ").split()
    if words and all(_KEY.match(w) for w in words):
        return list(dict.fromkeys(w.upper() for w in words)), ""
    text = " ".join(_LUCENE.sub(" ", query).split())
    if len(text) < 2:
        raise ValueError("Введи хотя бы два символа для поиска в Jira.")
    return [], f'text ~ "{text}" ORDER BY updated DESC'


def linked_keys(raw: dict) -> list[str]:
    """Ключи задач, связанных с карточкой: Issue Links в обе стороны и подзадачи."""
    fields = raw.get("fields") or {}
    keys = [(link.get("outwardIssue") or link.get("inwardIssue") or {}).get("key") for link in fields.get("issuelinks") or []]
    keys += [sub.get("key") for sub in fields.get("subtasks") or []]
    return list(dict.fromkeys(k.upper() for k in keys if k))


def issue_to_task(issue: dict, server: str) -> dict:
    """Карточка Jira в формате задачи снимка — тот же, что у задач СберТрека."""
    from .parsing import CATEGORIES, status_group
    kind = issue.get("type") or ""
    status = issue.get("status") or ""
    group = {"new": "todo", "done": "done"}.get(issue.get("statusCategory") or "")
    if not group:
        named = status_group(status)
        group = named if named in ("review", "progress") or issue.get("statusCategory") != "indeterminate" else "progress"
    attributes = {}
    for code, name, value in (("labels", "Метки", ", ".join(issue.get("labels") or [])),
                              ("components", "Компоненты", ", ".join(issue.get("components") or [])),
                              ("reporter", "Автор в Jira", issue.get("reporter") or ""),
                              ("jira_server", "Сервер Jira", server)):
        if value:
            attributes[code] = {"name": name, "value": value}
    return {
        "key": issue["key"], "title": issue.get("summary") or "", "kind": kind,
        "category": CATEGORIES.get(kind.casefold(), "other"), "status": status, "statusGroup": group,
        "priority": issue.get("priority") or "", "assignee": issue.get("assignee") or "", "author": issue.get("reporter") or "",
        "created": (issue.get("created") or "")[:10], "description": issue.get("description") or "",
        "attributes": attributes, "fixVersion": ", ".join(issue.get("fixVersions") or []),
        "jiraKeys": [issue["key"]], "missing": bool(issue.get("missing")), "url": issue.get("url"), "source": "jira",
    }


def missing_issue(key: str, base: str) -> dict:
    return {"key": key, "missing": True, "url": f"{base}/browse/{key}"}


# --- клиент ------------------------------------------------------------------

class JiraClient:
    demo = False

    def __init__(self, base: str, token: str, *, journal: Journal, ca_file: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.base = normalize_base(base)
        self.token = token
        self.journal = journal
        verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=ca_file) if ca_file else True
        self._http = httpx.Client(verify=verify, follow_redirects=False, timeout=TIMEOUT, transport=transport)

    def close(self) -> None:
        self._http.close()

    def _log(self, message: str, payload=None, *, has_json=False, note=None, failed=False) -> int:
        body = None
        if has_json:
            body, note = preview(payload, [self.token])
        return self.journal.add("Jira", message, body=body, note=note, failed=failed)

    def get(self, path: str, params: dict | None = None):
        shown = path + ("?" + "&".join(f"{k}={v}" for k, v in params.items() if k != "fields") if params else "")
        number = self._log(f"GET {shown}")
        started = perf_counter()

        def label(status=None):
            head = f"HTTP {status}" if status is not None else "Без ответа"
            return f"Ответ #{number} · {head} · {round((perf_counter() - started) * 1000)} мс"

        try:
            response = self._http.get(self.base + path, params=params, headers={
                "Accept": "application/json", "Authorization": f"Bearer {self.token}"})
        except httpx.HTTPError as error:
            cause = error.__cause__ or error.__context__
            if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(error):
                message = "Сертификат Jira не прошёл проверку. Укажи корпоративный CA в настройках Jira."
            else:
                message = "Нет связи с Jira. Проверь адрес и доступ к рабочей сети."
            self._log(label(), note=message, failed=True)
            raise JiraError(message) from None

        status = response.status_code
        media = response.headers.get("content-type", "").split(";")[0].strip()
        if status != 200:
            detail = ""
            if media == "application/json":
                try:
                    data = response.json()
                    detail = "; ".join([*(data.get("errorMessages") or []), *(data.get("errors") or {}).values()])
                except (ValueError, AttributeError):
                    pass
            self._log(label(status), note=detail[:500] or "Тело скрыто.", failed=True)
            if status == 401:
                raise JiraUnauthorized("Jira вернула 401: Personal Access Token недействителен или истёк.", status)
            if status == 403:
                raise JiraError("Jira вернула 403: у токена нет доступа. Проверь права на проекты.", status)
            if 300 <= status < 400:
                raise JiraError(f"Jira перенаправляет запрос (HTTP {status}). Проверь адрес — возможно, нужен путь вроде /jira.", status)
            raise JiraError(f"Jira вернула HTTP {status}." + (f" {detail[:300]}" if detail else ""), status)
        if media != "application/json":
            self._log(label(status), note=f"Пришёл {media or 'ответ без типа'} вместо JSON. Тело скрыто.", failed=True)
            raise JiraError("Jira ответила не JSON. Проверь адрес: нужен корень Jira, например https://jira.example.")
        try:
            payload = response.json()
        except ValueError:
            self._log(label(status), note="Тело ответа не JSON.", failed=True)
            raise JiraError("Jira вернула повреждённый JSON.") from None
        self._log(label(status), payload, has_json=True)
        return payload

    def myself(self) -> dict:
        data = self.get("/rest/api/2/myself")
        return {"name": data.get("name") or "", "displayName": data.get("displayName") or data.get("name") or ""}

    def search(self, jql: str, limit: int = SEARCH_LIMIT) -> list[dict]:
        issues: list[dict] = []
        while len(issues) < limit:
            data = self.get("/rest/api/2/search", {"jql": jql, "startAt": len(issues), "maxResults": min(BATCH, limit - len(issues)),
                                                   "fields": FIELDS, "validateQuery": "warn"})
            page = data.get("issues") or []
            issues += [normalize_issue(i, self.base) for i in page]
            if not page or len(issues) >= int(data.get("total") or 0):
                break
        return issues

    def release(self, key: str) -> tuple[dict, list[str]] | None:
        """Карточка релиза и ключи связанных с ней задач; None — такой задачи на сервере нет."""
        try:
            raw = self.get(f"/rest/api/2/issue/{quote(key)}", {"fields": FIELDS + ",subtasks"})
        except JiraError as error:
            if error.status in (400, 404):
                return None
            raise
        return normalize_issue(raw, self.base), linked_keys(raw)

    def issues(self, keys: list[str]) -> dict[str, dict]:
        """{key: карточка}; несуществующие и недоступные ключи — с missing=True."""
        found: dict[str, dict] = {}
        for start in range(0, len(keys), BATCH):
            chunk = keys[start:start + BATCH]
            try:
                for issue in self.search(f"key in ({','.join(chunk)})", len(chunk)):
                    found[issue["key"]] = issue
            except JiraError as error:
                if error.status != 400:
                    raise
                for key in chunk:  # старые Jira падают на несуществующем ключе — тогда по одному
                    try:
                        found[key] = normalize_issue(self.get(f"/rest/api/2/issue/{quote(key)}", {"fields": FIELDS}), self.base)
                    except JiraError as single:
                        if single.status not in (400, 404):
                            raise
        return {key: found.get(key) or missing_issue(key, self.base) for key in keys}
