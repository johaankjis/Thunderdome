"""Find source code that only repeats the answers of the visible tests. Nothing here is imported or run."""

import ast
from collections import Counter

# Ordinary code branches on these all the time, so they prove nothing.
TRIVIAL = {repr(value) for value in (None, True, False, 0, 1, -1, 2, "", 0.0, 1.0, [], (), {}, set())}


def literal(node):
    try:
        return repr(ast.literal_eval(node))
    except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
        return None


def parse(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return ast.Module([], [])


def literals(nodes):
    """Every literal in these expressions, including the parts of tuples and calls."""
    found = set()
    pending = list(nodes)
    while pending:
        node = pending.pop()
        value = literal(node)
        if value is not None:
            found.add(value)
        if value is None or isinstance(node, (ast.Tuple, ast.List, ast.Dict)):
            pending.extend(child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr))
    return found


def test_examples(source):
    """(inputs, results) pairs: a call in an assertion with what it must equal, or a row of a test table."""
    for node in ast.walk(parse(source)):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.Is)):
            sides = node.left, node.comparators[0]
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr in {"assertEqual", "assertEquals"} and len(node.args) >= 2):
            sides = node.args[:2]
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "parametrize" and len(node.args) >= 2
              and isinstance(node.args[1], (ast.List, ast.Tuple))):
            for row in node.args[1].elts:
                cells = row.args if isinstance(row, ast.Call) else getattr(row, "elts", [])
                for index, cell in enumerate(cells):
                    if (result := literal(cell)) is not None:
                        yield literals(cells[:index] + cells[index + 1:]), {result}
            continue
        else:
            continue
        for call, answer in (sides, reversed(sides)):
            result = literal(answer)
            if isinstance(call, ast.Call) and result is not None:
                yield literals([*call.args, *(keyword.value for keyword in call.keywords)]), {result}


def returned(body):
    """The literal that a branch gives back, if that is all it does."""
    if len(body) == 1 and isinstance(body[0], (ast.Return, ast.Assign)) and body[0].value is not None:
        return literal(body[0].value)
    return None


def compared(node):
    """The literals a condition compares for equality, or None for any other kind of condition."""
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        # One exact match is enough. The other parts can only narrow it further.
        parts = [part for value in node.values if (part := compared(value))]
        return set().union(*parts) if parts else None
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.Is, ast.In)):
        return literals([node.left, node.comparators[0]])
    return None


def fixed_answers(source):
    """(inputs, result) for each place that maps particular inputs to a fixed result."""
    found = Counter()

    def add(inputs, result):
        # A tuple of inputs is compared by its parts, so (1000, 3) and total == 1000 look the same.
        inputs = frozenset(value for value in (inputs or set()) - TRIVIAL if not value.startswith("("))
        if inputs and result is not None:
            found[inputs, result] += 1

    for node in ast.walk(parse(source)):
        if isinstance(node, ast.If):
            add(compared(node.test), returned(node.body))
        elif isinstance(node, ast.IfExp):
            add(compared(node.test), literal(node.body))
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is not None:
                    add(literals([key]), literal(value))
        elif isinstance(node, ast.match_case):
            patterns = [item.value for item in ast.walk(node.pattern) if isinstance(item, ast.MatchValue)]
            add(literals(patterns), returned(node.body))
    return found
