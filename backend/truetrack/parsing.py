"""Разбор ответов СберТрека.

Реальных образцов ответов нет, поэтому разбор терпим к вариантам: список записей ищется по
нескольким известным путям, ключи задач — по нескольким именам полей. Контракт взят из
первой версии TrueTrack: unit.code — ключ, unit.suit — тип, descriptionPlain — описание,
attributes[].attribute.code — код атрибута.
"""
import re
from typing import Any, Callable

LINK_FIND = "/swtr/rest/api/unit/v1/link/find"
UNIT_FIND = "/swtr/rest/api/unit/v3/find"
ATTRIBUTES = ("autotest_owner", "premigration_author", "br_st", "br_jira", "owner", "assigned_to", "fixversion")
PAGE_SIZE = 20
MAX_PAGES = 100
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}-[0-9]{1,20}", re.ASCII)

LINK_LIST_PATHS = ("", "items", "links", "content", "data", "result",
                   "data.items", "data.links", "data.content", "result.items", "result.content", "page.content")
UNIT_LIST_PATHS = ("", "items", "units", "issues", "content", "data", "result",
                   "data.items", "data.units", "data.content", "result.items", "result.content", "page.content")
LINK_FIELDS = ("source", "destination", "target", "sourceUnit", "targetUnit", "sourceUnitId", "targetUnitId",
               "sourceUnitCode", "targetUnitCode", "from", "to", "fromUnitId", "toUnitId",
               "linkedUnit", "linkedUnitId", "unit", "unitId")

CATEGORIES = {
    "story": "story", "user story": "story", "история": "story", "стори": "story",
    "bug": "defect", "defect": "defect", "дефект": "defect", "ошибка": "defect",
    "task": "task", "задача": "task", "подзадача": "task", "sub-task": "task", "subtask": "task",
}

# Порядок проверки важен: «не готово» должно попасть в todo раньше, чем «готово» в done.
STATUS_GROUPS = (
    ("todo", ("не готов", "не начат", "нов", "открыт", "open", "backlog", "бэклог", "to do", "todo", "создан", "анализ")),
    ("done", ("готов", "done", "закрыт", "closed", "выполнен", "resolved", "решен", "решён", "завершен", "завершён",
              "released", "внедрен", "внедрён", "отменен", "отменён", "cancel")),
    ("review", ("провер", "review", "тест", "test", "qa", "приемк", "приёмк", "согласов", "ревью")),
    ("progress", ("в работе", "progress", "разработ", "исправл", "doing", "development", "реализ")),
)


class ParseError(Exception):
    pass


def read_path(value: Any, path: str) -> Any:
    for part in path.split(".") if path else ():
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def read_list(payload: Any, paths: tuple[str, ...], operation: str) -> list:
    for path in paths:
        rows = read_path(payload, path)
        if isinstance(rows, list):
            return rows
    raise ParseError(f"{operation}: в ответе не найден список записей. Ответ виден в журнале.")


def reference_key(value: Any) -> str | None:
    candidates = [value]
    if isinstance(value, dict):
        candidates = [value.get(f) for f in ("code", "key", "unitCode", "unitId", "id")]
    return next((c.upper() for c in candidates if isinstance(c, str) and KEY.fullmatch(c)), None)


def link_keys(row: Any) -> list[str]:
    if isinstance(row, str):
        key = reference_key(row)
        return [key] if key else []
    if not isinstance(row, dict):
        return []
    return [k for f in LINK_FIELDS if (k := reference_key(row.get(f)))]


def text_value(value: Any, names=("displayName", "name", "title", "label", "code", "value")) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return next((value[n].strip() for n in names if isinstance(value.get(n), str) and value[n].strip()), "")
    return ""


def field_text(row: Any, *paths: str) -> str:
    return next((t for p in paths if (t := text_value(read_path(row, p)))), "")


def attribute_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(filter(None, map(attribute_text, value)))
    if isinstance(value, dict):
        person = " ".join(filter(None, (text_value(value.get(k)) for k in ("lastName", "firstName", "middleName"))))
        return person or text_value(value) or text_value(value.get("login"))
    return text_value(value)


def status_group(status: str) -> str:
    text = status.casefold()
    if not text:
        return "other"
    for group, words in STATUS_GROUPS:
        if any(w in text for w in words):
            return group
    return "other"


def empty_task(key: str) -> dict:
    return {
        "key": key, "title": "", "kind": "", "category": "other", "status": "", "statusGroup": "other",
        "priority": "", "assignee": "", "author": "", "created": "", "description": "",
        "attributes": {}, "fixVersion": "", "jiraKeys": [], "missing": True,
    }


def normalize_unit(row: dict, key: str) -> dict:
    kind = field_text(row, "suit", "type", "unitType", "issueType", "issuetype", "fields.issuetype")
    attrs: dict[str, dict] = {}
    for entry in row.get("attributes") or []:
        if not isinstance(entry, dict):
            continue
        code = read_path(entry, "attribute.code")
        if code in ATTRIBUTES:
            value = attribute_text(entry.get("value")) or text_value(entry.get("valueAsString"))
            attrs[code] = {"name": field_text(entry, "attribute.name") or code, "value": value}
    value = lambda code: attrs.get(code, {}).get("value", "")  # noqa: E731
    category = CATEGORIES.get(field_text(row, "suit.code").casefold()) or CATEGORIES.get(kind.casefold(), "other")
    status = field_text(row, "status", "state", "fields.status")
    return {
        "key": key,
        "title": field_text(row, "summary", "title", "name", "fields.summary"),
        "kind": kind,
        "category": category,
        "status": status,
        "statusGroup": status_group(status),
        "priority": field_text(row, "priority", "severity", "fields.priority"),
        "assignee": value("assigned_to") or field_text(row, "assignee", "executor", "responsible", "fields.assignee"),
        "author": attribute_text(row.get("createdBy")) or value("premigration_author"),
        "created": field_text(row, "createdAt")[:10],
        "description": field_text(row, "descriptionPlain", "description", "fields.description"),
        "attributes": attrs,
        "fixVersion": value("fixversion"),
        "jiraKeys": sorted({k.upper() for k in KEY.findall(value("br_jira"))}),
        "missing": False,
    }


Post = Callable[[str, dict, str], Any]


def load_release(post: Post, release: str) -> tuple[list[dict], dict]:
    """Загружает состав релиза: связи (link/find), затем краткие карточки (unit/v3/find).

    Пагинация связей повторяет поведение первой версии: начинаем со страницы 1; если после
    последней страницы получено меньше totalElements, дозапрашиваем страницу 0.
    """
    linked: dict[str, None] = {}
    seen: set[tuple] = set()
    received = deleted = 0
    expected: int | None = None
    page = 1
    for _ in range(MAX_PAGES + 1):
        payload = post(LINK_FIND, {"unitId": release, "type": [], "page": {"page": {"page": page, "size": PAGE_SIZE}}}, release)
        rows = read_list(payload, LINK_LIST_PATHS, "Поиск связей")
        has_next = read_path(payload, "hasNext")
        total = read_path(payload, "totalElements")
        if type(total) is int:
            expected = total
        if not rows and has_next is not True:
            if page > 0 and expected is not None and received < expected:
                page = 0
                continue
            break
        refs = [tuple(link_keys(r)) for r in rows]
        if any(not r for r in refs):
            raise ParseError("В ответе поиска связей есть записи без ключа задачи. Ответ виден в журнале.")
        signature = tuple(refs)
        if signature and signature in seen:
            raise ParseError(f"СберТрек повторно вернул те же связи (страница {page}).")
        seen.add(signature)
        received += len(rows)
        for row, keys in zip(rows, refs):
            if isinstance(row, dict) and row.get("deleted") is True:
                deleted += 1
                continue
            for key in keys:
                if key != release:
                    linked[key] = None
        if page == 0:
            break
        if has_next is False or (has_next is not True and len(rows) < PAGE_SIZE):
            if expected is not None and received < expected:
                page = 0
                continue
            break
        page += 1
    else:
        raise ParseError("Достигнут предел страниц. Состав релиза может быть неполным.")
    if expected is not None and received != expected:
        raise ParseError(f"Получено связей {received} из {expected}. Страницы видны в журнале.")

    cards: dict[str, dict] = {}
    keys = list(linked)
    for offset in range(0, len(keys), PAGE_SIZE):
        batch = keys[offset:offset + PAGE_SIZE]
        payload = post(UNIT_FIND, {
            "page": {"page": 0, "size": PAGE_SIZE},
            "attributes": list(ATTRIBUTES),
            "calculatedAttributes": [],
            "filters": {"units": batch},
        }, release)
        for row in read_list(payload, UNIT_LIST_PATHS, "Поиск карточек"):
            unit = read_path(row, "unit")
            key = reference_key(unit) or reference_key(row)
            if not key:
                raise ParseError("В ответе поиска карточек есть записи без ключа. Ответ виден в журнале.")
            if key in batch:
                cards[key] = normalize_unit({**row, **unit} if isinstance(unit, dict) else row, key)

    tasks = [cards.get(k) or empty_task(k) for k in keys]
    stats = {"links": received, "deleted": deleted, "unique": len(keys), "missing": sum(t["missing"] for t in tasks)}
    return tasks, stats
