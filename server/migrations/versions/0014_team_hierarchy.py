"""team hierarchy: next-level managers, team_leads, soft delete, who decided a suggestion

No existing data moves. `people.role` gains `next_level` (sits on no team); `team_leads` says which teams such a person
leads. Teams, tasks, team_leads and task_suggestions get `is_deleted` / `deleted_at` (a flag, not an erase), so the unique
rules on team name and team manager now ignore deleted rows. task_suggestions gets `updated_at` and `decided_by_id`.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
SOFT_DELETE_TABLES = ("teams", "tasks", "task_suggestions")


def _soft_delete_columns() -> list[sa.Column]:
    return [
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _deleted_in_step(table: str) -> None:
    op.create_check_constraint(f"ck_{table}_deleted_in_step", table, "is_deleted = (deleted_at IS NOT NULL)")


def upgrade() -> None:
    op.drop_constraint("ck_people_role", "people", type_="check")
    op.create_check_constraint("ck_people_role", "people", "role in ('member', 'manager', 'next_level')")
    op.create_check_constraint("ck_people_next_level_no_team", "people", "role <> 'next_level' OR team_id IS NULL")

    op.create_table(
        "team_leads",
        sa.Column("person_id", sa.Uuid(), sa.ForeignKey("people.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("team_id", sa.Uuid(), sa.ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        *_soft_delete_columns(),
    )
    op.create_index("ix_team_leads_team_id", "team_leads", ["team_id"])
    _deleted_in_step("team_leads")

    op.add_column("task_suggestions", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW))
    op.add_column(
        "task_suggestions", sa.Column("decided_by_id", sa.Uuid(), sa.ForeignKey("people.id", ondelete="SET NULL"), nullable=True)
    )
    for table in SOFT_DELETE_TABLES:
        for column in _soft_delete_columns():
            op.add_column(table, column)
        _deleted_in_step(table)

    # Unique rules that ignore deleted teams.
    op.drop_index("uq_teams_name_lower", table_name="teams")
    op.create_index(
        "uq_teams_name_lower", "teams", [sa.text("lower(name)")], unique=True, postgresql_where=sa.text("NOT is_deleted")
    )
    op.drop_constraint("teams_manager_id_key", "teams", type_="unique")
    op.create_index("uq_teams_manager_id", "teams", ["manager_id"], unique=True, postgresql_where=sa.text("NOT is_deleted"))


def downgrade() -> None:
    # Soft-deleted rows are the history this schema no longer keeps; they would break the restored unique rules.
    for table in ("task_suggestions", "tasks", "teams"):
        op.execute(f"DELETE FROM {table} WHERE is_deleted")

    op.drop_index("uq_teams_manager_id", table_name="teams")
    op.create_unique_constraint("teams_manager_id_key", "teams", ["manager_id"])
    op.drop_index("uq_teams_name_lower", table_name="teams")
    op.create_index("uq_teams_name_lower", "teams", [sa.text("lower(name)")], unique=True)

    for table in SOFT_DELETE_TABLES:
        op.drop_constraint(f"ck_{table}_deleted_in_step", table, type_="check")
        op.drop_column(table, "deleted_at")
        op.drop_column(table, "is_deleted")
    op.drop_column("task_suggestions", "decided_by_id")
    op.drop_column("task_suggestions", "updated_at")

    op.drop_table("team_leads")

    # A next_level person would break the restored check, so they become members.
    op.drop_constraint("ck_people_next_level_no_team", "people", type_="check")
    op.execute("UPDATE people SET role = 'member' WHERE role = 'next_level'")
    op.drop_constraint("ck_people_role", "people", type_="check")
    op.create_check_constraint("ck_people_role", "people", "role in ('member', 'manager')")
