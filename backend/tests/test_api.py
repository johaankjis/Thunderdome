import json

import pytest
from fastapi.testclient import TestClient

from thunderdome.app import create_app
from thunderdome.runners import RecordedRun, import_recording
from thunderdome.seed_samples import seed
from .conftest import EXAMPLES

OWNER = "test-owner-" + "1234567890" * 3
AUTH = {"Authorization": "Bearer " + OWNER}
FIGHTER = {"tool": "claude", "tool_name": "Claude Code"}


@pytest.fixture
def api(tmp_path, monkeypatch, contract):
    monkeypatch.setenv("TD_DB", str(tmp_path / "api.sqlite"))
    monkeypatch.setenv("TD_OWNER_TOKEN", OWNER)
    monkeypatch.delenv("TD_LIVE_FIGHTS", raising=False)
    monkeypatch.delenv("TD_STATIC_DIR", raising=False)

    def checked(response, definition, status=200):
        assert response.status_code == status, response.text
        return contract(definition, response.json())

    return checked


def add_fight(client, check):
    bug = check(client.post("/api/bugs", headers=AUTH, json={
        "title": "Split loses cents", "type": "python", "report": "Fix the missing cent.",
    }), "Bug", 201)
    return check(client.post("/api/fights", headers=AUTH, json={
        "bug_id": bug["id"], "kind": "official", "limit_ms": 600000, "a": FIGHTER, "b": FIGHTER,
    }), "Fight", 201)


def error(check, response, status, code):
    assert check(response, "Error", status)["error"]["code"] == code


def test_routes_and_public_schemas(api, contract):
    app = create_app()
    with TestClient(app) as client:
        assert api(client.get("/api/health"), "Health")["live_fights_enabled"] is False
        assert api(client.get("/api/fights"), "FightList") == {"fights": []}
        official = api(client.get("/api/scoreboard"), "Scoreboard")
        assert official["kind"] == "official"
        assert official["total_fights"] == 0
        error(api, client.get("/api/scoreboard?kind=experiment"), 400, "not_scored")
        error(api, client.get("/api/scoreboard?kind=wrong"), 422, "validation_error")
        for path in ("", "/events", "/events/stream", "/replay"):
            error(api, client.get("/api/fights/f_missing" + path), 404, "not_found")
        for path in ("/api/unknown", "/docs", "/redoc", "/openapi.json"):
            error(api, client.get(path), 404, "not_found")
        for query in ("?kind=no", "?status=gone", "?limit=0", "?limit=101"):
            error(api, client.get("/api/fights" + query), 422, "validation_error")

        pending = add_fight(client, api)
        url = "/api/fights/" + pending["id"]
        assert api(client.get(url), "Fight") == pending
        assert api(client.get(url + "/events"), "EventList") == {"events": []}
        error(api, client.get(url + "/events?after=-1"), 422, "validation_error")
        error(api, client.get(url + "/events/stream", headers={"Last-Event-ID": "no"}), 422, "validation_error")
        error(api, client.get(url + "/replay"), 409, "not_finished")
        error(api, client.post(url + "/start", headers=AUTH), 409, "live_fights_disabled")
        ended = api(client.post(url + "/no-contest", headers=AUTH, json={"reason": "Setup failed"}), "Fight")
        assert ended["status"] == "no_contest"
        error(api, client.post(url + "/no-contest", headers=AUTH, json={"reason": "Again"}), 409, "already_over")

        assert seed(app.state.database) == 3
        assert seed(app.state.database) == 0
        runner = RecordedRun(EXAMPLES / "run-standin")
        assert import_recording(app.state.database, runner, runner.fight_id)
        imported = "/api/fights/" + runner.fight_id
        fight = api(client.get(imported), "Fight")
        assert fight["kind"] == "sample" and fight["decision"]["winner"] == "a"
        replay = api(client.get(imported + "/replay"), "Replay")
        events = api(client.get(imported + "/events"), "EventList")["events"]
        assert replay == {"fight": fight, "events": events}
        for e in events:
            contract("Event", e)
        assert api(client.get(imported + "/events?after=2"), "EventList")["events"] == events[2:]
        assert api(client.get(imported + "/events?after=999999999999999999999"), "EventList")["events"] == []
        assert [item["id"] for item in events] == list(range(1, len(events) + 1))
        assert events[0]["type"] == "fight_start" and events[-1]["type"] == "decision"
        for query in ("?kind=sample", "?status=finished", "?kind=sample&status=finished&limit=1"):
            listing = api(client.get("/api/fights" + query), "FightList")["fights"]
            assert listing[0]["id"] == runner.fight_id
            assert all(f["bug"]["report"] is None and all(c["patch"] is None for c in f["corners"].values())
                       for f in listing)
        samples = api(client.get("/api/scoreboard?kind=sample"), "Scoreboard")
        assert (samples["total_fights"], samples["no_contests"]) == (3, 1)
        official = api(client.get("/api/scoreboard"), "Scoreboard")
        assert (official["total_fights"], official["no_contests"], official["tools"]) == (0, 1, [])
        for path in EXAMPLES.glob("replay-*.json"):
            data = json.loads(path.read_text())
            replay_path = "/api/fights/" + data["fight"]["id"] + "/replay"
            assert api(client.get(replay_path), "Replay") == data
        frames = client.get(imported + "/events/stream", headers={"Last-Event-ID": "2"})
        assert frames.status_code == 200 and frames.headers["content-type"].startswith("text/event-stream")
        data = frames.text.strip().split("\n\n")
        assert data.pop() == "event: end\ndata: {}"
        received = []
        for frame in data:
            id_line, event_line, payload = frame.splitlines()
            item = contract("Event", json.loads(payload.removeprefix("data: ")))
            assert id_line == f"id: {item['id']}" and event_line == "event: fight_event"
            received.append(item)
        assert received == events[2:]
        assert client.get(imported + "/events/stream?after=999").text == "event: end\ndata: {}\n\n"

    with TestClient(create_app()) as client:
        assert api(client.get(imported + "/replay"), "Replay")["events"] == events
        assert api(client.get(url), "Fight") == ended


@pytest.mark.parametrize(("configured", "header", "status", "code"), [
    (None, AUTH, 503, "owner_access_disabled"),
    ("too-short", AUTH, 503, "owner_access_disabled"),
    (OWNER, {}, 401, "unauthorized"),
    (OWNER, {"Authorization": "Bearer incorrect"}, 401, "unauthorized"),
    (OWNER, {"Authorization": "Basic " + OWNER}, 401, "unauthorized"),
])
def test_all_owner_routes_require_auth(api, monkeypatch, configured, header, status, code):
    if configured is None:
        monkeypatch.delenv("TD_OWNER_TOKEN")
    else:
        monkeypatch.setenv("TD_OWNER_TOKEN", configured)
    with TestClient(create_app()) as client:
        for path in ("/api/bugs", "/api/fights", "/api/fights/missing/start", "/api/fights/missing/no-contest",
                     "/api/fights/missing/cancel", "/api/unknown", "/api/owner/exports/f_missing/retry", "/api/owner/exports/f_missing/approve"):
            error(api, client.post(path, headers=header, content="{"), status, code)
        for path in ("/api/owner", "/api/owner/options", "/api/owner/exports", "/api/owner/exports/f_missing/files", "/api/owner/unknown"):
            error(api, client.get(path, headers=header), status, code)
        error(api, client.delete("/api/unknown", headers=header), status, code)


@pytest.mark.parametrize("setting", (None, "0", "true", "01", "1", "standin", "real"))
def test_live_switch_and_validation(api, monkeypatch, setting):
    if setting is not None:
        monkeypatch.setenv("TD_LIVE_FIGHTS", setting)
    with TestClient(create_app()) as client:
        mode = setting if setting in ("real", "standin") else "off"
        health = api(client.get("/api/health"), "Health")
        assert health["live_mode"] == mode
        assert health["live_fights_enabled"] == (mode != "off")
        options = api(client.get("/api/owner/options", headers=AUTH), "OwnerOptions")
        assert options["live_mode"] == mode and options["active_fight_id"] is None
        if mode != "off":
            assert [bug["id"] for bug in options["bugs"]] == ["b_tabsplit"]
        fight = add_fight(client, api)
        url = "/api/fights/" + fight["id"]
        response = client.post(url + "/start", headers=AUTH)
        error(api, response, 409, "live_fights_disabled" if mode == "off" else "rules_not_approved")
        assert api(client.get(url), "Fight") == fight
        for path, body in (
            ("/api/bugs", "{"),
            ("/api/bugs", '{"title":"", "type":"python", "report":"x"}'),
            ("/api/fights", '{"bug_id":"x","kind":"official"}'),
            (url + "/no-contest", '{"reason":1}'),
        ):
            error(api, client.post(path, headers={**AUTH, "Content-Type": "application/json"}, content=body),
                  422, "validation_error")


def test_static_frontend_and_no_path_escape(api, monkeypatch, tmp_path):
    directory = tmp_path / "dist"
    directory.mkdir()
    (directory / "index.html").write_text("<h1>Thunderdome</h1>")
    (directory / "app.js").write_text("export {}")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    (directory / "linked.txt").symlink_to(outside)
    monkeypatch.setenv("TD_STATIC_DIR", str(directory))
    with TestClient(create_app()) as client:
        assert client.get("/").text == "<h1>Thunderdome</h1>"
        assert client.get("/fight/f_test").text == "<h1>Thunderdome</h1>"
        assert client.get("/app.js").text == "export {}"
        assert client.head("/app.js").content == b""
        for url in ("/%2e%2e/outside.txt", "/%2e%2e%5coutside.txt", "/linked.txt", "/api/missing"):
            error(api, client.get(url), 404, "not_found")


def test_stream_observes_terminal_transition_after_connecting(api, contract, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    app = create_app()
    database = app.state.database
    first_batch = Event()
    read = database.events

    def observed_events(db, fight_id, after=0, **kwargs):
        result = read(db, fight_id, after, **kwargs)
        first_batch.set()
        return result

    monkeypatch.setattr(database, "events", observed_events)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        fight = add_fight(client, api)
        url = "/api/fights/" + fight["id"]
        with database.transaction(write=True) as db:
            database.transition(db, fight["id"], "running")
        response = pool.submit(client.get, url + "/events/stream")
        try:
            assert first_batch.wait(timeout=5)
        finally:
            client.post(url + "/no-contest", headers=AUTH, json={"reason": "Setup failed midstream"})
        frames = response.result(timeout=5).text.strip().split("\n\n")
        assert frames[-1] == "event: end\ndata: {}"
        events = [contract("Event", json.loads(frame.splitlines()[-1].removeprefix("data: ")))
                  for frame in frames[:-1]]
        assert [e["type"] for e in events] == ["fight_start", "no_contest"]


def test_private_text_of_the_owner_is_refused_and_not_changed(api):
    with TestClient(create_app()) as client:
        url = "/api/fights/" + add_fight(client, api)["id"]
        private = "Ask someone@" + "example.org"
        for path, body in (("/api/bugs", {"title": "x", "type": "python", "report": private}),
                           (url + "/no-contest", {"reason": private})):
            error(api, client.post(path, headers=AUTH, json=body), 422, "private_text")
        assert api(client.get(url), "Fight")["status"] == "pending"
