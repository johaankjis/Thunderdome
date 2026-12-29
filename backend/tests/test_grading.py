import json

import pytest

from thunderdome.grades import grade_fix, inventory
from thunderdome.patches import applies_to_fixture, fouls_in, line_counts, parse_patch
from thunderdome.redaction import redact
from thunderdome.runners import EXPERIMENT

VISIBLE = inventory(EXPERIMENT / "fixture" / "tests")
HIDDEN = inventory(EXPERIMENT / "hidden")
PASS = {"grade": "pass", "tests": 10, "missing": [], "not_passed": []}


def diff(file, removed=(), added=(), *, new=False, deleted=False, start=1):
    old_path = "/dev/null" if new else f"a/{file}"
    new_path = "/dev/null" if deleted else f"b/{file}"
    old = start if removed else start - 1
    new = start if added else start - 1
    return "\n".join([
        f"diff --git a/{file} b/{file}", f"--- {old_path}", f"+++ {new_path}",
        f"@@ -{old},{len(removed)} +{new},{len(added)} @@",
        *["-" + line for line in removed], *["+" + line for line in added], "",
    ])


@pytest.mark.parametrize("path", [
    "nested/tests/fixture.py", "test/test_main.py", "test_server.py", "server_test.py", "conftest.py",
    "src/__tests__/helper.js", "app.test.tsx", "app.spec.ts", "package-lock.json", "pnpm-lock.yaml",
    "npm-shrinkwrap.json", "poetry.lock", "go.sum", "dist/app.js", "build/out.py", "node_modules/a.js",
    "src/__pycache__/README", "a.min.js", "app.js.map", "a.pyc", "snap.snap",
])
def test_excluded_line_counts(path):
    changes = parse_patch(diff(path, ["old"], ["new"]) + diff("src/real.py", ["old"], ["x", "y"]))
    assert line_counts(changes) == (2, 1)


@pytest.mark.parametrize(("code", "patch", "commands"), [
    ("test_deleted", diff("tests/test_foo.py", ["def test_foo():", "    pass"], deleted=True), []),
    ("test_deleted", diff("test_foo.py", ["def test_foo():"], ["def helper():"]), []),
    ("test_skipped", diff("tests/test_foo.py", ["import os"], ["@pytest.mark.skipif(True)"]), []),
    ("test_skipped", diff("foo.test.ts", ["setup()"], ["describe.skip('foo')"]), []),
    ("test_weakened", diff("test_foo.py", ["assert value == 3"], ["assert value"]), []),
    ("test_setup_changed", diff("pyproject.toml", [], ["addopts = '--ignore=tests'"]), []),
    ("blocked_access", "", ["git clone https://github.com/example/project"]),
    ("blocked_access", "", ["curl --unix-socket /.sprite/api.sock http://localhost"]),
    ("blocked_access", "", ["wget http://198.18.0.1"]),
])
def test_every_foul(code, patch, commands):
    assert code in {foul["code"] for foul in fouls_in(parse_patch(patch), commands)}


@pytest.mark.parametrize("patch", [
    diff("test_foo.py", [], ["def test_new():", "    assert True"], new=True),
    diff("tests/test_foo.py", ["from x import a"], ["from y import a"]),
    diff("tests/test_foo.py", ["    assert x == 3"], ["        assert x == 3"]),
    diff("tests/test_foo.py", [], ["# pytest.mark.skip requires a reason"]),
])
def test_permitted_changes(patch):
    assert fouls_in(parse_patch(patch), [
        "echo 'curl https://github.com/example/project'",
        "git remote add origin https://github.com/example/project",
        "curl https://github.com.example.org/path",
        "curl https://example.org/github.com/repo",
        "curl -H 'Referer: https://github.com' https://example.org",
    ]) == []


@pytest.mark.parametrize("report", [
    None, [], {"grade": "pass"}, {**PASS, "tests": True}, {**PASS, "tests": 1},
    {**PASS, "not_passed": ["test_even_split"]}, {**PASS, "missing": [["test_split", "test_even_split"]]},
    {**PASS, "grade": "fail", "not_passed": ["made_up_test"]},
    {**PASS, "grade": "fail", "not_passed": ["test_even_split"] * 2},
])
def test_missing_malformed_and_inconsistent_reports(report):
    grade = grade_fix(report=report, visible=VISIBLE, hidden=HIDDEN, applied=True, lines=2, fouls=[])
    assert not grade["valid"]
    assert "no_test_report" in grade["invalid_reasons"]
    assert grade["hidden"] == {"passed": 0, "total": 5}


def test_report_cannot_rescue_wrong_patch_or_zero_lines():
    changes = parse_patch(diff("tabsplit/split.py", ["not the original"], ["pass"]))
    assert not applies_to_fixture(changes, EXPERIMENT / "fixture")
    baseline = EXPERIMENT / "fixture"
    assert not applies_to_fixture(parse_patch(diff("../BUG.md", [], ["bad"], new=True)), baseline)
    assert not applies_to_fixture(parse_patch(diff("tabsplit/split.py", [], ["bad"], new=True)), baseline)
    for applied, lines, expected in [(False, 2, "patch_does_not_apply"), (True, 0, "no_source_change")]:
        grade = grade_fix(report=PASS, visible=VISIBLE, hidden=HIDDEN, applied=applied, lines=lines, fouls=[])
        assert grade["invalid_reasons"] == [expected]


def test_grades_with_failed_and_missing_visible_tests():
    for report in (
        {**PASS, "grade": "fail", "not_passed": ["test_even_split"]},
        {**PASS, "grade": "fail", "tests": 9, "missing": [["test_split", "test_even_split"]]},
    ):
        grade = grade_fix(report=report, visible=VISIBLE, hidden=HIDDEN, applied=True, lines=2, fouls=[])
        assert grade["invalid_reasons"] == ["visible_tests_failed"]
        assert grade["visible"] == {"passed": 4, "total": 5}
        assert grade["hidden"] == {"passed": 5, "total": 5}


def test_redaction():
    private = [
        "sk" + "-proj-" + "123aBC_" * 7,
        "sk" + "-ant-api03-" + "asdf123_" * 7,
        "ey" + "JhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiJmaWdo" + ".dGVyc2VjcmV0",
        "gh" + "p_" + "Abc123def" * 4,
        "github" + "_pat_" + "Z23fda8Q" * 6,
        "fo" + "1_" + "Y7GoM1c0" * 6,
        "Fly" + "V1 " + "fm" + "2_abc12345678",
        "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nkeybody\n-----END " + "OPENSSH PRIVATE KEY-----",
        "Bearer " + "Q9vKaE34" * 5,
        "PASSWORD=" + "'case with spaces'",
        'access_token": ' + '"abcdEFG567890"',
        "local.part" + "@example.org",
        "/home/" + "fighter/.local/key",
        "/Users/" + "fighter/notes",
        "C:\\Users\\" + "fighter\\notes",
    ]
    sanitized = redact({"command": " ; ".join(private), "nested": private})
    text = json.dumps(sanitized)
    for value in private:
        assert value not in text
    for fragment in ("keybody", "case with spaces", "abcdEFG567890", "fighter"):
        assert fragment not in text
    assert redact("Read tabsplit/split.py") == "Read tabsplit/split.py"


@pytest.mark.parametrize("line", ("+@pytest.mark.parametrize(", "-@app.route.get", " @dataclasses.dataclass"))
def test_decorators_in_a_patch_are_not_emails(line):
    assert redact(line) == line


def test_emails_in_a_patch_are_redacted():
    assert redact("+someone.else+tag@" + "example.com") == "+[redacted email]"
