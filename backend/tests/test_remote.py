import base64
import json
from dataclasses import replace
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from thunderdome import materials, packages
from thunderdome.app import create_app
from thunderdome.live import LiveController
from thunderdome.materials import benchmark, digest, materials_sha256
from thunderdome.remote import MAX_CHUNK, RemoteController, WorkerTiming
from thunderdome.upgrade import UpgradeError, copy, preserved
from .conftest import EXAMPLES
from .test_api import AUTH, OWNER
from .test_benchmarks import BUG as PRIVATE_BUG, make_benchmark, recording as bug_recording
from .test_live import create, replay, start, wait_for
from .test_reviews import TEST_CHANGE

WORKER = "test-worker-value" * 3
WORKER_AUTH = {"X-Thunderdome-Worker": WORKER}
OWNER_AUTH = {"X-Thunderdome-Owner": OWNER}
KEY = "ab" * 32
OTHER_KEY = "cd" * 32


@pytest.fixture
def worker_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TD_DB", str(tmp_path / "records.sqlite"))
    monkeypatch.setenv("TD_OWNER_TOKEN", OWNER)
    monkeypatch.setenv("TD_WORKER_KEY", WORKER)
    monkeypatch.setenv("TD_LIVE_FIGHTS", "worker-standin")
    monkeypatch.setenv("TD_STATIC_DIR", "")
    monkeypatch.setattr(LiveController, "spawn", lambda *_: pytest.fail("A worker mode tried to spawn a process"))
    seconds = [1_800_000_000.0]
    monkeypatch.setattr(RemoteController, "clock", lambda _: seconds[0])
    return tmp_path, seconds


def server():
    return TestClient(create_app(worker_timing=WorkerTiming(poll=0.01)))


def fail(reply, status, code):
    assert (reply.status_code, reply.json()["error"]["code"]) == (status, code), reply.text
    if reply.request.url.path.startswith("/api/worker/"):
        assert reply.headers["cache-control"] == "no-store"
    return reply.json()["error"]


def owner_status(client):
    return client.get("/api/owner/options", headers=OWNER_AUTH).json()


def queue(client, contract, **kwargs):
    url = create(client, limit=kwargs.pop("limit", 60_000), **kwargs)
    return url, start(client, url, contract)


def claim(client, key=KEY, *, accept=("standin",), real_fight_id=None, headers=WORKER_AUTH, **extra):
    return client.post("/api/worker/claim", headers=headers,
                       json={"claim_key": key, "accept": list(accept), "real_fight_id": real_fight_id, **extra})


class Worker:
    def __init__(self, client, job, key=KEY):
        self.client = client
        self.job = job
        self.prefix = "/api/worker/jobs/" + job["job_id"]
        self.headers = {**WORKER_AUTH, "X-Thunderdome-Claim": key}

    def heartbeat(self, stage=None, *, unsafe=False):
        return self.client.post(self.prefix + "/heartbeat", headers=self.headers,
                                json={"stage": stage, "unsafe": unsafe})

    def upload(self, name, chunk, offset=0, **headers):
        return self.client.put(self.prefix + "/files/" + name, params={"offset": offset},
                               headers={**self.headers, **headers}, content=chunk)

    def finish(self, files, *, exit_code=0, cleaned=True, unsafe=False):
        manifest = {name: {"size": len(data), "sha256": sha256(data).hexdigest()} for name, data in files.items()}
        return self.client.post(self.prefix + "/finish", headers=self.headers,
                                json={"exit_code": exit_code, "cleaned": cleaned, "unsafe": unsafe, "files": manifest})

    def send(self, files):
        for name, data in files.items():
            response = self.upload(name, data)
            assert response.status_code == 200, response.text
            assert response.json() == {"size": len(data)}

    def directory(self, root):
        return root / "runs" / self.job["spec"]["fight_id"][2:]


def worker(client, **kwargs):
    response = claim(client, **kwargs)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return Worker(client, response.json()["job"], kwargs.get("key", KEY))


def recording(*, mode="standin", draw=None, review=False):
    files = {path.name: path.read_bytes() for path in (EXAMPLES / "run-standin").iterdir()}
    files["meta.json"] = json.dumps({"mode": mode, "limit_s": 600 if mode == "real" else 60}).encode()
    if draw is not None or review:
        for name in ("patch-{}.diff", "grade-{}.json"):
            files[name.format("b")] = files[name.format("a")]
        if draw:
            files["time-b.json"] = files["time-a.json"]
    if review:
        files["patch-a.diff"] += TEST_CHANGE.replace("@@\n\n", "@@\n \n").encode()
    return files


def live_files(files):
    starts = {f"start-{key}.json": json.dumps({"start_ms": json.loads(files[f"time-{key}.json"])["start_ms"]}).encode()
              for key in "ab"}
    names = ("events-a.jsonl", "events-b.jsonl", "time-a.json", "time-b.json")
    return {**starts, **{name: files[name] for name in names}}


def published(client, url):
    def read():
        events = client.get(url + "/events").json()["events"]
        return events if any(item["type"] == "message" for item in events) else None

    return wait_for(read, "public worker events")


@pytest.mark.parametrize("draw", [False, True])
def test_complete_recording_and_public_routes(worker_env, contract, draw):
    root, _ = worker_env
    with server() as client:
        url, fight_id = queue(client, contract)
        options = contract("OwnerOptions", owner_status(client))
        assert options["worker"]["job"]["state"] == "queued"
        assert "setup_failure" not in options["standin_scripts"]
        runner = worker(client)
        job = runner.job
        spec = job["spec"]
        assert job["spec_sha256"] == digest(spec)
        assert spec == {"version": 1, "job_id": job["job_id"], "fight_id": fight_id, "mode": "standin",
                        "limit_ms": 60_000, "standin": {"a": "good", "b": "wrong"}, "bug_id": "b_tabsplit",
                        "materials_sha256": materials_sha256()}
        contract("WorkerClaim", {"job": job})
        folder = runner.directory(root)
        assert folder.stat().st_mode & 0o777 == 0o700
        assert runner.heartbeat("preparing").json() == {"action": "continue"}
        assert (folder / "stage").read_text().strip() == "preparing"
        assert runner.heartbeat("fighting").json() == {"action": "continue"}
        assert runner.heartbeat("preparing").json() == {"action": "continue"}
        assert (folder / "stage").read_text().strip() == "fighting"
        files = recording(draw=draw)
        partial = live_files(files)
        runner.send(partial)
        before = published(client, url)
        assert runner.heartbeat("grading").json() == {"action": "continue"}
        assert runner.heartbeat("fighting").json() == {"action": "continue"}
        assert (folder / "stage").read_text().strip() == "grading"
        runner.send({name: data for name, data in files.items() if name not in partial})
        report = {**partial, **files}
        assert runner.finish(report).json() == {"accepted": True}
        data = replay(client, url, contract)
        assert data["events"][:len(before)] == before
        assert data["fight"]["decision"]["outcome"] == ("draw" if draw else "win")
        assert data["fight"]["decision"]["winner"] == (None if draw else "a")
        assert data["fight"]["corners"]["a"]["score"]["total"] == 100.0
        assert owner_status(client)["worker"]["job"] is None
        assert (folder / "cleaned").read_bytes() == b""
        assert all(path.stat().st_mode & 0o777 == 0o600 for path in folder.iterdir())
        owner_patch = url.replace("/api/", "/api/owner/") + "/patch/a"
        assert client.get(owner_patch, headers=OWNER_AUTH).content == files["patch-a.diff"]
        for path in ("/api/health", "/api/fights", "/api/scoreboard?kind=sample", url, url + "/events", url + "/replay",
                     url + "/events/stream"):
            response = client.get(path)
            assert response.status_code == 200
            for private in (job["job_id"], job["spec_sha256"], WORKER, KEY, "SAMPLE-THREAD",
                            "SAMPLE FILE CONTENTS", "PRIVATE THINKING", "last_seen_at", "lease_seconds"):
                assert private not in response.text


@pytest.mark.parametrize("value", [None, "too short", OWNER])
def test_startup_requires_a_separate_worker_key(worker_env, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("TD_WORKER_KEY")
    else:
        monkeypatch.setenv("TD_WORKER_KEY", value)
    with pytest.raises(RuntimeError, match="TD_WORKER_KEY"):
        create_app()


def test_credentials_validation_and_disabled_worker(worker_env, monkeypatch, contract):
    with server() as client:
        for headers in ({}, {"X-Thunderdome-Worker": "wrong"}, AUTH, OWNER_AUTH,
                        {"X-Thunderdome-Worker": OWNER}):
            fail(claim(client, headers=headers), 401, "unauthorized")
        for headers in (WORKER_AUTH, {"Authorization": f"Bearer {WORKER}"}, {"X-Thunderdome-Owner": WORKER},
                        {**AUTH, "X-Thunderdome-Owner": WORKER}):
            fail(client.post("/api/fights", headers=headers, json={}), 401, "unauthorized")
        assert client.get("/api/owner/options", headers={**OWNER_AUTH, "Authorization": "Bearer proxy"}).status_code == 200
        fail(claim(client, surprise=True), 422, "validation_error")
        fail(claim(client, key="short"), 422, "validation_error")
        fail(claim(client, accept=("standin", "standin")), 422, "validation_error")
        url, _ = queue(client, contract)
        runner = worker(client)
        wrong = Worker(client, runner.job, OTHER_KEY)
        fail(wrong.heartbeat(), 404, "not_found")
        fail(wrong.upload("meta.json", b"hello"), 404, "not_found")
        fail(wrong.finish({}), 404, "not_found")
        fail(client.post(runner.prefix + "/heartbeat", headers=OWNER_AUTH, json={}), 401, "unauthorized")
        fail(client.post(runner.prefix + "/heartbeat", headers=runner.headers, json={"stage": None, "unsafe": 0}),
             422, "validation_error")
        assert client.post(url + "/cancel", headers=OWNER_AUTH).status_code == 202
    monkeypatch.delenv("TD_LIVE_FIGHTS")
    with server() as client:
        fail(claim(client), 503, "worker_disabled")
        assert owner_status(client)["worker"] is None


def test_claim_repeats_and_parallel_workers_get_one_job(worker_env, contract):
    with server() as client, ThreadPoolExecutor() as threads:
        queue(client, contract)
        keys = [f"{index:064x}" for index in range(1, 11)]
        replies = list(threads.map(lambda key: claim(client, key).json()["job"], keys))
        jobs = [(key, job) for key, job in zip(keys, replies) if job is not None]
        assert len(jobs) == 1
        key, job = jobs[0]
        assert claim(client, key).json()["job"] == job
        assert claim(client, OTHER_KEY).json() == {"job": None}
        with client.app.state.database.transaction() as db:
            row = db.execute("SELECT * FROM jobs").fetchone()
            assert row["claim_sha256"] == sha256(key.encode()).hexdigest()
            assert key not in repr(tuple(row))


def test_only_real_worker_authorized_for_that_fight_gets_it(worker_env, monkeypatch, contract):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "worker-real")
    with server() as client:
        url, fight_id = queue(client, contract, kind="experiment", limit=600_000)
        assert claim(client, real_fight_id=fight_id).json() == {"job": None}
        assert claim(client, accept=("real",)).json() == {"job": None}
        assert claim(client, accept=("real",), real_fight_id="f_another").json() == {"job": None}
        runner = worker(client, accept=("standin", "real"), real_fight_id=fight_id)
        assert runner.job["spec"]["mode"] == "real" and runner.job["spec"]["standin"] is None
        files = recording(mode="real")
        runner.send(files)
        assert runner.finish(files).status_code == 200
        result = replay(client, url, contract)
        assert result["fight"]["decision"]["outcome"] == "unscored"
        assert result["fight"]["corners"]["a"]["score"] is None


def test_an_official_fight_on_a_private_bug_is_scored(worker_env, monkeypatch, contract, tmp_path):
    monkeypatch.setenv("TD_LIVE_FIGHTS", "worker-real")
    monkeypatch.setenv("TD_BENCHMARKS", str(tmp_path / "bugs"))
    make_benchmark(tmp_path / "bugs")
    digest = benchmark(PRIVATE_BUG).sha256
    folder = bug_recording(tmp_path / "recording", PRIVATE_BUG, digest)
    files = {path.name: path.read_bytes() for path in folder.iterdir()}
    files["meta.json"] = json.dumps(json.loads(files["meta.json"]) | {"limit_s": 600}).encode()
    # Both fixes are valid and the same size. B is slower.
    files |= {"patch-b.diff": files["patch-a.diff"], "grade-b.json": files["grade-a.json"],
              "time-b.json": json.dumps(json.loads(files["time-b.json"]) | {"ms": 300}).encode()}
    with server() as client:
        options = contract("OwnerOptions", client.get("/api/owner/options", headers=OWNER_AUTH).json())
        assert {bug["id"]: bug["kind"] for bug in options["bugs"]} == {
            "b_tabsplit": "experiment", PRIVATE_BUG: "official"}
        fighters = {"a": options["a"], "b": options["b"], "limit_ms": 600_000, "kind": "official"}
        demo = client.post("/api/fights", headers=OWNER_AUTH, json={**fighters, "bug_id": "b_tabsplit"}).json()
        fail(client.post(f"/api/fights/{demo['id']}/start", headers=OWNER_AUTH), 409, "wrong_mode")
        fight = client.post("/api/fights", headers=OWNER_AUTH, json={**fighters, "bug_id": PRIVATE_BUG}).json()
        url = "/api/fights/" + fight["id"]
        start(client, url, contract)
        assert claim(client, accept=("real",)).json() == {"job": None}  # The worker must name the approved fight.
        runner = worker(client, accept=("real",), real_fight_id=fight["id"])
        assert runner.job["spec"]["mode"] == "real"
        runner.send(files)
        assert runner.finish(files).status_code == 200
        result = replay(client, url, contract)["fight"]
        assert (result["kind"], result["status"], result["scoring_version"]) == ("official", "finished", 1)
        assert (result["decision"]["outcome"], result["decision"]["winner"]) == ("win", "a")
        assert [result["corners"][key]["score"]["total"] for key in "ab"] == [100, 75]
        assert result["corners"]["a"]["patch_status"] == "withheld"
        board = contract("Scoreboard", client.get("/api/scoreboard?kind=official").json())
        assert "Claude" in json.dumps(board)


def test_unsupported_kinds_and_standins_are_rejected(worker_env):
    with server() as client:
        for args, code in (
            ({"kind": "official", "limit": 60_000}, "wrong_mode"),
            ({"scripts": ("setup_failure", "good"), "limit": 60_000}, "wrong_mode"),
            ({"limit": 60_001}, "wrong_mode"),
        ):
            url = create(client, **args)
            fail(client.post(url + "/start", headers=OWNER_AUTH), 409, code)
        assert claim(client).json() == {"job": None}


def test_upload_offsets_file_names_limits_and_symlinks(worker_env, contract, monkeypatch):
    root, _ = worker_env
    with server() as client:
        queue(client, contract)
        runner = worker(client)
        first = b"abc"
        assert runner.upload("meta.json", first).json() == {"size": 3}
        assert runner.upload("meta.json", first).json() == {"size": 3}
        assert runner.upload("meta.json", b"bc", 1).json() == {"size": 3}
        assert runner.upload("meta.json", b"def", 3).json() == {"size": 6}
        for offset, chunk in ((0, b"xyz"), (1, b"bcdefz"), (9, b"z")):
            assert fail(runner.upload("meta.json", chunk, offset), 409, "wrong_offset")["size"] == 6
        assert runner.directory(root).joinpath("meta.json").read_bytes() == b"abcdef"
        for name in ("stderr-a.txt", "..%2Foutside", "%2e%2e%5coutside"):
            fail(runner.upload(name, b"no"), 404, "not_found")
        fail(runner.upload("events-a.jsonl", iter((b"x" * MAX_CHUNK, b"x")), **{"Content-Length": "1"}),
             413, "too_large")
        monkeypatch.setattr("thunderdome.remote.MAX_ARTIFACT", 7)
        monkeypatch.setattr("thunderdome.remote.MAX_LOG", 2)
        fail(runner.upload("meta.json", b"gh", 6), 413, "too_large")
        fail(runner.upload("events-a.jsonl", b"abc"), 413, "too_large")
        outside = root / "outside"
        outside.write_bytes(b"original")
        runner.directory(root).joinpath("time-a.json").symlink_to(outside)
        fail(runner.upload("time-a.json", b"changed"), 409, "files_differ")
        assert outside.read_bytes() == b"original"


def test_report_hash_size_missing_extra_idempotency_and_frozen_upload(worker_env, contract):
    with server() as client:
        url, _ = queue(client, contract)
        runner = worker(client)
        files = recording()
        runner.send(files)
        for changed in (
            {**files, "meta.json": files["meta.json"].replace(b"60", b"61")},
            {**files, "meta.json": b"x"},
            {key: value for key, value in files.items() if key != "meta.json"},
            {**files, "extra.json": b""},
            {**files, "start-a.json": b""},
        ):
            fail(runner.finish(changed), 409, "files_differ")
        assert runner.finish(files).json() == {"accepted": True}
        replay(client, url, contract)
        assert runner.finish(files).json() == {"accepted": True}
        fail(runner.finish(files, cleaned=False), 409, "job_reported")
        fail(runner.upload("meta.json", files["meta.json"]), 409, "job_reported")
        fail(runner.heartbeat(), 410, "job_over")


@pytest.mark.parametrize(("case", "code"), [
    ("missing-grade", "grading_failed"), ("bad-grade", "grading_failed"),
    ("bad-result", "setup_failed"), ("missing-meta", "grading_failed"),
    ("missing-events", "grading_failed"), ("unknown-exit", "setup_failed"), ("unclean", "cleanup_failed"),
])
def test_bad_or_incomplete_recording_cannot_win(worker_env, contract, case, code):
    with server() as client:
        url, _ = queue(client, contract)
        runner = worker(client)
        files = recording()
        if case == "missing-grade":
            del files["grade-b.json"]
        if case == "bad-grade":
            files["grade-b.json"] = b'{"grade":"pass"}'
        if case == "bad-result":
            files["result.json"] = b"{"
        if case == "missing-meta":
            del files["meta.json"]
        if case == "missing-events":
            del files["events-b.jsonl"]
        runner.send(files)
        assert runner.finish(files, exit_code=None if case == "unknown-exit" else 0,
                             cleaned=case != "unclean").status_code == 200
        result = replay(client, url, contract)["fight"]
        assert result["no_contest_code"] == code
        assert result["decision"] is None


def test_approval_expires_and_new_approval_has_new_identity(worker_env, contract):
    _, clock = worker_env
    with server() as client:
        url, _ = queue(client, contract)
        old = owner_status(client)["worker"]["job"]
        clock[0] += 600
        assert claim(client).json() == {"job": None}
        fight = client.get(url).json()
        assert (fight["status"], fight["stage"]) == ("pending", None)
        start(client, url, contract)
        new = worker(client)
        assert new.job["job_id"] != old["job_id"]
        with client.app.state.database.transaction() as db:
            assert db.execute("SELECT state FROM jobs WHERE job_id = ?", (old["job_id"],)).fetchone()[0] == "expired"


@pytest.mark.parametrize("when", ["queued", "fighting", "racing"])
def test_cancel_before_and_after_claim(worker_env, contract, when):
    with server() as client, ThreadPoolExecutor() as threads:
        url, _ = queue(client, contract)
        if when == "racing":
            pending = threads.submit(claim, client)
        elif when == "fighting":
            runner = worker(client)
            assert runner.heartbeat("fighting").json() == {"action": "continue"}
        response = client.post(url + "/cancel", headers=OWNER_AUTH)
        assert response.status_code == 202 and response.json()["stage"] == "stopping"
        if when == "racing":
            job = pending.result().json()["job"]
            runner = Worker(client, job) if job is not None else None
        elif when == "queued":
            runner = None
        if runner is not None:
            assert client.post(url + "/cancel", headers=OWNER_AUTH).status_code == 202
            assert runner.heartbeat().json() == {"action": "stop"}
            assert runner.finish({}, exit_code=3).status_code == 200
        else:
            assert claim(client).json() == {"job": None}
        assert replay(client, url, contract)["fight"]["no_contest_code"] == "cancelled"


@pytest.mark.parametrize("returns", [False, True])
def test_worker_disconnect_and_grace(worker_env, contract, returns):
    _, clock = worker_env
    with server() as client:
        url, _ = queue(client, contract)
        runner = worker(client)
        clock[0] += 31
        assert not owner_status(client)["worker"]["connected"]
        if returns:
            clock[0] += 500
            assert runner.heartbeat("fighting").json() == {"action": "continue"}
            assert owner_status(client)["worker"]["connected"]
            files = recording()
            runner.send(files)
            assert runner.finish(files).status_code == 200
            assert replay(client, url, contract)["fight"]["status"] == "finished"
        else:
            clock[0] += 570
            assert runner.heartbeat().json() == {"action": "stop"}
            clock[0] += 300
            fail(runner.heartbeat(), 410, "job_over")
            assert replay(client, url, contract)["fight"]["no_contest_code"] == "cleanup_failed"


def test_hard_deadline_from_claim(worker_env, contract, monkeypatch):
    _, clock = worker_env
    monkeypatch.setenv("TD_LIVE_FIGHTS", "worker-real")
    with server() as client:
        url, fight_id = queue(client, contract, kind="experiment", limit=600_000)
        runner = worker(client, accept=("real",), real_fight_id=fight_id)
        for _ in range(3):
            clock[0] += 500
            assert runner.heartbeat().json() == {"action": "stop" if clock[0] == 1_800_001_500 else "continue"}
        assert runner.finish({}, exit_code=None, cleaned=False).status_code == 200
        assert replay(client, url, contract)["fight"]["no_contest_code"] == "timed_out"


@pytest.mark.parametrize("kind", ["plain", "split", "base64", "heartbeat", "finish"])
def test_unsafe_output_blocks_publication_and_holds_exports(worker_env, contract, kind):
    root, clock = worker_env
    fake = b"sk-ant-" + b"x" * 30
    with server() as client:
        url, fight_id = queue(client, contract)
        runner = worker(client)
        log = runner.directory(root) / "events-a.jsonl"
        if kind == "heartbeat":
            assert runner.heartbeat(unsafe=True).json() == {"action": "stop"}
        elif kind == "finish":
            assert runner.finish({}, exit_code=None, cleaned=False, unsafe=True).status_code == 200
        else:
            prefix = b""
            if kind == "split":
                prefix, fake = fake[:10], fake[10:]
                assert runner.upload(log.name, prefix).json() == {"size": len(prefix)}
            if kind == "base64":
                fake = base64.b64encode(fake)
            fail(runner.upload(log.name, fake, len(prefix)), 422, "unsafe_output")
            assert (log.read_bytes() if log.exists() else b"") == prefix
            assert runner.heartbeat().json() == {"action": "stop"}
        exports = client.get("/api/owner/exports", headers=OWNER_AUTH).json()
        assert fight_id in exports["held_by"]
        clock[0] += 301
        result = replay(client, url, contract)
        assert result["fight"]["no_contest_code"] == "cleanup_failed"  # Nobody confirmed that they are clean.
        assert fight_id in client.get("/api/owner/exports", headers=OWNER_AUTH).json()["held_by"]
        assert [item["type"] for item in result["events"]] == ["no_contest"]
        fail(runner.heartbeat(), 410, "job_over")


def test_manual_review_survives_restart_and_reuses_exact_patch(worker_env, contract):
    with server() as client:
        url, _ = queue(client, contract, scripts=("review", "good"))
        runner = worker(client)
        files = recording(review=True)
        runner.send(files)
        assert runner.finish(files).status_code == 200
        wait_for(lambda: owner_status(client)["worker"]["job"] is None, "job to close")
        fight = client.get(url).json()
        assert (fight["status"], fight["stage"], fight["decision"]) == ("grading", None, None)
        fail(client.get(url + "/replay"), 409, "not_finished")
    with server() as client:
        route = url.replace("/api/", "/api/owner/") + "/review"
        fail(client.get(route, headers=WORKER_AUTH), 401, "unauthorized")
        private = contract("PrivateReview", client.get(route, headers=OWNER_AUTH).json())
        assert "assert sum(split_evenly(3000, 3)) == 3000" in json.dumps(private)
        sha = private["corners"]["a"]["patch_sha256"]
        response = client.post(url + "/review", headers=OWNER_AUTH,
                               json={"corner": "a", "review": 0, "ruling": "allowed", "patch_sha256": sha})
        assert response.status_code == 200, response.text
        fight = replay(client, url, contract)["fight"]
        assert fight["decision"]["winner"] == "a" and fight["corners"]["a"]["score"]["total"] == 100.0
        assert "assert sum" not in json.dumps(fight["corners"]["a"]["reviews"])


@pytest.mark.parametrize("stage", ["queued", "preparing", "fighting", "grading", "reported", "stopping"])
def test_resume_each_worker_stage(worker_env, contract, monkeypatch, stage):
    files = recording()
    partial = live_files(files)
    report = {**partial, **files}
    job = None
    events = []
    with monkeypatch.context() as patch:
        if stage == "reported":
            original = RemoteController.tick
            patch.setattr(RemoteController, "tick",
                          lambda self, run: original(self, run) if run.report is None else None)
        with server() as client:
            url, fight_id = queue(client, contract)
            if stage != "queued":
                runner = worker(client)
                job = runner.job
                if stage != "preparing":
                    runner.heartbeat("fighting")
                    runner.send(partial)
                    events = published(client, url)
                if stage in ("grading", "reported"):
                    runner.heartbeat("grading")
                if stage == "reported":
                    runner.send({name: data for name, data in files.items() if name not in partial})
                    assert runner.finish(report).status_code == 200
                    assert owner_status(client)["worker"]["job"]["state"] == "reported"
                if stage == "stopping":
                    assert client.post(url + "/cancel", headers=OWNER_AUTH).status_code == 202
    with server() as client:
        if stage != "reported":
            runner = worker(client)
            assert job is None or runner.job == job
            assert runner.job["spec"]["fight_id"] == fight_id
            if stage == "stopping":
                assert runner.heartbeat().json() == {"action": "stop"}
                assert runner.finish(partial, exit_code=3).status_code == 200
            else:
                runner.heartbeat("grading")
                runner.send(report if stage in ("queued", "preparing") else files)
                assert runner.finish(report).status_code == 200
        data = replay(client, url, contract)
        assert data["fight"]["no_contest_code"] == ("cancelled" if stage == "stopping" else None)
        assert data["events"][:len(events)] == events
        assert len([event for event in data["events"] if event["type"] == "fight_start"]) == 1
        assert len([event for event in data["events"] if event["type"] == "message"]) == 2


@pytest.mark.parametrize(("cleaned", "code"), [(True, "unsafe_output"), (False, "cleanup_failed")])
def test_unsafe_output_never_hides_a_failed_cleanup(worker_env, contract, cleaned, code):
    with server() as client:
        url, fight_id = queue(client, contract)
        runner = worker(client)
        assert runner.upload("events-a.jsonl", b"{}\n").status_code == 200
        runner.heartbeat(unsafe=True)
        # The worker may still ask whether an earlier chunk arrived, but it cannot send anything.
        assert runner.upload("events-a.jsonl", b"", 3).json() == {"size": 3}
        assert fail(runner.upload("events-b.jsonl", b"", 3), 409, "wrong_offset")["size"] == 0
        fail(runner.upload("events-a.jsonl", b"{}\n", 3), 422, "unsafe_output")
        assert runner.finish({"events-a.jsonl": b"{}\n"}, exit_code=3, cleaned=cleaned, unsafe=True).status_code == 200
        assert replay(client, url, contract)["fight"]["no_contest_code"] == code
        assert fight_id in client.get("/api/owner/exports", headers=OWNER_AUTH).json()["held_by"]


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("off", [False, True])
def test_restart_mismatch_or_nonworker_mode_ends_job(worker_env, contract, monkeypatch, off, late):
    root, clock = worker_env
    with server() as client:
        url, _ = queue(client, contract)
        runner = worker(client)
        runner.heartbeat("fighting")
        runner.send(live_files(recording()))
        prefix = published(client, url)
        job = runner.job
        if late:
            for _ in range(3):
                clock[0] += 350
                action = runner.heartbeat().json()["action"]
            assert action == "stop"
    if off:
        monkeypatch.delenv("TD_LIVE_FIGHTS")
    else:
        Worker(None, job).directory(root).joinpath("events-a.jsonl").write_bytes(b"")
    with server() as client:
        data = replay(client, url, contract)
        assert data["events"][:-1] == prefix
        assert data["fight"]["no_contest_code"] == ("timed_out" if late else "cleanup_failed")
        if not off:
            fail(Worker(client, job).heartbeat(), 410, "job_over")


def test_job_triggers_and_upgrade_preservation(worker_env, contract):
    root, _ = worker_env
    with server() as client:
        url, _ = queue(client, contract)
        runner = worker(client)
        assert runner.finish({}, exit_code=1).status_code == 200
        replay(client, url, contract)
        database = client.app.state.database
        with database.transaction(write=True) as db:
            for statement in (
                "UPDATE jobs SET job_id = 'changed'", "UPDATE jobs SET fight_id = 'changed'",
                "UPDATE jobs SET spec = '{}'", "UPDATE jobs SET spec_sha256 = 'changed'",
                "UPDATE jobs SET approved_at = 0", "UPDATE jobs SET expires_at = 0",
                "UPDATE jobs SET report = NULL", "DELETE FROM jobs", "INSERT OR REPLACE INTO jobs SELECT * FROM jobs",
            ):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(statement)
        backup = root / "copy.sqlite"
        copy(database.path, backup)
        preserved(database.path, backup)
        with sqlite3.connect(backup) as db:
            db.execute("UPDATE jobs SET last_seen_at = 0")
        with pytest.raises(UpgradeError, match="jobs"):
            preserved(database.path, backup)


def test_finish_and_append_serialize(worker_env, contract):
    with server() as client, ThreadPoolExecutor() as threads:
        url, _ = queue(client, contract)
        runner = worker(client)
        files = recording()
        runner.send(files)
        upload = threads.submit(runner.upload, "version-a.txt", b"1.2.3")
        finish = threads.submit(runner.finish, files)
        upload, finish = upload.result(), finish.result()
        if upload.status_code == 200:
            fail(finish, 409, "files_differ")
            assert runner.finish({**files, "version-a.txt": b"1.2.3"}).status_code == 200
        else:
            fail(upload, 409, "job_reported")
            assert finish.status_code == 200
        assert replay(client, url, contract)["fight"]["status"] == "finished"


def test_chunk_scan_leaves_sqlite_available(worker_env, contract, monkeypatch):
    from threading import Event

    from thunderdome.publication import has_credential

    entered, release = Event(), Event()

    def slow_scan(data):
        entered.set()
        assert release.wait(4)
        return has_credential(data)

    monkeypatch.setattr("thunderdome.remote.has_credential", slow_scan)
    with server() as client, ThreadPoolExecutor() as threads:
        queue(client, contract)
        runner = worker(client)
        upload = threads.submit(runner.upload, "version-a.txt", b"1.2.3")
        try:
            assert entered.wait(4)
            other = threads.submit(create, client)
            assert other.result(timeout=2).startswith("/api/fights/")
        finally:
            release.set()
        assert upload.result().status_code == 200


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("cleaned", [False, True])
@pytest.mark.parametrize("how", ["heartbeat", "finish", "upload"])
def test_a_login_after_a_timeout_holds_exports_but_stays_a_timeout(worker_env, contract, restart, cleaned, how):
    root, clock = worker_env
    leak = b"sk-ant-" + b"x" * 30
    with server() as client:
        url, fight_id = queue(client, contract)
        runner = worker(client)
        assert runner.upload("events-a.jsonl", b"{}\n").status_code == 200
        for _ in range(3):
            clock[0] += 350
            action = runner.heartbeat().json()["action"]
        assert action == "stop"
        if how == "heartbeat":
            assert runner.heartbeat(unsafe=True).json() == {"action": "stop"}
        elif how == "upload":
            fail(runner.upload("events-a.jsonl", leak, 3), 422, "unsafe_output")
        if how != "finish":  # Nothing more is taken, but the worker may ask what arrived.
            fail(runner.upload("events-a.jsonl", b"{}\n", 3), 422, "unsafe_output")
            assert runner.upload("events-a.jsonl", b"", 3).json() == {"size": 3}
        if not restart:
            assert runner.finish({"events-a.jsonl": b"{}\n"}, exit_code=3, cleaned=cleaned, unsafe=True).status_code == 200
            ended = replay(client, url, contract)
    if restart:
        with server() as client:
            runner = Worker(client, runner.job)
            if how != "finish":
                fail(runner.upload("events-a.jsonl", b"{}\n", 3), 422, "unsafe_output")
            assert runner.finish({"events-a.jsonl": b"{}\n"}, exit_code=3, cleaned=cleaned, unsafe=True).status_code == 200
            ended = replay(client, url, contract)
    with server() as client:
        assert (ended["fight"]["no_contest_code"], ended["fight"]["decision"]) == ("timed_out", None)
        assert leak.decode() not in json.dumps(ended)
        assert client.get("/api/owner/exports", headers=OWNER_AUTH).json()["held_by"] == [fight_id]


@pytest.mark.parametrize("names", [True, False])
def test_a_release_with_only_the_names_of_the_hidden_tests_can_approve_exports(
        worker_env, contract, monkeypatch, tmp_path, names):
    root, _ = worker_env
    release = tmp_path / "release"
    release.mkdir()
    if names:
        (release / "hidden.json").write_text(json.dumps(materials.summary()))
    builtin = materials.benchmark()
    monkeypatch.setattr(packages, "benchmark", lambda _: replace(builtin, hidden=materials.hidden_tests(release)))
    monkeypatch.setenv("TD_LIVE_FIGHTS", "worker-real")
    with server() as client:
        url, fight_id = queue(client, contract, kind="experiment", limit=600_000)
        runner = worker(client, accept=("real",), real_fight_id=fight_id)
        files = recording(mode="real")
        runner.send(files)
        assert runner.finish(files).status_code == 200
        assert replay(client, url, contract)["fight"]["status"] == "finished"
        assert client.get("/api/owner/exports", headers=OWNER_AUTH).json()["connected"] is False
    with sqlite3.connect(root / "records.sqlite") as db:
        saved = b"".join(row[0] for row in db.execute("SELECT contents FROM export_files WHERE fight_id = ?", (fight_id,)))
    assert bool(saved) is names
    assert not any(name.encode() in saved for name in materials.hidden_tests())
