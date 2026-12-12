"""Deliver reply and status update DMs from the outbox without coupling Slack availability to task changes."""
import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import get_settings
from database.config import SessionLocal
from models import Notification, Person, SlackNotificationDm, Task, TaskActivity, Team
from slack import blocks, client
from slack.services import home
from slack.messages import REAL_SLACK_ID

MAX_ATTEMPTS = 5
logger = logging.getLogger(__name__)


def send_pending(team_id: uuid.UUID) -> None:
    """Send pending update DMs for a team. A later flush retries failures; this function never raises."""
    settings = get_settings()
    if not settings.slack_configured:
        return
    try:
        with SessionLocal() as db:
            rows = list(db.scalars(
                select(SlackNotificationDm)
                .join(Notification, Notification.id == SlackNotificationDm.notification_id)
                .join(Task, Task.id == Notification.task_id)
                .join(TaskActivity, TaskActivity.id == Notification.activity_id)
                # standup moves are sent as one digest per manager (`send_standup_digest`), not one DM each
                .where(Task.team_id == team_id, SlackNotificationDm.status == "pending", TaskActivity.source != "standup")
                .order_by(SlackNotificationDm.created_at, SlackNotificationDm.id)
                .with_for_update(of=SlackNotificationDm, skip_locked=True)
            ))
            for row in rows:
                try:
                    _send(db, row, settings.slack_bot_token, settings.workboard_url)
                except Exception:  # noqa: BLE001 - keep an unexpected failure from interrupting other replies
                    db.rollback()
                    logger.exception("Sending task update DM %s failed unexpectedly", row.id)
    except Exception:  # noqa: BLE001
        logger.exception("Reading pending task update DMs for team %s failed", team_id)


def send_standup_digest(actor_id: uuid.UUID) -> None:
    """Send each manager ONE DM for the standup moves this person just made, instead of one per task (`send_pending` skips
    `standup` entries). The notifications themselves stay one per task, so the board and the Home tab still list each.
    A manager whose send fails is retried by the next call; this function never raises."""
    settings = get_settings()
    if not settings.slack_configured:
        return
    try:
        with SessionLocal() as db:
            rows = db.execute(
                select(SlackNotificationDm, Notification, TaskActivity)
                .join(Notification, Notification.id == SlackNotificationDm.notification_id)
                .join(TaskActivity, TaskActivity.id == Notification.activity_id)
                .where(
                    TaskActivity.source == "standup", TaskActivity.actor_id == actor_id,
                    SlackNotificationDm.status == "pending",
                )
                .order_by(SlackNotificationDm.created_at, SlackNotificationDm.id)
                .with_for_update(of=SlackNotificationDm, skip_locked=True)
            ).all()
            by_manager: dict[uuid.UUID, list[tuple]] = {}
            for dm_row, notification, activity in rows:
                by_manager.setdefault(notification.recipient_id, []).append((dm_row, notification, activity))
            actor = db.get(Person, actor_id)
            for manager_id, group in by_manager.items():
                try:
                    _send_digest(db, actor, manager_id, group, settings.slack_bot_token, settings.workboard_url)
                except Exception:  # noqa: BLE001 - one manager's failure must not stop the others
                    db.rollback()
                    logger.exception("Sending the standup digest to manager %s failed unexpectedly", manager_id)
    except Exception:  # noqa: BLE001
        logger.exception("Reading the pending standup digests of %s failed", actor_id)


def _send_digest(db: Session, actor: Person | None, manager_id: uuid.UUID, group: list[tuple], token: str, workboard_url: str) -> None:
    manager = db.get(Person, manager_id)
    if actor is None or manager is None or not manager.active or manager.is_deleted or not REAL_SLACK_ID.match(manager.slack_user_id or ""):
        for dm_row, _, _ in group:
            dm_row.status, dm_row.last_error = "failed", "The recipient or the person who moved the tasks is no longer available."
        db.commit()
        return
    items, sendable = [], []
    for dm_row, notification, activity in group:
        task = db.get(Task, notification.task_id)
        team = db.get(Team, task.team_id) if task else None
        if task is None or team is None:
            dm_row.status, dm_row.last_error = "failed", "The task is no longer available."
            continue
        task_url = f"{workboard_url.rstrip('/')}/tasks/{task.id}?{urlencode({'tab': 'comments', 'n': str(notification.id)})}"
        items.append((task, team.name, activity.old_value, activity.new_value, activity.note, task_url, notification.id))
        sendable.append(dm_row)
    if not items:
        db.commit()
        return
    text, message_blocks = blocks.standup_digest_notification(actor, items)
    try:
        channel = client.open_dm(token, manager.slack_user_id)
        message_ts = client.post_message(token, channel, text, message_blocks)
    except client.SlackError as err:
        for dm_row in sendable:
            dm_row.attempts += 1
            dm_row.last_error = str(err)[:300]
            if dm_row.attempts >= MAX_ATTEMPTS:
                dm_row.status = "failed"
        db.commit()
        logger.warning("Slack did not take the standup digest for manager %s: %s", manager_id, err)
        return
    sent_at = datetime.now(timezone.utc)
    for dm_row in sendable:
        dm_row.status, dm_row.sent_at, dm_row.last_error = "sent", sent_at, None
        dm_row.dm_channel, dm_row.message_ts = channel, message_ts
    db.commit()
    home.publish(manager.slack_user_id)


def _send(db: Session, row: SlackNotificationDm, token: str, workboard_url: str) -> None:
    notification = db.get(Notification, row.notification_id)
    task = db.get(Task, notification.task_id) if notification else None
    activity = db.get(TaskActivity, notification.activity_id) if notification else None
    person = db.get(Person, notification.recipient_id) if notification else None
    team = db.get(Team, task.team_id) if task else None
    replier = db.get(Person, activity.actor_id) if activity and activity.actor_id else None
    if notification is None or task is None or activity is None or person is None or team is None or replier is None:
        row.status, row.last_error = "failed", "The notification, task or person is no longer available."
        db.commit()
        return
    if not person.active or person.is_deleted or not REAL_SLACK_ID.match(person.slack_user_id or ""):
        row.status, row.last_error = "failed", "The recipient is no longer active or has no Slack account."
        db.commit()
        return

    task_url = f"{workboard_url.rstrip('/')}/tasks/{task.id}?{urlencode({'tab': 'comments', 'n': str(notification.id)})}"
    if notification.kind == "reply":
        reply = activity.note or ("Media" if activity.attachments else "")
        text, message_blocks = blocks.reply_notification(
            task, replier, reply, task_url, str(notification.id),
        )
    else:
        text, message_blocks = blocks.status_notification(
            task, team.name, replier, activity.old_value, activity.new_value, activity.note, task_url,
        )
    try:
        channel = client.open_dm(token, person.slack_user_id)
        message_ts = client.post_message(token, channel, text, message_blocks)
    except client.SlackError as err:
        row.attempts += 1
        row.last_error = str(err)[:300]
        if row.attempts >= MAX_ATTEMPTS:
            row.status = "failed"
        db.commit()
        logger.warning("Slack did not take task update %s: %s", notification.id, err)
        return
    row.status, row.sent_at, row.last_error = "sent", datetime.now(timezone.utc), None
    row.dm_channel, row.message_ts = channel, message_ts
    db.commit()
    home.publish(person.slack_user_id)


def refresh_read_notification(notification_id: uuid.UUID, message_ref: tuple[str, str] | None = None) -> None:
    """Remove the read action from the already-sent Slack DM after Workboard marks the item read."""
    settings = get_settings()
    if not settings.slack_configured:
        return
    with SessionLocal() as db:
        row = db.scalar(select(SlackNotificationDm).where(SlackNotificationDm.notification_id == notification_id))
        notification = db.get(Notification, notification_id)
        if not row or not notification or not notification.read_at:
            return
        activity = db.get(TaskActivity, notification.activity_id)
        task = db.get(Task, notification.task_id)
        actor = db.get(Person, activity.actor_id) if activity and activity.actor_id else None
        recipient = db.get(Person, notification.recipient_id)
        if notification.kind != "reply" or not activity or not task or not actor:
            return
        task_url = f"{settings.workboard_url.rstrip('/')}/tasks/{task.id}?{urlencode({'tab': 'comments', 'n': str(notification.id)})}"
        text, message_blocks = blocks.reply_notification(
            task, actor, activity.note or ("Media" if activity.attachments else ""),
            task_url, str(notification.id), read=True,
        )
        channel, message_ts = row.dm_channel, row.message_ts
        recipient_slack_id = recipient.slack_user_id if recipient else None
    if (not channel or not message_ts) and message_ref:
        channel, message_ts = message_ref
    if not channel or not message_ts:
        if not recipient_slack_id or not REAL_SLACK_ID.match(recipient_slack_id):
            return
        try:
            channel = client.open_dm(settings.slack_bot_token, recipient_slack_id)
            message_ts = client.find_dm_message_with_action(
                settings.slack_bot_token, channel, blocks.NOTIFICATION_MARK_READ_ACTION, str(notification_id),
            )
        except client.SlackError:
            logger.exception("Finding read task notification %s in Slack failed", notification_id)
            return
        if not message_ts:
            return
    try:
        client.update_message(settings.slack_bot_token, channel, message_ts, text, message_blocks)
    except client.SlackError:
        logger.exception("Updating read task notification %s in Slack failed", notification_id)


def refresh_read_task_notifications(recipient_id: uuid.UUID, task_id: uuid.UUID) -> None:
    """Update every Slack reply DM that became read when the task's Comments tab was opened."""
    with SessionLocal() as db:
        rows = list(db.execute(
            select(Notification.id, SlackNotificationDm.dm_channel, SlackNotificationDm.message_ts)
            .join(SlackNotificationDm, SlackNotificationDm.notification_id == Notification.id)
            .where(
                Notification.recipient_id == recipient_id,
                Notification.task_id == task_id,
                Notification.read_at.is_not(None),
                SlackNotificationDm.status == "sent",
            )
        ))
        person = db.get(Person, recipient_id)
        slack_user_id = person.slack_user_id if person else None
    _refresh_rows(rows, slack_user_id)


def refresh_all_read_notifications(recipient_id: uuid.UUID) -> None:
    """Update all sent reply DMs after Workboard's Mark all as read action."""
    with SessionLocal() as db:
        rows = list(db.execute(
            select(Notification.id, SlackNotificationDm.dm_channel, SlackNotificationDm.message_ts)
            .join(SlackNotificationDm, SlackNotificationDm.notification_id == Notification.id)
            .where(
                Notification.recipient_id == recipient_id,
                Notification.read_at.is_not(None),
                SlackNotificationDm.status == "sent",
            )
        ))
        person = db.get(Person, recipient_id)
        slack_user_id = person.slack_user_id if person else None
    _refresh_rows(rows, slack_user_id)


def _refresh_rows(rows: list[tuple], slack_user_id: str | None) -> None:
    missing = [str(row[0]) for row in rows if not row[1] or not row[2]]
    refs: dict[str, tuple[str, str]] = {}
    if missing and slack_user_id and REAL_SLACK_ID.match(slack_user_id):
        settings = get_settings()
        try:
            channel = client.open_dm(settings.slack_bot_token, slack_user_id)
            timestamps = client.find_dm_messages_with_actions(
                settings.slack_bot_token, channel, blocks.NOTIFICATION_MARK_READ_ACTION, set(missing),
            )
            refs = {notification_id: (channel, ts) for notification_id, ts in timestamps.items()}
        except client.SlackError:
            logger.exception("Finding read task notifications in Slack failed")
    for notification_id, channel, message_ts in rows:
        ref = None if channel and message_ts else refs.get(str(notification_id))
        refresh_read_notification(notification_id, ref)
