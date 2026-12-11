"""mTLS-аутентификация в Keycloak/СберТреке с ключом из TPM (PKCS#11) через OpenSSL 3.

Python-библиотеки (ssl/httpx/requests) не умеют подписывать TLS handshake ключом PKCS#11 напрямую,
поэтому используется локальный TCP-туннель на 127.0.0.1:<случайный порт>, который на каждое
HTTP-соединение запускает `openssl s_client` с pkcs11-provider, `-cert <PEM>` и `-key "<PKCS11 URI>"`.

Настройки читаются из `<home>/.env` и переменных окружения `TRUETRACK_AUTH_*` при каждом запросе
(секреты и куки не пишутся в базу и в журнал). Также поддерживается вызов внешнего helper-скрипта
(`TRUETRACK_AUTH_HELPER`), печатающего JSON `{"cookie_name": "value", ...}`.

Можно запускать автономно как CLI:
    python -m truetrack.auth_mtls --json
    python -m truetrack.auth_mtls --keycloak-only --json
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import socket
import ssl
import subprocess
import sys
import tempfile
from threading import Event, Lock, Thread
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx

from .journal import Journal
from .sbertrack import check_ca_file, normalize_cookie

ENV_PREFIX = "TRUETRACK_AUTH_"
DEFAULT_SCOPES = "openid"
DEFAULT_TIMEOUT = 45.0
CHUNK_SIZE = 4096
MAX_REDIRECTS = 15
STDERR_LIMIT = 8192
KEYCLOAK_EXPECTED_COOKIES = (
    "AUTH_SESSION_ID",
    "KC_AUTH_SESSION_HASH",
    "KC_RESTART",
    "KEYCLOAK_IDENTITY",
    "KEYCLOAK_SESSION",
)
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
}
_COOKIE_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_OSSL_MODULE_DIRS = (
    "/usr/lib64/ossl-modules",
    "/usr/lib/x86_64-linux-gnu/ossl-modules",
    "/usr/lib/aarch64-linux-gnu/ossl-modules",
    "/usr/lib/ossl-modules",
    "/opt/homebrew/lib/ossl-modules",
    "/usr/local/lib/ossl-modules",
)
_NOISE_PATTERNS = ("libtpm2_pkcs11.so",)


class AuthError(Exception):
    pass


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on", "да"}:
        return True
    if lowered in {"0", "false", "no", "off", "нет"}:
        return False
    raise ValueError(f"Ожидалось true/false, получено: {value!r}.")


def _clean_line(value: str, label: str) -> str:
    if any(c in value for c in ("\r", "\n", "\0")):
        raise ValueError(f"{label} не должен содержать переносы строк.")
    return value.strip()


def normalize_host(value: str, label: str = "KEYCLOAK_HOST") -> tuple[str, int]:
    """Принимает `host`, `host:port` или `https://host[:port]` и возвращает `(host, port)`."""
    raw = _clean_line(value, label)
    if "://" in raw:
        parsed = urlsplit(raw)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
            raise ValueError(f"{label}: укажи хост или HTTPS-адрес без логина.")
        return parsed.hostname, parsed.port or 443
    parsed = urlsplit(f"https://{raw}")
    if not parsed.hostname or parsed.username is not None or parsed.path or parsed.query or parsed.fragment:
        raise ValueError(f"{label}: укажи имя хоста, например sso.example или sso.example:8443.")
    return parsed.hostname, parsed.port or 443


def normalize_https_url(value: str, label: str) -> str:
    raw = _clean_line(value, label)
    parsed = urlsplit(raw)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.fragment:
        raise ValueError(f"{label}: нужен HTTPS-адрес, например https://app.example/redirect_uri.")
    return raw


def _existing_file(path: str, label: str) -> str:
    resolved = Path(_clean_line(path, label)).expanduser()
    if not resolved.is_file():
        raise ValueError(f"{label}: файл не найден ({resolved}).")
    return str(resolved)


def _find_ossl_pkcs11_module(modules_dir: str | None) -> str:
    if modules_dir:
        base = Path(_clean_line(modules_dir, "TRUETRACK_AUTH_OSSL_MODULES_DIR")).expanduser()
        for name in ("pkcs11.so", "pkcs11.dylib"):
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
        raise ValueError(f"В TRUETRACK_AUTH_OSSL_MODULES_DIR не найден pkcs11.so ({base}).")
    for directory in _OSSL_MODULE_DIRS:
        base = Path(directory)
        for name in ("pkcs11.so", "pkcs11.dylib"):
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
    raise ValueError("Не найден OpenSSL-модуль pkcs11.so. Укажи TRUETRACK_AUTH_OSSL_MODULES_DIR или TRUETRACK_AUTH_PKCS11_CNF.")


def render_pkcs11_cnf(ossl_module_path: str, pkcs11_module_path: str) -> str:
    """Конфиг OpenSSL 3 для pkcs11-provider."""
    mod = _clean_line(ossl_module_path, "pkcs11.so")
    tok = _clean_line(pkcs11_module_path, "TRUETRACK_AUTH_PKCS11_MODULE")
    return (
        "openssl_conf = openssl_init\n"
        "[openssl_init]\n"
        "providers = provider_sect\n"
        "[provider_sect]\n"
        "default = default_sect\n"
        "pkcs11 = pkcs11_sect\n"
        "[default_sect]\n"
        "activate = 1\n"
        "[pkcs11_sect]\n"
        f"module = {mod}\n"
        f"pkcs11-module-path = {tok}\n"
        "activate = 1\n"
    )


def read_auth_env(home: Path, env_file: Path | None = None) -> dict[str, str]:
    """Читает переменные TRUETRACK_AUTH_* из окружения поверх <home>/.env."""
    values: dict[str, str] = {}
    path = env_file or (home / ".env")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        key = name.strip().removeprefix("export ").strip()
        if not key.startswith(ENV_PREFIX):
            continue
        value = value.strip()
        if value[:1] in "\"'" and value[:1] and value.endswith(value[0]) and len(value) > 1:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    values.update({k: v for k, v in os.environ.items() if k.startswith(ENV_PREFIX) and v})
    return values


@dataclass
class AuthConfig:
    configured: bool = False
    mode: str = "app"  # app | keycloak | helper
    auto: bool = True
    timeout: float = DEFAULT_TIMEOUT
    keycloak_host: str = ""
    keycloak_port: int = 443
    realm: str = ""
    client_id: str = ""
    redirect_uri: str = ""
    scopes: str = DEFAULT_SCOPES
    cert_path: str | None = None
    key_uri: str | None = None
    pkcs11_cnf: str | None = None
    pkcs11_module: str | None = None
    ossl_modules_dir: str | None = None
    ossl_pkcs11_so: str | None = None
    openssl_bin: str = "openssl"
    ca_file: str | None = None
    app_start_url: str | None = None
    app_mtls: bool = False
    helper: str | None = None
    error: str | None = None

    @property
    def ready(self) -> bool:
        return self.configured and not self.error

    @property
    def keycloak_netloc(self) -> str:
        return self.keycloak_host if self.keycloak_port == 443 else f"{self.keycloak_host}:{self.keycloak_port}"

    def info(self, env_file: Path) -> dict:
        helper_name = None
        if self.helper:
            try:
                parts = shlex.split(self.helper)
                helper_name = Path(parts[0]).name if parts else None
            except ValueError:
                helper_name = "invalid"
        return {
            "configured": self.configured,
            "ready": self.ready,
            "mode": self.mode,
            "auto": self.auto,
            "keycloakHost": self.keycloak_netloc if self.keycloak_host else None,
            "realm": self.realm or None,
            "clientId": self.client_id or None,
            "redirectUri": self.redirect_uri or None,
            "appStartUrl": self.app_start_url,
            "appMtls": self.app_mtls,
            "helper": helper_name,
            "error": self.error,
            "envFile": str(env_file),
        }


def load_auth_config(home: Path, *, fallback_ca: str | None = None, env_file: Path | None = None,
                     check_files: bool = True) -> AuthConfig:
    """Загружает настройки TRUETRACK_AUTH_*; ошибки конфига складывает в config.error."""
    raw = read_auth_env(home, env_file)
    if not raw:
        return AuthConfig(configured=False)

    cfg = AuthConfig(configured=True)
    get = lambda suffix: (raw.get(ENV_PREFIX + suffix) or "").strip()  # noqa: E731
    try:
        cfg.auto = _parse_bool(raw.get(ENV_PREFIX + "AUTO"), True)
        if timeout_raw := get("TIMEOUT"):
            cfg.timeout = float(timeout_raw)
            if not 2.0 <= cfg.timeout <= 300.0:
                raise ValueError("TRUETRACK_AUTH_TIMEOUT должен быть от 2 до 300 секунд.")

        helper = get("HELPER")
        mode_raw = get("MODE").lower()
        if not mode_raw:
            mode_raw = "helper" if helper else "app"
        if mode_raw not in {"app", "keycloak", "helper"}:
            raise ValueError("TRUETRACK_AUTH_MODE должен быть app, keycloak или helper.")
        cfg.mode = mode_raw

        if cfg.mode == "helper":
            if not helper:
                raise ValueError("Для режима helper задай TRUETRACK_AUTH_HELPER.")
            parts = shlex.split(helper)
            if not parts:
                raise ValueError("TRUETRACK_AUTH_HELPER пуст.")
            cfg.helper = helper
            return cfg

        missing = [name for name in ("KEYCLOAK_HOST", "REALM", "CLIENT_ID", "REDIRECT_URI", "CERT", "KEY_URI")
                   if not get(name)]
        if missing:
            raise ValueError("Не заданы переменные: " + ", ".join(ENV_PREFIX + m for m in missing) + ".")

        cfg.keycloak_host, cfg.keycloak_port = normalize_host(get("KEYCLOAK_HOST"), "TRUETRACK_AUTH_KEYCLOAK_HOST")
        cfg.realm = _clean_line(get("REALM"), "TRUETRACK_AUTH_REALM")
        if "/" in cfg.realm or " " in cfg.realm:
            raise ValueError("TRUETRACK_AUTH_REALM не должен содержать пробелы и «/».")
        cfg.client_id = _clean_line(get("CLIENT_ID"), "TRUETRACK_AUTH_CLIENT_ID")
        cfg.redirect_uri = normalize_https_url(get("REDIRECT_URI"), "TRUETRACK_AUTH_REDIRECT_URI")
        cfg.scopes = _clean_line(get("SCOPES") or DEFAULT_SCOPES, "TRUETRACK_AUTH_SCOPES")
        cfg.openssl_bin = _clean_line(get("OPENSSL_BIN") or "openssl", "TRUETRACK_AUTH_OPENSSL_BIN")
        cfg.app_mtls = _parse_bool(raw.get(ENV_PREFIX + "APP_MTLS"), False)

        if start_url := get("APP_START_URL"):
            cfg.app_start_url = normalize_https_url(start_url, "TRUETRACK_AUTH_APP_START_URL")

        key_uri = _clean_line(get("KEY_URI"), "TRUETRACK_AUTH_KEY_URI")
        if not key_uri.startswith("pkcs11:"):
            raise ValueError("TRUETRACK_AUTH_KEY_URI должен начинаться с pkcs11:.")
        cfg.key_uri = key_uri

        if ca := get("CA"):
            cfg.ca_file = check_ca_file(ca) if check_files else ca
        elif fallback_ca:
            cfg.ca_file = fallback_ca

        cfg.cert_path = _existing_file(get("CERT"), "TRUETRACK_AUTH_CERT") if check_files else get("CERT")
        if pkcs11_cnf := get("PKCS11_CNF"):
            cfg.pkcs11_cnf = _existing_file(pkcs11_cnf, "TRUETRACK_AUTH_PKCS11_CNF") if check_files else pkcs11_cnf
        else:
            pkcs11_mod = get("PKCS11_MODULE")
            if not pkcs11_mod:
                raise ValueError("Задай TRUETRACK_AUTH_PKCS11_CNF или TRUETRACK_AUTH_PKCS11_MODULE.")
            cfg.pkcs11_module = _existing_file(pkcs11_mod, "TRUETRACK_AUTH_PKCS11_MODULE") if check_files else pkcs11_mod
            cfg.ossl_modules_dir = get("OSSL_MODULES_DIR") or None
            if check_files:
                cfg.ossl_pkcs11_so = _find_ossl_pkcs11_module(cfg.ossl_modules_dir)
    except ValueError as error:
        cfg.error = str(error)
    return cfg


# --- Парсинг Set-Cookie и работа с jar ---------------------------------------

def parse_set_cookie(header: str) -> tuple[str, str, bool] | None:
    """Разбирает заголовок Set-Cookie → (name, value, expired)."""
    parts = header.split(";")
    if not parts or "=" not in parts[0]:
        return None
    name, value = parts[0].split("=", 1)
    name, value = name.strip(), value.strip()
    if not _COOKIE_NAME.fullmatch(name):
        return None
    expired = False
    for attr in parts[1:]:
        k, sep, v = attr.strip().partition("=")
        kl = k.strip().lower()
        if kl == "max-age" and sep:
            try:
                if int(v.strip()) <= 0:
                    expired = True
            except ValueError:
                pass
        elif kl == "expires" and sep and "1970" in v:
            expired = True
    return name, value, expired


def apply_set_cookies(jar: dict[str, str], headers: list[str]) -> list[str]:
    """Применяет список Set-Cookie к словарю jar; возвращает имена установленных кук."""
    added: list[str] = []
    for raw in headers:
        parsed = parse_set_cookie(raw)
        if not parsed:
            continue
        name, value, expired = parsed
        if expired:
            jar.pop(name, None)
        else:
            jar[name] = value
            added.append(name)
    return added


def format_cookie_header(jar: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def sanitize_url(url: str) -> str:
    """URL без query/fragment (чтобы code, state и nonce никогда не попали в журнал)."""
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


def _filter_stderr(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    useful = [ln for ln in lines if not any(p in ln for p in _NOISE_PATTERNS)]
    return "; ".join(useful[:4])[:400]


# --- Локальный TCP-туннель через openssl s_client ----------------------------

class LocalMtlsTunnel:
    """Локальный TCP-прокси 127.0.0.1:<port> ↔ `openssl s_client` для mTLS ключом PKCS#11.

    Перекачивает байты маленькими кусками (`recv(4096)` / `read1(4096)`), избегая буферизации
    `shutil.copyfileobj` и дедлоков на коротких HTTP-запросах.
    """

    def __init__(self, host: str, port: int = 443, *, cert_path: str, key_uri: str,
                 openssl_conf: str, openssl_bin: str = "openssl", ca_file: str | None = None,
                 timeout: float = DEFAULT_TIMEOUT, command_builder: Callable[[], list[str]] | None = None):
        self.host = host
        self.port = port
        self.cert_path = cert_path
        self.key_uri = key_uri
        self.openssl_conf = openssl_conf
        self.openssl_bin = openssl_bin
        self.ca_file = ca_file
        self.timeout = timeout
        self._command_builder = command_builder
        self._server: socket.socket | None = None
        self._stop = Event()
        self._accept_thread: Thread | None = None
        self._lock = Lock()
        self._workers: list[Thread] = []
        self._procs: set[subprocess.Popen] = set()
        self._stderr_chunks: list[str] = []
        self.local_port: int = 0

    def _build_command(self) -> list[str]:
        if self._command_builder is not None:
            return self._command_builder()
        # Важно передавать И -cert (PEM-файл), И -key (PKCS#11 URI), иначе WAF не получит сертификат.
        cmd = [
            self.openssl_bin, "s_client", "-quiet",
            "-connect", f"{self.host}:{self.port}",
            "-servername", self.host,
            "-cert", self.cert_path,
            "-key", self.key_uri,
        ]
        if self.ca_file:
            cmd.extend(["-CAfile", self.ca_file])
        return cmd

    def last_stderr(self) -> str:
        with self._lock:
            return _filter_stderr("\n".join(self._stderr_chunks))

    def __enter__(self) -> LocalMtlsTunnel:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(16)
        srv.settimeout(0.2)
        self._server = srv
        self.local_port = srv.getsockname()[1]
        self._accept_thread = Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._server:
            try:
                self._server.close()
            except OSError:
                pass
        if self._accept_thread:
            self._accept_thread.join(timeout=2.0)
        with self._lock:
            procs = list(self._procs)
            workers = list(self._workers)
        for proc in procs:
            try:
                proc.terminate()
            except OSError:
                pass
        for worker in workers:
            worker.join(timeout=2.0)
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except OSError:
                    pass

    def _accept_loop(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            worker = Thread(target=self._handle, args=(conn,), daemon=True)
            with self._lock:
                self._workers.append(worker)
            worker.start()

    def _handle(self, conn: socket.socket) -> None:
        env = {**os.environ, "OPENSSL_CONF": self.openssl_conf}
        proc: subprocess.Popen | None = None
        try:
            conn.settimeout(self.timeout)
            proc = subprocess.Popen(
                self._build_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                bufsize=0,
            )
            with self._lock:
                self._procs.add(proc)
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

            stderr_buf = bytearray()

            def drain_stderr() -> None:
                try:
                    while True:
                        chunk = proc.stderr.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        if len(stderr_buf) < STDERR_LIMIT:
                            stderr_buf.extend(chunk[:STDERR_LIMIT - len(stderr_buf)])
                except OSError:
                    pass

            def sock_to_proc() -> None:
                try:
                    while True:
                        chunk = conn.recv(CHUNK_SIZE)
                        if not chunk:
                            break
                        view = memoryview(chunk)
                        sent = 0
                        while sent < len(view):
                            n = proc.stdin.write(view[sent:])
                            if n is None:
                                break
                            sent += n
                        proc.stdin.flush()
                except (OSError, ValueError):
                    pass
                finally:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass

            def proc_to_sock() -> None:
                read_chunk = getattr(proc.stdout, "read1", proc.stdout.read)
                try:
                    while True:
                        chunk = read_chunk(CHUNK_SIZE)
                        if not chunk:
                            break
                        conn.sendall(chunk)
                except (OSError, ValueError):
                    pass
                finally:
                    try:
                        conn.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass

            t_err = Thread(target=drain_stderr, daemon=True)
            t_in = Thread(target=sock_to_proc, daemon=True)
            t_out = Thread(target=proc_to_sock, daemon=True)
            t_err.start()
            t_in.start()
            t_out.start()
            t_out.join(timeout=self.timeout)
            t_in.join(timeout=1.0)
            if proc.poll() is None:
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            t_err.join(timeout=1.0)
            if stderr_buf:
                with self._lock:
                    self._stderr_chunks.append(stderr_buf.decode("utf-8", errors="replace"))
        except OSError as error:
            with self._lock:
                self._stderr_chunks.append(str(error))
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if proc is not None:
                with self._lock:
                    self._procs.discard(proc)


# --- Результат и выполнение OIDC / mTLS / helper -----------------------------

@dataclass
class AuthResult:
    cookies: dict[str, str]
    keycloak_cookies: dict[str, str]
    app_cookies: dict[str, str]
    source: str  # mtls | helper
    mode: str  # app | keycloak | helper
    location: str | None = None
    hops: int = 0
    updated_at: str = ""

    @property
    def cookie_header(self) -> str:
        return format_cookie_header(self.cookies)


Requester = Callable[[str, dict[str, str], bool], httpx.Response]


def build_oidc_auth_url(cfg: AuthConfig) -> str:
    params = urlencode({
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "response_type": "code",
        "scope": cfg.scopes,
        "state": secrets.token_urlsafe(24),
        "nonce": secrets.token_urlsafe(24),
    })
    return f"https://{cfg.keycloak_netloc}/auth/realms/{cfg.realm}/protocol/openid-connect/auth?{params}"


def _log(journal: Journal | None, message: str, *, note: str | None = None, failed: bool = False) -> None:
    if journal is not None:
        journal.add("Аутентификация", message, note=note, failed=failed)


def _is_waf_error(location: str) -> bool:
    path = urlsplit(location).path.lower()
    return path.endswith("/error/error.html") or "/error/error.html" in path


def _host_key(url: str) -> tuple[str, int]:
    parsed = urlsplit(url)
    return (parsed.hostname or "").lower(), parsed.port or (443 if parsed.scheme == "https" else 80)


def _send_via_tunnel(tunnel: LocalMtlsTunnel, url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
    parsed = urlsplit(url)
    path_and_query = parsed.path or "/"
    if parsed.query:
        path_and_query += "?" + parsed.query
    local_url = f"http://127.0.0.1:{tunnel.local_port}{path_and_query}"
    req_headers = {**BROWSER_HEADERS, **headers, "Host": parsed.netloc, "Connection": "close"}
    try:
        # trust_env=False: локальный loopback-туннель не должен уходить в корпоративный HTTP_PROXY.
        with httpx.Client(follow_redirects=False, timeout=timeout, trust_env=False) as client:
            return client.get(local_url, headers=req_headers)
    except httpx.HTTPError as error:
        detail = tunnel.last_stderr()
        hint = f" ({detail})" if detail else ""
        raise AuthError(f"Ошибка mTLS-туннеля к {parsed.netloc}: {error.__class__.__name__}{hint}") from None


def _run_helper(cfg: AuthConfig, *, journal: Journal | None = None) -> AuthResult:
    assert cfg.helper is not None
    cmd = shlex.split(cfg.helper)
    _log(journal, f"Запуск helper: {Path(cmd[0]).name}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=cfg.timeout, check=False)
    except FileNotFoundError:
        message = f"Helper не найден: {cmd[0]}."
        _log(journal, message, failed=True)
        raise AuthError(message) from None
    except subprocess.TimeoutExpired:
        message = f"Helper не завершился за {cfg.timeout:.0f} с."
        _log(journal, message, failed=True)
        raise AuthError(message) from None
    except OSError as error:
        message = f"Не удалось запустить helper: {error}."
        _log(journal, message, failed=True)
        raise AuthError(message) from None

    if proc.returncode != 0:
        detail = _filter_stderr(proc.stderr or "")
        message = f"Helper завершился с кодом {proc.returncode}" + (f": {detail}" if detail else ".")
        _log(journal, message, failed=True)
        raise AuthError(message)

    # В stdout может попасть безвредный шум pkcs11 — берём последнюю валидную JSON-строку или весь stdout.
    raw = proc.stdout.strip()
    parsed: Any = None
    for candidate in (raw, *[ln.strip() for ln in reversed(raw.splitlines()) if ln.strip().startswith("{")]):
        try:
            parsed = json.loads(candidate)
            break
        except ValueError:
            continue
    if not isinstance(parsed, dict):
        message = "Helper не вернул JSON-объект вида {\"cookie_name\": \"value\"}."
        _log(journal, message, failed=True)
        raise AuthError(message)

    cookie_map = parsed.get("cookies") if isinstance(parsed.get("cookies"), dict) else parsed
    cookies: dict[str, str] = {}
    for k, v in cookie_map.items():
        if isinstance(k, str) and isinstance(v, str) and _COOKIE_NAME.fullmatch(k.strip()):
            cookies[k.strip()] = v.strip()
    if not cookies:
        message = "Helper вернул пустой набор Cookie."
        _log(journal, message, failed=True)
        raise AuthError(message)

    try:
        normalize_cookie(format_cookie_header(cookies))
    except ValueError as error:
        _log(journal, f"Некорректные Cookie от helper: {error}", failed=True)
        raise AuthError(f"Некорректные Cookie от helper: {error}") from None

    updated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _log(journal, f"Helper вернул {len(cookies)} кук", note=", ".join(sorted(cookies)))
    return AuthResult(cookies=cookies, keycloak_cookies=cookies, app_cookies={},
                      source="helper", mode="helper", hops=1, updated_at=updated)


def _run_mtls_flow(cfg: AuthConfig, *, requester: Requester, keycloak_only: bool,
                   tracker_origin: str | None = None, journal: Journal | None = None) -> AuthResult:
    kc_host = (cfg.keycloak_host.lower(), cfg.keycloak_port)
    app_hosts: set[tuple[str, int]] = {_host_key(cfg.redirect_uri)}
    if cfg.app_start_url:
        app_hosts.add(_host_key(cfg.app_start_url))
    if tracker_origin:
        app_hosts.add(_host_key(tracker_origin))

    same_host = kc_host in app_hosts
    kc_jar: dict[str, str] = {}
    app_jar: dict[str, str] = kc_jar if same_host else {}

    start_url = build_oidc_auth_url(cfg) if (keycloak_only or not cfg.app_start_url) else cfg.app_start_url
    current_url = start_url
    last_location: str | None = None
    last_status = 0
    hops = 0

    _log(journal, f"Старт mTLS ({'только Keycloak' if keycloak_only else 'OIDC → СберТрек'}): {sanitize_url(current_url)}")

    for hop in range(1, MAX_REDIRECTS + 1):
        host = _host_key(current_url)
        is_kc = host == kc_host
        is_app = host in app_hosts
        if not is_kc and not is_app:
            break
        if keycloak_only and not is_kc:
            break

        jar = kc_jar if is_kc else app_jar
        headers: dict[str, str] = {}
        if jar:
            headers["Cookie"] = format_cookie_header(jar)

        use_mtls = is_kc or cfg.app_mtls
        response = requester(current_url, headers, use_mtls)
        hops = hop
        last_status = response.status_code

        added = apply_set_cookies(jar, response.headers.get_list("set-cookie"))
        location = response.headers.get("location")
        loc_note = f" → {sanitize_url(urljoin(current_url, location))}" if location else ""
        cookies_note = f" · Set-Cookie: {', '.join(added)}" if added else ""
        _log(journal, f"Шаг {hop} · HTTP {last_status} · {sanitize_url(current_url)}{loc_note}",
             note=cookies_note.lstrip(" · ") or None)

        if last_status in (301, 302, 303, 307, 308) and location:
            next_url = urljoin(current_url, location)
            last_location = next_url
            if _is_waf_error(next_url) and not kc_jar:
                message = ("Шлюз (WAF) отклонил запрос и перенаправил на страницу ошибки. "
                           "Проверь клиентский сертификат (-cert), PKCS#11 URI (-key) и доступность TPM.")
                _log(journal, message, failed=True)
                raise AuthError(message)

            next_host = _host_key(next_url)
            if keycloak_only and next_host != kc_host:
                # По условию: на домен приложения не уходим, останавливаемся на 302 с code=...
                break
            if next_host != kc_host and next_host not in app_hosts:
                break
            current_url = next_url
            continue
        break
    else:
        message = f"Слишком много редиректов ({MAX_REDIRECTS}) при входе."
        _log(journal, message, failed=True)
        raise AuthError(message)

    updated = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if keycloak_only:
        if not kc_jar:
            message = f"Keycloak не установил сессионные куки (HTTP {last_status}). Проверь параметры OIDC и mTLS."
            _log(journal, message, failed=True)
            raise AuthError(message)
        has_code = bool(last_location and "code" in parse_qs(urlsplit(last_location).query))
        missing_kc = [n for n in KEYCLOAK_EXPECTED_COOKIES if n not in kc_jar]
        note = f"Куки ({len(kc_jar)}): {', '.join(sorted(kc_jar))}"
        if has_code:
            note += " · получен authorization code"
        if missing_kc:
            note += f" · отсутствуют: {', '.join(missing_kc)}"
        _log(journal, "Keycloak mTLS завершён", note=note)
        return AuthResult(cookies=dict(kc_jar), keycloak_cookies=dict(kc_jar), app_cookies={},
                          source="mtls", mode="keycloak", location=last_location, hops=hops, updated_at=updated)

    # Полный OIDC-флоу до приложения (СберТрек)
    if not kc_jar and not app_jar:
        message = f"Аутентификация не установила куки (HTTP {last_status}). Проверь mTLS-сертификат, TPM и настройки OIDC."
        _log(journal, message, failed=True)
        raise AuthError(message)

    if last_status >= 400 and not app_jar:
        hint = " Попробуй задать TRUETRACK_AUTH_APP_START_URL или TRUETRACK_AUTH_APP_MTLS=true."
        message = f"Приложение вернуло HTTP {last_status} на этапе завершения OIDC.{hint}"
        _log(journal, message, failed=True)
        raise AuthError(message)

    if not app_jar:
        message = ("Keycloak выдал сессию, но домен приложения не установил свои Cookie. "
                   "Укажи TRUETRACK_AUTH_APP_START_URL (если приложение проверяет собственный state) "
                   "или TRUETRACK_AUTH_MODE=keycloak (если нужны куки Keycloak).")
        _log(journal, message, note=f"Keycloak куки: {', '.join(sorted(kc_jar))}", failed=True)
        raise AuthError(message)

    try:
        normalize_cookie(format_cookie_header(app_jar))
    except ValueError as error:
        raise AuthError(f"Полученные Cookie не прошли проверку формата: {error}") from None

    _log(journal, f"Вход через TPM (mTLS) выполнен: получено {len(app_jar)} кук приложения",
         note=", ".join(sorted(app_jar)))
    return AuthResult(cookies=dict(app_jar), keycloak_cookies=dict(kc_jar), app_cookies=dict(app_jar),
                      source="mtls", mode="app", location=last_location, hops=hops, updated_at=updated)


def authenticate(cfg: AuthConfig, *, keycloak_only: bool | None = None, tracker_origin: str | None = None,
                 journal: Journal | None = None, requester: Requester | None = None,
                 app_transport: httpx.BaseTransport | None = None) -> AuthResult:
    """Выполняет аутентификацию по конфигу: внешний helper или встроенный mTLS-туннель через OpenSSL 3."""
    if not cfg.configured:
        raise AuthError("Авторизация через TPM (mTLS) не настроена в .env.")
    if cfg.error:
        raise AuthError(cfg.error)

    if cfg.mode == "helper":
        return _run_helper(cfg, journal=journal)

    stop_at_kc = (cfg.mode == "keycloak") if keycloak_only is None else keycloak_only
    if requester is not None:
        return _run_mtls_flow(cfg, requester=requester, keycloak_only=stop_at_kc,
                              tracker_origin=tracker_origin, journal=journal)

    # Готовим OpenSSL 3 конфиг (готовый pkcs11.cnf или временный 0600-файл).
    temp_cnf: Path | None = None
    try:
        if cfg.pkcs11_cnf:
            cnf_path = cfg.pkcs11_cnf
        else:
            assert cfg.pkcs11_module is not None
            ossl_so = cfg.ossl_pkcs11_so or _find_ossl_pkcs11_module(cfg.ossl_modules_dir)
            fd, name = tempfile.mkstemp(prefix="truetrack-pkcs11-", suffix=".cnf")
            os.chmod(name, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(render_pkcs11_cnf(ossl_so, cfg.pkcs11_module))
            temp_cnf = Path(name)
            cnf_path = name

        tunnels: dict[tuple[str, int], LocalMtlsTunnel] = {}
        verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=cfg.ca_file) if cfg.ca_file else True
        app_client = httpx.Client(verify=verify, follow_redirects=False, timeout=cfg.timeout, transport=app_transport)
        try:
            def get_tunnel(host: str, port: int) -> LocalMtlsTunnel:
                key = (host.lower(), port)
                if key not in tunnels:
                    assert cfg.cert_path is not None and cfg.key_uri is not None
                    tunnel = LocalMtlsTunnel(
                        host, port, cert_path=cfg.cert_path, key_uri=cfg.key_uri,
                        openssl_conf=cnf_path, openssl_bin=cfg.openssl_bin,
                        ca_file=cfg.ca_file, timeout=cfg.timeout,
                    )
                    tunnel.__enter__()
                    tunnels[key] = tunnel
                return tunnels[key]

            def live_requester(url: str, headers: dict[str, str], use_mtls: bool) -> httpx.Response:
                parsed = urlsplit(url)
                if use_mtls:
                    tunnel = get_tunnel(parsed.hostname or "", parsed.port or 443)
                    return _send_via_tunnel(tunnel, url, headers, cfg.timeout)
                try:
                    return app_client.get(url, headers={**BROWSER_HEADERS, **headers})
                except httpx.HTTPError as error:
                    cause = error.__cause__ or error.__context__
                    if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(error):
                        raise AuthError(f"Сертификат {parsed.netloc} не прошёл проверку. Укажи TRUETRACK_AUTH_CA.") from None
                    raise AuthError(f"Нет связи с {parsed.netloc}: {error.__class__.__name__}.") from None

            return _run_mtls_flow(cfg, requester=live_requester, keycloak_only=stop_at_kc,
                                  tracker_origin=tracker_origin, journal=journal)
        finally:
            app_client.close()
            for tunnel in tunnels.values():
                tunnel.__exit__(None, None, None)
    finally:
        if temp_cnf is not None:
            try:
                temp_cnf.unlink()
            except OSError:
                pass


# --- Автономный CLI (`python -m truetrack.auth_mtls --json`) -----------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m truetrack.auth_mtls",
        description="Получение сессионных Cookie Keycloak/СберТрека через mTLS с ключом из TPM (OpenSSL 3 + pkcs11-provider).",
    )
    parser.add_argument("--home", default=os.environ.get("TRUETRACK_HOME", str(Path.home() / ".truetrack")),
                        help="Папка TrueTrack с файлом .env (по умолчанию ~/.truetrack)")
    parser.add_argument("--env-file", help="Путь к .env-файлу с переменными TRUETRACK_AUTH_*")
    parser.add_argument("--keycloak-only", action="store_true",
                        help="Остановиться на хосте Keycloak (не уходить на redirect_uri приложения)")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="Вывести итоговый cookie jar одной JSON-строкой {\"cookie_name\": \"value\", ...}")
    args = parser.parse_args(argv)

    env_path = Path(args.env_file).expanduser() if args.env_file else None
    cfg = load_auth_config(Path(args.home).expanduser(), env_file=env_path)
    if not cfg.configured:
        print(f"Ошибка: настройки TRUETRACK_AUTH_* не найдены в {env_path or Path(args.home) / '.env'}.", file=sys.stderr)
        return 2
    if cfg.error:
        print(f"Ошибка конфига: {cfg.error}", file=sys.stderr)
        return 2

    try:
        result = authenticate(cfg, keycloak_only=True if args.keycloak_only else None)
    except AuthError as error:
        print(f"Ошибка аутентификации: {error}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result.cookies, ensure_ascii=False))
    else:
        print(f"OK ({result.source}, режим {result.mode}, шагов {result.hops})")
        print(f"Получено кук: {len(result.cookies)} ({', '.join(sorted(result.cookies))})")
        if result.location:
            print(f"Последний Location: {sanitize_url(result.location)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
