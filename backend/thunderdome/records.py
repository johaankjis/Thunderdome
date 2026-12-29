from collections import defaultdict
from statistics import median

from .scoring import SCORING_VERSION

MIN_FIGHTS = 3


def summarize(entries):
    fights = len(entries)
    wins = sum(outcome == "win" for outcome, _ in entries)
    draws = sum(outcome == "draw" for outcome, _ in entries)
    working = [corner for _, corner in entries if (corner["grade"] or {}).get("valid")]
    times = [c["time_ms"] for c in working if c["time_ms"] is not None]
    enough = fights >= MIN_FIGHTS
    return {
        "fights": fights, "wins": wins, "losses": fights - wins - draws,
        "draws": draws, "valid_fixes": len(working), "enough": enough,
        "win_rate": wins / fights if enough else None,
        "valid_fix_rate": len(working) / fights if enough else None,
        "median_valid_time_ms": median(times) if times else None,
    }


def scoreboard(kind, fights):
    tools = defaultdict(list)
    total = no_contests = 0
    for fight in fights:
        if fight["kind"] != kind:
            continue
        if fight["status"] == "no_contest":
            no_contests += 1
        if fight["status"] != "finished":
            continue
        total += 1
        decision = fight["decision"]
        for key, corner in fight["corners"].items():
            outcome = "loss"
            if decision["outcome"] == "draw":
                outcome = "draw"
            elif decision["winner"] == key:
                outcome = "win"
            tools[corner["tool"]].append((fight["bug"]["type"], outcome, corner))

    rows = []
    for tool, entries in sorted(tools.items()):
        types, versions = defaultdict(list), defaultdict(list)
        for bug_type, outcome, corner in entries:
            types[bug_type].append((outcome, corner))
            versions[corner["version"], corner["model"]].append((outcome, corner))
        rows.append({
            "tool": tool, "tool_name": entries[0][2]["tool_name"],
            "overall": summarize([(outcome, corner) for _, outcome, corner in entries]),
            "by_type": {bug_type: summarize(group) for bug_type, group in sorted(types.items())},
            "versions": [
                {"version": version, "model": model, "record": summarize(group)}
                for (version, model), group in versions.items()
            ],
        })
    return {
        "kind": kind, "scoring_version": SCORING_VERSION, "min_fights": MIN_FIGHTS,
        "total_fights": total, "no_contests": no_contests, "tools": rows,
    }
