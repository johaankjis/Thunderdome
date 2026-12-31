"""Run referee-approved jobs on the machine that controls the fighters."""
import argparse
import fcntl
import fnmatch
import http.client
import json
import math
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from . import materials
from .live import process_start, process_stat, run_members, signal_process
from .live_results import unsafe_reason
from .publication import MAX_ARTIFACT, MAX_LOG, OVERLAP, has_credential
from .runners import SCANNED

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = Path("scripts/experiments/0b3")
JOB_ID = re.compile(r"j_[0-9a-f]{32}")
FIGHT_ID = re.compile(r"f_[A-Za-z0-9_-]{1,64}")
SCRIPTS = {
    "good": ("good", "good"), "wrong": ("wrong", "wrong"), "crash": ("crash", "crash"),
    "slow": ("timeout", "timeout"), "login": ("claude-login", "codex-login"),
    "usage_limit": ("claude-limit", "codex-limit"), "review": ("addtest", "addtest"),
}
LIVE_FILES = tuple(f"{kind}-{corner}.{ext}" for corner in "ab"
                   for kind, ext in (("events", "jsonl"), ("start", "json"), ("time", "json")))
FILES = LIVE_FILES + ("meta.json", "result.json") + tuple(
    f"{kind}-{corner}.{ext}" for corner in "ab"
    for kind, ext in (("models", "json"), ("version", "txt"), ("patch", "diff"), ("grade", "json"))
)
CHUNK = 256 * 1024
POLL = 5
HEARTBEAT = 5
UPLOAD = 1
STOP_GRACE = 180
LEASE = 60
HTTP_TIMEOUT = 15  # td-ref may have to wake up first, or scan a whole chunk on one slow processor.
MAX_ANSWER = 64 * 1024
MAX_JOB = 4096
HISTORY = 4096  # Finished jobs to remember. Real fights are never forgotten.
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

# The worker saves our identity before opening the gate. We remain alive through
# controller cleanup and write its exit status even if the worker has gone away.
LAUNCHER = """
import os, signal, subprocess, sys, tempfile
fd, exit_file, *command = sys.argv[1:]
child = None
stopping = False
forwarded = False

def stop(*_):
    global stopping, forwarded
    stopping = True
    if child is not None and not forwarded:
        forwarded = True
        child.terminate()

signal.signal(signal.SIGTERM, stop)
ready = os.read(int(fd), 1)
os.close(int(fd))
if not ready or stopping:
    sys.exit(0)
try:
    env = {name: os.environ[name] for name in ("HOME", "PATH", "LANG", "TD_RUN_ID",
                                               "TD_BENCHMARKS", "TD_MATERIALS_SHA256") if name in os.environ}
    child = subprocess.Popen(command, env=env, close_fds=True)
except OSError:
    sys.exit(1)
else:
    if stopping:
        stop()
    code = child.wait()
with tempfile.NamedTemporaryFile(dir=os.path.dirname(exit_file), delete=False) as output:
    output.write(str(code).encode())
    output.flush()
    os.fsync(output.fileno())
os.replace(output.name, exit_file)
fd = os.open(os.path.dirname(exit_file), os.O_DIRECTORY)
os.fsync(fd)
os.close(fd)
"""


class LocalError(Exception):
    pass


class Unsafe(Exception):
    pass


@contextmanager
def regular(name, *, directory=None, private=False, flags=os.O_RDONLY):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or (private and stat.S_IMODE(info.st_mode) & ~0o600):
            raise LocalError("Expected a regular file with mode 0600." if private else "Expected a regular file.")
        yield source


def private_read(path, limit, default=None):
    try:
        with regular(path, private=True) as source:
            data = source.read(limit + 1)
    except FileNotFoundError:
        return default
    if len(data) > limit:
        raise LocalError("A worker settings or state file is too large.")
    return data


def sync_directory(path):
    fd = os.open(path, DIR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, value):
    # Only the worker holding the lock writes this directory's state.
    temporary = path.with_name("." + path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(json.dumps(value, separators=(",", ":")).encode())
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def kill_session(pid, start):
    if process_start(pid) != start:
        return
    for path in Path("/proc").iterdir():
        if path.name.isdecimal() and (member := int(path.name)) != pid:
            info = process_stat(member)
            if info and info[2] == pid and process_start(pid) == start:
                signal_process(member, info[0], signal.SIGKILL)
    signal_process(pid, start, signal.SIGKILL)


def settings(directory):
    with directory_fd(directory.parent) as parent:
        fd = os.open(directory.name, DIR, dir_fd=parent)
        try:
            if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
                raise LocalError("The worker folder must have mode 0700.")
        finally:
            os.close(fd)
    values = [private_read(directory / name, 4096) for name in ("url", "key", "fly-token")]
    if values[0] is None or values[1] is None:
        raise LocalError("Run worker setup to save the referee URL and worker key.")
    if any(value is not None and not re.fullmatch(rb"[!-~]+\r?\n?", value) for value in values):
        raise LocalError("A worker setting has an invalid value.")
    url, key, fly = (value.strip().decode("ascii") if value else None for value in values)
    if len(key) < 32:
        raise LocalError("The worker key must have at least 32 characters.")
    return url, key, fly


@contextmanager
def directory_fd(path):
    fd = os.open(path, DIR)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def run_directory(root, folder):
    with directory_fd(root / ".tools") as tools:
        fd = os.dup(tools)
        try:
            for part in folder.parts:
                next_fd = os.open(part, DIR, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            yield fd
        finally:
            os.close(fd)


class Referee:
    def __init__(self, url, key, fly):
        try:
            address = urlsplit(url)
            allowed = address.scheme == "https" or (
                address.scheme == "http" and address.hostname in {"localhost", "127.0.0.1"})
            if (not allowed or not address.hostname or address.username is not None
                    or address.path not in {"", "/"} or "?" in url or "#" in url):
                raise ValueError
            self.port = address.port
        except ValueError:
            raise LocalError("Use an HTTPS referee URL or a local HTTP tunnel.") from None
        self.host = address.hostname
        self.connection = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        self.headers = {"X-Thunderdome-Worker": key}
        if fly:
            self.headers["Authorization"] = f"Bearer {fly}"

    def request(self, method, path, data, claim=None):
        headers = dict(self.headers)
        if claim:
            headers["X-Thunderdome-Claim"] = claim
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
        else:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        conn = self.connection(self.host, self.port, timeout=HTTP_TIMEOUT)
        try:
            conn.request(method, "/api/worker/" + path, body=data, headers=headers)
            with conn.getresponse() as response:
                status = response.status
                if status not in (200, 409, 422):
                    return status, {}
                raw = response.read(MAX_ANSWER + 1)
                from_fly = response.getheader("fly-request-id") is not None
            try:
                value = json.loads(raw) if len(raw) <= MAX_ANSWER else None
            except (ValueError, RecursionError):
                value = None
            if status == 200 and value is None and from_fly:
                return None, None
            return status, value if isinstance(value, dict) else None
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            return None, None
        finally:
            conn.close()


def controller_command(root, spec):
    script = str(root / EXPERIMENT / "run-fight.sh")
    bug_args = [] if spec.get("bug_id", materials.BUILTIN) == materials.BUILTIN else ["--bug", spec["bug_id"]]
    if spec["mode"] == "real":
        return [script, "--approved-by-johaan", *bug_args]
    a, b = (SCRIPTS[spec["standin"][corner]][index] for index, corner in enumerate("ab"))
    return [script, "--stand-in", a, b, str(spec["limit_ms"] // 1000), *bug_args]


def seconds(value):
    """The API writes every time as text. None if this is not one."""
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return None


def numeric(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def valid_job(job, real, used):
    spec = job.get("spec")
    if not isinstance(spec, dict) or set(spec) != {
        "version", "job_id", "fight_id", "mode", "limit_ms", "standin", "bug_id", "materials_sha256"
    }:
        return False
    if (type(spec["version"]) is not int or spec["version"] != 1 or spec["job_id"] != job["job_id"]
            or not isinstance(spec["fight_id"], str) or not FIGHT_ID.fullmatch(spec["fight_id"])
            or type(spec["limit_ms"]) is not int
            or not 1000 <= spec["limit_ms"] <= 600000 or spec["limit_ms"] % 1000
            or (approved := seconds(job.get("approved_at"))) is None or (expires := seconds(job.get("expires_at"))) is None
            or expires <= approved or type(job.get("lease_seconds")) is not int
            or job["lease_seconds"] != LEASE or job.get("spec_sha256") != materials.digest(spec)):
        return False
    standin = spec["standin"]
    if spec["mode"] == "real":
        if spec["fight_id"] != real or real in used or standin is not None or spec["limit_ms"] != 600000:
            return False
    elif (spec["mode"] != "standin" or not isinstance(standin, dict) or set(standin) != {"a", "b"}
          or any(not isinstance(name, str) or name not in (SCRIPTS if spec["bug_id"] == materials.BUILTIN else {"good", "wrong"})
                 for name in standin.values())):
        return False
    try:
        return spec["materials_sha256"] == materials.benchmark(spec["bug_id"], local=True).sha256
    except (OSError, ValueError, RuntimeError):
        return False


class Worker:
    def __init__(self, root, referee, real=None, command=controller_command):
        self.root = root
        self.directory = root / ".tools/worker"
        self.referee = referee
        self.real = real
        self.command = command
        self.boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        self.job_path = self.directory / "job.json"
        self.job_path.with_name(".job.json.tmp").unlink(missing_ok=True)
        self.state = json.loads(private_read(self.job_path, 2 * MAX_ANSWER, b"{}"))
        self.history_path = self.directory / "history.json"
        self.history = json.loads(private_read(self.history_path, 16 * MAX_ANSWER, b'{"jobs":[],"real":[]}'))
        self.stop = False
        self.halted = False
        self.finished = False
        self.launched = False
        self.failed = False
        self.child = None
        self.retry_at = self.heartbeat_at = self.upload_at = self.scan_at = 0
        self.backoff = 1
        self.status = None
        self.stage = None
        self.validated = False
        self.final_scanned = False
        self.live_scanned = {}
        self.live_index = 0
        self.uploaded = self.state.get("files", {})
        self.secrets = [value.encode() for value in referee.headers.values()]
        if "Authorization" in referee.headers:
            self.secrets.append(referee.headers["Authorization"][7:].encode())

    def log(self, message):
        if self.status != message:
            print(message, flush=True)
            self.status = message

    def save(self):
        save(self.job_path, self.state)

    @property
    def job(self):
        return self.state.get("job")

    @property
    def exit_path(self):
        return self.directory / f"{self.job['job_id']}.exit"

    @property
    def folder(self):
        spec = self.job["spec"]
        runs = "runs" if spec["mode"] == "real" else "standin-runs"
        return Path("experiment-0b3", runs, spec["fight_id"][2:])

    def close(self, failed=False):
        self.leftovers()
        job_id = self.job["job_id"]
        self.launched = self.state["phase"] == "launching"
        if job_id not in self.history["jobs"]:
            self.history["jobs"] = [*self.history["jobs"][1 - HISTORY:], job_id]
            save(self.history_path, self.history)
        if failed:
            record = {key: self.state[key] for key in
                      ("failure", "phase", "pid", "start", "forced", "report", "files", "pending") if key in self.state}
            record["job_id"] = job_id
            spec = self.job.get("spec")
            if isinstance(spec, dict):
                fight_id = spec.get("fight_id")
                if isinstance(fight_id, str) and FIGHT_ID.fullmatch(fight_id):
                    record["fight_id"] = fight_id
            save(self.directory / f"job-{job_id}.failed.json", record)
            self.log("The referee rejected the job. A failed job record was saved for inspection.")
        else:
            self.log("Job closed.")
        self.exit_path.unlink(missing_ok=True)
        self.job_path.unlink(missing_ok=True)
        sync_directory(self.directory)
        self.state = {}
        self.uploaded = {}
        self.finished = True
        self.failed = failed
        self.final_scanned = False
        self.live_scanned.clear()
        self.heartbeat_at = self.upload_at = self.scan_at = 0
        self.stage = None
        self.validated = False

    def request(self, method, route, data):
        claim = self.state["claim"]["claim_key"] if self.job else None
        status, result = self.referee.request(method, route, data, claim)
        if status is None or status >= 500 or status in (408, 429):
            self.log("The referee is unavailable. Retrying.")
            self.retry_at = time.monotonic() + self.backoff
            self.backoff = min(15, self.backoff * 2)
            return None, None
        if status in (401, 302):
            self.log("The Fly token was refused." if status == 302 else "The referee refused the worker key (401).")
            self.halted = True
        elif self.status == "The referee is unavailable. Retrying.":
            self.log("The referee is reachable again.")
        self.backoff = 1
        return status, result

    def claim(self):
        if "claim" not in self.state:
            real = self.real if self.real not in self.history["real"] else None
            self.state = {"claim": {"claim_key": secrets.token_hex(32), "accept": ["standin", "real"]
                                    if real else ["standin"], "real_fight_id": real}, "claimed_at": time.time()}
            self.save()
        status, result = self.request("POST", "claim", self.state["claim"])
        if status is None or self.halted:
            return
        if status != 200 or not isinstance(result, dict) or "job" not in result:
            self.log("The referee rejected the claim or sent an invalid answer.")
            self.halted = True
            return
        if result["job"] is None:
            self.job_path.unlink(missing_ok=True)
            sync_directory(self.directory)
            self.state = {}
            self.log("Waiting for a job.")
            return
        job = result["job"]
        if not isinstance(job, dict) or not isinstance(job.get("job_id"), str) or not JOB_ID.fullmatch(
                job["job_id"]) or len(json.dumps(job)) > MAX_JOB:
            self.log("The referee sent something that is not a job.")
            self.halted = True
            return
        self.state.update(job=job, phase="claimed")
        self.save()
        self.log("Job claimed.")

    def skip(self, message, cleaned=True):
        self.log(message)
        self.state["report"] = {"exit_code": None, "cleaned": cleaned, "unsafe": False, "files": {}}
        self.save()

    def launch(self):
        # A controller may have been started outside this worker. Never reuse its folder.
        try:
            (self.root / ".tools" / self.folder).lstat()
        except FileNotFoundError:
            pass
        else:
            self.skip("The run folder already exists. Skipping launch.", cleaned=False)
            return
        spec = self.job["spec"]
        if spec["mode"] == "real":
            self.history["real"].append(spec["fight_id"])
            save(self.history_path, self.history)
        self.state.update(phase="launching", files=self.uploaded)
        self.save()
        if not self.can_launch():
            self.skip("The launch window has expired.")
            return
        read_fd, write_fd = os.pipe()
        try:
            env = {name: os.environ.get(name, default) for name, default in
                   (("HOME", str(Path.home())), ("PATH", os.defpath), ("LANG", "C.UTF-8"))}
            env["TD_RUN_ID"] = spec["fight_id"][2:]
            if spec["bug_id"] != materials.BUILTIN:
                env["TD_MATERIALS_SHA256"] = spec["materials_sha256"]
                if "TD_BENCHMARKS" in os.environ:
                    env["TD_BENCHMARKS"] = str(materials.benchmark_parent())
            self.child = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", LAUNCHER, str(read_fd), str(self.exit_path),
                 *self.command(self.root, spec)],
                cwd=self.root, env=env, start_new_session=True, close_fds=True, pass_fds=(read_fd,),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self.state.update(pid=self.child.pid, start=process_start(self.child.pid), boot=self.boot)
            self.save()
            if self.state["start"] is not None and self.can_launch() and not self.stop:
                os.write(write_fd, b"1")
                self.log("Controller launched.")
            else:
                self.skip("The controller could not be started within the launch window.")
        except OSError:
            if self.child is not None:
                # A failure after the gate opened must never discard supervision.
                raise
            self.skip("The controller launcher could not be started.")
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def can_launch(self):
        now = time.time()
        return now <= min(seconds(self.job["expires_at"]), self.state["claimed_at"] + LEASE)

    def running(self):
        if self.child is not None and self.child.poll() is not None:
            self.child = None
        start = self.state.get("start")
        return start is not None and self.state["boot"] == self.boot and process_start(self.state["pid"]) == start

    def stop_controller(self):
        if "stop_at" not in self.state:
            # Signal first. If the worker dies before the save, its next start signals again,
            # and the launcher passes only one request on to the controller.
            self.log("Stopping the controller and waiting for cleanup.")
            signal_process(self.state["pid"], self.state["start"], signal.SIGTERM)
            self.state["stop_at"] = time.time()
            self.save()
        elif time.time() - self.state["stop_at"] >= STOP_GRACE:
            if not self.state.get("forced"):
                self.state["forced"] = True
                self.save()
                self.log("The cleanup window expired. Killing the controller session.")
            kill_session(self.state["pid"], self.state["start"])

    def read_stage(self):
        try:
            with run_directory(self.root, self.folder) as directory, regular("stage", directory=directory) as source:
                stage = source.read(32).strip()
        except (OSError, LocalError):
            return None
        return stage.decode() if stage in {b"preparing", b"fighting", b"grading"} else None

    def unsafe(self):
        if not self.state.get("unsafe"):
            self.state["unsafe"] = True
            self.save()
            self.heartbeat_at = 0
            self.log("Token-like or unreadable output was found. Uploads are stopped.")

    def check(self, data):
        if (any(secret in data for secret in self.secrets)
                or self.state["claim"]["claim_key"].encode() in data or has_credential(data)):
            raise Unsafe

    def scan_final(self, directory):
        for name in os.listdir(directory):
            if not any(fnmatch.fnmatchcase(name, pattern) for pattern in (*SCANNED, *FILES)):
                continue
            with regular(name, directory=directory) as source:
                maximum = MAX_LOG if name.startswith("events-") else MAX_ARTIFACT
                if os.fstat(source.fileno()).st_size > maximum:
                    raise Unsafe
                if name == "result.json":
                    try:
                        result = json.load(source)
                    except (ValueError, RecursionError):
                        pass
                    else:
                        if unsafe_reason(result):
                            raise Unsafe
                    source.seek(0)
                window = b""
                while data := source.read(CHUNK):
                    self.check(window + data)
                    window = (window + data)[-OVERLAP:]

    def scan_output(self, running):
        if self.state.get("unsafe") or self.final_scanned:
            return
        try:
            with run_directory(self.root, self.folder) as directory:
                if not running:
                    self.scan_final(directory)
                    self.final_scanned = True
                    return
                for name in LIVE_FILES:
                    try:
                        with regular(name, directory=directory) as source:
                            offset, window = self.live_scanned.get(name, (0, b""))
                            size = os.fstat(source.fileno()).st_size
                            limit = MAX_LOG if name.startswith("events-") else MAX_ARTIFACT
                            if not offset <= size <= limit:
                                raise Unsafe
                            source.seek(offset)
                            if data := source.read(CHUNK):
                                self.check(window + data)
                                self.live_scanned[name] = (offset + len(data), (window + data)[-OVERLAP:])
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            return
        except (OSError, LocalError, Unsafe):
            self.unsafe()

    def next_chunk(self, directory, name, running):
        previous = self.uploaded.get(name)
        offset = previous["size"] if previous else 0
        try:
            with regular(name, directory=directory) as source:
                size = os.fstat(source.fileno()).st_size
                if size > (MAX_LOG if name.startswith("events-") else MAX_ARTIFACT):
                    raise Unsafe
                if size < offset:
                    raise LocalError("An uploaded file shrank.")
                if previous is not None and size == offset:
                    return None
                if previous is None and size == 0 and running:
                    return None
                # Files grow. Check that the prefix has not changed, then scan
                # the new bytes together with the end of that exact prefix.
                prefix = sha256()
                remaining = offset
                window = b""
                while remaining:
                    part = source.read(min(CHUNK, remaining))
                    if not part:
                        raise LocalError("An uploaded file shrank.")
                    prefix.update(part)
                    window = (window + part)[-OVERLAP:]
                    remaining -= len(part)
                if previous is not None and prefix.hexdigest() != previous["sha256"]:
                    raise LocalError("An uploaded file changed.")
                data = source.read(min(CHUNK + OVERLAP, size - offset))
                if len(data) != min(CHUNK + OVERLAP, size - offset):
                    raise LocalError("An uploaded file changed while it was being read.")
                self.check(window + data)
                length = min(CHUNK, len(data))
                if running and name.startswith("events-") and b"\n" not in data[length:]:
                    # Keep the end of an unfinished line local while it grows.
                    length = min(length, max(data.rfind(b"\n") + 1, len(data) - OVERLAP))
                    if not length:
                        return None
                chunk = data[:length]
                prefix.update(chunk)
                return chunk, {"name": name, "offset": offset, "size": offset + length,
                               "sha256": prefix.hexdigest(), "chunk_sha256": sha256(chunk).hexdigest()}
        except FileNotFoundError:
            if previous is not None:
                raise LocalError("An uploaded file disappeared.") from None
            return None

    def read_pending(self, directory, pending):
        with regular(pending["name"], directory=directory) as source:
            start = max(0, pending["offset"] - OVERLAP)
            source.seek(start)
            window = source.read(pending["offset"] - start)
            data = source.read(pending["size"] - pending["offset"])
            self.check(window + data + source.read(OVERLAP))
            if sha256(data).hexdigest() != pending["chunk_sha256"]:
                raise LocalError("A pending upload changed.")
            return data

    def confirmed(self, pending):
        self.uploaded[pending["name"]] = {key: pending[key] for key in ("size", "sha256")}
        self.state["files"] = self.uploaded
        self.state.pop("pending", None)
        self.state.pop("verify", None)
        self.save()

    def failure(self, message):
        self.state["failure"] = message
        self.save()

    def job_request(self, method, route, data):
        status, result = self.request(method, f"jobs/{self.job['job_id']}/{route}", data)
        if status == 410:
            self.state["over"] = True
            self.save()
        return status, result

    def heartbeat(self):
        status, result = self.job_request("POST", "heartbeat", {"stage": self.stage, "unsafe": self.state.get("unsafe", False)})
        # Counted from the answer. Otherwise, on a slow connection, the next one is always due and nothing is uploaded.
        self.heartbeat_at = time.monotonic() + HEARTBEAT
        if status == 200 and isinstance(result, dict) and result.get("action") in ("continue", "stop"):
            if result["action"] == "stop":
                self.state["stop"] = True
                self.save()
            return result["action"]
        if status not in (None, 410) and not self.halted:
            self.failure("The heartbeat was rejected.")
        return None

    def put(self, name, offset, data):
        status, answer = self.job_request("PUT", f"files/{name}?offset={offset}", data)
        error = answer.get("error") if answer else None
        if status == 200 and answer:
            return "ok", answer.get("size")
        if status == 409 and isinstance(error, dict) and error.get("code") == "wrong_offset":
            return "offset", error.get("size")
        if status == 422 and isinstance(error, dict) and error.get("code") == "unsafe_output":
            self.unsafe()
            return "unsafe", None
        if status not in (None, 410) and not self.halted:
            self.failure("The referee rejected a file upload.")
        return "interrupted", None

    def verify_prefix(self, directory, pending):
        # The size alone is not proof. Duplicate PUTs check the referee's bytes
        # without appending anything, even when a previous answer was lost.
        verify = self.state["verify"]
        name = pending["name"]
        offset, target = verify["offset"], verify["size"]
        with regular(name, directory=directory) as source:
            start = max(0, offset - OVERLAP)
            source.seek(start)
            window = source.read(offset - start)
            chunk = source.read(min(CHUNK, target - offset))
            if not chunk:
                raise LocalError("The referee's file is longer than the local file.")
            self.check(window + chunk)
            outcome, size = self.put(name, offset, chunk)
            if outcome == "ok" and type(size) is int and size == target:
                verify["offset"] += len(chunk)
                if verify["offset"] == target:
                    source.seek(0)
                    digest = sha256()
                    remaining = target
                    while remaining:
                        data = source.read(min(CHUNK, remaining))
                        if not data:
                            raise LocalError("The verified upload disappeared.")
                        digest.update(data)
                        remaining -= len(data)
                    self.confirmed({"name": name, "size": target, "sha256": digest.hexdigest()})
                else:
                    self.save()
            elif outcome in ("ok", "offset"):
                self.failure("The referee's file is not a prefix of the local file.")

    def upload_pending(self, directory, data=None):
        pending = self.state["pending"]
        if self.state.get("verify"):
            self.verify_prefix(directory, pending)
            return
        if data is None:
            data = self.read_pending(directory, pending)
        outcome, size = self.put(pending["name"], pending["offset"], data)
        if outcome == "ok" and type(size) is int and size == pending["size"]:
            self.confirmed(pending)
        elif outcome in ("ok", "offset"):
            if type(size) is not int or not 0 <= size <= pending["size"]:  # It cannot have more than we sent.
                self.failure("The referee returned an invalid file size.")
            elif size == 0:
                self.uploaded.pop(pending["name"], None)
                self.state.pop("pending")
                self.save()
            else:
                self.state["verify"] = {"offset": 0, "size": size}
                self.save()
        elif outcome == "unsafe":
            # A definitive 422 says this upload was not stored.
            self.state.pop("pending")
            self.save()

    def resolve_unsafe_upload(self):
        # A zero-byte probe discloses no output and can confirm an in-flight PUT.
        pending = self.state["pending"]
        outcome, size = self.put(pending["name"], pending["size"], b"")
        if outcome == "ok" and type(size) is int and size == pending["size"]:
            self.confirmed(pending)
        elif outcome == "offset" and type(size) is int and size == pending["offset"]:
            self.state.pop("pending")
            self.state.pop("verify", None)
            self.save()
        elif outcome in ("ok", "offset", "unsafe"):
            self.failure("The referee could not confirm an earlier upload.")

    def artifacts(self, running):
        """Process at most one PUT. Return true when all final files are sent."""
        if self.state.get("unsafe"):
            if "pending" in self.state:
                self.resolve_unsafe_upload()
                return False
            return not running
        try:
            with run_directory(self.root, self.folder) as directory:
                if "pending" in self.state:
                    self.upload_pending(directory)
                    return False
                names = LIVE_FILES if running else FILES
                for index in range(len(names)):
                    position = (self.live_index + index) % len(names)
                    name = names[position]
                    chunk = self.next_chunk(directory, name, running)
                    if chunk is not None:
                        data, pending = chunk
                        self.state["pending"] = pending
                        self.save()
                        self.live_index = position + 1
                        self.upload_pending(directory, data)
                        return False
                return not running
        except FileNotFoundError:
            if self.uploaded or "pending" in self.state:
                self.failure("The run files disappeared.")
                return False
            return not running
        except (OSError, Unsafe):
            self.unsafe()
        except LocalError as error:
            self.failure(str(error))
        return False

    def cleaned(self):
        try:
            with run_directory(self.root, self.folder) as directory, regular("cleaned", directory=directory):
                return not self.state.get("forced", False)
        except (OSError, LocalError):
            return False

    def leftovers(self):
        """Programs that outlived the controller. They could still control a fighter, so nothing is clean then."""
        if self.state.get("pid") is None or self.state["boot"] != self.boot:
            return
        for _ in range(20):
            members = run_members(self.job["spec"]["fight_id"], session=self.state["pid"])
            if not members:
                return
            time.sleep(0.1)
        self.state["forced"] = True
        self.save()  # Before the kill, or a worker that dies in between would later call this clean.
        for member in members:
            signal_process(*member, signal.SIGKILL)

    def make_report(self):
        self.leftovers()
        raw = private_read(self.exit_path, 32)
        code = int(raw) if raw is not None and re.fullmatch(rb"-?[0-9]+", raw) else None
        self.state["report"] = {"exit_code": code, "cleaned": self.cleaned(),
                                "unsafe": self.state.get("unsafe", False), "files": self.uploaded}
        self.save()

    def supervise(self):
        running = self.running()
        now = time.monotonic()
        if self.state["phase"] == "launching" and (not running or now >= self.scan_at):
            self.scan_output(running)
            self.scan_at = now + UPLOAD
        if running:
            if (self.stop or any(self.state.get(key) for key in ("unsafe", "stop", "stop_at", "over", "failure"))):
                self.stop_controller()
            stage = self.read_stage()
            if stage != self.stage:
                self.stage = stage
                if stage:
                    self.log(f"Controller stage is {stage}.")
        if self.state.get("phase") == "claimed" and "report" not in self.state:
            if not self.validated:
                if self.job["job_id"] in self.history["jobs"] or not valid_job(self.job, self.real, self.history["real"]):
                    self.skip("The job did not pass local validation.")
                else:
                    self.validated = True
            if self.validated and (self.stop or self.state.get("stop") or not self.can_launch()):
                self.skip("The job was stopped or expired before launch.")
        if self.state.get("over") or self.state.get("failure"):
            if not running:
                self.close(failed=bool(self.state.get("failure")))
            return
        if self.halted or time.monotonic() < self.retry_at:
            return
        if "report" in self.state:
            status, answer = self.job_request("POST", "finish", self.state["report"])
            if status == 200 and answer and answer.get("accepted") is True:
                self.close()
            elif status not in (None, 410) and not self.halted:
                error = answer.get("error") if answer else None
                if status == 409 and isinstance(error, dict) and error.get("code") == "files_differ":
                    self.failure("The referee's files differ from the finish report.")
                else:
                    self.failure("The referee rejected the finish report.")
            return
        if self.state["phase"] == "claimed" or now >= self.heartbeat_at:
            action = self.heartbeat()
            if self.state["phase"] == "claimed" and action == "continue" and not self.stop:
                self.launch()
            return
        if not running or now >= self.upload_at:
            if self.artifacts(running):
                self.make_report()
            self.upload_at = now + UPLOAD

    def run(self, minutes, once):
        idle_since = time.monotonic()
        while True:
            if self.job:
                self.supervise()
                if self.halted and not self.running():
                    if self.job:
                        self.leftovers()
                    return 1
                if self.finished:
                    if self.stop or once or self.failed:
                        return int(self.failed)
                    if self.launched:
                        idle_since = time.monotonic()
                    else:
                        self.retry_at = time.monotonic() + POLL  # Bad jobs must not keep the worker busy for ever.
                    self.finished = False
            else:
                now = time.monotonic()
                if self.stop or now - idle_since >= minutes * 60:
                    self.log("Worker stopped.")
                    return 0
                if now >= self.retry_at:
                    self.claim()
                    if self.halted:
                        return 1
                    if self.job is None and self.retry_at <= now:
                        self.retry_at = now + POLL
            time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--real", metavar="FIGHT_ID")
    args = parser.parse_args()
    if not numeric(args.minutes) or args.minutes <= 0:
        parser.error("--minutes must be positive and finite")
    if args.real is not None and not FIGHT_ID.fullmatch(args.real):
        parser.error("--real needs a valid fight ID")
    directory = ROOT / ".tools/worker"
    try:
        url, key, fly = settings(directory)
        with regular(directory / "lock", private=True, flags=os.O_RDWR | os.O_CREAT) as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("A worker is already running.", flush=True)
                return 1
            worker = Worker(ROOT, Referee(url, key, fly), real=args.real)

            def stop(*_):
                worker.stop = True

            signal.signal(signal.SIGTERM, stop)
            signal.signal(signal.SIGINT, stop)
            return worker.run(args.minutes, args.once)
    except LocalError as error:
        print(str(error), flush=True)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print("The worker could not read or save its local settings or state.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
