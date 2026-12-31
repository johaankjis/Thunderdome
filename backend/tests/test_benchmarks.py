import json
import subprocess
import sys

import pytest

from thunderdome import benchmarks, materials, packages
from thunderdome.runners import RecordedRun
from thunderdome.storage import Database
from .conftest import EXAMPLES

BUG = "b_rounding"
SOURCE = "measure.py"
VISIBLE = "test_whole_units"
HIDDEN = "test_fraction_units"
PATCH = """diff --git a/measure.py b/measure.py
--- a/measure.py
+++ b/measure.py
@@ -1,2 +1,2 @@
 def measure(x):
-    return int(x)
+    return round(x)
"""
WRONG = PATCH.replace("+    return round(x)", "+    return int(x)  # An unrelated comment")


def make_benchmark(parent, *, publish=False):
    folder = parent / BUG
    (folder / "fixture/tests").mkdir(parents=True)
    (folder / "hidden").mkdir()
    (folder / "bug.json").write_text(json.dumps({
        "id": BUG, "title": "The displayed amount is too low", "type": "python", "publish_code": publish,
    }))
    (folder / "BUG.md").write_text("An amount of 1.8 units is shown as 1. It should be shown as 2.\n")
    (folder / "source.json").write_text("{}")
    (folder / "fixture/pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    (folder / f"fixture/{SOURCE}").write_text("def measure(x):\n    return int(x)\n")
    (folder / "fixture/tests/test_visible.py").write_text(
        f"import pytest\nfrom measure import measure\n\n@pytest.mark.parametrize('value', [1, 2])\n"
        f"def {VISIBLE}(value):\n    assert measure(value) == value\n")
    (folder / "hidden/test_fraction.py").write_text(
        f"from measure import measure\n\ndef {HIDDEN}():\n    assert measure(1.8) == 2\n")
    (folder / "reference.patch").write_text(PATCH)
    return folder


@pytest.fixture
def benchmark_folder(tmp_path, monkeypatch):
    parent = tmp_path / "benchmarks"
    monkeypatch.setenv("TD_BENCHMARKS", str(parent))
    return make_benchmark(parent)


def invoke(folder):
    result = subprocess.run([sys.executable, "-m", "thunderdome.benchmarks", "qualify", str(folder)],
                            capture_output=True, text=True, timeout=25)
    assert result.returncode in (0, 1), result.stderr
    report = json.loads(result.stdout)
    assert report["qualified"] == (result.returncode == 0)
    return report


def test_qualification_runs_three_phases_and_reports_the_network_method(benchmark_folder):
    (benchmark_folder / "BUG.md").write_text("The amount from measure.py is shown too low.\n")
    report = invoke(benchmark_folder)
    assert report["qualified"], report
    assert report["network"] in {"pytest socket blocker", "unshare -rn"}
    assert report["warnings"]
    assert report["phases"] == {"visible": {"runs": 3, "cases": 2, "failed": 0},
                                "hidden": {"runs": 3, "cases": 3, "failed": 1},
                                "fixed": {"runs": 3, "cases": 3, "failed": 0}}


@pytest.mark.parametrize("path, contents, error", [
    ("bug.json", '{"id":"b_wrong"}', "Invalid bug.json"),
    ("hidden/sub/test_nested.py", "def test_nested(): pass", "flat"),
    ("fixture/tests/test_visible.py", "import external_module\ndef test_case(): pass", "import"),
    ("fixture/new.py", "USER = 'someone@example.org'", "personal"),
    ("BUG.md", HIDDEN, "hidden test"),
    ("fixture/new.py", HIDDEN, "hidden test"),
    ("fixture/large.txt", "x" * materials.MAX_BYTES, "too large"),
    ("reference.patch", PATCH.replace("measure.py", "tests/test_visible.py"), "graded"),
    ("reference.patch", PATCH.replace("measure.py", "../measure.py"), "invalid source path"),
    ("reference.patch", PATCH.replace("-    return int(x)", "-    return float(x)"), "does not apply"),
    ("reference.patch", WRONG, "fixed phase"),
    ("hidden/test_fraction.py", f"def {HIDDEN}(): pass", "at least one hidden"),
    ("fixture/tests/test_visible.py", "def test_bad(): assert False", "visible phase"),
    ("fixture/tests/test_visible.py", "import pytest\nvalues = [1]\n@pytest.mark.parametrize('x', values)\n"
     "def test_case(x): pass", "literal list"),
    ("fixture/tests/test_visible.py", "def test_top(): pass\nclass TestOther:\n"
     "    def test_nested(self): pass", "do not match"),
])
def test_qualification_refuses_invalid_benchmarks(benchmark_folder, path, contents, error):
    file = benchmark_folder / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(contents)
    report = invoke(benchmark_folder)
    assert not report["qualified"] and error in report["errors"][0], report


def test_network_fallback_blocks_socket_creation(benchmark_folder, monkeypatch):
    monkeypatch.setattr(benchmarks.shutil, "which", lambda *args, **kwargs: None)
    (benchmark_folder / "fixture/tests/test_visible.py").write_text(
        "import socket\nimport pytest\n\ndef test_socket():\n"
        "    with pytest.raises(PermissionError):\n        socket.socket()\n")
    report = {"phases": {}}
    benchmarks.qualify(benchmark_folder, report)
    assert report["network"] == "pytest socket blocker"


def recording(folder, bug_id, digest, *, mode="real"):
    folder.mkdir()
    data = {"mode": mode, "limit_s": 5, "bug_id": bug_id, "materials_sha256": digest}
    (folder / "meta.json").write_text(json.dumps(data))
    (folder / "result.json").write_text(json.dumps({"outcome": "graded", "a": {"models_used": ["made-up-model"]}}))
    for key, patch in (("a", PATCH), ("b", WRONG)):
        (folder / f"patch-{key}.diff").write_text(patch)
        (folder / f"time-{key}.json").write_text(json.dumps({"ms": 150, "exit": 0, "start_ms": 1798530000000}))
        (folder / f"grade-{key}.json").write_text(json.dumps({
            "grade": "pass" if key == "a" else "fail", "tests": 3, "missing": [],
            "not_passed": [] if key == "a" else [HIDDEN],
        }))
        (folder / f"events-{key}.jsonl").write_text("")
    logs = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": str(index), "name": "Read", "input": {"file_path": path}}
        for index, path in enumerate((SOURCE, "test_fraction.py", "another.py"))]}}]
    (folder / "events-a.jsonl").write_text("\n".join(map(json.dumps, logs)) + "\n")
    return folder


@pytest.mark.parametrize("publish", [False, True])
def test_recording_and_export_use_the_fights_own_public_paths(tmp_path, monkeypatch, publish):
    parent = tmp_path / "workspace"
    make_benchmark(parent, publish=publish)
    monkeypatch.setenv("TD_BENCHMARKS", str(parent))
    bug = materials.benchmark(BUG)
    runner = RecordedRun(recording(tmp_path / "recording", BUG, bug.sha256))
    fight, events = runner.run(runner.fight_id)
    assert fight["status"] == "finished"
    assert fight["corners"]["a"]["grade"]["valid"]
    assert fight["corners"]["b"]["grade"]["invalid_reasons"] == ["hidden_tests_failed"]
    assert fight["corners"]["a"]["patch_status"] == ("published" if publish else "withheld")
    assert fight["corners"]["a"]["model"] == "made-up-model"  # Not the owner's code.
    assert [entry["data"]["path"] for entry in events if entry["type"] == "file_read"] == [
        SOURCE if publish else None, None, None,
    ]
    database = Database(tmp_path / "replays.sqlite")
    database.initialize()
    assert database.import_replay(fight, events)
    with database.transaction() as db:
        stored = database.events(db, runner.fight_id)
        exports = packages.package(database.fight(db, runner.fight_id), stored)
    wire = json.dumps([fight, stored]) + b"".join(exports.values()).decode()
    assert HIDDEN not in wire and "test_fraction" not in wire
    assert (SOURCE in wire) == publish
    assert ("patch-a.diff" in exports) == publish
    stored[0]["text"] = HIDDEN
    with pytest.raises(packages.NotApproved, match="leak check"):
        packages.package(fight, stored)


def test_recording_refuses_unknown_and_changed_bugs_and_still_reads_legacy(benchmark_folder, tmp_path):
    bug = materials.benchmark(BUG)
    unknown = RecordedRun(recording(tmp_path / "unknown", "b_absent", bug.sha256))
    with pytest.raises(ValueError, match="missing"):
        unknown.run(unknown.fight_id)
    runner = RecordedRun(recording(tmp_path / "recording", BUG, bug.sha256))
    (benchmark_folder / "BUG.md").write_text("An updated report.\n")
    with pytest.raises(ValueError, match="do not match"):
        runner.run(runner.fight_id)
    legacy = RecordedRun(EXAMPLES / "run-standin")
    fight, _ = legacy.run(legacy.fight_id)
    assert fight["bug"]["id"] == materials.BUILTIN


def test_a_reduced_benchmark_has_the_same_digest_and_no_private_source(benchmark_folder, tmp_path, monkeypatch):
    bug = materials.benchmark(BUG)
    release = tmp_path / "release"
    materials.copy_benchmark(bug, release / BUG, reduced=True)
    monkeypatch.setenv("TD_BENCHMARKS", str(release))
    assert {p.name for p in (release / BUG).iterdir()} == {"bug.json", "BUG.md", "fixture", "hidden.json"}
    reduced = materials.benchmark(BUG)
    assert reduced.sha256 == bug.sha256 and reduced.hidden == bug.hidden
    with pytest.raises(ValueError):
        materials.benchmark(BUG, local=True)
    inventory = release / BUG / "hidden.json"
    inventory.write_text(inventory.read_text().replace(HIDDEN, "test_different"))
    assert materials.benchmark(BUG).sha256 != bug.sha256


def test_startup_skips_conflicting_bug_records(benchmark_folder, tmp_path, caplog):
    from thunderdome.live import LiveController

    database = Database(tmp_path / "owner.sqlite")
    database.initialize()
    with database.transaction(write=True) as db:
        database.insert_bug(db, {**materials.benchmark(BUG).bug, "report": "Another report"})
    live = LiveController(database, "real")
    try:
        live.initialize()
        assert [bug["id"] for bug in live.options()["bugs"]] == [materials.BUILTIN]
        assert f"Benchmark {BUG} refused: stored bug text differs" in caplog.text
    finally:
        live.shutdown()


def test_qualification_limits_file_count(benchmark_folder):
    for index in range(materials.MAX_FILES):
        (benchmark_folder / "fixture" / f"file{index}").touch()
    report = invoke(benchmark_folder)
    assert not report["qualified"] and "Too many benchmark files" in report["errors"][0]


def test_qualification_refuses_inconsistent_cases(benchmark_folder, monkeypatch):
    cases = iter([("test_visible", VISIBLE, ()), ("test_visible", VISIBLE + "[changed]", ())])
    monkeypatch.setattr(benchmarks, "observations", lambda *_: [next(cases)])
    with pytest.raises(ValueError, match="differ across attempts"):
        benchmarks.qualify(benchmark_folder, {"phases": {}})


def test_fixture_permissions_and_empty_directories_are_part_of_the_digest(benchmark_folder):
    original = materials.benchmark(BUG).sha256
    (benchmark_folder / "fixture" / "empty").mkdir()
    with_directory = materials.benchmark(BUG).sha256
    assert original != with_directory
    (benchmark_folder / "fixture" / SOURCE).chmod(0o755)
    assert materials.benchmark(BUG).sha256 != with_directory
