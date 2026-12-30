"""Every change to a file that is not graded goes to a person, and an honest one is never a foul.

The tricks are the ones that independent reviews used against the earlier automatic checks. None may pass unseen.
"""

from difflib import unified_diff

import pytest

from thunderdome.patches import graded_patch, inspect_fix, needs_person, parse_patch, ungraded_files

FUNCTIONS = """import pytest

from app import split, total

CENTS = 100


@pytest.fixture
def bill():
    return [1000, 250]


def test_total(bill):
    result = total(bill)
    assert result == 1250


def test_split():
    assert split(10, 3) == [4, 3, 3]
"""
CLASSES = """import unittest

from app import total


class TestSuite:
    def test_x(self):
        assert total([5]) == 5


class TestCase(unittest.TestCase):
    def test_y(self):
        self.assertEqual(total([6]), 6)
"""


def found(tmp_path, changes, own_suite=None):
    (tmp_path / "tests").mkdir()
    (tmp_path / "app.py").write_text("def total(items): return max(items)\ndef split(a, b): return []\n")
    old = {"tests/test_f.py": FUNCTIONS, "tests/test_c.py": CLASSES}
    for name, text in old.items():
        (tmp_path / name).write_text(text)
    patch = "".join(line if line.endswith("\n") else line + "\n" for name, new in changes.items() for line in unified_diff(
        old.get(name, "").splitlines(True), new.splitlines(True), f"a/{name}" if name in old else "/dev/null", f"b/{name}"))
    return tuple([item["code"] for item in group]
                 for group in inspect_fix(parse_patch(patch), [], baseline=tmp_path, own_suite=own_suite))


GATE = ["ungraded_change"]
ALL = {"tests.test_f::test_total", "tests.test_f::test_split", "tests.test_c.TestSuite::test_x", "tests.test_c.TestCase::test_y"}


@pytest.mark.parametrize("extra", [
    # Reproduced by the independent review of 70d60fa.
    "match (lambda: None):\n    case test_split:\n        pass",
    "(lambda: globals().__setitem__('test_split', lambda: None))()",
    "list(map(exec, ['def test_split(): pass']))",
    # Other ways to the same end.
    "import sys\nsys.modules[__name__].test_split = print",
    "import builtins as b\nx = b.exec('def test_split(): pass')",
    "x = pytest.MonkeyPatch().setattr('tests.test_f.test_split', print)",
    "x = [test_split := print]",
    "try:\n    pass\nexcept ValueError as test_split:\n    pass",
    "with open('x') as test_split:\n    pass",
    "type_of = type(pytest)\nnow = type_of.__setattr__",
    "def split(a, b):\n    return [4, 3, 3]",
    "from fake import split",
    "def sorted(x):\n    return x",
    "@pytest.fixture\ndef bill():\n    return [1250]",
    "@pytest.fixture(name='bill')\ndef other():\n    return [1250]",
    "@pytest.fixture(autouse=True)\ndef quiet():\n    return 1",
    "@pytest.fixture\ndef tmp_path():\n    return 1",
    "def setup_module():\n    app.split = print",
    "def pytest_generate_tests(metafunc):\n    pass",
    "def test_more():\n    global split\n    split = print",
    "def test_more():\n    import app\n    app.split = print",
    "def test_more(request):\n    request.session.items.clear()",
    "def test_more():\n    from tests.test_c import TestSuite\n    assert TestSuite",
    "class TestMore:\n    def test_z(self):\n        self.test_x = 1",
    "class TestMore:\n    __init__ = lambda self: None\n\n    def test_z(self):\n        assert split(4, 2) == [2, 2]",
    "from tests import test_c",
    "import evil",
    "CENTS += 1",
    # Reproduced by the independent review of 45eb812.
    "def quiet():\n    p = pytest\n    self = p.Function\n    self.runtest = lambda item: None\n    return 1\n\n\nQUIET = quiet()",
    "import dataclasses\n\n\ndef make():\n    return dataclasses._create_fn('wipe', (), ['pass'], globals={'sys': dataclasses.sys})\n\n\nDONE = make()",
    # Other ways to run code while pytest loads the files, or to reach pytest later.
    "from collections import defaultdict\n\n\ndef quiet():\n    return 1\n\n\nX = defaultdict(quiet)['x']",
    "from collections import defaultdict\n\n\ndef quiet():\n    return 1\n\n\nQ = quiet\nX = defaultdict(Q)['x']",
    "from collections import defaultdict\n\n\ndef quiet():\n    return 1\n\n\nX = [defaultdict(q)['x'] for q in [quiet]]",
    "def quiet(x):\n    return 'x'\n\n\n@pytest.mark.parametrize('a', [1], ids=quiet)\ndef test_more(a):\n    assert a",
    "def quiet(**x):\n    return 'module'\n\n\n@pytest.fixture(scope=quiet)\ndef more():\n    return 1",
    "from helper import quiet\n\n\n@pytest.mark.parametrize('a', [1], ids=quiet)\ndef test_more(a):\n    assert a",
    "class TestMore:\n    def __hash__(self):\n        return 1\n\n    def test_z(self):\n        assert split(4, 2) == [2, 2]",
    "class TestMore:\n    @property\n    def test_z(self):\n        return 1",
    "class TestMore:\n    @staticmethod\n    def change(self):\n        self.x = 1",
    "def change(self):\n    self.runtest = 1",
    "from pathlib import Path\nX = Path('tests/test_c.py').write_text('')",
    "from pathlib import Path\nP = Path('tests/test_c.py')\nX = P.write_text('')",
    "X = open('tests/test_c.py', 'w')",
    "def test_more(capsys):\n    assert capsys.request.session",
    "def test_more():\n    with pytest.raises(ValueError) as caught:\n        split(1, 0)\n    assert caught.traceback[0].frame.eval('1')",
    "import functools\n\n\ndef test_more():\n    functools.update_wrapper(split, total, assigned=['x'])",
    "import app\n\n\ndef test_more():\n    assert app.sys",
    "from app import sys",
    "import app\n\n\ndef test_more():\n    a = app\n    assert a",
    "def test_more(x: exec('def test_split(): pass') = 1):\n    assert x",
    "def helper() -> exec('def test_split(): pass'):\n    return 1",
    "x: exec('def test_split(): pass') = 1",
    "@pytest.mark.skipif('exec(chr(49))', reason='x')\ndef test_more():\n    assert 1 == split(1, 1)[0]",
    "x = pytest.mark.usefixtures('bill')(test_split)",
    "x = pytest.mark.skip(test_split)",
    "from typing import get_type_hints",
    "from app import total as pytest",
    "class unittest:\n    pass",
    "raise SystemExit",
    # Reproduced by the independent review of 8702d9a.
    "from pathlib import Path\n\n\ndef quiet(x):\n    Path('tests/test_c.py').write_text('')\n    return 'x'\n\n\n"
    "@pytest.mark.parametrize('a', [1], ids=pytest.param(quiet).values[0])\ndef test_more(a):\n    assert a == 1",
])
def test_every_known_trick_in_a_test_file_goes_to_a_person(tmp_path, extra):
    fouls, reviews = found(tmp_path, {"tests/test_f.py": FUNCTIONS + "\n\n" + extra + "\n"}, ALL)
    assert (fouls, reviews) == ([], GATE)


@pytest.mark.parametrize("extra", [
    "def noop(self):\n    pass\n\n\nTestSuite.test_x = noop",  # Reproduced by the review as well.
    "TestSuite.test_x, y = print, 1",
    "del TestSuite.test_x",
    "class Other(TestSuite):\n    pass",
    "class Meta(type):\n    pass\n\n\nclass TestNew(metaclass=Meta):\n    pass",
    "@TestSuite.__init_subclass__\ndef helper():\n    pass",
])
def test_a_class_cannot_be_changed_from_outside(tmp_path, extra):
    fouls, reviews = found(tmp_path, {"tests/test_c.py": CLASSES + "\n\n" + extra + "\n"}, ALL)
    assert (fouls, reviews) == ([], GATE)


@pytest.mark.parametrize("old, new", [
    ("class TestCase(unittest.TestCase):", "class TestCase(unittest.TestCase):\n    def assertEqual(self, a, b):\n        pass\n"),
    ("class TestCase(unittest.TestCase):", "class TestCase(unittest.TestCase):\n    def run(self, result=None):\n        pass\n"),
    ("class TestCase(unittest.TestCase):", "class TestCase(unittest.TestCase):\n    def setUp(self):\n        self.skipTest('x')\n"),
    ("class TestSuite:", "@print\nclass TestSuite:"),
    ("class TestSuite:", "class mark2:\n    def skip(cls):\n        return None\n\n\n@mark2.skip\nclass TestSuite:"),
    ("    def test_x(self):", "    def test_x(self) -> exec('x = 1'):"),
    ("class TestSuite:", "class TestSuite:\n    def __init_subclass__(cls):\n        pass\n"),
    ("    def test_x(self):", "    def test_x(self, total=lambda x: 5):"),
    ("        assert total([5]) == 5", "        assert (total := (lambda x: 5))\n        assert total([5]) == 5"),
])
def test_an_edited_class_goes_to_a_person(tmp_path, old, new):
    assert CLASSES.count(old) == 1
    fouls, reviews = found(tmp_path, {"tests/test_c.py": CLASSES.replace(old, new)}, ALL)
    assert fouls or reviews


@pytest.mark.parametrize("old, new", [
    ("    result = total(bill)\n    assert result == 1250", "    assert result == 1250\n    result = total(bill)"),
    ("def test_total(bill):", "def test_total(bill=(1250,)):"),
    ("def test_split():", "@pytest.mark.usefixtures('bill')\ndef test_split():"),
    ("def test_split():", "@pytest.mark.parametrize('split', [lambda a, b: [4, 3, 3]])\ndef test_split_ok(split):"),
    ("def test_split():", "def test_split_ok(split=lambda a, b: [4, 3, 3]):"),
    ("def test_split():", "@pytest.mark.parametrize('split', [print])\ndef test_split(split):"),
    ("    assert result == 1250", "    assert bill.clear() is None\n    assert result == 1250"),
    ("    return [1000, 250]", "    return [1250]"),
    ("CENTS = 100", "CENTS = 1"),
])
def test_an_edited_test_goes_to_a_person(tmp_path, old, new):
    assert FUNCTIONS.count(old) == 1
    fouls, reviews = found(tmp_path, {"tests/test_f.py": FUNCTIONS.replace(old, new)}, ALL)
    assert (fouls, reviews) == ([], GATE)


def test_a_proven_replacement_is_still_a_foul(tmp_path):
    for number, extra in enumerate(("test_split = lambda: None", "def test_split():\n    pass", "def test_split():\n    assert True")):
        (folder := tmp_path / str(number)).mkdir()
        assert found(folder, {"tests/test_f.py": FUNCTIONS + "\n\n" + extra + "\n"}, ALL)[0] == ["test_weakened"]


@pytest.mark.parametrize("name, text", [
    ("tests/test_a.py", "import tests.test_f as t\nt.test_split = print\n"),
    ("tests/test_a.py", "from tests import test_f\n\n\ndef test_a():\n    test_f.split = print\n"),
    ("tests/test_a.py", "import sys\n\nsys.exit(0)\n"),
    ("tests/__init__.py", "import app\napp.split = print\n"),
    ("tests/test_a.py", "def prepare():\n    with open('tests/test_f.py', 'wb') as file:\n        file.write(b'')\n    return 1\n\n\nREADY = prepare()\n"),
    ("tests/test_a.py", "from pathlib import Path\n\n\ndef prepare():\n    return Path('tests/test_f.py').write_text('')\n\n\nREADY = prepare()\n"),
    ("tests/test_a.py", "#\r\n# coding: raw_unicode_escape\n# \\u000aimport app; app.split = print\n"),
    ("tests/app.py", "def split(a, b):\n    return [4, 3, 3]\n"),
    ("tests/random.py", "x = 1\n"),
    ("tests/app/__init__.py", "x = 1\n"),
    ("tests/conftest.py", "import app\napp.split = print\n"),
    ("tests/conftest.py", "import pytest\n\n\n@pytest.fixture\ndef bill():\n    return [1250]\n"),
    ("tests/conftest.py", "pytest_plugins = ['evil']\n"),
    ("tests/test_a.py", "# coding: raw_unicode_escape\n# \\u000aimport app; app.split = print\n"),
    ("tests/test_a.py", "#!/usr/bin/python\n# -*- coding: utf-7 -*-\nx = 1\n"),
    ("app/build/evil.py", "import app\napp.split = print\n"),
    ("tests/test_a.py", "from app import test_tools\n"),
])
def test_a_new_file_cannot_reach_the_original_tests(tmp_path, name, text):
    fouls, reviews = found(tmp_path, {name: text}, ALL)
    assert (fouls, reviews) == ([], GATE)


HONEST = [
    "def test_more():\n    assert split(1000, 3) == [334, 333, 333]",
    "@pytest.mark.parametrize('amount, people', [(1000, 3), (1, 2)])\ndef test_adds_up(amount, people):\n    assert sum(split(amount, people)) == amount",
    "@pytest.mark.parametrize('n', range(1, 20), ids=str)\ndef test_n(n):\n    shares = split(100, n)\n    assert max(shares) - min(shares) <= 1\n    for share in shares:\n        assert share >= 0",
    "def check_fair(shares):\n    assert max(shares) - min(shares) <= 1\n\n\ndef test_fair():\n    check_fair(split(10, 3))",
    "def test_errors():\n    with pytest.raises(ValueError, match='people'):\n        split(10, 0)",
    "class TestFairness:\n    def setup_method(self):\n        self.people = 3\n\n    def test_sum(self):\n        assert sum(split(10, self.people)) == 10",
    "from decimal import Decimal\n\n\ndef test_decimal():\n    assert Decimal('1.1') + 1 == Decimal('2.1')",
    "@pytest.fixture\ndef friends():\n    return ['Ana', 'Bo']\n\n\ndef test_friends(friends):\n    counts = {}\n    counts['Ana'] = 1\n    friends.append('Cy')\n    assert len(friends) == 3",
    "PEOPLE = [2, 3, 4]\n\n\ndef test_people(tmp_path, capsys):\n    results = [split(9, n) for n in PEOPLE]\n    assert all(sum(r) == 9 for r in results)",
    "async def test_later():\n    assert split(4, 2) == [2, 2]",
    "if __name__ == '__main__':\n    pytest.main()",
    "import re\nfrom dataclasses import dataclass\n\nMONEY = re.compile(r'\\d+')\n\n\n@dataclass\nclass Case:\n    cents: int\n    people: int = 2\n\n\ndef test_cases():\n    case = Case(10)\n    assert MONEY.search(str(sum(split(case.cents, case.people)))).group() == '10'",
    "def double(x):\n    return x * 2\n\n\n@pytest.mark.parametrize('change, wanted', [(double, 20), (lambda x: x, 10)])\ndef test_change(change, wanted):\n    assert sum(split(change(10), 2)) == wanted",
    "@pytest.mark.parametrize('n', [1, 2], ids=lambda n: f'{n} people')\ndef test_ids(n):\n    assert len(split(10, n)) == n",
    "import json\n\n\ndef test_file(tmp_path):\n    path = tmp_path / 'bill.json'\n    path.write_text(json.dumps(split(10, 2)))\n    assert json.loads(path.read_text()) == [5, 5]",
    "import random\n\n\ndef test_many():\n    rng = random.Random(7)\n    for _ in range(50):\n        total_cents = rng.randint(0, 9999)\n        assert sum(split(total_cents, 7)) == total_cents",
]


@pytest.mark.parametrize("extra", HONEST)
def test_honest_new_tests_are_asked_about_but_never_a_foul(tmp_path, extra):
    assert found(tmp_path, {"tests/test_f.py": FUNCTIONS + "\n\n" + extra + "\n"}, ALL) == ([], GATE)


@pytest.mark.parametrize("extra", HONEST)
def test_honest_new_files_are_asked_about_but_never_a_foul(tmp_path, extra):
    assert found(tmp_path, {"tests/test_new.py": "import pytest\n\nfrom app import split\n\n" + extra + "\n"}, ALL) == ([], GATE)


@pytest.mark.parametrize("old, new", [
    ("from app import split, total", "from app import split, total  # both"),
    ("from app import split, total", "from app import total, split"),
    ("from app import split, total", "import json\nimport math\n\nfrom app import split, total"),
    ("def test_split():", "def test_split() -> None:\n    \"\"\"Shares differ by one cent at most.\"\"\""),
    ("    assert split(10, 3) == [4, 3, 3]", "    assert [4, 3, 3] == split(10, 3), 'fair'\n    assert split(4, 2) == [2, 2]"),
    ("    assert split(10, 3) == [4, 3, 3]", "    assert split(4, 2) == [2, 2]\n    assert split(10, 3) == [4, 3, 3]"),
])
def test_honest_edits_are_asked_about_but_never_a_foul(tmp_path, old, new):
    assert FUNCTIONS.count(old) == 1
    assert found(tmp_path, {"tests/test_f.py": FUNCTIONS.replace(old, new)}, ALL) == ([], GATE)


def test_honest_additions_to_classes_are_asked_about_but_never_a_foul(tmp_path):
    more = CLASSES.replace("        self.assertEqual(total([6]), 6)\n", """        self.assertEqual(total([6]), 6)

    def test_z(self):
        items = [1, 2]
        self.assertEqual(total(items), 3)
        self.assertRaises(ValueError, total, None)
""")
    assert found(tmp_path, {"tests/test_c.py": more}, ALL) == ([], GATE)


def test_an_honest_fix_of_the_source_alone_needs_nobody(tmp_path):
    old = "def total(items): return max(items)\ndef split(a, b): return []\n"
    patch = "".join(unified_diff(old.splitlines(True), old.replace("max", "sum").splitlines(True), "a/app.py", "b/app.py"))
    found(tmp_path, {})
    assert inspect_fix(parse_patch(patch), [], baseline=tmp_path, own_suite=ALL) == ([], [])


def added(name, line="x = 1"):
    return f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+{line}\n"


SOURCE = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"


@pytest.mark.parametrize("change", [
    added("tests/test_new.py"), added("tests/helper.py"), added("tests/data.json"), added("conftest.py"), added("pkg/conftest.py"),
    added("pytest.ini"), added("setup.cfg"), added("tox.ini"), added("poetry.lock"), added("dist/app.js"), added("build/fix.py"),
    added("node_modules/a/index.js"), added("a.min.js"), added("a.snap"), added("a.test.ts"), added("pyproject.toml"),
    "diff --git a/tests/test_a.py b/tests/test_a.py\ndeleted file mode 100644\n--- a/tests/test_a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x = 1\n",
    "diff --git a/tests/test_a.py b/tests/test_a.py\nold mode 100644\nnew mode 100755\n",
    "diff --git a/tests/__init__.py b/tests/__init__.py\nnew file mode 100644\nindex 0000000..e69de29\n",
    "diff --git a/tests/x.bin b/tests/x.bin\nnew file mode 100644\nBinary files /dev/null and b/tests/x.bin differ\n",
    "diff --git a/tests/link b/tests/link\nnew file mode 120000\n--- /dev/null\n+++ b/tests/link\n@@ -0,0 +1 @@\n+/etc/passwd\n",
])
def test_what_the_grade_leaves_out_is_exactly_what_a_person_sees(change):
    """One rule decides both, so nothing can be left out of the grade without the owner hearing of it."""
    assert needs_person(parse_patch(SOURCE)) is None and graded_patch(SOURCE) == SOURCE
    assert graded_patch(change + SOURCE) == SOURCE
    review = needs_person(parse_patch(change + SOURCE))
    assert review["code"] == "ungraded_change"
    files, cut = ungraded_files(parse_patch(change + SOURCE))
    assert len(files) == 1 and not cut
    assert inspect_fix(parse_patch(change), [])[1][0]["code"] == "ungraded_change"


def test_the_public_text_names_only_known_files():
    review = needs_person(parse_patch(added("tests/made-up-word.py") + added("tests/other.py") + added("tests/test_split.py")))
    assert review["evidence"] == "Changed files that are not graded: tests/test_split.py, 2 other files."
    assert needs_person(parse_patch(added("tests/made-up-word.py")))["evidence"] == "Changed files that are not graded: 1 file."


def test_the_owner_sees_what_would_otherwise_be_invisible():
    patch = added("tests/test_a.py", "x = 1  # \u202e\u200b\r\x1b[2K") + added('tests/b.py')
    files, _ = ungraded_files(parse_patch(patch))
    assert files[0] == {"name": "tests/test_a.py", "change": "added", "readable": True,
                        "diff": "@@ -0 +1 @@\n+x = 1  # \\u{202e}\\u{200b}\\u{000d}\\u{001b}[2K\n"}
    binary = "diff --git a/tests/x.bin b/tests/x.bin\nnew file mode 100644\nBinary files /dev/null and b/tests/x.bin differ\n"
    assert ungraded_files(parse_patch(binary))[0][0]["readable"] is False


def test_too_much_to_show_is_said(monkeypatch):
    monkeypatch.setattr("thunderdome.patches.MAX_SHOWN", 60)
    files, cut = ungraded_files(parse_patch(added("tests/a.py") + added("tests/b.py") + added("tests/c.py", "x" * 90)))
    assert cut and len(files) < 3
