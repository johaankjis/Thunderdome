"""The real worker and the real referee over HTTP, with the local stand-in controller in place of the fighters."""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

import pytest
import uvicorn

from thunderdome import materials, worker
from thunderdome.app import create_app
from thunderdome.remote import WorkerTiming
from thunderdome.storage import ROOT
from .test_benchmarks import BUG, HIDDEN, SOURCE, make_benchmark, recording

OWNER, KEY = "owner-" * 8, "worker-" * 8


class Referee:
    def __init__(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.start()

    def start(self):
        app = create_app(worker_timing=WorkerTiming(poll=0.02))
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error",
                                                    timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run)
        self.thread.start()
        while not self.server.started:
            assert self.thread.is_alive()
            time.sleep(0.01)

    def stop(self):
        self.server.should_exit = True
        self.thread.join()

    def call(self, path, body=None, method=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/{path}", method=method or ("GET" if body is None else "POST"),
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-Thunderdome-Owner": OWNER, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.load(answer)

    def approve(self, a, b, bug_id=None):
        options = self.call("owner/options")
        fight = self.call("fights", {"bug_id": bug_id or options["bugs"][0]["id"], "kind": "sample", "limit_ms": 5000,
                                     "a": options["a"], "b": options["b"], "standin": {"a": a, "b": b}})
        self.call(f"fights/{fight['id']}/start", method="POST")
        return fight["id"]


@pytest.fixture
def link(tmp_path, monkeypatch):
    for name, value in (("TD_DB", str(tmp_path / "referee/records.sqlite3")), ("TD_OWNER_TOKEN", OWNER),
                        ("TD_WORKER_KEY", KEY), ("TD_LIVE_FIGHTS", "worker-standin"), ("TD_STATIC_DIR", "")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(worker, "POLL", 0.05)
    monkeypatch.setattr(worker, "HEARTBEAT", 0.1)
    monkeypatch.setattr(worker, "UPLOAD", 0.05)
    zima = tmp_path / "zima"
    (zima / ".tools/worker").mkdir(parents=True, mode=0o700)
    runs = zima / ".tools/experiment-0b3/standin-runs"
    runs.mkdir(parents=True)
    script = zima / "controller.sh"
    script.write_text(f'''#!/bin/sh
cd {ROOT}/backend && PYTHONDONTWRITEBYTECODE=1 {sys.executable} -m thunderdome.standin_controller {runs} "$1" "$2" "$3" &
trap 'kill $!' TERM
wait $!; wait $!
code=$?
: > {runs}/$TD_RUN_ID/cleaned
exit $code
''')
    parent = tmp_path / "benchmarks"
    monkeypatch.setenv("TD_BENCHMARKS", str(parent))
    make_benchmark(parent)
    referee = Referee()

    def command(_root, spec):
        return ["/bin/sh", str(script), str(spec["limit_ms"]), spec["standin"]["a"], spec["standin"]["b"]]

    client = worker.Worker(zima, worker.Referee(f"http://127.0.0.1:{referee.port}", KEY, None), command=command)
    try:
        yield referee, client, runs
    finally:
        referee.stop()


def drive(client, until, limit=40):
    deadline = time.monotonic() + limit
    while not until():
        assert time.monotonic() < deadline, (client.status, client.state.get("phase"))
        if client.job:
            client.supervise()
        elif time.monotonic() >= client.retry_at:
            client.claim()
        time.sleep(0.02)


def ended(referee, fight_id):
    for _ in range(300):
        fight = referee.call(f"fights/{fight_id}")
        if fight["stage"] is None:
            return fight
        time.sleep(0.05)
    raise AssertionError(fight)


@pytest.mark.parametrize("restart", [False, True])
def test_a_fight_is_scored_on_the_referee(link, restart):
    referee, client, runs = link
    fight_id = referee.approve("good", "wrong")
    if restart:
        drive(client, lambda: client.uploaded.get("events-a.jsonl"))
        referee.stop()
        referee.start()
    drive(client, lambda: client.finished)
    fight = ended(referee, fight_id)
    assert fight["status"] == "finished" and fight["decision"]["winner"] == "a", fight
    events = referee.call(f"fights/{fight_id}/events")["events"]
    kinds = [event["type"] for event in events]
    assert [event["id"] for event in events] == list(range(1, len(events) + 1))
    assert kinds.count("fight_start") == kinds.count("decision") == 1 and kinds[-1] == "decision"
    store = client.root.parent / "referee/runs" / fight_id[2:]
    for corner in "ab":
        for name in (f"patch-{corner}.diff", f"events-{corner}.jsonl"):
            assert (store / name).read_bytes() == (runs / fight_id[2:] / name).read_bytes()
    assert os.stat(store).st_mode & 0o777 == 0o700
    assert all(os.stat(file).st_mode & 0o777 == 0o600 for file in store.iterdir())


def test_a_changed_test_waits_for_a_ruling_on_the_uploaded_patch(link):
    referee, client, _ = link
    fight_id = referee.approve("review", "wrong")
    drive(client, lambda: client.finished)
    assert ended(referee, fight_id)["status"] == "grading"
    review = referee.call(f"owner/fights/{fight_id}/review")["corners"]["a"]
    fight = referee.call(f"fights/{fight_id}/review", {
        "corner": "a", "review": 0, "ruling": "allowed", "patch_sha256": review["patch_sha256"]})
    assert fight["status"] == "finished" and fight["decision"]["winner"] == "a"


def test_cancel_reaches_the_controller_and_waits_for_it(link):
    referee, client, _ = link
    fight_id = referee.approve("slow", "slow")
    drive(client, lambda: client.uploaded.get("events-a.jsonl"))
    referee.call(f"fights/{fight_id}/cancel", method="POST")
    drive(client, lambda: client.finished)
    fight = ended(referee, fight_id)
    assert (fight["status"], fight["no_contest_code"]) == ("no_contest", "cancelled")


def test_slow_heartbeats_do_not_keep_a_finished_fight_from_being_reported(link, monkeypatch):
    referee, client, _ = link
    request = client.job_request

    def slow(method, path, *args):
        if path == "heartbeat":
            time.sleep(worker.HEARTBEAT * 1.5)
        return request(method, path, *args)

    monkeypatch.setattr(client, "job_request", slow)
    fight_id = referee.approve("good", "wrong")
    drive(client, lambda: client.finished)
    assert ended(referee, fight_id)["decision"]["winner"] == "a"


@pytest.mark.parametrize("scenario", ["valid", "changed_worker", "wrong_recording"])
def test_a_second_private_benchmark_over_the_worker_link(link, tmp_path, scenario):
    referee, client, runs = link
    bug = materials.benchmark(BUG)
    digest = bug.sha256 if scenario != "wrong_recording" else "0" * 64
    template = recording(tmp_path / "template", BUG, digest, mode="standin")
    (template / "cleaned").touch()
    expected_command = [str(client.root / "scripts/experiments/0b3/run-fight.sh"),
                        "--stand-in", "good", "wrong", "5", "--bug", BUG]

    def command(root, spec):
        assert worker.controller_command(root, spec) == expected_command
        return ["/bin/sh", "-c", 'cp -r "$1" "$2/$TD_RUN_ID"', "fake", str(template), str(runs)]

    client.command = command
    fight_id = referee.approve("good", "wrong", BUG)
    if scenario == "changed_worker":
        client.claim()
        assert client.job is not None
        (bug.folder / "fixture" / SOURCE).write_text("def measure(x): return 9\n")
    drive(client, lambda: client.finished)
    fight = ended(referee, fight_id)
    if scenario != "valid":
        assert fight["status"] == "no_contest"
        if scenario == "changed_worker":
            assert not (runs / fight_id[2:]).exists()
        return
    assert fight["bug"]["id"] == BUG
    assert fight["status"] == "finished" and fight["decision"]["winner"] == "a"
    assert fight["corners"]["a"]["patch_status"] == "withheld"
    assert fight["corners"]["a"]["grade"]["hidden"] == {"passed": 1, "total": 1}
    assert fight["corners"]["b"]["grade"]["hidden"] == {"passed": 0, "total": 1}
    events = referee.call(f"fights/{fight_id}/events")
    assert SOURCE not in json.dumps([fight, events]) and HIDDEN not in json.dumps(events)


def test_the_referee_refuses_to_hand_out_a_changed_benchmark(link):
    referee, client, _ = link
    fight_id = referee.approve("good", "wrong", BUG)
    (materials.benchmark(BUG).folder / "BUG.md").write_text("A changed report.\n")
    client.claim()
    assert client.job is None
    fight = ended(referee, fight_id)
    assert (fight["status"], fight["no_contest_code"]) == ("no_contest", "setup_failed")
