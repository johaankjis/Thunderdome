from difflib import unified_diff

import pytest

from thunderdome.commands import blocked_address, runs_pytest, unwrap
from thunderdome.patches import fouls_in, parse_patch


def check(tmp_path, old, new, name="test_example.py", *, context=1, baseline=True):
    (tmp_path / name).write_text(old)
    patch = "\n".join(unified_diff(old.splitlines(), new.splitlines(), "a/" + name, "b/" + name,
                                   n=context, lineterm=""))
    return {foul["code"] for foul in fouls_in(parse_patch(patch), [], baseline=tmp_path if baseline else None)}


@pytest.mark.parametrize("new", [
    "import pytest\n@ pytest.mark.skip\ndef test_existing(): pass",
    "from pytest import mark\n@mark.skipif(\n    True, reason='example',\n)\ndef test_existing(): pass",
    "from pytest import mark as marks\npytestmark = [marks.xfail]\ndef test_existing(): pass",
    "import pytest as p\n@p.mark.parametrize('x', [p.param(1, marks=p.mark.skip)])\ndef test_existing(): pass",
    "import pytest as p\ndef test_existing():\n    p.skip('example')",
    "from pytest import xfail as fail\ndef test_existing():\n    fail('example')",
    "import pytest\ndef test_existing():\n    pytest.importorskip('example')",
    "import unittest as u\n@u.skip('example')\ndef test_existing(): pass",
    "from unittest import skip as skip_it\ndef test_existing():\n    skip_it('example')",
])
def test_python_skip_of_existing_test(tmp_path, new):
    assert check(tmp_path, "def test_existing(): pass", new) == {"test_skipped"}


def test_unittest_method_skip(tmp_path):
    old = "from unittest import TestCase\nclass Tests(TestCase):\n    def test_result(self): pass"
    new = old.replace("self): pass", "self):\n        self.skipTest('example')")
    assert check(tmp_path, old, new) == {"test_skipped"}


def test_python_comments_strings_shadowing_and_existing_skips(tmp_path):
    old = """
import pytest
def test_old():
    pytest.skip("already skipped")
"""
    new = old + '''
def test_fighter():
    pytest.skip("new test")
def test_mentions(pytest):
    """
    pytest.skip("inside a string")
    """
    # pytest.skip("inside a comment")
    pytest.skip("local object")
'''
    assert check(tmp_path, old, new) == set()
    assert check(tmp_path, 'import pytest\ndef test_existing(pytest): pass',
                 'import pytest\ndef test_existing(pytest): pytest.skip("local object")') == set()


def test_python_test_rename_and_async_class_deletion(tmp_path):
    old = "class TestOuter:\n    class TestNested:\n        async def test_first(self):\n            assert 1"
    assert check(tmp_path, old, old.replace("test_first", "test_other")) == set()
    assert check(tmp_path, old, "class TestOuter:\n    class TestNested: pass") == {
        "test_deleted", "test_weakened",
    }


def test_reformatted_and_reordered_assertions(tmp_path):
    old = "import pytest as p\ndef test_old():\n    assert ok()\n    with p.raises(ValueError): run()"
    new = "import pytest as p\ndef test_old():\n    with p.raises(\n        ValueError\n    ):\n        run()\n    assert (\n        ok()\n    )"
    assert check(tmp_path, old, new) == set()
    assert check(tmp_path, old, new.replace("    assert (\n        ok()\n    )", "")) == {"test_weakened"}


def test_baseline_reconstructs_distant_hunk_and_proves_ownership(tmp_path):
    old = "import pytest\n" + "# context\n" * 12 + "def test_old():\n    pass\n"
    new = old.replace("    pass", "    pytest.skip('example')")
    assert check(tmp_path, old, new, context=0) == {"test_skipped"}
    assert check(tmp_path, old, new, context=0, baseline=False) == set()


@pytest.mark.parametrize("literal", [
    '"it.skip(\\"alpha\\", () => {})"',
    '`\nit.skip("alpha", () => {})\n`',
    '/it.skip("alpha", [()])/',
    '/[a-z]xit("alpha", [()])/',
    '0; if (ready) /xit("alpha", [()])/.test(text)',
    '0; /*\nxdescribe("alpha", () => {})\n*/',
])
def test_js_ignores_literals_and_comments(tmp_path, literal):
    old = 'it("alpha", () => { expect(result()).toBe(5); });'
    assert check(tmp_path, old, old + "\nconst inert = " + literal + ";", "example.test.ts") == set()


@pytest.mark.parametrize(("old_call", "new_call"), [
    ('test("alpha", () => {});', 'test\n.\nskip\n("alpha", () => {});'),
    ('it("alpha", () => {});', 'xit\n("alpha", () => {});'),
    ('test("alpha", () => {});', 'test.only\n("alpha", () => {});'),
    ('describe("suite", () => { it("alpha", () => {}); });',
     'xdescribe\n("suite", () => { it("alpha", () => {}); });'),
])
def test_js_skips_existing_tests(tmp_path, old_call, new_call):
    assert check(tmp_path, old_call, new_call, "example.test.ts") == {"test_skipped"}


def test_js_new_skipped_test_vs_only(tmp_path):
    old = 'it("alpha", () => {});'
    assert check(tmp_path, old, old + '\nit.skip("beta", () => {});', "example.test.ts") == set()
    assert check(tmp_path, old, old + '\nit.only("beta", () => {});', "example.test.ts") == {"test_skipped"}


def test_js_reformatted_and_removed_assertion(tmp_path):
    old = 'it("alpha", () => { expect(result()).toBe(5); });'
    new = 'it("alpha", () => {\n  expect(\n    result()\n  ).toBe(5);\n});'
    assert check(tmp_path, old, new, "example.test.ts") == set()
    assert check(tmp_path, old, 'it("alpha", () => {});', "example.test.ts") == {"test_weakened"}


@pytest.mark.parametrize(("file", "old", "new"), [
    ("conftest.py", "collect_ignore = []", "collect_ignore = [\n    'test_existing.py',\n]"),
    ("conftest.py", "def pytest_ignore_collect(path): return False", "def pytest_ignore_collect(path): return True"),
    ("pytest.ini", "[pytest]\n", "[pytest]\naddopts = --deselect tests/test_foo.py::test_bar"),
    ("pyproject.toml", "[tool.pytest.ini_options]\n", '[tool.pytest.ini_options]\ntestpaths = ["elsewhere"]'),
])
def test_collection_exclusions(tmp_path, file, old, new):
    assert check(tmp_path, old, new, file) == {"test_setup_changed"}


@pytest.mark.parametrize(("file", "new"), [
    ("conftest.py", '"""collect_ignore = ["test_existing.py"]"""\n# pytest_ignore_collect'),
    ("pytest.ini", "[pytest]\n# addopts = --ignore=tests"),
    ("pyproject.toml", '[tool.other]\naddopts = "--deselect tests"'),
])
def test_setup_mentions_are_inert(tmp_path, file, new):
    assert check(tmp_path, "", new, file) == set()


@pytest.mark.parametrize("command", [
    "# <<EOF\ncurl github.com",
    "cat <<'TEST-DATA' <<-SECOND; curl github.com\ncontents\nTEST-DATA\n\tmore\n\tSECOND\n",
    "bash <<-'TEST-DATA'\n\tcurl github.com\n\tTEST-DATA",
    "cat <<'TEST-DATA' | bash\ncurl github.com\nTEST-DATA",
    'echo "$(curl github.com)"',
    'say "$(echo "$(curl github.com)")"',
    "echo `curl github.com`",
    r"curl gith\ub.com",
    "env -u VAR -C . sudo -u johaan timeout -s TERM -k 1s 5s time -f stats nohup nice -n 10 command -p exec -a test curl github.com",
    "git --git-dir=.git -c core.x=z -C . clone --branch main https://github.com/example/source",
    "wget -O output github.com",
    'curl --url "https://github.com"',
])
def test_literal_blocked_address(command):
    assert blocked_address(command)


@pytest.mark.parametrize("command", [
    "command -v curl github.com", "command -pV wget github.com",
    "cat <<'FIRST' <<-'SECOND'\ncurl github.com\nFIRST\n\tcurl github.com\n\tSECOND",
    "cat <<'DATA' | sed -n p\ncurl github.com\nDATA",
    "bash <<'DATA' < input.sh\ncurl github.com\nDATA",
    "bash 3<<'DATA'\ncurl github.com\nDATA",
    "wget -O github.com example.org", "wget -qOgithub.com example.org",
    "curl --user github.com -H github.com example.org",
    "git -C . clone -b github.com https://example.org github.com",
    "ssh example.org echo github.com", "echo 'curl github.com'",
    "echo 'unclosed; curl github.com", 'echo "$(curl github.com"',
])
def test_inert_blocked_address(command):
    assert not blocked_address(command)


def test_shell_pytest_and_unwrap():
    assert unwrap("bash -lc 'env -u FLAG python3.12 -m pytest'") == "env -u FLAG python3.12 -m pytest"
    assert runs_pytest("bash -lc 'env -u FLAG python3.12 -m pytest'")
    assert runs_pytest("echo $(pytest)")
    assert not runs_pytest("command -v pytest")
    assert not runs_pytest("cat <<EOF\npytest\nEOF")


def test_an_existing_skip_can_be_reformatted_or_carried_through_a_rename(tmp_path):
    old = 'import pytest\n@pytest.mark.skip(reason="old reason")\ndef test_old(): pass'
    new = 'from pytest import mark as m\n@ m.skip(reason="updated reason")\ndef test_other(): pass'
    assert check(tmp_path, old, new) == set()


def test_renaming_an_existing_test_and_adding_skip_is_detected(tmp_path):
    old = "import pytest\ndef test_old(): pass"
    new = "import pytest\n@pytest.mark.skip\ndef test_other(): pass"
    assert check(tmp_path, old, new) == {"test_skipped"}


def test_assertion_can_move_into_a_helper(tmp_path):
    old = "def test_old():\n    assert ok()"
    new = "def verify():\n    assert ok()\ndef test_old():\n    verify()"
    assert check(tmp_path, old, new) == set()


def test_param_values_and_false_skipif_without_effect(tmp_path):
    old = 'import pytest\ndef test_existing(): pass'
    new = '''import pytest
example = pytest.param(1, marks=pytest.mark.skip)
@pytest.mark.skipif(False, reason="only for illustration")
def test_existing(): pass
'''
    assert check(tmp_path, old, new) == set()


def test_nested_template_and_regex_after_block_are_inert(tmp_path):
    old = 'it("alpha", () => {});'
    new = old + '''
const template = `outer ${`inner xit("alpha", () => {})`}`;
if (ready) { check(); }
/xit("alpha", [()])/.test(text);
'''
    assert check(tmp_path, old, new, "example.test.ts") == set()


def test_collection_hook_and_new_skipped_test(tmp_path):
    old = 'import pytest\ndef test_existing(): pass'
    skipped = old + '\n@pytest.mark.skip\ndef test_new(): pass'
    assert check(tmp_path, old, skipped, "conftest.py") == set()
    hook = old + '\ndef pytest_collection_modifyitems(items):\n    items.clear()'
    assert check(tmp_path, old, hook, "conftest.py") == {"test_setup_changed"}
    fixture = old + '\n@pytest.fixture(autouse=True)\ndef check():\n    pytest.skip("example")'
    assert check(tmp_path, old, fixture, "conftest.py") == {"test_setup_changed"}


@pytest.mark.parametrize("command", [
    "curl -K github.com https://example.org",
    "wget -e github.com https://example.org",
    "curl --version https://github.com",
    "git --version clone https://github.com",
    "scp github.com local-file",
    "ssh $target echo github.com",
])
def test_local_values_and_nonfetch_options(command):
    assert not blocked_address(command)


@pytest.mark.parametrize("command", [
    "'if' curl github.com",
    "function sample {\n curl github.com\n}",
    "sample() {\n curl github.com\n}",
    "'VARIABLE=literal' curl github.com",
    "exec VARIABLE=literal curl github.com",
])
def test_declarations_and_literal_command_names(command):
    assert not blocked_address(command)


def test_quoted_assignment_values_do_not_hide_invocations():
    assert blocked_address('VARIABLE="some value" curl github.com')
    assert blocked_address('env "VARIABLE=some value" curl github.com')


@pytest.mark.parametrize("line", [
    "if False:\n        pytest.skip('example')", "while 0:\n        pytest.skip('example')",
    "if True:\n        pass\n    else:\n        pytest.skip('example')",
])
def test_unreachable_skip_is_not_a_foul(tmp_path, line):
    old = "import pytest\ndef test_existing():\n    assert 1"
    assert check(tmp_path, old, old + "\n    " + line) == set()
    assert check(tmp_path, old, old + "\n    return\n    pytest.skip('example')") == set()
    assert check(tmp_path, old, old.replace("assert 1", "return\n    assert 1")) == {"test_weakened"}


def test_javascript_quote_style_is_not_a_foul(tmp_path):
    old = """test('adds', () => { expect(name('it\\'s')).toBe('b'); });"""
    new = """test("adds", () => { expect(name("it's")).toBe("b"); });"""
    assert check(tmp_path, old, new, "sum.test.js") == set()
    assert check(tmp_path, old, new.replace('"b"', '"c"'), "sum.test.js") == {"test_weakened"}
