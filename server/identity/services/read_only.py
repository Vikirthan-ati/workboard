"""Administrator control for next-level manager write access."""
import uuid

from sqlalchemy.orm import Session

from core.exceptions import AppError
from identity import states
from identity.services import audit
from identity.services.lookup import get_person
from models import ROLE_NEXT_LEVEL, Person
from security.authorization import require_admin


def set_read_only(db: Session, actor: Person, person_id: uuid.UUID, read_only: bool, reason: str | None) -> None:
    require_admin(actor)
    person = get_person(db, person_id, lock=True)
    if person.role != ROLE_NEXT_LEVEL or person.is_admin:
        raise AppError("not_next_level", "This setting is only available for a non-admin next-level manager.", 409)
    if person.read_only == read_only:
        raise AppError("read_only_unchanged", "That read-only setting is already in place.", 409)
    person.read_only = read_only
    audit.record(db, actor, states.PERSON_READ_ONLY, person_id=person.id,
                 reason=audit.clean_reason(reason, required=False), details={"read_only": read_only})
    db.commit()
