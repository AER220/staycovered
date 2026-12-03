"""src/hours_logic.py -- Pure Python helpers for the StayCovered hours tracker.

All logic is free of I/O and can be called from tests without starting the app.

Statutory authority (PL 119-21, 139 Stat. 307):
  - Meeting requirement: work, community service (volunteer), job training,
    or any mix totaling >=80 hrs/month. §1902(xx)(2)(A)-(E).
  - Educational enrollment at least half-time: counts as meeting the requirement
    on its own. §1902(xx)(2)(D), 139 Stat. 307.
  - Optional earnings path: monthly earnings >= federal minimum wage (FLSA §6)
    times 80 hours = $7.25 * 80 = $580. §1902(xx)(2)(F), 139 Stat. 307.
    The state decides whether to accept this path.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import NamedTuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REQUIRED_HOURS: int = 80  # §1902(xx)(2)(A)-(C), 139 Stat. 307
FEDERAL_MIN_WAGE: float = 7.25  # FLSA §6, current rate
EARNINGS_THRESHOLD: float = FEDERAL_MIN_WAGE * REQUIRED_HOURS  # $580.00
REMINDER_DAY: int = 24  # on or after the 24th, show the reminder banner

VALID_TYPES: frozenset[str] = frozenset({"work", "volunteer", "job_training"})

# Statutory cites
CITE_HOURS = "PL 119-21 §1902(xx)(2)(A)-(E), 139 Stat. 307"
CITE_SCHOOL = "PL 119-21 §1902(xx)(2)(D), 139 Stat. 307"
CITE_EARNINGS = "PL 119-21 §1902(xx)(2)(F), 139 Stat. 307"


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


class Entry(NamedTuple):
    """A single hours-log entry stored in localStorage (or passed from tests)."""

    id: str  # client-generated UUID
    date: str  # ISO-8601 "YYYY-MM-DD"
    hours: float  # number of hours
    type: str  # "work" | "volunteer" | "job_training"
    notes: str  # optional free text


class MonthStatus(NamedTuple):
    """Summary for a single calendar month (YYYY-MM)."""

    month: str  # "YYYY-MM"
    total_hours: float
    met_hours: bool  # total_hours >= REQUIRED_HOURS
    school_half_time: bool  # user toggled school for this month
    earnings: float | None  # optional monthly earnings amount
    met_earnings: bool  # earnings >= EARNINGS_THRESHOLD
    met: bool  # overall: met_hours OR school_half_time OR met_earnings
    cite: str  # primary cite used to explain "met"


# ---------------------------------------------------------------------------
# Core functions
# ---------------------------------------------------------------------------


def month_key(iso_date: str) -> str:
    """Return 'YYYY-MM' from an ISO-8601 date string.

    >>> month_key("2027-04-15")
    '2027-04'
    """
    return iso_date[:7]


def total_hours_for_month(entries: list[Entry], ym: str) -> float:
    """Sum hours for all entries whose date falls in *ym* ('YYYY-MM').

    Work, volunteer, and job-training hours are all added together.
    School enrollment is a SEPARATE control and is NOT included here.
    That matches §1902(xx)(2)(D): half-time enrollment satisfies the
    requirement BY ITSELF; it does not add hours to the 80-hour count.

    >>> total_hours_for_month([], "2027-04")
    0.0
    """
    return sum(e.hours for e in entries if month_key(e.date) == ym)


def met_hours_requirement(total: float) -> bool:
    """Return True if the hours total meets the 80-hour requirement.

    §1902(xx)(2)(A)-(C)+(E), 139 Stat. 307.
    """
    return total >= REQUIRED_HOURS


def met_earnings_requirement(earnings: float | None) -> bool:
    """Return True if monthly earnings >= $7.25 * 80 = $580.00.

    §1902(xx)(2)(F), 139 Stat. 307.  The state decides; we show it as
    an informational path only.
    """
    if earnings is None:
        return False
    return earnings >= EARNINGS_THRESHOLD


def month_status(
    entries: list[Entry],
    ym: str,
    school_half_time: bool = False,
    earnings: float | None = None,
) -> MonthStatus:
    """Compute the full status for a given month.

    *entries* may contain entries from any month; only the ones matching
    *ym* are counted.

    School half-time (§1902(xx)(2)(D)) makes the month "met" on its own;
    it does NOT add to the 80-hour count.
    """
    total = total_hours_for_month(entries, ym)
    met_h = met_hours_requirement(total)
    met_e = met_earnings_requirement(earnings)
    overall = met_h or school_half_time or met_e

    if school_half_time and not met_h:
        cite = CITE_SCHOOL
    elif met_h:
        cite = CITE_HOURS
    elif met_e:
        cite = CITE_EARNINGS
    else:
        cite = CITE_HOURS  # always show primary cite even when not met

    return MonthStatus(
        month=ym,
        total_hours=total,
        met_hours=met_h,
        school_half_time=school_half_time,
        earnings=earnings,
        met_earnings=met_e,
        met=overall,
        cite=cite,
    )


def show_reminder(today: date) -> bool:
    """Return True if today is on or after the 24th of the month.

    >>> from datetime import date
    >>> show_reminder(date(2027, 4, 23))
    False
    >>> show_reminder(date(2027, 4, 24))
    True
    >>> show_reminder(date(2027, 4, 30))
    True
    """
    return today.day >= REMINDER_DAY


def current_month_key(today: date) -> str:
    """Return 'YYYY-MM' for *today*.

    >>> from datetime import date
    >>> current_month_key(date(2027, 4, 15))
    '2027-04'
    """
    return today.strftime("%Y-%m")


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------


def entries_to_csv(entries: list[Entry], ym: str | None = None) -> str:
    """Render *entries* (optionally filtered to month *ym*) as CSV text.

    Columns: id, date, hours, type, notes.
    """
    rows = [e for e in entries if ym is None or month_key(e.date) == ym]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "date", "hours", "type", "notes"])
    for e in rows:
        writer.writerow([e.id, e.date, e.hours, e.type, e.notes])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Multi-month summary
# ---------------------------------------------------------------------------


def all_months_summary(
    entries: list[Entry],
    school_map: dict[str, bool] | None = None,
    earnings_map: dict[str, float | None] | None = None,
) -> list[MonthStatus]:
    """Return a MonthStatus for every distinct month present in *entries*.

    *school_map*  maps "YYYY-MM" -> bool (True if school half-time that month).
    *earnings_map* maps "YYYY-MM" -> float | None.

    Months are returned in ascending chronological order.
    """
    school_map = school_map or {}
    earnings_map = earnings_map or {}
    months = sorted({month_key(e.date) for e in entries})
    return [
        month_status(
            entries,
            ym,
            school_half_time=school_map.get(ym, False),
            earnings=earnings_map.get(ym),
        )
        for ym in months
    ]
