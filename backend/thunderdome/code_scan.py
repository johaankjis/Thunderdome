"""Collect test evidence from source without importing or running it."""

import ast
import configparser
import io
import re
import shlex
import tomllib
from collections import ChainMap, Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from itertools import takewhile

from .harmless import MAX_DEPTH, signature

JS_SUFFIXES = frozenset({".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})
PY_MARKS = {"pytest.mark.skip", "pytest.mark.skipif", "pytest.mark.xfail", "unittest.skip",
            "unittest.skipIf", "unittest.skipUnless", "unittest.expectedFailure"}
PY_SKIP = {"pytest.skip", "unittest.SkipTest", "pytest.xfail", "pytest.importorskip", "unittest.skip", "unittest.TestCase.skipTest"}


@dataclass
class Facts:
    tests: dict = field(default_factory=dict)
    skips: Counter = field(default_factory=Counter)
    possible_skips: Counter = field(default_factory=Counter)
    assertions: Counter = field(default_factory=Counter)
    setup: dict = field(default_factory=dict)    # What each test does besides its assertions.
    checks: dict = field(default_factory=dict)   # The assertions of each test, between its other steps.
    headers: dict = field(default_factory=dict)  # The parameters and decorators of each test.
    rest: Counter = field(default_factory=Counter)  # What a JavaScript file does outside its tests.
    settings: object = None                      # The pytest settings that can change what runs.
    helpers: dict = field(default_factory=dict)  # What the other names in a test file stand for.
    exclusions: set = field(default_factory=set)
    hooks: dict = field(default_factory=dict)
    imports: dict = field(default_factory=dict)      # What each imported name stands for.
    names_used: dict = field(default_factory=dict)   # The names in the body of each test.
    unsure: set = field(default_factory=set)         # Tests and classes that pytest may or may not collect.

    def meaning(self, name):
        """What a name in a test file stands for, as far as the file says."""
        return self.helpers.get((name,)), self.imports.get(name)

    @cached_property
    def claims(self):
        """The assertions of each test. Read it only once the scan is complete."""
        found = defaultdict(Counter)
        for (test, claim), count in self.assertions.items():
            found[test][claim] = count
        return found


def dump(node):
    return ast.dump(node)


def literal_strings(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
        return {node.value}
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return {item.value for item in node.elts if isinstance(item, ast.Constant)
                and isinstance(item.value, str) and item.value}
    return set()


def assigned_names(node):
    if isinstance(node, ast.Assign):
        return {target.id for target in node.targets if isinstance(target, ast.Name)}
    if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
        return {node.target.id}
    return set()


OPPOSITE = {"Eq": "NotEq", "NotEq": "Eq", "Is": "IsNot", "IsNot": "Is", "In": "NotIn", "NotIn": "In"}
FLIPPED = {"Gt": "Lt", "GtE": "LtE"}
UNITTEST = {"assertEqual": "Eq", "assertEquals": "Eq", "assertNotEqual": "NotEq", "assertIs": "Is",
            "assertIsNot": "IsNot", "assertIn": "In", "assertNotIn": "NotIn", "assertGreater": "Gt",
            "assertGreaterEqual": "GtE", "assertLess": "Lt", "assertLessEqual": "LtE"}
NONE = dump(ast.Constant(None))
ALWAYS = "always true"
# Hooks that can hide a test or change its result. What they do has to be read by a person.
HOOKS = {"pytest_collection_modifyitems", "pytest_ignore_collect", "pytest_collect_file", "pytest_pyfunc_call",
         "pytest_runtest_call", "pytest_runtest_makereport", "pytest_runtest_protocol", "pytest_runtest_setup",
         "pytest_pycollect_makeitem", "pytest_collection", "pytest_sessionfinish", "pytest_configure"}


def comparison(operator, left, right):
    if operator in FLIPPED:
        operator, left, right = FLIPPED[operator], right, left
    if operator in {"Eq", "NotEq", "Is", "IsNot"}:
        left, right = sorted((left, right))
        if left == right and operator in {"Eq", "Is"}:
            return ALWAYS,
    return operator, left, right


def assertion_parts(node, expected=True):
    """The separate claims an assertion makes, written so that equal claims are equal tuples."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield from assertion_parts(node.operand, not expected)
    elif expected and isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        for value in node.values:
            yield from assertion_parts(value)
    elif isinstance(node, ast.Compare) and len(node.ops) == 1 and (
            expected or type(node.ops[0]).__name__ in OPPOSITE):
        operator = type(node.ops[0]).__name__
        yield comparison(operator if expected else OPPOSITE[operator], dump(node.left), dump(node.comparators[0]))
    elif expected and (
        isinstance(node, ast.Constant) and node.value or isinstance(node, ast.Tuple) and node.elts
        or isinstance(node, ast.BoolOp) and any(isinstance(v, ast.Constant) and v.value for v in node.values)
    ):
        yield ALWAYS,
    else:
        yield ("expr" if expected else "not"), dump(node)


def weaker(old, new):
    """Whether a claim is certainly weaker: the value alone, or only that it is not None."""
    if old[0] != "Eq":
        return False
    return new[0] == "expr" and new[1] in old[1:] or (
        new[0] == "IsNot" and NONE in new[1:] and any(value in old[1:] for value in new[1:] if value != NONE))


class PythonFacts(ast.NodeVisitor):
    def __init__(self):
        self.facts = Facts()
        self.names = ChainMap()
        self.classes = ()
        self.test = ()
        self.in_function = False
        self.testcase = False
        self.collected = True
        self.parameter_marks = False
        self.setup_hook = ""
        self.conditional = 0
        self.seen = set()  # The names of all tests and classes so far.

    def scope(self, body, parameters=()):
        previous = self.names
        self.names = previous.new_child(dict.fromkeys(parameters))
        for node in body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if isinstance(node, ast.Import):
                        name = alias.asname or alias.name.partition(".")[0]
                        if name not in self.names.maps[0]:
                            self.names[name] = alias.name if alias.asname else name
                    elif not node.level and alias.name != "*":
                        name = alias.asname or alias.name
                        if name not in self.names.maps[0]:
                            self.names[name] = f"{node.module}.{alias.name}"
            else:
                self.names.update(dict.fromkeys(assigned_names(node)))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    self.names[node.name] = None
        self.visit_body(body)
        self.names = previous

    def visit_body(self, body):
        for node in body:
            self.visit(node)
            if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                return  # Nothing after this can run.

    def visit_If(self, node):
        if isinstance(node.test, ast.Constant):
            self.visit_body(node.body if node.test.value else node.orelse)
            return
        self.visit(node.test)
        self.conditional += 1
        self.visit_body(node.body)
        self.visit_body(node.orelse)
        self.conditional -= 1

    def visit_Try(self, node):
        # An error raised here may be swallowed.
        self.conditional += bool(node.handlers)
        self.visit_body(node.body)
        self.conditional += not node.handlers
        for handler in node.handlers:
            self.visit_body(handler.body)
        self.visit_body(node.orelse)
        self.conditional -= 1
        self.visit_body(node.finalbody)

    visit_TryStar = visit_Try

    def visit_With(self, node):
        hidden = any(isinstance(item.context_expr, ast.Call)
                     and self.resolve(item.context_expr.func) == "contextlib.suppress" for item in node.items)
        self.conditional += hidden
        for item in node.items:
            self.visit(item)
        self.visit_body(node.body)
        self.conditional -= hidden

    visit_AsyncWith = visit_With

    def visit_While(self, node):
        if not isinstance(node.test, ast.Constant) or node.test.value:
            self.visit(node.test)
            self.conditional += 1
            self.visit_body(node.body)
            self.conditional -= 1
        self.visit_body(node.orelse)

    def resolve(self, node):
        attributes = []
        while isinstance(node, ast.Attribute):
            attributes.append(node.attr)
            node = node.value
        if isinstance(node, ast.Name):
            base = self.names.get(node.id)
            if base:
                return ".".join((base, *reversed(attributes)))
        return ""

    def visit_ClassDef(self, node):
        if self.in_function:
            return
        if len(self.classes) >= MAX_DEPTH:
            raise ValueError("Too many classes in each other")
        old_classes, old_testcase = self.classes, self.testcase
        old_collected = self.collected
        self.classes += (node.name,)
        self.replace(self.classes)
        bases = {self.resolve(base) for base in node.bases}
        self.testcase = "unittest.TestCase" in bases
        found = self.testcase or node.name.startswith("Test") and not any(
            isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in {"__init__", "__new__"}
            for item in node.body)
        if node.bases and not self.testcase or node.keywords:
            # What it inherits decides whether pytest collects it, and that cannot be read here.
            self.facts.unsure.add(self.classes)
            found = True
        self.collected = self.collected and found
        for decorator in node.decorator_list:
            self.mark(decorator, self.classes)
        self.scope(node.body)
        self.classes, self.testcase, self.collected = old_classes, old_testcase, old_collected

    def visit_FunctionDef(self, node):
        if self.in_function:
            return  # A helper's body does not prove it executes.
        test = (*self.classes, node.name)
        args = node.args
        parameters = [argument.arg for argument in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
        parameters.extend(arg.arg for arg in (args.vararg, args.kwarg) if arg)
        if self.collected and (node.name.startswith("test_") or (self.testcase and node.name.startswith("test"))):
            self.test = test
            self.replace(test)
            if node.decorator_list and any(not self.known(item) for item in node.decorator_list):
                self.facts.unsure.add(test)  # A decorator can replace the test.
            if self.conditional:
                self.facts.unsure.add(test)  # It may not be there at all.
            self.facts.names_used[test] = {item.id for item in ast.walk(node) if isinstance(item, ast.Name)} | {
                argument.arg for argument in ast.walk(node.args) if isinstance(argument, ast.arg)}
            self.facts.tests[test] = tuple(dump(item) for item in node.body)
            reached = takewhile(lambda item: not isinstance(item, ast.Return), node.body)
            self.facts.setup[test] = Counter(
                dump(item) for item in reached if not isinstance(item, (ast.Assert, ast.Pass))
                and not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))
                and not self.asserts(item))
            self.facts.checks[test] = self.steps(node.body)
            self.facts.headers[test] = signature(node)
            for decorator in node.decorator_list:
                self.mark(decorator, test)
                if isinstance(decorator, ast.Call) and self.resolve(decorator.func) == "pytest.mark.parametrize":
                    self.parameter_marks = True
                    self.visit(decorator)
                    self.parameter_marks = False
                    self.cases(decorator)
            self.in_function = True
            self.scope(node.body, parameters)
            self.in_function = False
            self.test = ()
        else:
            self.facts.helpers[(*self.classes, node.name)] = dump(node)
            if not self.classes:
                self.collection_hook(node)
                if node.name in {"pytest_runtest_setup", "pytest_collection"} or any(
                    isinstance(decorator, ast.Call) and self.resolve(decorator.func) == "pytest.fixture"
                    and any(kw.arg == "autouse" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                            for kw in decorator.keywords) for decorator in node.decorator_list
                ):
                    self.setup_hook = node.name
                    self.facts.hooks[node.name] = tuple(map(dump, node.body))
            self.in_function = True
            self.scope(node.body, parameters)
            self.in_function = False
            self.setup_hook = ""

    def steps(self, body):
        """[assertions, step, assertions, step, ...]: the order matters, except between assertions that stand together."""
        found, kept = [Counter()], self.facts.assertions
        for item in takewhile(lambda item: not isinstance(item, ast.Return), body):
            if isinstance(item, ast.Assert):
                found[-1].update(assertion_parts(item.test))
            elif self.asserts(item):
                self.facts.assertions = Counter()
                self.unittest_assertion(item.value)
                found[-1].update(claim for _, claim in self.facts.assertions.elements())
                self.facts.assertions = kept
            elif not isinstance(item, ast.Pass) and not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)):
                found += [dump(item), Counter()]
        return found

    def known(self, decorator):
        name = self.resolve(decorator.func if isinstance(decorator, ast.Call) else decorator)
        return name.startswith(("pytest.mark.", "unittest."))

    def replace(self, owner):
        """Python keeps only the last test or class with a name, so what an earlier one checked is gone."""
        if self.conditional:
            self.seen.add(owner)
            if any(test[:len(owner)] == owner for test in self.facts.tests):
                self.facts.unsure.add(owner)  # Which one is kept is only known when it runs.
            return
        if owner not in self.seen:
            self.seen.add(owner)  # The first one with this name replaces nothing.
            return
        for found in (self.facts.tests, self.facts.setup, self.facts.names_used, self.facts.checks):
            for test in [test for test in found if test[:len(owner)] == owner]:
                del found[test]
        for found in (self.facts.assertions, self.facts.skips, self.facts.possible_skips):
            for key in [key for key in found if key[0][:len(owner)] == owner]:
                del found[key]

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store) and not self.in_function:
            self.forget(node.id)

    def forget(self, name):
        """A name was given to something else, so a test with it is gone, or at least in doubt."""
        owner = (*self.classes, name)
        if any(test[:len(owner)] == owner for test in self.facts.tests):
            self.facts.unsure.add(owner)
        if name in {"__test__", "python_functions", "python_classes"}:
            self.facts.unsure.add(self.classes)

    def visit_Delete(self, node):
        if not self.in_function:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.forget(target.id)

    def cases(self, decorator):
        """Each row of a test's table is a claim too, because removing a row removes a check."""
        names, *values = (*decorator.args, *(kw.value for kw in decorator.keywords if kw.arg == "argvalues"))
        for value in values[:1]:
            for row in value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]:
                if isinstance(row, ast.Call) and self.resolve(row.func) == "pytest.param":
                    row = row.args[0] if len(row.args) == 1 else ast.Tuple(row.args, ast.Load())
                self.claim(("case", dump(names), dump(row)))

    def asserts(self, node):
        call = node.value if isinstance(node, ast.Expr) else None
        return (self.testcase and isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"
                and call.func.attr.startswith("assert"))

    def collection_hook(self, node):
        if node.name in HOOKS:
            self.facts.hooks[node.name] = tuple(map(dump, node.body))
        if node.name == "pytest_ignore_collect" and any(
            isinstance(item, ast.Return) and isinstance(item.value, ast.Constant) and item.value.value is True
            for item in node.body
        ):
            self.facts.exclusions.add(("ignore_collect",))
        if node.name == "pytest_collection_modifyitems" and any(
            isinstance(item, ast.Expr) and isinstance(item.value, ast.Call)
            and isinstance(item.value.func, ast.Attribute) and item.value.func.attr == "clear"
            and isinstance(item.value.func.value, ast.Name) and item.value.func.value.id == "items"
            and not item.value.args and not item.value.keywords for item in node.body
        ) and any(arg.arg == "items" for arg in (*node.args.args, *node.args.kwonlyargs)):
            self.facts.exclusions.add(("clear_collected_items",))

    visit_AsyncFunctionDef = visit_FunctionDef

    def mark(self, node, owner):
        if isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                self.mark(item, owner)
        elif self.resolve(node.func if isinstance(node, ast.Call) else node) in PY_MARKS:
            name = self.resolve(node.func if isinstance(node, ast.Call) else node)
            condition = None
            if isinstance(node, ast.Call):
                named = [keyword.value for keyword in node.keywords if keyword.arg == "condition"]
                condition = (node.args or named or [None])[0]
            found = self.facts.skips
            if name.endswith(("skipif", "skipIf", "skipUnless", "xfail")) and condition is not None:
                if isinstance(condition, ast.Constant) and isinstance(condition.value, bool):
                    if condition.value == name.endswith("skipUnless"):
                        return
                else:
                    found = self.facts.possible_skips
                name += ":" + dump(condition)
            found[owner, "mark:" + name] += 1

    def skip(self, name):
        certain = not self.conditional and name != "pytest.importorskip"
        if self.test or not self.in_function:
            found = self.facts.skips if certain else self.facts.possible_skips
            found[self.test or self.classes, "call:" + name] += 1
        elif self.setup_hook and certain:
            self.facts.exclusions.add(("setup_skip", self.setup_hook, name))

    def visit_Raise(self, node):
        if node.exc is not None and self.resolve(node.exc) == "unittest.SkipTest":
            self.skip("unittest.SkipTest")  # Raised without calling it.
        self.generic_visit(node)

    def visit_Assign(self, node):
        if not self.in_function:
            targets = assigned_names(node)
            for target in getattr(node, "targets", [node.target] if isinstance(node, ast.AnnAssign) else []):
                if isinstance(target, ast.Attribute) and target.attr == "__test__":
                    self.facts.unsure.add(())
            for name in targets:
                self.forget(name)
                if isinstance(node.value, ast.Lambda) and not self.conditional and (*self.classes, name) in self.facts.tests:
                    # A test became a function without any assertion. That is as sure as a second def.
                    owner = (*self.classes, name)
                    self.replace(owner)
                    self.facts.tests[owner], self.facts.setup[owner], self.facts.checks[owner] = (dump(node.value),), Counter(), [Counter()]
            for name in targets - {"pytestmark", "collect_ignore", "collect_ignore_glob"}:
                self.facts.helpers[(*self.classes, name)] = dump(node.value) if node.value else ""
            if "pytestmark" in targets:
                self.mark(node.value, self.classes)
            if not self.classes:
                for name in targets & {"collect_ignore", "collect_ignore_glob"}:
                    self.facts.exclusions.update((name, value) for value in literal_strings(node.value))
        self.generic_visit(node)

    visit_AnnAssign = visit_Assign

    def visit_Call(self, node):
        name = self.resolve(node.func)
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
        if (self.testcase and self.test and isinstance(node.func, ast.Attribute)
                and node.func.attr == "skipTest" and isinstance(receiver, ast.Name) and receiver.id == "self"):
            name = "unittest.TestCase.skipTest"
        if self.test and self.asserts(ast.Expr(node)):
            self.unittest_assertion(node)
        if isinstance(node.func, ast.Name) and node.func.id in {"globals", "vars", "setattr", "exec", "eval"}:
            self.facts.unsure.add(())  # It can replace any test.
        if name in PY_SKIP:
            self.skip(name)
        elif name == "pytest.param" and self.parameter_marks:
            for keyword in node.keywords:
                if keyword.arg == "marks":
                    self.mark(keyword.value, self.test or self.classes)
        elif name == "pytest.raises":
            signature = ("pytest.raises", tuple(map(dump, node.args)), tuple(map(dump, node.keywords)))
            self.claim(signature)
        self.generic_visit(node)

    def claim(self, signature):
        # A claim that may never be checked is not the same claim.
        self.facts.assertions[self.test, ("maybe", signature) if self.conditional else signature] += 1

    def unittest_assertion(self, node):
        name, args = node.func.attr, node.args
        if name in UNITTEST and len(args) >= 2:
            self.claim(comparison(UNITTEST[name], dump(args[0]), dump(args[1])))
        elif name in {"assertTrue", "assertFalse"} and args:
            for part in assertion_parts(args[0], name == "assertTrue"):
                self.claim(part)
        elif name in {"assertIsNone", "assertIsNotNone"} and args:
            self.claim(comparison("Is" if name == "assertIsNone" else "IsNot", dump(args[0]), NONE))
        else:
            keywords = [keyword for keyword in node.keywords if keyword.arg != "msg"]
            self.claim((name, tuple(map(dump, args)), tuple(map(dump, keywords))))

    def visit_Import(self, node):
        if not self.in_function:
            for alias in node.names:
                name = alias.asname or alias.name.partition(".")[0]
                self.forget(name)
                if name == "*":
                    self.facts.unsure.add(())  # It can replace any test.
                if self.names.get(name) and not self.classes:
                    self.facts.imports[name] = self.names[name]
                if self.names.get(name):
                    self.facts.helpers[(*self.classes, name)] = self.names[name]

    visit_ImportFrom = visit_Import

    def visit_Assert(self, node):
        for part in assertion_parts(node.test):
            self.claim(part)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        pass


def python_facts(source):
    try:
        tree = ast.parse(source)
        visitor = PythonFacts()
        visitor.scope(tree.body)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    return visitor.facts


def js_tokens(source):
    index = 0
    previous = ""
    control_parens = []
    braces = []
    templates = []
    template_start = 0
    regex_allowed = True
    while index < len(source):
        char = source[index]
        pair = source[index:index + 2]
        if templates and not templates[-1]:
            index += 1
            if char == "\\":
                index += 1
            elif pair == "${":
                index += 1
                templates[-1] = 1
                regex_allowed = True
                previous = ""
            elif char == "`":
                templates.pop()
                regex_allowed = False
                previous = "`"
                if not templates:
                    yield source[template_start:index]
            continue
        if char == "`":
            if not templates:
                template_start = index
            templates.append(0)
            index += 1
            continue
        if char.isspace():
            index += 1
            continue
        if pair in {"//", "/*"}:
            end = source.find("\n" if pair == "//" else "*/", index + 2)
            if end < 0:
                if pair == "/*" or templates:
                    raise ValueError("Unclosed comment or template")
                return
            index = end + (2 if pair == "/*" else 1)
            continue
        start = index
        index += 1
        if char in "'\"" or (char == "/" and regex_allowed):
            in_class = False
            while index < len(source):
                part = source[index]
                index += 1
                if part == "\\":
                    index += 1
                elif char == "/" and part == "[":
                    in_class = True
                elif char == "/" and part == "]":
                    in_class = False
                elif part == char and not in_class:
                    break
                elif part in "\r\n":
                    raise ValueError("Unclosed literal")
            else:
                raise ValueError("Unclosed literal")
            token = source[start:index]
            if char == "/":
                while index < len(source) and source[index].isascii() and source[index].isalpha():
                    index += 1
            regex_allowed = False
        elif char.isalnum() or char in "_$":
            while index < len(source) and (source[index].isalnum() or source[index] in "_$"):
                index += 1
            token = source[start:index]
            regex_allowed = token in {"return", "throw", "yield", "await", "case", "typeof", "void", "else"}
        else:
            token = pair if pair in {"=>", "++", "--", "?.", "==", "!=", "&&", "||"} else char
            index += len(token) - 1
            if token == "(":
                control_parens.append(previous in {"if", "while", "with", "switch", "for", "catch"})
            if token == "{":
                braces.append(previous not in {"=", "(", "[", ",", ":", "return"})
                if templates:
                    templates[-1] += 1
            if token == "}" and templates:
                templates[-1] -= 1
                if not templates[-1]:
                    continue
            if token == ")":
                regex_allowed = bool(control_parens) and control_parens.pop()
            elif token == "}":
                regex_allowed = bool(braces) and braces.pop()
            else:
                regex_allowed = token not in {"]", ".", "?.", "++", "--"}
        if token[0] in "'\"":
            # The same text in other quotes is the same value.
            token = '"' + token[1:-1].replace("\\'", "'").replace('\\"', '"') + '"'
        previous = token
        if not templates:
            yield token
    if templates:
        raise ValueError("Unclosed template literal")


def javascript_facts(source):
    try:
        tokens = list(js_tokens(source))
    except ValueError:
        return None
    pairs = {}
    brackets = []
    closers = {")": "(", "]": "[", "}": "{"}
    for index, token in enumerate(tokens):
        if token in closers.values():
            brackets.append(index)
            if len(brackets) > 128:
                return None
        elif token in closers:
            if not brackets or tokens[brackets[-1]] != closers[token]:
                return None
            pairs[brackets.pop()] = index
    if brackets:
        return None

    facts = Facts()
    covered = []
    scopes = []
    suite = ()
    test = ()
    claims = {"test", "it", "describe", "xit", "xdescribe", "xtest", "fit", "fdescribe"}
    for index, token in enumerate(tokens):
        while scopes and index > scopes[-1][0]:
            _, suite, test = scopes.pop()
        if index and tokens[index - 1] in {".", "?."}:
            continue
        if (end := expectation_end(tokens, index, pairs)) is not None:
            claim = tuple(tokens[index:end + 1])
            words = [word for word in claim[1:] if word[0].isalpha() and word not in {"true", "false", "null"}]
            if len(claim) > 4 and all(word == "not" or word.startswith("to") for word in words):
                claim = (ALWAYS,)  # Only constants are compared.
            facts.assertions[test, claim] += 1
        if token not in claims or test:
            continue
        start = index + 1
        modifier = ""
        if tokens[start:start + 1] == ["."] and tokens[start + 1:start + 2] in (["skip"], ["only"]):
            modifier = tokens[start + 1]
            start += 2
        if tokens[start:start + 1] != ["("] or start + 2 >= len(tokens):
            continue
        title = tokens[start + 1]
        if title[:1] not in {"'", '"', "`"} or tokens[start + 2] != ",":
            continue
        owner = (*suite, title[1:-1])
        end = pairs[start]
        if modifier or token.startswith(("x", "f")):
            kind = "only" if modifier == "only" or token.startswith("f") else "skip"
            facts.skips[owner, kind] += 1
        scopes.append((end, suite, test))
        if token.endswith("describe"):
            suite = owner
        else:
            test = owner
            facts.tests[test] = tuple(tokens[start + 3:end])
            facts.setup[test] = Counter(other_tokens(tokens, start + 3, end, pairs))
            covered.append((index, end))
    facts.rest = Counter(outside(tokens, covered))
    return facts


def outside(tokens, covered):
    """The tokens that are not in a test. Imports are named as a whole, because a new one changes no test."""
    index, ends = 0, dict(covered)
    while index < len(tokens):
        if index in ends:
            index = ends[index] + 1
        elif tokens[index] == "import" and tokens[index + 1:index + 2] not in (["("], ["."]):
            end = index + 1
            while end < len(tokens) and (tokens[end] in {"{", "}", ",", "*"} or tokens[end][0].isidentifier()):
                end += 1
            if end < len(tokens) and tokens[end][0] in "'\"" and (end == index + 1 or tokens[end - 1] == "from"):
                yield "import " + " ".join(tokens[index + 1:end + 1])
                index = end + 1
            else:
                yield tokens[index]
                index += 1
        else:
            yield tokens[index]
            index += 1


def expectation_end(tokens, index, pairs):
    """The last token of an expect() call and the matchers after it, or None for any other token."""
    if tokens[index] != "expect" or tokens[index + 1:index + 2] != ["("]:
        return None
    end = pairs[index + 1]
    while tokens[end + 1:end + 2] == ["."]:
        end = pairs[end + 3] if tokens[end + 3:end + 4] == ["("] else end + 2
    return end


def other_tokens(tokens, index, end, pairs):
    while index < end:
        last = expectation_end(tokens, index, pairs)
        if last is None and tokens[index] != ";":
            yield tokens[index]
        index = index + 1 if last is None else last + 1


# Options that only change what pytest prints. Any other new one may change what runs.
HARMLESS = re.compile(r"-[qvsl]+|-r\w*|--(?:quiet|verbose|tb|showlocals|strict|strict-markers|strict-config|durations|color|no-header|no-summary|cov.*)")


def setup_flags(value):
    """What addopts can change, split in the same way as pytest does it."""
    words = shlex.split(value) if isinstance(value, str) else [str(item) for item in value]
    after = ""
    for index, word in enumerate(words):
        flag, equal, target = word.partition("=")
        following = words[index + 1] if not equal and index + 1 < len(words) else ""
        if after != "value" and flag in {"--ignore", "--ignore-glob", "--deselect"}:
            if target or following:
                yield flag, target or following
            after = "" if equal else "value"
        elif after == "value":
            after = ""
        elif not word.startswith("-") or " " in word:
            yield "option", word  # A path or an unknown value.
        elif not HARMLESS.fullmatch(flag):
            yield "option", f"{word} {following}".strip()
            after = "value" if following and not following.startswith("-") else ""


# These say nothing about which tests run. addopts and the names above are compared one by one.
UNIMPORTANT = {"addopts", "norecursedirs", "testpaths", "python_files", "python_classes", "python_functions", "markers", "minversion",
               "cache_dir", "console_output_style", "log_cli", "log_cli_level", "log_level", "log_format", "log_date_format"}


def config_facts(source, name):
    try:
        if name == "pyproject.toml":
            pytest = tomllib.loads(source).get("tool", {}).get("pytest", {})
            values = pytest.get("ini_options", pytest)
            if values is not pytest and len(pytest) > 1:
                return None  # pytest refuses to run with both kinds.
        elif name.endswith(".toml"):
            values = tomllib.loads(source).get("pytest", {})
        else:
            parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
            parser.read_file(io.StringIO(source))
            section = "tool:pytest" if name == "setup.cfg" else "pytest"
            values = parser[section] if parser.has_section(section) else {}
        options = values.get("addopts", "")
        exclusions = set(setup_flags(options)) if isinstance(options, (str, list)) else set()
        for key in ("norecursedirs", "testpaths", "python_files", "python_classes", "python_functions"):
            value = values.get(key, "")
            if isinstance(value, str):
                value = value.split()
            if isinstance(value, list):
                exclusions.update((key, item) for item in value if isinstance(item, str) and item)
                if not any(value) and key in values and key.startswith("python_"):
                    exclusions.add((key, ""))  # Nothing has this name, so nothing is found.
        settings = {key: str(value) for key, value in values.items() if key not in UNIMPORTANT}
        return Facts(exclusions=exclusions, settings=settings)
    except (configparser.Error, ValueError, AttributeError, RecursionError):
        return None
