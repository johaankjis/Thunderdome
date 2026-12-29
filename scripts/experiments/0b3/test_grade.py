"""Run td-grade and td-clock locally, with plain programs in place of systemd and root. Never touches a Sprite."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).parent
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

    def grade(self, patch):
        (self.root / "fix.patch").write_text(patch)
        done = subprocess.run([self.root / "td-grade", self.root / "fix.patch", HERE / "hidden"], capture_output=True, text=True,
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
        code, grade, _ = self.grade(crash)
        self.assertEqual((code, grade["reason"]), (1, "the fix stops the tests from reporting"))

    def test_broken_grading_is_never_blamed_on_the_fix(self):
        for name in ("broken", "no-report"):
            with self.subTest(name):
                (self.root / name).touch()
                code, grade, _ = self.grade(FIX)
                self.assertEqual((code, grade["grade"]), (3, "refused"))
                (self.root / name).unlink()
        code, grade, _ = self.grade("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\nbroken\n")
        self.assertEqual((code, grade["grade"]), (3, "refused"))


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
