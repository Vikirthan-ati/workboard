import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, func, text, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.config import Base
from identity.slug import slugify_team_name
from models.soft_delete import SoftDelete, deleted_in_step


class Team(SoftDelete, Base):
    __tablename__ = "teams"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(String)
    slug: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=lambda context: slugify_team_name(context.get_current_parameters()["name"]),
    )
    # NULL until a manager is assigned; unique among live teams, so a person runs at most one team.
    manager_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("people.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    # The team's standup channel: the standup app's channels.slack_channel_id. NULL = no suggestions for this team yet.
    standup_channel_id: Mapped[str | None] = mapped_column(String)
    # When the whole team's standups were last read, whether or not anything was found (a manual or scheduled sync of
    # everyone). NULL = never. The Suggestions page uses it to say "Standup not found" only after a real look.
    standup_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    manager = relationship("Person", foreign_keys=[manager_id], lazy="joined")

    # Unique rules ignore deleted teams, so a deleted team's name and manager can be used again.
    __table_args__ = (
        Index("uq_teams_name_lower", func.lower(name), unique=True, postgresql_where=text("NOT is_deleted")),
        Index("uq_teams_slug", "slug", unique=True, postgresql_where=text("NOT is_deleted")),
        Index("uq_teams_manager_id", "manager_id", unique=True, postgresql_where=text("NOT is_deleted")),
        deleted_in_step("teams"),
    )
