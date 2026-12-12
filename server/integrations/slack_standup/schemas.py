"""Request and response shapes of the Slack standup bot integration (see the README next to this file).

Errors come back as {"detail": {"code", "message"}}, like everywhere else.
"""
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from integrations.slack_standup.states import MAX_MOVES_PER_SUBMIT, MAX_NO_UPDATES_PER_SUBMIT, MAX_SLACK_ID_LENGTH
from tasks.schemas import Priority, Status
from tasks.states import MAX_NOTE_LENGTH

Section = Literal["blockers", "overdue", "due_soon", "previous_week"]


class AllowedMove(BaseModel):
    """A status this person may move the task to from where it is now. `needs_reason`: a reason must come with it."""

    to: Status
    needs_reason: bool


class PendingTask(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    priority: Priority
    status: Status
    due_at: date | None
    updated_at: datetime
    section: Section
    days_overdue: int | None  # 1 or more in the overdue section (and for an overdue blocker), else null
    days_until_due: int | None  # 0 (today) up to DUE_SOON_DAYS in the due_soon section, else null
    moves: list[AllowedMove]


class PendingTasksResponse(BaseModel):
    """Every open task of the person that fits a section, in section order (blockers, overdue, due_soon,
    previous_week), newest update first inside each. Empty when they have none or are unknown here."""

    tasks: list[PendingTask]


class StandupMove(BaseModel):
    task_id: uuid.UUID
    to: Status
    note: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)


class StandupMoves(BaseModel):
    """Everything one person did to their tasks in one standup Submit: the status changes (`moves`) and the tasks they
    ticked "No updates" on (`no_updates`, task ids). Each is applied on its own: one refused does not stop the others
    (see MoveResult). A Submit with neither is not sent, so at least one must be there."""

    slack_user_id: str = Field(min_length=1, max_length=MAX_SLACK_ID_LENGTH)
    moves: list[StandupMove] = Field(default_factory=list, max_length=MAX_MOVES_PER_SUBMIT)
    no_updates: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_NO_UPDATES_PER_SUBMIT)

    @model_validator(mode="after")
    def _something_to_do(self):
        if not self.moves and not self.no_updates:
            raise ValueError("Send at least one move or one no-update task.")
        return self


class MoveResult(BaseModel):
    """What happened to one move. `ok`: the task is now `status`. Otherwise `code` and `message` say why, using the
    usual codes: reason_required, invalid_transition, forbidden, task_not_found."""

    task_id: uuid.UUID
    ok: bool
    status: Status | None = None
    code: str | None = None
    message: str | None = None


class MovesResponse(BaseModel):
    results: list[MoveResult]  # one per move, in the order sent
    # one per `no_updates` task, in the order sent: `ok` means the "No updates yet" comment is on the task (`status` is
    # null); otherwise `code`: forbidden, task_done or task_not_found
    no_update_results: list[MoveResult] = Field(default_factory=list)
