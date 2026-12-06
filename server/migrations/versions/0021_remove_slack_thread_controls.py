"""Remove the obsolete task-thread status control reference.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-06
"""
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("slack_dms", "controls_ts")


def downgrade() -> None:
    import sqlalchemy as sa
    op.add_column("slack_dms", sa.Column("controls_ts", sa.String(), nullable=True))
