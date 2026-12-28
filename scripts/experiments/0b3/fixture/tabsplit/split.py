"""Split a shared bill. All amounts are whole cents."""


def split_evenly(total_cents: int, people: int) -> list[int]:
    """Return what each person owes, in order."""
    if people < 1:
        raise ValueError("people must be at least 1")
    if total_cents < 0:
        raise ValueError("total_cents must not be negative")
    share = total_cents // people
    return [share] * people


def format_cents(cents: int) -> str:
    """Format cents as dollars, such as 1050 -> $10.50."""
    return f"${cents // 100}.{cents % 100:02d}"
