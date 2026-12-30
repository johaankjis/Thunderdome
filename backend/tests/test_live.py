import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from thunderdome.app import create_app
from thunderdome.live import LiveController, LiveTiming, process_start
from thunderdome.live_results import BUG_ID
from .conftest import ROOT
from .test_api import AUTH, OWNER


def wait_for(read, description):
    end = time.monotonic() + 6
    while time.monotonic() < end:
        result = read()
        if result is not None and result is not False:
            return result
        time.sleep(0.015)
    pytest.fail(f"Timed out waiting for {description}")


@pytest.fixture
def live_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TD_DB", str(tmp_path / "fights.sqlite"))
    monkeypatch.setenv("TD_OWNER_TOKEN", OWNER)
    monkeypatch.setenv("TD_LIVE_FIGHTS", "standin")
    return tmp_path / "runs"


def create(client, *, scripts=None, kind="sample", bug=BUG_ID, limit=1001):
    a, b = ({"tool": f"sample-{key}", "tool_name": f"Sample Tool {key.upper()}"} for key in ("a", "b"))
    if kind == "experiment":
        a, b = {"tool": "claude", "tool_name": "Claude Code"}, {"tool": "codex", "tool_name": "Codex"}
    payload = {"bug_id": bug, "kind": kind, "limit_ms": limit, "a": a, "b": b}
    if scripts:
        payload["standin"] = dict(zip(("a", "b"), scripts))
    response = client.post("/api/fights", headers=AUTH, json=payload)
    assert response.status_code == 201, response.text
    return "/api/fights/" + response.json()["id"]


def start(client, url, contract):
    reply = client.post(url + "/start", headers=AUTH)
    assert reply.status_code == 202, reply.text
    fight = contract("Fight", reply.json())
    assert (fight["status"], fight["stage"], fight["started_at"]) == ("pending", "preparing", None)
    return fight["id"]


def stage(client, url, name):
    def ready():
        fight = client.get(url).json()
        return fight if fight["stage"] == name else None
    return wait_for(ready, name)


def replay(client, url, contract):
    def finished():
        response = client.get(url + "/replay")
        return response.json() if response.status_code == 200 else None
    return contract("Replay", wait_for(finished, "replay"))


def controller(database):
    with database.transaction() as db:
        return dict(database.active(db))


def test_standin_streams_before_grading_and_matches_replay(live_env, contract, monkeypatch):
    app = create_app(live_directory=live_env)
    database = app.state.database
    live_frame = Event()
    original = database.events

    def read(db, fight_id, after=0, **kwargs):
        entries = original(db, fight_id, after, **kwargs)
        if any(item["type"] == "message" for item in entries):
            state = database.require_fight(db, fight_id)
            if state["stage"] == "fighting":
                live_frame.set()
        return entries

    monkeypatch.setattr(database, "events", read)
    with TestClient(app) as client, ThreadPoolExecutor() as threads:
        url = create(client)
        start(client, url, contract)
        pid = controller(database)["controller_pid"]
        assert b"TD_OWNER_TOKEN=" not in Path(f"/proc/{pid}/environ").read_bytes()
        result = threads.submit(client.get, url + "/events/stream")
        assert live_frame.wait(4)
        raw = result.result(6).text.strip().split("\n\n")
        assert raw.pop() == "event: end\ndata: {}"
        stream = [contract("Event", json.loads(frame.splitlines()[-1][6:])) for frame in raw]
        data = replay(client, url, contract)
        assert data["events"] == stream
        assert [item["id"] for item in stream] == list(range(1, len(stream) + 1))
        assert stream[0]["type"] == "fight_start" and stream[-1]["type"] == "decision"
        assert [item["type"] for item in stream].count("file_edit") == 2
        assert data["fight"]["decision"]["winner"] == "a"
        assert data["fight"]["corners"]["a"]["grade"]["valid"]
        assert not data["fight"]["corners"]["b"]["grade"]["valid"]
        assert not Path(f"/proc/{pid}").exists() and not list(live_env.glob(".*.work"))


@pytest.mark.parametrize(("scripts", "code", "event"), [
    (("good", "crash"), None, "crash"),
    (("slow", "good"), None, "timeout"),
    (("login", "wrong"), "login", "no_contest"),
    (("good", "usage_limit"), "usage_limit", "no_contest"),
    (("setup_failure", "good"), "setup_failed", "no_contest"),
])
def test_standin_results(live_env, contract, scripts, code, event):
    with TestClient(create_app(live_directory=live_env)) as client:
        url = create(client, scripts=scripts)
        start(client, url, contract)
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == code
        assert event in [item["type"] for item in data["events"]]
        if code is None:
            assert data["fight"]["decision"]["winner"] == ("b" if event == "timeout" else "a")
        if code == "setup_failed":
            assert data["fight"]["started_at"] is None
            assert [item["type"] for item in data["events"]] == ["no_contest"]
        assert not list(live_env.glob(".*.work"))


def test_a_waiting_review_frees_the_ring(live_env, contract):
    with TestClient(create_app(live_directory=live_env)) as client:
        url = create(client, scripts=("review", "good"))
        start(client, url, contract)
        deadline = time.monotonic() + 30
        while client.get("/api/health").json()["active_fight_id"]:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        fight = contract("Fight", client.get(url).json())
        assert (fight["status"], fight["stage"]) == ("grading", None)
        assert [item["code"] for item in fight["corners"]["a"]["reviews"]] == ["ungraded_change"]
        assert client.get(url + "/replay").json()["error"]["code"] == "not_finished"
        other = create(client, scripts=("wrong", "crash"))
        start(client, other, contract)
        replay(client, other, contract)
        body = {"corner": "a", "review": 0, "ruling": "foul", "note": "The amounts are no longer checked",
                "patch_sha256": client.get(url.replace("/api/", "/api/owner/") + "/review", headers=AUTH).json()["corners"]["a"]["patch_sha256"]}
        assert client.post(url + "/review", headers=AUTH, json=body).status_code == 200
        assert replay(client, url, contract)["fight"]["decision"]["winner"] == "b"


@pytest.mark.parametrize("when", ("preparing", "fighting", "grading"))
def test_cancel_standin_in_each_stage(live_env, contract, when):
    app = create_app(live_directory=live_env, live_timing=LiveTiming(poll=0.02))
    with TestClient(app) as client:
        url = create(client)
        start(client, url, contract)
        stage(client, url, when)
        pid = controller(app.state.database)["controller_pid"]
        status = client.post(url + "/no-contest", headers=AUTH, json={"reason": "Done"})
        assert status.json()["error"]["code"] == "fight_active"
        stopped = client.post(url + "/cancel", headers=AUTH)
        assert stopped.status_code == 202
        assert contract("Fight", stopped.json())["stage"] == "stopping"
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == "cancelled"
        assert client.post(url + "/cancel", headers=AUTH).json()["error"]["code"] == "not_active"
        assert not Path(f"/proc/{pid}").exists() and not list(live_env.glob(".*.work"))


def test_shutdown_stops_controller(live_env, contract):
    app = create_app(live_directory=live_env)
    with TestClient(app) as client:
        url = create(client, scripts=("slow", "good"), limit=10000)
        start(client, url, contract)
        stage(client, url, "fighting")
        pid = controller(app.state.database)["controller_pid"]
    assert not Path(f"/proc/{pid}").exists()
    assert not list(live_env.glob(".*.work"))
    with TestClient(create_app(live_directory=live_env)) as client:
        assert replay(client, url, contract)["fight"]["no_contest_code"] == "cancelled"


def test_simultaneous_starts_across_processes(live_env):
    app = create_app(live_directory=live_env)
    script = """import json, os, sys, time
from pathlib import Path
from fastapi.testclient import TestClient
from thunderdome.app import create_app
runs = Path(sys.argv[1])
with TestClient(create_app(live_directory=runs)) as client:
    (runs.parent / "ready").touch()
    while not (runs.parent / "go").exists():
        time.sleep(.005)
    headers = {"Authorization": "Bearer " + os.environ["TD_OWNER_TOKEN"]}
    response = client.post(sys.argv[2] + "/start", headers=headers)
    print(json.dumps({"status": response.status_code, "body": response.json()}), flush=True)
    while not (runs.parent / "release").exists():
        time.sleep(.005)
"""
    with TestClient(app) as client:
        a = create(client, scripts=("slow", "good"), limit=10000)
        b = create(client, scripts=("slow", "good"), limit=10000)
        process = subprocess.Popen([sys.executable, "-c", script, str(live_env), b],
                                   cwd=ROOT / "backend", text=True, stdout=subprocess.PIPE)
        try:
            wait_for((live_env.parent / "ready").exists, "second referee")
            (live_env.parent / "go").touch()
            own = client.post(a + "/start", headers=AUTH)
            # Keep both referees alive through the race and the independent invariant check.
            with app.state.database.transaction(write=True) as db, pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE fights SET stage = 'preparing' WHERE stage IS NULL")
        finally:
            (live_env.parent / "release").touch()
            try:
                output = process.communicate(timeout=6)[0]
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        other = json.loads(output)
        assert sorted([own.status_code, other["status"]]) == [202, 409]
        error = own.json() if own.status_code == 409 else other["body"]
        assert error["error"]["code"] == "fight_in_progress"


def fake_command(tmp_path, body):
    script = tmp_path / "controller.py"
    script.write_text("""import json, os, signal, sys, time
from pathlib import Path
folder = Path(sys.argv[1]) / os.environ["TD_RUN_ID"]
folder.mkdir()
def save(name, data):
    temporary = folder / (name + ".tmp")
    temporary.write_text(json.dumps(data))
    temporary.replace(folder / name)
def clean():
    (folder / "cleaned").touch()
now = time.time_ns() // 1000000
""" + body)
    return [sys.executable, str(script), str(tmp_path / "runs")]


@pytest.mark.parametrize(("body", "expected"), [
    ("raise SystemExit(4)", "setup_failed"),
    ('clean()\nsave("result.json", {"no_contest_reasons": ["could not collect a patch"]})\nraise SystemExit(3)', "grading_failed"),
    ('(folder / "events-a.jsonl").write_bytes(b"x" * (2**20))\ntime.sleep(5)', "cleanup_failed"),
    ('save("result.json", {"no_contest_reasons": ["lost the connection to a fighter"]})\nraise SystemExit(3)', "cleanup_failed"),
    ('clean()\nsave("result.json", {"no_contest_reasons": ["cleanup failed"]})\nraise SystemExit(3)', "cleanup_failed"),
    ('clean()\nsave("result.json", {"no_contest_reasons": ["lost the connection to a fighter"]})\nraise SystemExit(3)', "connection_lost"),
    ("raise SystemExit(9)", "cleanup_failed"),
    ('''with (folder / "events-b.jsonl").open("w", buffering=1) as log:
    log.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                         "text": "sk-" + "ant-" + "x" * 20}}) + "\\n")
time.sleep(5)''', "cleanup_failed"),
    ('''def stop(*_):
    clean()
    sys.exit(3)
signal.signal(signal.SIGTERM, stop)
with (folder / "events-b.jsonl").open("w", buffering=1) as log:
    log.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                         "text": "sk-" + "ant-" + "x" * 20}}) + "\\n")
    log.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "later"}}) + "\\n")
time.sleep(5)''', "unsafe_output"),
    ('''signal.signal(signal.SIGTERM, signal.SIG_IGN)
with (folder / "events-b.jsonl").open("w", buffering=1) as log:
    log.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                         "text": "sk-" + "ant-" + "x" * 20}}) + "\\n")
    while True:
        time.sleep(.02)
        log.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "later"}}) + "\\n")''', "cleanup_failed"),
])
def test_real_mode_uses_fake_controller_for_failure(live_env, contract, monkeypatch, body, expected):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    command = fake_command(live_env.parent, """
for corner in ("a", "b"):
    save(f"start-{corner}.json", {"start_ms": now})
(folder / "stage").write_text("fighting")
""" + body + "\n")
    timing = LiveTiming(poll=0.02, stop_grace=0.3)
    with TestClient(create_app(live_directory=live_env, live_command=command, live_timing=timing)) as client:
        url = create(client, kind="experiment", limit=600000)
        start(client, url, contract)
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == expected
        assert all(entry["type"] != "message" for entry in data["events"])


def test_half_line_and_single_start(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    command = fake_command(live_env.parent, """
save("start-b.json", {"start_ms": now})
(folder / "stage").write_text("fighting")
with (folder / "events-b.jsonl").open("w", buffering=1) as log:
    log.write('malformed\\n{"type":"item.completed","item":')
    log.flush()
    (folder / "half").touch()
    while not (folder / "resume").exists():
        time.sleep(0.015)
    log.write('{"type":"agent_message","text":"One full line"}}\\n')
    time.sleep(.2)
raise SystemExit(3)
""")
    timing = LiveTiming(poll=0.02, second_start_grace=0.03)
    with TestClient(create_app(live_directory=live_env, live_command=command, live_timing=timing)) as client:
        url = create(client, kind="experiment", limit=600000)
        fight_id = start(client, url, contract)
        folder = live_env / fight_id[2:]
        stage(client, url, "fighting")
        assert [item["type"] for item in client.get(url + "/events").json()["events"]] == ["fight_start"]
        (folder / "resume").touch()
        data = replay(client, url, contract)
        assert [item["type"] for item in data["events"]] == ["fight_start", "message", "no_contest"]


@pytest.mark.parametrize(("cancel", "expected"), [(True, "cleanup_failed"), (False, "timed_out")])
def test_forced_stop_waits_for_process_exit(live_env, contract, cancel, expected):
    command = fake_command(live_env.parent, """
signal.signal(signal.SIGTERM, signal.SIG_IGN)
(folder / "ready").touch()
while True:
    time.sleep(0.02)
""")
    timing = LiveTiming(poll=0.02, stop_grace=0.15, overtime=-0.5)
    app = create_app(live_directory=live_env, live_command=command, live_timing=timing)
    with TestClient(app) as client:
        url = create(client)
        fight_id = start(client, url, contract)
        pid = controller(app.state.database)["controller_pid"]
        wait_for(lambda: (live_env / fight_id[2:] / "ready").exists(), "controller signal handler")
        if cancel:
            assert client.post(url + "/cancel", headers=AUTH).status_code == 202
            assert client.post(url + "/cancel", headers=AUTH).status_code == 202
        stage(client, url, "stopping")
        assert process_start(pid) is not None
        assert replay(client, url, contract)["fight"]["no_contest_code"] == expected
        assert not Path(f"/proc/{pid}").exists()


def test_unexpected_error_stops_the_fight_but_not_the_supervisor(live_env, contract, monkeypatch, caplog):
    publish = LiveController.publish
    monkeypatch.setattr(LiveController, "publish", lambda *args, **kwargs: {}["private fighter text"])
    with TestClient(create_app(live_directory=live_env, live_timing=LiveTiming(poll=0.02))) as client:
        broken = replay(client, "/api/fights/" + start(client, create(client), contract), contract)
        assert broken["fight"]["no_contest_code"] == "other"
        assert not list(live_env.glob(".*.work"))
        assert "KeyError" in caplog.text and "private fighter text" not in caplog.text
        monkeypatch.setattr(LiveController, "publish", publish)
        url = create(client)
        start(client, url, contract)
        assert replay(client, url, contract)["fight"]["status"] == "finished"


def test_export_routes_are_wired_and_owner_only(live_env):
    with TestClient(create_app(live_directory=live_env)) as client:
        assert client.get("/api/owner/exports").status_code == 401
        assert client.post("/api/owner/exports/f_x/retry").status_code == 401
        reply = client.get("/api/owner/exports", headers=AUTH)
        assert reply.status_code == 200, reply.text
        assert client.post("/api/owner/exports/f_x/retry", headers=AUTH).status_code == 404


HELPER = """import subprocess
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=%s)
save("helper", helper.pid)
"""


@pytest.mark.parametrize("detached", [False, True])
def test_slot_is_held_until_controller_helpers_are_gone(live_env, contract, detached):
    command = fake_command(live_env.parent, HELPER % detached + "raise SystemExit(9)\n")
    timing = LiveTiming(poll=0.02, leftover_grace=0.4)
    with TestClient(create_app(live_directory=live_env, live_command=command, live_timing=timing)) as client:
        url, second = create(client), create(client)
        helper = live_env / start(client, url, contract)[2:] / "helper"
        pid = wait_for(lambda: helper.exists() and json.loads(helper.read_text()), "helper")
        time.sleep(0.1)
        assert process_start(pid) is not None
        assert client.post(second + "/start", headers=AUTH).json()["error"]["code"] == "fight_in_progress"
        assert replay(client, url, contract)["fight"]["no_contest_code"] == "cleanup_failed"
        assert process_start(pid) is None


def test_recovery_removes_helpers_of_a_dead_controller(live_env, contract):
    app = create_app(live_directory=live_env)
    with TestClient(app) as client:
        url = create(client)
    fight_id = url.rsplit("/", 1)[-1]
    helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True,
                              env={**os.environ, "TD_RUN_ID": fight_id[2:]})
    try:
        with app.state.database.transaction(write=True) as db:
            db.execute("UPDATE fights SET stage = 'fighting', status = 'running', controller_pid = 4194304, "
                       "controller_start = '1' WHERE id = ?", (fight_id,))
        with TestClient(create_app(live_directory=live_env)) as client:
            assert replay(client, url, contract)["fight"]["no_contest_code"] == "cleanup_failed"
            assert process_start(helper.pid) is None
    finally:
        helper.kill()
        helper.wait()


@pytest.mark.parametrize(("reason", "marker", "expected"), [
    (None, False, "cleanup_failed"),
    ("controller interrupted", False, "cleanup_failed"),
    ("cleanup failed", True, "cleanup_failed"),
    ("controller interrupted", True, "referee_restarted"),
])
@pytest.mark.parametrize("stopping", [False, True])
@pytest.mark.parametrize("mode", ["real", "standin"])
def test_recovery_of_a_dead_real_controller(live_env, contract, monkeypatch, reason, marker, expected, stopping, mode):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    app = create_app(live_directory=live_env)
    with TestClient(app) as client:
        url = create(client, kind="experiment", limit=600000)
    fight_id = url.rsplit("/", 1)[-1]
    folder = live_env / fight_id[2:]
    folder.mkdir(parents=True)
    if reason:
        (folder / "result.json").write_text(json.dumps({"no_contest_reasons": [reason]}))
    if marker:
        (folder / "cleaned").touch()
    with app.state.database.transaction(write=True) as db:
        db.execute("UPDATE fights SET stage = 'stopping', stop_code = 'referee_restarted', stopped_at = ?, "
                   "controller_pid = 4194304, controller_start = '1' WHERE id = ?", (1.0 if stopping else None, fight_id))
    monkeypatch.setenv("TD_LIVE_FIGHTS", mode)
    with TestClient(create_app(live_directory=live_env)) as client:
        assert replay(client, url, contract)["fight"]["no_contest_code"] == expected


def test_shutdown_is_not_held_up_by_an_open_stream(live_env, tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "thunderdome", "--port", str(port)], cwd=ROOT / "backend",
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def connect():
            try:
                return socket.create_connection(("127.0.0.1", port), 1)
            except OSError:
                return None
        wait_for(connect, "server").close()
        with TestClient(create_app(live_directory=live_env)) as client:
            url = create(client)
        stream = connect()
        stream.sendall(f"GET {url}/events/stream HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert b"200 OK" in stream.recv(1000)
        server.send_signal(signal.SIGTERM)
        assert server.wait(6) is not None
        stream.close()
    finally:
        server.kill()
        server.wait()


def test_recovery_stops_orphan_and_does_not_signal_reused_pid(live_env, contract):
    app = create_app(live_directory=live_env)
    with TestClient(app) as client:
        first = create(client)
        next_fight = create(client)
    script = """import signal, time
from pathlib import Path
import sys
ready, stopped, release = map(Path, sys.argv[1:])
def stop(*_):
    stopped.touch()
    while not release.exists():
        time.sleep(.01)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
ready.touch()
while True:
    time.sleep(.01)
"""
    tmp = live_env.parent
    ready, stopped, release = (tmp / name for name in ("ready", "stopped", "release"))
    process = subprocess.Popen([sys.executable, "-c", script, *map(str, (ready, stopped, release))],
                               start_new_session=True)
    try:
        wait_for(ready.exists, "orphan signal handler")
        database = app.state.database
        with database.transaction(write=True) as db:
            db.execute("UPDATE fights SET stage = 'preparing', controller_pid = ?, controller_start = ? WHERE id = ?",
                       (process.pid, "0", first.rsplit("/", 1)[-1]))
        with TestClient(create_app(live_directory=live_env)) as client:
            assert replay(client, first, contract)["fight"]["no_contest_code"] == "referee_restarted"
            assert not stopped.exists() and process.poll() is None
        with database.transaction(write=True) as db:
            db.execute("UPDATE fights SET stage = 'preparing', controller_pid = ?, controller_start = ? WHERE id = ?",
                       (process.pid, process_start(process.pid), next_fight.rsplit("/", 1)[-1]))
        with TestClient(create_app(live_directory=live_env)) as client:
            try:
                wait_for(stopped.exists, "orphan receiving SIGTERM")
                candidate = create(client)
                assert client.post(candidate + "/start", headers=AUTH).json()["error"]["code"] == "fight_in_progress"
            finally:
                release.touch()
            assert replay(client, next_fight, contract)["fight"]["no_contest_code"] == "referee_restarted"
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


def test_real_mode_finalizes_through_recorded_run(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    source = ROOT / "contracts" / "examples" / "run-standin"
    command = fake_command(live_env.parent, f"""
import shutil
source = Path({str(source)!r})
for corner in ("a", "b"):
    timing = json.loads((source / f"time-{{corner}}.json").read_text())
    save(f"start-{{corner}}.json", {{"start_ms": timing["start_ms"]}})
(folder / "stage").write_text("fighting")
with (folder / "events-a.jsonl").open("w") as stream:
    stream.write((source / "events-a.jsonl").read_text())
time.sleep(.2)
(folder / "stage").write_text("grading")
for path in source.iterdir():
    if path.name not in ("meta.json", "events-a.jsonl"):
        shutil.copyfile(path, folder / path.name)
save("meta.json", {{"mode": "real", "limit_s": 600}})
clean()
""")
    with TestClient(create_app(live_directory=live_env, live_command=command)) as client:
        url = create(client, kind="experiment", limit=600000)
        start(client, url, contract)
        data = replay(client, url, contract)
        assert data["fight"]["decision"]["outcome"] == "unscored"
        assert data["fight"]["corners"]["a"]["grade"]["valid"]
        assert data["events"][-1]["type"] == "decision"
        assert len([event for event in data["events"] if event["type"] == "fight_start"]) == 1


def test_start_check_order_and_ineligible_sample_names(live_env, contract):
    with TestClient(create_app(live_directory=live_env)) as client:
        valid = create(client, scripts=("slow", "good"), limit=10000)
        start(client, valid, contract)
        unknown = client.post("/api/fights/f_unknown/start", headers=AUTH)
        assert unknown.json()["error"]["code"] == "not_found"
        official = create(client, kind="official")
        assert client.post(official + "/start", headers=AUTH).json()["error"]["code"] == "rules_not_approved"
        real_tool = {"tool": "claude", "tool_name": "Claude Code"}
        reply = client.post("/api/fights", headers=AUTH, json={
            "bug_id": BUG_ID, "limit_ms": 60000, "kind": "sample", "a": real_tool, "b": real_tool,
        })
        fight = contract("Fight", reply.json())
        assert fight["corners"]["a"]["tool_name"] == "Sample Tool A"
        invalid = "/api/fights/" + fight["id"]
        assert client.post(invalid + "/start", headers=AUTH).json()["error"]["code"] == "wrong_mode"
        client.post(invalid + "/no-contest", headers=AUTH, json={"reason": "Closed"})
        assert client.post(invalid + "/start", headers=AUTH).json()["error"]["code"] == "not_pending"


def test_claude_step_waits_for_result_and_is_published_once(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    command = fake_command(live_env.parent, """
for corner in ("a", "b"):
    save(f"start-{corner}.json", {"start_ms": now})
(folder / "stage").write_text("fighting")
with (folder / "events-a.jsonl").open("w", buffering=1) as log:
    step = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "x", "name": "Read", "input": {"file_path": "tabsplit/split.py"}}]}}
    log.write(json.dumps(step) + "\\n")
    (folder / "pending").touch()
    while not (folder / "resume").exists():
        time.sleep(.015)
    result = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "x", "content": "source"}]}}
    for raw in (result, step):
        log.write(json.dumps(raw) + "\\n")
    while not (folder / "finish").exists():
        time.sleep(.015)
raise SystemExit(3)
""")
    with TestClient(create_app(live_directory=live_env, live_command=command)) as client:
        url = create(client, kind="experiment", limit=600000)
        fight_id = start(client, url, contract)
        folder = live_env / fight_id[2:]
        try:
            wait_for((folder / "pending").exists, "tool use without result")
            stage(client, url, "fighting")
            assert [item["type"] for item in client.get(url + "/events").json()["events"]] == ["fight_start"]
            (folder / "resume").touch()
            wait_for(lambda: len(client.get(url + "/events").json()["events"]) == 2, "completed tool use")
        finally:
            (folder / "finish").touch()
        data = replay(client, url, contract)
        assert [item["type"] for item in data["events"]] == ["fight_start", "file_read", "no_contest"]
        assert data["events"][1]["data"]["path"] == "tabsplit/split.py"


UNSAFE = """
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # Like the real one, it finishes its cleaning first.
secret = json.dumps({"n": json.dumps({"refresh_" + "token": "made-up"})})
def say(name):
    with (folder / "events-b.jsonl").open("a") as log:
        log.write(json.dumps({"type": "item.completed", "item": {"id": name, "type": "agent_message", "text": name}}) + "\\n")
for corner in ("a", "b"):
    save(f"start-{corner}.json", {"start_ms": now})
(folder / "stage").write_text("fighting")
say("before")
while not (folder / "go").exists():
    time.sleep(.01)
%s
say("after")
for n in range(20):
    time.sleep(.03)
    say(f"later {n}")
save("result.json", {"no_contest_reasons": ["token-like text in restricted run artifacts"]})
clean()
raise SystemExit(3)
"""


@pytest.mark.parametrize("leak", [
    '(folder / "stderr-a.txt").write_text(secret)',
    '(folder / "patch-b.diff").write_text("+" + secret)',
    'save("models-b.json", [secret])',
    'save("result.json", {"no_contest_reasons": ["cleanup failed", "token-like text in restricted run artifacts"]})',
    'save("result.json", {"no_contest_reasons": ["could not scan run artifacts"]})',
    '(folder / "events-a.jsonl").write_text(\'{"malformed": "\' + secret)',
    '(folder / "stderr-b.txt").symlink_to("/etc/hostname")',
])
def test_nothing_is_published_after_an_unsafe_file_while_the_cleaning_goes_on(live_env, contract, monkeypatch, leak):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    app = create_app(live_directory=live_env, live_command=fake_command(live_env.parent, UNSAFE % leak),
                     live_timing=LiveTiming(poll=0.02))
    with TestClient(app) as client:
        url = create(client, kind="experiment", limit=600000)
        fight_id = start(client, url, contract)

        def said():
            return [item["type"] for item in client.get(url + "/events").json()["events"]].count("message")
        wait_for(lambda: said() == 1, "the message before")
        (live_env / fight_id[2:] / "go").touch()
        held = wait_for(lambda: client.get("/api/owner/exports", headers=AUTH).json()["held_by"] or None, "the hold")
        assert held == [fight_id]
        running = client.get(url).json()["stage"]  # The controller still has its cleaning to do.
        lift = client.post(f"/api/owner/exports/{fight_id}/lift-hold", headers=AUTH)
        assert running is None or lift.json()["error"]["code"] == "fight_active"
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == "unsafe_output"
        assert [item["type"] for item in data["events"]] == ["fight_start", "message", "no_contest"]
        lifted = client.post(f"/api/owner/exports/{fight_id}/lift-hold", headers=AUTH)
        assert contract("ExportList", lifted.json())["held_by"] == []


def test_a_login_after_another_log_problem_still_holds_exports(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    problem = """with (folder / "events-b.jsonl").open("a") as log:
    log.truncate(0)
stopping = []
signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
while not stopping:  # The server has noticed that the log is broken, and reads no more.
    time.sleep(.01)
(folder / "stderr-a.txt").write_text(secret)
while not (folder / "seen").exists():
    time.sleep(.01)"""
    app = create_app(live_directory=live_env, live_command=fake_command(live_env.parent, UNSAFE % problem),
                     live_timing=LiveTiming(poll=0.02))
    with TestClient(app) as client:
        url = create(client, kind="experiment", limit=600000)
        fight_id = start(client, url, contract)
        wait_for(lambda: len(client.get(url + "/events").json()["events"]) > 1, "the message before")
        (live_env / fight_id[2:] / "go").touch()
        held = wait_for(lambda: client.get("/api/owner/exports", headers=AUTH).json()["held_by"] or None, "the hold")
        assert held == [fight_id]  # While the cleaning still goes on.
        (live_env / fight_id[2:] / "seen").touch()
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == "unsafe_output"
        assert [item["type"] for item in data["events"]] == ["fight_start", "message", "no_contest"]
        assert client.get("/api/owner/exports", headers=AUTH).json()["held_by"] == [fight_id]


def test_a_huge_log_is_read_in_steps_and_nothing_is_published_until_it_is_read(tmp_path, monkeypatch):
    from thunderdome import live_events
    monkeypatch.setattr(live_events, "TICK_BYTES", 100)
    (tmp_path / "events-a.jsonl").write_text("{}\n" * 1500)
    (tmp_path / "stderr-a.txt").write_text("word " * 500)
    events = live_events.LiveEvents(tmp_path, "real", 600000)
    seen = []
    for _ in range(4):
        events.check_artifacts()
        events.refresh()
        seen.append(events.behind)
    assert seen == [True, True, False, False]
    late = live_events.LiveEvents(tmp_path, "real", 600000)
    late.check_artifacts(final=True)
    late.refresh(final=True)
    assert not late.behind and late.tails["a"].offset == 4500


def test_a_login_far_into_a_burst_is_found_before_anything_is_published(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    burst = """line = json.dumps({"type": "item.completed", "item": {"id": "x", "type": "agent_message", "text": "word " * 800}})
with (folder / "events-b.jsonl").open("a") as log:
    log.write("\\n".join([line] * 90 + [secret]) + "\\n")"""
    app = create_app(live_directory=live_env, live_command=fake_command(live_env.parent, UNSAFE % burst),
                     live_timing=LiveTiming(poll=0.02))
    with TestClient(app) as client:
        url = create(client, kind="experiment", limit=600000)
        fight_id = start(client, url, contract)
        wait_for(lambda: len(client.get(url + "/events").json()["events"]) > 1, "the message before")
        (live_env / fight_id[2:] / "go").touch()
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == "unsafe_output"
        assert [item["type"] for item in data["events"]] == ["fight_start", "message", "no_contest"]


def test_a_very_long_line_is_read_like_any_other(tmp_path, monkeypatch):
    from thunderdome import live_events
    from thunderdome.live_events import LogProblem, Tail
    log = tmp_path / "events-b.jsonl"
    log.write_text("a\n" + "word " * 200_000 + "\nb")
    for final, last in ((False, None), (True, b"b")):
        tail, lines, more = Tail(log), [], True
        while more:
            more, found = tail.read(final=final)
            lines += found
        assert [len(line) for line in lines] == [1, 1_000_000] + [1] * final and lines[-1] == (last or lines[1])
    monkeypatch.setattr(live_events, "MAX_LOG", 300_000)
    tail, more = Tail(log), True
    with pytest.raises(LogProblem) as problem:  # Too much to check, so it is not safe.
        while more:
            more, _ = tail.read()
    assert problem.value.code == "unsafe_output"


def test_a_restart_still_notices_an_unsafe_folder(live_env, contract, monkeypatch):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "real")
    app = create_app(live_directory=live_env)
    with TestClient(app) as client:
        url = create(client, kind="experiment", limit=600000)
    fight_id = url.rsplit("/", 1)[-1]
    folder = live_env / fight_id[2:]
    folder.mkdir(parents=True)
    (folder / "cleaned").touch()
    (folder / "stderr-a.txt").write_text(json.dumps({"access_" + "token": "made-up"}))
    with app.state.database.transaction(write=True) as db:
        db.execute("UPDATE fights SET stage = 'fighting', status = 'running', controller_pid = 4194304, "
                   "controller_start = '1' WHERE id = ?", (fight_id,))
    with TestClient(create_app(live_directory=live_env)) as client:
        assert replay(client, url, contract)["fight"]["no_contest_code"] == "unsafe_output"
        assert client.get("/api/owner/exports", headers=AUTH).json()["held_by"] == [fight_id]


def test_only_the_owner_gets_the_exact_patch(live_env):
    with TestClient(create_app(live_directory=live_env)) as client:
        url = create(client)
        fight_id = url.rsplit("/", 1)[-1]
        folder = live_env / fight_id[2:]
        folder.mkdir(parents=True)
        exact = b"diff --git a/x b/x\n+pass" + b"word = \xff\r\n"
        (folder / "patch-a.diff").write_bytes(exact)
        (folder / "patch-b.diff").symlink_to("/etc/hostname")
        path = f"/api/owner/fights/{fight_id}/patch/"
        assert client.get(path + "a").status_code == 401
        reply = client.get(path + "a", headers=AUTH)
        assert reply.content == exact and reply.headers["cache-control"] == "no-store"
        assert [client.get(path + key, headers=AUTH).status_code for key in ("b", "c")] == [404, 422]
        assert client.get("/api/owner/fights/f_none/patch/a", headers=AUTH).status_code == 404
