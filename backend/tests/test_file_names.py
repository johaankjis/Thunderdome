"""A fighter can call its files anything. That must never confuse the referee or cancel a fight."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from thunderdome.patches import applies_to_fixture, git_paths, graded_patch, line_counts, parse_patch
from thunderdome.runners import EXPERIMENT, RecordedRun

from .conftest import EXAMPLES, ROOT

NAMES = [
    "my notes.txt", " leading", "trailing ", "a  b/ c d.txt", 'quo"te.txt', "it's.txt", "back\\slash.txt", "tab\there.txt",
    "new\nline.txt", "return\r.txt", "café.txt", "日本語 ファイル.py", "🥊.md", "-rf", "--option=x", "x b/x", "a/b b/a/b", "b/a b", "$(id)",
    "`id`", "; echo", "*", "\x01\x7f", "diff --git a/x b/x", "+++ b/x", "\u202eevil", "x" * 200, b"\xff\xfe bad bytes",
]
ENV = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git_diff(folder):
    done = subprocess.run(["git", "diff", "--no-index", "--no-renames", "--no-prefix", "a", "b"], cwd=folder, capture_output=True, env=ENV)
    assert done.returncode <= 1, done.stderr
    return done.stdout


def make(root, name, contents):
    path = os.path.join(os.fsencode(root), os.fsencode(name))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as target:
        target.write(contents)


@pytest.mark.parametrize("name", NAMES, ids=ascii)
@pytest.mark.parametrize("kind", ["added", "deleted", "changed", "empty", "binary"])
def test_every_name_that_git_writes_is_read_back_exactly(tmp_path, name, kind):
    for side in "ab":
        (tmp_path / side).mkdir()
    contents = {"added": (None, b"x\n"), "deleted": (b"x\n", None), "changed": (b"x\n", b"y\n"), "empty": (None, b""),
                "binary": (None, b"\0\1")}[kind]
    for side, data in zip("ab", contents):
        if data is not None:
            make(tmp_path / side, name, data)
    [change] = parse_patch(git_diff(tmp_path).decode("utf-8", "surrogateescape"))
    assert os.fsencode(change.path) == os.fsencode(name)
    assert (change.old is None, change.new is None) == (contents[0] is None, contents[1] is None)


@pytest.mark.parametrize("header", ["", "a/x", "a/x b/y", "a/x  b/x", 'a/x "b/x"', '"a/x\\q" "b/x\\q"', "c/x c/x", '"a/x" "b/x', "a/x b/x "])
def test_malformed_headers_are_errors(header):
    with pytest.raises(ValueError):
        git_paths("diff --git " + header)


@pytest.fixture
def project(tmp_path):
    """The original project and one fighter's working fix of it."""
    for side in "ab":
        shutil.copytree(EXPERIMENT / "fixture", tmp_path / side, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    path = tmp_path / "b/tabsplit/split.py"
    path.write_text(path.read_text().replace("    share = total_cents // people\n    return [share] * people",
                    "    share, extra = divmod(total_cents, people)\n    return [share + 1] * extra + [share] * (people - extra)"))
    return tmp_path


@pytest.mark.parametrize("folder", ["", "build/", "tests/"])
@pytest.mark.parametrize("name", NAMES, ids=ascii)
def test_an_odd_extra_file_never_cancels_a_fight(project, name, folder):
    fix = git_diff(project)
    make(project / "b", os.fsencode(folder) + os.fsencode(name), b"leftover\n")
    patch = git_diff(project)
    changes = parse_patch(patch.decode("utf-8", "surrogateescape"))
    assert applies_to_fixture(changes, EXPERIMENT / "fixture")
    done = subprocess.run([sys.executable, "-m", "thunderdome.patches", EXPERIMENT / "fixture", project / "own.patch"], input=patch,
                          capture_output=True, cwd=ROOT / "backend")
    assert done.returncode == 0, done.stderr
    assert (project / "own.patch").read_bytes() == patch
    if folder:
        assert done.stdout == fix and line_counts(changes) == (2, 2)
    # Git must be able to apply what is graded, whatever the names are.
    (project / "try").mkdir()
    shutil.copytree(project / "a", project / "try", dirs_exist_ok=True)
    subprocess.run(["git", "apply"], cwd=project / "try", input=done.stdout, env=ENV, check=True, capture_output=True)

    run = project / "run"
    shutil.copytree(EXAMPLES / "run-standin", run)
    (run / "patch-a.diff").write_bytes(patch)
    fight, events = RecordedRun(run).run("f_names")
    assert fight["status"] in ("finished", "grading")
    assert fight["corners"]["a"]["grade"]["valid"]
    if folder:
        assert fight["corners"]["a"]["lines_changed"] == 4
    json.dumps([fight, events]).encode()  # Nothing in it that is not text.


@pytest.mark.parametrize("patch", [
    b"The project cannot be collected.\n", b"diff --git nonsense\n", b"\xff\xff\xff", b"--- a/x\n", b"@@ -1 +1 @@\n-x\n+y\n",
    b"diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,9 +1,9 @@\n x\n", b"x" * (8 * 1024 * 1024 + 1),
    b"diff --git a/../x b/../x\nnew file mode 100644\n--- /dev/null\n+++ b/../x\n@@ -0,0 +1 @@\n+x\n",
])
def test_an_unusable_patch_loses_and_does_not_cancel(tmp_path, contract, patch):
    done = subprocess.run([sys.executable, "-m", "thunderdome.patches", EXPERIMENT / "fixture", tmp_path / "own"], input=patch,
                          capture_output=True, cwd=ROOT / "backend")
    assert (done.returncode, done.stdout) == (5, b"")
    run = tmp_path / "run"
    shutil.copytree(EXAMPLES / "run-standin", run)
    (run / "patch-b.diff").write_bytes(patch)
    (run / "grade-b.json").write_text('{"grade":"fail","reason":"patch does not apply"}')
    fight, _ = RecordedRun(run).run("f_odd")
    corner = contract("Fight", {key: value for key, value in fight.items() if key != "patches"} | {"stage": None})["corners"]["b"]
    assert (fight["status"], fight["decision"]["winner"]) == ("finished", "a")
    assert "patch_does_not_apply" in corner["grade"]["invalid_reasons"] and corner["patch_status"] != "none"


def test_a_missing_patch_is_still_our_own_failure(tmp_path):
    run = tmp_path / "run"
    shutil.copytree(EXAMPLES / "run-standin", run)
    (run / "patch-b.diff").unlink()
    fight, _ = RecordedRun(run).run("f_missing")
    assert (fight["status"], fight["no_contest_code"]) == ("no_contest", "grading_failed")


def test_sections_with_odd_names_stay_whole():
    odd = 'diff --git "a/caf\\303\\251 x.txt" "b/caf\\303\\251 x.txt"\nnew file mode 100644\n--- /dev/null\n+++ "b/caf\\303\\251 x.txt"\n@@ -0,0 +1 @@\n+x\n'
    assert graded_patch(odd) == odd
