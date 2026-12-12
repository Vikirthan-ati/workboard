"""Writes for the Slack standup bot. A command checks, writes, commits once and returns nothing."""
import uuid

from sqlalchemy.orm import Session

from core.exceptions import AppError
from integrations.slack_standup.states import NO_UPDATE_COMMENT, SOURCE_STANDUP
from models import Person
from security import authorization
from tasks.services import activity, commands as task_commands
from tasks.services.lookup import get_task


def move_task(db: Session, person: Person, task_id: uuid.UUID, to: str, note: str | None) -> None:
    """Move the person's own task from the standup form. It is the same move the assignee makes in Slack
    (`move_task_as_assignee`), so its rules apply unchanged: only the assignee, only up to Review, and a reason for Blocked
    and for going back to To Do (`reason_required`, `invalid_transition`, `forbidden`). The timeline entry is marked
    `standup`, and the note is only what the person wrote."""
    task_commands.move_task_as_assignee(db, person, task_id, to, note, source=SOURCE_STANDUP)


def note_no_update(db: Session, person: Person, task_id: uuid.UUID) -> None:
    """The person ticked "No updates" on their own task: leave "No updates yet - from standup submit" as a comment from
    them (`forbidden` if the task is not theirs, `task_done` if it is finished). The comment does NOT touch the task's
    `updated_at`, or a task someone keeps ticking would look freshly active and stay on the form for ever. It is marked
    `standup`, which sends no reply notification (only `slack` comments do), so managers hear nothing extra."""
    task = get_task(db, task_id, lock=True)
    if not authorization.is_assignee(person, task):
        raise AppError("forbidden", "Only the person this task is assigned to can say it has no updates.", 403)
    if not authorization.can_assignee_comment(person, task):
        raise AppError("task_done", "A finished task takes no comments.", 409)
    activity.record(db, person, task, "comment", entry_id=uuid.uuid4(), note=NO_UPDATE_COMMENT, source=SOURCE_STANDUP)
    db.commit()
