from fractions import Fraction

import pytest

from thunderdome.scoring import decide, display


def corner(time, lines, valid=True):
    return {"time_ms": time, "lines_changed": lines, "grade": {"valid": valid}, "score": None}


def test_worked_example():
    corners = {"a": corner(120000, 10), "b": corner(200000, 8)}
    result, scores = decide("official", corners)
    assert scores == {
        "a": {"speed": 50, "size": 40, "total": 90},
        "b": {"speed": 30, "size": 50, "total": 80},
    }
    assert result["winner"] == "a"
    assert all(c["score"] is None for c in corners.values())


@pytest.mark.parametrize(("a_time", "b_time", "outcome"), [
    (9401, 10000, "draw"), (9400, 10000, "draw"), (9399, 10000, "win"),
    (10000, 10000, "draw"), (10000, 9399, "win"), (0, 0, "draw"), (0, 1, "win"),
])
def test_draw_boundary_exact_despite_rounding(a_time, b_time, outcome):
    decision, scores = decide("sample", {"a": corner(a_time, 8), "b": corner(b_time, 8)})
    assert decision["outcome"] == outcome
    if abs(a_time - b_time) in (599, 600, 601):
        assert abs(scores["a"]["total"] - scores["b"]["total"]) == 3
    if outcome == "win":
        assert decision["winner"] == ("a" if a_time < b_time else "b")


def test_display_half_up():
    assert display(Fraction(181, 20)) == 9.1
    assert display(Fraction(9049, 1000)) == 9.0


@pytest.mark.parametrize(("kind", "valid", "outcome", "winner"), [
    ("official", False, "no_winner", None),
    ("official", True, "win", "a"),
    ("experiment", True, "unscored", None),
])
def test_decisions_without_points(kind, valid, outcome, winner):
    decision, scores = decide(kind, {"a": corner(None, 1, valid), "b": corner(100, 0, False)})
    assert (decision["outcome"], decision["winner"], scores) == (outcome, winner, {})
