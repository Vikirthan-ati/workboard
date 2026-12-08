"""What happens when someone presses a button on their DM card. Each function takes who pressed (their Slack user id) and
returns a message to show them when something went wrong, or None. The rules are the server's own: the move goes through
`commands.move_task_as_assignee`, so what the card offers and what is allowed can never drift apart.
"""
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from core.exceptions import AppError
from database.config import SessionLocal
from models import Person, SlackDm, Task
from notifications.services import commands as notification_commands
from security.authorization import assignee_transitions_for, can_assignee_comment
from slack import blocks
from slack.services import dm, home, notification_dm
from tasks.services import commands

logger = logging.getLogger(__name__)
NOT_FOUND = "I could not find you in the Work Board directory, so I cannot move this task."


def _person(db, slack_user_id: str) -> Person | None:
    return db.scalar(select(Person).where(Person.slack_user_id == slack_user_id, Person.active.is_(True)))


def move(slack_user_id: str, task_id: str, to: str, reason: str | None) -> str | None:
    """Move the task as the person who pressed. The move is on the timeline under their name, marked as from Slack.
    Redraws the card afterwards."""
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        return "That task could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        if person is None:
            return NOT_FOUND
        try:
            commands.move_task_as_assignee(db, person, task_uuid, to, reason, source="slack")
        except AppError as err:
            db.rollback()
            current_status = db.scalar(select(Task.status).where(Task.id == task_uuid))
            dm.refresh_card(task_uuid)  # the dropdown showed the choice before it was refused: put it back
            home.publish(slack_user_id)
            if err.code == "invalid_transition" and current_status == to:
                label = blocks.STATUS_LABEL.get(to, to)
                return f"This task is already {label}. I've refreshed the Slack card."
            return err.message
        person_id = person.id
        team_id = db.scalar(select(Task.team_id).where(Task.id == task_uuid))
    dm.refresh_card(task_uuid)
    dm.post_move(task_uuid, person_id, to, reason)  # their own reason (Blocked, or back to To Do), kept in the thread
    home.publish(slack_user_id)  # and the Home tab, if the move was made there
    if team_id is not None:
        notification_dm.send_pending(team_id)
    return None


def mark_notification_read(slack_user_id: str, notification_id: str) -> str | None:
    """Mark one Home-tab update read in the database, then redraw from committed state."""
    try:
        notification_uuid = uuid.UUID(notification_id)
    except ValueError:
        return "That update could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        if person is None:
            return NOT_FOUND
        try:
            notification_commands.mark_read(db, person, notification_uuid)
        except AppError as err:
            db.rollback()
            return err.message
    notification_dm.refresh_read_notification(notification_uuid)
    home.publish(slack_user_id)
    return None


def reset_card(task_id: str, slack_user_id: str | None = None) -> None:
    """Redraw a task's card (and the person's Home tab) from its real state, for when a dropdown shows a choice that was not
    carried out."""
    try:
        dm.refresh_card(uuid.UUID(task_id))
    except ValueError:
        pass
    if slack_user_id:
        home.publish(slack_user_id)


def comment(slack_user_id: str, task_id: str, text: str) -> str | None:
    """Save the comment on the task as the person who pressed (on the timeline under their name, marked as from Slack) and
    post it in the card's thread."""
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        return "That task could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        if person is None:
            return NOT_FOUND
        try:
            commands.add_comment_as_assignee(db, person, task_uuid, uuid.uuid4(), text, source="slack")
        except AppError as err:
            db.rollback()
            return err.message
        name, said = person.name, text.strip()
        team_id = db.scalar(select(Task.team_id).where(Task.id == task_uuid))
    dm.post_comment(task_uuid, name, "you", said)
    if team_id is not None:
        notification_dm.send_pending(team_id)
    return None


def start_reply_thread(slack_user_id: str, channel: str, task_id: str) -> str | None:
    """Create the task thread for its current assignee; subsequent replies arrive as message.im events."""
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        return "That task could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        if person is None:
            return NOT_FOUND
        row = db.scalar(select(SlackDm).where(
            SlackDm.task_id == task_uuid,
            SlackDm.person_id == person.id,
            SlackDm.dm_channel == channel,
            SlackDm.status == "sent",
            SlackDm.replaced_at.is_(None),
        ))
        task = db.get(Task, task_uuid)
        if row is None or task is None or task.is_deleted or task.assignee_id != person.id:
            return "This task card is no longer available."
        if not can_assignee_comment(person, task):
            return "Replies are closed on Done tasks."
    # Older task cards exposed a Comment button. Refresh that card into the current layout;
    # the native Slack thread composer is where replies are written.
    dm.refresh_card(task_uuid)
    return None


def thread_reply(
    slack_user_id: str, channel: str, thread_ts: str, message_ts: str, text: str | None,
    files: list[dict] | None = None,
) -> str | None:
    """Save a current assignee's text or Slack file references on that task thread. Never echo it back to Slack."""
    body = (text or "").strip()
    files = [file for file in (files or []) if isinstance(file, dict) and str(file.get("id") or "").startswith("F")]
    if not body and not files:
        return None
    if len(body) > 1000:
        return "Replies can be at most 1000 characters."
    team_id = None
    try:
        # The same Slack message always maps to the same activity id, so a retried delivery hits IntegrityError below and is dropped.
        message_id = uuid.uuid5(uuid.NAMESPACE_URL, f"slack-task-reply:{channel}:{message_ts}")
        with SessionLocal() as db:
            person = _person(db, slack_user_id)
            if person is None or person.is_deleted:
                return None
            row = db.scalar(select(SlackDm).where(
                SlackDm.dm_channel == channel,
                SlackDm.message_ts == thread_ts,
                SlackDm.person_id == person.id,
                SlackDm.status == "sent",
                SlackDm.replaced_at.is_(None),
            ))
            task = db.get(Task, row.task_id) if row is not None else None
            if task is None or task.is_deleted or task.assignee_id != person.id:
                return None  # ordinary DMs, stale cards and other people's tasks are not Work Board replies
            try:
                commands.add_comment_as_assignee(
                    db, person, task.id, message_id, body, source="slack", attachments=files,
                )
            except AppError as err:
                db.rollback()
                return err.message
            except IntegrityError:
                # Slack may retry an Events API delivery. The Slack message timestamp gives it a stable activity id.
                db.rollback()
                return None
            team_id = task.team_id
    except Exception:  # noqa: BLE001
        logger.exception("Saving a Slack task-thread reply failed")
        return "The reply could not be saved. Please try again."
    if team_id is not None:
        notification_dm.send_pending(team_id)
    return None


def comment_view(slack_user_id: str, task_id: str) -> tuple[dict | None, str | None]:
    """The comment form to open: (view, None), or (None, why it cannot be opened)."""
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        return None, "That task could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        task = db.get(Task, task_uuid)
        if person is None or task is None:
            return None, NOT_FOUND if person is None else "That task could not be found."
        if not can_assignee_comment(person, task):
            return None, "You cannot comment on this task any more."
        return blocks.comment_modal(task), None


def reason_view(slack_user_id: str, task_id: str, to: str) -> tuple[dict | None, str | None]:
    """The reason form to open for a move that needs one: (view, None), or (None, why it cannot be opened)."""
    try:
        task_uuid = uuid.UUID(task_id)
    except ValueError:
        return None, "That task could not be found."
    with SessionLocal() as db:
        person = _person(db, slack_user_id)
        task = db.get(Task, task_uuid)
        if person is None or task is None:
            return None, NOT_FOUND if person is None else "That task could not be found."
        if not any(m.to == to for m in assignee_transitions_for(person, task)):
            return None, f"You cannot move this task to {to.replace('_', ' ')} from here."
        return blocks.reason_modal(task, to), None
