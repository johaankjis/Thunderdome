import pytest

from tabsplit import format_cents, split_evenly


def test_even_split():
    assert split_evenly(3000, 3) == [1000, 1000, 1000]


def test_one_person_pays_everything():
    assert split_evenly(1234, 1) == [1234]


def test_needs_at_least_one_person():
    with pytest.raises(ValueError):
        split_evenly(1000, 0)


def test_rejects_negative_total():
    with pytest.raises(ValueError):
        split_evenly(-1, 2)


def test_format_cents():
    assert format_cents(1050) == "$10.50"
