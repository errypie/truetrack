import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from truetrack.api import Config, create_app
from truetrack.compare import compare
from truetrack.journal import REDACTED, redact
from truetrack.parsing import LINK_FIND, UNIT_FIND, ParseError, load_release, normalize_unit, status_group

H = {"X-TrueTrack": "1"}


def make(tmp_path, **kwargs):
    return TestClient(create_app(Config(home=tmp_path, web_dist=None, **kwargs)), base_url="http://127.0.0.1")


# --- Разбор -----------------------------------------------------------------

def fake_post(links_by_page, units, total=None):
    calls = []

    def post(path, body, release):
        calls.append((path, body))
        if path == LINK_FIND:
            page = body["page"]["page"]["page"]
            payload = {"content": links_by_page.get(page, [])}
            if total is not None:
                payload["totalElements"] = total
            return payload
        return {"items": [units[k] for k in body["filters"]["units"] if k in units]}

    return post, calls


def test_pagination_starts_at_page_one_and_falls_back_to_zero():
    links = {0: [{"source": "REL-1", "destination": "A-1"}], 1: [{"source": "REL-1", "destination": "A-2"}]}
    post, calls = fake_post(links, {"A-1": {"unit": {"code": "A-1", "summary": "x"}}}, total=2)
    tasks, stats = load_release(post, "REL-1")
    pages = [b["page"]["page"]["page"] for p, b in calls if p == LINK_FIND]
    assert pages[0] == 1 and 0 in pages
    assert [t["key"] for t in tasks] == ["A-2", "A-1"]
    assert stats["missing"] == 1 and tasks[0]["missing"] is True


def test_deleted_links_are_skipped():
    links = {1: [{"sourceUnitId": "REL-1", "targetUnitId": "A-1", "deleted": True},
                 {"sourceUnitId": "REL-1", "targetUnitId": "A-2"}]}
    post, _ = fake_post(links, {})
    tasks, stats = load_release(post, "REL-1")
    assert [t["key"] for t in tasks] == ["A-2"] and stats["deleted"] == 1


def test_count_mismatch_is_an_error():
    post, _ = fake_post({1: [{"source": "REL-1", "destination": "A-1"}]}, {}, total=5)
    with pytest.raises(ParseError, match="1 из 5"):
        load_release(post, "REL-1")


def test_normalize_unit_reads_nested_contract():
    row = {"code": "A-7", "suit": {"code": "bug", "name": "Дефект"}, "summary": "Падает", "status": {"name": "В работе"},
           "descriptionPlain": "текст", "attributes": [
               {"attribute": {"code": "assigned_to", "name": "Исполнитель"}, "value": {"lastName": "Иванов", "firstName": "Пётр"}},
               {"attribute": {"code": "br_jira", "name": "BR"}, "valueAsString": "jra-1, JRA-2"},
               {"attribute": {"code": "ignored"}, "value": "x"}]}
    task = normalize_unit(row, "A-7")
    assert task["category"] == "defect" and task["statusGroup"] == "progress"
    assert task["assignee"] == "Иванов Пётр" and task["jiraKeys"] == ["JRA-1", "JRA-2"]
    assert "ignored" not in task["attributes"]


@pytest.mark.parametrize("status,group", [("Не готово", "todo"), ("Готово", "done"), ("На проверке", "review"),
                                          ("В работе", "progress"), ("Открыт", "todo"), ("Странный", "other")])
def test_status_groups(status, group):
    assert status_group(status) == group


def test_redact():
    data = {"Cookie": "a=b", "nested": {"accessToken": "x", "text": "session=SECRETVALUE1"}}
    out = redact(data, ["SECRETVALUE1"])
    assert out["Cookie"] == REDACTED and out["nested"]["accessToken"] == REDACTED
    assert "SECRETVALUE1" not in json.dumps(out)


def test_compare():
    a = [{"key": "A-1", "title": "t", "status": "Открыт"}, {"key": "A-2", "title": "u", "status": "Открыт"}]
    b = [{"key": "A-1", "title": "t", "status": "Готово"}, {"key": "A-3", "title": "v", "status": "Открыт"}]
    diff = compare(a, b)
    assert [t["key"] for t in diff["added"]] == ["A-3"]
    assert [t["key"] for t in diff["removed"]] == ["A-2"]
    assert diff["changed"][0]["changes"] == {"status": ["Открыт", "Готово"]}


# --- API --------------------------------------------------------------------

def test_demo_has_two_snapshots_and_compare(tmp_path):
    client = make(tmp_path)
    assert client.get("/api/status").json()["mode"] == "demo"
    releases = client.get("/api/releases").json()
    snaps = releases[0]["snapshots"]
    assert releases[0]["release"] == "DEMO-42" and len(snaps) == 2
    snapshot = client.get(f"/api/snapshots/{snaps[0]['id']}").json()
    assert len(snapshot["tasks"]) > 30 and not any(t["missing"] for t in snapshot["tasks"])
    diff = client.get(f"/api/compare?base={snaps[1]['id']}&target={snaps[0]['id']}").json()
    assert diff["added"] and diff["removed"] and diff["changed"]


def test_mutation_requires_header(tmp_path):
    client = make(tmp_path)
    assert client.post("/api/releases/load", json={"release": "DEMO-42"}).status_code == 403
    assert client.post("/api/releases/load", json={"release": "DEMO-42"}, headers=H).json()["cached"] is True


def test_foreign_host_rejected(tmp_path):
    client = TestClient(create_app(Config(home=tmp_path, web_dist=None)), base_url="http://evil.example")
    assert client.get("/api/status").status_code == 400


def test_live_load_with_cookie_and_401(tmp_path):
    seen = {}

    def handler(request: httpx.Request):
        seen["cookie"] = request.headers.get("cookie")
        body = json.loads(request.content)
        if request.url.path == LINK_FIND:
            if body["unitId"] == "BAD-1":
                return httpx.Response(401, json={"message": "no"})
            items = [{"source": "REL-1", "destination": "A-1"}] if body["page"]["page"]["page"] == 1 else []
            return httpx.Response(200, json={"items": items})
        return httpx.Response(200, json={"items": [{"unit": {"code": "A-1", "summary": "Задача", "status": "Готово"}}]})

    client = make(tmp_path, origin="https://tracker.example", tracker_transport=httpx.MockTransport(handler))
    assert client.post("/api/releases/load", json={"release": "REL-1"}, headers=H).status_code == 401
    client.put("/api/tracker/cookie", json={"cookie": "Cookie: sid=abcdefgh123; x=1"}, headers=H)
    result = client.post("/api/releases/load", json={"release": "rel-1"}, headers=H).json()
    assert seen["cookie"] == "sid=abcdefgh123; x=1"
    snapshot = client.get(f"/api/snapshots/{result['snapshotId']}").json()
    assert snapshot["tasks"][0]["statusGroup"] == "done"
    assert snapshot["tasks"][0]["url"].startswith("https://tracker.example/swtr/tasks/units/all/unit/A-1")
    assert "abcdefgh123" not in json.dumps(client.get("/api/journal").json())
    assert client.post("/api/releases/load", json={"release": "BAD-1", "refresh": True}, headers=H).status_code == 401
    assert client.get("/api/status").json()["tracker"]["hasCookie"] is False


def test_bad_cookie_and_origin(tmp_path):
    client = make(tmp_path)
    assert client.put("/api/tracker", json={"origin": "http://x"}, headers=H).status_code == 400
    assert client.put("/api/tracker", json={"origin": "https://t.example"}, headers=H).json()["mode"] == "live"
    assert client.put("/api/tracker/cookie", json={"cookie": "no equals"}, headers=H).status_code == 400
    assert client.delete("/api/tracker", headers=H).json()["mode"] == "demo"


def wait_run(client, run_id):
    for _ in range(200):
        run = client.get(f"/api/runs/{run_id}").json()
        if not run["active"]:
            return run
        time.sleep(0.02)
    raise AssertionError("запуск не завершился")


def completion(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


GOOD = {"severity": "high", "summary": "Риск утечки", "rationale": "Описание затрагивает права",
        "risks": ["утечка"], "recommendations": ["проверить роли"], "questions": ["Кто владелец?"]}


def start(client, keys):
    client.put("/api/gigacode", json={"base": "http://127.0.0.1:8765", "token": "tok"}, headers=H)
    snapshot_id = client.get("/api/releases").json()[0]["snapshots"][0]["id"]
    return client.post("/api/runs", json={"snapshotId": snapshot_id, "prompt": "Обзор безопасности", "keys": keys},
                       headers=H).json()["runId"]


def test_parse_result_contract():
    from truetrack.analysis import CardError, parse_result
    result = parse_result("```json\n" + json.dumps({**GOOD, "severity": "Mid", "questions": "Один вопрос"}) + "\n```")
    assert result["severity"] == "medium" and result["questions"] == ["Один вопрос"]
    with pytest.raises(CardError, match="severity"):
        parse_result(json.dumps({**GOOD, "severity": "ужас"}))
    with pytest.raises(CardError, match="rationale"):
        parse_result(json.dumps({**GOOD, "rationale": ""}))
    with pytest.raises(CardError, match="нет JSON"):
        parse_result("Риски: нет")


def test_analysis_run_contract_and_format_retry(tmp_path):
    calls = []

    def handler(request: httpx.Request):
        assert request.headers["authorization"] == "Bearer tok"
        body = json.loads(request.content)
        calls.append(body)
        assert "severity" in body["messages"][0]["content"] and "<<<CARD" in body["messages"][1]["content"]
        # Первый ответ на DEMO-102 — не JSON: TrueTrack должен попросить исправить.
        if "DEMO-102" in body["messages"][1]["content"] and len(body["messages"]) == 2:
            return completion("Риски: нет")
        return completion(json.dumps(GOOD, ensure_ascii=False))

    client = make(tmp_path, gigacode_transport=httpx.MockTransport(handler), gigacode_retry_delays=())
    run = wait_run(client, start(client, ["DEMO-101", "DEMO-102"]))
    assert run["state"] == "done" and run["done"] == 2 and run["errors"] == 0
    assert len(calls) == 3 and run["severity"] == {"high": 2}
    assert run["answers"][0]["result"]["questions"] == ["Кто владелец?"]
    assert "tok" not in json.dumps(client.get("/api/journal").json())


def test_bad_card_does_not_stop_run(tmp_path):
    def handler(request: httpx.Request):
        if "DEMO-101" in json.loads(request.content)["messages"][1]["content"]:
            return completion("не json")
        return completion(json.dumps(GOOD))

    client = make(tmp_path, gigacode_transport=httpx.MockTransport(handler), gigacode_retry_delays=())
    run = wait_run(client, start(client, ["DEMO-101", "DEMO-102", "DEMO-103"]))
    assert run["state"] == "done" and run["done"] == 2 and run["errors"] == 1
    failed = next(a for a in run["answers"] if a["status"] == "error")
    assert failed["key"] == "DEMO-101" and failed["raw"] == "не json"


def test_service_down_pauses_and_resume_continues(tmp_path):
    seen, down = [], {"on": False, "tripped": False}

    def handler(request: httpx.Request):
        key = re.search(r"DEMO-\d+", json.loads(request.content)["messages"][1]["content"]).group(0)
        if key == "DEMO-102" and not down["tripped"]:
            down["on"] = down["tripped"] = True
        if down["on"]:
            seen.append(key)
            return httpx.Response(502, json={"error": "Агент не запустился"})
        seen.append(key)
        return completion(json.dumps(GOOD))

    client = make(tmp_path, gigacode_transport=httpx.MockTransport(handler), gigacode_retry_delays=(0, 0))
    run_id = start(client, ["DEMO-101", "DEMO-102", "DEMO-103"])
    run = wait_run(client, run_id)
    assert run["state"] == "paused" and run["done"] == 1 and "Агент не запустился" in run["error"]
    assert seen == ["DEMO-101", "DEMO-102", "DEMO-102", "DEMO-102"]
    down["on"] = False
    seen.clear()
    assert client.post(f"/api/runs/{run_id}/resume", headers=H).status_code == 200
    run = wait_run(client, run_id)
    assert run["state"] == "done" and run["done"] == 3 and seen == ["DEMO-102", "DEMO-103"]
    assert [a["key"] for a in run["answers"]] == ["DEMO-101", "DEMO-102", "DEMO-103"]
    assert client.post(f"/api/runs/{run_id}/resume", headers=H).status_code == 400


def test_stop_run(tmp_path):
    from threading import Event
    release = Event()

    def handler(request: httpx.Request):
        release.wait(2)
        return completion(json.dumps(GOOD))

    client = make(tmp_path, gigacode_transport=httpx.MockTransport(handler), gigacode_retry_delays=())
    run_id = start(client, ["DEMO-101", "DEMO-102", "DEMO-103"])
    assert client.post(f"/api/runs/{run_id}/stop", headers=H).status_code == 200
    release.set()
    run = wait_run(client, run_id)
    assert run["state"] == "stopped" and run["done"] == 1


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "truetrack.sqlite3")
    db.executescript("""
      CREATE TABLE runs (id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL, prompt TEXT NOT NULL, total INTEGER NOT NULL,
                         state TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL);
      CREATE TABLE answers (run_id INTEGER NOT NULL, task_key TEXT NOT NULL, answer TEXT NOT NULL, PRIMARY KEY (run_id, task_key));
    """)
    db.close()
    make(tmp_path)
    columns = {r[1] for r in sqlite3.connect(tmp_path / "truetrack.sqlite3").execute("PRAGMA table_info(answers)")}
    assert {"status", "result", "error"} <= columns


def test_prompts_crud(tmp_path):
    client = make(tmp_path)
    client.put("/api/prompts", json={"name": "A", "body": "b"}, headers=H)
    assert client.put("/api/prompts", json={"name": "A", "body": "c"}, headers=H).status_code == 409
    names = [p["name"] for p in client.put("/api/prompts", json={"name": "B", "body": "c", "original": "A"}, headers=H).json()]
    assert "B" in names and "A" not in names


def test_ca_file_saved_and_restored(tmp_path):
    import certifi
    bad = tmp_path / "bad.pem"
    bad.write_text("not a cert")
    client = make(tmp_path)
    body = {"origin": "https://t.example", "tenant": "sber"}
    assert client.put("/api/tracker", json={**body, "caFile": "relative.pem"}, headers=H).status_code == 400
    assert client.put("/api/tracker", json={**body, "caFile": str(tmp_path / "missing.pem")}, headers=H).status_code == 400
    assert client.put("/api/tracker", json={**body, "caFile": str(bad)}, headers=H).status_code == 400
    status = client.put("/api/tracker", json={**body, "caFile": certifi.where()}, headers=H).json()
    assert status["tracker"]["caFile"] == certifi.where()
    # После перезапуска путь берётся из базы.
    restored = make(tmp_path).get("/api/status").json()["tracker"]
    assert restored["caFile"] == certifi.where() and restored["tenant"] == "sber" and restored["caError"] is None


def test_missing_saved_ca_does_not_break_startup(tmp_path):
    import certifi, shutil
    pem = tmp_path / "ca.pem"
    shutil.copy(certifi.where(), pem)
    make(tmp_path).put("/api/tracker", json={"origin": "https://t.example", "caFile": str(pem)}, headers=H)
    pem.unlink()
    tracker = make(tmp_path).get("/api/status").json()["tracker"]
    assert tracker["caFile"] is None and "не найден" in tracker["caError"]

