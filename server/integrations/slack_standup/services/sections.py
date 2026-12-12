"""Which section of the standup form an open task belongs to. A pure rule: no database, no Slack.

A task appears once, under the first section it fits, checked in this order:
  blockers       status Blocked, however old
  overdue        due before today, however old
  due_soon       due today or within the next DUE_SOON_DAYS days
  previous_week  none of the above, but updated within the last PREVIOUS_WEEK_DAYS days
A Done task, a task in Review (it is waiting on the manager, so it is not the assignee's to update), or an open one that
fits none of these (due later, untouched for weeks), gets no section.
"""
from datetime import date, datetime, timedelta

from integrations.slack_standup.states import (
    DUE_SOON_DAYS,
    PREVIOUS_WEEK_DAYS,
    SECTION_BLOCKERS,
    SECTION_DUE_SOON,
    SECTION_OVERDUE,
    SECTION_PREVIOUS_WEEK,
)


def section_for(status: str, due_at: date | None, updated_at: datetime, today: date) -> str | None:
    if status in ("done", "review"):
        return None
    if status == "blocked":
        return SECTION_BLOCKERS
    if due_at is not None and due_at < today:
        return SECTION_OVERDUE
    if due_at is not None and due_at <= today + timedelta(days=DUE_SOON_DAYS):
        return SECTION_DUE_SOON
    # the server's own clock, like `today` (the app runs in India time, see Dockerfile.api)
    if updated_at.astimezone().date() >= today - timedelta(days=PREVIOUS_WEEK_DAYS):
        return SECTION_PREVIOUS_WEEK
    return None


def days_overdue(due_at: date | None, today: date) -> int | None:
    return (today - due_at).days if due_at is not None and due_at < today else None


def days_until_due(section: str, due_at: date | None, today: date) -> int | None:
    return (due_at - today).days if section == SECTION_DUE_SOON and due_at is not None else None
