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


def test_jira_refresh_with_token_from_env_file(tmp_path):
    seen = []
    (tmp_path / ".env").write_text("# jira\nTRUETRACK_JIRA_TOKEN='secret-pat-123'\n")
    client = make(tmp_path, jira_transport=jira_transport(seen))
    r = client.put("/api/jira", json={"base": "https://jira.example/", "releaseJql": 'fixVersion = "{release}"'}, headers=H)
    assert r.json()["jira"] == {"base": "https://jira.example", "baseFromEnv": False, "caFile": None,
                                "releaseJql": 'fixVersion = "{release}"', "hasToken": True, "tokenSource": "env", "demo": False}
    snap = demo42(client)["snapshots"][0]["id"]
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    assert all(req.headers["authorization"] == "Bearer secret-pat-123" for req in seen)
    issue = view["issues"][view["keys"][0]]
    assert issue["status"] == "In Progress" and issue["links"][0] == {"key": "SEC-1", "label": "is blocked by", "summary": "Ревью ИБ", "status": "Open", "type": ""}
    assert len(issue["comments"]) == 5 and issue["commentCount"] == 7
    assert view["release"]["jql"] == 'fixVersion = "DEMO-42"' and "JRA-9001" in view["issues"]
    assert any('fixVersion = "DEMO-42"' == req.url.params.get("jql") for req in seen)
    # кэш переживает перезапуск, токен в журнал не попадает
    again = make(tmp_path, jira_transport=jira_transport([]))
    assert again.get(f"/api/snapshots/{snap}/jira").json()["issues"][view["keys"][0]]["summary"] == "Заголовок"
    assert "secret-pat-123" not in json.dumps(client.get("/api/journal").json())


def test_jira_missing_keys_and_strict_fallback(tmp_path):
    seen = []
    client = make(tmp_path)
    snap = demo42(client)["snapshots"][0]["id"]
    keys = client.get(f"/api/snapshots/{snap}/jira").json()["keys"]
    client = make(tmp_path, jira_transport=jira_transport(seen, existing={keys[0]}, strict=True))
    client.put("/api/jira", json={"base": "https://jira.example", "token": "pat-xyz-000"}, headers=H)
    view = client.post(f"/api/snapshots/{snap}/jira", headers=H).json()
    assert view["issues"][keys[0]]["missing"] is False and view["issues"][keys[1]]["missing"] is True
    assert view["release"] is None


def test_jira_errors(tmp_path):
    client = make(tmp_path, jira_transport=jira_transport([], status=401))
    snap = demo42(client)["snapshots"][0]["id"]
    assert client.put("/api/jira", json={"base": "https://jira.example", "releaseJql": "project = X"}, headers=H).status_code == 400
    client.put("/api/jira", json={"base": "https://jira.example"}, headers=H)
    assert "токена Jira" in client.post(f"/api/snapshots/{snap}/jira", headers=H).json()["error"]["message"]
    client.put("/api/jira", json={"base": "https://jira.example", "token": "pat-xyz-000"}, headers=H)
    r = client.post("/api/jira/check", headers=H)
    assert r.status_code == 401 and client.get("/api/status").json()["jira"]["hasToken"] is False
    ok = make(tmp_path, jira_transport=jira_transport([]))
    ok.put("/api/jira", json={"base": "https://jira.example", "token": "pat-xyz-000"}, headers=H)
    assert ok.post("/api/jira/check", headers=H).json()["user"] == "Пётр"
