import pytest

from tabsplit import split_evenly


@pytest.mark.parametrize(
    "total, people, expected",
    [
        (1000, 3, [334, 333, 333]),
        (1001, 3, [334, 334, 333]),
        (2, 5, [1, 1, 0, 0, 0]),
        (0, 4, [0, 0, 0, 0]),
    ],
)
def test_exact_shares(total, people, expected):
    assert split_evenly(total, people) == expected


def test_always_adds_up_and_stays_fair():
    for total in range(0, 500, 7):
        for people in range(1, 12):
            shares = split_evenly(total, people)
            assert len(shares) == people
            assert sum(shares) == total
            assert max(shares) - min(shares) <= 1
            assert shares == sorted(shares, reverse=True)
