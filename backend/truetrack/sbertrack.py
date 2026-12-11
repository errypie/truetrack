"""HTTP-клиент СберТрека. Cookie хранится только в памяти процесса."""
from datetime import datetime, timezone
import json
import re
import ssl
from time import perf_counter
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

from .journal import Journal, preview

TIMEOUT = 12.0
ERROR_BODY_LIMIT = 65_536
_COOKIE_PART = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+=.*")


class TrackerError(Exception):
    pass


class Unauthorized(TrackerError):
    pass


class SessionExpired(TrackerError):
    """Редирект на SSO или HTML-страница логина вместо JSON — признак истёкшей сессии."""
    pass


def normalize_origin(origin: str) -> str:
    parsed = urlsplit(origin.strip().rstrip("/"))
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("Укажи HTTPS-адрес СберТрека без пути и параметров, например https://tracker.example.")
    return parsed.geturl()


def normalize_cookie(value: str) -> str:
    value = value.strip()
    if value[:7].lower() == "cookie:":
        value = value[7:].strip()
    if (not value or len(value) > 16_384 or any(not 32 <= ord(c) <= 126 for c in value)
            or not all(_COOKIE_PART.fullmatch(p.strip()) for p in value.split(";"))):
        raise ValueError("Вставь заголовок Cookie одной строкой: имя=значение; имя=значение.")
    return value


def check_ca_file(path: str) -> str:
    """Проверяет PEM-файл корпоративного CA и возвращает абсолютный путь."""
    resolved = Path(path.strip()).expanduser()
    if not resolved.is_absolute():
        raise ValueError("Укажи полный путь к PEM-файлу, например /home/user/certs/ca.pem.")
    if not resolved.is_file():
        raise ValueError(f"Файл сертификата не найден: {resolved}")
    try:
        ssl.create_default_context(cafile=str(resolved))
    except (ssl.SSLError, OSError) as error:
        raise ValueError(f"Файл не похож на PEM-сертификат: {resolved} ({error.__class__.__name__}).") from None
    return str(resolved)


def cookie_secrets(cookie: str | None) -> list[str]:
    if not cookie:
        return []
    pairs = [p.strip() for p in cookie.split(";")]
    values = [p.split("=", 1)[1].strip().strip('"') for p in pairs if "=" in p]
    return pairs + values


def cookie_names(cookie: str | None) -> list[str]:
    if not cookie:
        return []
    return [p.split("=", 1)[0].strip() for p in cookie.split(";") if "=" in p]


class SberTrackClient:
    def __init__(self, origin: str, tenant: str = "default", *, journal: Journal,
                 ca_file: str | None = None, transport: httpx.BaseTransport | None = None):
        self.origin = normalize_origin(origin)
        self.tenant = tenant.strip() or "default"
        self.journal = journal
        self.cookie: str | None = None
        self.cookie_source: str | None = None
        self.cookie_updated_at: str | None = None
        self.ca_file = check_ca_file(ca_file) if ca_file else None
        verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=self.ca_file) if self.ca_file else True
        self._http = httpx.Client(verify=verify, follow_redirects=False, timeout=TIMEOUT, transport=transport)

    def set_cookie(self, value: str, *, source: str = "manual", updated_at: str | None = None) -> None:
        self.cookie = normalize_cookie(value)
        self.cookie_source = source
        self.cookie_updated_at = updated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")

    def clear_cookie(self) -> None:
        self.cookie = None
        self.cookie_source = None
        self.cookie_updated_at = None

    @property
    def cookie_names(self) -> list[str]:
        return cookie_names(self.cookie)

    def unit_url(self, key: str) -> str:
        query = urlencode({"space": key.rsplit("-", 1)[0], "tenant": self.tenant})
        return f"{self.origin}/swtr/tasks/units/all/unit/{key}?{query}"

    def _log(self, message: str, payload=None, *, has_json=False, note=None, failed=False) -> int:
        body = None
        if has_json:
            body, note = preview(payload, cookie_secrets(self.cookie))
        return self.journal.add("СберТрек", message, body=body, note=note, failed=failed)

    def post(self, path: str, body: dict, release: str):
        if not self.cookie:
            raise Unauthorized("Сначала вставь Cookie СберТрека.")
        number = self._log(f"POST {path}", body, has_json=True)
        started = perf_counter()

        def label(status=None, media=None):
            ms = round((perf_counter() - started) * 1000)
            head = f"HTTP {status}" if status is not None else "Без ответа"
            return f"Ответ #{number} · {head} · {ms} мс" + (f" · {media}" if media else "")

        try:
            response = self._http.post(self.origin + path, content=json.dumps(body).encode(), headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Cookie": self.cookie,
                "Origin": self.origin,
                "Referer": self.unit_url(release),
            })
        except httpx.HTTPError as error:
            cause = error.__cause__ or error.__context__
            if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(error):
                message = "Сертификат СберТрека не прошёл проверку. Укажи корпоративный CA через --ca-file."
            else:
                message = "Нет связи со СберТреком. Проверь адрес и доступ к рабочей сети."
            self._log(label(), note=message, failed=True)
            raise TrackerError(message) from None

        media = response.headers.get("content-type", "").split(";")[0].strip() or None
        status = response.status_code
        if status != 200:
            self._log_error(label(status, media), media, response)
            if status == 401:
                raise Unauthorized("СберТрек вернул 401: Cookie устарел. Вставь свежий.")
            if 300 <= status < 400:
                raise SessionExpired(f"СберТрек вернул HTTP {status}. Вероятно, сессия истекла — обнови Cookie.")
            if status == 403:
                raise TrackerError("СберТрек вернул HTTP 403. Проверь сессию и доступ к релизу.")
            raise TrackerError(f"СберТрек вернул HTTP {status}.")
        if media == "text/html":
            self._log(label(status, media), note="Пришёл HTML вместо JSON. Тело скрыто.", failed=True)
            raise SessionExpired("СберТрек вернул HTML вместо JSON. Вероятно, сессия истекла — обнови Cookie.")
        try:
            payload = response.json()
        except ValueError:
            self._log(label(status, media), note="Тело ответа не JSON.", failed=True)
            raise TrackerError("СберТрек вернул ответ не в формате JSON.") from None
        self._log(label(status, media), payload, has_json=True)
        return payload

    def _log_error(self, message: str, media: str | None, response: httpx.Response) -> None:
        if media == "text/html":
            self._log(message, note="Пришёл HTML. Тело скрыто.", failed=True)
            return
        content = response.content
        if not content:
            self._log(message, note="Тело ответа пустое.", failed=True)
        elif len(content) > ERROR_BODY_LIMIT:
            self._log(message, note="Тело ответа больше 64 КиБ.", failed=True)
        else:
            try:
                self._log(message, json.loads(content), has_json=True, failed=True)
            except ValueError:
                self._log(message, note="Тело ответа не JSON.", failed=True)
