"""The standup form's read: a person's pending tasks."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database.config import get_db
from integrations.slack_standup import schemas
from integrations.slack_standup.services import queries
from integrations.slack_standup.states import MAX_SLACK_ID_LENGTH

router = APIRouter()


@router.get("/tasks", response_model=schemas.PendingTasksResponse)
def pending_tasks(
    slack_user_id: str = Query(min_length=1, max_length=MAX_SLACK_ID_LENGTH),
    db: Session = Depends(get_db),
):
    """The open tasks of the person with this Slack id that the standup form shows, in four sections: blockers, overdue,
    due in 2 days, and the previous week's (see `states.py`), newest update first inside each.

    Who: the standup bot (X-Service-Token).
    Each task lists the moves its assignee may make from where it is now (`moves`, with `needs_reason`).
    An unknown, inactive or removed person gets `{"tasks": []}`, not an error.
    Errors: 401 `invalid_service_token`, 503 `integration_not_configured`, 422 for a missing or empty `slack_user_id`.
    """
    return schemas.PendingTasksResponse(tasks=queries.list_pending(db, slack_user_id))
