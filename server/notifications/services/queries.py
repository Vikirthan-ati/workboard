import uuid

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from models import ROLE_MANAGER, ROLE_NEXT_LEVEL, Notification, Person, Task, TaskActivity, Team, TeamLead
from notifications.schemas import NotificationItem

STATUS_LABELS = {"todo": "To Do", "in_progress": "In Progress", "blocked": "Blocked", "review": "Review", "done": "Done"}


def _team_scope(person_id: uuid.UUID):
    return or_(
        Team.manager_id == person_id,
        exists(select(TeamLead.person_id).where(
            TeamLead.person_id == person_id,
            TeamLead.team_id == Team.id,
            TeamLead.is_deleted.is_(False),
        )),
    )


def _summary(notification: Notification, activity: TaskActivity) -> str:
    if notification.kind == "reply":
        return activity.note or ("Media" if activity.attachments else "")
    old = STATUS_LABELS.get(activity.old_value or "", activity.old_value or "Unknown")
    new = STATUS_LABELS.get(activity.new_value or "", activity.new_value or "Unknown")
    transition = f"{old} → {new}"
    return f"{transition} · {activity.note}" if activity.note else transition


def list_unread(db: Session, recipient: Person) -> list[NotificationItem]:
    if not recipient.active or recipient.is_deleted or recipient.role not in (ROLE_MANAGER, ROLE_NEXT_LEVEL):
        return []
    rows = db.execute(
        select(Notification, Task, TaskActivity, Person, Team)
        .join(Task, Task.id == Notification.task_id)
        .join(TaskActivity, TaskActivity.id == Notification.activity_id)
        .join(Person, Person.id == TaskActivity.actor_id, isouter=True)
        .join(Team, Team.id == Task.team_id)
        .where(
            Notification.recipient_id == recipient.id,
            Notification.read_at.is_(None),
            Task.is_deleted.is_(False),
            Team.is_deleted.is_(False),
            _team_scope(recipient.id),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
    ).all()
    return [
        NotificationItem(
            id=notification.id,
            kind=notification.kind,
            task_id=task.id,
            task_number=task.number,
            title=task.title,
            actor_name=actor.name if actor else "A teammate",
            summary=_summary(notification, activity),
            team=team.name,
            created_at=notification.created_at,
        )
        for notification, task, activity, actor, team in rows
    ]


def unread_count(db: Session, recipient: Person) -> int:
    if not recipient.active or recipient.is_deleted or recipient.role not in (ROLE_MANAGER, ROLE_NEXT_LEVEL):
        return 0
    return db.scalar(
        select(func.count(Notification.id))
        .join(Task, Task.id == Notification.task_id)
        .join(Team, Team.id == Task.team_id)
        .where(
            Notification.recipient_id == recipient.id,
            Notification.read_at.is_(None),
            Task.is_deleted.is_(False),
            Team.is_deleted.is_(False),
            _team_scope(recipient.id),
        )
    ) or 0


def task_has_unread(db: Session, recipient_id: uuid.UUID, task_id: uuid.UUID) -> bool:
    return db.scalar(
        select(Notification.id)
        .join(Task, Task.id == Notification.task_id)
        .join(Team, Team.id == Task.team_id)
        .join(Person, Person.id == Notification.recipient_id)
        .where(
            Notification.recipient_id == recipient_id,
            Notification.task_id == task_id,
            Notification.read_at.is_(None),
            Task.is_deleted.is_(False),
            Team.is_deleted.is_(False),
            Person.active.is_(True),
            Person.is_deleted.is_(False),
            Person.role.in_((ROLE_MANAGER, ROLE_NEXT_LEVEL)),
            _team_scope(recipient_id),
        )
        .limit(1)
    ) is not None
