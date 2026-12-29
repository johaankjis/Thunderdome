import json
import re
from datetime import UTC, datetime, timedelta
from typing import Protocol

from .grades import grade_fix, inventory
from .log_events import (
    PROJECT, claude_events, codex_events, integer, json_lines, merge_corners, object_value,
)
from .patches import applies_to_fixture, fouls_in, line_counts, parse_patch
from .redaction import redact, redact_patch
from .scoring import SCORING_VERSION, decide
from .storage import (
    ROOT, Problem, empty_corner, event, no_contest_event, now, sample_corner, start_event,
)

EXPERIMENT = ROOT / "scripts" / "experiments" / "0b3"
TOOLS = {"a": ("claude", "Claude Code"), "b": ("codex", "Codex")}


class FightRunner(Protocol):
    def run(self, fight_id: str) -> tuple[dict, list[dict]]: ...


class LiveController:
    def __init__(self, enabled):
        self.enabled = enabled

    def run(self, fight_id):
        if not self.enabled:
            raise Problem(409, "live_fights_disabled", "Live fights are disabled")
        raise Problem(501, "not_implemented", "Live fights are not implemented")


def read_text(path):
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


def read_json(path):
    try:
        return json.loads(read_text(path) or "")
    except ValueError:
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
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or redact(name) != name:
            raise ValueError("Run folder name must be a valid fight ID suffix")
        return f"f_{name}"

    def run(self, fight_id):
        meta = object_value(read_json(self.directory / "meta.json"))
        result = object_value(read_json(self.directory / "result.json"))
        mode, limit = meta.get("mode"), integer(meta.get("limit_s"))
        if mode not in ("real", "standin") or limit is None or not 1 <= limit <= 600:
            raise ValueError("Invalid recording metadata")
        outcome = result.get("outcome")
        if outcome not in ("graded", "no contest"):
            raise ValueError("Invalid recording outcome")
        kind = "sample" if mode == "standin" else "official" if self.official else "experiment"

        visible = inventory(EXPERIMENT / "fixture" / "tests")
        hidden = inventory(EXPERIMENT / "hidden")
        logs = {key: list(json_lines(read_text(self.directory / f"events-{key}.jsonl") or ""))
                for key in TOOLS}
        private = set(hidden) | {f"{module}.py" for module, _ in hidden.values()}
        for log in logs.values():
            for item in log:
                for field in ("session_id", "sessionId", "thread_id", "threadId"):
                    value = item.get(field)
                    if isinstance(value, str) and len(value) >= 4:
                        private.add(value)
        private = sorted(private, key=lambda value: (-len(value), value))

        timings = {key: object_value(result.get(key)) | object_value(read_json(self.directory / f"time-{key}.json"))
                   for key in TOOLS}
        starts = [start for timing in timings.values() if (start := integer(timing.get("start_ms"))) is not None]
        opening_ms = min(starts, default=None)
        corners, streams = {}, []
        for key in TOOLS:
            corners[key], stream = self.read_corner(
                key, kind, result, timings[key], opening_ms, logs[key], visible, hidden, private,
            )
            streams.append(stream)

        start = timestamp(opening_ms) if starts else None
        created = folder_date(self.directory.resolve().name) or start or now()
        opening = start_event(limit * 1000)
        if start is None:
            opening["t_ms"] = None
        events = [opening, *merge_corners(streams)]
        for key, corner in corners.items():
            if grade := corner["grade"]:
                events.append(event("grade", {k: v for k, v in grade.items() if k != "applied"}, key))
        for key, corner in corners.items():
            for foul in corner["fouls"]:
                events.append(event("foul", foul, key))

        reason = decision = version = None
        if outcome == "no contest":
            reasons = result.get("no_contest_reasons")
            if isinstance(reasons, list):
                reason = "; ".join(redact(r, private) for r in reasons if isinstance(r, str) and r.strip())
            reason = reason or "The recording ended in a no contest."
        elif kind != "experiment" and all(c["grade"]["valid"] for c in corners.values()) and any(
            c["time_ms"] is None for c in corners.values()
        ):
            reason = "The recording is missing the timing needed to score both fixes."
        if reason:
            events.append(no_contest_event(reason))
        else:
            decision, scores = decide(kind, corners)
            version = None if kind == "experiment" else SCORING_VERSION
            for key, score in scores.items():
                corners[key]["score"] = score
            events.append(event("decision", {k: v for k, v in decision.items() if k != "reason_code"}))
        bug = {
            "id": "b_tabsplit", "type": "python", "title": "Splitting a bill loses money",
            "report": redact((EXPERIMENT / "BUG.md").read_text(), private),
        }
        fight = {
            "id": fight_id, "kind": kind, "status": "no_contest" if reason else "finished",
            "bug": bug, "limit_ms": limit * 1000, "created_at": created,
            "started_at": start, "ended_at": None, "scoring_version": version, "corners": corners,
            "decision": decision, "no_contest_reason": reason,
        }
        return fight, events

    def read_corner(self, key, kind, result, timing, opening_ms, log, visible, hidden, private):
        corner = sample_corner(key) if kind == "sample" else empty_corner(key, *TOOLS[key])
        metadata = object_value(result.get(key))
        start, duration, code = (integer(timing.get(field)) for field in ("start_ms", "ms", "exit"))
        duration = duration if duration is not None and duration >= 0 else None
        timed_out = timing.get("timed_out")
        version_text = read_text(self.directory / f"version-{key}.txt") or ""
        version = re.search(r"(?<![\w.])\d+\.\d+(?:\.\d+)+(?![\w.])", version_text)
        model, source = model_fields(metadata, read_json(self.directory / f"models-{key}.json"))
        corner.update(
            time_ms=duration, exit_code=code, timed_out=timed_out if type(timed_out) is bool else None,
            version=version[0] if version else None, model=redact(model, private), model_source=source,
        )
        cwd = next(
            (item["cwd"].rstrip("/") for item in log if item.get("type") == "system"
             and item.get("subtype") == "init" and isinstance(item.get("cwd"), str)),
            PROJECT,
        )
        stream = list(claude_events(log, key, cwd, opening_ms, start, duration) if key == "a" else codex_events(log, key, cwd))
        commands = [e["data"]["command"] for e in stream if e["type"] == "command"]
        # Redact the data first: shortening a line could cut a secret below what the patterns catch.
        stream = [event(e["type"], redact(e["data"], private), key, e["t_ms"]) for e in stream]
        stream += terminal_event(key, corner, None if start is None else start - opening_ms)
        patch = read_text(self.directory / f"patch-{key}.diff")
        report = read_json(self.directory / f"grade-{key}.json")
        if patch is not None or report is not None or result["outcome"] != "no contest":
            try:
                changes = parse_patch(patch or "")
                applied = patch is not None and applies_to_fixture(changes, EXPERIMENT / "fixture")
            except (ValueError, IndexError):
                changes, applied = [], False
            if object_value(report).get("reason") == "patch does not apply":
                applied = False
            added, removed = line_counts(changes)
            fouls = fouls_in(changes, commands)
            corner.update(
                lines_added=added if patch is not None else None,
                lines_removed=removed if patch is not None else None,
                lines_changed=added + removed if patch is not None else None,
                patch=redact_patch(patch, private), fouls=redact(fouls, private),
                grade=grade_fix(report=report, visible=visible, hidden=hidden, applied=applied,
                                lines=added + removed, fouls=fouls),
            )
        elif commands:
            corner["fouls"] = redact(fouls_in([], commands), private)
        return corner, stream


def import_recording(database, runner: FightRunner, fight_id):
    with database.transaction() as db:
        if db.execute("SELECT 1 FROM fights WHERE id = ?", (fight_id,)).fetchone():
            return False
    return database.import_replay(*runner.run(fight_id))
