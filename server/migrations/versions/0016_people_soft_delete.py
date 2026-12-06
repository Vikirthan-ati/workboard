"""Allow people to be removed without erasing historical references.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("people", sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("people", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_people_deleted_in_step", "people", "is_deleted = (deleted_at IS NOT NULL)")


def downgrade() -> None:
    op.drop_constraint("ck_people_deleted_in_step", "people", type_="check")
    op.drop_column("people", "deleted_at")
    op.drop_column("people", "is_deleted")
