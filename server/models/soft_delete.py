from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, event, false
from sqlalchemy.orm import Mapped, Session, mapped_column, with_loader_criteria


class SoftDelete:
    """A row is hidden, not erased: `is_deleted` is the flag every query filters on, `deleted_at` says when."""

    is_deleted: Mapped[bool] = mapped_column(default=False, server_default=false())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@event.listens_for(Session, "do_orm_execute")
def _hide_deleted(state) -> None:
    """The one place deleted rows are filtered out: every SELECT of a soft-deletable model (Team, Task, TeamLead,
    TaskSuggestion), including joins and relationship loads, gets `is_deleted = false`. A query that must see them
    (restore, the audit log's team names) says so with `.execution_options(include_deleted=True)`."""
    if state.is_select and not state.execution_options.get("include_deleted", False):
        state.statement = state.statement.options(
            with_loader_criteria(SoftDelete, lambda cls: cls.is_deleted.is_(False), include_aliases=True)
        )


def mark_deleted(row: SoftDelete, at: datetime | None = None) -> datetime:
    """Hide a row. Pass the same `at` for everything one action hides (a team and its tasks), so a restore can tell them
    apart from rows that were deleted earlier on their own. Returns the stamp used."""
    at = at or datetime.now(timezone.utc)
    row.is_deleted, row.deleted_at = True, at
    return at


def mark_restored(row: SoftDelete) -> None:
    row.is_deleted, row.deleted_at = False, None


def deleted_in_step(table: str) -> CheckConstraint:
    """The flag and the timestamp cannot disagree."""
    return CheckConstraint("is_deleted = (deleted_at IS NOT NULL)", name=f"ck_{table}_deleted_in_step")
