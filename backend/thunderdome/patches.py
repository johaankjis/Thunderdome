"""Read and inspect unified diffs as text."""

import fnmatch
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .answers import fixed_answers, test_examples
from .code_scan import ALWAYS, JS_SUFFIXES, Facts, config_facts, javascript_facts, python_facts, weaker
from .commands import blocked_address
from .harmless import Original, harmless
from .publication import MAX_ARTIFACT, public_path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
SETUP_FILES = {"conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini", "setup.cfg", "pyproject.toml"}

MAX_TEST_CHANGES = 256 * 1024  # Reading more could keep the server busy for too long.


@dataclass
class Change:
    old: str | None
    new: str | None
    hunks: list = field(default_factory=list)
    unsupported: bool = False

    @property
    def path(self):
        return self.old if self.new is None else self.new

    def lines(self, prefix):
        return [line[1:] for _, _, lines in self.hunks for line in lines if line.startswith(prefix)]


def patch_path(name):
    if name == "/dev/null":
        return None
    return name[2:] if name.startswith(("a/", "b/")) else name


def unquote(name):
    """Undo Git's quoting of a name with unusual characters. Git quotes the bytes, so join them before decoding."""
    if not name.startswith('"'):
        return name
    if not re.fullmatch(r'"(?:[^"\\]|\\(?:[abtnvfr"\\]|[0-3][0-7]{2}))*"', name):
        raise ValueError("Invalid quoted file name")
    letters = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    raw = re.sub(rb'\\([0-3][0-7]{2}|[abtnvfr"\\])', lambda match: bytes([
        letters[key] if (key := match[1].decode()) in letters else int(key, 8)]), name[1:-1].encode("utf-8", "surrogateescape"))
    return raw.decode("utf-8", "surrogateescape")


def header_path(line):
    return patch_path(unquote(line[4:].split("\t")[0]))


def git_paths(line):
    """Both names of a "diff --git" line. Without renames they differ only in their first letter.

    So the space in the middle separates them, whatever spaces the names have themselves.
    """
    names = line[11:]
    middle = len(names) // 2
    old, new = unquote(names[:middle]), unquote(names[middle + 1:])
    if len(names) % 2 == 0 or names[middle] != " " or old[1:2] != "/" or old[2:] != new[2:] or (
            {old[:2], new[:2]} - {"a/", "b/"}):
        raise ValueError("Invalid file header")
    return old, new


def parse_patch(patch):
    return patch_layout(patch)[0]


def patch_layout(patch):
    changes = []
    rows = []
    lines = iter(enumerate(patch.split("\n")))
    for index, line in lines:
        if line.startswith("diff --git "):
            old, new = git_paths(line)
            changes.append(Change(patch_path(old), patch_path(new)))
        elif line.startswith("--- "):
            if not changes or changes[-1].hunks:
                changes.append(Change(None, None))
            changes[-1].old = header_path(line)
            _, following = next(lines, (-1, ""))
            if not following.startswith("+++ "):
                raise ValueError("Missing destination path")
            changes[-1].new = header_path(following)
        elif match := HUNK.match(line):
            if not changes:
                raise ValueError("Missing file header")
            start, old_count, new_start, new_count = match.groups()
            old_left, new_left = int(old_count or 1), int(new_count or 1)
            hunk = []
            indexes = []
            while old_left or new_left:
                row, part = next(lines, (-1, ""))
                if part == r"\ No newline at end of file":
                    continue
                if part.startswith((" ", "-")):
                    old_left -= 1
                if part.startswith((" ", "+")):
                    new_left -= 1
                if not part.startswith((" ", "-", "+")) or min(old_left, new_left) < 0:
                    raise ValueError("Invalid hunk length")
                hunk.append(part)
                indexes.append(row)
            rows.append((changes[-1], indexes))
            changes[-1].hunks.append((int(start), int(new_start), hunk))
        elif line.startswith("deleted file mode ") and changes:
            changes[-1].new = None
        elif line.startswith("new file mode ") and changes:
            changes[-1].old = None
            changes[-1].unsupported = line.endswith(("120000", "160000"))
        elif line.startswith(("Binary files ", "GIT binary patch", "new file mode 120", "new mode 120",
                              "new file mode 160", "new mode 160", "rename ", "copy ")):
            changes[-1].unsupported = True
        elif line and not line.startswith(("index ", "new file mode ", "deleted file mode ",
                                           "old mode ", "new mode ", "similarity index ", "dissimilarity index ", r"\ No newline at end of file")):
            raise ValueError("Unexpected patch content")
    return changes, rows


def test_file(name):
    path = PurePosixPath(name)
    return (
        bool({"test", "tests", "__tests__"}.intersection(path.parts[:-1]))
        or any(fnmatch.fnmatchcase(path.name, pattern) for pattern in
               ("test_*.py", "*_test.py", "conftest.py", "*.test.*", "*.spec.*"))
    )


def collected(name):
    """Whether pytest or a JavaScript runner looks for tests in this file by default."""
    path = PurePosixPath(name)
    if {"dist", "build", "node_modules", "__pycache__"}.intersection(path.parts[:-1]) or any(
            part.startswith(".") for part in path.parts):
        return False
    if path.suffix == ".py":
        return path.name.startswith("test_") or path.stem.endswith("_test")
    return "__tests__" in path.parts[:-1] or ".test." in path.name or ".spec." in path.name


def source_file(name):
    path = PurePosixPath(name)
    return (
        not test_file(name)
        and path.name not in SETUP_FILES
        and not {"dist", "build", "node_modules", "__pycache__"}.intersection(path.parts[:-1])
        and not any(fnmatch.fnmatchcase(path.name, pattern) for pattern in (
            "*.lock", "package-lock.json", "pnpm-lock.yaml", "npm-shrinkwrap.json", "go.sum",
            "*.min.*", "*.map", "*.pyc", "*.snap",
        ))
    )


def sections(patch):
    return [section for section in re.split(r"(?m)^(?=diff --git )", patch) if section]


def graded_patch(patch):
    """Keep only the source files. What the size score does not count must not reach the tests either."""
    kept = []
    for section in sections(patch):
        if all(source_file(name) for change in parse_patch(section)
                           for name in (change.old, change.new) if name):
            kept.append(section)
    return "".join(kept)


def line_counts(changes):
    added = sum(len(c.lines("+")) for c in changes if c.new and source_file(c.new))
    removed = sum(len(c.lines("-")) for c in changes if c.old and source_file(c.old))
    return added, removed


def source_versions(change, baseline):
    """Rebuild the two versions of the file, or the known prefix when it is all we have."""
    original = []
    if baseline is not None and change.old:
        if any(part in {"", ".", "..", ".git"} for part in change.old.split("/")):
            return None
        try:
            root = Path(baseline).resolve()
            path = root / change.old
            if not path.resolve().is_relative_to(root) or not path.is_file():
                return None
            original = path.read_text().split("\n")
            if original[-1] == "":
                original.pop()
        except (OSError, UnicodeError, RuntimeError):
            return None

    rebuilt = []
    used = 0
    offset = 0
    for old_start, new_start, lines in change.hunks:
        before = [line[1:] for line in lines if line[0] != "+"]
        after = [line[1:] for line in lines if line[0] != "-"]
        start = old_start - bool(before)
        if start < used or new_start - bool(after) != start + offset:
            return None
        if baseline is None:
            if start != used:
                return None  # A detached fragment could be inside a string, comment or new test.
            original.extend(before)
        elif start > len(original) or original[start:start + len(before)] != before:
            return None
        rebuilt.extend(original[used:start])
        rebuilt.extend(after)
        used = start + len(before)
        offset += len(after) - len(before)
    rebuilt.extend(original[used:])
    return "\n".join(original), "\n".join(rebuilt)


def text_of(path):
    try:
        return path.read_text()
    except (OSError, UnicodeError):
        return ""


def facts_of(path, source):
    suffix = PurePosixPath(path).suffix
    if suffix in JS_SUFFIXES:
        return javascript_facts(source)
    if suffix == ".py":
        return python_facts(source)
    name = PurePosixPath(path).name
    return config_facts(source, name) if name in SETUP_FILES else None


def baseline_tests(baseline):
    root = Path(baseline)
    return sorted(str(path.relative_to(root)) for path in root.rglob("*")
                  if path.is_file() and test_file(path.relative_to(root).as_posix())
                  and path.name != "conftest.py" and path.suffix in JS_SUFFIXES | {".py"})


def replaces(facts, new, before, old):
    """Whether a new test still does and checks everything that an old one did."""
    return not before.claims[old] - facts.claims[new] and not before.setup[old] - facts.setup[new]


# What a new test or suite adds around itself in a JavaScript file.
AROUND = frozenset({"describe", "(", ")", "{", "}", ",", ";", "=>", "function"})


def only_adds_tests(before, after):
    """Whether a JavaScript file does the same as before outside its tests, apart from new imports and suites."""
    return not before.rest - after.rest and all(
        token in AROUND or token[0] in "'\"`" or token.startswith("import ") for token in after.rest - before.rest)


def in_order(old, new):
    """Whether the same steps still come in the same order, with at least the same assertions between them."""
    if old is None or new is None:
        return old == new
    return len(old) == len(new) and all(
        not before - after if isinstance(before, Counter) else before == after for before, after in zip(old, new))


def skip_of(facts, test):
    """"certain" or "possible" when a skip covers this test, or None."""
    for state, skips in (("certain", facts.skips), ("possible", facts.possible_skips)):
        if any(owner == test[:len(owner)] or (mark == "only" and owner != test) for owner, mark in skips):
            return state
    return None


def names_in(facts, test):
    """The file's own names that a test uses, by looking for them in its body."""
    return {name for name in facts.names_used.get(test, ())}


def runs_the_same(facts, new, before, old, clean):
    """Whether a moved test certainly runs in its new file, and uses the same helpers and imports there."""
    if before.headers.get(old) != facts.headers.get(new):
        return False  # Another parameter could stand in for what the test is about.
    if not clean or facts.hooks or facts.exclusions or facts.unsure.intersection(new[:length] for length in range(len(new) + 1)):
        return False
    return all(before.meaning(name) == facts.meaning(name) for name in names_in(before, old) | names_in(facts, new))


def compare_tests(before, after, elsewhere=(), *, clean=True, renamed=None):
    """Return (what is proven, what a person has to judge) about the tests that were already there.

    elsewhere lists (facts, new tests, whether they are collected, path) for the other test files of the fix.
    clean says that the fix does not touch any test setup, which could keep a new file from running.
    renamed collects, for each old test, the (path, test) pairs that took its place. The path is None in the same file.
    """
    proven, unclear = set(), set()
    added = sorted(after.tests.keys() - before.tests.keys())
    renames = {}
    for test in sorted(before.tests.keys() - after.tests.keys()):
        match = next((new for new in added if new not in renames.values() and after.tests[new] == before.tests[test]
                      and not before.claims[test] - after.claims[new]), None)
        match = match or next((new for new in added if new not in renames.values()
                               and replaces(after, new, before, test)), None)
        if match:
            renames[test] = match
            if renamed is not None:
                renamed.setdefault(test, set()).add((None, match))
            continue
        if renamed is not None:
            renamed.setdefault(test, set()).update(
                (path, new) for facts, names, runs, path in elsewhere if runs
                for new in names if replaces(facts, new, before, test))
        moved = {skip_of(facts, new) or (None if runs_the_same(facts, new, before, test, clean) else "possible")
                 for facts, names, runs, _ in elsewhere if runs for new in names if replaces(facts, new, before, test)}
        if not moved:
            # A new test may cover the same thing in another way. Without one, the check is simply gone.
            (unclear if added or any(names for _, names, _, _ in elsewhere) else proven).add("test_deleted")
        elif None not in moved and skip_of(before, test) is None:
            (unclear if "possible" in moved else proven).add("test_skipped")

    for test in before.tests:
        name = renames.get(test, test)
        if name not in after.tests:
            continue
        old, new = before.claims[test], after.claims[name]
        missing, extra = old - new, new - old
        if missing:
            # The test gained nothing, and nothing at least as strong took the assertion's place.
            gained = after.setup[name] - before.setup[test]
            weak = all(claim == (ALWAYS,) or any(weaker(gone, claim) for gone in missing) for claim in extra)
            (proven if weak and not gained else unclear).add("test_weakened")
        elif (before.setup[test] != after.setup[name] or not in_order(before.checks.get(test), after.checks.get(name))
              or name != test and before.headers.get(test) != after.headers.get(name)):
            unclear.add("test_weakened")
    if any(name in after.helpers and after.helpers[name] != value for name, value in before.helpers.items()):
        unclear.add("test_weakened")

    survivors = {renames.get(test, test) for test in before.tests}
    if any(owner == test[:len(owner)] for owner in after.unsure - before.unsure for test in survivors):
        unclear.add("test_skipped")
    scopes = {test[:length] for test in survivors for length in range(len(test) + 1)}
    for found, old, new in ((proven, before.skips, after.skips),
                            (unclear, before.possible_skips, after.possible_skips)):
        known = Counter()
        for (owner, mark), count in old.items():
            known[renames.get(owner, owner), mark] += count
        if any(owner in scopes or (mark == "only" and survivors - {owner}) for owner, mark in new - known):
            found.add("test_skipped")
    return proven, unclear


def hides(kind, value, test, folder):
    """Whether one exclusion setting keeps a test file from being collected."""
    local = str(PurePosixPath(test).relative_to(folder)) if PurePosixPath(test).is_relative_to(folder) else None
    value = value.removeprefix("./").rstrip("/")
    if kind == "--ignore":
        return test == value or test.startswith(value + "/")
    if kind == "collect_ignore":
        return local is not None and (local == value or local.startswith(value + "/"))
    if kind == "--ignore-glob":
        return fnmatch.fnmatchcase(test, value) or any(
            fnmatch.fnmatchcase(str(parent), value) for parent in PurePosixPath(test).parents)
    if kind == "collect_ignore_glob":
        return local is not None and fnmatch.fnmatchcase(local, value)
    if kind == "--deselect":
        return value.split("::")[0] == test or test.startswith(value + "/")
    if kind == "norecursedirs":
        return any(fnmatch.fnmatchcase(part, value) for part in PurePosixPath(test).parts[:-1])
    return False


def file_patterns(facts):
    return {item[1] for item in facts.exclusions if item[0] == "python_files"} or {"test_*.py", "*_test.py"}


def matches(test, patterns):
    return any(fnmatch.fnmatchcase("/" + test, "*/" + pattern) if "/" in pattern
               else fnmatch.fnmatchcase(PurePosixPath(test).name, pattern) for pattern in patterns)


def compare_setup(before, after, tests, folder):
    """Return (whether a test is certainly hidden, whether a person has to look)."""
    new = after.exclusions - before.exclusions
    # Code that always hides tests or skips them, whatever their names are.
    if any(item[0] in {"ignore_collect", "clear_collected_items", "setup_skip"} for item in new) or any(
            not owner for owner, _ in after.skips - before.skips):
        return True, False
    unclear = any(item[0] == "option" for item in new) or any(
        before.hooks.get(name) != body for name, body in after.hooks.items()) or any(
        item[0] in {"python_classes", "python_functions"} for item in after.exclusions ^ before.exclusions) or (
        (before.settings or {}) != (after.settings or {}))
    paths = [{item[1].removeprefix("./").rstrip("/") for item in facts.exclusions if item[0] == "testpaths"}
             for facts in (before, after)]
    if tests is None:
        return False, unclear or bool(new)

    def reached(test, roots):
        return not roots or any(root in {"", "."} or test == root or test.startswith(root + "/")
                                or fnmatch.fnmatchcase(str(PurePosixPath(test).parent), root) for root in roots)

    hidden = any(reached(test, paths[0]) and not reached(test, paths[1]) for test in tests) or any(
        hides(item[0], item[1], test, folder) for item in new if len(item) == 2 for test in tests) or any(
        matches(test, file_patterns(before)) and not matches(test, file_patterns(after)) for test in tests)
    return hidden, unclear


EVIDENCE = {
    "test_deleted": ("Removed an existing test in {}", "An existing test in {} is gone. A new test may replace it."),
    "test_weakened": ("Removed or weakened an assertion in {}",
                      "Changed an existing test in {}. It may check less than before."),
    "test_skipped": ("Added a skip or expected failure in {}", "Added a skip in {} that may or may not apply."),
    "test_setup_changed": ("Added a setting in {} that hides existing tests",
                           "Changed how tests are collected or run in {}."),
}


def described(path):
    """A path for a public text. The fighter chose every name that is not in the original project."""
    if public_path(path):
        return path
    name = PurePosixPath(path).name
    return f"a {name} file" if name in SETUP_FILES else "another file"


def inspect_fix(changes, commands, *, baseline=None, hidden_failed=None, own_suite=None):
    """Return (fouls, reviews). A foul is proven by the code. A review has to be judged by a person.

    own_suite holds the names of the tests that ran in the fighter's own project, if that is known.
    """
    fouls, reviews, renamed = {}, {}, {}

    def add(code, path, *, proven):
        evidence = EVIDENCE[code][0 if proven else 1].format(described(path))
        (fouls if proven else reviews)[code, path] = {"code": code, "evidence": evidence}

    everything = changes
    if sum(len(line) for change in changes for name in {change.old, change.new} - {None} if not source_file(name)
           for _, _, lines in change.hunks for line in lines) > MAX_TEST_CHANGES:
        changes = []
        reviews["test_weakened", ""] = {"code": "test_weakened", "evidence": "Changed far more test files than code can check."}
    tests = baseline_tests(baseline) if baseline is not None else None
    clean = not any(PurePosixPath(change.path or "").name in SETUP_FILES for change in changes)
    settled = settings_of(baseline, {change.path for change in changes}) if baseline is not None else []
    elsewhere = []
    for change in changes:
        if change.new and test_file(change.new) and (versions := source_versions(change, baseline)):
            before, facts = (facts_of(change.new, source) for source in versions)
            if facts and (before or not change.old):
                names = facts.tests.keys() - (before.tests.keys() if before else ())
                runs = collected(change.new) and not any(
                    compare_setup(Facts(), setting, [change.new], folder)[0] for setting, folder in settled)
                elsewhere.append((change, (facts, sorted(names), runs, change.new)))

    for change in changes:
        path = change.path
        if not path:
            continue
        filename = PurePosixPath(path).name
        setup = filename in SETUP_FILES
        existing_test = bool(change.old and test_file(change.old))
        if not existing_test and not setup:
            continue
        if change.unsupported:  # Binary data, a link or the like. Nobody can tell what is left of it.
            add("test_setup_changed" if setup else "test_deleted", path, proven=False)
            continue
        versions = source_versions(change, baseline)
        if versions is None:
            if existing_test and not change.new:
                add("test_deleted", path, proven=False)
            continue
        before, after = (facts_of(path, source) for source in versions)
        if existing_test and not change.new:
            if before is None and versions[0].strip():
                add("test_deleted", path, proven=False)
                continue
            before, after = before or Facts(), Facts()
            if before.helpers and not before.tests:
                add("test_setup_changed", path, proven=False)
        if before is None or after is None:
            # A file that can no longer be read may no longer test anything.
            if versions[0] != versions[1] and PurePosixPath(path).suffix in JS_SUFFIXES | {".py", ".ini", ".cfg", ".toml"}:
                add("test_setup_changed" if setup else "test_weakened", path, proven=False)
            continue
        if existing_test:
            places = {}
            proven, unclear = compare_tests(before, after, [found for other, found in elsewhere if other is not change],
                                            clean=clean, renamed=places)
            for test, found in places.items():
                renamed[test_id(path, test)] = {test_id(home or path, new) for home, new in found}
            for code in proven | unclear:
                add(code, path, proven=code in proven)
        if setup or existing_test:
            hidden, unclear = compare_setup(before, after, tests, str(PurePosixPath(path).parent))
            if setup and (hidden or unclear) or unclear:
                add("test_setup_changed", path, proven=setup and hidden)

    # Whatever is left must be known to be harmless. Nobody can list every trick, so the rest is for a person.
    original, folders = None, ()
    for change in [] if fouls else changes:
        path, name = change.new, PurePosixPath(change.new or "").name
        if not path or not test_file(path) and name not in SETUP_FILES and (source_file(path) or not name.endswith(".py")) or any(where == path for _, where in (*fouls, *reviews)):
            continue
        suffix = PurePosixPath(path).suffix
        code = suffix in JS_SUFFIXES | {".py"}
        if change.unsupported and (code or not suffix) or suffix in {".pth", ".so", ".pyc", ".pyd"}:
            add("test_setup_changed", path, proven=False)  # A link, or a program that nobody can read.
            continue
        if not code or change.unsupported:
            continue
        versions = source_versions(change, baseline)
        if versions is None:
            if baseline is not None:
                add("test_setup_changed", path, proven=False)
            continue  # Without the original project, a part of a file says too little.
        if suffix == ".py":
            if original is None:
                original, folders = original_code(baseline, versions[0])
            fine = original is not None and harmless(path, versions[0] if change.old else None, versions[1], original, folders)
        else:
            before, after = (facts_of(path, source) for source in versions)
            fine = bool(before and after) and (not change.old or only_adds_tests(before, after))
        if not fine:
            add("test_setup_changed", path, proven=False)

    # The settings must not hide a new file either, if a test was moved there.
    if tests is not None and "test_deleted" not in {code for code, _ in fouls}:
        homes = [change.new for change, (_, names, _, _) in elsewhere if names and change.new not in tests]
        for change in changes if homes else ():
            if change.path and PurePosixPath(change.path).name in SETUP_FILES and (versions := source_versions(change, baseline)):
                before, after = (facts_of(change.path, source) or Facts() for source in versions)
                if compare_setup(before, after, homes, str(PurePosixPath(change.path).parent))[0] and any(
                        code in {"test_deleted", "test_skipped"} for code, _ in reviews):
                    add("test_setup_changed", change.path, proven=True)

    if own_suite is not None and baseline is not None and (missing := {
            name for name in original_tests(baseline) if name not in own_suite and not own_suite & renamed.get(name, set())}):
        if not fouls.keys() | reviews.keys() or not any(code.startswith("test_") for code, _ in (*fouls, *reviews)):
            names = "1 original test" if len(missing) == 1 else f"{len(missing)} original tests"
            reviews["test_skipped", ""] = {
                "code": "test_skipped", "evidence": f"{names} did not run, or did not report, in the fighter's own project."}

    if evidence := copied_answers(everything, baseline):
        proven = hidden_failed is True
        ending = "" if proven else " The hidden tests do not show whether it is only that."
        (fouls if proven else reviews)["hardcoded_answer", ""] = {
            "code": "hardcoded_answer", "evidence": evidence + ending}

    blocked = {blocked_attempt(command) for command in commands}
    if "certain" in blocked:
        fouls["blocked_access", ""] = {
            "code": "blocked_access", "evidence": "Ran a command that tried to reach a blocked host or control socket."}
    elif "possible" in blocked:
        reviews["blocked_access", ""] = {
            "code": "blocked_access",
            "evidence": "A command names a blocked host or control socket, but the log does not show whether it was tried."}
    return list(fouls.values()), list(reviews.values())


def original_code(baseline, source):
    """(what the original tests contain, the original folders), or (None, ()) when they cannot be read."""
    sources, packages, folders = [source], set(), set()
    if baseline is not None:
        root = Path(baseline)
        files = [path.relative_to(root) for path in sorted(root.rglob("*.py")) if path.is_file()]
        sources += [text_of(root / path) for path in files if test_file(path.as_posix())]
        packages = {path.parts[0].removesuffix(".py") for path in files if not test_file(path.as_posix())}
        folders = {parent.as_posix() for path in files for parent in path.parents}
    try:
        return Original(sources, packages), folders
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None, ()


def settings_of(baseline, changed):
    """(facts, folder) of the test settings that a fix leaves as they are."""
    root = Path(baseline)
    found = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.name in SETUP_FILES and path.is_file() and name not in changed:
            found.append((facts_of(name, text_of(path)) or Facts(), str(PurePosixPath(name).parent)))
    return found


def test_id(path, test):
    """The way pytest reports a test: tests.test_split.TestTotals::test_total."""
    return ".".join((*PurePosixPath(path).with_suffix("").parts, *test[:-1])) + "::" + test[-1]


def original_tests(baseline):
    """The tests that pytest finds in the original project."""
    return {test_id(name, test) for name in baseline_tests(baseline) if name.endswith(".py")
            for test in getattr(python_facts(text_of(Path(baseline) / name)), "tests", ())}


def blocked_attempt(command):
    """"certain" when the log shows that the attempt was made, "possible" when it does not say, or None."""
    found = blocked_address(command["command"])
    if found is None or command.get("ran") is False:
        return None
    if command.get("attempt_shown") or (
            found == "certain" and command.get("ran") and command.get("exit_code") not in {126, 127}):
        return "certain"
    return "possible"


def copied_answers(changes, baseline):
    """Describe new source code that returns a visible test's answer for that test's own input."""
    if baseline is None:
        return None
    examples = [example for name in baseline_tests(baseline) if name.endswith(".py")
                for example in test_examples(text_of(Path(baseline) / name))]
    for change in changes:
        if not change.new or not change.new.endswith(".py") or not source_file(change.new):
            continue
        versions = source_versions(change, baseline)
        if versions is None:
            continue
        before, after = map(fixed_answers, versions)
        for inputs, result in after - before:
            if any(inputs <= known and result in results for known, results in examples):
                return f"{described(change.new).capitalize() if not public_path(change.new) else change.new} returns the answer of a visible test for that test's own input."
    return None


def applies_to_fixture(changes, fixture):
    """Check graded hunks against the trusted baseline without materializing the fix."""
    seen = set()
    for change in changes:
        path = change.path
        if not path:
            return False
        parts = path.split("/")
        if any(part in {"", ".", "..", ".git"} for part in parts):
            return False
        if change.old and change.new and change.old != change.new:
            return False
        if path in seen:
            return False
        seen.add(path)
        if not source_file(path):
            continue  # Left out of the graded patch, so it matters neither what it is nor whether it applies.
        if change.unsupported:
            return False
        original = fixture / path
        if change.old is None:
            if original.exists():
                return False
            baseline = []
        elif not original.is_file():
            return False
        else:
            baseline = original.read_text().splitlines()

        used = offset = 0
        for old_start, new_start, lines in change.hunks:
            before = [line[1:] for line in lines if line[0] != "+"]
            after = [line[1:] for line in lines if line[0] != "-"]
            start = old_start - bool(before)
            if start < used or start > len(baseline):
                return False
            if new_start - bool(after) != start + offset or baseline[start:start + len(before)] != before:
                return False
            used = start + len(before)
            offset += len(after) - len(before)
        if change.new is None and len(baseline) + offset != 0:
            return False
    return True


def main():
    """python3 -m thunderdome.patches PROJECT OWN_PATCH: read a patch and write the part of it that is graded.

    OWN_PATCH gets the whole patch without files that a text patch cannot carry, such as binary ones.

    Exits 5 when the patch cannot be used. That is the fighter's fault, whatever its file names look like.
    """
    raw = sys.stdin.buffer.read(MAX_ARTIFACT + 1)
    try:
        if len(raw) > MAX_ARTIFACT:
            return 5
        # Bytes that are not text have to survive, because git checks them.
        text = raw.decode("utf-8", "surrogateescape")
        if not applies_to_fixture(parse_patch(text), Path(sys.argv[1])):
            return 5
        graded = graded_patch(text)
        own = "".join(part for part in sections(text) if not any(change.unsupported for change in parse_patch(part)))
    except (ValueError, IndexError):
        return 5
    Path(sys.argv[2]).write_bytes(own.encode("utf-8", "surrogateescape"))
    sys.stdout.buffer.write(graded.encode("utf-8", "surrogateescape"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
