"""Which teams a next-level manager leads (the team_leads table).

set_leads is a command: it replaces the person's set of led teams in one transaction, commits once, and returns nothing.
A lead row is never erased: ending one flags it deleted, and leading the team again clears the flag on the same row.
"""
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.exceptions import AppError
from identity import states
from identity.services import audit
from identity.services.lookup import get_person
from models import ROLE_NEXT_LEVEL, Person, Team, TeamLead
from security.authorization import require_admin


def set_leads(db: Session, actor: Person, person_id: uuid.UUID, team_ids: list[uuid.UUID], reason: str | None) -> None:
    require_admin(actor)
    reason_text = audit.clean_reason(reason, required=False)
    person = get_person(db, person_id, lock=True)
    if person.role != ROLE_NEXT_LEVEL:
        raise AppError("not_next_level", "Only a next-level manager leads teams.", 409)
    wanted = set(team_ids)
    if not wanted:
        raise AppError("lead_required", "A next-level manager must lead at least one team.", 422)
    found = set(db.scalars(select(Team.id).where(Team.id.in_(wanted))))
    if found != wanted:
        raise AppError("team_not_found", "One of those teams does not exist.", 404)

    # Include deleted rows: re-adding a previously ended lead restores the same row (no duplicate PK).
    rows = {lead.team_id: lead for lead in db.scalars(select(TeamLead).where(TeamLead.person_id == person.id).execution_options(include_deleted=True))}
    changed = False
    for team_id in sorted(wanted, key=str):
        lead = rows.get(team_id)
        if lead is None:
            db.add(TeamLead(person_id=person.id, team_id=team_id))
        elif lead.is_deleted:
            lead.is_deleted, lead.deleted_at = False, None
        else:
            continue
        audit.record(db, actor, states.TEAM_LEAD_ADD, team_id=team_id, person_id=person.id, reason=reason_text)
        changed = True
    for team_id, lead in rows.items():
        if team_id not in wanted and not lead.is_deleted:
            end_lead(db, actor, lead, reason_text)
            changed = True
    if not changed:
        raise AppError("leads_unchanged", "That person already leads exactly those teams.", 409)
    db.commit()


def end_lead(db: Session, actor: Person, lead: TeamLead, reason: str | None = None) -> None:
    """Flag one lead row deleted and audit it; the caller commits."""
    lead.is_deleted, lead.deleted_at = True, func.now()
    audit.record(db, actor, states.TEAM_LEAD_REMOVE, team_id=lead.team_id, person_id=lead.person_id, reason=reason)
