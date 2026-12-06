"""Remember the status control message in each task DM thread.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("slack_dms", sa.Column("controls_ts", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("slack_dms", "controls_ts")
