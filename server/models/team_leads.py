import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from database.config import Base
from models.soft_delete import SoftDelete, deleted_in_step


class TeamLead(SoftDelete, Base):
    """A team a next-level manager leads. A team can have several leads; a lead can lead many teams. The service checks
    that `person_id` really holds the next_level role. Re-adding a lead whose row was soft deleted clears the flag."""

    __tablename__ = "team_leads"

    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), primary_key=True)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_team_leads_team_id", "team_id"), deleted_in_step("team_leads"))
