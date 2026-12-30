"""Recognize changes to Python test files that certainly leave the original tests alone.

Everything here is a list of what is known to be fine. Anything else, known or not, is for a person to judge.

Two moments matter. While pytest loads the files, new code could still change which tests there are, so only plain data is
allowed then. Inside a test or helper more is allowed, but nothing that can reach pytest, other files' tests or the system.
"""

import ast
import builtins
import re
import sys
import unittest
from collections import Counter
from functools import cached_property
from pathlib import PurePosixPath

MAX_DEPTH = 5  # Classes in classes. Nobody writes more, and it takes long to read.
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
# The parts of modules that cannot reach other tests. No other part and no other standard module is known to be fine.
MODULES = {module: frozenset(names.split()) for module, names in {
    "__future__": "annotations",
    "base64": "b64decode b64encode urlsafe_b64decode urlsafe_b64encode",
    "collections": "ChainMap Counter OrderedDict defaultdict deque namedtuple",
    "csv": "DictReader DictWriter reader writer",
    "dataclasses": "FrozenInstanceError asdict astuple dataclass field replace",
    "datetime": "UTC date datetime time timedelta timezone",
    "decimal": "Decimal InvalidOperation ROUND_CEILING ROUND_DOWN ROUND_FLOOR ROUND_HALF_EVEN ROUND_HALF_UP ROUND_UP",
    "fractions": "Fraction",
    "functools": "partial reduce",
    "hashlib": "md5 sha1 sha256 sha512",
    "io": "BytesIO StringIO",
    "itertools": """accumulate chain combinations combinations_with_replacement count cycle dropwhile groupby islice pairwise
        permutations product repeat starmap takewhile zip_longest""",
    "json": "JSONDecodeError dumps loads",
    "math": """ceil comb copysign cos dist e exp fabs factorial floor fmod fsum gcd hypot inf isclose isfinite isinf isnan isqrt lcm
        log log10 log2 nan perm pi pow prod radians sin sqrt tan trunc""",
    "numbers": "Integral Number Rational Real",
    "pathlib": "Path PurePath PurePosixPath",
    "random": "Random choice randint random randrange sample seed shuffle uniform",
    "re": "IGNORECASE MULTILINE compile escape findall finditer fullmatch match search split sub",
    "statistics": "mean median mode pstdev stdev variance",
    "string": "ascii_letters ascii_lowercase ascii_uppercase digits printable punctuation whitespace",
    "tempfile": "TemporaryDirectory",
    "textwrap": "dedent indent",
    "time": "monotonic perf_counter time",
    "typing": "Any Callable Iterable Iterator NamedTuple Optional Sequence Union",
    "unittest": "TestCase expectedFailure skip skipIf skipUnless",
    "uuid": "UUID uuid4",
    "zoneinfo": "ZoneInfo",
    "pytest": "approx deprecated_call fail fixture importorskip mark param raises skip warns xfail",
}.items()}
BUILTINS = frozenset("""Ellipsis False None NotImplemented True abs all any ascii bin bool bytearray bytes callable chr complex dict
    divmod enumerate filter float format frozenset hash hex int isinstance issubclass iter len list map max min next object oct ord
    pow print range repr reversed round set slice sorted staticmethod classmethod str sum super tuple type zip""".split())
# What may be called while the files are loaded. None of these runs a function that it is given.
PLAIN = frozenset("""abs bool bytes chr dict divmod float frozenset int len list max min ord range repr round set sorted str sum tuple
    zip enumerate""".split())
CONSTRUCTORS = frozenset({"collections", "dataclasses", "datetime", "decimal", "fractions", "math", "pathlib", "pytest", "re", "uuid", "zoneinfo"})
# These lead from an ordinary object to pytest, to a frame or to code, or change an object from outside.
ATTRIBUTES = frozenset("""MonkeyPatch call_soon cls compile config delattr delitem eval exec exit frame get_type_hints getfixturevalue
    globals item locals main modules monkeypatch node obj patch pluginmanager register reload request run session setattr setitem
    setprofile settrace syspath_prepend tb traceback""".split())
MUTATORS = frozenset("""add append clear discard extend insert next pop popitem remove reverse setdefault sort update write""".split())
METHODS = frozenset("""__init__ __repr__ __str__ __eq__ __hash__ __len__ __iter__ __next__ __contains__ __enter__ __exit__
    __call__ __lt__ __getitem__""".split())
FIXTURES = frozenset("""cache capfd capfdbinary caplog capsys capsysbinary doctest_namespace monkeypatch pytestconfig record_property
    record_testsuite_property record_xml_attribute recwarn request tmp_path tmp_path_factory tmpdir tmpdir_factory""".split())
BASES = frozenset({"object", "unittest.TestCase", "TestCase", "Exception", "ValueError"})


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


def constant(node):
    return node is None or isinstance(node, ast.Constant) or isinstance(node, ast.Tuple) and all(map(constant, node.elts)) or (
        isinstance(node, ast.UnaryOp) and constant(node.operand))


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
    def data(self):
        """Names of original lists and the like, and of fixtures that live longer than one test. Changing one changes a test."""
        found = set()
        for tree in self.trees:
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and not constant(node.value):
                    found.update(bound(node) or ())
                elif isinstance(node, FUNCTIONS) and any("scope" in ast.unparse(item) for item in node.decorator_list):
                    found.add(node.name)
        return found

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
        self.modules = {}   # The name of each imported module in this file.
        self.sources = {}   # Where each other imported name comes from.
        self.own = set()    # What stands for a function or class of these test files.

    def file(self, before, after, *, shared=False):
        """Whether a file still does all that it did, apart from its tests, and does nothing else that could matter.

        shared says that other files can use its names, as pytest does with conftest.py.
        """
        for node in ast.walk(after):
            for level, module, name, given in imported(node):
                if name is None:
                    self.modules[given or module.partition(".")[0]] = module if given else module.partition(".")[0]
                else:
                    self.sources[given] = module
            if isinstance(node, DEFINITIONS):
                self.own.add(node.name)
        self.own |= {name for names in (self.modules, self.sources) for name, module in names.items()
                     if module not in MODULES and not self.ours(module)}
        given = [(bound(node) or [], {item.id for item in ast.walk(node.value) if isinstance(item, ast.Name)})
                 for node in ast.walk(after) if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value]
        for _ in range(4):  # Another name for the same thing.
            self.own.update(name for names, values in given if values & self.own for name in names)
        if any(values & self.own and not self.own.issuperset(names) for names, values in given):
            return False
        return self.scope(before.body if before else [], after.body, existing=shared or before is not None)

    def scope(self, old, new, *, existing, in_class=False, depth=0):
        if depth > MAX_DEPTH:
            return False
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
                if not self.edited(same, node, method=in_class, depth=depth):
                    return False
                continue
            if names and {*names} <= {"collect_ignore", "collect_ignore_glob"} and not in_class and literal(node.value):
                continue  # What it hides is compared with the original files elsewhere.
            for name in names:
                if in_class and not existing and (name in METHODS or name in {"setUp", "tearDown", "setup_method", "teardown_method"}):
                    continue
                if special(name) or existing and name in self.original.mentioned or not in_class and hasattr(builtins, name):
                    return False
            if not self.definition(node, in_class=in_class, depth=depth):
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

    def edited(self, old, new, *, method=False, depth=0):
        """An original test or class that changed. What a test checks is compared elsewhere."""
        if type(old) is not type(new):
            return False
        if isinstance(new, ast.ClassDef):
            for item in new.decorator_list:
                if not self.expression(item, top=True):
                    return False

            def header(node):
                return [ast.dump(item) for item in (*node.bases, *node.keywords)], [
                    ast.dump(item) for item in node.decorator_list if called(item) not in SKIPS]
            return header(old) == header(new) and self.scope(old.body, new.body, existing=True, in_class=True, depth=depth + 1)
        if not new.name.startswith("test"):
            return False
        return signature(old) == signature(new) and self.function(new, original=old, method=method)

    def definition(self, node, *, in_class, depth=0):
        """A test, helper, class or constant with a new name."""
        if isinstance(node, ast.ClassDef):
            methods = {item.name for item in node.body if isinstance(item, FUNCTIONS)}
            built = "__init__" in methods or any(called(item) in {"dataclass", "dataclasses.dataclass"} for item in node.decorator_list)
            if methods & METHODS and (not built or any("TestCase" in ast.unparse(base) for base in node.bases)):
                return False  # pytest makes and compares an object of every test class while it looks for tests.
            return (not node.keywords and all(ast.unparse(base) in BASES for base in node.bases)
                    and all((called(item) in {"dataclass", "dataclasses.dataclass"} or self.mark(item))
                            and self.expression(item, top=True) for item in node.decorator_list)
                    and self.scope([], node.body, existing=False, in_class=True, depth=depth + 1))
        if isinstance(node, FUNCTIONS):
            return all(self.decorator(item) for item in node.decorator_list) and self.function(node, method=in_class)
        return self.expression(node, top=True)

    @staticmethod
    def mark(node):
        return called(node).startswith(("pytest.mark.", "mark.", "unittest."))

    def decorator(self, node):
        name = called(node)
        if name in {"pytest.fixture", "fixture"}:
            return not isinstance(node, ast.Call) or not node.args and all(
                word.arg in {"scope", "params", "ids"} for word in node.keywords) and self.expression(node, top=True)
        return (name in {"staticmethod", "classmethod"} or self.mark(node)) and self.expression(node, top=True)

    def function(self, node, original=None, *, method=False):
        """Whether a body only works with its own values. An edited original test may not change values either."""
        names = [item for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)]
        parameters = [item.arg for item in ast.walk(node) if isinstance(item, ast.arg)]
        local = {item.id for item in names}
        # self is this object only when the method gets it that way and nothing else is called like that.
        first = [*node.args.posonlyargs, *node.args.args][:1]
        mine = (method and bool(first) and first[0].arg == "self" and parameters.count("self") == 1 and "self" not in local
                and not any(called(item) in {"staticmethod", "classmethod"} for item in node.decorator_list))
        if {"request", "pytestconfig"} & set(parameters):
            return False
        for item in (node.args, *filter(None, [node.returns]), *node.decorator_list):  # Type hints run too.
            if not self.expression(item, top=True):
                return False
        known = {ast.dump(item) for item in ast.walk(original) if isinstance(item, ast.stmt)} if original else set()
        for statement in node.body:
            if ast.dump(statement) in known or original is None and ast.dump(statement) in self.original.statements:
                continue
            if not self.expression(statement, local, top=False, strict=original is not None, mine=mine):
                return False
        return True

    def expression(self, tree, local=frozenset(), *, top, strict=False, mine=False):
        """top says that this runs while pytest loads the file."""
        if top and not self.loads(tree):
            return False
        members = set()  # Names of modules that are only used to reach one of their listed parts.
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if not all(self.imports(part, False, {}) for part in imported(node)):
                    return False
            elif isinstance(node, (ast.Global, ast.Nonlocal, ast.Delete)):
                return False
            elif isinstance(node, ast.Name):
                if not self.name(node, members) or strict and node.id in MUTATORS:
                    return False
            elif isinstance(node, ast.NamedExpr) and (top or strict):
                return False
            elif isinstance(node, ast.Call) and not self.call(node, top=top):
                return False
            elif isinstance(node, ast.Attribute):
                if not self.attribute(node, members) or strict and node.attr in MUTATORS:
                    return False
                if isinstance(node.ctx, ast.Store) and not (
                        mine and isinstance(node.value, ast.Name) and node.value.id == "self" and self.free(node.attr)):
                    return False
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
                if not (isinstance(node.value, ast.Name) and node.value.id in local):
                    return False
        return True

    def free(self, name):
        return not (name.startswith(("test", "assert")) or special(name) or name in self.original.mentioned or name in self.own)

    def name(self, node, members):
        name = node.id
        if name.startswith("__") or name in self.original.tests or name in self.original.data:
            return False
        if name in self.modules:
            return id(node) in members  # A module by itself could be given another name.
        if hasattr(builtins, name) and name not in BUILTINS:
            kind = getattr(builtins, name)
            return isinstance(kind, type) and issubclass(kind, Exception)
        return True

    def attribute(self, node, members):
        module = self.modules.get(node.value.id) if isinstance(node.value, ast.Name) else None
        if module is not None:
            members.add(id(node.value))
            if module in MODULES:
                return node.attr in MODULES[module]
            if node.attr in sys.stdlib_module_names or node.attr in {"pytest", "pluggy"}:
                return False  # The project's own import of a system module.
        return not (node.attr in ATTRIBUTES or node.attr in self.original.tests or node.attr.startswith(("_", "test_", "f_", "gi_", "cr_", "ag_"))
                    or node.attr.endswith(("_frame", "_code", "_globals")))

    def call(self, node, *, top):
        name = called(node)
        if name in SKIPS:
            conditions = [*(node.args[:1] if not name.endswith(".skip") else ()),
                          *(word.value for word in node.keywords if word.arg == "condition")]
            # pytest runs a condition that is written as text.
            return not any(isinstance(item, (ast.Constant, ast.JoinedStr)) and not isinstance(getattr(item, "value", ""), bool)
                           for item in conditions)
        if not top:
            return True
        function = node.func
        if isinstance(function, ast.Name):
            source = self.sources.get(function.id)
            return function.id not in self.own and (
                function.id in PLAIN and source is None or source in CONSTRUCTORS or self.ours(source))
        if isinstance(function, ast.Attribute):
            if isinstance(function.value, ast.Name) and function.value.id in self.modules:
                module = self.modules[function.value.id]
                return module in CONSTRUCTORS or self.ours(module)
            return isinstance(function.value, ast.Constant) or name.startswith(("pytest.mark.", "mark."))
        return False

    def loads(self, tree):
        """While a file is loaded, a function of the tests may stand in a table, but nothing may be able to run it."""
        tables, calls = set(), []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = called(node)
                if name in {"pytest.mark.parametrize", "mark.parametrize"}:
                    values = [*node.args[1:2], *(word.value for word in node.keywords if word.arg == "argvalues")]
                elif name in {"pytest.param", "param"}:
                    values = node.args
                elif name in {"pytest.fixture", "fixture"}:
                    values = [word.value for word in node.keywords if word.arg == "params"]
                else:
                    calls.append(node)
                    continue
                tables.update(id(item) for value in values for item in ast.walk(value))
        named = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in self.own]
        if isinstance(tree, (ast.Assign, ast.AnnAssign)):
            return not named or not calls
        return not named or not calls and all(id(node) in tables for node in named)

    def ours(self, module):
        """Whether this is the project itself. Its code is graded, and API.md names what it could do as a known limit."""
        return module is not None and module.partition(".")[0] in self.original.packages

    def imports(self, part, existing, before):
        level, module, name, given = part
        meant = given or module.partition(".")[0]
        root = module.partition(".")[0]
        if name == "*":
            return False
        if part not in self.original.imports or existing and repr([part]) not in before.get(meant, ()):
            if special(meant) and meant not in RESERVED or existing and meant in self.original.mentioned or hasattr(builtins, meant):
                return False
        if meant in RESERVED and not (module == meant or root in {"pytest", "dataclasses"} and name == meant):
            return False
        if root in MODULES or root in sys.stdlib_module_names or root in {"_pytest", "pluggy"}:
            if root == "pytest" and given and name is None:
                return False
            return module in MODULES and (name is None or name in MODULES[module])
        words = [*module.split("."), name or ""]
        if any(word.startswith(("test_", "Test", "_")) or word.endswith("_test") or word in ATTRIBUTES
               or word and word in {"sys", "os", "builtins", "importlib", "pytest"} for word in words):
            return False
        return bool(level) or root in self.original.packages or module in self.original.modules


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
    lines = after.splitlines()[:4]  # Python looks at two. More never hurts, whatever counts as a line.
    if any((match := CODING.match(line)) and match[1].lower() not in {"utf-8", "utf8"} for line in lines) or re.search(
            r"\r(?!\n)|[\0\x1a]", after):
        return False  # Python would read other code than we do.
    try:
        shared = PurePosixPath(path).name == "conftest.py"
        if before is None and not shared and shadows(path, original.packages, folders):
            return False
        return Check(original).file(None if before is None else ast.parse(before), ast.parse(after), shared=shared)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
