import json
import logging
import os
import random
import re
import sqlite3
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import uuid4

from fastapi import APIRouter

from .export_box import BoxClient, ExportError, json_bytes, retry_delay
from .grades import inventory
from .redaction import redact, redact_patch
from .storage import Problem

LOG = logging.getLogger(__name__)
MAX_ATTEMPTS = 10
MAX_DELAY = 6 * 60 * 60
LEASE_SECONDS = 60
FILES_TOTAL = 7
HIDDEN_DIRECTORY = Path(__file__).resolve().parents[2] / "scripts/experiments/0b3/hidden"
HIDDEN_PATH = re.compile(r"(?i)(?:\btest_hidden_\w+|\bhidden[/\\]test_[\w.]+)")
EXPORT_COLUMNS = ("fight_id", "status", "attempts", "next_attempt_at", "last_error", "files_done", "finished_at")


def text_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from text_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from text_values(item)


def check_files(files):
    hidden = inventory(HIDDEN_DIRECTORY)
    names = set(hidden) | {module for module, _ in hidden.values()}
    private = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b") if names else None
    for name, contents in files.items():
        text = contents.decode()
        if name.endswith(".diff"):
            values, clean = (text,), redact_patch
        elif name.endswith((".json", ".jsonl")):
            values = (value for line in text.split("\n") if line for value in text_values(json.loads(line)))
            clean = redact
        else:
            values, clean = (text,), redact
        if any(clean(value) != value or HIDDEN_PATH.search(value) or (private and private.search(value))
               for value in values):
            raise ExportError(f"Export leak check failed for {name}")


def package_replay(fight, events):
    corners = fight["corners"]
    files = {
        "bug.md": (fight["bug"]["report"] or "").encode(),
        "patch-a.diff": (corners["a"]["patch"] or "").encode(),
        "patch-b.diff": (corners["b"]["patch"] or "").encode(),
        "grades.json": json_bytes({key: corners[key]["grade"] for key in ("a", "b")}),
        "events.jsonl": b"".join(map(json_bytes, events)),
        "decision.json": json_bytes(fight["decision"]),
    }
    files["manifest.json"] = json_bytes({
        "fight_id": fight["id"],
        "kind": fight["kind"],
        "scoring_version": fight["scoring_version"],
        "description": ("This was an official fight." if fight["kind"] == "official"
                        else "This was an unscored setup test."),
        "files": {
            name: {"size": len(contents), "sha256": sha256(contents).hexdigest()}
            for name, contents in files.items()
        },
    })
    check_files(files)
    return files


def iso_time(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def public_row(row):
    data = dict(row)
    data["files_total"] = FILES_TOTAL
    for key in ("next_attempt_at", "finished_at"):
        data[key] = iso_time(data[key])
    return data


class ExportWorker:
    def __init__(self, database, *, clock=time.time, sleep=None, jitter=random.uniform, poll_interval=1):
        self.database = database
        self.clock = clock
        self.jitter = jitter
        self.poll_interval = poll_interval
        self._stop = Event()
        self._lifecycle = Lock()
        self._thread = None
        self.sleep = sleep or self._stop.wait
        gateway = os.environ.get("TD_BOX_GATEWAY")
        upload = os.environ.get("TD_BOX_UPLOAD_GATEWAY")
        if upload and not gateway:
            raise ValueError("TD_BOX_UPLOAD_GATEWAY requires TD_BOX_GATEWAY")
        self.box = BoxClient(gateway, upload, os.environ.get("TD_BOX_FOLDER_ID", "0")) if gateway else None

    def start(self):
        with self._lifecycle:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._run, name="box-export", daemon=True)
            self._thread.start()

    def stop(self):
        with self._lifecycle:
            self._stop.set()
            if self._thread:
                self._thread.join(timeout=0.25)

    def _run(self):
        while not self._stop.is_set():
            try:
                if self.tick():
                    continue
            except sqlite3.Error:
                LOG.warning("Box export queue database operation failed")
            self.sleep(self.poll_interval)

    def _discover(self, db):
        db.execute(
            """INSERT INTO exports (fight_id)
               SELECT id FROM fights WHERE kind IN ('official', 'experiment') AND status = 'finished'
               ON CONFLICT(fight_id) DO NOTHING"""
        )
        db.execute(
            """UPDATE exports SET
                   status = CASE WHEN attempts >= ? THEN 'failed' ELSE 'queued' END,
                   last_error = 'Box export attempt was interrupted',
                   next_attempt_at = NULL, lease_token = NULL, lease_until = NULL
               WHERE status = 'uploading' AND lease_until <= ?""",
            (MAX_ATTEMPTS, self.clock()),
        )

    def _claim(self):
        with self.database.transaction(write=True) as db:
            self._discover(db)
            if self.box is None or self._stop.is_set():
                return None
            now = self.clock()
            return db.execute(
                """UPDATE exports SET status = 'uploading', attempts = attempts + 1,
                       next_attempt_at = NULL, lease_token = ?, lease_until = ?
                   WHERE fight_id = (
                       SELECT fight_id FROM exports WHERE status = 'queued'
                           AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                           AND (lease_until IS NULL OR lease_until <= ?)
                       ORDER BY COALESCE(next_attempt_at, 0), rowid LIMIT 1
                   ) RETURNING *""",
                (uuid4().hex, now + LEASE_SECONDS, now, now),
            ).fetchone()

    def _update(self, row, assignments, *values):
        with self.database.transaction(write=True) as db:
            return db.execute(
                f"""UPDATE exports SET {assignments}
                    WHERE fight_id = ? AND lease_token = ? AND status = 'uploading' AND lease_until > ?""",
                (*values, row["fight_id"], row["lease_token"], self.clock()),
            ).rowcount == 1

    def _renew(self, row):
        return not self._stop.is_set() and self._update(row, "lease_until = ?", self.clock() + LEASE_SECONDS)

    def _finish(self, row, error=None):
        now = self.clock()
        if error is None:
            status, due, message, finished = "done", None, None, now
        else:
            status, due, message, finished = "failed", None, str(error), None
            if error.retry and row["attempts"] < MAX_ATTEMPTS:
                delay = 60 * 2 ** (row["attempts"] - 1) * self.jitter(0.9, 1.1)
                due = now + min(MAX_DELAY, max(delay, retry_delay(error.retry_after, now)))
                status = "queued"
        self._update(row, """status = ?, next_attempt_at = ?, last_error = ?, finished_at = ?,
                             lease_token = NULL, lease_until = NULL""", status, due, message, finished)

    def _release(self, row):
        """Give back an attempt that a shutdown cut short. One that outlived its lease still counts."""
        with self.database.transaction(write=True) as db:
            db.execute(
                """UPDATE exports SET status = 'queued',
                       attempts = attempts - 1, lease_token = NULL, lease_until = NULL
                   WHERE fight_id = ? AND lease_token = ? AND status = 'uploading' AND lease_until > ?""",
                (row["fight_id"], row["lease_token"], self.clock()),
            )

    def tick(self):
        """Discover eligible fights and process at most one export."""
        row = self._claim()
        if row is None:
            return False
        try:
            self._upload(row)
        except ExportError as exc:
            self._finish(row, exc)
        # A process that dies before this point leaves the lease for a later worker to recover.
        self._release(row)
        return True

    def _upload(self, row):
        fight_id = row["fight_id"]
        with self.database.transaction() as db:
            fight = self.database.fight(db, fight_id)
            events = self.database.events(db, fight_id)
        try:
            files = package_replay(fight, events)
        except (UnicodeError, ValueError, TypeError, KeyError, OSError) as exc:
            raise ExportError("Could not package the public fight record") from exc

        folder_id = row["folder_id"]
        if folder_id is None:
            if not self._renew(row):
                return
            # The folder gets its final name only once every file is in it.
            folder_id = self.box.create_folder(f"uploading-fight-{fight_id}")
            if not self._update(row, "folder_id = ?", folder_id):
                return
        for count, (name, contents) in enumerate(files.items(), 1):
            if count <= row["files_done"]:
                continue
            if not self._renew(row):
                return
            self.box.upload(folder_id, name, contents)
            if not self._update(row, "files_done = ?", count):
                return
        if self._renew(row):
            self.box.rename_folder(folder_id, f"fight-{fight_id}")
            self._finish(row)

    def list_exports(self):
        columns = ", ".join(f"exports.{key}" for key in EXPORT_COLUMNS)
        with self.database.transaction() as db:
            rows = db.execute(
                f"""SELECT {columns} FROM exports JOIN fights ON fights.id = exports.fight_id
                    ORDER BY COALESCE(fights.ended_at, fights.created_at) DESC, exports.rowid DESC"""
            )
            return {"connected": self.box is not None, "exports": [public_row(row) for row in rows]}

    def retry(self, fight_id):
        with self.database.transaction(write=True) as db:
            self._discover(db)
            # Leave an upload that is still running alone, so it keeps its lease and progress.
            row = db.execute(
                f"""UPDATE exports SET status = 'queued', attempts = 0, last_error = NULL,
                       next_attempt_at = ?, finished_at = NULL
                    WHERE fight_id = ? AND status NOT IN ('done', 'uploading')
                    RETURNING {", ".join(EXPORT_COLUMNS)}""",
                (self.clock(), fight_id),
            ).fetchone()
            row = row or db.execute(
                f"SELECT {', '.join(EXPORT_COLUMNS)} FROM exports WHERE fight_id = ?", (fight_id,)).fetchone()
            if row and row["status"] != "done":
                return public_row(row)
            if row:
                raise Problem(409, "export_done", "This export has already finished")
            raise Problem(404, "not_found", "No export for that fight")


def register_exports(app, database):
    # The app's owner middleware must protect both routes. Register before the frontend catch-all.
    worker = ExportWorker(database)
    router = APIRouter(prefix="/api/owner/exports")
    router.add_api_route("", worker.list_exports, methods=["GET"])
    router.add_api_route("/{fight_id}/retry", worker.retry, methods=["POST"], status_code=202)
    app.include_router(router)
    return worker
