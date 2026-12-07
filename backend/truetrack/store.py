"""SQLite: снимки релизов, промпты, настройки, запуски анализа. Секреты сюда не пишутся."""
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY,
  origin TEXT NOT NULL,
  tenant TEXT NOT NULL,
  release TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  stats TEXT NOT NULL,
  tasks TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshots_release ON snapshots(origin, tenant, release, id);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prompts (name TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY,
  snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  prompt TEXT NOT NULL,
  total INTEGER NOT NULL,
  state TEXT NOT NULL,
  error TEXT,
  created_at TEXT NOT NULL,
  keys TEXT,
  prompt_body TEXT
);
CREATE TABLE IF NOT EXISTS answers (
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  task_key TEXT NOT NULL,
  answer TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'done',
  result TEXT,
  error TEXT,
  PRIMARY KEY (run_id, task_key)
);
CREATE TABLE IF NOT EXISTS favorites (
  origin TEXT NOT NULL,
  tenant TEXT NOT NULL,
  task_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (origin, tenant, task_key)
);
CREATE TABLE IF NOT EXISTS summaries (
  origin TEXT NOT NULL,
  tenant TEXT NOT NULL,
  task_key TEXT NOT NULL,
  digest TEXT NOT NULL,
  result TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (origin, tenant, task_key)
);
CREATE TABLE IF NOT EXISTS jira_issues (
  base TEXT NOT NULL,
  issue_key TEXT NOT NULL,
  data TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (base, issue_key)
);
CREATE TABLE IF NOT EXISTS jira_releases (
  base TEXT NOT NULL,
  release TEXT NOT NULL,
  jql TEXT NOT NULL,
  keys TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (base, release)
);
"""

# Колонки, добавленные после первой версии схемы: старые базы догоняются ALTER TABLE.
MIGRATIONS = (
    ("runs", "keys", "TEXT"),
    ("runs", "prompt_body", "TEXT"),
    ("answers", "status", "TEXT NOT NULL DEFAULT 'done'"),
    ("answers", "result", "TEXT"),
    ("answers", "error", "TEXT"),
    ("snapshots", "source", "TEXT NOT NULL DEFAULT 'sbertrack'"),
)

DEFAULT_PROMPT = ("Обзор безопасности",
                  "Оцени задачу по описанию. Назови затронутые данные и права доступа, возможные риски, "
                  "предложи защитные меры и вопросы к команде. Отдели факты от предположений.")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = path
        with self.db() as db:
            db.executescript(SCHEMA)
            for table, column, ddl in MIGRATIONS:
                if column not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            db.execute("INSERT OR IGNORE INTO prompts VALUES (?, ?)", DEFAULT_PROMPT)
            db.execute("UPDATE runs SET state='paused', error='Прерван перезапуском TrueTrack. Можно продолжить.' "
                       "WHERE state='running'")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    # Настройки
    def get_setting(self, name: str, default=None):
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, name: str, value) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value)))

    # Снимки
    def add_snapshot(self, origin: str, tenant: str, release: str, tasks: list, stats: dict,
                     fetched_at: str | None = None, source: str = "sbertrack") -> int:
        with self.db() as db:
            return db.execute(
                "INSERT INTO snapshots(origin, tenant, release, fetched_at, stats, tasks, source) VALUES (?,?,?,?,?,?,?)",
                (origin, tenant, release, fetched_at or now(), json.dumps(stats), json.dumps(tasks, ensure_ascii=False), source),
            ).lastrowid

    def snapshot(self, snapshot_id: int, origin: str, tenant: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM snapshots WHERE id=? AND origin=? AND tenant=?",
                             (snapshot_id, origin, tenant)).fetchone()
        if not row:
            return None
        return {"id": row["id"], "release": row["release"], "source": row["source"], "fetchedAt": row["fetched_at"],
                "stats": json.loads(row["stats"]), "tasks": json.loads(row["tasks"])}

    def latest_snapshot_id(self, origin: str, tenant: str, release: str, source: str = "sbertrack") -> int | None:
        with self.db() as db:
            row = db.execute("SELECT max(id) AS id FROM snapshots WHERE origin=? AND tenant=? AND release=? AND source=?",
                             (origin, tenant, release, source)).fetchone()
        return row["id"]

    def releases(self, origin: str, tenant: str) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT id, release, source, fetched_at, stats, tasks FROM snapshots "
                              "WHERE origin=? AND tenant=? ORDER BY id DESC", (origin, tenant)).fetchall()
        result: dict[tuple, dict] = {}
        for row in rows:
            tasks = json.loads(row["tasks"])
            entry = result.setdefault((row["release"], row["source"]), {"release": row["release"], "source": row["source"],
                                                                        "jiraServer": json.loads(row["stats"]).get("jiraServer", ""),
                                                                        "snapshots": []})
            entry["snapshots"].append({
                "id": row["id"], "fetchedAt": row["fetched_at"], "total": len(tasks),
                "done": sum(t["statusGroup"] == "done" for t in tasks),
                "defects": sum(t["category"] == "defect" for t in tasks),
            })
        return list(result.values())

    def delete_release(self, origin: str, tenant: str, release: str, source: str = "sbertrack") -> int:
        with self.db() as db:
            return db.execute("DELETE FROM snapshots WHERE origin=? AND tenant=? AND release=? AND source=?",
                              (origin, tenant, release, source)).rowcount

    # Промпты
    def prompts(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT name, body FROM prompts ORDER BY name")]

    def save_prompt(self, name: str, body: str, original: str | None = None) -> None:
        with self.db() as db:
            if original and original != name:
                db.execute("DELETE FROM prompts WHERE name=?", (original,))
            db.execute("INSERT OR REPLACE INTO prompts VALUES (?, ?)", (name, body))

    def prompt_exists(self, name: str) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM prompts WHERE name=?", (name,)).fetchone() is not None

    def delete_prompt(self, name: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM prompts WHERE name=?", (name,))

    # Анализ
    def create_run(self, snapshot_id: int, prompt: str, prompt_body: str, keys: list[str]) -> int:
        with self.db() as db:
            return db.execute(
                "INSERT INTO runs(snapshot_id, prompt, total, state, created_at, keys, prompt_body) VALUES (?,?,?,?,?,?,?)",
                (snapshot_id, prompt, len(keys), "running", now(), json.dumps(keys), prompt_body)).lastrowid

    def save_answer(self, run_id: int, key: str, *, raw: str, result: dict | None = None, error: str | None = None) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO answers(run_id, task_key, answer, status, result, error) VALUES (?,?,?,?,?,?)",
                       (run_id, key, raw, "error" if error else "done",
                        json.dumps(result, ensure_ascii=False) if result else None, error))

    def set_run_state(self, run_id: int, state: str, error: str | None = None) -> None:
        with self.db() as db:
            db.execute("UPDATE runs SET state=?, error=? WHERE id=?", (state, error, run_id))

    def run_plan(self, run_id: int) -> tuple[list[str] | None, str | None, set[str]]:
        """Ключи запуска, текст промпта и ключи уже успешно разобранных карточек."""
        with self.db() as db:
            row = db.execute("SELECT keys, prompt_body FROM runs WHERE id=?", (run_id,)).fetchone()
            done = {r["task_key"] for r in db.execute("SELECT task_key FROM answers WHERE run_id=? AND status='done'", (run_id,))}
        return (json.loads(row["keys"]) if row["keys"] else None), row["prompt_body"], done

    def runs(self, origin: str, tenant: str, run_id: int | None = None) -> list[dict]:
        query = ("SELECT r.*, s.release, "
                 "(SELECT count(*) FROM answers a WHERE a.run_id=r.id AND a.status='done') AS done, "
                 "(SELECT count(*) FROM answers a WHERE a.run_id=r.id AND a.status='error') AS errors "
                 "FROM runs r JOIN snapshots s ON s.id=r.snapshot_id WHERE s.origin=? AND s.tenant=?")
        params: tuple = (origin, tenant)
        if run_id is not None:
            query += " AND r.id=?"
            params += (run_id,)
        with self.db() as db:
            rows = db.execute(query + " ORDER BY r.id DESC", params).fetchall()
            severity = {}
            for r in db.execute("SELECT run_id, json_extract(result, '$.severity') AS sev, count(*) AS n FROM answers "
                                "WHERE status='done' AND result IS NOT NULL GROUP BY run_id, sev"):
                severity.setdefault(r["run_id"], {})[r["sev"]] = r["n"]
        return [{"id": r["id"], "snapshotId": r["snapshot_id"], "release": r["release"], "prompt": r["prompt"],
                 "total": r["total"], "done": r["done"], "errors": r["errors"], "state": r["state"], "error": r["error"],
                 "createdAt": r["created_at"], "severity": severity.get(r["id"], {})} for r in rows]

    def answers(self, run_id: int) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM answers WHERE run_id=? ORDER BY rowid", (run_id,)).fetchall()
        return [{"key": r["task_key"], "status": r["status"], "raw": r["answer"], "error": r["error"],
                 "result": json.loads(r["result"]) if r["result"] else None} for r in rows]

    def latest_analysis(self, origin: str, tenant: str, release: str) -> dict[str, dict]:
        """Последняя успешная оценка каждой задачи релиза по всем его запускам."""
        with self.db() as db:
            rows = db.execute(
                "SELECT a.task_key, a.result, a.run_id FROM answers a JOIN runs r ON r.id=a.run_id "
                "JOIN snapshots s ON s.id=r.snapshot_id WHERE s.origin=? AND s.tenant=? AND s.release=? "
                "AND a.status='done' AND a.result IS NOT NULL ORDER BY a.run_id DESC", (origin, tenant, release)).fetchall()
        found: dict[str, dict] = {}
        for r in rows:
            found.setdefault(r["task_key"], {**json.loads(r["result"]), "runId": r["run_id"]})
        return found

    # Избранное
    def favorites(self, origin: str, tenant: str) -> list[str]:
        with self.db() as db:
            return [r["task_key"] for r in db.execute(
                "SELECT task_key FROM favorites WHERE origin=? AND tenant=? ORDER BY created_at", (origin, tenant))]

    def set_favorite(self, origin: str, tenant: str, key: str, on: bool) -> None:
        with self.db() as db:
            if on:
                db.execute("INSERT OR IGNORE INTO favorites VALUES (?,?,?,?)", (origin, tenant, key, now()))
            else:
                db.execute("DELETE FROM favorites WHERE origin=? AND tenant=? AND task_key=?", (origin, tenant, key))

    # Саммари историй
    def save_summary(self, origin: str, tenant: str, key: str, digest: str, result: dict) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO summaries VALUES (?,?,?,?,?,?)",
                       (origin, tenant, key, digest, json.dumps(result, ensure_ascii=False), now()))

    def summaries(self, origin: str, tenant: str, keys: list[str]) -> dict[str, dict]:
        """{key: {**result, digest, createdAt}} для указанных задач."""
        if not keys:
            return {}
        with self.db() as db:
            rows = db.execute(
                f"SELECT * FROM summaries WHERE origin=? AND tenant=? AND task_key IN ({','.join('?' * len(keys))})",
                (origin, tenant, *keys)).fetchall()
        return {r["task_key"]: {**json.loads(r["result"]), "digest": r["digest"], "createdAt": r["created_at"]} for r in rows}

    def jira_links(self, origin: str, tenant: str) -> dict[str, list[dict]]:
        """Ключ Jira → задачи СберТрека, которые на него ссылаются, по последнему снимку каждого релиза."""
        with self.db() as db:
            rows = db.execute("SELECT s.id, s.release, s.tasks FROM snapshots s JOIN (SELECT release, MAX(id) AS id FROM snapshots "
                              "WHERE origin=? AND tenant=? GROUP BY release) last ON s.id = last.id", (origin, tenant)).fetchall()
        links: dict[str, list[dict]] = {}
        for row in rows:
            for task in json.loads(row["tasks"]):
                for key in task.get("jiraKeys") or []:
                    links.setdefault(key, []).append({"release": row["release"], "snapshotId": row["id"],
                                                      "key": task["key"], "title": task.get("title") or ""})
        return links

    # Кэш Jira: карточки по адресу Jira и ключу, выборка JQL по релизу
    def save_jira_issues(self, base: str, issues: list[dict]) -> None:
        stamp = now()
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO jira_issues VALUES (?,?,?,?)",
                           [(base, i["key"], json.dumps(i, ensure_ascii=False), stamp) for i in issues])

    def jira_issues(self, base: str, keys: list[str]) -> dict[str, dict]:
        """{key: {**issue, fetchedAt}}."""
        result: dict[str, dict] = {}
        with self.db() as db:
            for start in range(0, len(keys), 500):
                chunk = keys[start:start + 500]
                rows = db.execute(f"SELECT * FROM jira_issues WHERE base=? AND issue_key IN ({','.join('?' * len(chunk))})",
                                  (base, *chunk)).fetchall()
                result.update({r["issue_key"]: {**json.loads(r["data"]), "fetchedAt": r["fetched_at"]} for r in rows})
        return result

    def save_jira_release(self, base: str, release: str, jql: str, keys: list[str]) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO jira_releases VALUES (?,?,?,?,?)", (base, release, jql, json.dumps(keys), now()))

    def jira_release(self, base: str, release: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM jira_releases WHERE base=? AND release=?", (base, release)).fetchone()
        return {"jql": row["jql"], "keys": json.loads(row["keys"]), "fetchedAt": row["fetched_at"]} if row else None
