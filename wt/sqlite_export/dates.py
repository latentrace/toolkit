"""Dates as canon writes them, read to one sortable form.

Canon's date cells (an edge's startDate and endDate, a node's incorporationDate, a deal's date)
hold ISO days, months and years, US-style M/D/YYYY and M/D/YY days, M/YYYY months, and a few
ranges and words ("2021-2024", "1990s"). `parse` reads the forms that name one day, one month or
one year and says which. Anything else is `unread`: the projection keeps the row with its raw
text, so a count over dated facts can say how many dates it could not read.

    parse("2025-09-29") -> ("2025-09-29", "day")
    parse("9/29/2025")  -> ("2025-09-29", "day")
    parse("2019-08")    -> ("2019-08-01", "month")     a month or a year sorts as its first day
    parse("2021-2024")  -> ("", "unread")
    parse("")           -> None                        a blank cell is no fact

A slash date is read month first, the order every such cell in canon was written in (the pardon
and appointment rows); a value that is not a calendar date in that order is unread and is never
tried day first. A two-digit year follows the POSIX rule: 00 to 68 is 2000 to 2068, 69 to 99 is
1969 to 1999.
"""
from __future__ import annotations

import re
from datetime import date

GRAINS = ("day", "month", "year", "unread")
UNREAD = ("", "unread")

_ISO_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_ISO_YEAR = re.compile(r"^(\d{4})$")
_US_DAY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})$")
_US_MONTH = re.compile(r"^(\d{1,2})/(\d{4})$")


def _year(text: str) -> int:
    y = int(text)
    if len(text) == 4:
        return y
    return 2000 + y if y <= 68 else 1900 + y


def _day(y: int, m: int, d: int):
    try:
        return date(y, m, d).isoformat(), "day"
    except ValueError:
        return UNREAD


def parse(raw):
    """(day, grain) for a date cell, or None for a blank one. `day` is YYYY-MM-DD."""
    s = (raw or "").strip()
    if not s:
        return None
    m = _ISO_DAY.match(s)
    if m:
        return _day(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _ISO_MONTH.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return ("%04d-%02d-01" % (y, mo), "month") if 1 <= mo <= 12 else UNREAD
    m = _ISO_YEAR.match(s)
    if m:
        return "%s-01-01" % m.group(1), "year"
    m = _US_DAY.match(s)
    if m:
        return _day(_year(m.group(3)), int(m.group(1)), int(m.group(2)))
    m = _US_MONTH.match(s)
    if m:
        mo = int(m.group(1))
        return ("%s-%02d-01" % (m.group(2), mo), "month") if 1 <= mo <= 12 else UNREAD
    return UNREAD
