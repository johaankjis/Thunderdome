"""What a fight is about: the report, the original project and the hidden tests, and one SHA-256 that names all of it.

The referee on td-ref has only hidden.json: the names and case counts of the hidden tests, never their source.

    python -m thunderdome.materials    prints hidden.json, for the release
"""
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from .grades import inventory
from .publication import PROJECT_PATHS, flat, private_text, safe_to_publish

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = ROOT / "scripts" / "experiments" / "0b3"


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


BUILTIN = "b_tabsplit"
SAMPLE = "b_sample_split"
BUG_ID_PATTERN = re.compile(r"b_[a-z0-9][a-z0-9_]{0,61}", re.ASCII)
TEST_NAME = re.compile(r"test_[A-Za-z0-9_]+", re.ASCII)
FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}", re.ASCII)
HEX = re.compile(r"[a-f0-9]{64}")
TYPES = {"python", "frontend", "data", "config", "other"}
MAX_FILES, MAX_BYTES = 256, 2 * 1024 * 1024


def benchmark_parent():
    configured = os.environ.get("TD_BENCHMARKS")
    if configured:
        return Path(configured).resolve()
    released = ROOT / "benchmarks"
    return released if released.is_dir() else ROOT / ".tools" / "benchmarks"


def bug_ids():
    yield BUILTIN
    parent = benchmark_parent()
    if parent.is_dir():
        yield from sorted(path.name for path in parent.iterdir()
                          if path.name not in {BUILTIN, SAMPLE} and BUG_ID_PATTERN.fullmatch(path.name))


def private_names(hidden):
    return set(hidden) | {module for module, _ in hidden.values()}


def contains_names(text, names):
    opened = flat(text)
    return any(name in text or name in opened for name in names)


def read_object(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return result

    data = json.loads(path.read_text(), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def files_in(directory):
    files, size = [], 0
    for count, path in enumerate(directory.rglob("*"), start=1):
        if count > MAX_FILES:
            raise ValueError("Too many benchmark files or directories")
        if (not FILE_NAME.fullmatch(path.name) or path.is_symlink()
                or not (path.is_dir() or path.is_file())):
            raise ValueError("Invalid benchmark file or directory")
        if path.is_file():
            size += path.stat().st_size
            if size > MAX_BYTES:
                raise ValueError("Benchmark is too large")
            files.append(path)
    return files


@dataclass(frozen=True)
class Benchmark:
    folder: Path
    bug: dict
    publish_code: bool
    visible: dict
    hidden: dict
    sha256: str
    public_paths: frozenset

    @property
    def fixture(self):
        return self.folder / "fixture"

    @property
    def private(self):
        if self.bug["id"] == BUILTIN:
            return set(self.hidden) | {f"{module}.py" for module, _ in self.hidden.values()}
        return private_names(self.hidden)


def load_folder(folder, *, local=False):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Benchmark folder is missing or is a link")
    if not BUG_ID_PATTERN.fullmatch(folder.name) or folder.name in {BUILTIN, SAMPLE}:
        raise ValueError("Invalid benchmark ID")
    files = files_in(folder)
    members = {p.name for p in folder.iterdir()}
    common = {"bug.json", "BUG.md", "fixture"}
    full = common | {"hidden", "reference.patch", "source.json"}
    reduced = common | {"hidden.json"}
    if members != full and (local or members != reduced):
        raise ValueError("Benchmark folder is incomplete or has extra files")
    meta = read_object(folder / "bug.json")
    if (set(meta) != {"id", "title", "type", "publish_code"} or meta["id"] != folder.name
            or not isinstance(meta["title"], str) or not 1 <= len(meta["title"].strip()) <= 200
            or len(meta["title"]) > 200 or not isinstance(meta["type"], str) or meta["type"] not in TYPES
            or type(meta["publish_code"]) is not bool):
        raise ValueError("Invalid bug.json")
    report = (folder / "BUG.md").read_text()
    if not report.strip() or len(report) > 20000:
        raise ValueError("Invalid BUG.md")
    fixture = folder / "fixture"
    if not (fixture / "pyproject.toml").is_file():
        raise ValueError("Missing pyproject.toml")
    suites = [fixture / "tests"]
    if members == full:
        suites.append(folder / "hidden")
        read_object(folder / "source.json")
        if not (folder / "reference.patch").is_file():
            raise ValueError("Missing reference.patch")
    for suite in suites:
        if not suite.is_dir() or any(not p.is_file() or not TEST_NAME.fullmatch(p.stem) or p.suffix != ".py"
                                     for p in suite.iterdir()):
            raise ValueError("Test suites must be flat and contain only test_*.py files")
    visible = inventory(suites[0], strict=True)
    manifest = ({"tests": inventory(suites[1], strict=True), "sha256": summary(folder)["sha256"]}
                if members == full else read_object(folder / "hidden.json"))
    if (set(manifest) != {"tests", "sha256"} or not isinstance(manifest["sha256"], str)
            or not HEX.fullmatch(manifest["sha256"]) or not isinstance(manifest["tests"], dict)):
        raise ValueError("Invalid hidden inventory")
    hidden = {}
    for name, item in manifest["tests"].items():
        if (not TEST_NAME.fullmatch(name) or not isinstance(item, (tuple, list)) or len(item) != 2
                or not isinstance(item[0], str) or not TEST_NAME.fullmatch(item[0])
                or type(item[1]) is not int or not 1 <= item[1] <= 5000):
            raise ValueError("Invalid hidden test entry")
        hidden[name] = tuple(item)
    if (not visible or not hidden or visible.keys() & hidden.keys()
            or {m for m, _ in visible.values()} & {m for m, _ in hidden.values()}
            or sum(count for _, count in (*visible.values(), *hidden.values())) > 5000):
        raise ValueError("Benchmark needs distinct visible and hidden tests")
    names = private_names(hidden)
    for file in files:
        if file != folder / "hidden.json" and private_text(file.read_text()):
            raise ValueError("Benchmark contains credential-like or personal text")
        if (file.is_relative_to(fixture) or file.name in {"BUG.md", "bug.json"}) and (
                contains_names(file.read_text(), names) or contains_names(file.relative_to(folder).as_posix(), names)):
            raise ValueError("Visible material mentions a hidden test")
        if private_text(file.relative_to(folder).as_posix()):
            raise ValueError("Benchmark path contains private text")
    paths = {p.relative_to(fixture).as_posix(): "directory" if p.is_dir() else bool(p.stat().st_mode & 0o111)
             for p in fixture.rglob("*")}
    public = {path for path in paths if safe_to_publish(path, names)} | {"."}
    bug = {"id": meta["id"], "title": meta["title"], "type": meta["type"], "report": report}
    return Benchmark(folder, bug, meta["publish_code"], visible, hidden,
                     digest({"metadata": meta, "materials": materials_sha256(folder), "inventory": hidden, "paths": paths}),
                     frozenset(public) if meta["publish_code"] else frozenset())


def benchmark(bug_id=BUILTIN, *, local=False):
    if bug_id == BUILTIN:
        bug = {"id": BUILTIN, "type": "python", "title": "Splitting a bill loses money",
               "report": (EXPERIMENT / "BUG.md").read_text()}
        return Benchmark(EXPERIMENT, bug, True, inventory(EXPERIMENT / "fixture" / "tests"),
                         hidden_tests(), materials_sha256(), PROJECT_PATHS)
    if not isinstance(bug_id, str) or not BUG_ID_PATTERN.fullmatch(bug_id):
        raise ValueError("Invalid benchmark ID")
    try:
        return load_folder(benchmark_parent() / bug_id, local=local)
    except (RuntimeError, SyntaxError) as error:
        raise ValueError("Invalid benchmark materials") from error


def recording_benchmark(meta):
    bug = benchmark(meta.get("bug_id", BUILTIN))
    expected = meta.get("materials_sha256")
    if (bug.bug["id"] != BUILTIN or "materials_sha256" in meta) and expected != bug.sha256:
        raise ValueError("Recording benchmark materials do not match")
    return bug


def copy_benchmark(bug, target, *, reduced=False):
    folder = bug.folder
    target.mkdir(mode=0o700, parents=True)
    for name in ("bug.json", "BUG.md"):
        shutil.copyfile(folder / name, target / name)
    shutil.copytree(bug.fixture, target / "fixture")
    if reduced:
        (target / "hidden.json").write_text(json.dumps(summary(folder), sort_keys=True))
    else:
        shutil.copytree(folder / "hidden", target / "hidden")
        for name in ("reference.patch", "source.json"):
            shutil.copyfile(folder / name, target / name)
    if load_folder(target, local=not reduced).sha256 != bug.sha256:
        raise ValueError("Benchmark changed while copying")


if __name__ == "__main__":
    if not sys.argv[1:]:
        json.dump(summary(), sys.stdout, sort_keys=True)
    else:
        mode, bug_id, destination = sys.argv[1:]
        if mode not in {"stage", "release"} or bug_id == BUILTIN:
            sys.exit("Select a non-built-in benchmark")
        try:
            bug = benchmark(bug_id, local=True)
            if mode == "stage" and os.environ.get("TD_MATERIALS_SHA256", bug.sha256) != bug.sha256:
                raise ValueError("Benchmark changed after approval")
            copy_benchmark(bug, Path(destination), reduced=mode == "release")
        except (OSError, ValueError):
            sys.exit("Benchmark is unknown, incomplete or changed")
        if mode == "stage":
            from .patches import source_file
            source = next((p.relative_to(bug.fixture).as_posix() for p in sorted(bug.fixture.rglob("*.py"))
                           if p.is_file() and source_file(p.relative_to(bug.fixture).as_posix())), "")
            if not source:
                source = next(name for index in range(MAX_FILES + 1)
                              if not (bug.fixture / (name := f"td_standin_wrong_{index}.py")).exists())
            print(bug.sha256, sum(count for _, count in bug.visible.values()), source)
        else:
            print("|".join(sorted(bug.private)))
