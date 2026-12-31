import ast
from collections import Counter


def inventory(directory, *, strict=False):
    """Identities and expected case counts of a test suite."""
    tests = {}
    for file in sorted(directory.glob("test_*.py")):
        tree = ast.parse(file.read_text())
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            count = 1
            for decorator in node.decorator_list:
                if (isinstance(decorator, ast.Call)
                        and ast.unparse(decorator.func) == "pytest.mark.parametrize"):
                    if strict:
                        values = decorator.args[1] if len(decorator.args) >= 2 else None
                        if not isinstance(values, ast.List) or not values.elts:
                            raise ValueError("Parametrize needs a nonempty literal list")
                        try:
                            ast.literal_eval(values)
                        except (TypeError, ValueError):
                            raise ValueError("Parametrize needs a literal list") from None
                    count *= len(decorator.args[1].elts)
            if strict and node.name in tests:
                raise ValueError("Duplicate test name")
            tests[node.name] = (file.stem, count)
    return tests


def report_counts(report, visible, hidden):
    expected = visible | hidden
    totals = [sum(count for _, count in tests.values()) for tests in (visible, hidden)]
    empty = tuple({"passed": 0, "total": total} for total in totals)
    if not isinstance(report, dict) or report.get("grade") not in ("pass", "fail"):
        return empty, False
    total, bad, missing = (report.get(key) for key in ("tests", "not_passed", "missing"))
    if type(total) is not int or not isinstance(bad, list) or not isinstance(missing, list):
        return empty, False
    if any(not isinstance(name, str) for name in bad) or len(set(bad)) != len(bad):
        return empty, False
    absent = set()
    for pair in missing:
        if (not isinstance(pair, list) or len(pair) != 2 or
                any(not isinstance(part, str) for part in pair)):
            return empty, False
        module, name = pair
        if name in absent or name not in expected or expected[name][0] != module:
            return empty, False
        absent.add(name)
    failures = Counter(name.split("[", 1)[0] for name in bad)
    if any(name not in expected or name in absent or count > expected[name][1]
           for name, count in failures.items()):
        return empty, False
    missing_total = sum(expected[name][1] for name in absent)
    if total != sum(totals) - missing_total or (report["grade"] == "pass") != (not bad and not absent):
        return empty, False
    counts = []
    for tests, total in zip((visible, hidden), totals):
        not_passed = sum(count if name in absent else failures[name]
                         for name, (_, count) in tests.items())
        counts.append({"passed": total - not_passed, "total": total})
    return counts, True


def own_suite(report, visible):
    """The tests that ran and were not skipped in the fighter's own project, such as tests.test_split::test_total.

    An original one needs all its cases.

    None means that nobody looked. If its project did not report at all, no test is known to have run.
    """
    if not isinstance(report, dict) or "own_suite" not in report:
        return None
    names = report["own_suite"]
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        return set()
    ran = Counter(name.split("[", 1)[0] for name in names)
    cases = {f"tests.{module}::{name}": count for name, (module, count) in visible.items()}
    return {name for name in ran if ran[name] >= cases.get(name, 1)}


def grade_fix(*, report, visible, hidden, applied, lines, fouls):
    counts, usable = report_counts(report, visible, hidden)
    visible_count, hidden_count = counts
    reasons = []
    if not applied:
        reasons.append("patch_does_not_apply")
    if not usable:
        reasons.append("no_test_report")
    else:
        for label, count in zip(("visible", "hidden"), counts):
            if count["passed"] != count["total"]:
                reasons.append(f"{label}_tests_failed")
    if lines == 0:
        reasons.append("no_source_change")
    if fouls:
        reasons.append("foul")
    return {
        "valid": not reasons, "applied": applied, "visible": visible_count,
        "hidden": hidden_count, "invalid_reasons": reasons,
    }
