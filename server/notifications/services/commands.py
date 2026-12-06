import uuid
from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from core.exceptions import AppError
from core.config import get_settings
from models import ROLE_MANAGER, ROLE_NEXT_LEVEL, Notification, Person, SlackNotificationDm, Task, TaskActivity, Team, TeamLead
from security import authorization
from slack.messages import REAL_SLACK_ID


def notify_reply(db: Session, task: Task, activity: TaskActivity) -> int:
    """Add unread reply rows for each eligible person who manages this task's team."""
    return notify_activity(db, task, activity, "reply")


def notify_status(db: Session, task: Task, activity: TaskActivity) -> int:
    """Add unread status-change rows for each eligible person who manages this task's team."""
    return notify_activity(db, task, activity, "status")


def notify_activity(db: Session, task: Task, activity: TaskActivity, kind: str) -> int:
    """Add one unread row per eligible manager for a reply or status change.

    Called in the activity transaction. The actor is never a recipient.
    """
    if kind not in ("reply", "status"):
        raise ValueError(f"Unsupported notification kind: {kind}")
    team = db.get(Team, task.team_id)
    if team is None or team.is_deleted:
        return 0

    candidate_ids = {person_id for person_id in (task.creator_id, team.manager_id) if person_id is not None}
    candidate_ids.update(
        row[0] for row in db.query(TeamLead.person_id)
        .filter(TeamLead.team_id == team.id, TeamLead.is_deleted.is_(False))
        .all()
    )
    if not candidate_ids:
        return 0

    people = db.query(Person).filter(Person.id.in_(candidate_ids)).all()
    recipients = [
        person for person in people
        if person.id != activity.actor_id
        and person.active
        and not person.is_deleted
        and person.role in (ROLE_MANAGER, ROLE_NEXT_LEVEL)
        and authorization.can_manage_team(person, team)
    ]
    for person in recipients:
        notification = Notification(
            id=uuid.uuid4(), recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind=kind
        )
        db.add(notification)
        if get_settings().slack_configured and REAL_SLACK_ID.match(person.slack_user_id or ""):
            db.add(SlackNotificationDm(notification_id=notification.id))
    return len(recipients)


def mark_read(db: Session, recipient: Person, notification_id: uuid.UUID) -> None:
    row = db.query(Notification.id).filter(
        Notification.id == notification_id,
        Notification.recipient_id == recipient.id,
    ).first()
    if row is None:
        raise AppError("notification_not_found", "That notification does not exist.", 404)
    db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.recipient_id == recipient.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(timezone.utc))
    )
    db.commit()


def mark_all_read(db: Session, recipient: Person) -> int:
    result = db.execute(
        update(Notification)
        .where(Notification.recipient_id == recipient.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(timezone.utc))
    )
    db.commit()
    return result.rowcount or 0


def mark_task_comments_seen(db: Session, recipient: Person, task_id: uuid.UUID) -> int:
    result = db.execute(
        update(Notification)
        .where(
            Notification.recipient_id == recipient.id,
            Notification.task_id == task_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
    )
    db.commit()
    return result.rowcount or 0
