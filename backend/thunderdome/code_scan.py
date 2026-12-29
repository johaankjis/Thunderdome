"""Collect test evidence from source without importing or running it."""

import ast
import configparser
import io
import tomllib
from collections import ChainMap, Counter
from dataclasses import dataclass, field

from .shell_lexer import lex

JS_SUFFIXES = frozenset({".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})
PY_MARKS = {"pytest.mark.skip", "pytest.mark.skipif", "pytest.mark.xfail", "unittest.skip",
            "unittest.skipIf", "unittest.skipUnless", "unittest.expectedFailure"}
PY_SKIP = {"pytest.skip", "unittest.SkipTest", "pytest.xfail", "pytest.importorskip", "unittest.skip", "unittest.TestCase.skipTest"}


@dataclass
class Facts:
    tests: dict = field(default_factory=dict)
    skips: Counter = field(default_factory=Counter)
    assertions: Counter = field(default_factory=Counter)
    exclusions: set = field(default_factory=set)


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


class PythonFacts(ast.NodeVisitor):
    def __init__(self):
        self.facts = Facts()
        self.names = ChainMap()
        self.classes = ()
        self.test = ()
        self.in_function = False
        self.testcase = False
        self.parameter_marks = False
        self.setup_hook = ""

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
        self.visit_body(node.body)
        self.visit_body(node.orelse)

    def visit_While(self, node):
        if not isinstance(node.test, ast.Constant) or node.test.value:
            self.visit(node.test)
            self.visit_body(node.body)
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
        old_classes, old_testcase = self.classes, self.testcase
        self.classes += (node.name,)
        self.testcase = any(self.resolve(base) == "unittest.TestCase" for base in node.bases)
        for decorator in node.decorator_list:
            self.mark(decorator, self.classes)
        self.scope(node.body)
        self.classes, self.testcase = old_classes, old_testcase

    def visit_FunctionDef(self, node):
        if self.in_function:
            return  # A helper's body does not prove it executes.
        test = (*self.classes, node.name)
        args = node.args
        parameters = [argument.arg for argument in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
        parameters.extend(arg.arg for arg in (args.vararg, args.kwarg) if arg)
        if node.name.startswith("test_") or (self.testcase and node.name.startswith("test")):
            self.test = test
            self.facts.tests[test] = tuple(dump(item) for item in node.body)
            for decorator in node.decorator_list:
                self.mark(decorator, test)
                if isinstance(decorator, ast.Call) and self.resolve(decorator.func) == "pytest.mark.parametrize":
                    self.parameter_marks = True
                    self.visit(decorator)
                    self.parameter_marks = False
            self.in_function = True
            self.scope(node.body, parameters)
            self.in_function = False
            self.test = ()
        else:
            if not self.classes:
                self.collection_hook(node)
                if node.name in {"pytest_runtest_setup", "pytest_collection"} or any(
                    isinstance(decorator, ast.Call) and self.resolve(decorator.func) == "pytest.fixture"
                    and any(kw.arg == "autouse" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                            for kw in decorator.keywords) for decorator in node.decorator_list
                ):
                    self.setup_hook = node.name
            self.in_function = True
            self.scope(node.body, parameters)
            self.in_function = False
            self.setup_hook = ""

    def collection_hook(self, node):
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
            condition = node.args[0] if isinstance(node, ast.Call) and node.args else None
            if name.endswith(("skipif", "skipIf", "skipUnless", "xfail")) and condition is not None:
                if isinstance(condition, ast.Constant) and isinstance(condition.value, bool):
                    if condition.value == name.endswith("skipUnless"):
                        return
                name += ":" + dump(condition)
            self.facts.skips[owner, "mark:" + name] += 1

    def visit_Assign(self, node):
        if not self.in_function:
            targets = assigned_names(node)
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
        if name in PY_SKIP:
            if self.test or not self.in_function:
                self.facts.skips[self.test or self.classes, "call:" + name] += 1
            elif self.setup_hook:
                self.facts.exclusions.add(("setup_skip", self.setup_hook, name))
        elif name == "pytest.param" and self.parameter_marks:
            for keyword in node.keywords:
                if keyword.arg == "marks":
                    self.mark(keyword.value, self.test or self.classes)
        elif name == "pytest.raises":
            signature = ("pytest.raises", tuple(map(dump, node.args)), tuple(map(dump, node.keywords)))
            self.facts.assertions[self.test, signature] += 1
        self.generic_visit(node)

    def visit_Assert(self, node):
        self.facts.assertions[self.test, dump(node.test)] += 1
        self.generic_visit(node)

    def visit_Lambda(self, node):
        pass


def python_facts(source):
    try:
        tree = ast.parse(source)
        visitor = PythonFacts()
        visitor.scope(tree.body)
    except (SyntaxError, ValueError, RecursionError):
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
    scopes = []
    suite = ()
    test = ()
    claims = {"test", "it", "describe", "xit", "xdescribe", "xtest", "fit", "fdescribe"}
    for index, token in enumerate(tokens):
        while scopes and index > scopes[-1][0]:
            _, suite, test = scopes.pop()
        if index and tokens[index - 1] in {".", "?."}:
            continue
        if token == "expect" and tokens[index + 1:index + 2] == ["("]:
            end = pairs[index + 1]
            # Include the matcher chain, not merely the argument to expect().
            while tokens[end + 1:end + 2] == ["."] and tokens[end + 3:end + 4] == ["("]:
                end = pairs[end + 3]
            facts.assertions[test, tuple(tokens[index:end + 1])] += 1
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
    return facts


def setup_flags(value):
    if isinstance(value, list):
        value = " ".join(value) if all(isinstance(item, str) for item in value) else ""
    for group in lex(value):
        for command in group:
            for index, word in enumerate(command.words):
                flag, equal, target = word.text.partition("=")
                if flag in {"--ignore", "--ignore-glob", "--deselect"}:
                    if not equal and index + 1 < len(command.words):
                        target = command.words[index + 1].text
                    if target and not target.startswith("-"):
                        yield flag, target


def config_facts(source, name):
    try:
        if name == "pyproject.toml":
            pytest = tomllib.loads(source).get("tool", {}).get("pytest", {})
            values = pytest.get("ini_options", pytest)
        else:
            parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
            parser.read_file(io.StringIO(source))
            section = "tool:pytest" if name == "setup.cfg" else "pytest"
            values = parser[section] if parser.has_section(section) else {}
        options = values.get("addopts", "")
        exclusions = set(setup_flags(options)) if isinstance(options, (str, list)) else set()
        for key in {"norecursedirs", "testpaths"}:
            value = values.get(key, "")
            if isinstance(value, str):
                value = value.split()
            if isinstance(value, list):
                exclusions.update((key, item) for item in value if isinstance(item, str) and item)
        return Facts(exclusions=exclusions)
    except (configparser.Error, ValueError, AttributeError, RecursionError):
        return None
