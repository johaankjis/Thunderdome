import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from thunderdome import materials, worker

KEY = "worker-" + "w" * 40
FLY = "token-" + "t" * 40
LEAK = "sk-ant-" + "x" * 25
JOB = "j_" + "a" * 32
FIGHT = "f_unit-test"
EVENT = b'{"type":"item.completed"}\n'


def iso(at):
    return datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def job(**changes):
    now = time.time()
    spec = {"version": 1, "job_id": JOB, "fight_id": FIGHT, "mode": "standin",
            "limit_ms": 1000, "standin": {"a": "good", "b": "review"}, "bug_id": "b_tabsplit",
            "materials_sha256": materials.materials_sha256(), **changes}
    return {"job_id": spec["job_id"], "spec": spec, "spec_sha256": materials.digest(spec),
            "approved_at": iso(now - 60), "expires_at": iso(now + 540), "lease_seconds": 60}


def file_report(files):
    return {name: {"size": len(data), "sha256": sha256(data).hexdigest()} for name, data in files.items()}


class FakeReferee:
    def __init__(self):
        self.job = job()
        self.claim = None
        self.files = {}
        self.calls = Counter()
        self.lost = set()
        self.general_status = None
        self.action = "continue"
        self.unsafe = False
        self.report = None
        self.payloads = []

    def answer(self, route, raw, headers):
        if self.general_status is not None:
            return self.general_status, {"error": {"message": KEY + FLY}}
        assert headers["X-Thunderdome-Worker"] == KEY
        assert headers["Authorization"] == "Bearer " + FLY
        if route == "claim":
            claim = json.loads(raw)
            assert self.claim is None or self.claim == claim
            self.claim = claim
            return 200, {"job": self.job}
        assert headers["X-Thunderdome-Claim"] == self.claim["claim_key"]
        if self.action == "410":
            return 410, {"error": {"code": "job_over"}}
        if route == "heartbeat":
            self.unsafe |= json.loads(raw)["unsafe"]
            return 200, {"action": self.action}
        if route == "finish":
            report = json.loads(raw)
            if report["files"] != file_report(self.files):
                return 409, {"error": {"code": "files_differ"}}
            assert self.report is None or self.report == report
            self.report = report
            return 200, {"accepted": True}
        name, position = route.split("?offset=")
        offset = int(position)
        current = self.files.get(name, b"")
        assert name in worker.FILES
        assert len(raw) <= worker.CHUNK
        if offset == len(current):
            self.payloads.append((name, raw))
            self.files[name] = current + raw
        elif offset > len(current) or current[offset:offset + len(raw)] != raw:
            return 409, {"error": {"code": "wrong_offset", "size": len(current)}}
        return 200, {"size": len(self.files[name])}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "POLL", 0.05)
    monkeypatch.setattr(worker, "HEARTBEAT", 0.08)
    monkeypatch.setattr(worker, "UPLOAD", 0.06)
    monkeypatch.setattr(worker, "STOP_GRACE", 0.22)
    fake = FakeReferee()

    class Handler(BaseHTTPRequestHandler):
        def request(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            route = self.path.split("/", 6)[-1]
            fake.calls[route] += 1
            status, body = fake.answer(route, raw, self.headers)
            if route in fake.lost:
                fake.lost.remove(route)
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/redirected")
            data = json.dumps(body).encode()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_PUT = request

        def log_message(self, *_):
            pass

    directory = tmp_path / ".tools/worker"
    directory.mkdir(parents=True, mode=0o700)
    controller = tmp_path / "fake_controller.py"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        for name, data in (("key", KEY), ("url", url), ("fly-token", FLY)):
            path = directory / name
            path.write_text(data)
            path.chmod(0o600)

        def make(real=None):
            client = worker.Referee(*worker.settings(directory))
            return worker.Worker(tmp_path, client, real, lambda *_: [sys.executable, "-S", str(controller)])

        fake.make = make
        fake.directory = directory
        fake.controller = controller
        fake.root = tmp_path
        try:
            yield fake
        finally:
            server.shutdown()
            thread.join()
            path = directory / "job.json"
            if path.exists():
                state = json.loads(path.read_bytes())
                if state.get("start"):
                    worker.kill_session(state["pid"], state["start"])


def controller(rig, body, *, mode="standin"):
    folder = "runs" if mode == "real" else "standin-runs"
    rig.controller.write_text(
        "import json, os, signal, sys, time\n"
        "from pathlib import Path\n"
        f'run = Path(".tools/experiment-0b3/{folder}") / os.environ["TD_RUN_ID"]\n'
        'run.mkdir(parents=True)\n'
        'with open("launches", "a") as out: out.write("launch\\n")\n'
        + body
    )
    return rig.root / ".tools/experiment-0b3" / folder / FIGHT[2:]


def spin(client, condition, timeout=7):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, (client.state.get("phase"), client.status)
        if client.job:
            client.supervise()
        elif not client.finished and time.monotonic() >= client.retry_at:
            client.claim()
        time.sleep(0.012)


def full_controller(rig, delay=0.22):
    return controller(rig, f'''
(run / "stage").write_text("fighting")
(run / "events-a.jsonl").write_bytes({EVENT!r})
(run / "start-a.json").write_bytes(b'{{"start_ms": 1}}')
(run / "stderr-a.txt").write_text("private errors")
(run / "tests-a.txt").write_text("5 passed")
(run / "ignored").write_text("arbitrary")
(run / "meta.json").write_bytes(b'{{"mode":"standin"}}')
(run / "result.json").write_bytes(b'{{}}')
(run / "environment").write_bytes(Path("/proc/self/environ").read_bytes())
time.sleep({delay})
(run / "time-a.json").write_bytes(b'{{"ms": 1}}')
(run / "patch-b.diff").write_bytes(b"diff --git a/file b/file\\n")
(run / "grade-b.json").touch()
(run / "cleaned").touch()
sys.exit(7)
''')


@pytest.mark.parametrize("lose", [False, True])
def test_full_run_exact_bytes_and_lost_answers(rig, lose, capsys):
    run = full_controller(rig, delay=1.4 if lose else 0.35)
    if lose:
        rig.lost.update(("claim", "heartbeat", "finish", "events-a.jsonl?offset=0"))
    client = rig.make()
    spin(client, lambda: client.finished)
    expected = {name: (run / name).read_bytes() for name in worker.FILES if (run / name).exists()}
    assert rig.files == expected
    assert rig.report == {"exit_code": 7, "cleaned": True, "unsafe": False, "files": file_report(expected)}
    assert {entry.split(b"=")[0] for entry in (run / "environment").read_bytes().split(b"\0") if entry} == {
        b"HOME", b"PATH", b"LANG", b"TD_RUN_ID"}
    assert KEY.encode() not in (run / "environment").read_bytes()
    assert (rig.root / "launches").read_text() == "launch\n"
    assert not (rig.directory / "job.json").exists()
    assert not rig.lost
    output = capsys.readouterr().out
    assert all(value not in output for value in (KEY, FLY, rig.claim["claim_key"]))


@pytest.mark.parametrize("failure", ["before-spawn", "reattach", "existing-folder", "already-finished"])
def test_never_relaunch_after_restart(rig, failure):
    run = full_controller(rig, delay=0.38)
    client = rig.make()
    client.claim()
    if failure == "before-spawn":
        client.state["phase"] = "launching"
        client.save()
    elif failure == "reattach":
        spin(client, lambda: client.running() and (run / "stage").exists())
    elif failure == "existing-folder":
        run.mkdir(parents=True)
    else:
        client.history["jobs"].append(JOB)
        worker.save(client.history_path, client.history)
    resumed = rig.make()
    if failure == "reattach":
        assert resumed.running()
    spin(resumed, lambda: resumed.finished)
    if failure == "reattach":
        assert rig.report["exit_code"] == 7
        assert (rig.root / "launches").read_text() == "launch\n"
        client.child.wait(timeout=1)
    else:
        assert rig.report["exit_code"] is None
        assert not (rig.root / "launches").exists()


@pytest.mark.parametrize("change", ["hash", "materials", "version", "fight", "limit", "script",
                                   "expired", "lease-window", "real", "wrong-real", "used-real"])
def test_rejects_invalid_or_unapproved_jobs(rig, change):
    values = {"materials": {"materials_sha256": "0" * 64}, "version": {"version": True},
              "fight": {"fight_id": "f_../elsewhere"}, "limit": {"limit_ms": 1501},
              "script": {"standin": {"a": "setup_failure", "b": "good"}}}
    if change in ("real", "wrong-real", "used-real"):
        rig.job = job(mode="real", standin=None, limit_ms=600000)
    else:
        rig.job = job(**values.get(change, {}))
    if change == "hash":
        rig.job["spec_sha256"] = "0" * 64
    if change == "expired":
        rig.job["expires_at"] = iso(time.time() - 1)
    real = {"wrong-real": "f_another", "used-real": FIGHT}.get(change)
    client = rig.make(real)
    if change == "used-real":
        client.history["real"].append(FIGHT)
    client.claim()
    if change == "lease-window":
        client.state["claimed_at"] -= 61
        client.save()
        client = rig.make(real)
    spin(client, lambda: client.finished)
    assert rig.report == {"exit_code": None, "cleaned": True, "unsafe": False, "files": {}}
    assert not (rig.root / "launches").exists()


def test_one_real_fight_even_with_new_job_id(rig):
    rig.job = job(mode="real", standin=None, limit_ms=600000)
    controller(rig, '(run / "cleaned").touch()\n', mode="real")
    client = rig.make(FIGHT)
    spin(client, lambda: client.finished)
    assert rig.report["cleaned"]
    assert rig.claim["real_fight_id"] == FIGHT
    rig.claim = rig.report = None
    rig.job = job(job_id="j_" + "b" * 32, mode="real", standin=None, limit_ms=600000)
    second = rig.make(FIGHT)
    spin(second, lambda: second.finished)
    assert rig.claim["accept"] == ["standin"]
    assert rig.report == {"exit_code": None, "cleaned": True, "unsafe": False, "files": {}}
    assert (rig.root / "launches").read_text() == "launch\n"


@pytest.mark.parametrize("name", ["events-a.jsonl", "stderr-a.txt", "patch-b.diff", "tests-b.txt"])
def test_leak_stops_uploads(rig, name):
    controller(rig, f'''
(run / "events-a.jsonl").write_bytes({EVENT!r})
time.sleep(0.2)
with (run / {name!r}).open("a") as out:
    out.write({LEAK[:12]!r})
    out.flush()
    time.sleep(0.14)
    out.write({LEAK[12:]!r} + "\\n")
(run / "result.json").write_text("{{}}")
(run / "cleaned").touch()
''')
    client = rig.make()
    spin(client, lambda: client.finished)
    assert rig.report["unsafe"] and rig.unsafe
    assert rig.files == {"events-a.jsonl": EVENT}
    assert not any(LEAK[:12].encode() in data for _, data in rig.payloads)
    assert rig.report["files"] == file_report(rig.files)


@pytest.mark.parametrize("action", ["stop", "410", "signal", "ignore"])
def test_stop_and_wait_for_cleanup(rig, action):
    controller(rig, f'''
def stop(*_):
    with open("stops", "a") as output: output.write("stop\\n")
    if {action != "ignore"}:
        time.sleep(0.03)
        (run / "cleaned").touch()
        sys.exit(3)
signal.signal(signal.SIGTERM, stop)
(run / "ready").touch()
while True: time.sleep(0.02)
''')
    client = rig.make()
    spin(client, lambda: (rig.root / ".tools/experiment-0b3/standin-runs/unit-test/ready").exists())
    if action in ("stop", "410"):
        rig.action = action
    else:
        client.stop = True
    spin(client, lambda: client.finished)
    assert (rig.root / "stops").read_text() == "stop\n"
    if action == "410":
        assert rig.report is None
        assert not client.job_path.exists()
    else:
        assert rig.report["cleaned"] == (action != "ignore")
        # The launcher is killed with the controller. It sometimes writes the kill down first.
        assert rig.report["exit_code"] in ((None, -9) if action == "ignore" else (3,))


def test_disconnect_does_not_stop_controller(rig):
    run = full_controller(rig, delay=0.5)
    client = rig.make()
    spin(client, lambda: client.running() and (run / "stage").exists())
    rig.general_status = 503
    spin(client, lambda: client.backoff > 1)
    assert client.running()
    spin(client, lambda: not client.running())
    assert rig.report is None
    assert (run / "cleaned").exists()
    rig.general_status = None
    spin(client, lambda: client.finished)
    assert rig.report["exit_code"] == 7


def test_leak_after_lost_upload_answer_reports_only_committed_bytes(rig):
    controller(rig, f'''
(run / "events-a.jsonl").write_bytes({EVENT!r})
time.sleep(0.25)
with (run / "events-a.jsonl").open("a") as out:
    out.write({LEAK!r})
(run / "cleaned").touch()
''')
    rig.lost.add("events-a.jsonl?offset=0")
    client = rig.make()
    spin(client, lambda: client.finished)
    assert rig.report["unsafe"] and rig.unsafe
    assert rig.files == {"events-a.jsonl": EVENT}
    assert rig.report["files"] == file_report(rig.files)
    assert all(LEAK.encode() not in data for _, data in rig.payloads)


@pytest.mark.parametrize("same", [False, True])
def test_wrong_offset_requires_matching_prefix(rig, same):
    full_controller(rig)
    rig.files["events-a.jsonl"] = EVENT[:8] if same else b"mismatch"
    client = rig.make()
    spin(client, lambda: client.finished)
    if same:
        assert rig.files["events-a.jsonl"] == EVENT
        assert rig.report["cleaned"]
    else:
        failed = (rig.directory / f"job-{JOB}.failed.json").read_text()
        assert rig.claim["claim_key"] not in failed
        assert "not a prefix" in failed
        assert rig.report is None


@pytest.mark.parametrize("status", [302, 401])
def test_access_refused_keeps_open_job_and_supervises(rig, status, capsys):
    run = full_controller(rig, delay=0.37)
    client = rig.make()
    spin(client, lambda: client.running() and (run / "stage").exists())
    rig.general_status = status
    assert client.run(1, True) == 1
    assert (run / "cleaned").exists()
    assert client.job_path.exists()
    assert "redirected" not in rig.calls
    assert ("Fly token was refused" if status == 302 else "(401)") in capsys.readouterr().out
    rig.general_status = None
    resumed = rig.make()
    spin(resumed, lambda: resumed.finished)
    assert rig.report["exit_code"] == 7


@pytest.mark.parametrize("target", ["directory", "url", "key", "fly-token", "link"])
def test_unsafe_settings_permissions(rig, target):
    if target == "directory":
        rig.directory.chmod(0o755)
    elif target == "link":
        (rig.directory / "url").unlink()
        (rig.directory / "url").symlink_to(rig.directory / "key")
    else:
        (rig.directory / target).chmod(0o644)
    with pytest.raises((worker.LocalError, OSError)):
        rig.make()


@pytest.mark.parametrize("url", ["http://example.com", "http://127.0.0.2", "https://user@localhost",
                                 "https://example.com?key=hidden", "https://example.com/path"])
def test_referee_url_guards(url):
    with pytest.raises(worker.LocalError):
        worker.Referee(url, KEY, FLY)


def test_setup_from_another_folder(tmp_path):
    root = tmp_path / "project"
    scripts = root / "scripts/worker"
    scripts.mkdir(parents=True)
    (root / "backend").symlink_to(worker.ROOT / "backend", target_is_directory=True)
    python = root / ".tools/venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    setup = scripts / "setup"
    setup.write_bytes((worker.ROOT / "scripts/worker/setup").read_bytes())
    setup.chmod(0o755)
    result = subprocess.run([setup, "http://127.0.0.1:8081"], cwd=tmp_path, input=KEY.encode() + b"\n",
                            capture_output=True, check=True)
    directory = root / ".tools/worker"
    assert KEY.encode() not in result.stdout + result.stderr
    assert worker.settings(directory) == ("http://127.0.0.1:8081", KEY, None)
    result = subprocess.run([setup, "https://example.test", "--new-key"], cwd=tmp_path,
                            capture_output=True, check=True)
    url, generated, fly = worker.settings(directory)
    assert url == "https://example.test" and fly is None
    assert len(generated) == 64 and generated.encode() not in result.stdout + result.stderr


def test_worker_process_sigterm_and_scripts(rig):
    full_controller(rig, delay=1.0)
    root = worker.ROOT
    for path in ("scripts/worker/start", "scripts/worker/setup", "scripts/experiments/0b3/standin/addtest.sh"):
        subprocess.run(["sh", "-n", root / path], check=True)
    code = """
import sys
from pathlib import Path
from thunderdome import worker
worker.ROOT = Path(sys.argv.pop(1))
original = worker.Worker
worker.Worker = lambda *args, **kwargs: original(
    *args, **kwargs, command=lambda *_: [sys.executable, "-S", str(worker.ROOT / "fake_controller.py")])
raise SystemExit(worker.main())
"""
    env = {**os.environ, "PYTHONPATH": str(root / "backend"), "PYTHONDONTWRITEBYTECODE": "1"}
    with subprocess.Popen([sys.executable, "-c", code, str(rig.root), "--once"], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 3
            while not (rig.root / "launches").exists():
                assert time.monotonic() < deadline
                time.sleep(0.02)
            process.send_signal(signal.SIGTERM)
            output, errors = process.communicate(timeout=5)
            assert process.returncode == 0, errors
            assert KEY.encode() not in output + errors
            assert rig.report["exit_code"] == -signal.SIGTERM
            assert not rig.report["cleaned"]
        finally:
            if process.poll() is None:
                process.kill()


@pytest.mark.parametrize("over", [False, True])
def test_a_program_that_outlives_the_controller_means_not_clean(rig, over):
    controller(rig, '''
import subprocess
child = subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"], start_new_session=True)
(run / "child").write_text(str(child.pid))
(run / "cleaned").touch()
''')
    client = rig.make()
    child = rig.root / ".tools/experiment-0b3/standin-runs/unit-test/child"
    if over:
        spin(client, child.exists)
        rig.action = "410"
    spin(client, lambda: client.finished)
    assert over or rig.report["cleaned"] is False and rig.report["exit_code"] == 0
    pid = int((rig.root / ".tools/experiment-0b3/standin-runs/unit-test/child").read_text())
    assert worker.process_start(pid) is None


def test_an_oversized_job_is_refused_before_it_is_saved(rig, capsys):
    rig.job["spec"]["extra"] = "\x80" * 4000
    client = rig.make()
    assert client.run(1, False) == 1
    assert "not a job" in capsys.readouterr().out
    assert client.job_path.stat().st_size < 1000
    rig.make()


def test_bad_jobs_cannot_keep_the_worker_busy_or_fill_its_history(rig, monkeypatch):
    rig.job["spec"]["materials_sha256"] = "0" * 64
    monkeypatch.setattr(worker, "HISTORY", 3)
    client = rig.make()
    original = client.claim

    def another():
        rig.claim = rig.report = None
        rig.job["job_id"] = rig.job["spec"]["job_id"] = "j_" + os.urandom(16).hex()
        rig.job["spec_sha256"] = materials.digest(rig.job["spec"])
        original()

    monkeypatch.setattr(client, "claim", another)
    begun = time.monotonic()
    assert client.run(0.02, False) == 0
    assert time.monotonic() - begun < 5 and rig.calls["claim"] > 3
    assert len(client.history["jobs"]) == 3
    assert not (rig.root / "launches").exists()


def test_a_size_beyond_what_was_sent_is_refused(rig):
    controller(rig, f'''
(run / "events-a.jsonl").write_bytes({EVENT!r} + b'{{"text":"unfinished')
signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))
time.sleep(5)
''')
    honest = rig.answer

    def greedy(route, raw, headers):
        if route.startswith("files/") or "?offset=" in route:
            return 409, {"error": {"code": "wrong_offset", "size": len(EVENT) + 15}}
        return honest(route, raw, headers)

    rig.answer = greedy
    client = rig.make()
    spin(client, lambda: client.finished)
    assert client.failed and not any(b"unfinished" in data for _, data in rig.payloads)


def test_killed_leftovers_are_remembered_after_a_refused_key(rig):
    controller(rig, '''
import subprocess
subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"], start_new_session=True)
(run / "cleaned").touch()
(run / "ready").touch()
time.sleep(0.5)
''')
    client = rig.make()
    spin(client, lambda: (rig.root / ".tools/experiment-0b3/standin-runs/unit-test/ready").exists())
    rig.general_status = 401
    assert client.run(1, True) == 1
    rig.general_status = None
    again = rig.make()
    spin(again, lambda: again.finished)
    assert rig.report["cleaned"] is False


class Died(Exception):
    """Stands for the worker program ending at this exact point."""


def test_a_worker_that_dies_while_killing_leftovers_never_calls_it_clean(rig, monkeypatch):
    run = controller(rig, '''
import subprocess
child = subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"], start_new_session=True)
(run / "orphan").write_text(str(child.pid))
(run / "cleaned").touch()
''')
    client = rig.make()
    spin(client, lambda: (run / "orphan").exists() and not client.running())
    orphan = int((run / "orphan").read_text())
    real = worker.signal_process

    def die_after_kill(pid, start, sig):
        real(pid, start, sig)
        if pid == orphan:
            raise Died

    with monkeypatch.context() as patch:
        patch.setattr(worker, "signal_process", die_after_kill)
        with pytest.raises(Died):
            client.make_report()
    again = rig.make()
    spin(again, lambda: worker.process_start(orphan) is None)
    spin(again, lambda: again.finished)
    assert rig.report["cleaned"] is False


def test_a_failed_job_record_says_that_leftovers_were_killed(rig):
    run = controller(rig, '''
import subprocess
subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"], start_new_session=True)
(run / "cleaned").touch()
''')
    client = rig.make()
    spin(client, lambda: (run / "cleaned").exists() and not client.running())
    client.failure("A test ended this job.")
    client.supervise()
    assert json.loads(next(rig.directory.glob("*.failed.json")).read_text())["forced"] is True


@pytest.mark.parametrize("moment", ["before the signal", "after the signal", "after the save"])
def test_a_stop_survives_a_worker_that_dies(rig, monkeypatch, moment):
    run = controller(rig, '''
def end(*_):
    with (run / "terms").open("a") as out: out.write("term\\n")
    time.sleep(0.5)
    (run / "cleaned").touch()
    sys.exit(3)
signal.signal(signal.SIGTERM, end)
(run / "ready").touch()
while True: time.sleep(0.01)
''')
    monkeypatch.setattr(worker, "STOP_GRACE", 5)
    client = rig.make()
    spin(client, lambda: (run / "ready").exists())
    rig.action = "stop"
    client.heartbeat()
    real_signal, real_save = worker.signal_process, client.save

    def dying_signal(*args):
        if moment == "after the signal":
            real_signal(*args)
        raise Died

    def dying_save():
        real_save()
        raise Died

    with monkeypatch.context() as patch:
        if moment == "after the save":
            patch.setattr(client, "save", dying_save)
        else:
            patch.setattr(worker, "signal_process", dying_signal)
        with pytest.raises(Died):
            client.supervise()
    again = rig.make()
    spin(again, lambda: again.finished)
    client.child.wait(timeout=2)
    assert (run / "terms").read_text() == "term\n"  # Asked again if needed, but the controller hears it once.
    assert rig.report["cleaned"] is True and rig.report["exit_code"] == 3


def test_a_local_stop_still_ends_a_stuck_controller_after_a_restart(rig, monkeypatch):
    run = controller(rig, '''
signal.signal(signal.SIGTERM, signal.SIG_IGN)
(run / "ready").touch()
while True: time.sleep(0.01)
''')
    monkeypatch.setattr(worker, "STOP_GRACE", 0.3)
    client = rig.make()
    spin(client, lambda: (run / "ready").exists())
    client.stop = True
    client.supervise()
    again = rig.make()
    spin(again, lambda: again.finished)
    assert rig.report["cleaned"] is False


@pytest.mark.parametrize("answer", ["exit 1", "printf 'not a token'", "true", "printf 'fm2_half'; exit 1"])
def test_a_failed_renewal_keeps_the_working_settings(tmp_path, answer):
    root = tmp_path / "project"
    setup, fly, python = (root / name for name in (
        "scripts/worker/setup", "scripts/experiments/0b3/tdfly", ".tools/venv/bin/python"))
    for path in (setup, fly, python):
        path.parent.mkdir(parents=True)
    (root / "backend").symlink_to(worker.ROOT / "backend", target_is_directory=True)
    python.symlink_to(sys.executable)
    setup.write_bytes((worker.ROOT / "scripts/worker/setup").read_bytes())
    fly.write_text("#!/bin/sh\nprintf fm2_first\n")
    for path in (setup, fly):
        path.chmod(0o755)

    def run(url):
        return subprocess.run([setup, "--new-key", "--fly-token", url], capture_output=True, timeout=20)

    directory = root / ".tools/worker"
    assert run("https://one.test").returncode == 0
    before = worker.settings(directory)
    assert before[2] == "fm2_first"
    fly.write_text(f"#!/bin/sh\n{answer}\n")
    result = run("https://two.test")
    assert result.returncode == 1 and b"fm2_" not in result.stdout + result.stderr
    assert worker.settings(directory) == before
    fly.write_text("#!/bin/sh\nprintf fm2_second\n")
    assert run("https://two.test").returncode == 0
    after = worker.settings(directory)
    assert (after[0], after[2]) == ("https://two.test", "fm2_second") and after[1] != before[1]
    assert sorted(path.name for path in directory.iterdir()) == ["fly-token", "key", "url"]
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in directory.iterdir())
    assert not list((root / ".tools").glob("worker-new-*"))
