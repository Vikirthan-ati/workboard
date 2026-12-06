"""Keep Slack attachment references on task comments; media bytes remain in Slack.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "task_activity_attachments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("slack_file_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("mimetype", sa.String(), nullable=False),
        sa.Column("permalink", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["activity_id"], ["task_activity.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("activity_id", "slack_file_id", name="uq_task_activity_attachment_file"),
    )
    op.create_index("ix_task_activity_attachments_activity_id", "task_activity_attachments", ["activity_id"])


def downgrade() -> None:
    op.drop_index("ix_task_activity_attachments_activity_id", table_name="task_activity_attachments")
    op.drop_table("task_activity_attachments")
