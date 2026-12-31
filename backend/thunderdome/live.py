import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .live_events import LiveEvents, LogProblem
from .live_results import REASONS, STANDINS, no_contest_code, unsafe_reason
from .materials import BUILTIN, EXPERIMENT, benchmark, bug_ids
from .runners import TOOLS, RecordedRun, TooLarge, read_bytes, read_json, timestamp, unsafe_folder
from .storage import ROOT, Problem, needs_review, no_contest_event, sample_corner

LOG = logging.getLogger(__name__)

# Wait until SQLite has recorded the child identity before giving it control of the fighters.
LAUNCH = """import os, sys
fd = int(sys.argv[1])
go = os.read(fd, 1)
os.close(fd)
if go:
    os.execv(sys.argv[2], sys.argv[2:])
"""


@dataclass(frozen=True)
class LiveTiming:
    poll: float = 0.05
    stop_grace: float = 180
    overtime: float = 900
    second_start_grace: float = 0.5
    leftover_grace: float = 2


def process_stat(pid):
    if pid is None:
        return None
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] != "Z":
            return fields[19], int(fields[2]), int(fields[3])
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        pass
    return None


def process_start(pid):
    stat = process_stat(pid)
    return stat[0] if stat else None


def same_process(pid, start):
    return start is not None and process_start(pid) == start


def run_members(fight_id, session=None):
    """Every live process of one fight, found by the run ID it inherited or by its session."""
    marker = f"TD_RUN_ID={fight_id[2:]}".encode()
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        stat = process_stat(int(entry.name))
        if stat is None:
            continue
        try:
            inherited = marker in (entry / "environ").read_bytes().split(b"\0")
        except OSError:
            inherited = False
        if inherited or (session is not None and stat[2] == session):
            members.append((int(entry.name), stat[0]))
    return members


def signal_process(pid, start, sig):
    if not same_process(pid, start):
        return
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        if same_process(pid, start):
            signal.pidfd_send_signal(fd, sig)
    except ProcessLookupError:
        pass
    finally:
        os.close(fd)


def kill_orphan(pid, start):
    if process_stat(pid) == (start, pid, pid):
        for entry in Path("/proc").iterdir():
            if not entry.name.isdecimal() or int(entry.name) == pid:
                continue
            member = int(entry.name)
            stat = process_stat(member)
            if stat is not None and stat[1:] == (pid, pid) and same_process(pid, start):
                signal_process(member, stat[0], signal.SIGKILL)
    signal_process(pid, start, signal.SIGKILL)


@dataclass
class Run:
    fight_id: str
    process: subprocess.Popen
    events: LiveEvents
    deadline: float
    partial_start: float | None = None
    broken: bool = False
    exited_at: float | None = None
    leftovers: bool = False
    muted: bool = False  # Its output had a problem, so publish nothing more of it.
    unsafe: bool = False  # Something in it looked like a login.


def cleaned(directory):
    """Whether the controller of a real fight confirmed that it left both fighters clean."""
    try:
        result = read_json(directory / "result.json", max_bytes=65536)
    except (ValueError, OSError):
        result = None
    return (directory / "cleaned").is_file() and no_contest_code(result) != "cleanup_failed"


class LiveController:
    def __init__(self, database, mode, *, directory=None, command=None, timing=None):
        self.database = database
        self.mode = mode if mode in ("standin", "real") else "off"
        store = ROOT / ".tools" / "experiment-0b3"
        # Recovery looks here for a real fight, even if live fights were turned off since.
        self.real_directory = Path(directory) if directory is not None else store / "runs"
        self.directory = self.real_directory if directory is not None or self.mode == "real" else (
            store / "local-standin-runs")
        self.command = command
        self.timing = timing or LiveTiming()
        self.pid, self.start_time = self.process_identity()
        self.run = None
        self.closing = threading.Event()
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.supervise, name="thunderdome-controller")

    @staticmethod
    def process_identity():
        pid = os.getpid()
        return pid, process_start(pid)

    def initialize(self):
        self.database.initialize()
        self.benchmarks = {}
        with self.database.transaction(write=True) as db:
            if self.mode != "off":
                for bug_id in bug_ids():
                    try:
                        bug = benchmark(bug_id)
                        self.database.insert_bug(db, bug.bug, existing_ok=True)
                        if self.database.bug(db, bug_id) != bug.bug:
                            LOG.warning("Benchmark %s refused: stored bug text differs", bug_id)
                        else:
                            self.benchmarks[bug_id] = bug
                    except (OSError, ValueError, RuntimeError):
                        LOG.warning("Benchmark %s refused: missing or invalid materials", bug_id)
            # Version 1 had no controller process to recover.
            for row in db.execute(
                    "SELECT * FROM fights WHERE stage IS NULL AND status IN ('running', 'grading')").fetchall():
                waiting = row["status"] == "grading" and needs_review(self.database.materialize(db, row)["corners"])
                if not waiting:
                    self.end(db, row["id"], "referee_restarted")
            recovering = self.recover(db)
        if self.mode != "off" or recovering:
            self.thread.start()

    def shutdown(self):
        self.closing.set()
        self.wake.set()
        if self.thread.ident is not None:
            self.thread.join()

    def options(self):
        active = self.active_id()
        if self.mode == "off":
            a = b = kind = None
            bugs, scripts = [], []
            limits = {"min": 1000, "max": 600000, "default": 60000}
        else:
            kind = "sample" if self.mode == "standin" else "experiment"
            bugs = [{key: bug.bug[key] for key in ("id", "title", "type")}
                    | {"kind": "official" if kind == "experiment" and bug.bug["id"] != BUILTIN else kind}
                    for bug in self.benchmarks.values()
                    if self.mode != "standin" or self.supports_other_standins() or bug.bug["id"] == BUILTIN]
            fighters = self.fighters()
            a, b = fighters["a"], fighters["b"]
            scripts = list(STANDINS) if kind == "sample" else []
            limits = {"min": 1000, "max": 600000, "default": 60000} if scripts else dict.fromkeys(
                ("min", "max", "default"), 600000,
            )
        return {"live_mode": self.mode, "kind": kind, "bugs": bugs, "a": a, "b": b,
                "standin_scripts": scripts, "limit_ms": limits, "active_fight_id": active, "worker": None}

    def fighters(self):
        fighters = {}
        for key, real in TOOLS.items():
            if self.mode == "real":
                tool, name = real
            else:
                sample = sample_corner(key)
                tool, name = sample["tool"], sample["tool_name"]
            fighters[key] = {"tool": tool, "tool_name": name}
        return fighters

    def original_patch(self, fight_id, corner):
        """The exact patch from the private run folder. For the owner only."""
        if not re.fullmatch(r"f_[A-Za-z0-9_-]{1,64}", fight_id):
            return None
        for directory in dict.fromkeys((self.directory, self.real_directory, self.database.path.parent / "runs")):
            folder = directory / fight_id[2:]
            if not folder.is_symlink():
                try:
                    if (contents := read_bytes(folder / f"patch-{corner}.diff")) is not None:
                        return contents
                except TooLarge:
                    raise Problem(413, "too_large", "This patch is too large to send. Open it in the run folder") from None
        return None

    def active_id(self):
        with self.database.transaction() as db:
            row = self.database.active(db)
            return row["id"] if row else None

    def validate_start(self, db, fight_id):
        row = self.database.require_fight(db, fight_id)
        if self.mode == "off":
            raise Problem(409, "live_fights_disabled", "Live fights are disabled")
        if row["status"] != "pending":
            raise Problem(409, "not_pending", "This fight is no longer pending")
        real = self.mode == "real"
        fight = self.database.materialize(db, row)
        tools = (json.loads(row["requested_tools"]) if row["requested_tools"] else
                 {key: corner["tool"] for key, corner in fight["corners"].items()})
        # The hidden tests of the demonstration bug are public, so its fights are never scored.
        kinds = ("sample",) if not real else ("experiment",) if row["bug_id"] == BUILTIN else ("experiment", "official")
        if (row["kind"] not in kinds
                or not 1000 <= row["limit_ms"] <= 600000 or (real and row["limit_ms"] != 600000)
                or any(tools[key] != fighter["tool"]
                       for key, fighter in self.fighters().items())):
            raise Problem(409, "wrong_mode", "This fight does not fit the live mode")
        bug = self.benchmarks.get(row["bug_id"])
        try:
            if bug is None or benchmark(row["bug_id"]).sha256 != bug.sha256:
                raise ValueError("Unregistered or changed materials")
        except (OSError, ValueError, RuntimeError):
            raise Problem(409, "wrong_mode", "The benchmark is unknown, incomplete or changed") from None
        if not real and row["bug_id"] != BUILTIN and not self.supports_other_standins():
            raise Problem(409, "wrong_mode", "The local stand-in controller only supports tabsplit")
        self.validate_options(row)
        if self.database.active(db) is not None or self.closing.is_set():
            raise Problem(409, "fight_in_progress", "A fight is already in progress")
        return row

    def supports_other_standins(self):
        return False

    def validate_options(self, row):
        pass

    def start(self, fight_id):
        with self.lock:
            return self.launch(fight_id)

    def launch(self, fight_id):
        process = None
        gate = None
        try:
            with self.database.transaction(write=True) as db:
                row = self.validate_start(db, fight_id)
                events = LiveEvents(self.directory / fight_id[2:], self.mode, row["limit_ms"], self.benchmarks[row["bug_id"]])
                try:
                    self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                    if events.directory.exists() or events.directory.is_symlink():
                        raise FileExistsError
                    process, gate = self.spawn(row)
                    identity = process_start(process.pid)
                    if identity is None:
                        raise OSError("The controller could not start")
                except OSError:
                    if process is not None:
                        process.kill()
                        process.wait()
                    db.execute("UPDATE fights SET stage = 'preparing' WHERE id = ?", (fight_id,))
                    response = self.database.fight(db, fight_id)
                    self.end(db, fight_id, "setup_failed")
                    return response
                db.execute(
                    """UPDATE fights SET stage = 'preparing', referee_pid = ?, referee_start = ?,
                       controller_pid = ?, controller_start = ? WHERE id = ?""",
                    (self.pid, self.start_time, process.pid, identity, fight_id),
                )
                response = self.database.fight(db, fight_id)
            self.run = Run(fight_id, process, events, time.monotonic() + row["limit_ms"] / 1000
                           + self.timing.overtime)
            try:
                os.write(gate, b"1")
            except BrokenPipeError:
                pass
            self.wake.set()
            return response
        except BaseException:
            if process is not None:
                process.kill()
                process.wait()
            raise
        finally:
            if gate is not None:
                os.close(gate)

    def spawn(self, row):
        env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG") if key in os.environ}
        env["TD_RUN_ID"] = row["id"][2:]
        if row["bug_id"] != BUILTIN:
            if "TD_BENCHMARKS" in os.environ:
                env["TD_BENCHMARKS"] = str(self.benchmarks[row["bug_id"]].folder.parent)
            env["TD_MATERIALS_SHA256"] = self.benchmarks[row["bug_id"]].sha256
        cwd = ROOT
        if self.command is not None:
            command = self.command
        elif self.mode == "real":
            command = [str(EXPERIMENT / "run-fight.sh"), "--approved-by-johaan"]
            if row["bug_id"] != BUILTIN:
                command += ["--bug", row["bug_id"]]
        else:
            cwd = ROOT / "backend"
            scripts = json.loads(row["standin"]) if row["standin"] else {"a": "good", "b": "wrong"}
            command = [sys.executable, "-m", "thunderdome.standin_controller", str(self.directory.resolve()),
                       str(row["limit_ms"]), scripts["a"], scripts["b"]]
        read_end, write_end = os.pipe()
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", "-c", LAUNCH, str(read_end), *command], cwd=cwd, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, pass_fds=(read_end,),
            )
        except BaseException:
            os.close(write_end)
            raise
        finally:
            os.close(read_end)
        return process, write_end

    def cancel(self, fight_id):
        with self.database.transaction(write=True) as db:
            row = self.database.require_fight(db, fight_id)
            if row["stage"] is None:
                raise Problem(409, "not_active", "This fight is not active")
            if row["stage"] != "stopping":
                self.mark_stopping(db, fight_id, "cancelled")
            response = self.database.fight(db, fight_id)
        self.wake.set()
        return response

    @staticmethod
    def mark_stopping(db, fight_id, code):
        db.execute("UPDATE fights SET stage = 'stopping', stop_code = ? WHERE id = ?", (code, fight_id))

    def stop(self, db, row):
        pid, start = row["controller_pid"], row["controller_start"]
        if row["stopped_at"] is None:
            signal_process(pid, start, signal.SIGTERM)
            db.execute("UPDATE fights SET stopped_at = ? WHERE id = ?", (time.monotonic(), row["id"]))
        elif time.monotonic() - row["stopped_at"] >= self.timing.stop_grace and same_process(pid, start):
            if self.run is not None:
                # Our unreaped child still owns this process group.
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                kill_orphan(pid, start)
            if row["stop_code"] != "timed_out":
                self.mark_stopping(db, row["id"], "cleanup_failed")

    @staticmethod
    def orphaned(row):
        return row is not None and not same_process(row["referee_pid"], row["referee_start"])

    def recover(self, db):
        if job := self.database.open_job(db):
            row = self.database.require_fight(db, job["fight_id"])
            report = json.loads(job["report"]) if job["report"] else {}
            if row["stop_code"] == "timed_out":
                code = "timed_out"
            elif job["state"] != "queued" and not report.get("cleaned"):
                code = "cleanup_failed"
            else:
                code = "unsafe_output" if row["stop_code"] == "unsafe_output" else "referee_restarted"
            self.end(db, job["fight_id"], code)
            self.database.close_job(db, job["job_id"])
            return False
        row = self.database.active(db)
        if not self.orphaned(row):
            return False
        if same_process(row["controller_pid"], row["controller_start"]):
            if row["stop_code"] not in ("referee_restarted", "cleanup_failed"):
                self.mark_stopping(db, row["id"], "referee_restarted")
                db.execute("UPDATE fights SET stopped_at = NULL WHERE id = ?", (row["id"],))
            self.stop(db, self.database.require_fight(db, row["id"]))
            return True
        if members := run_members(row["id"]):
            # Its helpers outlived it, so nothing cleaned up. Keep the slot until they are gone.
            self.mark_stopping(db, row["id"], "cleanup_failed")
            for member in members:
                signal_process(*member, signal.SIGKILL)
            return True
        self.clean_standin(row)
        folder = (self.real_directory if row["kind"] != "sample" else self.directory) / row["id"][2:]
        unsafe = row["stop_code"] == "unsafe_output" or unsafe_folder(folder)
        if unsafe:
            self.database.hold_exports(db, row["id"])  # The referee may have stopped before it could notice.
        unclean = row["kind"] != "sample" and not cleaned(self.real_directory / row["id"][2:])
        code = "cleanup_failed" if unclean or row["stop_code"] == "cleanup_failed" else "unsafe_output" if unsafe else "referee_restarted"
        self.end(db, row["id"], code)
        return False

    def supervise(self):
        while True:
            with self.lock:
                recovering = False
                if self.run is None:
                    recovering = self.guarded_recover()
                    if (self.closing.is_set() or self.mode == "off") and not recovering:
                        return
                else:
                    self.guarded_tick(self.run)
                idle = self.run is None and not recovering
            self.wake.wait(max(0.25, self.timing.poll) if idle else self.timing.poll)
            self.wake.clear()

    def guarded_recover(self):
        try:
            with self.database.transaction() as db:
                recovering = self.orphaned(self.database.active(db))
            if recovering:
                with self.database.transaction(write=True) as db:
                    recovering = self.recover(db)
            return recovering
        except sqlite3.Error as error:
            LOG.error("Checking for a fight to recover failed: %s", type(error).__name__)
            return False

    def guarded_tick(self, run):
        try:
            self.tick(run)
        except Exception as error:
            # Keep supervising, or the fighters would run on with nobody to stop them. The error
            # text can quote fighter output, so log only its type.
            LOG.error("Supervising %s failed: %s", run.fight_id, type(error).__name__)
            run.broken = True

    def poll_exit(self, run):
        """The exit status once the controller and everything it started are gone."""
        pid = run.process.pid
        if run.process.returncode is None:
            # Look without collecting the status, so the process ID cannot be reused yet.
            if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
                return None
            if members := run_members(run.fight_id, session=pid):
                run.exited_at = run.exited_at or time.monotonic()
                if time.monotonic() - run.exited_at >= self.timing.leftover_grace:
                    run.leftovers = True
                    for member in members:
                        signal_process(*member, signal.SIGKILL)
                return None
        return run.process.poll()

    def tick(self, run):
        exit_code = self.poll_exit(run)
        final = exit_code is not None
        with self.database.transaction(write=True) as db:
            if exit_code == 4:
                self.end(db, run.fight_id, "setup_failed")
                self.run = None
                return
            code = self.check(db, run, final=final)
            self.advance(db, run, exit_code, code)

    def advance(self, db, run, exit_code, code):
        final = exit_code is not None
        row = self.database.require_fight(db, run.fight_id)
        code = "timed_out" if row["stop_code"] == "timed_out" else code or row["stop_code"]
        if run.broken:
            code = code or "other"
            if final:
                code = self.finish_code(run, code)
                self.clean_standin(row)
                self.end(db, run.fight_id, code)
                self.run = None
                return
        if not final:
            if self.clock() >= run.deadline and code in (None, "cancelled"):
                code = "timed_out"
            elif self.cancel_on_shutdown():
                code = code or "cancelled"
        try:
            if not run.broken and not run.muted and (final or not run.events.behind):
                self.publish(db, run, final=final, stopping=code is not None)
        except (ValueError, OSError, RecursionError):
            code = code or "setup_failed"
        if final:
            self.clean_standin(row)
            self.finish(db, run, exit_code, code)
            self.run = None
        elif code:
            self.mark_stopping(db, run.fight_id, code)
            self.stop(db, self.database.require_fight(db, run.fight_id))

    clock = staticmethod(time.monotonic)

    def cancel_on_shutdown(self):
        return self.closing.is_set()

    def check(self, db, run, *, final):
        code = self.inspect_output(run, final=final)
        if run.unsafe:
            self.database.hold_exports(db, run.fight_id)
        return code

    @staticmethod
    def inspect_output(run, *, final):
        """Read what is new and look for logins in it, before anything of it is published."""
        code = None
        if not run.muted:
            try:
                run.events.check_artifacts(final=final)
                run.events.refresh(final=final)
            except LogProblem as problem:
                run.muted, run.unsafe, code = True, problem.code == "unsafe_output", problem.code
            except (ValueError, OSError, RecursionError):
                run.muted, code = True, "setup_failed"
        elif not run.unsafe:
            try:  # Another problem has stopped the reading, but a login must still be noticed.
                run.events.check_artifacts(final=final, logs=True)
            except LogProblem as problem:
                run.unsafe, code = True, problem.code
        return code

    def finish_code(self, run, code, result_code=None):
        if code != "timed_out" and (self.unclean(run) or result_code == "cleanup_failed"):
            return "cleanup_failed"
        return code

    @staticmethod
    def unclean(run):
        return run.leftovers or (run.events.mode == "real" and not cleaned(run.events.directory))

    def clean_standin(self, row):
        if row["kind"] == "sample":
            shutil.rmtree(self.directory / f".{row['id'][2:]}.work", ignore_errors=True)

    def publish(self, db, run, *, final, stopping):
        live = run.events
        timings = live.timings(final=final)
        starts = live.read_starts(timings)
        stage_file = live.directory / "stage"
        try:
            with stage_file.open() as source:
                stage = source.read(16).strip()
        except FileNotFoundError:
            stage = ""
        if live.opening_ms is None and starts:
            if stage in ("fighting", "grading") and run.partial_start is None:
                run.partial_start = time.monotonic()
            grace_elapsed = run.partial_start is not None and (
                time.monotonic() - run.partial_start >= self.timing.second_start_grace
            )
            if len(starts) == 2 or final or stage == "grading" or grace_elapsed:
                live.opening_ms = min(starts.values())
                self.database.transition(db, run.fight_id, "running", at=timestamp(live.opening_ms))
                if not stopping:
                    db.execute("UPDATE fights SET stage = 'fighting' WHERE id = ?", (run.fight_id,))
        if live.opening_ms is not None and stage == "grading":
            if self.database.require_fight(db, run.fight_id)["status"] == "running":
                self.database.transition(db, run.fight_id, "grading")
                if not stopping:
                    db.execute("UPDATE fights SET stage = 'grading' WHERE id = ?", (run.fight_id,))
        self.database.append_events(db, run.fight_id, live.drain(timings, final=final))

    def finish(self, db, run, exit_code, code):
        live = run.events
        try:
            result = read_json(live.directory / "result.json", max_bytes=65536)
        except (ValueError, OSError):
            result = None
            code = code or "setup_failed"
        result_code = no_contest_code(result)
        code = self.finish_code(run, code, result_code)
        if code is None and exit_code != 0:
            code = result_code if exit_code == 3 else "setup_failed"
        if run.muted:
            self.end(db, run.fight_id, code or "other")
            return
        if code in ("unsafe_output", "timed_out", "cleanup_failed"):
            self.database.append_events(db, run.fight_id, live.remainder())
            self.end(db, run.fight_id, code)
            return
        try:
            recorded = RecordedRun(live.directory, official=self.database.require_fight(db, run.fight_id)["kind"] == "official")
            recording = recorded.run(run.fight_id, live=live) if exit_code in (0, 3) else None
        except (OSError, ValueError, RecursionError):
            recording = None
        row = self.database.require_fight(db, run.fight_id)
        if recording is None or row["status"] == "pending":
            self.database.append_events(db, run.fight_id, live.remainder())
            self.end(db, run.fight_id, code or ("setup_failed" if row["status"] == "pending" else "grading_failed"))
            return
        fight, events = recording
        if code is None and fight["status"] == "no_contest":
            code = fight["no_contest_code"]
        if code and fight["status"] != "no_contest":
            self.database.append_events(db, run.fight_id, live.remainder())
            self.end(db, run.fight_id, code)
            return
        if code:
            events[-1] = no_contest_event(REASONS[code])
        elif row["status"] == "running":
            self.database.transition(db, run.fight_id, "grading")
        self.database.save_corners(db, run.fight_id, fight["corners"])
        self.database.save_patches(db, run.fight_id, fight["patches"])
        if fight["status"] == "grading":
            self.database.wait_for_review(db, run.fight_id, events)
            return
        self.database.transition(
            db, run.fight_id, fight["status"], decision=fight["decision"],
            reason=REASONS[code] if code else None, no_contest_code=code,
            scoring_version=fight["scoring_version"], events=events,
        )

    def end(self, db, fight_id, code):
        self.database.transition(db, fight_id, "no_contest", reason=REASONS[code], no_contest_code=code)
