"""Check a Box gateway with a synthetic fight in a temporary database.

Without --gateway it only shows the synthetic files and their manifest's SHA-256, for the owner to approve.
"""
import argparse
import json
import socket
import sqlite3
from datetime import UTC, datetime
from hashlib import sha1
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from . import packages
from .export_box import BoxClient, ExportError
from .exports import ExportWorker
from .storage import Database, Problem, start_event

PATCH = "diff --git a/demo.py b/demo.py\n--- a/demo.py\n+++ b/demo.py\n@@ -1 +1 @@\n-total = 1\n+total = 2\n"


class CheckFailed(Exception):
    pass


def require(condition, message):
    if not condition:
        raise CheckFailed(message)


class CountingBox(BoxClient):
    requests = 0

    def request(self, *args, **kwargs):
        self.requests += 1
        return super().request(*args, **kwargs)


def synthetic_database(path, fight_id, timestamp):
    # The bug ID only says which hidden test names the files are checked against.
    database = Database(path)
    database.initialize()
    decision = {"outcome": "unscored", "winner": None, "reason_code": "experiment", "reason": "Synthetic Box check."}
    with database.transaction(write=True) as db:
        db.execute("INSERT INTO bugs VALUES ('b_tabsplit', 'Synthetic Box check', 'python', ?)",
                   ("Synthetic Box check. This made-up report checks file delivery.\n",))
        db.execute(
            """INSERT INTO fights (id, bug_id, kind, status, limit_ms, created_at, ended_at, decision)
               VALUES (?, 'b_tabsplit', 'experiment', 'finished', 1000, ?, ?, ?)""",
            (fight_id, timestamp, timestamp, json.dumps(decision)),
        )
        db.executemany("INSERT INTO corners VALUES (?, ?, ?)", [
            (fight_id, corner, json.dumps({"patch": PATCH, "patch_status": "published", "grade": None}))
            for corner in ("a", "b")
        ])
        database.append_events(db, fight_id, [start_event(1000)])
        require(packages.approve(database, db, fight_id), "The synthetic package could not be saved")
    return database


def identity(timestamp):
    return timestamp.strftime("f_box-check-%Y%m%dT%H%M%SZ"), timestamp.isoformat().replace("+00:00", "Z")


def show(folder, timestamp):
    fight_id, stamp = identity(timestamp)
    review = ExportWorker(synthetic_database(folder / "check.sqlite3", fight_id, stamp)).review_files(fight_id)
    print(json.dumps(review, indent=2))
    return 0


def check(folder, box, timestamp, manifest):
    fight_id, stamp = identity(timestamp)
    final_name = f"fight-{fight_id}"
    staging_name = f"uploading-{final_name}"
    path = folder / "check.sqlite3"
    completed = {}
    history = None
    expected = None
    folder_id = None

    def make_worker(path, client):
        return ExportWorker(synthetic_database(path, fight_id, stamp), box=client)

    def record(worker):
        with worker.database.transaction() as db:
            row = db.execute("SELECT * FROM exports WHERE fight_id = ?", (fight_id,)).fetchone()
        require(row is not None, "The export is missing from the queue")
        return dict(row)

    def approve(worker):
        review = worker.review_files(fight_id)
        require(worker.approve(fight_id, manifest)["approved"], "Approval could not be saved")
        return review

    def before_approval():
        nonlocal worker
        worker = make_worker(path, box)
        before = box.requests
        ran = worker.tick()
        row = record(worker)
        require(not ran and box.requests == before and
                (row["status"], row["attempts"], row["last_error"]) == ("queued", 0, None),
                "The export did not wait for approval")

    def export():
        nonlocal history, folder_id, expected
        review = approve(worker)
        expected = sorted((file["name"], file["size"], sha1(file["text"].encode()).hexdigest())
                          for file in review["files"])
        worker.tick()
        history = record(worker)
        require(history["status"] == "done", history["last_error"] or "The export did not finish")
        folder_id = history["folder_id"]
        return {"folder_id": folder_id}

    def verify_files():
        entries = box.list_items(folder_id)
        files = [(item.get("name"), item.get("size"), item.get("sha1")) for item in entries]
        require(all(isinstance(name, str) and type(size) is int and isinstance(digest, str)
                    for name, size, digest in files) and sorted(files) == expected,
                "Box listed different files, sizes or SHA-1 hashes")
        return {"files": len(files)}

    def run_again():
        before = box.requests
        require(not worker.tick() and box.requests == before, "The worker made another Box request")

    def duplicate():
        other = make_worker(folder / "duplicate.sqlite3", box)
        approve(other)
        other.tick()
        row = record(other)
        reason = row["last_error"]
        require(row["status"] == "failed" and reason == "Another Box folder already has this fight's name",
                reason or "Box did not reject the duplicate final folder name")
        items = box.list_items(box.parent_id)
        require([item["id"] for item in items if item.get("name") == final_name] == [folder_id],
                "The original final folder was not the only match")
        verify_files()
        return {"reason": reason}

    def unreachable():
        # Reserve the port without listening so a connection is refused.
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            offline = CountingBox(f"http://127.0.0.1:{port.getsockname()[1]}")
            other = make_worker(folder / "offline.sqlite3", offline)
            approve(other)
            other.tick()
        row = record(other)
        require(row["status"] == "queued" and row["last_error"] == "Box network request failed"
                and (row["next_attempt_at"] or 0) > time(), "The network failure did not schedule a retry")
        return {"reason": row["last_error"], "next_attempt_at": row["next_attempt_at"]}

    def reopen():
        reopened = Database(path)
        reopened.initialize()
        require(record(ExportWorker(reopened, box=box)) == history, "The reopened export history changed")

    worker = None

    def step(number, name, run, after=None):
        result = {"step": number, "check": name, "folder": final_name, "ok": False}
        if number == 5:
            result["staging_folder_may_remain"] = staging_name
        if after is not None and not completed[after]:
            result["error"] = f"Step {after} did not pass"
        else:
            try:
                result.update(run() or {})
                result["ok"] = True
            except (CheckFailed, ExportError, Problem, ValueError, sqlite3.Error, OSError) as error:
                result["error"] = str(error)
        completed[number] = result["ok"]
        print(json.dumps(result), flush=True)

    step(1, "wait for approval", before_approval)
    step(2, "upload approved files", export, after=1)
    step(3, "verify Box files", verify_files, after=2)
    step(4, "run again without requests", run_again, after=2)
    step(5, "reject a duplicate final folder", duplicate, after=2)
    step(6, "retry after a network failure", unreachable)
    step(7, "reopen export history", reopen, after=2)
    return 0 if all(completed.values()) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--time", required=True, type=datetime.fromisoformat,
                        help="when the synthetic fight took place, such as 2026-12-31T00:00:00Z")
    parser.add_argument("--manifest", help="SHA-256 of the manifest the owner approved")
    parser.add_argument("--gateway")
    parser.add_argument("--upload-gateway")
    parser.add_argument("--folder", default="0")
    args = parser.parse_args(argv)
    if args.time.tzinfo is None or args.time.microsecond:
        parser.error("--time needs a time zone and whole seconds")
    timestamp = args.time.astimezone(UTC)
    if bool(args.gateway) != bool(args.manifest):
        parser.error("--gateway and --manifest go together")
    with TemporaryDirectory(prefix="thunderdome-box-check-") as folder:
        if not args.gateway:
            return show(Path(folder), timestamp)
        try:
            box = CountingBox(args.gateway, args.upload_gateway, args.folder)
        except ValueError as error:
            parser.error(str(error))
        return check(Path(folder), box, timestamp, args.manifest)


if __name__ == "__main__":
    raise SystemExit(main())
