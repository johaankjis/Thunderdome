"""Build the files that may be exported, check them, and save exactly those bytes as approved."""
import json
import logging
import re
from hashlib import sha256

from .materials import benchmark, contains_names, private_names
from .publication import private_text, public_data, safe_to_publish

LOG = logging.getLogger(__name__)
FILES = ("bug.md", "patch-a.diff", "patch-b.diff", "grades.json", "events.jsonl", "decision.json", "manifest.json")
HIDDEN_PATH = re.compile(r"(?i)(?:\btest_hidden_\w+|\bhidden[/\\]test_[\w.]+)")


class NotApproved(Exception):
    pass


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def package(fight, events):
    """The export of one finished fight. Refuses unless every part is public and holds no hidden test name."""
    try:
        bug = benchmark(fight["bug"]["id"])
    except (OSError, ValueError, RuntimeError):
        raise NotApproved("The fight's benchmark is unavailable") from None
    hidden = bug.hidden
    if not hidden:
        raise NotApproved("The hidden tests are not on this machine, so nothing can be checked against them")
    if fight["status"] != "finished" or fight["kind"] == "sample":
        raise NotApproved("Only finished fights that are not samples can be exported")
    for entry in events:
        if public_data(entry["type"], entry["data"], bug.public_paths) != entry["data"]:
            raise NotApproved("An event is not in its public form")
    corners = fight["corners"]
    files = {"bug.md": (fight["bug"]["report"] or "").encode()}
    for key in ("a", "b"):
        if corners[key]["patch_status"] == "published":
            if not bug.publish_code:
                raise NotApproved("This benchmark's code is private")
            files[f"patch-{key}.diff"] = corners[key]["patch"].encode()
    files |= {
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
        "patches": {key: corners[key]["patch_status"] for key in ("a", "b")},
        "files": {name: {"size": len(contents), "sha256": sha256(contents).hexdigest()}
                  for name, contents in files.items()},
    })
    names = private_names(hidden)
    for name, contents in files.items():
        text = contents.decode()
        if private_text(text) or HIDDEN_PATH.search(text) or contains_names(text, names) or (
                name.endswith(".diff") and not safe_to_publish(text, names)):
            raise NotApproved(f"The leak check failed for {name}")
    return files


def approve(database, db, fight_id):
    """Save the approved files of a finished fight. Without them it is never exported."""
    try:
        files = package(database.fight(db, fight_id), database.events(db, fight_id))
    except (NotApproved, OSError, ValueError, KeyError, TypeError) as error:
        LOG.warning("No export was approved for %s: %s", fight_id, error if isinstance(error, NotApproved) else type(error).__name__)
        return False
    db.executemany(
        "INSERT INTO export_files (fight_id, position, name, sha256, contents) VALUES (?, ?, ?, ?, ?)",
        [(fight_id, position, name, sha256(contents).hexdigest(), contents)
         for position, (name, contents) in enumerate(files.items(), 1)])
    return True


def approved(db, fight_id):
    """The approved files in upload order, checked against their manifest. Raises NotApproved if anything is off."""
    rows = db.execute("SELECT name, sha256, contents FROM export_files WHERE fight_id = ? ORDER BY position",
                      (fight_id,)).fetchall()
    files = {row["name"]: bytes(row["contents"]) for row in rows}
    if not files or any(sha256(files[row["name"]]).hexdigest() != row["sha256"] for row in rows):
        raise NotApproved("This fight has no approved files")
    try:
        manifest = json.loads(files["manifest.json"])
        listed = {name: item["sha256"] for name, item in manifest["files"].items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise NotApproved("The approved file list cannot be read") from None
    if manifest.get("fight_id") != fight_id or listed != {
            row["name"]: row["sha256"] for row in rows if row["name"] != "manifest.json"}:
        raise NotApproved("The files are not the ones on the approved list")
    return files
