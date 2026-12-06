"""Schedule on the local clock: occupied hours, early start and run-on, midnight, changes."""

from datetime import date, datetime

import pytest

from hvac_fdd.model import ScheduleRow
from hvac_fdd.schedule import Schedule

WEEK = frozenset(range(5))
ROWS = [ScheduleRow("U", date(2026, 1, 1), WEEK, 360, 1080, "Mon-Fri 06:00-18:00"),
        ScheduleRow("U", date(2026, 1, 1), frozenset({5}), 480, 720, "Sat 08:00-12:00"),
        ScheduleRow("U", date(2026, 4, 13), WEEK, 420, 1020, "Mon-Fri 07:00-17:00"),
        ScheduleRow("N", date(2026, 1, 1), WEEK, 0, 1440, "Mon-Fri 00:00-24:00")]
S = Schedule(ROWS)


@pytest.mark.parametrize("when,want", [
    (datetime(2026, 1, 5, 6, 0), True), (datetime(2026, 1, 5, 5, 45), False),
    (datetime(2026, 1, 5, 17, 45), True), (datetime(2026, 1, 5, 18, 0), False),
    (datetime(2026, 1, 10, 9, 0), True), (datetime(2026, 1, 10, 12, 0), False),
    (datetime(2026, 1, 11, 9, 0), False), (datetime(2026, 4, 13, 6, 30), False),
    (datetime(2026, 4, 13, 7, 0), True), (datetime(2026, 4, 10, 6, 30), True),
    (datetime(2026, 4, 13, 17, 15), False), (datetime(2026, 3, 8, 9, 0), False),
])
def test_occupied(when, want):
    assert S.occupied("U", when) is want


@pytest.mark.parametrize("when,want", [
    (datetime(2026, 1, 5, 4, 0), True), (datetime(2026, 1, 5, 3, 45), False),
    (datetime(2026, 1, 5, 18, 15), True), (datetime(2026, 1, 5, 18, 30), False),
    (datetime(2026, 1, 10, 6, 0), True), (datetime(2026, 1, 10, 12, 29), True),
    (datetime(2026, 1, 10, 12, 30), False), (datetime(2026, 1, 11, 23, 0), False),
])
def test_allowed_with_early_start_and_run_on(when, want):
    assert S.allowed("U", when, 120, 30) is want


@pytest.mark.parametrize("when,want", [
    (datetime(2026, 1, 9, 23, 59), True),   # Friday, all day
    (datetime(2026, 1, 10, 0, 15), True),   # Saturday 00:15, run-on from Friday 24:00
    (datetime(2026, 1, 10, 0, 30), False),
    (datetime(2026, 1, 11, 22, 0), True),   # Sunday 22:00, early start for Monday 00:00
    (datetime(2026, 1, 11, 21, 59), False),
])
def test_allowed_across_midnight(when, want):
    assert S.allowed("N", when, 120, 30) is want


def test_changes_and_text():
    assert S.changes("U") == [date(2026, 1, 1), date(2026, 4, 13)]
    assert S.text_on("U", date(2026, 4, 12)) == "Mon-Fri 06:00-18:00; Sat 08:00-12:00"
    assert S.text_on("U", date(2026, 4, 13)) == "Mon-Fri 07:00-17:00"
    assert S.text_on("X", date(2026, 4, 13)) == "no scheduled hours"


def test_before_first_row_nothing_is_scheduled():
    assert S.windows("U", date(2025, 12, 31)) == []
    assert not S.occupied("U", datetime(2025, 12, 31, 9, 0))


def test_windows_are_sorted_and_cached():
    assert S.windows("U", date(2026, 1, 5)) == [(360, 1080)]
    assert S.windows("U", date(2026, 1, 5)) is S.windows("U", date(2026, 1, 5))
