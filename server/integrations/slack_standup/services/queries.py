"""Reads for the Slack standup bot. Queries only: nothing here changes anything."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from integrations.slack_standup import schemas
from integrations.slack_standup.services import sections
from integrations.slack_standup.states import SECTIONS
from models import Person, Task
from security.authorization import assignee_transitions_for


def find_person(db: Session, slack_user_id: str) -> Person | None:
    """The active, not-removed person with this Slack id, or None."""
    return db.scalar(select(Person).where(
        Person.slack_user_id == slack_user_id, Person.active.is_(True), Person.is_deleted.is_(False),
    ))


def list_pending(db: Session, slack_user_id: str, today: date | None = None) -> list[schemas.PendingTask]:
    """The person's open tasks that fit a standup section (not Done, not in Review), in section order, newest update first
    inside each.
    An unknown, inactive or removed person has none (an empty list, not an error: the bot shows "no tasks")."""
    today = today or date.today()
    person = find_person(db, slack_user_id)
    if person is None:
        return []
    found: list[tuple[str, Task]] = []
    for task in db.scalars(select(Task).where(Task.assignee_id == person.id, Task.status != "done")):
        section = sections.section_for(task.status, task.due_at, task.updated_at, today)
        if section is not None:
            found.append((section, task))
    found.sort(key=lambda item: (SECTIONS.index(item[0]), -item[1].updated_at.timestamp()))
    return [
        schemas.PendingTask(
            id=task.id,
            number=task.number,
            title=task.title,
            priority=task.priority,
            status=task.status,
            due_at=task.due_at,
            updated_at=task.updated_at,
            section=section,
            days_overdue=sections.days_overdue(task.due_at, today),
            days_until_due=sections.days_until_due(section, task.due_at, today),
            moves=[schemas.AllowedMove(to=m.to, needs_reason=m.needs_reason) for m in assignee_transitions_for(person, task)],
        )
        for section, task in found
    ]
