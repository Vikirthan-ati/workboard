"""Give every team the same canonical slug used by the client.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-05
"""
import sqlalchemy as sa
from alembic import op

from identity.slug import slugify_team_name

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("teams", sa.Column("slug", sa.String(), nullable=True))
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, name, is_deleted FROM teams ORDER BY name, id")).all()
    slugs: dict[str, list[str]] = {}
    for row in rows:
        slug = slugify_team_name(row.name)
        if not slug:
            raise RuntimeError(f"Team {row.name!r} has no usable slug; rename it before upgrading.")
        bind.execute(sa.text("UPDATE teams SET slug = :slug WHERE id = :id"), {"slug": slug, "id": row.id})
        if not row.is_deleted:
            slugs.setdefault(slug, []).append(row.name)

    conflicts = {slug: names for slug, names in slugs.items() if len(names) > 1}
    if conflicts:
        details = "; ".join(f"{slug}: {', '.join(names)}" for slug, names in sorted(conflicts.items()))
        raise RuntimeError(f"Live teams share a slug; rename them before upgrading: {details}")

    op.alter_column("teams", "slug", nullable=False)
    op.create_index(
        "uq_teams_slug", "teams", ["slug"], unique=True, postgresql_where=sa.text("NOT is_deleted")
    )


def downgrade() -> None:
    op.drop_index("uq_teams_slug", table_name="teams")
    op.drop_column("teams", "slug")
