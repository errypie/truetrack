# TrueTrack 2

Локальный разбор релизов СберТрека: дашборд готовности, список с группировкой, доска по статусам,
сравнение снимков и анализ карточек в GigaCode. Написан с нуля; из первой версии
(`~/sbertrack-ui-ai`) взяты только контракты API СберТрека и GigaCode.

- `backend/` — Python 3.11+, FastAPI. JSON API, клиент СберТрека, SQLite, журнал запросов.
- `web/` — React + Vite + Tailwind, оформление как в tg-planner, раскладка под десктоп.

## Запуск

```bash
cd web && npm ci && npm run build && cd ..
cd backend
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m truetrack --port 5050
```

Открой <http://127.0.0.1:5050>. Без настроек включается деморежим: релиз `DEMO-42`, 37 задач и два снимка
(неделю назад и сейчас). «Обновить из СберТрека» в демо создаёт третий снимок с изменениями.

Рабочий режим:

```bash
.venv/bin/python -m truetrack --origin https://tracker.example --tenant default [--ca-file ca.pem]
```

Адрес, tenant и путь к PEM-файлу корпоративного CA можно задать в «Настройках» — они сохранятся в базе. `--ca-file` при запуске важнее сохранённого пути. Cookie вставляется в интерфейсе
(DevTools → Network → успешный запрос к API → Request Headers → Cookie) и хранится только в памяти.
HTTP 401 сбрасывает Cookie. Токен GigaCode тоже хранится только в памяти.

База: `~/.truetrack/truetrack.sqlite3` (папку меняет `--home` или `TRUETRACK_HOME`). Каждая загрузка
релиза — новый снимок; снимки привязаны к адресу СберТрека и tenant.

## Зависимости фронтенда

Корпоративный файрвол не пропускает только что вышедшие версии пакетов npm. Поэтому версии в
`web/package.json` закреплены точно, а `package-lock.json` собран только из пакетов, вышедших
не позже чем за две недели до сборки. На рабочей машине ставьте зависимости через `npm ci`, а не `npm install`.
Обновление зависимостей (дата — примерно две недели назад):

```bash
cd web && rm -rf node_modules package-lock.json && npm install --before=2026-11-19
```

## Разработка

```bash
cd backend && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest
cd web && npm run typecheck && npm test
cd web && npm run dev   # http://127.0.0.1:5173, /api проксируется на 5050
```

## Контракты СберТрека

1. `POST /swtr/rest/api/unit/v1/link/find` — связи релиза. Тело `{"unitId", "type": [], "page": {"page": {"page", "size": 20}}}`.
   Начинаем со страницы 1; если после последней страницы получено меньше `totalElements`, дозапрашиваем
   страницу 0. Продолжение — по `hasNext`, иначе по неполной странице. Ключи — из `source`/`destination`
   и родственных полей. Связи с `deleted: true` пропускаются.
2. `POST /swtr/rest/api/unit/v3/find` — карточки пачками по 20: `{"page": {"page": 0, "size": 20},
   "attributes": [...], "calculatedAttributes": [], "filters": {"units": [...]}}`. Ключ — `unit.code`,
   тип — `unit.suit`, описание — `descriptionPlain`, атрибуты — `attributes[].attribute.code`
   (`assigned_to`, `premigration_author`, `br_jira`, `fixversion`, …).

Реальных образцов ответов нет, поэтому разбор терпим к вариантам формы (`backend/truetrack/parsing.py`).
Если что-то не распознаётся, ошибка ссылается на «Журнал»: там виден ответ с замаскированными секретами.

Статусы СберТрека сводятся в группы «К работе / В работе / Проверка / Готово / Другое» по ключевым
словам (`STATUS_GROUPS` в `parsing.py`). Если реальные статусы попадают не туда — поправь список.

## Локальный API

Все изменяющие запросы требуют заголовок `X-TrueTrack: 1`; сервер принимает только Host `127.0.0.1`/`localhost`.

| Адрес | Что делает |
| --- | --- |
| `GET /api/status` | режим, подключение, есть ли Cookie, адрес GigaCode |
| `PUT /api/tracker` `{origin, tenant}` · `DELETE` | подключить СберТрек · вернуться в демо |
| `PUT /api/tracker/cookie` `{cookie}` · `DELETE` | задать · удалить Cookie |
| `GET /api/releases` | релизы и их снимки |
| `POST /api/releases/load` `{release, refresh}` | открыть сохранённый или загрузить новый снимок |
| `GET /api/snapshots/{id}` | задачи снимка |
| `GET /api/compare?base=&target=` | добавленные, убранные, изменённые задачи |
| `GET/PUT /api/prompts`, `DELETE /api/prompts/{name}` | промпты |
| `PUT /api/gigacode` `{base, token?, clearToken?}` | адрес и токен GigaCode |
| `POST /api/runs` `{snapshotId, prompt, keys?}` · `GET /api/runs[/{id}]` | анализ и отчёты |
| `POST /api/runs/{id}/resume` · `POST /api/runs/{id}/stop` | продолжить с места остановки · остановить |
| `GET /api/journal?after=` | журнал запросов |

## Анализ в GigaCode

Каждая карточка — отдельный запрос `POST {base}/chat/completions`. К промпту из настроек всегда
дописывается контракт ответа (`CONTRACT` в `backend/truetrack/analysis.py`): только JSON

```json
{"severity": "critical|high|medium|low|info", "summary": "…", "rationale": "почему такая оценка",
 "risks": ["…"], "recommendations": ["…"], "questions": ["вопросы команде"]}
```

Данные карточки передаются между маркерами `<<<CARD` и `CARD>>>`. Если ответ не разобрался как JSON,
GigaCode один раз просят исправить формат. Синонимы оценки («критично», `mid`, `minor`…) приводятся к шкале.

- Ответ сохраняется сразу после получения. Плохой ответ по одной карточке отмечается ошибкой, запуск идёт дальше.
- GigaCode недоступен, таймаут, 429 или 5xx — три повтора (5, 15, 30 с), затем запуск встаёт на **паузу**.
  401/403 — пауза сразу. Перезапуск TrueTrack тоже переводит идущий запуск на паузу.
- «Продолжить» отправляет только карточки без ответа или с ошибкой, с тем же текстом промпта.
  «Остановить» прерывает запуск после текущей карточки.
- В отчёте: фильтр по оценке, обоснование, риски, рекомендации, вопросы команде и «Скопировать вопросы» (Markdown).

## Следующий этап: Jira

Jira Server/Data Center, Personal Access Token (`Authorization: Bearer`). Задачи СберТрека уже несут
`jiraKeys` из атрибута `br_jira`. План: клиент `backend/truetrack/jira.py`, получение историй, связанных
с релизом, и их карточек; токен — в памяти или в `.env`, не в репозитории.
