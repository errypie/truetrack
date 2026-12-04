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
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  task_key TEXT NOT NULL,
  answer TEXT NOT NULL,
  PRIMARY KEY (run_id, task_key)
);
"""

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
            db.execute("INSERT OR IGNORE INTO prompts VALUES (?, ?)", DEFAULT_PROMPT)
            db.execute("UPDATE runs SET state='failed', error='Прерван перезапуском' WHERE state='running'")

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
                     fetched_at: str | None = None) -> int:
        with self.db() as db:
            return db.execute(
                "INSERT INTO snapshots(origin, tenant, release, fetched_at, stats, tasks) VALUES (?,?,?,?,?,?)",
                (origin, tenant, release, fetched_at or now(), json.dumps(stats), json.dumps(tasks, ensure_ascii=False)),
            ).lastrowid

    def snapshot(self, snapshot_id: int, origin: str, tenant: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM snapshots WHERE id=? AND origin=? AND tenant=?",
                             (snapshot_id, origin, tenant)).fetchone()
        if not row:
            return None
        return {"id": row["id"], "release": row["release"], "fetchedAt": row["fetched_at"],
                "stats": json.loads(row["stats"]), "tasks": json.loads(row["tasks"])}

    def latest_snapshot_id(self, origin: str, tenant: str, release: str) -> int | None:
        with self.db() as db:
            row = db.execute("SELECT max(id) AS id FROM snapshots WHERE origin=? AND tenant=? AND release=?",
                             (origin, tenant, release)).fetchone()
        return row["id"]

    def releases(self, origin: str, tenant: str) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT id, release, fetched_at, stats, tasks FROM snapshots "
                              "WHERE origin=? AND tenant=? ORDER BY id DESC", (origin, tenant)).fetchall()
        result: dict[str, dict] = {}
        for row in rows:
            tasks = json.loads(row["tasks"])
            entry = result.setdefault(row["release"], {"release": row["release"], "snapshots": []})
            entry["snapshots"].append({
                "id": row["id"], "fetchedAt": row["fetched_at"], "total": len(tasks),
                "done": sum(t["statusGroup"] == "done" for t in tasks),
                "defects": sum(t["category"] == "defect" for t in tasks),
            })
        return list(result.values())

    def delete_release(self, origin: str, tenant: str, release: str) -> int:
        with self.db() as db:
            return db.execute("DELETE FROM snapshots WHERE origin=? AND tenant=? AND release=?",
                              (origin, tenant, release)).rowcount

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
    def create_run(self, snapshot_id: int, prompt: str, total: int) -> int:
        with self.db() as db:
            return db.execute("INSERT INTO runs(snapshot_id, prompt, total, state, created_at) VALUES (?,?,?,?,?)",
                              (snapshot_id, prompt, total, "running", now())).lastrowid

    def add_answer(self, run_id: int, key: str, answer: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO answers VALUES (?,?,?)", (run_id, key, answer))

    def finish_run(self, run_id: int, state: str, error: str | None = None) -> None:
        with self.db() as db:
            db.execute("UPDATE runs SET state=?, error=? WHERE id=?", (state, error, run_id))

    def runs(self, origin: str, tenant: str, run_id: int | None = None) -> list[dict]:
        query = ("SELECT r.*, s.release, (SELECT count(*) FROM answers a WHERE a.run_id=r.id) AS done "
                 "FROM runs r JOIN snapshots s ON s.id=r.snapshot_id WHERE s.origin=? AND s.tenant=?")
        params: tuple = (origin, tenant)
        if run_id is not None:
            query += " AND r.id=?"
            params += (run_id,)
        with self.db() as db:
            rows = db.execute(query + " ORDER BY r.id DESC", params).fetchall()
        return [{"id": r["id"], "snapshotId": r["snapshot_id"], "release": r["release"], "prompt": r["prompt"],
                 "total": r["total"], "done": r["done"], "state": r["state"], "error": r["error"],
                 "createdAt": r["created_at"]} for r in rows]

    def answers(self, run_id: int) -> list[dict]:
        with self.db() as db:
            return [{"key": r["task_key"], "answer": r["answer"]}
                    for r in db.execute("SELECT * FROM answers WHERE run_id=? ORDER BY rowid", (run_id,))]
