"""Tests for parsing dates read from receipts."""

from datetime import date

import pytest

from app.core.dates import parse_receipt_date


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("03/05/2023", date(2023, 5, 3)),
        ("03.05.23", date(2023, 5, 3)),
        ("05/13/2023", date(2023, 5, 13)),
        ("2023-03-05", date(2023, 3, 5)),
        ("2023/03/05 10:20", date(2023, 3, 5)),
        ("2023-03-05T10:20:30.5", date(2023, 3, 5)),
        ("03 MAY 2023", date(2023, 5, 3)),
        ("May 3, 2023", date(2023, 5, 3)),
    ],
)
def test_parse_receipt_date(text, expected) -> None:
    assert parse_receipt_date(text).date() == expected


def test_month_first_is_used_when_day_first_is_in_the_future() -> None:
    today = date(2026, 1, 10)
    assert parse_receipt_date("01/02/2026", today).date() == date(2026, 1, 2)
    assert parse_receipt_date("10/01/2026", today).date() == date(2026, 1, 10)


def test_unreadable_date_raises() -> None:
    with pytest.raises(ValueError):
        parse_receipt_date("not a date")
