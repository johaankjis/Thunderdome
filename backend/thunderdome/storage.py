import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .publication import PROJECT_PATHS, line, private_text, public_data
from . import packages
from .materials import BUILTIN, SAMPLE, benchmark, contains_names
from .scoring import SCORING_VERSION, decide
from .wording import describe

ROOT = Path(__file__).resolve().parents[2]
TERMINAL = {"finished", "no_contest"}
TRANSITIONS = {
    "pending": {"running", "no_contest"},
    "running": {"grading", "no_contest"},
    "grading": {"finished", "no_contest"},
    "finished": set(),
    "no_contest": set(),
}


MIGRATIONS = {int(file.name.split("_")[0]): file for file in sorted(Path(__file__).with_name("migrations").glob("*.sql"))}


class Problem(Exception):
    def __init__(self, status, code, message, **details):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def database_path():
    return Path(os.environ.get("TD_DB") or ROOT / ".tools" / "thunderdome.sqlite3")


def empty_corner(key, tool, tool_name):
    return {
        "corner": key, "tool": tool, "tool_name": tool_name,
        "version": None, "model": None, "model_source": None, "time_ms": None,
        "timed_out": None, "exit_code": None, "lines_added": None, "lines_removed": None,
        "lines_changed": None, "patch": None, "patch_status": "none", "fouls": [], "reviews": [], "grade": None, "score": None,
    }


def sample_corner(key):
    return empty_corner(key, f"sample-{key}", f"Sample Tool {key.upper()}")


def event(kind, data, corner=None, t_ms=None, *, paths=PROJECT_PATHS):
    """A public event. Only the allowed fields of the data survive, and the text is written from those alone."""
    data = public_data(kind, data, paths)
    return {"type": kind, "data": data, "text": describe(kind, data), "corner": corner, "t_ms": t_ms}


def start_event(limit_ms):
    return event("fight_start", {"limit_ms": limit_ms}, t_ms=0)


def public_event(entry, paths=PROJECT_PATHS):
    """The public form of a private step or of a saved event, however old it is."""
    return {**entry, **event(entry["type"], entry["data"], entry["corner"], entry["t_ms"], paths=paths)}


def public_corner(corner):
    """What is shown of a saved corner. Older versions altered patches, so one without a status is not shown."""
    corner.setdefault("reviews", [])
    if "patch_status" not in corner:
        corner["patch_status"] = "withheld" if corner.get("patch") else "none"
    if corner["patch_status"] != "published":
        corner["patch"] = None
    for found in (*corner.get("fouls", ()), *corner["reviews"]):
        found.update({name: line(found[name]) for name in ("evidence", "note") if name in found})
    return corner


def require_public(*texts):
    """Refuse the owner's own text instead of changing it."""
    if any(text is not None and private_text(text) for text in texts):
        raise Problem(422, "private_text", "This text looks like it holds a login, an email address or a home folder. "
                                           "Take that out and try again")


def no_contest_event(reason):
    return event("no_contest", {"reason": reason})


def open_reviews(corner):
    """The questions about a fix that still count. A fix that fails anyway needs no ruling."""
    if not (corner["grade"] or {}).get("valid"):
        return []
    return [review for review in corner["reviews"] if review["ruling"] is None]


def needs_review(corners):
    return any(open_reviews(corner) for corner in corners.values())


class Database:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, *, write=False):
        db = self.connect()
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = self.connect()
        try:
            db.execute("PRAGMA journal_mode = WAL")
        finally:
            db.close()
        with self.transaction(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > max(MIGRATIONS):
                raise RuntimeError("This database was made by a newer version of Thunderdome. Use that version, "
                                   "or restore the backup from before its upgrade.")
            for number, file in MIGRATIONS.items():
                if number <= version:
                    continue
                statement = ""
                for line in file.read_text().splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        db.execute(statement)
                        statement = ""
                db.execute(f"PRAGMA user_version = {number}")

    @staticmethod
    def bug(db, bug_id):
        row = db.execute("SELECT * FROM bugs WHERE id = ?", (bug_id,)).fetchone()
        if row is None:
            raise Problem(404, "not_found", "No bug with that ID")
        return dict(row)

    @staticmethod
    def insert_bug(db, bug, *, existing_ok=False):
        conflict = " ON CONFLICT(id) DO NOTHING" if existing_ok else ""
        db.execute("INSERT INTO bugs (id, title, type, report) VALUES (:id, :title, :type, :report)" + conflict, bug)

    def create_bug(self, fields):
        require_public(fields["title"], fields["report"])
        bug = {"id": f"b_{uuid4().hex}", **fields}
        with self.transaction(write=True) as db:
            self.insert_bug(db, bug)
        return bug

    @staticmethod
    def insert_pending(db, fight):
        db.execute(
            """INSERT INTO fights (id, bug_id, kind, status, limit_ms, created_at, standin, requested_tools)
               VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)""",
            (fight["id"], fight["bug"]["id"], fight["kind"], fight["limit_ms"], fight["created_at"],
             json.dumps(fight["standin"]) if fight.get("standin") else None,
             json.dumps(fight["requested_tools"]) if fight.get("requested_tools") else None),
        )
        db.executemany(
            "INSERT INTO corners (fight_id, corner, data) VALUES (?, ?, ?)",
            [(fight["id"], key, json.dumps(corner)) for key, corner in fight["corners"].items()],
        )

    def create_fight(self, fields):
        require_public(*(fields[key][name] for key in ("a", "b") for name in ("tool", "tool_name")))
        with self.transaction(write=True) as db:
            kind = fields["kind"]
            corners = {
                key: sample_corner(key) if kind == "sample" else empty_corner(key, **fields[key])
                for key in ("a", "b")
            }
            fight = {
                "id": f"f_{uuid4().hex}", "kind": kind, "limit_ms": fields["limit_ms"],
                "bug": self.bug(db, fields["bug_id"]), "created_at": now(), "corners": corners,
                "standin": fields.get("standin"),
                "requested_tools": {key: fields[key]["tool"] for key in corners} if kind == "sample" else None,
            }
            self.insert_pending(db, fight)
            return self.fight(db, fight["id"])

    @staticmethod
    def require_fight(db, fight_id):
        row = db.execute("SELECT * FROM fights WHERE id = ?", (fight_id,)).fetchone()
        if row is None:
            raise Problem(404, "not_found", "No fight with that ID")
        return row

    def fight(self, db, fight_id, *, summary=False):
        return self.materialize(db, self.require_fight(db, fight_id), summary=summary)

    def materialize(self, db, row, *, summary=False):
        fight = {key: row[key] for key in (
            "id", "kind", "status", "limit_ms", "created_at", "started_at", "ended_at",
            "scoring_version", "decision", "no_contest_reason", "no_contest_code", "stage", "bug_id",
        )}
        fight["bug"] = self.bug(db, fight.pop("bug_id"))
        if summary:
            fight["bug"]["report"] = None
        fight["no_contest_reason"] = line(fight["no_contest_reason"])
        fight["decision"] = json.loads(fight["decision"]) if fight["decision"] else None
        fight["corners"] = {}
        for corner in db.execute("SELECT corner, data FROM corners WHERE fight_id = ? ORDER BY corner", (row["id"],)):
            data = public_corner(json.loads(corner["data"]))
            if summary:
                data["patch"] = None
            fight["corners"][corner["corner"]] = data
        return fight

    @staticmethod
    def active(db):
        return db.execute("SELECT * FROM fights WHERE stage IS NOT NULL").fetchone()

    @staticmethod
    def open_job(db):
        return db.execute(
            "SELECT * FROM jobs WHERE state IN ('queued', 'claimed', 'reported')"
        ).fetchone()

    @staticmethod
    def close_job(db, job_id):
        db.execute("UPDATE jobs SET state = 'closed' WHERE job_id = ?", (job_id,))

    @staticmethod
    def save_corners(db, fight_id, corners):
        db.executemany(
            "UPDATE corners SET data = ? WHERE fight_id = ? AND corner = ?",
            [(json.dumps(value), fight_id, key) for key, value in corners.items()],
        )

    def list_fights(self, db, kind=None, status=None, limit=None, *, summary=False):
        conditions, args = [], []
        for column, value in (("kind", kind), ("status", status)):
            if value is not None:
                conditions.append(f"{column} = ?")
                args.append(value)
        query = "SELECT * FROM fights"
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC, rowid DESC"
        if limit is not None:
            query += " LIMIT ?"
            args.append(limit)
        return [self.materialize(db, row, summary=summary) for row in db.execute(query, args)]

    @staticmethod
    def event_paths(db, fight_id, *, replay=False):
        row = db.execute("SELECT bug_id FROM fights WHERE id = ?", (fight_id,)).fetchone()
        if row is None or row["bug_id"] in {BUILTIN, SAMPLE}:
            return PROJECT_PATHS
        try:
            return benchmark(row["bug_id"]).public_paths
        except (OSError, ValueError):
            # Older replays used the tabsplit allowlist even for owner-created bug IDs.
            # New private benchmark paths were already removed when the events were saved.
            return PROJECT_PATHS if replay else frozenset()

    @staticmethod
    def append_events(db, fight_id, events):
        index = db.execute("SELECT MAX(id) FROM events WHERE fight_id = ?", (fight_id,)).fetchone()[0] or 0
        paths = Database.event_paths(db, fight_id) if any(
            entry["type"] in {"file_read", "file_edit"} for entry in events) else PROJECT_PATHS
        for i, entry in enumerate(events, start=index + 1):
            if public_event(entry, paths) != entry:
                raise ValueError("Only public events can be saved")
            data = {**entry, "fight_id": fight_id, "id": i}
            db.execute("INSERT INTO events VALUES (?, ?, ?)", (fight_id, i, json.dumps(data)))

    @staticmethod
    def events(db, fight_id, after=0, *, limit=-1):
        if after >= 2**63 - 1:
            return []
        rows = db.execute(
            "SELECT data FROM events WHERE fight_id = ? AND id > ? ORDER BY id LIMIT ?",
            (fight_id, after, limit),
        )
        # Events saved by older versions can hold raw commands and messages. They are kept, but never sent.
        entries = [json.loads(row["data"]) for row in rows]
        paths = Database.event_paths(db, fight_id, replay=True) if any(
            entry["type"] in {"file_read", "file_edit"} for entry in entries) else PROJECT_PATHS
        return [public_event(entry, paths) for entry in entries]

    def transition(self, db, fight_id, target, *, at=None, reason=None, decision=None,
                   scoring_version=None, events=None, recorded=False, no_contest_code=None):
        row = self.require_fight(db, fight_id)
        current = row["status"]
        if current in TERMINAL:
            raise Problem(409, "already_over", "This fight has already ended")
        if target not in TRANSITIONS[current]:
            raise Problem(409, "invalid_transition", f"A {current} fight cannot become {target}")
        at = at if recorded else at or now()
        if target == "running":
            db.execute("UPDATE fights SET status = ?, started_at = ? WHERE id = ?", (target, at, fight_id))
            if events is None:
                events = [start_event(row["limit_ms"])]
        elif target in TERMINAL:
            if target == "finished" and row["kind"] != "experiment" and needs_review(self.materialize(db, row)["corners"]):
                raise Problem(409, "needs_review", "This fight needs a ruling before it can be decided")
            db.execute(
                """UPDATE fights SET status = ?, ended_at = ?, decision = ?,
                   no_contest_reason = ?, scoring_version = ?, no_contest_code = ?, stage = NULL,
                   referee_pid = NULL, referee_start = NULL, controller_pid = NULL, controller_start = NULL,
                   stop_code = NULL, stopped_at = NULL WHERE id = ?""",
                (target, at, json.dumps(decision) if decision else None, reason, scoring_version,
                 (no_contest_code or "other") if target == "no_contest" else None, fight_id),
            )
            if target == "no_contest" and no_contest_code == "unsafe_output":
                self.hold_exports(db, fight_id)
            if target == "no_contest" and events is None:
                events = [no_contest_event(reason)]
        else:
            db.execute("UPDATE fights SET status = ? WHERE id = ?", (target, fight_id))
        self.append_events(db, fight_id, events or ())
        if target == "finished" and row["kind"] != "sample":
            packages.approve(self, db, fight_id)

    @staticmethod
    def hold_exports(db, fight_id):
        """Stop every export, because something private may have come out. Only the owner can lift this."""
        db.execute("INSERT INTO export_holds (fight_id, since) VALUES (?, ?) ON CONFLICT(fight_id) DO NOTHING",
                   (fight_id, now()))

    def wait_for_review(self, db, fight_id, events):
        """Free the ring, but leave the fight open until a person has ruled."""
        self.append_events(db, fight_id, events)
        db.execute(
            """UPDATE fights SET stage = NULL, referee_pid = NULL, referee_start = NULL, controller_pid = NULL,
               controller_start = NULL, stop_code = NULL, stopped_at = NULL WHERE id = ?""", (fight_id,))

    @staticmethod
    def save_patches(db, fight_id, digests):
        """Record which patches were inspected and graded. That can never be changed again."""
        db.executemany("INSERT INTO fight_patches (fight_id, corner, sha256) VALUES (?, ?, ?)",
                       [(fight_id, key, digest) for key, digest in digests.items()])

    @staticmethod
    def rulings(db, fight_id):
        return [dict(row) for row in db.execute(
            """SELECT corner, review, code, ruling, note, patch_sha256, ruled_at FROM rulings
               WHERE fight_id = ? ORDER BY ruled_at, corner, review""", (fight_id,))]

    @staticmethod
    def reviewed_patch(db, fight_id, key, patches):
        """(contents, SHA-256) of the exact patch that was graded. Refuses when it is gone or is not the same any more."""
        row = db.execute("SELECT sha256 FROM fight_patches WHERE fight_id = ? AND corner = ?", (fight_id, key)).fetchone()
        contents = patches.original_patch(fight_id, key) if row else None
        if contents is None:
            raise Problem(409, "patch_unavailable", "This server does not have the patch that was graded, so nobody can rule "
                                                    "on it. Mark the fight as a no contest")
        if sha256(contents).hexdigest() != row["sha256"]:
            raise Problem(409, "patch_changed", "The patch is not the one that was graded, so no ruling counts for it. "
                                                "Mark the fight as a no contest")
        return contents, row["sha256"]

    def rulings_hold(self, db, fight_id, corners, patches):
        """Every ruling so far must still be about the patch that is there."""
        made = {(item["corner"], item["review"]): item for item in self.rulings(db, fight_id)}
        for key, corner in corners.items():
            for index, review in enumerate(corner["reviews"]):
                if review["ruling"] is None:
                    continue
                _, digest = self.reviewed_patch(db, fight_id, key, patches)
                item = made.get((key, index))
                if item is None or (item["patch_sha256"], item["ruling"], item["code"]) != (digest, review["ruling"], review["code"]):
                    raise Problem(409, "patch_changed", "An earlier ruling is not about this patch, so the fight cannot be "
                                                        "decided. Mark it as a no contest")

    def rule(self, db, fight_id, key, index, ruling, note, patch_sha256, patches):
        """Record one ruling about one exact patch. The code decides the fight once nothing is left to judge.

        A ruling only says whether a fix may count. It cannot make a fix valid that failed, and it never sets a score.
        """
        row = self.require_fight(db, fight_id)
        fight = self.materialize(db, row)
        corners = fight["corners"]
        if row["status"] != "grading" or row["stage"] is not None or not needs_review(corners):
            raise Problem(409, "not_waiting", "This fight is not waiting for a review")
        if db.execute("SELECT 1 FROM export_holds WHERE fight_id = ? AND lifted_at IS NULL", (fight_id,)).fetchone():
            raise Problem(409, "quarantined", "This fight may hold something private. Check that first")
        corner = corners[key]
        if index >= len(corner["reviews"]):
            raise Problem(404, "not_found", "No review with that number")
        require_public(note)
        if note is not None:
            try:
                bug = benchmark(row["bug_id"])
            except (OSError, ValueError, RuntimeError):
                bug = None
            if bug is not None and bug.bug["id"] != BUILTIN and contains_names(note, bug.private):
                raise Problem(422, "private_text", "This note mentions a hidden test")
        review = corner["reviews"][index]
        if review not in open_reviews(corner):
            raise Problem(409, "already_ruled", "This review no longer needs a ruling")
        _, digest = self.reviewed_patch(db, fight_id, key, patches)
        if patch_sha256 != digest:
            raise Problem(409, "patch_changed", "This ruling is about another patch. Load the changes again")
        self.rulings_hold(db, fight_id, corners, patches)
        db.execute("INSERT INTO rulings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (fight_id, key, index, review["code"], ruling, note, digest, now()))
        review.update(ruling=ruling, note=note)
        foul = {name: review[name] for name in ("code", "evidence")}
        events = [event("ruling", dict(review), key)]
        if ruling == "foul":
            corner["fouls"].append(foul)
            corner["grade"]["valid"] = False
            corner["grade"]["invalid_reasons"].append("foul")
            events.append(event("foul", foul, key))
        if needs_review(corners):
            self.append_events(db, fight_id, events)
            self.save_corners(db, fight_id, corners)
        else:
            decision, scores = decide(fight["kind"], corners)
            for scored, score in scores.items():
                corners[scored]["score"] = score
            self.save_corners(db, fight_id, corners)
            events.append(event("decision", {k: v for k, v in decision.items() if k != "reason_code"}))
            self.transition(db, fight_id, "finished", decision=decision, scoring_version=SCORING_VERSION,
                            events=events)

    def import_replay(self, fight, events):
        fight_id = fight["id"]
        with self.transaction(write=True) as db:
            if db.execute("SELECT 1 FROM fights WHERE id = ?", (fight_id,)).fetchone():
                return False
            self.insert_bug(db, fight["bug"], existing_ok=True)
            if self.bug(db, fight["bug"]["id"]) != fight["bug"]:
                raise ValueError("Recording bug does not match the stored bug")
            self.insert_pending(db, fight)
            self.save_patches(db, fight_id, fight.get("patches", {}))
            status = fight["status"]
            if status in ("finished", "grading") or fight["started_at"] is not None:
                self.transition(db, fight_id, "running", at=fight["started_at"], events=[], recorded=True)
            if status in ("finished", "grading"):
                self.transition(db, fight_id, "grading", events=events if status == "grading" else None)
            if status == "grading":
                return True
            self.transition(
                db, fight_id, status, at=fight["ended_at"], reason=fight["no_contest_reason"],
                decision=fight["decision"], scoring_version=fight["scoring_version"],
                events=events, recorded=True, no_contest_code=fight.get("no_contest_code"),
            )
        return True
