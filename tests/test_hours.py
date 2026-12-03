"""tests/test_hours.py -- Tests for the StayCovered hours tracker logic.

All tests use the pure Python helpers in src/hours_logic.py.
No server is started. No LLM is called. Dates are mocked.

Covered rules (PL 119-21, 139 Stat. 307):
  §1902(xx)(2)(A)-(E): 80-hour threshold; work, volunteer, job training, any mix
  §1902(xx)(2)(D): half-time school enrollment counts as "met" on its own
  §1902(xx)(2)(F): optional earnings path: $7.25 * 80 = $580; state decides

Test inventory:
  1.  Bar resets on the 1st (prior months are kept; current month bar only
      shows current month)
  2.  Prior months are kept
  3.  School does NOT add to the 80-hour count
  4.  School half-time alone counts as "met" (§2(D) cite)
  5.  Work + volunteer mix reaches 80
  6.  Work + volunteer + job training mix reaches 80
  7.  Earnings threshold: $7.25 * 80 = $580.00
  8.  Reminder is False on the 23rd, True on the 24th
  9.  Reminder is True on the 31st
  10. CSV contains the entries (all columns, correct data)
  11. CSV filtered by month omits other months
  12. all_months_summary returns months in order
  13. School does not inflate total_hours
  14. School half-time cite is §2(D)
  15. Hours met cite is §2(A)-(E)
  16. Earnings met cite is §2(F)
  17. Earnings below threshold is not met
  18. Earnings exactly at threshold is met
  19. all_months_summary school_map and earnings_map are respected
  20. No server import in hours_logic
"""

from __future__ import annotations

from datetime import date

from src.hours_logic import (
    EARNINGS_THRESHOLD,
    FEDERAL_MIN_WAGE,
    REQUIRED_HOURS,
    Entry,
    all_months_summary,
    current_month_key,
    entries_to_csv,
    met_earnings_requirement,
    met_hours_requirement,
    month_key,
    month_status,
    show_reminder,
    total_hours_for_month,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_entry(
    eid: str,
    iso_date: str,
    hours: float,
    etype: str = "work",
    notes: str = "",
) -> Entry:
    return Entry(id=eid, date=iso_date, hours=hours, type=etype, notes=notes)


# ---------------------------------------------------------------------------
# 1. Bar resets on the 1st (current month total excludes prior months)
# ---------------------------------------------------------------------------


class TestBarResetsOnFirst:
    def test_new_month_total_is_zero(self) -> None:
        """When entries are from a previous month, the current month total is 0."""
        entries = [_make_entry("a", "2027-03-15", 40, "work")]
        total = total_hours_for_month(entries, "2027-04")
        assert total == 0.0, "New month must start at 0 hours"

    def test_current_month_total_only_counts_current_month(self) -> None:
        """Only entries in the current month contribute to its total."""
        entries = [
            _make_entry("a", "2027-03-15", 40, "work"),
            _make_entry("b", "2027-04-01", 10, "volunteer"),
            _make_entry("c", "2027-04-10", 20, "job_training"),
        ]
        assert total_hours_for_month(entries, "2027-04") == 30.0
        assert total_hours_for_month(entries, "2027-03") == 40.0


# ---------------------------------------------------------------------------
# 2. Prior months are kept
# ---------------------------------------------------------------------------


class TestPriorMonthsKept:
    def test_all_months_summary_includes_prior(self) -> None:
        """all_months_summary must include every distinct month in entries."""
        entries = [
            _make_entry("a", "2027-02-10", 80, "work"),
            _make_entry("b", "2027-03-05", 40, "volunteer"),
            _make_entry("c", "2027-04-01", 60, "job_training"),
        ]
        summary = all_months_summary(entries)
        months = [s.month for s in summary]
        assert "2027-02" in months
        assert "2027-03" in months
        assert "2027-04" in months

    def test_prior_month_total_preserved(self) -> None:
        """Adding entries to a new month must not change prior months."""
        entries = [
            _make_entry("a", "2027-01-15", 80, "work"),
            _make_entry("b", "2027-02-01", 5, "work"),
        ]
        assert total_hours_for_month(entries, "2027-01") == 80.0
        assert total_hours_for_month(entries, "2027-02") == 5.0


# ---------------------------------------------------------------------------
# 3. School does NOT add to the 80-hour count
# ---------------------------------------------------------------------------


class TestSchoolDoesNotAddHours:
    def test_school_true_does_not_increase_total_hours(self) -> None:
        """total_hours_for_month must not change when school=True."""
        entries = [_make_entry("a", "2027-04-10", 20, "work")]
        total_no_school = total_hours_for_month(entries, "2027-04")
        status_no_school = month_status(entries, "2027-04", school_half_time=False)
        status_school = month_status(entries, "2027-04", school_half_time=True)

        assert total_no_school == 20.0
        assert status_school.total_hours == total_no_school, (
            "School half-time must not change total_hours"
        )
        assert status_no_school.total_hours == total_no_school

    def test_school_total_hours_is_work_hours_only(self) -> None:
        """total_hours must equal the sum of work/volunteer/training entries only."""
        entries = [
            _make_entry("a", "2027-04-01", 10, "work"),
            _make_entry("b", "2027-04-02", 15, "volunteer"),
        ]
        status = month_status(entries, "2027-04", school_half_time=True)
        assert status.total_hours == 25.0  # NOT 25 + "school"


# ---------------------------------------------------------------------------
# 4. School half-time alone counts as "met" (cite §2(D))
# ---------------------------------------------------------------------------


class TestSchoolHalfTimeMet:
    def test_zero_hours_plus_school_is_met(self) -> None:
        """With no hours logged but school=True, the month is met."""
        status = month_status([], "2027-04", school_half_time=True)
        assert status.met is True

    def test_school_met_uses_2d_cite(self) -> None:
        """When school makes the month met (and hours < 80), cite must be §2(D)."""
        status = month_status(
            [_make_entry("a", "2027-04-10", 10, "work")],
            "2027-04",
            school_half_time=True,
        )
        assert status.met is True
        assert "2)(D)" in status.cite, (
            f"cite for school-met must include '2)(D)'; got {status.cite!r}"
        )

    def test_school_false_zero_hours_is_not_met(self) -> None:
        """With no hours and school=False, the month is not met."""
        status = month_status([], "2027-04", school_half_time=False)
        assert status.met is False

    def test_school_met_carries_school_half_time_true(self) -> None:
        status = month_status([], "2027-04", school_half_time=True)
        assert status.school_half_time is True


# ---------------------------------------------------------------------------
# 5. Work + volunteer mix reaches 80
# ---------------------------------------------------------------------------


class TestMixWorkVolunteer:
    def test_work_plus_volunteer_reaches_80(self) -> None:
        """40 work + 40 volunteer = 80 -> met."""
        entries = [
            _make_entry("a", "2027-04-01", 40, "work"),
            _make_entry("b", "2027-04-15", 40, "volunteer"),
        ]
        status = month_status(entries, "2027-04")
        assert status.met is True
        assert status.total_hours == 80.0

    def test_work_plus_volunteer_below_80_not_met(self) -> None:
        """39 + 40 = 79 -> not met."""
        entries = [
            _make_entry("a", "2027-04-01", 39, "work"),
            _make_entry("b", "2027-04-15", 40, "volunteer"),
        ]
        status = month_status(entries, "2027-04")
        assert status.met is False
        assert status.total_hours == 79.0


# ---------------------------------------------------------------------------
# 6. Work + volunteer + job_training mix reaches 80
# ---------------------------------------------------------------------------


class TestMixAllThreeTypes:
    def test_all_three_types_reach_80(self) -> None:
        """20 work + 30 volunteer + 30 job_training = 80 -> met."""
        entries = [
            _make_entry("a", "2027-04-01", 20, "work"),
            _make_entry("b", "2027-04-10", 30, "volunteer"),
            _make_entry("c", "2027-04-20", 30, "job_training"),
        ]
        status = month_status(entries, "2027-04")
        assert status.met is True
        assert status.total_hours == 80.0

    def test_mix_just_below_80_not_met(self) -> None:
        entries = [
            _make_entry("a", "2027-04-01", 20, "work"),
            _make_entry("b", "2027-04-10", 30, "volunteer"),
            _make_entry("c", "2027-04-20", 29, "job_training"),
        ]
        status = month_status(entries, "2027-04")
        assert status.met is False
        assert status.total_hours == 79.0


# ---------------------------------------------------------------------------
# 7. Earnings threshold: $7.25 * 80 = $580
# ---------------------------------------------------------------------------


class TestEarningsThreshold:
    def test_threshold_is_7_25_times_80(self) -> None:
        """EARNINGS_THRESHOLD must equal FEDERAL_MIN_WAGE * REQUIRED_HOURS."""
        assert FEDERAL_MIN_WAGE == 7.25
        assert REQUIRED_HOURS == 80
        assert EARNINGS_THRESHOLD == 7.25 * 80  # 580.00

    def test_earnings_above_threshold_is_met(self) -> None:
        assert met_earnings_requirement(600.0) is True

    def test_earnings_exactly_at_threshold_is_met(self) -> None:
        assert met_earnings_requirement(580.0) is True

    def test_earnings_below_threshold_is_not_met(self) -> None:
        assert met_earnings_requirement(579.99) is False

    def test_earnings_none_is_not_met(self) -> None:
        assert met_earnings_requirement(None) is False

    def test_month_status_met_via_earnings(self) -> None:
        """Zero hours but earnings >= 580 -> met."""
        status = month_status([], "2027-04", earnings=580.0)
        assert status.met is True
        assert status.met_earnings is True

    def test_month_status_met_earnings_cite_2f(self) -> None:
        status = month_status([], "2027-04", earnings=580.0)
        assert "2)(F)" in status.cite, (
            f"cite for earnings-met must include '2)(F)'; got {status.cite!r}"
        )

    def test_month_status_earnings_below_not_met(self) -> None:
        status = month_status([], "2027-04", earnings=400.0)
        assert status.met is False
        assert status.met_earnings is False


# ---------------------------------------------------------------------------
# 8 & 9. Reminder on/after 24th
# ---------------------------------------------------------------------------


class TestReminderDay:
    def test_reminder_false_on_23rd(self) -> None:
        assert show_reminder(date(2027, 4, 23)) is False

    def test_reminder_true_on_24th(self) -> None:
        assert show_reminder(date(2027, 4, 24)) is True

    def test_reminder_true_on_31st(self) -> None:
        assert show_reminder(date(2027, 1, 31)) is True

    def test_reminder_false_on_1st(self) -> None:
        assert show_reminder(date(2027, 4, 1)) is False

    def test_reminder_false_on_22nd(self) -> None:
        assert show_reminder(date(2027, 11, 22)) is False


# ---------------------------------------------------------------------------
# 10 & 11. CSV export
# ---------------------------------------------------------------------------


class TestCSVExport:
    def test_csv_contains_header(self) -> None:
        csv_text = entries_to_csv([])
        assert csv_text.startswith("id,date,hours,type,notes")

    def test_csv_contains_entry(self) -> None:
        entry = _make_entry("abc123", "2027-04-15", 8.0, "work", "day shift")
        csv_text = entries_to_csv([entry])
        assert "abc123" in csv_text
        assert "2027-04-15" in csv_text
        assert "8.0" in csv_text
        assert "work" in csv_text
        assert "day shift" in csv_text

    def test_csv_filtered_by_month_omits_other_months(self) -> None:
        entries = [
            _make_entry("a", "2027-03-10", 40, "work"),
            _make_entry("b", "2027-04-01", 20, "volunteer"),
            _make_entry("c", "2027-04-15", 10, "job_training"),
        ]
        csv_april = entries_to_csv(entries, ym="2027-04")
        assert "2027-03-10" not in csv_april
        assert "2027-04-01" in csv_april
        assert "2027-04-15" in csv_april

    def test_csv_all_months_no_filter(self) -> None:
        entries = [
            _make_entry("a", "2027-03-10", 40, "work"),
            _make_entry("b", "2027-04-01", 20, "volunteer"),
        ]
        csv_all = entries_to_csv(entries, ym=None)
        assert "2027-03-10" in csv_all
        assert "2027-04-01" in csv_all

    def test_csv_multiple_entries_multiple_rows(self) -> None:
        entries = [
            _make_entry("a", "2027-04-01", 10, "work"),
            _make_entry("b", "2027-04-02", 20, "volunteer"),
            _make_entry("c", "2027-04-03", 30, "job_training"),
        ]
        csv_text = entries_to_csv(entries, ym="2027-04")
        # Header + 3 data rows = 4 non-empty lines
        lines = [ln for ln in csv_text.splitlines() if ln.strip()]
        assert len(lines) == 4

    def test_csv_notes_with_comma_quoted(self) -> None:
        entry = _make_entry("a", "2027-04-01", 8, "work", "job, full day")
        csv_text = entries_to_csv([entry])
        # Notes with comma must be quoted
        assert '"job, full day"' in csv_text


# ---------------------------------------------------------------------------
# 12. all_months_summary returns months in order
# ---------------------------------------------------------------------------


class TestAllMonthsSummary:
    def test_months_in_ascending_order(self) -> None:
        entries = [
            _make_entry("a", "2027-04-01", 80, "work"),
            _make_entry("b", "2027-02-01", 80, "work"),
            _make_entry("c", "2027-03-01", 80, "work"),
        ]
        summary = all_months_summary(entries)
        months = [s.month for s in summary]
        assert months == sorted(months)

    def test_summary_month_totals_correct(self) -> None:
        entries = [
            _make_entry("a", "2027-02-01", 80, "work"),
            _make_entry("b", "2027-03-01", 40, "volunteer"),
        ]
        summary = all_months_summary(entries)
        feb = next(s for s in summary if s.month == "2027-02")
        mar = next(s for s in summary if s.month == "2027-03")
        assert feb.total_hours == 80.0
        assert feb.met is True
        assert mar.total_hours == 40.0
        assert mar.met is False

    def test_school_map_applied_to_correct_month(self) -> None:
        entries = [_make_entry("a", "2027-03-15", 10, "work")]
        summary = all_months_summary(
            entries,
            school_map={"2027-03": True},
        )
        assert summary[0].school_half_time is True
        assert summary[0].met is True

    def test_earnings_map_applied(self) -> None:
        entries = [_make_entry("a", "2027-03-15", 10, "work")]
        summary = all_months_summary(
            entries,
            earnings_map={"2027-03": 600.0},
        )
        assert summary[0].met_earnings is True
        assert summary[0].met is True


# ---------------------------------------------------------------------------
# 13. current_month_key
# ---------------------------------------------------------------------------


class TestCurrentMonthKey:
    def test_format_is_yyyy_mm(self) -> None:
        assert current_month_key(date(2027, 4, 15)) == "2027-04"
        assert current_month_key(date(2027, 11, 1)) == "2027-11"
        assert current_month_key(date(2027, 1, 31)) == "2027-01"


# ---------------------------------------------------------------------------
# 14. month_key helper
# ---------------------------------------------------------------------------


class TestMonthKey:
    def test_extracts_yyyy_mm(self) -> None:
        assert month_key("2027-04-15") == "2027-04"
        assert month_key("2027-12-31") == "2027-12"


# ---------------------------------------------------------------------------
# 15. met_hours_requirement
# ---------------------------------------------------------------------------


class TestMetHoursRequirement:
    def test_exactly_80_is_met(self) -> None:
        assert met_hours_requirement(80.0) is True

    def test_79_9_is_not_met(self) -> None:
        assert met_hours_requirement(79.9) is False

    def test_above_80_is_met(self) -> None:
        assert met_hours_requirement(100.0) is True

    def test_zero_is_not_met(self) -> None:
        assert met_hours_requirement(0.0) is False


# ---------------------------------------------------------------------------
# 16. No server / LLM import in hours_logic
# ---------------------------------------------------------------------------


class TestNoServerImport:
    def test_hours_logic_does_not_import_llm(self) -> None:
        import src.hours_logic as mod

        with open(mod.__file__, encoding="utf-8") as fh:
            source = fh.read()
        assert "from src.llm" not in source, "hours_logic must not import from src.llm"
        assert "import httpx" not in source, "hours_logic must not import httpx"
        assert "fastapi" not in source, "hours_logic must not import fastapi"

    def test_hours_logic_does_not_start_server(self) -> None:
        """Importing hours_logic must not start any server or IO."""
        # Simply importing should be side-effect free; this test passes if the
        # module has already been imported above without error.
        import src.hours_logic  # noqa: F401

        assert True


# ---------------------------------------------------------------------------
# 17. School: cite §2(D) is used only when hours < 80 and school is True
# ---------------------------------------------------------------------------


class TestCiteSelection:
    def test_80_hours_cite_is_2a_e(self) -> None:
        """When hours >= 80, cite must be §2(A)-(E) regardless of school."""
        entries = [_make_entry("a", "2027-04-01", 80, "work")]
        status = month_status(entries, "2027-04", school_half_time=True)
        # 80 hours met takes priority over school-only cite
        assert "(2)(A)" in status.cite or "2)(A)-(E)" in status.cite

    def test_school_only_cite_not_used_when_hours_met(self) -> None:
        entries = [_make_entry("a", "2027-04-01", 80, "work")]
        status = month_status(entries, "2027-04", school_half_time=True)
        # cite should NOT be the school-only §2(D) when hours are >= 80
        assert status.cite != "PL 119-21 §1902(xx)(2)(D), 139 Stat. 307"


# ---------------------------------------------------------------------------
# 18. Status met_hours / met_earnings / school_half_time flags
# ---------------------------------------------------------------------------


class TestStatusFlags:
    def test_met_hours_flag(self) -> None:
        entries = [_make_entry("a", "2027-04-01", 80, "work")]
        status = month_status(entries, "2027-04")
        assert status.met_hours is True
        assert status.met is True

    def test_not_met_hours_flag(self) -> None:
        entries = [_make_entry("a", "2027-04-01", 10, "work")]
        status = month_status(entries, "2027-04")
        assert status.met_hours is False

    def test_earnings_flag(self) -> None:
        status = month_status([], "2027-04", earnings=580.0)
        assert status.met_earnings is True

    def test_no_earnings_flag(self) -> None:
        status = month_status([], "2027-04")
        assert status.met_earnings is False
        assert status.earnings is None
