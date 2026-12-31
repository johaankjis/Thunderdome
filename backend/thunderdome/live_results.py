from .log_events import object_value

from .materials import BUILTIN as BUG_ID
STANDINS = ("good", "wrong", "crash", "slow", "login", "usage_limit", "setup_failure", "review")

REASONS = {
    "login": "A tool's login was rejected or expired.",
    "usage_limit": "A tool reached its usage limit.",
    "provider_failure": "A tool or its provider failed.",
    "setup_failed": "The fight could not be set up.",
    "connection_lost": "The connection to a fighter was lost during the fight.",
    "grading_failed": "The fixes could not be collected or graded.",
    "cleanup_failed": "Cleanup failed. Check the fighters by hand.",
    "unsafe_output": "Token-like text appeared in the fight output.",
    "cancelled": "The fight was stopped by the referee.",
    "timed_out": "The controller exceeded the overall time limit.",
    "referee_restarted": "The referee restarted during the fight",
    "other": "The controller could not complete the fight.",
}

REASON_CODES = {
    "setup failed": "setup_failed",
    "starting fixtures differ": "setup_failed",
    "unexpected Claude tools or connectors": "setup_failed",
    "could not read the result": "setup_failed",
    "could not collect a patch": "grading_failed",
    "grading did not finish cleanly": "grading_failed",
    "cleanup failed": "cleanup_failed",
    "process cleanup or status check failed": "cleanup_failed",
    "token-like text in restricted run artifacts": "unsafe_output",
    "could not scan run artifacts": "unsafe_output",
    "lost the connection to a fighter": "connection_lost",
    "controller interrupted": "cancelled",
    "login": "login",
    "usage limit": "usage_limit",
    "CLI, transport or provider failure": "provider_failure",
    "a different model answered": "provider_failure",
}


def no_contest_code(result):
    reasons = object_value(result).get("no_contest_reasons")
    codes = {
        REASON_CODES.get(reason.removeprefix("claude: ").removeprefix("codex: "))
        for reason in reasons if isinstance(reason, str)
    } if isinstance(reasons, list) else set()
    return next((code for code in ("cleanup_failed", "unsafe_output", "setup_failed", "connection_lost", "grading_failed",
                                    "login", "usage_limit", "provider_failure", "cancelled") if code in codes),
                "other")


def unsafe_reason(result):
    """Whether the controller reported unsafe output, whatever else it reported as well."""
    reasons = object_value(result).get("no_contest_reasons")
    return isinstance(reasons, list) and any(
        isinstance(reason, str) and REASON_CODES.get(reason) == "unsafe_output" for reason in reasons)
