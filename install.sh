#!/usr/bin/env bash
# Установка TrueTrack на Linux без root: сервис работает как systemd --user.
# По образцу install.sh из github.com/errypie/meetbot.
set -Eeuo pipefail

# Не печатаем команду целиком: в аргументах и URL могут быть учётные данные.
trap 'status=$?; printf "Ошибка: install.sh, строка %s, код %s\n" "$LINENO" "$status" >&2' ERR

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_DIR/systemd/user"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/eva-logs"
DEFAULT_PORT=5050
DEFAULT_GIT_BASE="https://github.com/errypie"

usage() {
    cat <<'EOF'
Использование: ./install.sh [параметры]
   или:        wget -qO- https://raw.githubusercontent.com/errypie/truetrack/main/install.sh | bash -s -- [параметры]

Запуск из клона truetrack: сервис ставится из текущей папки, адрес берётся из origin.
Запуск одной командой / отдельным файлом: репозиторий ставится в --root (по умолчанию с GitHub).

  --git-base URL      адрес группы или репозитория truetrack (по умолчанию https://github.com/errypie)
  --root DIR          куда ставить (по умолчанию рядом с truetrack или /home/work/<пользователь>)
  --port PORT         порт веб-интерфейса и API (по умолчанию 5050)
  --python BIN        путь к Python 3.11+ (по умолчанию ищется автоматически)
  --pip-index URL     внутреннее зеркало пакетов pip
  --npm-registry URL  внутреннее зеркало пакетов npm
  --rebuild-web       принудительно пересобрать фронтенд (web/dist) через npm
  --update            обновить репозиторий и зависимости Python (фронт берётся готовый из web/dist)
  --uninstall         остановить и удалить сервис, код и база (~/.truetrack) остаются
  -h, --help          эта справка
EOF
}

say() { printf '\n==> %s\n' "$*"; }
warn() { printf 'Внимание: %s\n' "$*" >&2; }
die() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }

default_root() {
    local work_dir=${1:-/home/work}
    local raw short home_base cand d base low_base low_short
    local matched=() domain_owned=() domain_writable=() owned=()
    raw=$(id -un)
    home_base=$(basename "${HOME%/}")
    short=${raw##*\\}
    short=${short%%@*}

    case "${HOME%/}" in
        "$work_dir"/*)
            if [ -d "$HOME" ] && [ -w "$HOME" ]; then
                printf '%s' "${HOME%/}"
                return 0
            fi ;;
    esac

    for cand in "$raw" "$home_base" "$short"; do
        [ -n "$cand" ] || continue
        if [ -d "$work_dir/$cand" ] && [ -w "$work_dir/$cand" ]; then
            printf '%s' "$work_dir/$cand"
            return 0
        fi
    done

    if [ -d "$work_dir" ]; then
        low_short=$(printf '%s' "$short" | tr '[:upper:]' '[:lower:]')
        for d in "$work_dir"/*/; do
            [ -d "$d" ] && [ -w "$d" ] || continue
            d=${d%/}
            base=${d##*/}
            low_base=$(printf '%s' "$base" | tr '[:upper:]' '[:lower:]')
            if [ -n "$low_short" ] && { [ "${low_base%%@*}" = "$low_short" ] || [ "${low_base##*@}" = "$low_short" ]; }; then
                matched+=("$d")
            fi
            if [[ "$base" =~ ^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+\.[A-Za-z]{2,}$ ]] || \
               [[ "$base" =~ ^[A-Za-z0-9._-]+\.[A-Za-z]{2,}@[A-Za-z0-9._-]+$ ]]; then
                domain_writable+=("$d")
                [ -O "$d" ] && domain_owned+=("$d")
            fi
            [ -O "$d" ] && owned+=("$d")
        done
        if [ "${#matched[@]}" = 1 ]; then
            printf '%s' "${matched[0]}"
        elif [ "${#domain_owned[@]}" = 1 ]; then
            printf '%s' "${domain_owned[0]}"
        elif [ "${#domain_writable[@]}" = 1 ]; then
            printf '%s' "${domain_writable[0]}"
        elif [ "${#owned[@]}" = 1 ]; then
            printf '%s' "${owned[0]}"
        fi
        return 0
    fi
    printf '%s' "$HOME/truetrack-app"
}

PREV_DIR="" PREV_ENV="" PREV_PORT=""
read_installed() {
    local unit=$UNIT_DIR/truetrack.service
    [ -f "$unit" ] || return 0
    PREV_DIR=$(sed -n 's/^WorkingDirectory=//p' "$unit" | head -n 1)
    PREV_ENV=$(sed -n 's/^EnvironmentFile=-\{0,1\}//p' "$unit" | head -n 1)
    PREV_ENV=${PREV_ENV%/*}
    PREV_PORT=$(python3 - "$unit" <<'PY' || true
import shlex, sys
line = next((l[len("ExecStart="):] for l in open(sys.argv[1], encoding="utf-8") if l.startswith("ExecStart=")), "")
try:
    args = [a.replace("%%", "%").replace("$$", "$") for a in shlex.split(line)]
except ValueError:
    args = []
i = args.index("--port") + 1 if "--port" in args else len(args)
print(args[i] if i < len(args) else "")
PY
)
}

unit_quote() {
    local s=$1
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//%/%%}
    s=${s//\$/\$\$}
    printf '"%s"' "$s"
}

env_line() {
    local s=$2
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    printf '%s="%s"\n' "$1" "$s"
}

check_systemd() {
    command -v systemctl >/dev/null || die "нужен Linux с systemd"
    export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    systemctl --user show-environment >/dev/null 2>&1 ||
        die "systemd --user недоступен. Запустите скрипт в обычном входе в систему, а не через su или sudo"
}

find_python311() {
    local cand
    for cand in ${PYTHON_BIN:+"$PYTHON_BIN"} python3 python3.13 python3.12 python3.11; do
        [ -n "$cand" ] || continue
        if command -v "$cand" >/dev/null 2>&1; then
            if "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
                command -v "$cand"
                return 0
            fi
        fi
    done
    die "для truetrack нужен Python 3.11 или новее (укажите --python /путь/к/python3.11)"
}

start_credential_cache() {
    GIT_OPTS=()
    if [ -z "$(git config --get-all credential.helper || true)" ]; then
        GIT_OPTS=(-c "credential.helper=cache --timeout=900")
        trap 'git credential-cache exit >/dev/null 2>&1 || true' EXIT
    fi
}

fetch_repo() {
    local name=$1 dir=$2
    if [ -d "$dir/.git" ]; then
        if [ "$UPDATE" = 1 ]; then
            say "Обновляю $name"
            git ${GIT_OPTS[@]+"${GIT_OPTS[@]}"} -C "$dir" pull --ff-only
        fi
    elif [ -e "$dir" ]; then
        die "$dir уже существует, но это не git-репозиторий"
    else
        [ -n "$GIT_BASE" ] || die "не знаю, откуда скачать $name: укажите --git-base"
        say "Скачиваю $name"
        git ${GIT_OPTS[@]+"${GIT_OPTS[@]}"} clone "$GIT_BASE/$name.git" "$dir"
    fi
}

make_venv() {
    local py=$1 venv=$2
    if [ -x "$venv/bin/python" ]; then
        if "$venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            return
        fi
        warn "пересоздаю $venv на Python 3.11+"
        rm -rf "$venv"
    fi
    say "Создаю окружение Python ($py)"
    "$py" -m venv "$venv" >/dev/null 2>&1 && return
    rm -rf "$venv"
    "$py" -m pip install --user virtualenv && "$py" -m virtualenv "$venv" ||
        die "не удалось создать окружение: нет python3-venv и virtualenv"
}

build_web() {
    local web_dir=$1
    if [ -f "$web_dir/dist/index.html" ] && [ "$REBUILD_WEB" != 1 ]; then
        echo "Использую заранее собранный фронтенд: $web_dir/dist (npm не требуется)"
        return 0
    fi
    command -v npm >/dev/null || die "нужен Node.js / npm для сборки фронтенда truetrack (web/dist)"
    say "Собираю фронтенд TrueTrack (npm ci && npm run build)"
    (
        cd "$web_dir"
        npm ci --no-audit --no-fund
        npm run build
    )
    [ -f "$web_dir/dist/index.html" ] || die "сборка фронтенда не создала $web_dir/dist/index.html"
}

write_env() {
    mkdir -p "$ENV_DIR"
    chmod 700 "$ENV_DIR"
    local name value bypass
    (
        umask 077
        {
            echo "# Создаётся install.sh и перезаписывается при каждом запуске. Свои значения пишите в local.env."
            env_line PATH "$PATH"
            for name in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy NODE_EXTRA_CA_CERTS SSL_CERT_FILE REQUESTS_CA_BUNDLE; do
                value=${!name:-}
                [ -z "$value" ] || env_line "$name" "$value"
            done
            bypass=${NO_PROXY:-${no_proxy:-}}
            case ",$bypass," in *,127.0.0.1,*) ;; *) bypass="${bypass:+$bypass,}127.0.0.1" ;; esac
            case ",$bypass," in *,localhost,*) ;; *) bypass="${bypass:+$bypass,}localhost" ;; esac
            env_line NO_PROXY "$bypass"
            env_line no_proxy "$bypass"
        } > "$ENV_DIR/install.env"
        if [ ! -e "$ENV_DIR/local.env" ]; then
            cat > "$ENV_DIR/local.env" <<'ENV'
# Свои переменные окружения для truetrack: ИМЯ="значение"
# TRUETRACK_HOME="/home/work/user/.truetrack"
ENV
        fi
    )
}

systemd_log_mode() {
    local ver
    ver=$(systemctl --version 2>/dev/null | head -n 1 | sed -n 's/^systemd \([0-9][0-9]*\).*/\1/p')
    if [ -n "$ver" ] && [ "$ver" -lt 240 ]; then
        printf 'file'
    else
        printf 'append'
    fi
}

write_unit() {
    local python=$1 tt_dir=$2 port=$3
    local log_mode log_file
    mkdir -p "$UNIT_DIR" || die "нет прав на $UNIT_DIR: systemd --user читает сервисы только оттуда"
    mkdir -p "$LOG_DIR"
    chmod 700 "$LOG_DIR"
    log_mode=$(systemd_log_mode)
    log_file="$LOG_DIR/truetrack.log"

    cat > "$UNIT_DIR/truetrack.service" <<EOF
[Unit]
Description=truetrack — локальный разбор релизов СберТрека и Jira

[Service]
WorkingDirectory=$tt_dir
EnvironmentFile=$ENV_DIR/install.env
EnvironmentFile=-$ENV_DIR/local.env
Environment=PYTHONUNBUFFERED=1
ExecStart=$(unit_quote "$python") -m truetrack --port $port
StandardOutput=$log_mode:$log_file
StandardError=$log_mode:$log_file
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077

[Install]
WantedBy=default.target
EOF
}

wait_port() {
    local python=$1 port=$2
    "$python" - "$port" <<'PY'
import socket, sys, time
for _ in range(40):
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[1])), 1).close()
        sys.exit(0)
    except OSError:
        time.sleep(0.5)
sys.exit(1)
PY
}

uninstall() {
    check_systemd
    systemctl --user disable --now truetrack.service 2>/dev/null || true
    rm -f "$UNIT_DIR/truetrack.service"
    systemctl --user daemon-reload
    say "Сервис truetrack.service удалён. Код и база (~/.truetrack) остались на месте"
}

main() {
    GIT_BASE="" ROOT="" PORT="" PYTHON_BIN="" UPDATE=0 REBUILD_WEB=0
    while [ $# -gt 0 ]; do
        case $1 in
            --git-base|--root|--port|--python|--pip-index|--npm-registry)
                [ $# -ge 2 ] || die "для $1 нужно значение"
                case $1 in
                    --git-base)
                        GIT_BASE=${2%/}
                        GIT_BASE=${GIT_BASE%/truetrack.git}
                        GIT_BASE=${GIT_BASE%/truetrack} ;;
                    --root) ROOT=$2 ;;
                    --port) PORT=$2 ;;
                    --python) PYTHON_BIN=$2 ;;
                    --pip-index) export PIP_INDEX_URL=$2 ;;
                    --npm-registry) export NPM_CONFIG_REGISTRY=$2 ;;
                esac
                shift 2 ;;
            --rebuild-web) REBUILD_WEB=1; shift ;;
            --update) UPDATE=1; shift ;;
            --uninstall) uninstall; return ;;
            -h|--help) usage; return ;;
            *) usage >&2; die "неизвестный параметр $1" ;;
        esac
    done

    say "Проверяю окружение для установки truetrack"
    [ "$(id -u)" != 0 ] || die "запускайте без sudo: root не нужен"
    check_systemd
    command -v git >/dev/null || die "нужен git"
    local py_bin
    py_bin=$(find_python311)

    local self_dir="" tt_dir origin
    if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]:-}" ]; then
        self_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    fi
    read_installed
    if [ -n "$PREV_DIR" ] && [ -f "$PREV_DIR/backend/truetrack/__main__.py" ] && [ -z "$ROOT" ]; then
        tt_dir=$PREV_DIR
        ROOT=$(dirname "$PREV_DIR")
        if [ -n "$self_dir" ] && [ "$self_dir" != "$PREV_DIR" ]; then
            echo "Сервис работает из $PREV_DIR — обновляю его, а не копию в $self_dir"
        fi
        PORT=${PORT:-$PREV_PORT}
        origin=$(git -C "$tt_dir" remote get-url origin 2>/dev/null || true)
        GIT_BASE=${GIT_BASE:-${origin%/*}}
    elif [ -n "$self_dir" ] && [ -f "$self_dir/backend/truetrack/__main__.py" ]; then
        tt_dir=$self_dir
        ROOT=${ROOT:-$(dirname "$self_dir")}
        origin=$(git -C "$self_dir" remote get-url origin 2>/dev/null || true)
        GIT_BASE=${GIT_BASE:-${origin%/*}}
    else
        ROOT=${ROOT:-$(default_root)}
        [ -n "$ROOT" ] || die "не понял, какая папка в /home/work ваша: укажите --root /home/work/<папка>"
        tt_dir=$ROOT/truetrack
        GIT_BASE=${GIT_BASE:-$DEFAULT_GIT_BASE}
    fi

    PORT=${PORT:-$DEFAULT_PORT}
    case $PORT in
        ''|*[!0-9]*) die "порт должен быть числом: $PORT" ;;
    esac
    [ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || die "порт должен быть от 1024 до 65535: $PORT"

    mkdir -p "$ROOT" || die "нет прав на $ROOT: укажите --root с папкой, куда вы можете писать"
    ROOT=$(cd "$ROOT" && pwd)
    ENV_DIR=$ROOT/truetrack-config
    if [ "$tt_dir" = "$PREV_DIR" ]; then
        ENV_DIR=${PREV_ENV:-$ENV_DIR}
    fi
    echo "Код: $tt_dir"
    echo "Окружение: $ENV_DIR/local.env"

    start_credential_cache
    fetch_repo truetrack "$tt_dir"

    local venv=$tt_dir/backend/.venv
    make_venv "$py_bin" "$venv"
    say "Ставлю зависимости Python (backend)"
    "$venv/bin/python" -m pip install --quiet --no-cache-dir -e "$tt_dir/backend"

    build_web "$tt_dir/web"

    say "Настраиваю systemd --user"
    write_env
    write_unit "$venv/bin/python" "$tt_dir" "$PORT"
    systemctl --user daemon-reload
    systemctl --user enable truetrack.service
    systemctl --user restart truetrack.service

    wait_port "$venv/bin/python" "$PORT" ||
        die "truetrack не запустился. Журнал: journalctl --user -u truetrack -n 50"

    cat <<EOF

Готово.
  truetrack: http://127.0.0.1:$PORT
  Код:       $tt_dir
  База:      \${TRUETRACK_HOME:-~/.truetrack}/truetrack.sqlite3
  Окружение: $ENV_DIR/local.env

Журнал:    journalctl --user -u truetrack -f
Состояние: systemctl --user status truetrack
EOF
}

main "$@"
