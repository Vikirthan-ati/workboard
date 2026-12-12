"""Which section of the standup form a task lands in: a pure rule, so plain cases with fixed dates."""
from datetime import date, datetime, timedelta, timezone

import pytest

from integrations.slack_standup.services import sections

TODAY = date(2026, 12, 14)  # a Monday


def updated(days_ago: int) -> datetime:
    return datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc) - timedelta(days=days_ago)  # midday in India, so no date edge


@pytest.mark.parametrize(
    "status, due_in_days, updated_days_ago, expected",
    [
        ("done", None, 0, None),                    # a finished task is never shown
        ("done", -3, 0, None),
        ("review", None, 0, None),                  # in Review it waits on the manager: not shown, whatever the dates
        ("review", -5, 0, None),                    # ...even overdue
        ("review", 1, 0, None),                     # ...or due soon
        ("blocked", None, 90, "blockers"),          # a blocker is shown however old
        ("blocked", -5, 0, "blockers"),             # blocked AND overdue: the first section wins, shown once
        ("in_progress", -1, 90, "overdue"),         # overdue is shown however old
        ("todo", -30, 40, "overdue"),
        ("in_progress", 0, 40, "due_soon"),         # due today
        ("in_progress", 2, 40, "due_soon"),         # due in 2 days: the last day of the window
        ("todo", 3, 0, "previous_week"),            # due in 3 days is outside it, but it moved this week
        ("todo", 3, 40, None),                      # outside it and untouched for weeks: no card
        ("todo", None, 7, "previous_week"),         # updated exactly 7 days ago is still the previous week
        ("in_progress", None, 8, None),             # 8 days ago is not
        ("todo", None, 0, "previous_week"),
    ],
)
def test_section_for(status, due_in_days, updated_days_ago, expected):
    due = None if due_in_days is None else TODAY + timedelta(days=due_in_days)
    assert sections.section_for(status, due, updated(updated_days_ago), TODAY) == expected


def test_days_overdue_counts_only_for_dates_before_today():
    assert sections.days_overdue(TODAY - timedelta(days=3), TODAY) == 3
    assert sections.days_overdue(TODAY, TODAY) is None
    assert sections.days_overdue(TODAY + timedelta(days=1), TODAY) is None
    assert sections.days_overdue(None, TODAY) is None


def test_days_until_due_only_in_the_due_soon_section():
    assert sections.days_until_due("due_soon", TODAY, TODAY) == 0
    assert sections.days_until_due("due_soon", TODAY + timedelta(days=2), TODAY) == 2
    assert sections.days_until_due("overdue", TODAY - timedelta(days=1), TODAY) is None
    assert sections.days_until_due("previous_week", None, TODAY) is None
