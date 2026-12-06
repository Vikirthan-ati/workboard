"""Soft-remove a next-level manager while retaining their task and audit history."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.exceptions import AppError
from identity import states
from identity.services import audit
from identity.services.admin_access import _lock_active_admins, _require_another_admin
from identity.services.leads import end_lead
from identity.services.lookup import get_person
from models import ROLE_NEXT_LEVEL, Person, TeamLead
from security.authorization import require_admin


def remove_next_level_manager(db: Session, actor: Person, person_id: uuid.UUID, reason: str | None) -> None:
    """Remove a next-level manager from active use without demoting or erasing their person record."""
    require_admin(actor)
    reason_text = audit.clean_reason(reason, required=True)

    # Lock admins before the target, matching set_admin's ordering and protecting the last-admin rule.
    active_admins = _lock_active_admins(db)
    person = get_person(db, person_id, lock=True)
    if person.role != ROLE_NEXT_LEVEL:
        raise AppError("not_next_level", "Only a next-level manager can be removed here.", 409)
    if person.is_deleted:
        raise AppError("person_removed", "That person has already been removed.", 409)
    if person.is_admin:
        _require_another_admin(active_admins, person)

    leads = list(db.scalars(
        select(TeamLead).where(TeamLead.person_id == person.id, TeamLead.is_deleted.is_(False))
    ))
    for lead in leads:
        end_lead(db, actor, lead, reason_text)

    person.active = False
    person.is_deleted = True
    person.deleted_at = func.now()
    person.session_version += 1
    audit.record(db, actor, states.PERSON_REMOVE, person_id=person.id, reason=reason_text)
    db.commit()
