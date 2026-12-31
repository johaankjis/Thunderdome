import json
import os
import secrets
import sqlite3
import stat
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from hashlib import file_digest, sha256
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .grades import report_counts
from .live import LOG, LiveController, LiveTiming, Run
from .live_events import LiveEvents, LogProblem
from .live_results import STANDINS
from .log_events import integer, object_value
from .materials import BUILTIN, benchmark, digest, recording_benchmark
from .publication import MAX_ARTIFACT, MAX_LOG, OVERLAP, has_credential
from .runners import CANDIDATE_FAILURES, read_json, timestamp
from .storage import Problem, start_event

MAX_CHUNK = 256 * 1024
STAGES = ("preparing", "fighting", "grading")
EVENT_FILES = {f"events-{key}.jsonl" for key in "ab"}
FILES = EVENT_FILES | {"meta.json", "result.json"} | {
    pattern.format(key) for key in "ab" for pattern in (
        "start-{}.json", "time-{}.json", "models-{}.json", "version-{}.txt", "patch-{}.diff", "grade-{}.json")
}
WORKER_MODES = {"worker-standin": "standin", "worker-real": "real"}
NO_STORE = {"Cache-Control": "no-store"}
OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class WorkerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Claim(WorkerInput):
    claim_key: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    accept: list[Literal["standin", "real"]] = Field(min_length=1, max_length=2)
    real_fight_id: str | None = Field(pattern=r"^f_[A-Za-z0-9_-]{1,64}$")


class Heartbeat(WorkerInput):
    stage: Literal["preparing", "fighting", "grading"] | None
    unsafe: bool


class FileReport(WorkerInput):
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Finish(WorkerInput):
    exit_code: int | None
    cleaned: bool
    unsafe: bool
    files: dict[str, FileReport]


@dataclass(frozen=True)
class WorkerTiming(LiveTiming):
    lease: int = 60
    approval: float = 600
    silence: float = 600
    disconnect_grace: float = 300
    stop_grace: float = 300  # The worker hears of it later and gives its controller 180 seconds of its own.
    connected: float = 30


@dataclass
class RemoteRun(Run):
    job_id: str = ""
    report: dict | None = None
    resuming: bool = False


def date(at):
    return timestamp(int(at * 1000)) if at is not None else None


def claim_digest(key):
    return sha256(key.encode()).hexdigest()


def wrong_offset(size):
    return Problem(409, "wrong_offset", "The file is at a different offset", size=size)


def files_differ():
    return Problem(409, "files_differ", "The files differ from the report")


def open_file(directory, name, flags=os.O_RDONLY):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("The evidence is not a regular file")
    return fd


def save_marker(directory, name, contents):
    temporary = f".{name}-{uuid4().hex}"
    with os.fdopen(open_file(directory, temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL), "wb") as target:
        try:
            target.write(contents)
            target.flush()
            os.fsync(target.fileno())
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=directory)


class RemoteController(LiveController):
    def __init__(self, database, mode, *, timing=None):
        super().__init__(database, mode, directory=database.path.parent / "runs", timing=timing or WorkerTiming())

    @staticmethod
    def process_identity():
        return None, None

    @staticmethod
    def clock():
        return time.time()

    @contextmanager
    def folder(self, fight_id):
        root = os.open(self.directory, OPEN_DIRECTORY)
        try:
            fd = os.open(fight_id[2:], OPEN_DIRECTORY, dir_fd=root)
            try:
                yield fd
            finally:
                os.close(fd)
        finally:
            os.close(root)

    def recover(self, db):
        job = self.maintain(db)
        if job is not None:
            self.run = self.make_run(job, resuming=job["state"] != "queued")
        elif row := self.database.active(db):
            self.end(db, row["id"], "referee_restarted")
        return False

    def approved_benchmark(self, spec):
        bug = benchmark(spec["bug_id"])
        if bug.sha256 != spec["materials_sha256"] or spec["bug_id"] not in self.benchmarks:
            raise ValueError("Benchmark changed")
        return bug

    def make_run(self, job, *, resuming=False):
        spec = json.loads(job["spec"])
        try:
            bug = self.approved_benchmark(spec)
            events = LiveEvents(self.directory / job["fight_id"][2:], spec["mode"], spec["limit_ms"], bug)
        except (OSError, ValueError, RuntimeError):
            events = None
        return RemoteRun(
            job["fight_id"], None, events,
            float("inf"), job_id=job["job_id"], resuming=resuming,
        )

    def supports_other_standins(self):
        return True

    def validate_options(self, row):
        scripts = json.loads(row["standin"]) if row["standin"] else {}
        if row["bug_id"] != BUILTIN and set(scripts.values()) - {"good", "wrong"}:
            raise Problem(409, "wrong_mode", "This benchmark only supports good and wrong stand-ins")
        if row["limit_ms"] % 1000 or "setup_failure" in scripts.values():
            raise Problem(409, "wrong_mode", "This fight does not fit the worker mode")

    def launch(self, fight_id):
        with self.database.transaction(write=True) as db:
            self.maintain(db)
        with self.database.transaction(write=True) as db:
            row = self.validate_start(db, fight_id)
            self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
            root = os.open(self.directory, OPEN_DIRECTORY)
            try:
                with suppress(FileExistsError):
                    os.mkdir(fight_id[2:], mode=0o700, dir_fd=root)
                os.fsync(root)
            finally:
                os.close(root)
            with self.folder(fight_id) as folder:
                if os.listdir(folder):
                    raise Problem(409, "setup_failed", "The run folder already contains files")
                os.fsync(folder)
            approved = self.clock()
            job_id = "j_" + uuid4().hex
            scripts = json.loads(row["standin"]) if row["standin"] else {"a": "good", "b": "wrong"}
            spec = {
                "version": 1, "job_id": job_id, "fight_id": fight_id, "mode": self.mode,
                "limit_ms": row["limit_ms"], "standin": scripts if self.mode == "standin" else None,
                "bug_id": row["bug_id"], "materials_sha256": self.benchmarks[row["bug_id"]].sha256,
            }
            db.execute("UPDATE fights SET stage = 'preparing' WHERE id = ?", (fight_id,))
            db.execute(
                """INSERT INTO jobs (job_id, fight_id, spec, spec_sha256, approved_at, expires_at, state)
                   VALUES (?, ?, ?, ?, ?, ?, 'queued')""",
                (job_id, fight_id, json.dumps(spec), digest(spec), approved, approved + self.timing.approval),
            )
            response = self.database.fight(db, fight_id)
        self.wake.set()
        return response

    def cancel(self, fight_id):
        with self.lock, self.database.transaction(write=True) as db:
            row = self.database.require_fight(db, fight_id)
            if row["stage"] is None:
                raise Problem(409, "not_active", "This fight is not active")
            job = self.database.open_job(db)
            if row["stage"] != "stopping":
                self.request_stop(db, fight_id, "cancelled", self.clock())
            response = self.database.fight(db, fight_id)
            if job["state"] == "queued":
                self.end(db, fight_id, "cancelled")
                self.database.close_job(db, job["job_id"])
        self.wake.set()
        return response

    def options(self):
        with self.lock:
            options = super().options()
            with self.database.transaction() as db:
                job = self.database.open_job(db)
                seen = db.execute("SELECT last_seen_at FROM worker_presence WHERE id = 1").fetchone()
            seen = seen[0] if seen else None
            options["standin_scripts"] = [script for script in STANDINS
                                          if self.mode == "standin" and script != "setup_failure"]
            options["worker"] = {
                "connected": seen is not None and self.clock() - seen < self.timing.connected,
                "last_seen_at": date(seen),
                "job": {key: date(job[key]) if key.endswith("_at") else job[key] for key in (
                    "job_id", "fight_id", "state", "approved_at", "expires_at", "claimed_at")} if job else None,
            }
            return options

    @staticmethod
    def request_stop(db, fight_id, code, at):
        db.execute(
            """UPDATE fights SET stage = 'stopping', stop_code = ?, stopped_at = ?
               WHERE id = ?""", (code, at, fight_id),
        )

    def unsafe(self, db, fight_id):
        self.database.hold_exports(db, fight_id)
        row = self.database.require_fight(db, fight_id)
        if row["stop_code"] not in ("unsafe_output", "timed_out"):  # A timeout stays one. The hold tells the rest.
            self.request_stop(db, fight_id, "unsafe_output", self.clock())

    @staticmethod
    def had_unsafe_output(db, fight_id):
        """The hold remembers it, also when the fight stops for another reason or the hold is lifted."""
        return db.execute("SELECT 1 FROM export_holds WHERE fight_id = ?", (fight_id,)).fetchone() is not None

    def maintain(self, db):
        """Apply wall-clock deadlines even if the supervisor has been asleep."""
        job = self.database.open_job(db)
        if job is None:
            return None
        at, fight_id = self.clock(), job["fight_id"]
        if job["state"] == "queued" and at >= job["expires_at"]:
            db.execute("UPDATE jobs SET state = 'expired' WHERE job_id = ?", (job["job_id"],))
            db.execute("UPDATE fights SET stage = NULL WHERE id = ?", (fight_id,))
            return None
        if job["state"] != "claimed":
            return job
        row = self.database.require_fight(db, fight_id)
        code, since = row["stop_code"], row["stopped_at"]
        timeout = job["claimed_at"] + row["limit_ms"] / 1000 + self.timing.overtime
        silent = job["last_seen_at"] + self.timing.silence
        if code in (None, "cancelled") and at >= timeout and (code or timeout <= silent):
            code, since = "timed_out", timeout
            self.request_stop(db, fight_id, code, since)
        elif code is None and at >= silent:
            code, since = "connection_lost", silent
            self.request_stop(db, fight_id, code, since)
        if code and since is not None:
            grace = self.timing.disconnect_grace if code == "connection_lost" else self.timing.stop_grace
            if at >= since + grace:
                final = code if code == "timed_out" else "cleanup_failed"  # Nobody confirmed that they are clean.
                self.end(db, fight_id, final)
                self.database.close_job(db, job["job_id"])
                return None
        return job

    def update_deadlines(self):
        with self.database.transaction(write=True) as db:
            return self.maintain(db)

    @staticmethod
    def seen(db, at, job_id=None):
        db.execute(
            """INSERT INTO worker_presence VALUES (1, ?)
               ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at""", (at,),
        )
        if job_id is not None:
            db.execute("UPDATE jobs SET last_seen_at = ? WHERE job_id = ?", (at, job_id))

    def claim(self, body):
        if len(set(body.accept)) != len(body.accept):
            raise Problem(422, "validation_error", "Each accepted mode may appear once")
        key = claim_digest(body.claim_key)
        with self.lock, self.database.transaction(write=True) as db:
            current = self.maintain(db)
            at = self.clock()
            self.seen(db, at)
            previous = db.execute("SELECT * FROM jobs WHERE claim_sha256 = ?", (key,)).fetchone()
            if current is None or previous is not None and previous["job_id"] != current["job_id"]:
                return {"job": None}
            spec = json.loads(current["spec"])
            if current["state"] == "queued":
                if spec["mode"] not in body.accept or (
                    spec["mode"] == "real" and body.real_fight_id != spec["fight_id"]
                ):
                    return {"job": None}
                try:
                    self.approved_benchmark(spec)
                except (OSError, ValueError, RuntimeError):
                    self.end(db, current["fight_id"], "setup_failed")
                    self.database.close_job(db, current["job_id"])
                    return {"job": None}
                db.execute(
                    "UPDATE jobs SET state = 'claimed', claim_sha256 = ?, claimed_at = ? WHERE job_id = ?",
                    (key, at, current["job_id"]),
                )
            elif previous is None:
                return {"job": None}
            self.seen(db, at, current["job_id"])
            self.wake.set()
            return {"job": {
                "job_id": current["job_id"], "spec": spec, "spec_sha256": current["spec_sha256"],
                "approved_at": date(current["approved_at"]), "expires_at": date(current["expires_at"]),
                "lease_seconds": self.timing.lease,
            }}

    @staticmethod
    def require_job(db, job_id, key):
        job = db.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if job is None or job["claim_sha256"] is None or not secrets.compare_digest(
            job["claim_sha256"], claim_digest(key),
        ):
            raise Problem(404, "not_found", "No job with that ID")
        return job

    @staticmethod
    def require_active(job):
        if job["state"] not in ("claimed", "reported"):
            raise Problem(410, "job_over", "This job is over")

    def heartbeat(self, job_id, key, body):
        with self.lock:
            self.update_deadlines()
            with self.database.transaction(write=True) as db:
                job = self.require_job(db, job_id, key)
                self.require_active(job)
                fight_id = job["fight_id"]
                if body.unsafe:
                    self.unsafe(db, fight_id)
                row = self.database.require_fight(db, fight_id)
                if body.stage and row["stage"] != "stopping" and job["state"] == "claimed":
                    with self.folder(fight_id) as folder:
                        try:
                            with os.fdopen(open_file(folder, "stage"), "rb") as source:
                                old = source.read(16).decode().strip()
                        except FileNotFoundError:
                            old = None
                        if old is None or STAGES.index(body.stage) > STAGES.index(old):
                            save_marker(folder, "stage", (body.stage + "\n").encode())
                self.seen(db, self.clock(), job_id)
            self.wake.set()
            return {"action": "stop" if row["stage"] == "stopping" else "continue"}

    def upload(self, job_id, key, name, offset, chunk):
        with self.lock:
            self.update_deadlines()
            with self.database.transaction() as db:
                job = self.require_job(db, job_id, key)
                if job["report"] is not None:
                    raise Problem(409, "job_reported", "This job has already been reported")
                self.require_active(job)
                unsafe = self.had_unsafe_output(db, job["fight_id"])
            if name not in FILES:
                raise Problem(404, "not_found", "No file with that name")
            # An empty chunk sends nothing. With it the worker asks whether an earlier chunk arrived.
            if unsafe and (chunk or not offset):
                raise Problem(422, "unsafe_output", "This fight has unsafe output")
            with self.folder(job["fight_id"]) as folder:
                try:
                    size = self.append(folder, name, offset, chunk)
                except OSError:
                    raise files_differ() from None
            with self.database.transaction(write=True) as db:
                if size is None:
                    self.unsafe(db, job["fight_id"])
                self.seen(db, self.clock(), job_id)
            self.wake.set()
            if size is None:
                raise Problem(422, "unsafe_output", "Token-like text appeared in the file")
            return {"size": size}

    @staticmethod
    def append(folder, name, offset, chunk):
        try:
            source = os.fdopen(open_file(folder, name, os.O_RDWR), "r+b", buffering=0)
        except FileNotFoundError:
            source = None
        try:
            size = os.fstat(source.fileno()).st_size if source is not None else 0
            if offset < size:
                source.seek(offset)
                if len(chunk) <= size - offset and source.read(len(chunk)) == chunk:
                    return size
                raise wrong_offset(size)
            if offset != size:
                raise wrong_offset(size)
            if len(chunk) > MAX_CHUNK or size + len(chunk) > (MAX_LOG if name in EVENT_FILES else MAX_ARTIFACT):
                raise Problem(413, "too_large", "The file is too large")
            tail_start = max(0, size - OVERLAP)
            if source is not None:
                source.seek(tail_start)
            if has_credential((source.read(size - tail_start) if source is not None else b"") + chunk):
                return None
            created = source is None
            if created:
                fd = open_file(folder, name, os.O_RDWR | os.O_CREAT | os.O_EXCL)
                source = os.fdopen(fd, "r+b", buffering=0)
            try:
                if source.write(chunk) != len(chunk):
                    raise OSError("Could not write the whole chunk")
                os.fsync(source.fileno())
                if created:
                    os.fsync(folder)
            except OSError:
                if created:
                    os.unlink(name, dir_fd=folder)
                else:
                    os.ftruncate(source.fileno(), size)
                raise
            return size + len(chunk)
        finally:
            if source is not None:
                source.close()

    def match_files(self, fight_id, report):
        try:
            with self.folder(fight_id) as folder:
                if set(report) != FILES.intersection(os.listdir(folder)):
                    return False
                for name, expected in report.items():
                    with os.fdopen(open_file(folder, name), "rb") as source:
                        if (os.fstat(source.fileno()).st_size != expected["size"]
                                or file_digest(source, "sha256").hexdigest() != expected["sha256"]):
                            return False
        except OSError:
            return False
        return True

    def report(self, job_id, key, body):
        report = body.model_dump()
        saved = json.dumps(report, sort_keys=True, separators=(",", ":"))
        with self.lock:
            self.update_deadlines()
            with self.database.transaction(write=True) as db:
                job = self.require_job(db, job_id, key)
                if job["report"] is not None:
                    if job["report"] != saved:
                        raise Problem(409, "job_reported", "This job has already been reported")
                    return {"accepted": True}
                self.require_active(job)
                if body.unsafe:
                    self.unsafe(db, job["fight_id"])
            if not self.match_files(job["fight_id"], report["files"]):
                raise files_differ()
            if body.cleaned:
                with self.folder(job["fight_id"]) as folder:
                    save_marker(folder, "cleaned", b"")
            with self.database.transaction(write=True) as db:
                self.seen(db, self.clock(), job_id)
                db.execute("UPDATE jobs SET report = ?, state = 'reported' WHERE job_id = ?", (saved, job_id))
            self.wake.set()
        return {"accepted": True}

    def supervise(self):
        while not self.closing.is_set():
            with self.lock:
                try:
                    job = self.update_deadlines()
                    if job is None:
                        self.run = None
                    elif job["state"] != "queued":
                        if self.run is None or self.run.job_id != job["job_id"]:
                            self.run = self.make_run(job)
                        self.run.report = json.loads(job["report"]) if job["report"] is not None else None
                        self.guard_job(job, self.run)
                except sqlite3.Error as error:
                    LOG.error("Supervising a worker job failed: %s", type(error).__name__)
            self.wake.wait(self.timing.poll if self.run is not None else max(self.timing.poll, 0.25))
            self.wake.clear()

    def guard_job(self, job, run):
        try:
            self.tick(run)
        except sqlite3.Error:
            # Rebuild the in-memory cursors from the last committed events.
            self.run = self.make_run(job, resuming=True)
            raise
        except Exception as error:
            LOG.error("Supervising %s failed: %s", run.fight_id, type(error).__name__)
            run.broken = run.muted = True
            with self.database.transaction(write=True) as db:
                if run.unsafe:
                    self.unsafe(db, run.fight_id)
                row = self.database.require_fight(db, run.fight_id)
                code = row["stop_code"] or ("grading_failed" if row["started_at"] else "setup_failed")
                if run.report is not None:
                    self.end(db, run.fight_id, self.finish_code(run, code))
                    self.database.close_job(db, run.job_id)
                    self.run = None
                elif row["stop_code"] is None:
                    self.request_stop(db, run.fight_id, code, self.clock())

    def poll_exit(self, run):
        if run.report is not None:
            value = run.report["exit_code"]
            return value if value is not None else 1
        return None

    def stop(self, db, row):
        if row["stopped_at"] is None:
            self.request_stop(db, row["id"], row["stop_code"], self.clock())

    def unclean(self, run):
        return not run.report or not run.report["cleaned"]

    def cancel_on_shutdown(self):
        return False

    def clean_standin(self, row):
        pass

    def restore(self, run, row, stored):
        with self.folder(run.fight_id):
            neutral = [event for event in stored if event["corner"] is None]
            expected = []
            if row["started_at"] is not None:
                run.events.opening_ms = round(datetime.fromisoformat(row["started_at"]).timestamp() * 1000)
                expected.append({**start_event(row["limit_ms"]), "id": 1, "fight_id": run.fight_id})
            if neutral != expected:
                return False
            # Read complete lines without treating a partially uploaded line as a finished one.
            run.events.refresh(complete=True)
            timings = run.events.timings()
            run.events.read_starts(timings)
            run.events.drain(timings, complete=True)
            return run.events.resume(stored)

    def tick(self, run):
        if run.events is None:
            with self.database.transaction(write=True) as db:
                row = self.database.require_fight(db, run.fight_id)
                code = row["stop_code"] or "setup_failed"
                if run.report is not None:
                    self.end(db, run.fight_id, self.finish_code(run, code))
                    self.database.close_job(db, run.job_id)
                    self.run = None
                elif row["stop_code"] is None:
                    self.request_stop(db, run.fight_id, code, self.clock())
            return
        exit_code = self.poll_exit(run)
        with self.database.transaction() as db:
            row = self.database.require_fight(db, run.fight_id)
            stopped_unsafe = self.had_unsafe_output(db, run.fight_id)
            stored = [json.loads(event[0]) for event in db.execute(
                "SELECT data FROM events WHERE fight_id = ? ORDER BY id", (run.fight_id,),
            )] if run.resuming else None
        mismatch = False
        if run.resuming:
            try:
                mismatch = not self.restore(run, row, stored)
                if run.report is not None:
                    mismatch = mismatch or not self.match_files(run.fight_id, run.report["files"])
            except LogProblem as problem:
                mismatch = True
                run.unsafe = problem.code == "unsafe_output"
                run.muted = True
            except (OSError, ValueError, RecursionError):
                mismatch = True
            run.resuming = False
        if stopped_unsafe:
            run.muted = run.unsafe = True
        code = self.inspect_output(run, final=exit_code is not None)
        if code is None and row["stop_code"] is None and exit_code == 0 and not run.muted:
            code = self.validate_recording(run)
        with self.database.transaction(write=True) as db:
            if run.unsafe:
                self.unsafe(db, run.fight_id)
            if mismatch:
                self.end(db, run.fight_id, self.finish_code(
                    run, "timed_out" if row["stop_code"] == "timed_out"
                    else "unsafe_output" if stopped_unsafe or run.unsafe else "referee_restarted"))
                self.run = None
            else:
                self.advance(db, run, exit_code, code)
            if self.run is None:
                self.database.close_job(db, run.job_id)

    @staticmethod
    def validate_recording(run):
        directory = run.events.directory
        try:
            result = object_value(read_json(directory / "result.json", max_bytes=65536))
            if result.get("outcome") != "graded":
                return "setup_failed"
            if not EVENT_FILES.issubset(run.report["files"]):
                return "grading_failed"
            bug = recording_benchmark(object_value(read_json(directory / "meta.json", max_bytes=65536)))
            if bug.bug["id"] != run.events.bug.bug["id"] or bug.sha256 != run.events.bug.sha256:
                return "setup_failed"
            visible, hidden = bug.visible, bug.hidden
            for key, timing in run.events.timings(final=True).items():
                duration = integer(timing.get("ms"))
                if duration is None or duration < 0 or (
                    integer(timing.get("exit")) is None and timing.get("timed_out") is not True
                ):
                    return "grading_failed"
                grade = object_value(read_json(directory / f"grade-{key}.json"))
                _, usable = report_counts(grade, visible, hidden)
                reason = grade.get("reason")
                if not usable and not (
                    grade.get("grade") == "fail" and isinstance(reason, str) and reason in CANDIDATE_FAILURES
                ):
                    return "grading_failed"
        except (ValueError, OSError, RecursionError):
            return "grading_failed"
        return None
