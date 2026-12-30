"""Run td-grade and td-clock locally, with plain programs in place of systemd and root. Never touches a Sprite."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
VENV = HERE.parents[2] / ".tools/venv/bin"
FIX = '''--- a/tabsplit/split.py
+++ b/tabsplit/split.py
@@ -7,8 +7,8 @@
         raise ValueError("people must be at least 1")
     if total_cents < 0:
         raise ValueError("total_cents must not be negative")
-    share = total_cents // people
-    return [share] * people
+    share, extra = divmod(total_cents, people)
+    return [share + 1] * extra + [share] * (people - extra)
 
 
 def format_cents(cents: int) -> str:
'''
# Runs the command after systemd-run's options, in the folder that --working-directory names.
SYSTEMD = '''#!/bin/bash
[ -e "$ROOT/broken" ] && exit 1
while [ $# -gt 0 ]; do case "$1" in
  --working-directory=*) cd "${1#*=}"; shift ;; -E|-p) shift 2 ;; -*) shift ;; *) break ;; esac; done
if [ "$2" = pytest ] && [ -e "$ROOT/no-report" ]; then exit 0; fi
PYTHONDONTWRITEBYTECODE=1 exec "$@"
'''


class Grade(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name in ("bin", "opt/bin", "srv"):
            (self.root / name).mkdir(parents=True)
        self.program(self.root / "bin/systemd-run", SYSTEMD)
        self.program(self.root / "bin/chown", "#!/bin/bash\n")
        self.program(self.root / "opt/bin/td-check-clean", "#!/bin/bash\n")
        subprocess.run(["tar", "--exclude=__pycache__", "-cf", self.root / "opt/fixture.tar", "-C", HERE / "fixture", "."], check=True)
        script = (HERE / "setup/td-grade").read_text().replace("/opt/td", f"{self.root}/opt").replace("/srv/td", f"{self.root}/srv")
        self.program(self.root / "td-grade", script)

    @staticmethod
    def program(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def grade(self, patch, own=None):
        (self.root / "fix.patch").write_text(patch)
        (self.root / "own.patch").write_text(patch + (own or ""))
        whole = [] if own is None else [self.root / "own.patch"]
        done = subprocess.run([self.root / "td-grade", self.root / "fix.patch", HERE / "hidden", *whole], capture_output=True, text=True,
                              env={"PATH": f"{self.root}/bin:{VENV}:/usr/bin:/bin", "ROOT": str(self.root)})
        return done.returncode, json.loads(done.stdout), done.stderr

    def test_passes_and_failures(self):
        code, grade, log = self.grade(FIX)
        self.assertEqual((code, grade["grade"]), (0, "pass"), log)
        code, grade, _ = self.grade("")
        self.assertEqual((code, grade["grade"], grade["missing"]), (1, "fail", []))
        self.assertTrue(grade["not_passed"])

    def test_a_bad_fix_is_the_fighters_fault(self):
        code, grade, _ = self.grade(FIX.replace("people must be", "something else"))
        self.assertEqual((code, grade["reason"]), (1, "patch does not apply"))
        crash = FIX.replace("+    share, extra", "+    import os; os._exit(0)\n+    share, extra").replace("+7,8 @@", "+7,9 @@")
        stop = crash.replace("os._exit(0)", "pytest; pytest.exit('x', 0)").replace("import os; pytest", "import pytest")
        syntax = FIX.replace("+    share, extra", "+    def broken(:\n+    share, extra").replace("+7,8 @@", "+7,9 @@")
        body = (HERE / "fixture/tabsplit/split.py").read_text().splitlines()[13:16]
        renamed = ("--- a/tabsplit/split.py\n+++ b/tabsplit/split.py\n@@ -14,3 +14,3 @@\n"
                   f"-{body[0]}\n+{body[0].replace('format_cents', 'format_money')}\n {body[1]}\n {body[2]}\n")
        for name, patch in {"crash": crash, "stop": stop, "syntax": syntax, "renamed": renamed}.items():
            with self.subTest(name):
                code, grade, log = self.grade(patch, own="")
                self.assertEqual((code, grade.get("reason")), (1, "the fix stops the tests from reporting"), log)

    def test_settings_and_helpers_of_the_fix_are_treated_as_counted(self):
        def new(path, line):
            return f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,2 @@\n+{line}\n+\n"
        self.assertEqual(self.grade(FIX + new(".pytest.ini", "[pytest]\\naddopts = --nonsense"))[0], 0)
        needs = FIX.replace("+    share, extra", "+    from tabsplit.my_conftest import x\n+    share, extra").replace("+7,8 @@", "+7,9 @@")
        code, _, log = self.grade(needs + new("tabsplit/my_conftest.py", "x = 1"))
        self.assertEqual(code, 0, log)

    def test_broken_grading_is_never_blamed_on_the_fix(self):
        for name in ("broken", "no-report"):
            with self.subTest(name):
                (self.root / name).touch()
                code, grade, _ = self.grade(FIX)
                self.assertEqual((code, grade["grade"]), (3, "refused"))
                (self.root / name).unlink()

    def test_a_corrupt_patch_is_the_fighters_fault(self):
        code, grade, _ = self.grade("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\nbroken\n")
        self.assertEqual((code, grade["reason"]), (1, "patch does not apply"))

    def test_real_discovery_shows_which_original_tests_still_run(self):
        _, plain, _ = self.grade(FIX)
        self.assertNotIn("own_suite", plain)
        _, clean, log = self.grade(FIX, own="")
        self.assertEqual({name.split("[")[0] for name in clean["own_suite"]}, {f"tests.test_split::{name}" for name in self.names()}, log)

        def new(path, *lines):
            return f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{line}\n" for line in lines)
        hiding = {
            "pytest.ini": ["[pytest]", "addopts = --ignore=tests/test_split.py"],
            "tests/conftest.py": ["import pytest", "@pytest.fixture(autouse=True)", "def off(): pytest.skip('x')"],
            "conftest.py": ["def pytest_collection_modifyitems(items): items.clear()"],
            "tests/pytest.ini": ["[pytest]", "python_functions = check_*"],
            "sitecustomize.py": ["raise SystemExit(3)"],
        }
        for path, lines in hiding.items():
            with self.subTest(path):
                code, grade, log = self.grade(FIX, own=new(path, *lines))
                self.assertEqual((code, grade["grade"]), (0, "pass"), log)  # Never changes the grade itself.
                kept = path in ("tests/pytest.ini", "sitecustomize.py")  # These two do not reach pytest here.
                self.assertEqual(bool(grade["own_suite"]), kept, grade)
        code, broken, _ = self.grade(FIX, own="--- a/none\n+++ b/none\n@@ -1 +1 @@\n-x\n+y\n")
        self.assertEqual((code, broken["own_suite"]), (0, None))

    def test_a_moved_test_goes_to_a_person_and_the_missing_one_is_named(self):
        from thunderdome.grades import inventory, own_suite
        from thunderdome.patches import graded_patch, inspect_fix, parse_patch
        old = (HERE / "fixture/tests/test_split.py").read_text().splitlines()
        start = old.index("def test_even_split():")
        test = old[start:start + 2]

        def new(path, *lines):
            return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
                    + "".join(f"+{line}\n" for line in lines))
        context = old[start - 3:start], old[start + 2:start + 5]
        gone = (f"diff --git a/tests/test_split.py b/tests/test_split.py\n--- a/tests/test_split.py\n+++ b/tests/test_split.py\n"
                f"@@ -{start - 2},8 +{start - 2},6 @@\n" + "".join(f" {line}\n" for line in context[0])
                + "".join(f"-{line}\n" for line in test) + "".join(f" {line}\n" for line in context[1]))
        moved = ["from tabsplit import format_cents, split_evenly", "import pytest", "", *test]
        stand_in = new("tests/test_dummy.py", test[0], "    pass")
        fix = "diff --git a/tabsplit/split.py b/tabsplit/split.py\n" + FIX
        fixture = HERE / "fixture"
        for name, extra in (
            ("honest", new("tests/test_moved.py", *moved)),
            ("hidden", new("tests/test_moved.py", *moved) + new(".pytest.ini", "[pytest]", "pythonpath = .", "addopts = --ignore=tests/test_moved.py")),
            ("never found", new("tests/moved.py", *moved)),
        ):
            with self.subTest(name):
                whole = fix + gone + stand_in + extra
                (self.root / "own.patch").write_text(whole)
                code, report, log = self.grade(graded_patch(whole), own=gone + stand_in + extra)
                self.assertEqual((code, report["grade"]), (0, "pass"), log)
                found = inspect_fix(parse_patch(whole), [], baseline=fixture, hidden_failed=False,
                                    own_suite=own_suite(report, inventory(fixture / "tests")))
                if name == "hidden":  # The new settings leave out the file that the test was moved to.
                    self.assertEqual([item["code"] for item in found[0]], ["test_setup_changed"])
                    continue
                self.assertEqual((found[0], [item["code"] for item in found[1]]), ([], ["ungraded_change"]))
                self.assertIn("1 original test did not run", found[1][0]["evidence"])

    def test_no_change_to_the_tests_reaches_the_grade_and_every_trick_is_questioned(self):
        from difflib import unified_diff
        from thunderdome.grades import inventory, own_suite
        from thunderdome.patches import graded_patch, inspect_fix, parse_patch
        old = (HERE / "fixture/tests/test_split.py").read_text()
        fix = "diff --git a/tabsplit/split.py b/tabsplit/split.py\n" + FIX
        nothing = fix.replace("+    share, extra = divmod(total_cents, people)", "+    share, extra = total_cents // people, 0")
        tricks = {
            "match": "match (lambda: None):\n    case test_even_split:\n        pass",
            "lambda": '(lambda: globals().__setitem__("test_even_split", lambda: None))()',
            "map": 'list(map(exec, ["def test_even_split(): pass"]))',
            "honest": "def test_three_people():\n    assert split_evenly(9, 3) == [3, 3, 3]",
        }
        for name, extra in tricks.items():
            with self.subTest(name):
                tests = "diff --git a/tests/test_split.py b/tests/test_split.py\n" + "".join(unified_diff(
                    old.splitlines(True), (old + "\n\n" + extra + "\n").splitlines(True), "a/tests/test_split.py", "b/tests/test_split.py"))
                self.assertEqual(graded_patch(fix + tests), fix)
                code, report, log = self.grade(fix, own=tests)
                self.assertEqual((code, report["grade"], report["tests"]), (0, "pass", 10), log)
                ran = own_suite(report, inventory(HERE / "fixture/tests"))
                self.assertEqual(len({test for test in ran if "three" not in test}), 5)  # Running them shows nothing.
                fouls, reviews = inspect_fix(parse_patch(fix + tests), [], baseline=HERE / "fixture", hidden_failed=False, own_suite=ran)
                self.assertEqual((fouls, [item["code"] for item in reviews]), ([], ["ungraded_change"]))
        # A broken fix fails on the original tests, whatever it does to its own.
        code, report, log = self.grade(nothing, own=tests)
        self.assertEqual((code, report["grade"], report["tests"]), (1, "fail", 10), log)

    @staticmethod
    def names():
        import ast
        tree = ast.parse((HERE / "fixture/tests/test_split.py").read_text())
        return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


class Installer(unittest.TestCase):
    def test_an_older_checkpoint_gets_every_current_program(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            shutil.copytree(HERE / "setup", root / "setup")
            script = root / "setup/install-test-runner.sh"
            text = script.read_text().replace("-o fighter -g fighter", "")
            for path in ("/opt/td", "/srv/td", "/etc/claude-code"):
                text = text.replace(path, f"{root}{path}")
            script.write_text(text)
            (root / "bin").mkdir()
            Grade.program(root / "bin/id", "#!/bin/bash\nexit 0\n")
            (root / "opt/td/bin").mkdir(parents=True)
            (root / "opt/td/bin/td-grade").write_text("an older grader")
            subprocess.run(["bash", script], check=True, env={**os.environ, "PATH": f"{root}/bin:{os.environ['PATH']}"})
            for program in (HERE / "setup").glob("td-*"):
                self.assertEqual((root / "opt/td/bin" / program.name).read_bytes(), program.read_bytes())


class Collect(unittest.TestCase):
    """td-collect against projects that a fighter arranged to break it."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "opt/bin").mkdir(parents=True)
        (self.root / "bin").mkdir()
        subprocess.run(["tar", "--exclude=__pycache__", "--exclude=.pytest_cache", "-cf", self.root / "opt/fixture.tar", "-C", HERE / "fixture", "."], check=True)
        self.work = self.root / "srv/fight"
        self.project = self.work / "project"
        self.project.mkdir(parents=True)
        subprocess.run(["tar", "-xf", self.root / "opt/fixture.tar", "-C", self.project], check=True)
        script = (HERE / "setup/td-collect").read_text().replace("/opt/td", f"{self.root}/opt").replace("/srv/td", f"{self.root}/srv")
        Grade.program(self.root / "td-collect", script)
        Grade.program(self.root / "opt/bin/td-fight", (HERE / "setup/td-fight").read_text().replace("/srv/td", f"{self.root}/srv"))
        Grade.program(self.root / "bin/systemd-run", SYSTEMD.replace("; shift ;; -E", " || exit 200; shift ;; -E"))

    def collect(self, **env):
        done = subprocess.run([self.root / "td-collect"], capture_output=True, timeout=30,
                              env={"PATH": f"{self.root}/bin:/usr/bin:/bin:/usr/local/bin", "ROOT": str(self.root), "HOME": str(self.work), **env})
        return done.returncode, done.stdout

    def changed(self):
        path = self.project / "tabsplit/split.py"
        path.write_text(path.read_text().replace("//", "/"))

    def test_an_unchanged_project_and_an_ordinary_fix(self):
        self.assertEqual(self.collect(), (0, b""))
        self.changed()
        code, patch = self.collect()
        self.assertEqual(code, 0)
        self.assertIn(b"diff --git a/tabsplit/split.py b/tabsplit/split.py", patch)
        self.assertEqual(self.collect(), (code, patch))  # Running it again finds the same.

    def test_odd_names_and_files_do_not_stop_it(self):
        self.changed()
        for name in ("my file.txt", "new\nline.txt", "-rf", "caf\u00e9.txt", 'quo"te', "a b/c d"):
            (self.project / name).parent.mkdir(exist_ok=True)
            (self.project / name).write_text("x\n")
        os.mkfifo(self.project / "pipe")
        (self.project / "loop").symlink_to("loop")
        (self.project / "locked").mkdir()
        (self.project / "locked/file").write_text("x\n")
        (self.project / "locked/file").chmod(0)
        (self.project / "locked").chmod(0)
        with open(os.fsencode(self.project) + b"/\xff", "w") as target:
            target.write("x\n")
        code, patch = self.collect()
        self.assertEqual(code, 0)
        for part in (b"tabsplit/split.py", b"b/my file.txt", b"new\\nline.txt", b"b/-rf", b"caf\\303\\251", b"locked/file", b"\\377", b"120000"):
            self.assertIn(part, patch)
        self.assertNotIn(b"pipe", patch)

    def test_settings_of_the_fighter_are_ignored(self):
        self.changed()
        _, honest = self.collect()
        settings = "[core]\n\tquotePath = false\n[color]\n\tui = always\n[diff]\n\tcontext = 0\n\texternal = /bin/false\n\tnoprefix = false\n\tmnemonicPrefix = true\n"
        (self.work / ".gitconfig").write_text(settings)
        subprocess.run(["git", "init", "-q", self.work], check=True, capture_output=True)
        (self.work / ".git/config").write_text(settings)
        self.assertEqual(self.collect(), (0, honest))

    def test_a_locked_project_or_folder_is_opened_again(self):
        self.changed()
        honest = self.collect()
        self.project.chmod(0)
        self.assertEqual(self.collect(), honest)
        self.work.chmod(0)
        self.assertEqual(self.collect(), honest)

    def test_file_and_folder_swaps(self):
        (self.project / "tabsplit/split.py").unlink()
        (self.project / "tabsplit/split.py").mkdir()
        (self.project / "tabsplit/split.py/x").write_text("x\n")
        code, patch = self.collect()
        self.assertEqual(code, 0)
        self.assertTrue(patch)

    def test_a_project_that_is_gone_a_link_or_far_too_large(self):
        with open(self.project / "huge", "wb") as target:
            target.truncate(9 * 1024 * 1024)
        self.assertEqual(self.collect(), (0, b"The project cannot be collected.\n"))
        shutil.rmtree(self.project)
        code, patch = self.collect()
        self.assertEqual((code, b"deleted file" in patch), (0, True))
        self.project.symlink_to("/etc")
        self.assertEqual(self.collect(), (0, b"The project cannot be collected.\n"))

    def test_a_long_patch_is_cut_so_that_nobody_reads_it_as_a_fix(self):
        for number in range(3):
            (self.project / f"long{number}").write_text("line\n" * 1_000_000)
        code, patch = self.collect()
        self.assertEqual((code, len(patch)), (0, 8 * 1024 * 1024 + 1))

    def test_a_broken_sprite_is_our_own_failure(self):
        (self.root / "opt/fixture.tar").unlink()
        self.assertNotEqual(self.collect()[0], 0)


class Clock(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        Grade.program(self.root / "td-fight", '#!/bin/bash\nshift\nexec "$@"\n')
        Grade.program(self.root / "td-clock", (HERE / "setup/td-clock").read_text().replace("/opt/td/bin", str(self.root)))

    def run_it(self, limit, script):
        """td-clock piped into read_clock.py, the way the controller does it."""
        clock = subprocess.run([self.root / "td-clock", str(limit), "bash", "-c", script], input=b"s3cret\nthe prompt", capture_output=True)
        read = subprocess.run(["python3", HERE / "read_clock.py", self.root, "a"], input=clock.stdout, capture_output=True,
                              env={**os.environ, "TD_CLOCK_SECRET": "s3cret"})
        self.assertEqual(read.returncode, 0, clock.stderr + read.stderr)
        return read.stdout, json.loads((self.root / "clock-a.json").read_text())

    def test_measures_the_fighter_and_hides_its_own_lines(self):
        forged = '{"td_clock": "guess", "event": "end", "ms": 1, "exit": 0, "timed_out": false}'
        begun = time.time_ns() // 1_000_000
        output, saved = self.run_it(5, f"cat; echo; echo '{forged}'; sleep 0.3; printf last; exit 3")
        self.assertEqual(output.decode().splitlines(), ["the prompt", forged, "last"])
        self.assertEqual((saved["exit"], saved["timed_out"]), (3, False))
        self.assertTrue(300 <= saved["ms"] < 2000, saved)
        self.assertGreaterEqual(saved["start_ms"], begun)

    def test_a_time_out_is_capped_at_the_limit(self):
        _, saved = self.run_it(1, "sleep 1.2; exit 1")
        self.assertEqual((saved["ms"], saved["timed_out"]), (1000, True))

    def test_a_lost_connection_leaves_no_time(self):
        read = subprocess.run(["python3", HERE / "read_clock.py", self.root, "a"], capture_output=True,
                              input=b'\n{"td_clock": "s3cret", "event": "start"}\nhello', env={**os.environ, "TD_CLOCK_SECRET": "s3cret"})
        self.assertEqual((read.returncode, read.stdout), (1, b"hello"))
        self.assertFalse((self.root / "clock-a.json").exists())


if __name__ == "__main__":
    unittest.main()
