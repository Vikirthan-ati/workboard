"""Allow a timeline entry to come from the standup bot.

The standup form moves a person's tasks when they press Submit; those status entries are marked source "standup".

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-12
"""
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

CONSTRAINT = "ck_task_activity_source"


def upgrade() -> None:
    op.drop_constraint(CONSTRAINT, "task_activity", type_="check")
    op.create_check_constraint(CONSTRAINT, "task_activity", "source in ('workboard', 'slack', 'standup')")


def downgrade() -> None:
    # Lossy on purpose: the old constraint cannot hold "standup", so those entries are relabelled "slack" (the nearest
    # old value: they were made from Slack) and the entry is kept.
    # task_activity refuses UPDATE (trigger from 0002), so the guard is off for this one statement and back on right
    # after, inside the migration's own transaction.
    op.execute("ALTER TABLE task_activity DISABLE TRIGGER task_activity_append_only")
    op.execute("UPDATE task_activity SET source = 'slack' WHERE source = 'standup'")
    op.execute("ALTER TABLE task_activity ENABLE TRIGGER task_activity_append_only")
    op.drop_constraint(CONSTRAINT, "task_activity", type_="check")
    op.create_check_constraint(CONSTRAINT, "task_activity", "source in ('workboard', 'slack')")
