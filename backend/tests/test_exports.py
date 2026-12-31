import json
import os
import subprocess
import sys
import socket
import sqlite3
from collections import Counter, deque
from dataclasses import replace
from datetime import UTC, datetime
from email.parser import BytesParser
from email.policy import default
from email.utils import format_datetime
from hashlib import sha1, sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from time import monotonic

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from thunderdome import export_box, packages
from thunderdome.exports import LEASE_SECONDS, MAX_ATTEMPTS, MAX_DELAY, ExportWorker, register_exports
from thunderdome.storage import Database, Problem, event

FILES = ("bug.md", "patch-a.diff", "patch-b.diff", "grades.json", "events.jsonl", "decision.json", "manifest.json")
PUBLISHED = {"patch": None, "patch_status": "none", "fouls": [], "reviews": [], "grade": None}
PATCH = "diff --git a/tabs.py b/tabs.py\n--- a/tabs.py\n+++ b/tabs.py\n@@ -1 +1 @@\n-return 0\n+return 1\n"


class MockBox:
    def __init__(self):
        self.folders = {}
        self.files = {}
        self.requests = []
        self.errors = deque()
        self.drop = set()
        self.conflict_fields = ("sha1", "size")
        self.rename_conflict_status = 409
        self.block = None
        self.errors_seen = []

    def handle(self, request):
        assert "Authorization" not in request.headers
        assert request.headers["Host"].startswith("127.0.0.1:")
        self.requests.append((request.command, request.path))
        if self.block:
            entered, release = self.block
            entered.set()
            assert release.wait(5)
        if self.errors:
            return self.errors.popleft()
        body = request.rfile.read(int(request.headers.get("Content-Length", 0)))
        if request.path == "/gateway/2.0/folders":
            assert request.command == "POST"
            attrs = json.loads(body)
            assert attrs["parent"] == {"id": "42"}
            name = attrs["name"]
            if name in self.folders:
                return 409, self.conflict({"type": "folder", "id": self.folders[name], "name": name}), {}
            self.folders[name] = str(len(self.folders) + 1)
            return 201, {"id": self.folders[name]}, {}
        if request.command == "GET" and request.path.startswith("/gateway/2.0/folders/"):
            folder_id, query = request.path.removeprefix("/gateway/2.0/folders/").split("/items?")
            assert query == "fields=name,size,sha1"
            if folder_id == "42":
                entries = [{"name": name, "id": value} for name, value in self.folders.items()]
            else:
                entries = [
                    {"name": name, "size": len(contents), "sha1": sha1(contents).hexdigest()}
                    for name in FILES if (contents := self.files.get(f"{folder_id}-{name}")) is not None
                ]
            return 200, {"entries": entries, "total_count": len(entries), "limit": 100}, {}
        if request.path.startswith("/gateway/2.0/folders/"):
            assert request.command == "PUT"
            folder_id, name = request.path.rsplit("/", 1)[1], json.loads(body)["name"]
            if self.folders.get(name, folder_id) != folder_id:
                return self.rename_conflict_status, self.conflict(
                    {"type": "folder", "id": self.folders[name], "name": name}), {}
            # The final name appears only on a complete folder.
            assert all(f"{folder_id}-{file}" in self.files for file in FILES)
            self.folders = {key: value for key, value in self.folders.items() if value != folder_id} | {name: folder_id}
            return 200, {"id": folder_id, "name": name}, {}
        if request.path.startswith("/gateway/2.0/files/"):
            assert request.command == "GET"
            file_id, fields = request.path.removeprefix("/gateway/2.0/files/").split("?")
            assert fields == "fields=sha1"
            folder_id, index = file_id.split("-")
            contents = self.files[folder_id + "-" + FILES[int(index)]]
            return 200, {"sha1": sha1(contents).hexdigest()}, {}
        assert request.path == "/upload/api/2.0/files/content"
        assert request.command == "POST"
        content_type = request.headers["Content-Type"]
        message = BytesParser(policy=default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + body
        )
        attributes, uploaded = message.iter_parts()
        assert attributes.get_param("name", header="content-disposition") == "attributes"
        assert uploaded.get_param("name", header="content-disposition") == "file"
        attrs = json.loads(attributes.get_payload(decode=True))
        folder_id, name = attrs["parent"]["id"], attrs["name"]
        assert folder_id in self.folders.values()
        assert uploaded.get_filename() == name
        self.requests[-1] = ("file", name)
        contents = uploaded.get_payload(decode=True)
        file_id = folder_id + "-" + name
        if file_id in self.files:
            old = self.files[file_id]
            metadata = {"sha1": sha1(old).hexdigest(), "size": len(old)}
            item = {"type": "file", "id": folder_id + "-" + str(FILES.index(name)), "name": name}
            item.update({key: metadata[key] for key in self.conflict_fields})
            return 409, self.conflict([item]), {}
        self.files[file_id] = contents
        if name in self.drop:
            self.drop.remove(name)
            return None
        return 201, {"entries": [{"type": "file", "name": name}], "total_count": 1}, {}

    @staticmethod
    def conflict(items):
        return {"code": "item_name_in_use", "context_info": {"conflicts": items}}


@pytest.fixture
def box(monkeypatch):
    box = MockBox()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                response = box.handle(self)
                if response is None:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                status, data, headers = response
                body = json.dumps(data).encode()
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                box.errors_seen.append(exc)
                self.close_connection = True

        do_GET = do_PUT = do_POST

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setenv("TD_BOX_GATEWAY", base + "/gateway")
        monkeypatch.setenv("TD_BOX_UPLOAD_GATEWAY", base + "/upload")
        monkeypatch.setenv("TD_BOX_FOLDER_ID", "42")
        try:
            yield box
        finally:
            server.shutdown()
            thread.join()
            assert not box.errors_seen


class Clock:
    now = 1_800_000_000

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def database(tmp_path, monkeypatch):
    for key in ("TD_BOX_GATEWAY", "TD_BOX_UPLOAD_GATEWAY", "TD_BOX_FOLDER_ID"):
        monkeypatch.delenv(key, raising=False)
    database = Database(tmp_path / "queue.sqlite")
    database.initialize()
    return database


def fight(database, fight_id="f_one", *, approve=True, owner_approval=True, corner_b=None, kind="official", status="finished", report="Fix the split.\n", day=1):
    stamp = f"2026-12-{day:02d}T01:00:00Z"
    decision = {"outcome": "unscored", "winner": None, "reason": "Setup test."} if kind == "experiment" else {
        "outcome": "win", "winner": "a", "reason": "Only A submitted a valid fix.",
    }
    with database.transaction(write=True) as db:
        db.execute("INSERT OR IGNORE INTO bugs VALUES ('b_tabsplit', 'Split', 'python', ?)", (report,))
        db.execute(
            """INSERT INTO fights (id, bug_id, kind, status, limit_ms, created_at, ended_at, scoring_version, decision)
               VALUES (?, ?, ?, ?, 600000, ?, ?, ?, ?)""",
            (fight_id, "b_tabsplit", kind, status, stamp, stamp,
             None if kind == "experiment" else 1, json.dumps(decision)),
        )
        db.executemany("INSERT INTO corners VALUES (?, ?, ?)", [
            (fight_id, "a", json.dumps({**PUBLISHED, "patch": PATCH, "patch_status": "published", "grade": {"valid": True}})),
            (fight_id, "b", json.dumps({**PUBLISHED, "patch": PATCH, "patch_status": "published", **(corner_b or {})})),
        ])
        database.append_events(db, fight_id, [event("command", {"command": "pytest", "exit_code": 0}, "a", 2)])
        if approve and status == "finished" and kind != "sample":
            assert packages.approve(database, db, fight_id)
    if approve and owner_approval and status == "finished" and kind != "sample":
        approve_export(ExportWorker(database), fight_id)
    return fight_id


def approve_export(exporter, fight_id):
    review = exporter.review_files(fight_id)
    assert exporter.approve(fight_id, review["manifest_sha256"])["approved"]


def worker(database, clock, **kwargs):
    return ExportWorker(database, clock=clock, jitter=lambda *_: 1, **kwargs)


def row(database):
    with database.transaction() as db:
        return dict(db.execute("SELECT * FROM exports").fetchone())


def test_export_package(database, box, clock):
    fight_id = fight(database)
    exporter = worker(database, clock)
    assert exporter.tick()
    assert not exporter.tick()
    assert box.folders == {"fight-" + fight_id: "1"}
    assert [(action, name) for action, name in box.requests if action == "file"] == [
        ("file", name) for name in FILES
    ]
    files = {name: box.files["1-" + name] for name in FILES}
    with database.transaction() as db:
        replay = database.fight(db, fight_id)
        events = database.events(db, fight_id)
    assert files["bug.md"] == replay["bug"]["report"].encode()
    assert files["patch-a.diff"] == PATCH.encode()
    assert files["patch-b.diff"] == PATCH.encode()
    assert json.loads(files["grades.json"]) == {"a": {"valid": True}, "b": None}
    assert json.loads(files["decision.json"]) == replay["decision"]
    assert list(map(json.loads, files["events.jsonl"].splitlines())) == events
    manifest = json.loads(files.pop("manifest.json"))
    assert (manifest["fight_id"], manifest["kind"], manifest["scoring_version"]) == (fight_id, "official", 1)
    assert manifest["description"] == "This was an official fight."
    assert manifest["files"] == {
        name: {"size": len(data), "sha256": sha256(data).hexdigest()} for name, data in files.items()
    }
    record = row(database)
    assert (record["status"], record["files_done"], record["attempts"], record["finished_at"]) == ("done", 7, 1, clock())


@pytest.mark.parametrize("status,retry", [(400, False), (401, False), (403, False), (404, False),
                                         (408, False), (409, False), (429, True), (500, True), (503, True)])
def test_http_retry_classes(database, box, clock, status, retry):
    fight_id = fight(database)
    box.errors.append((status, {"error": "Sensitive remote response"}, {}))
    exporter = worker(database, clock)
    assert exporter.tick()
    record = row(database)
    assert record["status"] == ("queued" if retry else "failed")
    assert record["next_attempt_at"] == (clock() + 60 if retry else None)
    assert "Sensitive" not in record["last_error"]
    assert not exporter.tick()
    if not retry:
        assert exporter.retry(fight_id)["attempts"] == 0
    else:
        clock.now += 60
    assert exporter.tick()
    assert row(database)["status"] == "done"


@pytest.mark.parametrize("kind,delay", [("seconds", 120), ("date", 180), ("extreme", MAX_DELAY), ("bad", 60)])
def test_retry_after(database, box, clock, kind, delay):
    fight(database)
    header = {
        "seconds": "120",
        "date": format_datetime(datetime.fromtimestamp(clock() + 180, UTC), usegmt=True),
        "extreme": "9" * 100,
        "bad": "bad value",
    }[kind]
    box.errors.append((429, {}, {"Retry-After": header}))
    assert worker(database, clock).tick()
    assert row(database)["next_attempt_at"] == clock() + delay


def test_growing_backoff_stops_after_ten_attempts(database, box, clock):
    fight(database)
    exporter = worker(database, clock)
    for attempt in range(1, 11):
        box.errors.append((500, {}, {}))
        assert exporter.tick()
        record = row(database)
        assert record["attempts"] == attempt
        if attempt < 10:
            assert record["next_attempt_at"] == clock() + min(60 * 2 ** (attempt - 1), MAX_DELAY)
            assert not exporter.tick()
            clock.now = record["next_attempt_at"]
    assert row(database)["status"] == "failed"
    assert not exporter.tick()


class Crash(BaseException):
    pass


@pytest.mark.parametrize("crash_after", range(1, 8))
def test_restart_after_saved_file(database, box, clock, monkeypatch, crash_after):
    fight(database)
    original = worker(database, clock)
    update = original._update

    def crash_after_update(row, assignments, *values, **options):
        changed = update(row, assignments, *values, **options)
        if assignments == "files_done = ?" and values == (crash_after,):
            assert changed
            raise Crash
        return changed

    monkeypatch.setattr(original, "_update", crash_after_update)
    with pytest.raises(Crash):
        original.tick()
    assert row(database)["files_done"] == crash_after
    restarted = worker(Database(database.path), clock)
    assert not restarted.tick()
    clock.now += LEASE_SECONDS
    assert restarted.tick()
    assert row(database)["status"] == "done"
    assert Counter(box.requests) == Counter([
        ("POST", "/gateway/2.0/folders"), *(("file", n) for n in FILES), ("PUT", "/gateway/2.0/folders/1"),
    ])


def test_lost_upload_response(database, box, clock):
    fight(database)
    box.drop.add("patch-a.diff")
    assert worker(database, clock).tick()
    record = row(database)
    assert record["status"] == "queued"
    assert record["files_done"] == 1
    assert record["last_error"] == "Box network request failed"
    clock.now = record["next_attempt_at"]
    assert worker(Database(database.path), clock).tick()
    assert row(database)["status"] == "done"
    assert Counter(box.requests)["file", "patch-a.diff"] == 2
    assert Counter(box.requests)["file", "bug.md"] == 1


def test_network_timeout(database, box, clock, monkeypatch):
    fight(database)
    monkeypatch.setattr(export_box, "TIMEOUT", 0.1)
    entered, release = box.block = (Event(), Event())
    box.errors.append(None)
    try:
        assert worker(database, clock).tick()
        assert entered.is_set()
        record = row(database)
        assert record["status"] == "queued"
        assert record["next_attempt_at"] == clock() + 60
        assert record["last_error"] == "Box network request failed"
    finally:
        release.set()


@pytest.mark.parametrize("copy,fields,success", [
    (b"Fix the split.\n", ("sha1", "size"), True),
    (b"Fix the split.\n", ("size",), True),
    (b"Fix the split.\n", (), True),
    (b"Bad the split.\n", ("sha1", "size"), False),
    (b"Bad the split.\n", ("size",), False),
])
def test_name_conflicts(database, box, clock, copy, fields, success):
    fight_id = fight(database)
    box.folders["uploading-fight-" + fight_id] = "1"
    box.files["1-bug.md"] = copy
    box.conflict_fields = fields
    assert worker(database, clock).tick()
    assert box.folders == {("" if success else "uploading-") + "fight-" + fight_id: "1"}
    assert box.files["1-bug.md"] == copy
    record = row(database)
    assert record["status"] == ("done" if success else "failed")
    if not success:
        assert "Box file conflict for bug.md" in record["last_error"]


def test_final_name_already_taken(database, box, clock):
    box.folders["fight-" + fight(database)] = "7"
    assert worker(database, clock).tick()
    assert (row(database)["status"], row(database)["last_error"]) == (
        "failed", "Another Box folder already has this fight's name")


@pytest.mark.parametrize("fails", [False, True])
def test_an_attempt_that_outlives_its_lease_still_counts(database, box, clock, monkeypatch, fails):
    fight(database)
    exporter = worker(database, clock)
    upload = exporter.box.upload

    def slow_upload(folder_id, name, data, **kwargs):
        upload(folder_id, name, data, **kwargs)
        clock.now += LEASE_SECONDS + 1
        if fails:
            raise export_box.ExportError("Box network request failed", retry=True)

    monkeypatch.setattr(exporter.box, "upload", slow_upload)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert exporter.tick()
        assert row(database)["attempts"] == attempt
    assert not exporter.tick()
    record = row(database)
    assert (record["status"], record["last_error"]) == ("failed", "Box export attempt was interrupted")


def test_retry_leaves_a_running_upload_alone(database, box, clock, monkeypatch):
    fight_id = fight(database)
    exporter = worker(database, clock)
    upload = exporter.box.upload

    def upload_then_retry(folder_id, name, data, **kwargs):
        upload(folder_id, name, data, **kwargs)
        assert exporter.retry(fight_id)["status"] == "uploading"

    monkeypatch.setattr(exporter.box, "upload", upload_then_retry)
    assert exporter.tick()
    assert row(database)["status"] == "done"
    assert all(count == 1 for count in Counter(box.requests).values())


def test_two_workers(database, box, clock):
    fight(database)
    first = worker(database, clock)
    entered, release = box.block = (Event(), Event())
    first.start()
    try:
        assert entered.wait(2)
        second = worker(Database(database.path), clock)
        assert not second.tick()
        assert len(box.requests) == 1
        assert row(database)["status"] == "uploading"
        started = monotonic()
        first.stop()
        assert monotonic() - started < 1
        assert not second.tick()
    finally:
        release.set()
        first.stop()
        first._thread.join(2)
    second.tick()
    assert row(database)["status"] == "done"
    assert all(count == 1 for count in Counter(box.requests).values())


LEAKS = [
    "gh" + "p_" + "abcd" * 8, "abc" + "@" + "example.org", "/home/" + "machine-user", "test_hidden_" + "private_result",
    "test_exact_" + "shares", "C:\\Users\\" + "Jane", json.dumps(json.dumps({"refresh_" + "token": "made-up"})),
]


@pytest.mark.parametrize("leak", LEAKS)
@pytest.mark.parametrize("place", ["report", "patch", "reason", "event"])
def test_a_leak_is_never_approved(database, box, clock, leak, place):
    changed = PATCH.replace("+return 1", "+return 1  # " + leak)
    fight_id = fight(database, approve=False, **({"report": leak} if place == "report" else {}),
                     **({"corner_b": {"patch": changed}} if place == "patch" else {}))
    with database.transaction(write=True) as db:
        if place == "reason":
            db.execute("UPDATE fights SET decision = ?", (json.dumps({"outcome": "draw", "winner": None, "reason": leak}),))
        if place == "event":  # As an older version saved it, with the raw command.
            db.execute("INSERT INTO events VALUES (?, 2, ?)", (fight_id, json.dumps(
                {"type": "foul", "corner": "a", "t_ms": None, "id": 2, "fight_id": fight_id, "text": leak,
                 "data": {"code": "test_deleted", "evidence": leak}})))
        saved = packages.approve(database, db, fight_id)
        contents = b"".join(row[0] for row in db.execute("SELECT contents FROM export_files"))
    assert leak.encode() not in contents
    assert not saved or place == "event" and "test_" not in leak
    assert not worker(database, clock).tick()
    assert box.requests == []
    assert (row(database)["status"], row(database)["attempts"], row(database)["last_error"]) == ("queued", 0, None)


def test_nothing_is_approved_or_exported_without_the_hidden_tests(database, box, clock, monkeypatch):
    """Without even their names nothing can be checked, so only a fight that was approved before can be exported."""
    fight(database, "f_before")
    builtin = packages.benchmark("b_tabsplit")
    monkeypatch.setattr(packages, "benchmark", lambda _: replace(builtin, hidden={}))
    fight_id = fight(database, "f_after", approve=False, day=2)
    with database.transaction(write=True) as db:
        assert not packages.approve(database, db, fight_id)
    exporter = worker(database, clock)
    while exporter.tick():
        pass
    assert {item["fight_id"]: item["status"] for item in exporter.list_exports()["exports"]} == {
        "f_before": "done", "f_after": "queued"}
    assert list(box.folders) == ["fight-f_before"]
    assert exporter.retry(fight_id)["status"] == "queued"  # Asking again does not help here.
    assert not exporter.tick() and exporter.list_exports()["exports"][0]["files_total"] == 0
    monkeypatch.undo()


def test_retry_saves_files_for_an_older_fight_where_the_hidden_tests_are(database, box, clock):
    fight_id = fight(database, approve=False)
    exporter = worker(database, clock)
    assert not exporter.tick() and row(database)["status"] == "queued"
    assert exporter.retry(fight_id)["files_total"] == 7
    assert not exporter.tick()
    approve_export(exporter, fight_id)
    assert exporter.tick() and row(database)["status"] == "done"


def test_a_withheld_patch_is_left_out(database, box, clock):
    fight(database, corner_b={"patch": "private", "patch_status": "withheld"})
    with database.transaction() as db:
        files = packages.approved(db, "f_one")
    assert "patch-b.diff" not in files and len(files) == 6
    assert json.loads(files["manifest.json"])["patches"] == {"a": "published", "b": "withheld"}


def test_changed_files_are_refused(database, box, clock):
    fight(database)
    with database.transaction(write=True) as db:
        for statement in ("UPDATE export_files SET contents = x'00'", "DELETE FROM export_files",
                          "INSERT OR REPLACE INTO export_files SELECT fight_id, position, name, sha256, x'00' FROM export_files LIMIT 1"):
            with pytest.raises(Exception, match="never changed"):
                db.execute(statement)
        db.execute("DROP TRIGGER export_files_no_update")
        db.execute("UPDATE export_files SET contents = x'00' WHERE name = 'bug.md'")
    assert worker(database, clock).tick()
    assert box.requests == [] and row(database)["last_error"] == "This fight has no approved files"


def test_a_file_outside_the_list_is_refused(database, box, clock):
    fight(database, corner_b={"patch": None, "patch_status": "none"})
    with database.transaction(write=True) as db:
        db.execute("INSERT INTO export_files VALUES ('f_one', 9, 'patch-b.diff', ?, ?)", (sha256(b"x").hexdigest(), b"x"))
    assert worker(database, clock).tick()
    assert box.requests == [] and row(database)["last_error"] == "The files are not the ones on the approved list"


@pytest.mark.parametrize("after", [0, 1, 4])
def test_a_hold_stops_pending_and_running_exports_until_the_owner_lifts_it(database, box, clock, monkeypatch, after):
    first = fight(database, "f_first")
    fight(database, "f_second", day=2)
    unsafe = fight(database, "f_unsafe", status="no_contest", day=3)

    def hold():
        with database.transaction(write=True) as db:
            database.hold_exports(db, unsafe)
            database.hold_exports(db, unsafe)

    exporter = worker(database, clock)
    upload, sent = exporter.box.upload, []

    def upload_then_hold(folder_id, name, data, **kwargs):
        upload(folder_id, name, data, **kwargs)
        sent.append(name)
        if len(sent) == after:
            hold()

    monkeypatch.setattr(exporter.box, "upload", upload_then_hold)
    if not after:
        hold()
    exporter.tick()
    assert not exporter.tick()
    assert len(sent) == after and all(not name.startswith("fight-") for name in box.folders)
    listing = exporter.list_exports()
    assert listing["held_by"] == [unsafe]
    assert {item["fight_id"]: (item["status"], item["attempts"]) for item in listing["exports"]} == {
        "f_first": ("queued", 0), "f_second": ("queued", 0)}
    assert exporter.retry(first)["status"] == "queued" and not exporter.tick()
    assert exporter.lift_hold(unsafe)["held_by"] == []
    with pytest.raises(Problem, match="does not hold"):
        exporter.lift_hold(unsafe)
    assert exporter.tick() and exporter.tick() and not exporter.tick()
    assert len(sent) == 14 and set(box.folders) == {"fight-f_first", "fight-f_second"}


def test_redirect_refused(database, box, clock):
    fight(database)
    box.errors.append((307, {}, {"Location": "/redirect-target"}))
    assert worker(database, clock).tick()
    assert box.requests == [("POST", "/gateway/2.0/folders")]
    record = row(database)
    assert (record["status"], record["last_error"]) == ("failed", "Box returned HTTP 307")


def test_hold_prevents_file_conflict_lookup(database, box, clock, monkeypatch):
    fight_id = fight(database)
    unsafe = fight(database, "f_unsafe", status="no_contest")
    box.folders["uploading-fight-" + fight_id] = "1"
    box.files["1-bug.md"] = b"Fix the split.\n"
    box.conflict_fields = ()
    exporter = worker(database, clock)
    original = exporter.box.request

    def request_then_hold(address, method, path, *args, **kwargs):
        status, data = original(address, method, path, *args, **kwargs)
        if path == "/api/2.0/files/content" and status == 409:
            with database.transaction(write=True) as db:
                database.hold_exports(db, unsafe)
        return status, data

    monkeypatch.setattr(exporter.box, "request", request_then_hold)
    assert exporter.tick()
    assert box.requests == [("POST", "/gateway/2.0/folders"), ("file", "bug.md")]
    assert (row(database)["status"], row(database)["attempts"]) == ("queued", 0)


@pytest.mark.parametrize("address", [
    "https://sprite.internal/v1/gateway/box/c", "http://sprite.internal/v1/gateway/github/c",
    "http://sprite.internal/v1/gateway/box/", "http://sprite.internal:9000/v1/gateway/box/c",
    "http://sprite.internal/v1/gateway/box/c/../github", "http://sprite.internal/v1/gateway/box/c%2f..",
    "http://box.example.com/v1/gateway/box/c", "http://127.0.0.1@box.example.com/",
    "http://127.0.0.1:65536", "http://127.0.0.1/?redirect=yes", "http://0.0.0.0",
])
@pytest.mark.parametrize("variable", ["TD_BOX_GATEWAY", "TD_BOX_UPLOAD_GATEWAY"])
def test_invalid_gateway_refused(database, monkeypatch, clock, address, variable):
    monkeypatch.setenv("TD_BOX_GATEWAY", "http://sprite.internal/v1/gateway/box/connection-id")
    monkeypatch.setenv(variable, address)
    with pytest.raises(ValueError, match="Invalid Box gateway address"):
        worker(database, clock)


def test_offline_discovery_restart_and_owner_routes(database, clock, contract):
    fight(database, "f_sample", kind="sample")
    fight(database, "f_cancelled", status="no_contest")
    fight(database, "f_pending", status="pending")
    official = fight(database, "f_official", owner_approval=False)
    experiment = fight(database, "f_experiment", kind="experiment", day=2)
    with database.transaction() as db:
        first_package = packages.approved(db, experiment)
    manifest = json.loads(first_package["manifest.json"])
    assert manifest["description"] == "This was an unscored setup test."
    assert manifest["kind"] == "experiment"
    assert manifest["scoring_version"] is None
    assert not worker(database, clock).tick()
    app = FastAPI()

    @app.exception_handler(Problem)
    async def problem(_request, error):
        return JSONResponse({"error": {"code": error.code, "message": str(error)}}, status_code=error.status)

    exporter = register_exports(app, Database(database.path))
    assert not exporter.tick()
    with TestClient(app) as client:
        url = "/api/owner/exports"
        listing = client.get(url)
        assert listing.status_code == 200
        records = contract("ExportList", listing.json())
        assert not records["connected"]
        assert [record["fight_id"] for record in records["exports"]] == [experiment, official]
        assert records["exports"][0]["approved"] and not records["exports"][1]["approved"]
        response = client.get(f"{url}/{official}/files")
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        review = contract("ExportFiles", response.json())
        assert review["fight_id"] == official and not review["approved"]
        with database.transaction() as db:
            files = packages.approved(db, official)
        assert review["files"] == [{"name": name, "size": len(data), "sha256": sha256(data).hexdigest(),
                                    "text": data.decode()} for name, data in files.items()]
        assert review["manifest_sha256"] == sha256(files["manifest.json"]).hexdigest()
        approve = f"{url}/{official}/approve"
        response = client.post(approve, json={"manifest_sha256": "0" * 64})
        assert response.status_code == 409
        assert contract("Error", response.json())["error"]["code"] == "export_manifest_changed"
        for _ in range(2):
            response = client.post(approve, json={"manifest_sha256": review["manifest_sha256"]})
            assert response.status_code == 200
            assert contract("Export", response.json())["approved"]
        assert client.get(f"{url}/{official}/files").json()["approved"]
        assert client.get(f"{url}/f_sample/files").status_code == 404
        assert client.post(f"{url}/f_sample/approve", json={"manifest_sha256": "0" * 64}).status_code == 404
        response = client.post(f"{url}/{official}/retry")
        assert response.status_code == 202
        queued = contract("Export", response.json())
        assert queued["status"] == "queued"
        assert queued["attempts"] == 0
        assert queued["next_attempt_at"].endswith("Z")
        response = client.post(f"{url}/f_sample/retry")
        assert response.status_code == 404
        assert contract("Error", response.json())["error"]["code"] == "not_found"

        with database.transaction(write=True) as db:
            db.execute("UPDATE exports SET status = 'done', files_done = 7 WHERE fight_id = ?", (experiment,))
        response = client.post(f"{url}/{experiment}/retry")
        assert response.status_code == 409
        assert contract("Error", response.json())["error"]["code"] == "export_done"


def test_waiting_export_does_not_block_an_approved_fight(database, box, clock):
    waiting = fight(database, "f_waiting", owner_approval=False)
    ready = fight(database, "f_ready", day=2)
    exporter = worker(database, clock)
    assert exporter.tick() and not exporter.tick()
    assert list(box.folders) == ["fight-" + ready]
    queued = next(item for item in exporter.list_exports()["exports"] if item["fight_id"] == waiting)
    assert (queued["status"], queued["approved"], queued["attempts"], queued["last_error"]) == (
        "queued", False, 0, None)
    approve_export(exporter, waiting)
    assert exporter.tick()
    assert set(box.folders) == {"fight-" + ready, "fight-" + waiting}


@pytest.mark.parametrize("after_claim", [False, True])
def test_manifest_change_blocks_box_requests(database, box, clock, monkeypatch, after_claim):
    fight(database)
    exporter = worker(database, clock)
    original = exporter.box.create_folder

    def change_manifest():
        with database.transaction(write=True) as db:
            db.execute("DROP TRIGGER export_files_no_update")
            db.execute("UPDATE export_files SET contents = x'00' WHERE name = 'manifest.json'")

    def create_then_change(name):
        result = original(name)
        change_manifest()
        return result

    if after_claim:
        monkeypatch.setattr(exporter.box, "create_folder", create_then_change)
    else:
        change_manifest()
    assert exporter.tick() is after_claim
    assert box.requests == ([("POST", "/gateway/2.0/folders")] if after_claim else [])
    assert (row(database)["status"], row(database)["attempts"], row(database)["last_error"]) == ("queued", 0, None)


def test_approval_cannot_be_changed_replaced_or_deleted(database):
    fight(database)
    with database.transaction(write=True) as db:
        for statement in (
            "UPDATE export_approvals SET manifest_sha256 = 'other'",
            "DELETE FROM export_approvals",
            "INSERT OR REPLACE INTO export_approvals SELECT fight_id, 'other', approved_at FROM export_approvals",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="never changed"):
                db.execute(statement)


@pytest.mark.parametrize("failure", [None, "upload", "duplicate", "changed"])
def test_box_check_uses_only_synthetic_files(database, box, tmp_path, failure):
    unrelated = tmp_path / "unrelated.sqlite"
    unrelated.write_bytes(b"unchanged")
    if failure == "upload":
        box.errors.append((403, {}, {}))
    if failure == "duplicate":
        box.rename_conflict_status = 500
    command = [sys.executable, "-m", "thunderdome.box_check", "--time", "2026-12-31T00:00:00Z"]
    shown = subprocess.run(command, capture_output=True, text=True, timeout=15, check=True)
    manifest = json.loads(shown.stdout)["manifest_sha256"] if failure != "changed" else "0" * 64
    assert not box.folders
    done = subprocess.run(
        [*command, "--manifest", manifest, "--gateway", os.environ["TD_BOX_GATEWAY"],
         "--upload-gateway", os.environ["TD_BOX_UPLOAD_GATEWAY"], "--folder", "42"],
        env={**os.environ, "TD_DB": str(unrelated), "TD_BOX_GATEWAY": "ignored"},
        capture_output=True, text=True, timeout=15,
    )
    assert unrelated.read_bytes() == b"unchanged"
    assert done.returncode == int(failure is not None), done.stderr
    results = [json.loads(line) for line in done.stdout.splitlines()]
    assert [item["step"] for item in results] == list(range(1, 8))
    expected = {
        None: [True] * 7,
        "upload": [True, False, False, False, False, True, False],
        "changed": [True, False, False, False, False, False, False],  # Not the files the owner approved.
        "duplicate": [True, True, True, True, False, True, True],
    }
    assert [item["ok"] for item in results] == expected[failure]
    name = results[1]["folder"]
    assert name.startswith("fight-f_box-check-")
    if failure == "changed":
        assert not box.folders and not box.files
    elif failure != "upload":
        assert len(box.folders) == 2 and len(box.files) == 14
        assert results[4]["staging_folder_may_remain"] == "uploading-" + name
        assert b"Synthetic Box check" in box.files[box.folders[name] + "-bug.md"]
    if failure == "duplicate":
        assert results[4]["error"] == "Box returned HTTP 500"
    if failure is None:
        assert "already has this fight's name" in results[4]["reason"]
