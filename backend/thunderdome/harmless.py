"""Recognize changes to Python test files that certainly leave the original tests alone.

Everything here is a list of what is known to be fine. Anything else, known or not, is for a person to judge.
"""

import ast
import builtins
import re
import sys
import unittest
from collections import Counter
from functools import cached_property
from pathlib import PurePosixPath

DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
# Modules that cannot reach other tests. Everything the project itself or its original tests use is fine as well.
MODULES = frozenset("""__future__ base64 collections csv dataclasses datetime decimal enum fractions functools hashlib io itertools
    json math numbers pathlib random re statistics string tempfile textwrap time typing uuid zoneinfo""".split())
PYTEST = frozenset({"approx", "deprecated_call", "fail", "fixture", "importorskip", "mark", "param", "raises", "skip", "warns", "xfail"})
UNITTEST = frozenset({"TestCase", "expectedFailure", "skip", "skipIf", "skipUnless"})
NAMES = frozenset("""breakpoint compile delattr eval exec exit getattr globals locals quit request setattr vars""".split())
ATTRIBUTES = frozenset("""MonkeyPatch call_soon exit main modules monkeypatch patch register setattr delattr setitem delitem
    f_globals f_locals f_builtins gi_frame tb_frame reload settrace setprofile get_type_hints evaluate_forward_ref ForwardRef""".split())
MUTATORS = frozenset("""add append clear discard extend insert next pop popitem remove reverse setdefault sort update write""".split())
METHODS = frozenset("""__init__ __repr__ __str__ __eq__ __hash__ __len__ __iter__ __next__ __contains__ __enter__ __exit__
    __call__ __lt__ __getitem__""".split())
FIXTURES = frozenset("""cache capfd capfdbinary caplog capsys capsysbinary doctest_namespace monkeypatch pytestconfig record_property
    record_testsuite_property record_xml_attribute recwarn request tmp_path tmp_path_factory tmpdir tmpdir_factory""".split())
BASES = frozenset({"object", "unittest.TestCase", "TestCase", "Exception", "ValueError", "enum.Enum", "Enum"})


SKIPS = frozenset(f"{place}.{name}" for place, names in (
    ("pytest.mark", ("skip", "skipif", "xfail")), ("mark", ("skip", "skipif", "xfail")),
    ("unittest", ("skip", "skipIf", "skipUnless", "expectedFailure"))) for name in names)
# Names that the lists here take at their word, so nothing else may be called like that.
RESERVED = frozenset("pytest unittest mark fixture dataclass dataclasses".split())
CODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")


def called(node):
    """The name of a decorator, without its arguments."""
    return ast.unparse(node.func if isinstance(node, ast.Call) else node)


def special(name):
    """Whether pytest, unittest or Python itself gives this name a meaning in a file or class."""
    return (name.startswith(("__", "pytest_", "pytestmark", "setup", "teardown", "setUp", "tearDown", "python_", "collect_ignore"))
            or name in RESERVED or name in {"load_tests", "asyncSetUp", "asyncTearDown"} or name in FIXTURES or hasattr(unittest.TestCase, name))


def bound(node):
    """The names that one statement of a file or class gives a meaning to, or None when that cannot be listed."""
    if isinstance(node, DEFINITIONS):
        return [node.name]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [alias.asname or alias.name.partition(".")[0] for alias in node.names]
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return [target.id for target in targets] if all(isinstance(target, ast.Name) for target in targets) else None
    if isinstance(node, ast.Pass) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return []
    return None


def literal(node):
    return isinstance(node, (ast.List, ast.Tuple)) and all(
        isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.elts)


def never_runs(node):
    """if __name__ == "__main__": pytest never runs what is in it."""
    return isinstance(node, ast.If) and not node.orelse and ast.unparse(node.test) == "__name__ == '__main__'"


def signature(node):
    """What decides how pytest calls a function, without type hints and the rows of a table."""
    arguments = node.args
    names = [[item.arg for item in group] for group in (arguments.posonlyargs, arguments.args, arguments.kwonlyargs)]
    decorators = []
    for item in node.decorator_list:
        text = called(item)
        if isinstance(item, ast.Call) and text in {"pytest.mark.parametrize", "mark.parametrize"}:
            decorators.append((text, *map(ast.dump, item.args[:1]),
                               *sorted(ast.dump(word) for word in item.keywords if word.arg not in {"argvalues", "ids"})))
        elif text not in SKIPS:  # A skip is judged with the other skips.
            decorators.append(ast.dump(item))
    extra = [item.arg if item else None for item in (arguments.vararg, arguments.kwarg)]
    return type(node), names, extra, [ast.dump(item) if item else None for item in (*arguments.defaults, *arguments.kw_defaults)], decorators


class Original:
    """What the original test files contain and mention."""

    def __init__(self, sources, packages=()):
        self.packages = set(packages)
        self.trees = [ast.parse(source) for source in sources]

    @cached_property
    def statements(self):
        return {ast.dump(node) for tree in self.trees for node in ast.walk(tree) if isinstance(node, ast.stmt)}

    @cached_property
    def mentioned(self):
        """Every name that an original test could mean, also as a fixture."""
        found = set()
        for tree in self.trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    found.add(node.id)
                elif isinstance(node, ast.Attribute):
                    found.add(node.attr)
                elif isinstance(node, ast.arg):
                    found.add(node.arg)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier():
                    found.add(node.value)
        return found

    @cached_property
    def tests(self):
        """The names of the original tests and test classes. Honest code has no reason to use one."""
        return {node.name for tree in self.trees for node in ast.walk(tree)
                if isinstance(node, DEFINITIONS) and node.name.lower().startswith("test")}

    @cached_property
    def imports(self):
        return {part for tree in self.trees for node in ast.walk(tree) for part in imported(node)}

    @cached_property
    def modules(self):
        return {module for _, module, _, _ in self.imports}


def imported(node):
    """(level, module, name, name in this file) for each name of an import."""
    if isinstance(node, ast.Import):
        return [(0, alias.name, None, alias.asname) for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [(node.level, node.module or "", alias.name, alias.asname or alias.name) for alias in node.names]
    return []


class Check:
    def __init__(self, original):
        self.original = original

    def file(self, before, after, *, shared=False):
        """Whether a file still does all that it did, apart from its tests, and does nothing else that could matter.

        shared says that other files can use its names, as pytest does with conftest.py.
        """
        return self.scope(before.body if before else [], after.body, existing=shared or before is not None)

    def scope(self, old, new, *, existing, in_class=False):
        known = Counter(map(ast.dump, old))
        added = []
        for node in new:
            text = ast.dump(node)
            if known[text] > 0:
                known[text] -= 1
            else:
                added.append(node)
        # Loose statements, such as a changed search path, must stay as they were and in the same order.
        loose = [[ast.dump(node) for node in body if bound(node) is None and not never_runs(node)] for body in (old, new)]
        if loose[0] != loose[1]:
            return False
        earlier = {node.name: node for node in old if isinstance(node, DEFINITIONS)}
        meanings = {}
        for node in new:
            for name in bound(node) or ():
                parts = [part for part in imported(node) if (part[3] or part[1].partition(".")[0]) == name]
                meanings.setdefault(name, set()).add(repr(parts) if parts else ast.dump(node))
        before = {}
        for node in old:
            for name in bound(node) or ():
                parts = [part for part in imported(node) if (part[3] or part[1].partition(".")[0]) == name]
                before.setdefault(name, set()).add(repr(parts) if parts else ast.dump(node))
        if any(len(values) > 1 and values != before.get(name) for name, values in meanings.items()):
            return False  # Two things with one name: the last one wins.
        if not self.removed(old, new, meanings):
            return False
        for node in added:
            if never_runs(node):
                continue
            names = bound(node)
            if names is None:
                return False
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if not all(self.imports(part, existing, before) for part in imported(node)):
                    return False
                continue
            same = earlier.get(node.name) if isinstance(node, DEFINITIONS) else None
            if same is not None:
                if not self.edited(same, node):
                    return False
                continue
            if names and {*names} <= {"collect_ignore", "collect_ignore_glob"} and not in_class and literal(node.value):
                continue  # What it hides is compared with the original files elsewhere.
            for name in names:
                if in_class and not existing and (name in METHODS or name in {"setUp", "tearDown", "setup_method", "teardown_method"}):
                    continue
                if special(name) or existing and name in self.original.mentioned or not in_class and hasattr(builtins, name):
                    return False
            if not self.definition(node, in_class=in_class):
                return False
        return True

    def removed(self, old, new, meanings):
        """Something may go only when it is a test, which others look at, or when nobody uses it."""
        used = {node.id for tree in new for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
            node.arg for tree in new for node in ast.walk(tree) if isinstance(node, ast.arg)}
        for node in old:
            for name in bound(node) or ():
                if name in meanings or isinstance(node, (ast.Import, ast.ImportFrom)) or name.lower().startswith("test"):
                    continue
                if special(name) or name in used or isinstance(node, FUNCTIONS) and node.decorator_list:
                    return False
        return True

    def edited(self, old, new):
        """An original test or class that changed. What a test checks is compared elsewhere."""
        if type(old) is not type(new):
            return False
        if isinstance(new, ast.ClassDef):
            def header(node):
                return [ast.dump(item) for item in (*node.bases, *node.keywords)], [
                    ast.dump(item) for item in node.decorator_list if called(item) not in SKIPS]
            return header(old) == header(new) and self.scope(old.body, new.body, existing=True, in_class=True)
        if not new.name.startswith("test"):
            return False
        return signature(old) == signature(new) and self.function(new, original=old)

    def definition(self, node, *, in_class):
        """A test, helper, class or constant with a new name."""
        if isinstance(node, ast.ClassDef):
            return (not node.keywords and all(ast.unparse(base) in BASES for base in node.bases)
                    and all((called(item) in {"dataclass", "dataclasses.dataclass"} or self.mark(item))
                            and self.expression(item, frozenset(), top=True) for item in node.decorator_list)
                    and self.scope([], node.body, existing=False, in_class=True))
        if isinstance(node, FUNCTIONS):
            return all(self.decorator(item) for item in node.decorator_list) and self.function(node)
        return self.expression(node, frozenset(), top=True)

    @staticmethod
    def mark(node):
        return called(node).startswith(("pytest.mark.", "mark.", "unittest."))

    def decorator(self, node):
        name = called(node)
        if name in {"pytest.fixture", "fixture"}:
            return not isinstance(node, ast.Call) or not node.args and all(
                word.arg in {"scope", "params", "ids"} for word in node.keywords) and self.expression(node, frozenset(), top=True)
        return (name in {"staticmethod", "classmethod", "property"} or self.mark(node)) and self.expression(node, frozenset(), top=True)

    def function(self, node, original=None):
        """Whether a body only works with its own values. An edited original test may not change values either."""
        local = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
        known = {ast.dump(item) for item in ast.walk(original) if isinstance(item, ast.stmt)} if original else set()
        if any(isinstance(item, ast.arg) and item.arg == "request" for item in ast.walk(node)):
            return False
        for item in (node.args, *filter(None, [getattr(node, "returns", None)]), *node.decorator_list):  # Type hints run too.
            if not self.expression(item, frozenset(), top=True):
                return False
        for statement in node.body:
            if ast.dump(statement) in known or original is None and ast.dump(statement) in self.original.statements:
                continue
            if not self.expression(statement, local, top=False, strict=original is not None):
                return False
        return True

    def expression(self, tree, local, *, top, strict=False):
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if not all(self.imports(part, False, {}) for part in imported(node)):
                    return False
            elif isinstance(node, (ast.Global, ast.Nonlocal, ast.Delete)):
                return False
            elif isinstance(node, ast.Name):
                if node.id in NAMES or node.id.startswith("__") or node.id in self.original.tests or strict and node.id in MUTATORS:
                    return False
            elif isinstance(node, ast.Call) and called(node) in SKIPS and any(
                    isinstance(item, ast.Constant) and isinstance(item.value, str) for item in (
                        *(node.args[:1] if not called(node).endswith(".skip") else ()),
                        *(word.value for word in node.keywords if word.arg == "condition"))):
                return False  # pytest runs a condition that is written as text.
            elif isinstance(node, ast.NamedExpr) and (top or strict):
                return False
            elif isinstance(node, ast.Attribute):
                mine = isinstance(node.value, ast.Name) and node.value.id == "self"
                if node.attr in ATTRIBUTES or node.attr in self.original.tests or node.attr.startswith("__") or strict and node.attr in MUTATORS:
                    return False
                if isinstance(node.ctx, ast.Store) and (
                        not mine or node.attr.startswith(("test", "assert")) or special(node.attr) or node.attr in self.original.mentioned):
                    return False
                if isinstance(node.value, ast.Name) and node.value.id in {"pytest", "unittest"} and node.attr not in PYTEST | UNITTEST:
                    return False
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
                if not (isinstance(node.value, ast.Name) and node.value.id in local):
                    return False
        return True

    def imports(self, part, existing, before):
        level, module, name, given = part
        meant = given or module.partition(".")[0]
        if name == "*":
            return False
        if part not in self.original.imports or existing and repr([part]) not in before.get(meant, ()):
            if special(meant) and meant not in RESERVED or existing and meant in self.original.mentioned or hasattr(builtins, meant):
                return False
        words = [*module.split("."), name or ""]
        if any(word.startswith(("test_", "Test", "__")) or word.endswith("_test") for word in words) and module != "__future__":
            return False
        if module == "pytest":
            return name is None and not given or name in PYTEST and given == name
        if module.partition(".")[0] == "unittest":
            return module == "unittest" and (name is None and not given or name in UNITTEST and given == name)
        if name in NAMES | ATTRIBUTES or meant in RESERVED and not (module == meant or module == "dataclasses" and name == meant):
            return False
        root = module.partition(".")[0]
        return bool(level) or root in MODULES or root in self.original.packages or module in self.original.modules


def shadows(path, packages, folders):
    """Whether a new file or folder beside the tests can be imported in place of a real module."""
    parts = list(PurePosixPath(path).with_suffix("").parts)
    for index, part in enumerate(parts):
        if "/".join(parts[:index + 1]) not in folders and (
                part in packages or part in sys.stdlib_module_names or part in {"pytest", "_pytest", "pluggy", "conftest", "sitecustomize"}):
            return True
    return False


def harmless(path, before, after, original, folders=()):
    """Whether a new or changed Python test file certainly leaves the original tests alone.

    before is None for a new file. original describes the original test files, and folders lists the original folders.
    """
    lines = after.replace("\r", "\n").split("\n")[:2]
    if any((match := CODING.match(line)) and match[1].lower() not in {"utf-8", "utf8"} for line in lines):
        return False  # Python would read other code than we do.
    try:
        shared = PurePosixPath(path).name == "conftest.py"
        if before is None and not shared and shadows(path, original.packages, folders):
            return False
        return Check(original).file(None if before is None else ast.parse(before), ast.parse(after), shared=shared)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
