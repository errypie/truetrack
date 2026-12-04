"""Журнал запросов в памяти процесса. Секреты маскируются до записи."""
import json
import re
from collections import deque
from datetime import datetime
from threading import Lock
from typing import Any, Iterable

LIMIT = 300
BODY_LIMIT = 12_000
REDACTED = "[скрыто]"
_SENSITIVE = {
    "authorization", "proxyauthorization", "cookie", "cookies", "setcookie", "password", "passwd",
    "secret", "clientsecret", "apikey", "session", "sessionid", "credential", "credentials", "csrf", "xsrf",
}


def _sensitive(name: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized in _SENSITIVE or normalized.endswith("token")


def redact(value: Any, secrets: Iterable[str] = ()) -> Any:
    """Маскирует поля с секретными именами и вхождения известных секретов в строках."""
    secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def walk(item: Any) -> Any:
        if isinstance(item, dict):
            return {walk(k): REDACTED if isinstance(k, str) and _sensitive(k) else walk(v) for k, v in item.items()}
        if isinstance(item, list):
            return [walk(v) for v in item]
        if isinstance(item, str):
            for secret in secrets:
                if item == secret:
                    return REDACTED
                if len(secret) >= 8 or "=" in secret:
                    item = item.replace(secret, REDACTED)
        return item

    return walk(value)


def preview(payload: Any, secrets: Iterable[str] = ()) -> tuple[str | None, str | None]:
    try:
        text = json.dumps(redact(payload, secrets), ensure_ascii=False, indent=2)
    except (TypeError, ValueError, RecursionError):
        return None, "JSON слишком сложен для предпросмотра."
    if len(text) > BODY_LIMIT:
        return text[:BODY_LIMIT], "Показаны первые 12 000 символов JSON."
    return text, None


class Journal:
    def __init__(self) -> None:
        self._events: deque[dict] = deque(maxlen=LIMIT)
        self._seq = 0
        self._lock = Lock()

    def add(self, source: str, message: str, *, body: str | None = None, note: str | None = None,
            failed: bool = False) -> int:
        with self._lock:
            self._seq += 1
            self._events.append({
                "id": self._seq,
                "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "source": source,
                "message": message,
                "body": body,
                "note": note,
                "failed": failed,
            })
            return self._seq

    def since(self, after: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._events if e["id"] > after]
