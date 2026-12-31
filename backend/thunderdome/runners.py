import json
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Protocol

from .grades import grade_fix, own_suite, report_counts
from .log_events import (
    PROJECT, claude_events, codex_events, integer, json_lines, merge_corners, object_value,
)
from .live_results import REASONS, no_contest_code, unsafe_reason
from .inspection import inspect
from .materials import BUILTIN, EXPERIMENT, contains_names, recording_benchmark
from .patches import applies_to_fixture, line_counts, parse_patch
from .publication import MAX_ARTIFACT, MAX_LOG, PROJECT_PATHS, private_text, public_patch, safe_to_publish, scan
from .scoring import SCORING_VERSION, decide
from .storage import (
    empty_corner, event, needs_review, no_contest_event, now, sample_corner, start_event,
)

CANDIDATE_FAILURES = {"patch does not apply", "the fix stops the tests from reporting"}
TOOLS = {"a": ("claude", "Claude Code"), "b": ("codex", "Codex")}


class FightRunner(Protocol):
    def run(self, fight_id: str) -> tuple[dict, list[dict]]: ...


# Everything a fighter can write into. A login in any of these stops the publication of the whole fight.
SCANNED = ("events-*.jsonl", "stderr-*.txt", "patch-*.diff", "models-*.json", "version-*.txt", "tests-*.txt", "result.json")
SESSION_FIELDS = ("session_id", "sessionId", "thread_id", "threadId")


class TooLarge(ValueError):
    pass


def read_bytes(path, *, max_bytes=MAX_ARTIFACT):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open("rb") as source:
            data = source.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise TooLarge("Recording artifact exceeded the size limit")
        return data
    except FileNotFoundError:
        return None


def read_text(path, *, max_bytes=MAX_ARTIFACT):
    data = read_bytes(path, max_bytes=max_bytes)
    return None if data is None else data.decode("utf-8", errors="replace")


def unsafe_folder(directory):
    """Whether anything a fighter wrote looks like a login or cannot be checked, or the controller said so."""
    paths = [path for pattern in SCANNED for path in directory.glob(pattern)]
    try:
        return (any(path.is_symlink() or not path.is_file() for path in paths) or scan(paths)
                or unsafe_reason(read_json(directory / "result.json")))
    except (OSError, ValueError):
        return True


def read_json(path, *, max_bytes=MAX_ARTIFACT):
    data = read_text(path, max_bytes=max_bytes)
    try:
        return json.loads(data or "")
    except (ValueError, RecursionError):
        return None


def model_fields(metadata, saved):
    for source, names in (
        ("confirmed", metadata.get("models_used")),
        ("requested", [metadata.get("model_selected")]),
        ("requested", metadata.get("models_requested")),
        ("requested", list(reversed(saved)) if isinstance(saved, list) else []),
    ):
        if isinstance(names, list):
            model = next((name for name in names if isinstance(name, str)
                          and re.fullmatch(r"[\w.:/\[\]-]{1,80}", name)), None)
            if model is not None:
                return model, source
    return None, None


def timestamp(milliseconds):
    try:
        return (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=milliseconds)).isoformat(
            timespec="milliseconds",
        ).replace("+00:00", "Z")
    except OverflowError:
        return None



def start_ms(timing):
    value = integer(timing.get("start_ms"))
    return value if value is not None and timestamp(value) is not None else None


def private_session_ids(item):
    # Codex's thread.started uses thread_id. Both formats can also add IDs to later records.
    return {value for field in SESSION_FIELDS
            if isinstance(value := item.get(field), str) and len(value) >= 4}


def public_step(step, paths=PROJECT_PATHS):
    return event(step["type"], step["data"], step["corner"], step["t_ms"], paths=paths)


def folder_date(name):
    try:
        return datetime.strptime(name, "%Y%m%dT%H%M%SZ").strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def terminal_event(key, corner, delay):
    duration, code = corner["time_ms"], corner["exit_code"]
    if duration is None or (code is None and corner["timed_out"] is not True):
        return []
    kind = "timeout" if corner["timed_out"] else "crash" if code else "finished"
    return [event(kind, {"time_ms": duration, "exit_code": code}, key,
                  None if delay is None else delay + duration)]


class RecordedRun:
    def __init__(self, directory, *, official=False):
        self.directory = directory
        self.official = official

    @property
    def fight_id(self):
        name = self.directory.resolve().name
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or private_text(name):
            raise ValueError("Run folder name must be a valid fight ID suffix")
        return f"f_{name}"

    def run(self, fight_id, *, live=None):
        meta = object_value(read_json(self.directory / "meta.json"))
        result = object_value(read_json(self.directory / "result.json"))
        mode = meta.get("mode")
        seconds = integer(meta.get("limit_s"))
        limit = integer(meta.get("limit_ms"))
        if limit is None and seconds is not None:
            limit = seconds * 1000
        if mode not in ("real", "standin") or limit is None or not 1000 <= limit <= 600000:
            raise ValueError("Invalid recording metadata")
        outcome = result.get("outcome")
        if outcome not in ("graded", "no contest"):
            raise ValueError("Invalid recording outcome")
        # A live fight was checked before any of it was published.
        unsafe = live is None and unsafe_folder(self.directory)
        if unsafe:
            reasons = result.get("no_contest_reasons")
            result = {**result, "no_contest_reasons": [
                *(reasons if isinstance(reasons, list) else []), "token-like text in restricted run artifacts"]}
            outcome = "no contest"
        kind = "sample" if mode == "standin" else "official" if self.official else "experiment"

        bug = recording_benchmark(meta)
        logs = {}
        private = set(bug.private)
        if live is None:
            for key in () if unsafe else TOOLS:  # Nothing of an unsafe log is used, and it can be too large to read.
                log = list(json_lines(read_text(self.directory / f"events-{key}.jsonl", max_bytes=MAX_LOG) or ""))
                logs[key] = log
                for item in log:
                    private.update(private_session_ids(item))
        else:
            if (live.mode != mode or live.limit_ms != limit or live.bug.bug["id"] != bug.bug["id"]
                    or live.bug.sha256 != bug.sha256):
                raise ValueError("Recording metadata does not match the fight")
            private.update(live.private)
        timings = {key: object_value(result.get(key)) | object_value(read_json(self.directory / f"time-{key}.json"))
                   for key in TOOLS}
        starts = [start for timing in timings.values() if (start := start_ms(timing)) is not None]
        opening_ms = min(starts, default=None) if live is None else live.opening_ms
        corners, streams, digests = {}, [], {}
        for key in TOOLS:
            corners[key], stream = self.read_corner(
                key, kind, result, timings[key], opening_ms, [] if unsafe else logs.get(key), bug, private,
                live.steps[key] if live else None, graded=outcome == "graded", unsafe=unsafe, digests=digests,
            )
            streams.append(stream)

        start = timestamp(opening_ms) if opening_ms is not None else None
        created = folder_date(self.directory.resolve().name) or start or now()
        opening = start_event(limit)
        if start is None:
            opening["t_ms"] = None
        if live is None:
            fought = start is not None or any(
                stream or corners[key]["time_ms"] is not None for key, stream in zip(TOOLS, streams))
            events = [opening] * fought + list(merge_corners(streams))
        else:
            events = list(merge_corners(stream[live.published[key]:] for key, stream in zip(TOOLS, streams)))
        for key, corner in corners.items():
            if grade := corner["grade"]:
                events.append(event("grade", {k: v for k, v in grade.items() if k != "applied"}, key))
        for key, corner in corners.items():
            for foul in corner["fouls"]:
                events.append(event("foul", foul, key))
            for review in corner["reviews"]:
                events.append(event("review", {name: review[name] for name in ("code", "evidence")}, key))

        reason = code = decision = version = None
        if outcome == "no contest":
            code = no_contest_code(result)
            reason = REASONS[code]
        elif any(corner["grade"] is None for corner in corners.values()):
            reason, code = REASONS["grading_failed"], "grading_failed"
        elif kind != "experiment" and any(
            c["grade"]["valid"] and c["time_ms"] is None for c in corners.values()
        ):
            reason, code = "The recording is missing the time of a valid fix.", "other"
        status = "finished"
        if reason:
            status = "no_contest"
            events.append(no_contest_event(reason))
        elif kind != "experiment" and needs_review(corners):
            status = "grading"  # A person has to judge something before the code can decide.
        else:
            decision, scores = decide(kind, corners)
            version = None if kind == "experiment" else SCORING_VERSION
            for key, score in scores.items():
                corners[key]["score"] = score
            events.append(event("decision", {k: v for k, v in decision.items() if k != "reason_code"}))
        fight = {
            "id": fight_id, "kind": kind, "status": status,
            "bug": bug.bug, "limit_ms": limit, "created_at": created,
            "started_at": start, "ended_at": None, "scoring_version": version, "corners": corners,
            "decision": decision, "no_contest_reason": reason,
            "no_contest_code": code if reason else None,
            "patches": digests,  # Never shown: a digest could confirm a guess about a patch that is withheld.
        }
        return fight, events

    def read_corner(self, key, kind, result, timing, opening_ms, log, bug, private, live_steps=None,
                    *, graded, unsafe, digests):
        visible, hidden = bug.visible, bug.hidden
        corner = sample_corner(key) if kind == "sample" else empty_corner(key, *TOOLS[key])
        metadata = object_value(result.get(key))
        start = start_ms(timing)
        duration, code = (integer(timing.get(field)) for field in ("ms", "exit"))
        duration = duration if duration is not None and duration >= 0 else None
        timed_out = timing.get("timed_out")
        try:
            version_text, saved = ("", None) if unsafe else (
                read_text(self.directory / f"version-{key}.txt") or "", read_json(self.directory / f"models-{key}.json"))
        except TooLarge:
            version_text, saved = "", None  # No real list of models is that long.
        version = re.search(r"(?<![\w.])\d+\.\d+(?:\.\d+)+(?![\w.])", version_text)
        model, source = model_fields(metadata, saved)
        corner.update(
            time_ms=duration, exit_code=code, timed_out=timed_out if type(timed_out) is bool else None,
            version=version[0] if version else None,
            model=model if model and safe_to_publish(model, private) else None,
            model_source=source if model and safe_to_publish(model, private) else None,
        )
        if live_steps is None:
            cwd = next(
                (item["cwd"].rstrip("/") for item in log if item.get("type") == "system"
                 and item.get("subtype") == "init" and isinstance(item.get("cwd"), str)),
                PROJECT,
            )
            stream = list(claude_events(log, key, cwd, opening_ms, start, duration) if key == "a"
                          else codex_events(log, key, cwd))
        else:
            stream = live_steps
        commands = [{**entry["data"], "ran": entry.get("ran"), "attempt_shown": entry.get("attempt_shown")}
                    for entry in stream if entry["type"] == "command"]
        stream = [public_step(entry, bug.public_paths) for entry in stream]
        delay = start - opening_ms if start is not None and opening_ms is not None and start >= opening_ms else None
        stream += terminal_event(key, corner, delay)
        if unsafe:
            return corner, stream
        path = self.directory / f"patch-{key}.diff"
        try:
            patch, too_large = read_bytes(path), False
        except TooLarge:
            patch, too_large = b"", True
        report = read_json(self.directory / f"grade-{key}.json")
        if patch is not None and not too_large:
            digests[key] = sha256(patch).hexdigest()
        fouls = reviews = []
        if patch is not None or report is not None or graded:
            collected = patch is not None
            text = (patch or b"").decode("utf-8", "surrogateescape")
            try:
                if too_large:
                    raise ValueError("The patch is too large")
                changes = parse_patch(text)
                applied = collected and applies_to_fixture(changes, bug.fixture)
                counted = collected
            except (ValueError, IndexError):
                # Only the fighter chose what is in it, so an odd patch is a bad fix and not a no contest.
                text, changes, applied, counted = "", [], False, False
            refusal = object_value(report).get("reason") if object_value(report).get("grade") == "fail" else None
            if refusal == "patch does not apply":
                applied = False
            (_, hidden_count), usable = report_counts(report, visible, hidden)
            added, removed = line_counts(changes)
            fouls, reviews = inspect(
                text, commands, baseline=bug.fixture,
                hidden_failed=hidden_count["passed"] < hidden_count["total"] if usable else None,
                own_suite=own_suite(report, visible))
            corner.update(
                lines_added=added if counted else None,
                lines_removed=removed if counted else None,
                lines_changed=added + removed if counted else None,
            )
            corner["patch"], corner["patch_status"] = public_patch(patch, private) if counted or not collected else (None, "withheld")
            if not bug.publish_code:
                corner["patch"], corner["patch_status"] = None, "withheld"
            # A missing or impossible report is our failure, not the fighter's. The grader says so when
            # a fix does not apply or when the fix itself keeps the tests from reporting.
            if not graded or collected and (usable or refusal in CANDIDATE_FAILURES or not applied and object_value(report)):
                corner["grade"] = grade_fix(report=report, visible=visible, hidden=hidden, applied=applied,
                                            lines=added + removed if counted else None, fouls=fouls)
        elif commands:
            fouls, reviews = inspect("", commands, baseline=bug.fixture)
        if bug.bug["id"] != BUILTIN:
            unavailable = PROJECT_PATHS - bug.public_paths - {"."}
            for finding in (*fouls, *reviews):
                if not bug.publish_code or contains_names(finding["evidence"], bug.private | unavailable):
                    finding["evidence"] = "See the private fight evidence."
        corner["fouls"] = fouls
        corner["reviews"] = [] if fouls else [{**review, "ruling": None, "note": None} for review in reviews]
        return corner, stream


def import_recording(database, runner: FightRunner, fight_id):
    with database.transaction() as db:
        if db.execute("SELECT 1 FROM fights WHERE id = ?", (fight_id,)).fetchone():
            return False
    return database.import_replay(*runner.run(fight_id))
