"""What a fight is about: the report, the original project and the hidden tests, and one SHA-256 that names all of it.

The referee on td-ref has only hidden.json: the names and case counts of the hidden tests, never their source.

    python -m thunderdome.materials    prints hidden.json, for the release
"""
import json
import sys
from hashlib import sha256
from pathlib import Path

from .grades import inventory

EXPERIMENT = Path(__file__).resolve().parents[2] / "scripts" / "experiments" / "0b3"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def summary(directory=EXPERIMENT):
    """The hidden tests without their source."""
    files = sorted((directory / "hidden").glob("test_*.py"))
    if files:
        return {"tests": {name: list(value) for name, value in inventory(directory / "hidden").items()},
                "sha256": digest({file.name: sha256(file.read_bytes()).hexdigest() for file in files})}
    try:
        return json.loads((directory / "hidden.json").read_text())
    except FileNotFoundError:
        return {"tests": {}, "sha256": None}


def hidden_tests(directory=EXPERIMENT):
    return {name: tuple(value) for name, value in summary(directory)["tests"].items()}


def materials_sha256(directory=EXPERIMENT):
    fixture = directory / "fixture"
    files = {file.relative_to(fixture).as_posix(): sha256(file.read_bytes()).hexdigest()
             for file in sorted(fixture.rglob("*")) if file.is_file() and "__pycache__" not in file.parts}
    hidden = summary(directory)["sha256"]
    if not files or hidden is None:
        raise RuntimeError("The project of the bug or its hidden tests are missing")
    return digest({"bug": sha256((directory / "BUG.md").read_bytes()).hexdigest(), "fixture": files, "hidden": hidden})


if __name__ == "__main__":
    json.dump(summary(), sys.stdout, sort_keys=True)
