import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Response, status
from sqlalchemy.orm import Session

from database.config import get_db
from models import Person
from notifications import schemas
from notifications.services import commands, queries
from security.authentication import get_current_person
from slack.services import home, notification_dm

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[schemas.NotificationItem])
def list_unread(db: Session = Depends(get_db), actor: Person = Depends(get_current_person)):
    """List only this manager's unread task replies and status changes, newest first."""
    return queries.list_unread(db, actor)


@router.get("/unread-count", response_model=schemas.UnreadCount)
def unread_count(db: Session = Depends(get_db), actor: Person = Depends(get_current_person)):
    return schemas.UnreadCount(count=queries.unread_count(db, actor))


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(
    notification_id: uuid.UUID,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    commands.mark_read(db, actor, notification_id)
    background.add_task(notification_dm.refresh_read_notification, notification_id)
    if actor.slack_user_id:
        background.add_task(home.publish, actor.slack_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_read(background: BackgroundTasks, db: Session = Depends(get_db), actor: Person = Depends(get_current_person)):
    commands.mark_all_read(db, actor)
    background.add_task(notification_dm.refresh_all_read_notifications, actor.id)
    if actor.slack_user_id:
        background.add_task(home.publish, actor.slack_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
