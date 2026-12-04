"""Сравнение двух снимков одного релиза."""

FIELDS = ("status", "assignee", "title", "priority", "kind", "description")


def compare(old: list[dict], new: list[dict]) -> dict:
    before = {t["key"]: t for t in old}
    after = {t["key"]: t for t in new}
    changed = []
    for key, task in after.items():
        prev = before.get(key)
        if prev is None:
            continue
        diff = {f: [prev.get(f, ""), task.get(f, "")] for f in FIELDS if prev.get(f, "") != task.get(f, "")}
        if diff:
            changed.append({"key": key, "title": task["title"], "changes": diff})
    return {
        "added": [t for k, t in after.items() if k not in before],
        "removed": [t for k, t in before.items() if k not in after],
        "changed": changed,
    }
