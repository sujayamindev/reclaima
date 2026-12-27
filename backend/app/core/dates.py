"""
Date parsing for values read from receipts.
"""

import re
from datetime import date, datetime, timedelta
from typing import Optional

from dateutil import parser as dateutil_parser  # type: ignore[import-untyped]

_YEAR_FIRST = re.compile(r"\s*\d{4}\D")


def parse_receipt_date(text: str, today: Optional[date] = None) -> datetime:
    """
    Parse a purchase date, reading 03/05/2026 as 3 May.

    A purchase can't be in the future, so when that reading is and the
    month-first one isn't, the month-first one is used.

    Raises:
        ValueError, TypeError, OverflowError: If the text is not a date
    """
    # dateutil would otherwise read 2026-03-05 as 3 May too.
    if _YEAR_FIRST.match(text):
        return dateutil_parser.parse(text, dayfirst=False)

    day_first = dateutil_parser.parse(text, dayfirst=True)
    month_first = dateutil_parser.parse(text, dayfirst=False)
    # A day of slack for users whose date is ahead of the server's.
    latest = (today or datetime.now().date()) + timedelta(days=1)
    if day_first.date() > latest >= month_first.date():
        return month_first
    return day_first
