"""Вымышленный СберТрек для деморежима. Отвечает в том же формате, что и настоящий API,
поэтому демо проходит через тот же разбор. Три состояния релиза позволяют проверить сравнение."""
import json
import random

from .parsing import LINK_FIND, UNIT_FIND

DEMO_RELEASE = "DEMO-42"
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
        tasks.pop(keys[step * 5], None)
        for extra in range(2):
            title = TOPICS[36 + (step - 1) * 2 + extra]
            key = f"DEMO-{200 + step * 10 + extra}"
            tasks[key] = {
                "code": key, "kind": "Дефект" if extra else "История", "category": "defect" if extra else "story",
                "summary": title, "status": "Открыт", "priority": "Высокий" if extra else "Средний",
                "assignee": PEOPLE[(step + extra) % len(PEOPLE)], "author": PEOPLE[0],
                "created": "2026-12-0" + str(step), "jira": "",
            }
    return tasks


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
            "descriptionPlain": f"{task['summary']}. Описание вымышленной задачи для проверки интерфейса.",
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
        tasks = demo_state(self.variant) if body.get("unitId", DEMO_RELEASE) == DEMO_RELEASE else {}
        if path == LINK_FIND:
            keys = list(tasks)
            page = body["page"]["page"]["page"]
            chunk = keys[(page - 1) * 20: page * 20] if page >= 1 else []
            return {"items": [{"sourceUnitId": DEMO_RELEASE, "targetUnitId": k} for k in chunk],
                    "totalElements": len(keys), "hasNext": page * 20 < len(keys)}
        if path == UNIT_FIND:
            tasks = demo_state(self.variant)
            return {"items": [_unit(tasks[k]) for k in body["filters"]["units"] if k in tasks]}
        raise AssertionError(path)
