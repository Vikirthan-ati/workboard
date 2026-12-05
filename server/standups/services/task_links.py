"""Keep approved standup suggestions attached to the current owner of their task."""
import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session

from models import TaskSuggestion


def reassign_approved_suggestion(db: Session, task_id: uuid.UUID, person_id: uuid.UUID) -> None:
    """When a task changes hands, show its approved suggestion under the new assignee on the same team."""
    db.execute(
        update(TaskSuggestion)
        .where(TaskSuggestion.task_id == task_id, TaskSuggestion.state == "approved")
        .values(person_id=person_id)
    )
