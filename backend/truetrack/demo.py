"""Вымышленный СберТрек для деморежима. Отвечает в том же формате, что и настоящий API,
поэтому демо проходит через тот же разбор. Три состояния релиза позволяют проверить сравнение."""
import json
import re
import random

from .parsing import LINK_FIND, UNIT_FIND

DEMO_RELEASE = "DEMO-42"
# Несколько релизов разных систем — чтобы было видно группировку по коду (UVZ, KALITA…).
DEMO_RELEASES = (DEMO_RELEASE, "UVZ-1207", "UVZ-1311", "KALITA-88")
DEMO_ORIGIN = "https://demo.truetrack.local"

PEOPLE = ["Анна Волкова", "Илья Петров", "Мария Соколова", "Дмитрий Орлов", "Екатерина Лебедева", "Павел Морозов"]
KINDS = [("story", "История"), ("story", "История"), ("defect", "Дефект"), ("task", "Задача")]
STATUSES = ["Открыт", "В работе", "На проверке", "Тестирование", "Готово"]
PRIORITIES = ["Высокий", "Средний", "Средний", "Низкий"]
TOPICS = [
    "Ролевой доступ к настройкам команды", "Событие смены роли в журнале", "Срок хранения событий аудита",
    "Устаревший список ролей в отчёте", "Чек-лист приёмки релиза", "Уведомления о смене владельца",
    "Часовой пояс в выгрузке аудита", "Видимость отчётов по ролям", "Импорт пользователей из CSV",
    "Ограничение частоты запросов API", "Пагинация в списке проектов", "Поиск по вложениям",
    "Двухфакторный вход для администраторов", "Экспорт задач в Excel", "Тёмная тема в веб-клиенте",
    "Падение при пустом фильтре", "Дубли в истории изменений", "Медленная загрузка дашборда",
    "Права на архивные проекты", "Шаблоны уведомлений", "Массовое изменение статуса",
    "Метрики времени ответа", "Миграция справочника отделов", "Ссылки на задачи в комментариях",
    "Сброс пароля по почте", "Аудит выдачи токенов", "Лимит размера вложений", "Сортировка по приоритету",
    "Неверный счётчик непрочитанных", "Подсветка просроченных задач", "Webhook при закрытии задачи",
    "Журнал входов в систему", "Кэш справочников на клиенте", "Локализация дат в отчётах",
    "Обрезается длинное название релиза", "Проверка прав при экспорте", "Резервная копия настроек",
    "Фильтр по исполнителю в API", "Отписка от уведомлений", "Ошибка 500 при пустом описании",
]


def _base_tasks() -> dict[str, dict]:
    rnd = random.Random(42)
    tasks = {}
    for index, title in enumerate(TOPICS[:36], start=101):
        category, kind = rnd.choice(KINDS)
        if any(w in title.lower() for w in ("падение", "ошибка", "дубли", "неверный", "обрезается", "медленная", "устаревший")):
            category, kind = "defect", "Дефект"
        key = f"DEMO-{index}"
        tasks[key] = {
            "code": key, "kind": kind, "category": category, "summary": title,
            "status": rnd.choices(STATUSES, weights=[3, 4, 2, 2, 5])[0],
            "priority": rnd.choice(PRIORITIES),
            "assignee": None if index % 11 == 0 else rnd.choice(PEOPLE),
            "author": rnd.choice(PEOPLE),
            "created": f"2026-{rnd.randint(9, 11):02d}-{rnd.randint(1, 28):02d}",
            "jira": f"JRA-{2000 + index}" if category == "story" and index % 3 else "",
            "rev": 0,
        }
    return tasks


def demo_state(variant: int) -> dict[str, dict]:
    """0 — неделю назад, 1 — сейчас, 2 — после «Обновить». Каждое следующее состояние продвигает задачи."""
    tasks = _base_tasks()
    keys = list(tasks)
    for step in range(1, variant + 1):
        rnd = random.Random(step)
        for key in rnd.sample(keys, 9):
            if key in tasks:
                current = STATUSES.index(tasks[key]["status"])
                tasks[key]["status"] = STATUSES[min(current + rnd.randint(1, 2), len(STATUSES) - 1)]
        for key in rnd.sample(keys, 2):
            if key in tasks:
                tasks[key]["assignee"] = rnd.choice(PEOPLE)
        for key in rnd.sample(keys, 4):
            if key in tasks:
                tasks[key]["rev"] += 1
        tasks.pop(keys[step * 5], None)
        for extra in range(2):
            title = TOPICS[36 + (step - 1) * 2 + extra]
            key = f"DEMO-{200 + step * 10 + extra}"
            tasks[key] = {
                "code": key, "kind": "Дефект" if extra else "История", "category": "defect" if extra else "story",
                "summary": title, "status": "Открыт", "priority": "Высокий" if extra else "Средний",
                "assignee": PEOPLE[(step + extra) % len(PEOPLE)], "author": PEOPLE[0],
                "created": "2026-12-0" + str(step), "jira": "", "rev": 0,
            }
    return tasks


ROLES = ["администратор команды", "аудитор", "владелец проекта", "сотрудник поддержки", "пользователь"]
DATA = ["персональные данные сотрудников", "журнал действий", "токены доступа", "настройки ролей", "вложения задач"]


def description(task: dict) -> str:
    """Правдоподобное описание с ссылками и упоминаниями задач; rev меняет текст между снимками."""
    rnd = random.Random(task["code"])
    number = int(task["code"].rsplit("-", 1)[1])
    rev = task.get("rev", 0)
    wiki = f"https://confluence.demo.local/display/SEC/{task['code']}"
    related = f"DEMO-{101 + (number * 7) % 36}"
    if task["category"] == "defect":
        lines = [
            f"{task['summary']}.",
            "",
            "Шаги воспроизведения:",
            "1. Войти под учётной записью с ролью «Аудитор».",
            f"2. Открыть раздел и выполнить действие из описания ({related}).",
            "3. Обновить страницу.",
            "",
            "Ожидаемо: операция выполняется, в журнале появляется событие.",
            "Фактически: " + ("ошибка 500, событие не записывается." if rev == 0 else
                              "ошибка 500, событие записывается дважды; в логе виден идентификатор сессии."),
            "",
            f"Логи: https://grafana.demo.local/d/api?var-task={task['code']}",
        ]
    else:
        # Все случайные выборы — заранее и в одном порядке, чтобы rev менял только то, что должен.
        role, author, extra_role = rnd.choice(ROLES), rnd.choice(ROLES), rnd.choice(ROLES)
        hidden, touched = rnd.choice(DATA), rnd.choice(DATA)
        criteria = [
            f"Доступ есть только у роли «{role}»; остальные получают 403.",
            "Изменения пишутся в журнал аудита с автором и временем.",
            f"В логи и выгрузки в открытом виде не попадают: {hidden}.",
        ]
        if rev >= 1:
            criteria[0] = f"Доступ есть у ролей «{extra_role}» и «администратор команды»; остальные получают 403."
            criteria.append("Выгрузка доступна через публичный API с токеном.")
        if rev >= 2:
            criteria.append("Срок хранения записей — 180 дней, затем удаление.")
        lines = [
            f"Как {author}, я хочу: {task['summary'].lower()}, чтобы не терять контроль над изменениями.",
            "",
            f"Контекст: затрагивает {touched}. Требования ИБ — {wiki}",
            "",
            "Критерии приёмки:",
            *[f"- {c}" for c in criteria],
            "",
            f"Связано с {related}. Макет: https://figma.demo.local/file/{number}",
        ]
    return "\n".join(lines)


def _unit(task: dict) -> dict:
    attributes = [{"attribute": {"code": "premigration_author", "name": "Автор"}, "value": task["author"]}]
    if task["assignee"]:
        first, last = task["assignee"].split()
        attributes.append({"attribute": {"code": "assigned_to", "name": "Исполнитель"},
                           "value": {"lastName": last, "firstName": first}})
    if task["jira"]:
        attributes.append({"attribute": {"code": "br_jira", "name": "BR Jira"}, "valueAsString": task["jira"]})
    attributes.append({"attribute": {"code": "fixversion", "name": "Fix version"}, "valueAsString": "2026.12"})
    return {
        "unit": {
            "code": task["code"],
            "suit": {"code": task["category"], "name": task["kind"]},
            "summary": task["summary"],
            "status": {"name": task["status"]},
            "priority": {"name": task["priority"]},
            "createdAt": task["created"] + "T10:00:00Z",
            "descriptionPlain": description(task),
        },
        "attributes": attributes,
    }


class DemoTracker:
    origin = DEMO_ORIGIN
    tenant = "demo"
    cookie = "demo"

    def __init__(self, journal, variant: int = 1):
        self.journal = journal
        self.variant = variant

    def unit_url(self, key: str) -> str | None:
        return None

    def post(self, path: str, body: dict, release: str):
        number = self.journal.add("Демо", f"POST {path}", body=json.dumps(body, ensure_ascii=False, indent=2))
        payload = self._answer(path, body)
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        self.journal.add("Демо", f"Ответ #{number} · HTTP 200 (имитация)", body=text[:12000])
        return payload

    def _answer(self, path: str, body: dict):
        tasks = demo_state(self.variant)
        if path == LINK_FIND:
            release = body.get("unitId", DEMO_RELEASE)
            keys = list(tasks)
            if release != DEMO_RELEASE:  # другие релизы демо — свой воспроизводимый поднабор задач
                rnd = random.Random(release)
                base = set(rnd.sample(sorted(_base_tasks()), rnd.randint(12, 20)))
                keys = [k for k in keys if k in base or (k not in _base_tasks() and random.Random(release + k).random() < 0.5)]
            page = body["page"]["page"]["page"]
            chunk = keys[(page - 1) * 20: page * 20] if page >= 1 else []
            return {"items": [{"sourceUnitId": release, "targetUnitId": k} for k in chunk],
                    "totalElements": len(keys), "hasNext": page * 20 < len(keys)}
        if path == UNIT_FIND:
            return {"items": [_unit(tasks[k]) for k in body["filters"]["units"] if k in tasks]}
        raise AssertionError(path)


# --- Jira для деморежима ------------------------------------------------------

DEMO_JIRA_BASE = "https://jira.demo.truetrack.local"
JIRA_ONLY = ["Хранение токенов интеграции в секрет-хранилище", "Маскирование ПДн в логах шлюза",
             "Обновление библиотеки разбора XML", "Ротация ключей подписи вебхуков"]
JIRA_STATUSES = [("Open", "new"), ("In Progress", "indeterminate"), ("Code Review", "indeterminate"),
                 ("Resolved", "done"), ("Closed", "done")]


def _jira_raw(key: str, title: str) -> dict:
    rnd = random.Random(key)
    status, category = rnd.choice(JIRA_STATUSES)
    other = f"JRA-{rnd.randint(2101, 2136)}"
    person = lambda: {"name": "u" + str(rnd.randint(100, 999)), "displayName": rnd.choice(PEOPLE)}
    description = (
        f"h3. Бизнес-требование\n{title}: пользователь должен работать только со своими данными.\n\n"
        "h3. Требования ИБ\n"
        f"* Проверка прав на сервере для каждого запроса\n* Событие в журнал аудита: {rnd.choice(['изменение', 'чтение', 'выгрузка'])}\n"
        "* Без ПДн в логах\n\n"
        f"Архитектура: [страница в Confluence|https://confluence.demo.truetrack.local/pages/{rnd.randint(1000, 9999)}]\n"
        "{noformat}\nPOST /api/v2/settings  -> 403 для роли viewer\n{noformat}")
    return {"key": key, "fields": {
        "summary": title, "issuetype": {"name": "Story"}, "status": {"name": status, "statusCategory": {"key": category}},
        "priority": {"name": rnd.choice(["Major", "Critical", "Minor"])}, "assignee": person(), "reporter": person(),
        "created": "2026-10-1%dT09:00:00.000+0300" % rnd.randint(0, 9), "updated": "2026-12-0%dT12:30:00.000+0300" % rnd.randint(1, 3),
        "resolution": {"name": "Done"} if category == "done" else None,
        "fixVersions": [{"name": "2026.12"}], "labels": rnd.sample(["security", "pdn", "audit", "api", "ui"], 2),
        "components": [{"name": rnd.choice(["Шлюз", "Веб-клиент", "Отчёты"])}],
        "description": description,
        "issuelinks": [{"type": {"name": "Relates", "inward": "relates to", "outward": "relates to"},
                        "outwardIssue": {"key": other, "fields": {"summary": "Смежная доработка", "status": {"name": "Open"}, "issuetype": {"name": "Task"}}}}],
        "comment": {"total": 2, "comments": [
            {"author": person(), "created": "2026-12-01T10:00:00.000+0300", "body": "Уточнили с архитектором: роль viewer только читает."},
            {"author": person(), "created": "2026-12-02T15:20:00.000+0300", "body": "Добавлены автотесты на 403, см. [MR|https://git.demo.truetrack.local/mr/42]."}]},
    }}


class DemoJira:
    """Вымышленная Jira: карточки для ключей JRA-* из демо-задач и пара историй «только в Jira»."""
    demo = True
    base = DEMO_JIRA_BASE

    def __init__(self, journal):
        self.journal = journal

    def close(self) -> None:
        pass

    def _titles(self) -> dict[str, str]:
        titles = {t["jira"]: t["summary"] for t in _base_tasks().values() if t["jira"]}
        titles.update({f"JRA-{3001 + i}": title for i, title in enumerate(JIRA_ONLY)})
        return titles

    def myself(self) -> dict:
        self.journal.add("Демо", "Jira GET /rest/api/2/myself (имитация)")
        return {"name": "demo", "displayName": "Демо-пользователь"}

    def issues(self, keys: list[str]) -> dict[str, dict]:
        from .jira import missing_issue, normalize_issue
        self.journal.add("Демо", f"Jira: карточки {len(keys)} задач (имитация)")
        titles = self._titles()
        return {k: normalize_issue(_jira_raw(k, titles[k]), self.base) if k in titles else missing_issue(k, self.base) for k in keys}

    def release(self, key: str):
        """Релизы демо есть и в Jira: карточка релиза связана с задачами JRA-* и парой задач «только в Jira»."""
        from .jira import normalize_issue
        self.journal.add("Демо", f"Jira GET /rest/api/2/issue/{key} (имитация)")
        if key not in DEMO_RELEASES:
            return None
        titles = self._titles()
        keys = [k for k in sorted(titles) if random.Random(key + k).random() < 0.6] + [f"JRA-{2200 + i}" for i in range(2)]
        raw = _jira_raw(key, f"Релиз {key}")
        raw["fields"]["issuetype"] = {"name": "Release"}
        return normalize_issue(raw, self.base), keys

    def search(self, jql: str, limit: int = 500) -> list[dict]:
        from .jira import normalize_issue
        self.journal.add("Демо", f"Jira JQL: {jql} (имитация)")
        titles = self._titles()
        if text := re.match(r'^text ~ "([^"]*)"', jql):
            words = text.group(1).lower().split()
            hits = [normalize_issue(_jira_raw(k, titles[k]), self.base) for k in sorted(titles)]
            return [i for i in hits if all(w in f"{i['summary']} {i['description']} {' '.join(i['labels'])}".lower() for w in words)][:limit]
        release = (re.findall(r"[A-Z][A-Z0-9_]*-\d+", jql) or [DEMO_RELEASE])[0]
        titles = self._titles()
        keys = [k for k in sorted(titles) if k.startswith("JRA-2") and random.Random(release + k).random() < 0.7]
        keys += [k for k in sorted(titles) if k.startswith("JRA-3") and random.Random(release + k).random() < 0.6]
        return [normalize_issue(_jira_raw(k, titles[k]), self.base) for k in keys]
