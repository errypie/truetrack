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


def card_key(body):
    text = body["messages"][1]["content"]
    return json.loads(text[text.index("{"):text.rindex("}") + 1])["key"]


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
        if card_key(body) == "DEMO-102" and len(body["messages"]) == 2:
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
        if card_key(json.loads(request.content)) == "DEMO-101":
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



# --- Избранное, системы, саммари, оценки по задачам ------------------------------
def demo42(client):
    return next(r for r in client.get("/api/releases").json() if r["release"] == "DEMO-42")


def test_demo_has_releases_of_several_systems(tmp_path):
    client = make(tmp_path)
    names = {r["release"] for r in client.get("/api/releases").json()}
    assert {"DEMO-42", "UVZ-1207", "UVZ-1311", "KALITA-88"} <= names
    assert client.get("/api/systems").json()["UVZ"]
    assert client.put("/api/systems/kalita", json={"name": "Касса"}, headers=H).json()["KALITA"] == "Касса"
    assert "KALITA" not in client.put("/api/systems/KALITA", json={"name": " "}, headers=H).json()


def test_favorites(tmp_path):
    client = make(tmp_path)
    assert client.put("/api/favorites/DEMO-105", headers=H).json() == ["DEMO-105"]
    assert client.put("/api/favorites/DEMO-105", headers=H).json() == ["DEMO-105"]
    assert client.put("/api/favorites/не ключ", headers=H).status_code == 400
    assert client.delete("/api/favorites/DEMO-105", headers=H).json() == []


def test_compare_shows_description_changes(tmp_path):
    client = make(tmp_path)
    snaps = demo42(client)["snapshots"]
    diff = client.get(f"/api/compare?base={snaps[1]['id']}&target={snaps[0]['id']}").json()
    old, new = next(c["changes"]["description"] for c in diff["changed"] if "description" in c["changes"])
    assert old != new and "\n" in new


def test_story_summaries_resume_and_insights(tmp_path):
    down = {"on": False}
    seen = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        assert "changes" in body["messages"][0]["content"]
        if down["on"]:
            return httpx.Response(503, json={"error": "down"})
        seen.append(card_key(body))
        if len(seen) == 3:
            down["on"] = True
        return completion(json.dumps({"summary": "Добавляет роль", "changes": ["новая роль"], "security": "права"},
                                     ensure_ascii=False))

    client = make(tmp_path, gigacode_transport=httpx.MockTransport(handler), gigacode_retry_delays=())
    snapshot_id = demo42(client)["snapshots"][0]["id"]
    snapshot = client.get(f"/api/snapshots/{snapshot_id}").json()
    stories = [t["key"] for t in snapshot["tasks"] if t["category"] == "story"]
    defect = next(t["key"] for t in snapshot["tasks"] if t["category"] == "defect")

    def wait_job():
        for _ in range(200):
            data = client.get(f"/api/snapshots/{snapshot_id}/insights").json()
            if not data["job"]["active"]:
                return data
            time.sleep(0.02)
        raise AssertionError("саммари не закончились")

    assert client.post("/api/summaries", json={"snapshotId": snapshot_id}, headers=H).status_code == 200
    data = wait_job()
    assert len(data["summaries"]) == 3 and data["job"]["error"].startswith("Пауза")
    assert data["stories"] == len(stories) and all(k in stories for k in data["summaries"])

    down["on"] = False
    resumed = client.post("/api/summaries", json={"snapshotId": snapshot_id}, headers=H)
    assert resumed.status_code == 200, resumed.text
    data = wait_job()
    assert data["job"]["error"] is None, data["job"]
    assert set(data["summaries"]) == set(stories), (data["job"], len(data["summaries"]), len(stories), seen)
    assert len(seen) == len(stories)  # повторно не отправлялись
    assert all(s["current"] for s in data["summaries"].values())
    assert client.post("/api/summaries", json={"snapshotId": snapshot_id}, headers=H).status_code == 400
    assert client.post("/api/summaries", json={"snapshotId": snapshot_id, "keys": [defect], "force": True},
                       headers=H).status_code == 400  # дефектам саммари не нужно


def test_insights_show_latest_analysis(tmp_path):
    client = make(tmp_path, gigacode_transport=httpx.MockTransport(lambda r: completion(json.dumps(GOOD))),
                  gigacode_retry_delays=())
    wait_run(client, start(client, ["DEMO-101"]))
    snapshot_id = client.get("/api/releases").json()[0]["snapshots"][0]["id"]
    analysis = client.get(f"/api/snapshots/{snapshot_id}/insights").json()["analysis"]
    assert analysis["DEMO-101"]["severity"] == "high" and analysis["DEMO-101"]["runId"]


# --- Jira ---------------------------------------------------------------------

from truetrack.jira import normalize_base as jira_base, wiki_to_text  # noqa: E402


def jira_issue(key, summary="Заголовок", description="h3. Требования\n* пункт\n[Дока|https://wiki.example/x]"):
    return {"key": key, "fields": {
        "summary": summary, "issuetype": {"name": "Story"},
        "status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
        "assignee": {"displayName": "Анна"}, "description": description, "fixVersions": [{"name": "2026.12"}],
        "issuelinks": [{"type": {"inward": "is blocked by", "outward": "blocks"},
                        "inwardIssue": {"key": "SEC-1", "fields": {"summary": "Ревью ИБ", "status": {"name": "Open"}}}}],
        "comment": {"total": 7, "comments": [{"author": {"displayName": f"A{i}"}, "body": f"c{i}"} for i in range(7)]},
    }}


def jira_transport(seen, *, existing=None, strict=False, status=200):
    def handler(request: httpx.Request):
        seen.append(request)
        if status != 200:
            return httpx.Response(status, json={"errorMessages": ["nope"]})
        path = request.url.path
        if path.endswith("/myself"):
            return httpx.Response(200, json={"name": "u1", "displayName": "Пётр"})
        if path.endswith("/search"):
            jql = request.url.params["jql"]
            if jql.startswith("key in"):
                keys = jql[jql.index("(") + 1:-1].split(",")
                if strict and any(k not in existing for k in keys):
                    return httpx.Response(400, json={"errorMessages": ["An issue with key does not exist"]})
                found = [jira_issue(k) for k in keys if existing is None or k in existing]
            else:
                found = [jira_issue("JRA-9001", "Только в Jira"), jira_issue("JRA-2102")]
            return httpx.Response(200, json={"total": len(found), "issues": found})
        if "/issue/" in path:
            key = path.rsplit("/", 1)[1]
            return httpx.Response(200, json=jira_issue(key)) if key in existing else httpx.Response(404, json={})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_jira_base_and_wiki():
    assert jira_base("https://jira.example/jira/browse/ABC-1") == "https://jira.example/jira"
    assert jira_base("https://jira.example/") == "https://jira.example"
    with pytest.raises(ValueError):
        jira_base("http://jira.example")
    text = wiki_to_text("h3. Требования\n* один\n# два\n[Дока|https://x.example/a] и [https://y.example]\n{noformat}\nкод\n{noformat}")
    assert text.splitlines()[:3] == ["Требования:", "- один", "- два"]
    assert "Дока (https://x.example/a) и https://y.example" in text and "{noformat}" not in text


def test_jira_demo_works_without_settings(tmp_path):
    client = make(tmp_path)
    assert client.get("/api/status").json()["jira"]["demo"] is True
    snap = demo42(client)["snapshots"][0]["id"]
    view = client.get(f"/api/snapshots/{snap}/jira").json()
    assert view["enabled"] and view["keys"] and view["issues"] == {}
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    issue = view["issues"][view["keys"][0]]
    assert issue["summary"] and issue["url"].startswith("https://jira.demo") and "Требования ИБ:" in issue["description"]


def write_env(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")


def test_jira_servers_from_env(tmp_path):
    write_env(tmp_path, """# две Jira
TRUETRACK_JIRA_URL=https://jira.example/
TRUETRACK_JIRA_TOKEN='secret-pat-123'
TRUETRACK_JIRA_JQL=fixVersion = "{release}"
TRUETRACK_JIRA_2_NAME=Jira ИБ
TRUETRACK_JIRA_2_URL=https://sec.example/jira  # комментарий
TRUETRACK_JIRA_2_TOKEN="pat-sec-456"
TRUETRACK_JIRA_2_PROJECTS=SEC, RISK
TRUETRACK_JIRA_3_URL=http://bad.example
""")
    servers = make(tmp_path).get("/api/status").json()["jira"]["servers"]
    assert [s["name"] for s in servers] == ["Jira", "Jira ИБ", "Jira 3"]
    assert servers[0] == {"id": "default", "name": "Jira", "base": "https://jira.example", "projects": [],
                          "releaseJql": 'fixVersion = "{release}"', "caFile": None, "hasToken": True, "error": None}
    assert servers[1]["base"] == "https://sec.example/jira" and servers[1]["projects"] == ["SEC", "RISK"]
    assert "HTTPS" in servers[2]["error"]
    assert "secret-pat-123" not in json.dumps(servers)


def two_jira(seen, sec_keys):
    """Первая Jira знает всё, кроме ключей SEC; вторая — только sec_keys."""
    def handler(request: httpx.Request):
        seen.append(request)
        host = request.url.host
        if request.url.path.endswith("/myself"):
            return httpx.Response(200, json={"displayName": host})
        jql = request.url.params["jql"]
        if jql.startswith("key in"):
            keys = jql[jql.index("(") + 1:-1].split(",")
            known = [k for k in keys if (k in sec_keys) == (host == "sec.example")]
            found = [jira_issue(k, f"{host} {k}") for k in known]
        else:
            found = [jira_issue("JRA-9001", "Только в Jira")]
        return httpx.Response(200, json={"total": len(found), "issues": found})
    return httpx.MockTransport(handler)


def test_jira_refresh_routes_keys_between_servers(tmp_path):
    seen = []
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    keys = client.get(f"/api/snapshots/{snap}/jira").json()["keys"]
    on_sec = {keys[0]}  # ключ без своего проекта, но живёт во второй Jira
    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-main-111\n"
                        "TRUETRACK_JIRA_JQL=fixVersion = \"{release}\"\n"
                        "TRUETRACK_JIRA_2_URL=https://sec.example\nTRUETRACK_JIRA_2_TOKEN=pat-sec-222\n")
    client = make(tmp_path, jira_transport=two_jira(seen, on_sec))
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    assert view["errors"] == []
    assert view["issues"][keys[0]]["summary"] == f"sec.example {keys[0]}" and view["issues"][keys[0]]["server"] == "Jira 2"
    assert view["issues"][keys[1]]["summary"] == f"jira.example {keys[1]}" and view["issues"][keys[1]]["server"] == "Jira"
    assert view["release"]["keys"] == ["JRA-9001"]
    # на второй сервер ушёл только ненайденный ключ и со своим токеном
    sec = [r for r in seen if r.url.host == "sec.example"]
    assert len(sec) == 1 and sec[0].url.params["jql"] == f"key in ({keys[0]})"
    assert sec[0].headers["authorization"] == "Bearer pat-sec-222"
    assert all(r.headers["authorization"] == "Bearer pat-main-111" for r in seen if r.url.host == "jira.example")
    journal = json.dumps(client.get("/api/journal").json())
    assert "pat-main-111" not in journal and "pat-sec-222" not in journal
    # кэш переживает перезапуск
    again = make(tmp_path, jira_transport=two_jira([], set()))
    assert again.get(f"/api/snapshots/{snap}/jira").json()["issues"][keys[0]]["server"] == "Jira 2"


def test_jira_projects_pin_keys_to_server(tmp_path):
    seen = []
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    keys = client.get(f"/api/snapshots/{snap}/jira").json()["keys"]
    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-main-111\n"
                        "TRUETRACK_JIRA_2_URL=https://sec.example\nTRUETRACK_JIRA_2_TOKEN=pat-sec-222\nTRUETRACK_JIRA_2_PROJECTS=JRA\n")
    client = make(tmp_path, jira_transport=two_jira(seen, set(keys)))
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    assert {r.url.host for r in seen} == {"sec.example"}
    assert all(view["issues"][k]["server"] == "Jira 2" for k in keys)


def test_jira_missing_keys_and_strict_fallback(tmp_path):
    seen = []
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    keys = client.get(f"/api/snapshots/{snap}/jira").json()["keys"]
    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-xyz-000\n")
    client = make(tmp_path, jira_transport=jira_transport(seen, existing={keys[0]}, strict=True))
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    assert view["issues"][keys[0]]["missing"] is False and view["issues"][keys[1]]["missing"] is True
    assert view["release"] is None


def test_jira_errors(tmp_path):
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\n")
    client = make(tmp_path, jira_transport=jira_transport([], status=401))
    assert "TOKEN" in client.post(f"/api/snapshots/{snap}/jira", headers=H).json()["error"]["message"]
    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-xyz-000\n")
    r = client.post(f"/api/snapshots/{snap}/jira", headers=H)
    assert r.status_code == 401 and "401" in r.json()["error"]["message"]
    assert client.post("/api/jira/check", headers=H).json()[0]["ok"] is False
    ok = make(tmp_path, jira_transport=jira_transport([]))
    assert ok.post("/api/jira/check", headers=H).json()[0]["user"] == "Пётр"


def test_jira_parse_query():
    from truetrack.jira import parse_query
    assert parse_query("jra-1, SEC-22") == (["JRA-1", "SEC-22"], "")
    assert parse_query('ПДн "в логах" (шлюз)') == ([], 'text ~ "ПДн в логах шлюз" ORDER BY updated DESC')
    with pytest.raises(ValueError):
        parse_query(" * ")


def test_jira_live_search_all_servers_and_links(tmp_path):
    seen = []
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    keys = client.get(f"/api/snapshots/{snap}/jira").json()["keys"]

    def handler(request: httpx.Request):
        seen.append(request)
        jql = request.url.params["jql"]
        if request.url.host == "sec.example":
            return httpx.Response(500, json={"errorMessages": ["down"]})
        found = [jira_issue(keys[0], "Маскирование ПДн"), jira_issue("JRA-9001", "Только в Jira")] if jql.startswith("text") \
            else [jira_issue(k) for k in jql[jql.index("(") + 1:-1].split(",")]
        return httpx.Response(200, json={"total": len(found), "issues": found})

    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-main-111\n"
                        "TRUETRACK_JIRA_2_NAME=Jira ИБ\nTRUETRACK_JIRA_2_URL=https://sec.example\nTRUETRACK_JIRA_2_TOKEN=pat-sec-222\n")
    client = make(tmp_path, jira_transport=httpx.MockTransport(handler))
    data = client.get("/api/jira/search", params={"q": "ПДн"}).json()
    main, sec = data["results"]
    assert [i["key"] for i in main["issues"]] == [keys[0], "JRA-9001"] and main["issues"][0]["server"] == "Jira"
    assert sec["server"] == "Jira ИБ" and "HTTP 500" in sec["error"]
    assert data["links"][keys[0]][0]["release"] == "DEMO-42" and "JRA-9001" not in data["links"]
    assert seen[0].url.params["jql"] == 'text ~ "ПДн" ORDER BY updated DESC'
    # один сервер по названию, поиск по ключу; найденное попадает в кэш релиза
    seen.clear()
    data = client.get("/api/jira/search", params={"q": keys[1], "server": "Jira"}).json()
    assert len(data["results"]) == 1 and data["results"][0]["issues"][0]["key"] == keys[1]
    assert {r.url.host for r in seen} == {"jira.example"}
    assert client.get(f"/api/snapshots/{snap}/jira").json()["issues"][keys[1]]["summary"] == "Заголовок"
    assert client.get("/api/jira/search", params={"q": "x"}).status_code == 400


def test_jira_live_search_demo(tmp_path):
    data = make(tmp_path).get("/api/jira/search", params={"q": "аудит"}).json()
    issues = data["results"][0]["issues"]
    assert issues and all("аудит" in (i["summary"] + i["description"]).lower() for i in issues)


def test_load_release_from_jira_demo_keeps_sources_apart(tmp_path):
    client = make(tmp_path)
    r = client.post("/api/releases/load", json={"release": "DEMO-42", "source": "jira"}, headers=H).json()
    assert r["source"] == "jira" and r["cached"] is False
    snap = client.get(f"/api/snapshots/{r['snapshotId']}").json()
    assert snap["source"] == "jira" and snap["tasks"]
    task = next(t for t in snap["tasks"] if not t["missing"])
    assert task["key"].startswith("JRA-") and task["url"].startswith("https://jira.demo") and task["jiraKeys"] == [task["key"]]
    assert any(t["missing"] for t in snap["tasks"])  # связь на задачу, которой нет в Jira
    entries = [e for e in client.get("/api/releases").json() if e["release"] == "DEMO-42"]
    assert sorted(e["source"] for e in entries) == ["jira", "sbertrack"]
    # повторное открытие — из кэша, СберТрек-снимок не подмешивается
    again = client.post("/api/releases/load", json={"release": "DEMO-42", "source": "jira"}, headers=H).json()
    assert again == {"snapshotId": r["snapshotId"], "cached": True, "source": "jira"}
    st = next(e for e in entries if e["source"] == "sbertrack")["snapshots"][0]["id"]
    assert client.get(f"/api/compare?base={st}&target={r['snapshotId']}").status_code == 400
    assert client.post("/api/releases/load", json={"release": "NOPE-1", "source": "jira"}, headers=H).status_code == 404


def test_load_release_from_two_jira_servers(tmp_path):
    def handler(request: httpx.Request):
        host, path = request.url.host, request.url.path
        if path.endswith("/issue/REL-7"):
            if host == "sec.example":
                return httpx.Response(404, json={"errorMessages": ["Issue Does Not Exist"]})
            raw = jira_issue("REL-7", "Релиз 7")
            raw["fields"]["issuelinks"] = [{"type": {"outward": "includes"}, "outwardIssue": {"key": "APP-1"}},
                                           {"type": {"inward": "is part of"}, "inwardIssue": {"key": "APP-2"}}]
            raw["fields"]["subtasks"] = [{"key": "APP-3"}]
            return httpx.Response(200, json=raw)
        jql = request.url.params["jql"]
        keys = jql[jql.index("(") + 1:-1].split(",")
        found = [{**jira_issue(k, f"Задача {k}"), "fields": {**jira_issue(k)["fields"], "summary": f"Задача {k}",
                  "issuetype": {"name": "Bug" if k == "APP-2" else "Story"}, "status": {"name": "Done", "statusCategory": {"key": "done"}}}}
                 for k in keys if k != "APP-3"]
        return httpx.Response(200, json={"total": len(found), "issues": found})

    write_env(tmp_path, "TRUETRACK_JIRA_URL=https://jira.example\nTRUETRACK_JIRA_TOKEN=pat-main-111\n"
                        "TRUETRACK_JIRA_2_NAME=Jira ИБ\nTRUETRACK_JIRA_2_URL=https://sec.example\nTRUETRACK_JIRA_2_TOKEN=pat-sec-222\n")
    client = make(tmp_path, jira_transport=httpx.MockTransport(handler))
    r = client.post("/api/releases/load", json={"release": "rel-7", "source": "jira"}, headers=H).json()
    tasks = {t["key"]: t for t in client.get(f"/api/snapshots/{r['snapshotId']}").json()["tasks"]}
    assert sorted(tasks) == ["APP-1", "APP-2", "APP-3"]
    assert tasks["APP-1"]["category"] == "story" and tasks["APP-2"]["category"] == "defect"
    assert tasks["APP-1"]["statusGroup"] == "done" and tasks["APP-3"]["missing"] is True
    assert tasks["APP-1"]["attributes"]["jira_server"]["value"] == "Jira"
    entry = next(e for e in client.get("/api/releases").json() if e["release"] == "REL-7")
    assert entry["source"] == "jira" and entry["jiraServer"] == ""
    # только второй сервер — там релиза нет
    r = client.post("/api/releases/load", json={"release": "REL-7", "source": "jira:Jira ИБ", "refresh": True}, headers=H)
    assert r.status_code == 404 and "«Jira ИБ»" in r.json()["error"]["message"]


# --- mTLS + TPM (Keycloak / СберТрек / helper) --------------------------------

from truetrack.auth_mtls import (AuthError, LocalMtlsTunnel, apply_set_cookies, authenticate,  # noqa: E402
                                 load_auth_config, main as auth_cli_main, render_pkcs11_cnf, sanitize_url)


def _setup_mtls_env(tmp_path, extra=""):
    cert = tmp_path / "client.pem"
    cert.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
    cnf = tmp_path / "pkcs11.cnf"
    cnf.write_text(render_pkcs11_cnf("/usr/lib64/ossl-modules/pkcs11.so", "/usr/lib64/pkcs11/tpm.so"), encoding="utf-8")
    write_env(tmp_path, f"""
TRUETRACK_AUTH_KEYCLOAK_HOST=sso.example
TRUETRACK_AUTH_REALM=corp
TRUETRACK_AUTH_CLIENT_ID=sbertrack
TRUETRACK_AUTH_REDIRECT_URI=https://tracker.example/swtr/redirect_uri
TRUETRACK_AUTH_SCOPES=openid profile
TRUETRACK_AUTH_CERT={cert}
TRUETRACK_AUTH_KEY_URI=pkcs11:model=TPM2;token=work;object=mtls;type=private
TRUETRACK_AUTH_PKCS11_CNF={cnf}
{extra}
""")
    return cert, cnf


def test_pkcs11_cnf_and_set_cookie_parsing():
    cnf = render_pkcs11_cnf("/usr/lib64/ossl-modules/pkcs11.so", "/usr/lib64/libtpm2_pkcs11.so")
    assert "openssl_conf = openssl_init" in cnf
    assert "module = /usr/lib64/ossl-modules/pkcs11.so" in cnf
    assert "pkcs11-module-path = /usr/lib64/libtpm2_pkcs11.so" in cnf
    jar = {}
    apply_set_cookies(jar, [
        "KEYCLOAK_SESSION=corp/abc==; Path=/auth/realms/corp/; Max-Age=46800; Secure; HttpOnly",
        "TEMP=old; Path=/",
    ])
    assert jar == {"KEYCLOAK_SESSION": "corp/abc==", "TEMP": "old"}
    apply_set_cookies(jar, ["TEMP=; Path=/; Max-Age=0"])
    assert jar == {"KEYCLOAK_SESSION": "corp/abc=="}
    assert sanitize_url("https://tracker.example/swtr/redirect_uri?code=SECRET&state=1") == "https://tracker.example/swtr/redirect_uri"


def test_local_mtls_tunnel_chunked_streaming(tmp_path):
    import socket, sys
    from threading import Thread
    stub = tmp_path / "fake_s_client.py"
    stub.write_text("""import os, sys
sys.stderr.write("dlopen: /usr/lib64/libtpm2_pkcs11.so\\n")
sys.stderr.flush()
req = b""
while b"\\r\\n\\r\\n" not in req:
    chunk = sys.stdin.buffer.read1(1024)
    if not chunk:
        break
    req += chunk
assert b"Host: sso.example" in req, req
assert os.environ.get("OPENSSL_CONF", "").endswith("pkcs11.cnf")
resp = (
    b"HTTP/1.1 302 Found\\r\\n"
    b"Location: https://tracker.example/swtr/redirect_uri?code=ONE_TIME_CODE\\r\\n"
    b"Set-Cookie: AUTH_SESSION_ID=a1; Path=/auth/realms/corp/; Secure; HttpOnly\\r\\n"
    b"Set-Cookie: KC_AUTH_SESSION_HASH=h1; Max-Age=60; Secure; HttpOnly\\r\\n"
    b"Set-Cookie: KC_RESTART=r1; Secure; HttpOnly\\r\\n"
    b"Set-Cookie: KEYCLOAK_IDENTITY=id1; Secure; HttpOnly\\r\\n"
    b"Set-Cookie: KEYCLOAK_SESSION=sess1; Max-Age=46800; Secure; HttpOnly\\r\\n"
    b"Content-Length: 0\\r\\n"
    b"Connection: close\\r\\n\\r\\n"
)
sys.stdout.buffer.write(resp)
sys.stdout.buffer.flush()
""", encoding="utf-8")
    cnf = tmp_path / "pkcs11.cnf"
    cnf.write_text("openssl_conf = openssl_init\n", encoding="utf-8")

    # Проверяем, что реальная команда s_client передаёт и -cert, и -key (PKCS#11 URI).
    real_tunnel = LocalMtlsTunnel(
        "sso.example", 443, cert_path=str(tmp_path / "c.pem"), key_uri="pkcs11:model=TPM2;type=private",
        openssl_conf=str(cnf), ca_file=str(tmp_path / "ca.pem"),
    )
    cmd = real_tunnel._build_command()
    assert cmd[:3] == ["openssl", "s_client", "-quiet"]
    assert "-cert" in cmd and "-key" in cmd and "pkcs11:model=TPM2;type=private" in cmd and "-CAfile" in cmd

    # Тестируем побайтовую перекачку _handle (recv / read1) без дедлока на коротком HTTP-запросе.
    tunnel = LocalMtlsTunnel(
        "sso.example", 443, cert_path=str(tmp_path / "c.pem"), key_uri="pkcs11:type=private",
        openssl_conf=str(cnf), timeout=10.0, command_builder=lambda: [sys.executable, str(stub)],
    )
    client_sock, server_sock = socket.socketpair()
    worker = Thread(target=tunnel._handle, args=(server_sock,), daemon=True)
    worker.start()
    try:
        client_sock.sendall(b"GET /auth/realms/corp/protocol/openid-connect/auth?a=1 HTTP/1.1\r\nHost: sso.example\r\nConnection: close\r\n\r\n")
        raw = b""
        while chunk := client_sock.recv(4096):
            raw += chunk
    finally:
        client_sock.close()
        worker.join(timeout=5.0)
    text = raw.decode("iso-8859-1")
    assert text.startswith("HTTP/1.1 302 Found")
    set_cookies = [line.split(":", 1)[1].strip() for line in text.split("\r\n") if line.lower().startswith("set-cookie:")]
    jar = {}
    apply_set_cookies(jar, set_cookies)
    assert set(jar) == {"AUTH_SESSION_ID", "KC_AUTH_SESSION_HASH", "KC_RESTART", "KEYCLOAK_IDENTITY", "KEYCLOAK_SESSION"}
    assert tunnel.last_stderr() == ""  # шум libtpm2_pkcs11.so отфильтрован


def test_mtls_keycloak_only_and_waf_error(tmp_path):
    from truetrack.journal import Journal
    _setup_mtls_env(tmp_path, "TRUETRACK_AUTH_MODE=keycloak")
    cfg = load_auth_config(tmp_path)
    assert cfg.ready and cfg.mode == "keycloak"

    visited = []
    def requester(url, headers, use_mtls):
        visited.append((url, dict(headers), use_mtls))
        assert use_mtls is True
        if len(visited) == 1:
            return httpx.Response(302, headers=[
                ("Location", "/auth/realms/corp/login-actions/authenticate?tab=1"),
                ("Set-Cookie", "AUTH_SESSION_ID=KC_SECRET_1; Path=/auth/realms/corp/; Secure; HttpOnly"),
            ])
        assert "AUTH_SESSION_ID=KC_SECRET_1" in headers.get("Cookie", "")
        return httpx.Response(302, headers=[
            ("Location", "https://tracker.example/swtr/redirect_uri?state=s1&code=TOP_SECRET_CODE"),
            ("Set-Cookie", "KC_AUTH_SESSION_HASH=KC_SECRET_2; Max-Age=60"),
            ("Set-Cookie", "KC_RESTART=KC_SECRET_3"),
            ("Set-Cookie", "KEYCLOAK_IDENTITY=KC_SECRET_4"),
            ("Set-Cookie", "KEYCLOAK_SESSION=KC_SECRET_5; Max-Age=46800"),
        ])

    journal = Journal()
    result = authenticate(cfg, journal=journal, requester=requester)
    # На домен приложения не уходили
    assert len(visited) == 2 and all("sso.example" in u for u, _, _ in visited)
    assert set(result.cookies) == {"AUTH_SESSION_ID", "KC_AUTH_SESSION_HASH", "KC_RESTART", "KEYCLOAK_IDENTITY", "KEYCLOAK_SESSION"}
    logged = json.dumps(journal.since(0), ensure_ascii=False)
    assert "TOP_SECRET_CODE" not in logged and "KC_SECRET_5" not in logged

    # WAF без клиентского сертификата редиректит на error.html
    def waf_reject(url, headers, use_mtls):
        return httpx.Response(302, headers={"Location": "https://sso.example/error/error.html"})
    with pytest.raises(AuthError, match="WAF"):
        authenticate(cfg, requester=waf_reject)


def test_mtls_full_app_oidc_flow_and_auto_refresh(tmp_path):
    _setup_mtls_env(tmp_path, "TRUETRACK_AUTH_APP_START_URL=https://tracker.example/swtr/\n")
    auth_calls = []

    def auth_requester(url, headers, use_mtls):
        auth_calls.append((url, dict(headers), use_mtls))
        if url == "https://tracker.example/swtr/":
            assert use_mtls is False
            return httpx.Response(302, headers=[
                ("Location", "https://sso.example/auth/realms/corp/protocol/openid-connect/auth?state=APP_STATE"),
                ("Set-Cookie", "OIDC_STATE=APP_STATE; HttpOnly"),
            ])
        if "sso.example" in url:
            assert use_mtls is True
            assert "OIDC_STATE" not in headers.get("Cookie", "")  # куки приложения не утекают в Keycloak
            n = sum(1 for u, _, _ in auth_calls if "sso.example" in u)
            return httpx.Response(302, headers=[
                ("Location", f"https://tracker.example/swtr/redirect_uri?state=APP_STATE&code=CODE_{n}"),
                ("Set-Cookie", f"KEYCLOAK_SESSION=kc-sess-{n}; Max-Age=46800"),
            ])
        assert use_mtls is False
        assert "OIDC_STATE=APP_STATE" in headers.get("Cookie", "")
        assert "KEYCLOAK_SESSION" not in headers.get("Cookie", "")  # куки Keycloak не утекают в приложение
        code = url.rsplit("code=", 1)[1]
        return httpx.Response(200, headers=[("Set-Cookie", f"SESSION=sber-{code}; HttpOnly")])

    tracker_hits = []
    def tracker_handler(request: httpx.Request):
        tracker_hits.append(request.headers.get("cookie"))
        # На второй загрузке имитируем истечение сессии (302 на SSO) — TrueTrack должен сам перелогиниться.
        if request.headers.get("cookie") == "OIDC_STATE=APP_STATE; SESSION=sber-CODE_1" and len(tracker_hits) == 3:
            return httpx.Response(302, headers={"Location": "https://sso.example/auth/realms/corp/protocol/openid-connect/auth"})
        body = json.loads(request.content)
        if request.url.path == LINK_FIND:
            items = [{"source": "REL-1", "destination": "A-1"}] if body["page"]["page"]["page"] == 1 else []
            return httpx.Response(200, json={"items": items})
        return httpx.Response(200, json={"items": [{"unit": {"code": "A-1", "summary": "Задача", "status": "Готово"}}]})

    client = make(tmp_path, origin="https://tracker.example",
                  tracker_transport=httpx.MockTransport(tracker_handler),
                  auth_requester=auth_requester)
    st = client.get("/api/status").json()
    assert st["auth"]["ready"] is True and st["auth"]["mode"] == "app" and st["tracker"]["hasCookie"] is False

    # Первая загрузка без Cookie — автологин через TPM/mTLS!
    r1 = client.post("/api/releases/load", json={"release": "REL-1"}, headers=H)
    assert r1.status_code == 200 and r1.json()["cached"] is False
    st = client.get("/api/status").json()
    assert st["tracker"]["hasCookie"] is True and st["tracker"]["cookieSource"] == "mtls"
    assert "SESSION" in st["tracker"]["cookieNames"]

    # Обновление при протухшей сессии (302) — автоматический перевход и повтор запроса!
    r2 = client.post("/api/releases/load", json={"release": "REL-1", "refresh": True}, headers=H)
    assert r2.status_code == 200
    assert tracker_hits[-1] == "OIDC_STATE=APP_STATE; SESSION=sber-CODE_2"
    journal = json.dumps(client.get("/api/journal").json(), ensure_ascii=False)
    assert "sber-CODE_1" not in journal and "sber-CODE_2" not in journal and "kc-sess-1" not in journal


def test_external_helper_mode_and_cli_json(tmp_path, capsys):
    import sys
    helper = tmp_path / "auth_cookies.py"
    helper.write_text("""import json, sys
print("dlopen: /usr/lib64/libtpm2_pkcs11.so")
print(json.dumps({"KEYCLOAK_SESSION": "helper-secret-1", "SESSION": "app-secret-2"}))
""", encoding="utf-8")
    write_env(tmp_path, f"TRUETRACK_AUTH_HELPER={sys.executable} {helper} --mtls --json\n")
    client = make(tmp_path, origin="https://tracker.example")
    res = client.post("/api/tracker/auth", headers=H)
    assert res.status_code == 200
    st = res.json()
    assert st["tracker"]["hasCookie"] is True and st["tracker"]["cookieSource"] == "helper"
    assert sorted(st["tracker"]["cookieNames"]) == ["KEYCLOAK_SESSION", "SESSION"]
    assert "helper-secret-1" not in json.dumps(st)
    assert "helper-secret-1" not in json.dumps(client.get("/api/journal").json())

    # CLI режим --json отдаёт JSON-объект одной строкой
    assert auth_cli_main(["--home", str(tmp_path), "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip())
    assert out == {"KEYCLOAK_SESSION": "helper-secret-1", "SESSION": "app-secret-2"}
