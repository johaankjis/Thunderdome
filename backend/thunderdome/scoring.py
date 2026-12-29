"""Version 1 scoring. Fractions are kept until the display boundary."""

from fractions import Fraction

SCORING_VERSION = 1


def display(points):
    tenths = points * 10 + Fraction(1, 2)
    return (tenths.numerator // tenths.denominator) / 10


def decide(kind, corners):
    if kind == "experiment":
        return decision("unscored", None, "experiment", "This experiment was unscored."), {}
    valid = [key for key, corner in corners.items() if corner["grade"]["valid"]]
    if not valid:
        return decision("no_winner", None, "no_valid_fix", "Neither fix passed grading."), {}
    if len(valid) == 1:
        winner = valid[0]
        return decision("win", winner, "only_valid_fix", f"Only {winner.upper()} had a valid fix."), {}

    fastest = min(c["time_ms"] for c in corners.values())
    smallest = min(c["lines_changed"] for c in corners.values())
    totals = {}
    scores = {}
    for key, corner in corners.items():
        time = corner["time_ms"]
        speed = Fraction(50 * fastest, time) if time else Fraction(50)
        size = Fraction(50 * smallest, corner["lines_changed"])
        totals[key] = speed + size
        scores[key] = {"speed": display(speed), "size": display(size), "total": display(totals[key])}

    reason = f"Both fixes work. A scored {scores['a']['total']:.1f} and B scored {scores['b']['total']:.1f}."
    gap = totals["a"] - totals["b"]
    if abs(gap) <= 3:
        result = decision("draw", None, "within_three_points", reason)
    else:
        result = decision("win", "a" if gap > 0 else "b", "higher_score", reason)
    return result, scores


def decision(outcome, winner, reason_code, reason):
    return {"outcome": outcome, "winner": winner, "reason_code": reason_code, "reason": reason}
