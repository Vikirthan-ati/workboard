"""Changing a person's role along the ladder (security.authorization.ROLE_STEPS).

change_role is a command: it checks, changes everything in one transaction, commits once, and returns nothing.
Side effects: a manager who steps down is replaced from the team's members; making someone manager demotes the current
manager to member; leaving the next-level role ends the person's team_leads rows; the last admin cannot step down.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.exceptions import AppError
from identity import states
from identity.services import audit
from identity.services.admin_access import _lock_active_admins, _require_another_admin
from identity.services.leads import end_lead
from identity.services.lookup import get_person, get_team
from models import ROLE_MANAGER, ROLE_MEMBER, ROLE_NEXT_LEVEL, Person, Team, TeamLead
from security.authorization import ROLE_ADMIN, effective_role, require_role_change
from standups.services.suggestions import move_person_suggestions


def change_role(
    db: Session, actor: Person, person_id: uuid.UUID, to: str, reason: str | None,
    team_id: uuid.UUID | None = None, replacement_id: uuid.UUID | None = None,
    team_ids: list[uuid.UUID] | None = None,
) -> None:
    reason_text = audit.clean_reason(reason, required=False)
    # An admin stepping down locks every active admin first, in id order, as set_admin does, so two admins cannot deadlock.
    leaving_admin = effective_role(get_person(db, person_id)) == ROLE_ADMIN
    admins = _lock_active_admins(db) if leaving_admin else []
    person = get_person(db, person_id, lock=True)
    now = effective_role(person)
    old_team_id = person.team_id
    # New Slack-directory onboarding can assign a next-level manager when the
    # admin supplies the explicit team selection used by the Add User flow.
    require_role_change(actor, person, to, onboarding_next_level=team_ids is not None)
    if not person.active and to != ROLE_MEMBER:
        raise AppError("person_inactive", "An inactive person cannot take that role.", 409)

    team_in_play: Team | None = None
    replacement: Person | None = None
    if now == ROLE_MANAGER:
        team_in_play = get_team(db, person.team_id, lock=True)
        replacement = _pick_replacement(db, team_in_play, person, replacement_id)
        _step_down_manager(db, team_in_play, person, to, replacement)
        if to == ROLE_NEXT_LEVEL:
            _start_leading(db, actor, person, team_in_play, reason_text)
            for lead_team in _selected_lead_teams(db, team_id, team_ids):
                if lead_team.id != team_in_play.id:
                    _start_leading(db, actor, person, lead_team, reason_text)
    elif to == ROLE_MANAGER:
        team_in_play = get_team(db, person.team_id, lock=True) if now == ROLE_MEMBER else _take_a_team(db, team_id)
        if now not in (ROLE_MEMBER, ROLE_MANAGER) and replacement_id is not None and team_in_play.manager_id != replacement_id:
            raise AppError(
                "manager_replacement_confirmation_required",
                "Confirm the current manager replacement before assigning this person as manager.",
                409,
            )
        _become_manager(db, team_in_play, person)
    elif to == ROLE_MEMBER:  # from no role yet
        team_in_play = _take_a_team(db, team_id)
        person.team_id = team_in_play.id
    elif to == ROLE_ADMIN:  # from next-level: an admin leads every team, so no lead rows are kept
        person.role, person.is_admin = ROLE_MEMBER, True
    elif to == ROLE_NEXT_LEVEL:  # from admin or a person not assigned to a team role yet
        if now == ROLE_ADMIN:
            _require_another_admin(admins, person)
        lead_teams = _selected_lead_teams(db, team_id, team_ids)
        if not lead_teams:
            raise AppError("team_required", "Choose at least one team for the next-level manager to lead.", 422)
        team_in_play = lead_teams[0]
        person.role, person.is_admin = ROLE_NEXT_LEVEL, False
        person.team_id = None
        for lead_team in lead_teams:
            _start_leading(db, actor, person, lead_team, reason_text)

    if now == ROLE_NEXT_LEVEL:
        _end_leads(db, actor, person)
    if person.team_id != old_team_id:
        move_person_suggestions(db, person.id, person.team_id)
    audit.record(
        db, actor, states.PERSON_ROLE, team_id=team_in_play.id if team_in_play else None, person_id=person.id,
        reason=reason_text,
        details={"from": now, "to": to, "replacement_id": str(replacement.id) if replacement else None},
    )
    db.commit()


def _take_a_team(db: Session, team_id: uuid.UUID | None) -> Team:
    """A person on no team joins one, so the caller must have chosen it. Only an admin gets this far."""
    if team_id is None:
        raise AppError("team_required", "Choose the team they join.", 422)
    return get_team(db, team_id, lock=True)


def _selected_lead_teams(
    db: Session, team_id: uuid.UUID | None, team_ids: list[uuid.UUID] | None,
) -> list[Team]:
    """Resolve a next-level manager's selected teams in request order, accepting the legacy single-team field too."""
    ids = list(dict.fromkeys(team_ids or ([team_id] if team_id else [])))
    return [get_team(db, item, lock=True) for item in ids]


# A person and a team point at each other (people.team_id, teams.manager_id), so a flush that writes both in one go
# is a circular dependency to SQLAlchemy. The helpers below flush the person's change before touching the team.

def _become_manager(db: Session, team: Team, person: Person) -> None:
    """The current manager (if any) becomes a member first and is flushed: one manager-role person per team."""
    if team.manager_id is not None and team.manager_id != person.id:
        get_person(db, team.manager_id, lock=True).role = ROLE_MEMBER
        db.flush()
    person.team_id, person.role = team.id, ROLE_MANAGER  # together: a next-level role may not sit on a team
    db.flush()
    team.manager_id = person.id


def _pick_replacement(db: Session, team: Team, leaving: Person, replacement_id: uuid.UUID | None) -> Person | None:
    """Who runs the team after the manager steps down: an active member of it. With nobody to pick, the post is left empty."""
    others = select(Person.id).where(
        Person.team_id == team.id, Person.role == ROLE_MEMBER, Person.active.is_(True), Person.id != leaving.id
    )
    if replacement_id is None:
        if db.scalar(others.limit(1)) is not None:
            raise AppError("replacement_required", "Choose which member manages the team next.", 422)
        return None
    if db.scalar(others.where(Person.id == replacement_id)) is None:
        raise AppError("replacement_invalid", "The replacement must be an active member of this team.", 409)
    return get_person(db, replacement_id, lock=True)


def _step_down_manager(db: Session, team: Team, person: Person, to: str, replacement: Person | None) -> None:
    """The old manager becomes a member, or leaves the team to be a next-level manager; the replacement takes the post."""
    person.role = to
    if to == ROLE_NEXT_LEVEL:
        person.team_id = None
    db.flush()  # frees the manager slot before the replacement takes it
    if replacement is None:
        team.manager_id = None
        return
    replacement.role = ROLE_MANAGER
    db.flush()
    team.manager_id = replacement.id


def _start_leading(db: Session, actor: Person, person: Person, team: Team, reason: str | None) -> None:
    """A manager promoted to next-level starts by leading the team they just managed."""
    lead = db.scalar(
        select(TeamLead).where(TeamLead.person_id == person.id, TeamLead.team_id == team.id)
        .execution_options(include_deleted=True).with_for_update()
    )
    if lead is None:
        db.add(TeamLead(person_id=person.id, team_id=team.id))
    elif lead.is_deleted:
        lead.is_deleted, lead.deleted_at = False, None
    else:
        return
    audit.record(db, actor, states.TEAM_LEAD_ADD, team_id=team.id, person_id=person.id, reason=reason)


def _end_leads(db: Session, actor: Person, person: Person) -> None:
    """Leaving the next-level role ends the person's lead rows (soft deleted, one audit row per team)."""
    leads = list(db.scalars(select(TeamLead).where(TeamLead.person_id == person.id, TeamLead.is_deleted.is_(False))))
    for lead in leads:
        end_lead(db, actor, lead)
