"""Teams and who runs them.

Commands (create_team, change_manager, delete_team, restore_team) change data, commit once, and return nothing.
Queries (list_teams, get_team_with_count) only read.
"""
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.exceptions import AppError
from identity import states
from identity.slug import RESERVED_TEAM_SLUGS, slugify_team_name
from identity.services import audit
from identity.services.lookup import get_person, get_team
from models import ROLE_MANAGER, ROLE_MEMBER, Person, Task, Team, TeamLead
from models.soft_delete import mark_deleted, mark_restored
from security.authorization import is_admin, require_admin, require_team_access
from standups.services.suggestions import move_person_suggestions
from tasks.services.deletion_audit import record_task_deleted


# ---- queries ----

def list_teams(db: Session, actor: Person) -> list[tuple[Team, int]]:
    """Admins see every team; managers see their own; next-level managers see the teams they lead. Each comes with its headcount."""
    query = select(Team).order_by(func.lower(Team.name))
    if not is_admin(actor):
        query = query.where(or_(Team.manager_id == actor.id, Team.id.in_(actor.lead_team_ids)))
    teams = list(db.scalars(query).unique())
    counts = dict(
        db.execute(
            select(Person.team_id, func.count())
            .where(Person.team_id.in_([team.id for team in teams]))
            .group_by(Person.team_id)
        ).all()
    )
    return [(team, counts.get(team.id, 0)) for team in teams]


def get_team_with_count(db: Session, team_id: uuid.UUID) -> tuple[Team, int]:
    team = get_team(db, team_id)
    count = db.scalar(select(func.count()).select_from(Person).where(Person.team_id == team.id))
    return team, count or 0


# ---- commands ----

def create_team(
    db: Session, actor: Person, team_id: uuid.UUID, name: str, initial_person_id: uuid.UUID, reason: str,
    standup_channel_id: str,
) -> None:
    """New team plus its first person, who becomes the manager, in one transaction.

    The caller supplies team_id so it can read the team back with get_team_with_count."""
    require_admin(actor)
    reason_text = audit.clean_reason(reason, required=True)
    name = name.strip()
    slug = slugify_team_name(name)
    if not slug:
        raise AppError("name_required", "Give the team a name.", 422)
    _check_team_slug(db, slug)
    channel = _clean_channel(standup_channel_id)
    if channel is None:
        raise AppError("channel_required", "Choose the team's standup channel.", 422)
    person = get_person(db, initial_person_id, lock=True)
    _check_can_run(person)

    team = Team(id=team_id, name=name, slug=slug, standup_channel_id=channel)
    db.add(team)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError("team_name_taken", "A team with that name already exists.", 409)

    person.team_id = team_id
    move_person_suggestions(db, person.id, team_id)
    _promote(person)
    team.manager_id = person.id
    audit.record(
        db, actor, states.TEAM_CREATE, team_id=team_id, person_id=person.id, reason=reason_text,
        details={"name": name, "manager_id": str(person.id), "standup_channel_id": channel},
    )
    db.commit()


def rename_team(db: Session, actor: Person, team_id: uuid.UUID, name: str, reason: str | None) -> None:
    """Change a team's name. An admin or the team's own manager, audited; the reason is required from an admin only."""
    team = get_team(db, team_id, lock=True)
    require_team_access(actor, team)
    reason_text = audit.clean_reason(reason, required=is_admin(actor))
    name = name.strip()
    slug = slugify_team_name(name)
    if not slug:
        raise AppError("name_required", "Give the team a name.", 422)
    if name == team.name:
        raise AppError("same_name", "The team already has that name.", 409)
    _check_team_slug(db, slug, excluding_team_id=team.id)

    old_name = team.name
    team.name = name
    team.slug = slug
    audit.record(
        db, actor, states.TEAM_RENAME, team_id=team.id, reason=reason_text,
        details={"old_name": old_name, "new_name": name},
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError("team_name_taken", "A team with that name already exists.", 409)


def _check_team_slug(db: Session, slug: str, *, excluding_team_id: uuid.UUID | None = None) -> None:
    if slug in RESERVED_TEAM_SLUGS:
        raise AppError("team_name_reserved", "That team name is reserved.", 422)
    query = select(Team.id).where(Team.slug == slug)
    if excluding_team_id is not None:
        query = query.where(Team.id != excluding_team_id)
    if db.scalar(query) is not None:
        raise AppError("team_name_taken", "A team with that name already exists.", 409)


def set_standup_channel(
    db: Session, actor: Person, team_id: uuid.UUID, standup_channel_id: str | None, reason: str | None
) -> None:
    """Set, change or clear the standup channel a team's suggestions are read from. An admin or the team's own manager, audited;
    the reason is required from an admin only, like the other membership changes."""
    team = get_team(db, team_id, lock=True)
    require_team_access(actor, team)
    reason_text = audit.clean_reason(reason, required=is_admin(actor))
    channel = _clean_channel(standup_channel_id)
    if channel == team.standup_channel_id:
        raise AppError("same_channel", "The team already uses that standup channel.", 409)

    old_channel = team.standup_channel_id
    team.standup_channel_id = channel
    audit.record(
        db, actor, states.TEAM_STANDUP_CHANNEL_CHANGE, team_id=team.id, reason=reason_text,
        details={"old_channel_id": old_channel, "new_channel_id": channel},
    )
    db.commit()


def change_manager(db: Session, actor: Person, team_id: uuid.UUID, new_person_id: uuid.UUID, reason: str) -> None:
    """Make another person the team's manager. The previous manager stays on the team as a plain member."""
    require_admin(actor)
    reason_text = audit.clean_reason(reason, required=True)
    team = get_team(db, team_id, lock=True)
    new_manager = get_person(db, new_person_id, lock=True)
    if new_manager.id == team.manager_id:
        raise AppError("same_manager", "That person already manages this team.", 409)
    _check_can_run(new_manager, team)

    old_manager_id = team.manager_id
    if old_manager_id is not None:
        _demote(get_person(db, old_manager_id, lock=True))
        # Flush the demotion first: a partial unique index allows one manager-role person per team.
        db.flush()
    new_manager.team_id = team.id
    move_person_suggestions(db, new_manager.id, team.id)
    _promote(new_manager)
    team.manager_id = new_manager.id
    audit.record(
        db, actor, states.TEAM_MANAGER_CHANGE, team_id=team.id, person_id=new_manager.id, reason=reason_text,
        details={
            "old_manager_id": str(old_manager_id) if old_manager_id else None,
            "new_manager_id": str(new_manager.id),
        },
    )
    db.commit()


def delete_team(db: Session, actor: Person, team_id: uuid.UUID, confirm_name: str, reason: str) -> None:
    """Erase a team for good. Its people go back to no team and the manager goes back to member.

    Irreversible, so the caller must repeat the team's name. The audit log keeps one row about the deletion
    (name, who was on it); everything else belonging to the team is deleted with it."""
    require_admin(actor)
    reason_text = audit.clean_reason(reason, required=True)
    team = get_team(db, team_id, lock=True)
    if confirm_name.strip().lower() != team.name.lower():
        raise AppError("confirmation_mismatch", "Type the team's name exactly to delete it.", 422)

    members = list(db.scalars(select(Person).where(Person.team_id == team.id).with_for_update(of=Person)).unique())
    details = {
        "name": team.name,
        "manager_id": str(team.manager_id) if team.manager_id else None,
        "member_ids": [str(person.id) for person in members],
    }
    for person in members:
        person.team_id = None
        move_person_suggestions(db, person.id, None)
        _demote(person)
    db.flush()
    # The team's tasks go with it, so each keeps its own snapshot in the audit log, as a single task delete does.
    team_tasks = list(db.scalars(select(Task).where(Task.team_id == team.id).order_by(Task.created_at, Task.id)))
    for team_task in team_tasks:
        record_task_deleted(db, actor, team_task, reason_text)
    audit.record(db, actor, states.TEAM_DELETE, team_id=team.id, reason=reason_text, details=details)
    # Hidden, not erased: the team, its tasks and its lead rows share one stamp, so a restore brings back exactly these.
    stamp = mark_deleted(team)
    for hidden in [*team_tasks, *db.scalars(select(TeamLead).where(TeamLead.team_id == team.id))]:
        mark_deleted(hidden, stamp)
    db.commit()


def restore_team(db: Session, actor: Person, team_id: uuid.UUID) -> None:
    """Bring a soft-deleted team back, together with every task and team_lead row that was deleted at the same moment.
    Tasks deleted independently before the team was deleted are left hidden.

    Admins only. Errors: 404 `team_not_found`, 409 `team_not_deleted`."""
    require_admin(actor)
    team = get_team(db, team_id, lock=True, include_deleted=True)
    if not team.is_deleted:
        raise AppError("team_not_deleted", "That team is not deleted.", 409)
    stamp = team.deleted_at
    mark_restored(team)
    for task in db.scalars(
        select(Task).where(Task.team_id == team_id, Task.deleted_at == stamp).execution_options(include_deleted=True)
    ):
        mark_restored(task)
    for lead in db.scalars(
        select(TeamLead).where(TeamLead.team_id == team_id, TeamLead.deleted_at == stamp).execution_options(include_deleted=True)
    ):
        mark_restored(lead)
    audit.record(db, actor, states.TEAM_RESTORE, team_id=team_id, details={"name": team.name})
    db.commit()


# ---- rules ----

def _clean_channel(value: str | None) -> str | None:
    """Blank means no channel. A Slack channel id has no spaces, so anything with one was typed wrong."""
    cleaned = (value or "").strip()
    if " " in cleaned:
        raise AppError("invalid_channel", "A standup channel id has no spaces (it looks like C0123ABCD).", 422)
    return cleaned or None


def _check_can_run(person: Person, team: Team | None = None) -> None:
    """Who may be made a team's manager: an active member (admin or not) on no team, or already on this one."""
    if not person.active:
        raise AppError("person_inactive", "That person is inactive.", 409)
    if person.role == ROLE_MANAGER:
        raise AppError("already_manager", "That person already manages a team.", 409)
    if person.team_id is not None and (team is None or person.team_id != team.id):
        raise AppError("already_on_team", "That person is already on another team. Remove them from it first.", 409)


def _promote(person: Person) -> None:
    person.role = ROLE_MANAGER


def _demote(person: Person) -> None:
    person.role = ROLE_MEMBER
