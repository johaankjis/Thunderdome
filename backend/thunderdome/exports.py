import logging
import os
import random
import sqlite3
import time
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from uuid import uuid4

from fastapi import APIRouter

from . import packages
from .export_box import BoxClient, ExportError, retry_delay
from .storage import Problem, now as time_now

LOG = logging.getLogger(__name__)
MAX_ATTEMPTS = 10
MAX_DELAY = 6 * 60 * 60
LEASE_SECONDS = 60
HELD = "EXISTS (SELECT 1 FROM export_holds WHERE lifted_at IS NULL)"
SHOWN = ", ".join(f"exports.{key}" for key in (
    "fight_id", "status", "attempts", "next_attempt_at", "last_error", "files_done", "finished_at",
)) + ", (SELECT COUNT(*) FROM export_files WHERE fight_id = exports.fight_id) AS files_total"


def iso_time(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def public_row(row):
    data = dict(row)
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
                f"""UPDATE exports SET status = 'uploading', attempts = attempts + 1,
                       next_attempt_at = NULL, lease_token = ?, lease_until = ?
                   WHERE NOT {HELD} AND fight_id = (
                       SELECT fight_id FROM exports WHERE status = 'queued'
                           AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                           AND (lease_until IS NULL OR lease_until <= ?)
                       ORDER BY COALESCE(next_attempt_at, 0), rowid LIMIT 1
                   ) RETURNING *""",
                (uuid4().hex, now + LEASE_SECONDS, now, now),
            ).fetchone()

    def _update(self, row, assignments, *values, unless_held=False):
        condition = f"AND NOT {HELD}" if unless_held else ""
        with self.database.transaction(write=True) as db:
            return db.execute(
                f"""UPDATE exports SET {assignments}
                    WHERE fight_id = ? AND lease_token = ? AND status = 'uploading' AND lease_until > ? {condition}""",
                (*values, row["fight_id"], row["lease_token"], self.clock()),
            ).rowcount == 1

    def _renew(self, row):
        """Ask before every request to Box. The answer is no while exports are on hold."""
        return not self._stop.is_set() and self._update(
            row, "lease_until = ?", self.clock() + LEASE_SECONDS, unless_held=True)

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
        """Give back an attempt that a shutdown or a hold cut short. One that outlived its lease still counts."""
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
            try:
                files = packages.approved(db, fight_id)
            except packages.NotApproved as exc:
                raise ExportError(str(exc)) from exc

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
        with self.database.transaction() as db:
            rows = db.execute(
                f"""SELECT {SHOWN}
                    FROM exports JOIN fights ON fights.id = exports.fight_id
                    ORDER BY COALESCE(fights.ended_at, fights.created_at) DESC, exports.rowid DESC"""
            )
            exports = [public_row(row) for row in rows]
            held = db.execute("SELECT fight_id FROM export_holds WHERE lifted_at IS NULL ORDER BY since, rowid").fetchall()
        return {"connected": self.box is not None, "held_by": [row["fight_id"] for row in held], "exports": exports}

    def lift_hold(self, fight_id):
        """The owner has checked this fight, so exports may go on."""
        with self.database.transaction(write=True) as db:
            if self.database.require_fight(db, fight_id)["stage"] is not None:
                raise Problem(409, "fight_active", "Wait until this fight has ended")
            if not db.execute("UPDATE export_holds SET lifted_at = ? WHERE fight_id = ? AND lifted_at IS NULL",
                              (time_now(), fight_id)).rowcount:
                raise Problem(404, "not_found", "This fight does not hold up any export")
        return self.list_exports()

    def retry(self, fight_id):
        with self.database.transaction(write=True) as db:
            self._discover(db)
            if (db.execute("SELECT 1 FROM exports WHERE fight_id = ? AND status = 'failed'", (fight_id,)).fetchone()
                    and not db.execute("SELECT 1 FROM export_files WHERE fight_id = ?", (fight_id,)).fetchone()):
                packages.approve(self.database, db, fight_id)  # A fight from before approvals existed.
            # Leave an upload that is still running alone, so it keeps its lease and progress.
            db.execute(
                """UPDATE exports SET status = 'queued', attempts = 0, last_error = NULL,
                       next_attempt_at = ?, finished_at = NULL
                    WHERE fight_id = ? AND status NOT IN ('done', 'uploading')""",
                (self.clock(), fight_id),
            )
            row = db.execute(
                f"SELECT {SHOWN} FROM exports WHERE fight_id = ?", (fight_id,)).fetchone()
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
    router.add_api_route("/{fight_id}/lift-hold", worker.lift_hold, methods=["POST"])
    app.include_router(router)
    return worker
