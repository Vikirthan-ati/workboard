"""The standup form's write: what a person changed when they pressed Submit."""
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from core.exceptions import AppError
from database.config import get_db
from integrations.slack_standup import schemas
from integrations.slack_standup.services import commands, queries
from models import Task
from slack.services import dm, home, notification_dm

router = APIRouter()


@router.post("/moves", response_model=schemas.MovesResponse)
def move_tasks(body: schemas.StandupMoves, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Apply what one person did to their tasks in one standup Submit: the status changes, and the tasks they ticked "No
    updates" on. Each is its own task command, so one refused does not stop the others; the reply says what happened to
    each, in the order sent.

    Who: the standup bot (X-Service-Token), acting for the person with `slack_user_id`, who must be the task's assignee.
    Body: {slack_user_id, moves: [{task_id, to, note?}], no_updates: [task_id]}; at least one of the two lists. The move
    rules are the assignee's own: only up to Review, and a `note` (the reason) is required for Blocked and for going back
    to To Do. The timeline entry is marked "standup" and reads "moved it from X to Y by standup submit". Each "No updates"
    task gets a comment from its assignee, "No updates yet - from standup submit" (`no_update_results`), which changes
    nothing else about the task.
    After the replies are sent: each moved task's DM card is redrawn and gets "Task moved X → Y by standup submit" in its
    thread, the person's Home tab is redrawn, and each manager who follows the task gets ONE digest DM for the whole Submit.
    Errors: 401 `invalid_service_token`, 503 `integration_not_configured`, 404 `person_not_found`; per move (in the
    results, not an HTTP error): `reason_required`, `invalid_transition`, `forbidden`, `task_not_found`.
    """
    person = queries.find_person(db, body.slack_user_id)
    if person is None:
        raise AppError("person_not_found", "No active person has that Slack id.", 404)
    person_id = person.id
    results: list[schemas.MoveResult] = []
    moved: list[tuple[uuid.UUID, str | None, str, str | None]] = []
    for move in body.moves:
        task = db.get(Task, move.task_id)
        old_status = task.status if task else None
        try:
            commands.move_task(db, person, move.task_id, move.to, move.note)
        except AppError as err:
            db.rollback()
            results.append(schemas.MoveResult(task_id=move.task_id, ok=False, code=err.code, message=err.message))
            continue
        results.append(schemas.MoveResult(task_id=move.task_id, ok=True, status=move.to))
        moved.append((move.task_id, old_status, move.to, move.note))
    no_update_results: list[schemas.MoveResult] = []
    for task_id in body.no_updates:
        try:
            commands.note_no_update(db, person, task_id)
        except AppError as err:
            db.rollback()
            no_update_results.append(schemas.MoveResult(task_id=task_id, ok=False, code=err.code, message=err.message))
            continue
        no_update_results.append(schemas.MoveResult(task_id=task_id, ok=True))
    for task_id, old_status, to, note in moved:
        background.add_task(dm.refresh_card, task_id)
        background.add_task(dm.post_standup_move, task_id, old_status, to, note)
    if moved:
        background.add_task(notification_dm.send_standup_digest, person_id)
        background.add_task(home.publish, body.slack_user_id)
    return schemas.MovesResponse(results=results, no_update_results=no_update_results)
