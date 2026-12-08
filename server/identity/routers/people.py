"""People endpoints: who I am, the directory, the admin switch, and the audit log.

A router only does three things: read the request, call one service function, shape the reply. The rules
(who may do this, what is allowed) live in `identity/services` and `security/authorization.py`, not here, so the
same rule applies however the service is reached.

Every endpoint needs a signed-in person (`get_current_person`): anyone else gets 401. Errors always come back as
{"detail": {"code", "message"}}; the codes are listed in `identity/README.md`.
"""
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database.config import get_db
from identity import schemas
from identity.states import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from identity.services import admin_access, audit, directory, directory_sync, leads, person_removal, read_only, roles
from identity.services.lookup import get_person
from models import Person
from security import rate_limit
from security.authentication import get_current_person

router = APIRouter(tags=["people"])


@router.get("/me", response_model=schemas.PersonResponse)
def me(actor: Person = Depends(get_current_person)):
    """Who is signed in: name, email, role (member or manager), whether they are an admin, and their team.

    Who: any signed-in person. Only active managers and admins get this far; a plain team member is refused at
    sign-in with 403 `not_onboarded`, because team members are assignees, not users.
    """
    return actor


@router.get("/people", response_model=schemas.Page[schemas.PersonResponse])
def list_people(
    unassigned: bool = False,
    admins: bool = False,
    q: str | None = None,
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _actor: Person = Depends(get_current_person),
):
    """One page of the people directory, for the "Add person" and "Add admin" pickers and the admins list.

    Who: any signed-in person.
    Query: `unassigned=true` keeps only active people who are on no team (managers are never offered);
    `admins=true` keeps only people with admin access, whether or not they are on a team;
    `q` filters by name or email; `limit` (1 to 200, default 50) and `offset` page through the result.
    Returns: {items, total, limit, offset}. `total` counts every match, not just this page.
    A `limit` or `offset` outside its range is refused with 422; it is never quietly changed.
    """
    people, total = directory.search_people(db, unassigned=unassigned, admins=admins, q=q, limit=limit, offset=offset)
    return schemas.Page(
        items=[schemas.PersonResponse.model_validate(p) for p in people], total=total, limit=limit, offset=offset
    )


@router.post("/people/sync", response_model=schemas.DirectorySyncResponse)
def sync_people(
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Refresh the people directory from the Slack workspace now: the same run the server makes every week, started by an admin.

    People in Slack are added (or refreshed, or marked active again); people who have left are marked inactive, never
    deleted; admins and every person's team and role are left alone; the BOOTSTRAP_ADMIN_EMAILS people are made admin. A run that
    would deactivate more than 20 people or 10% of the directory is refused. The run is written to the audit log under the
    admin's name. Returns what it did.

    Who: admins only (403 `forbidden`). At most 3 a minute (429 `rate_limited`).
    Errors: 501 `slack_not_configured`; 502 `slack_failed` (Slack unreachable) or `directory_empty` (nobody usable in its
    answer); 409 `directory_removal_too_large` (forced only from the command line, `make prod-sync-people ARGS=--allow-large-removal`).
    """
    rate_limit.check(("directory-sync", actor.id), rate_limit.DIRECTORY_SYNC_PER_MINUTE, 60)
    directory_sync.sync_from_slack(db, actor)
    details = directory_sync.last_run(db).details
    return schemas.DirectorySyncResponse(
        people=details["people"], added=details["added"], reactivated=details["reactivated"], deactivated=details["deactivated"],
        deactivated_on_a_team=details["deactivated_on_a_team"], new_admins=len(details["new_admins"]), skipped=details["skipped"],
    )


@router.patch("/people/{person_id}/admin", response_model=schemas.PersonResponse)
def set_admin(
    person_id: uuid.UUID,
    body: schemas.AdminToggle,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Make someone an admin, or take admin away.

    Who: admins only (403 `forbidden` otherwise).
    Body: {is_admin: true | false, reason}. A reason is required and is written to the audit log.
    Errors: 409 `admin_unchanged` if they already are (or are not) an admin; 409 `last_admin` if this would
    leave the system with no active admin; 404 `person_not_found`.
    Admin is a switch separate from the team role, so a manager can also be an admin.
    """
    admin_access.set_admin(db, actor, person_id, body.is_admin, body.reason)
    return get_person(db, person_id)


@router.patch("/people/{person_id}/read-only", response_model=schemas.PersonResponse)
def set_read_only(
    person_id: uuid.UUID,
    body: schemas.ReadOnlyToggle,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Set whether a next-level manager may only view their teams. Admins only."""
    read_only.set_read_only(db, actor, person_id, body.read_only, body.reason)
    return get_person(db, person_id)


@router.patch("/people/{person_id}/role", response_model=schemas.PersonResponse)
def change_role(
    person_id: uuid.UUID,
    body: schemas.RoleChange,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Move someone one step along the role ladder: none -> member or manager; member -> manager; manager -> member or
    next_level; next_level -> manager or admin; admin -> next_level.

    Who: an admin (any step), or a next-level manager (member <-> manager, on a team they lead); 403 `forbidden` otherwise.
    Body: {role, reason?, team_id?, team_ids?, replacement_id?}. The reason is optional. `team_id` is needed when the person
    is on no team and becomes member or manager; `team_ids` names the teams a new next-level manager will lead; `replacement_id`
    (an active member of the team) when a manager steps down and the team has other members.
    Errors: 409 `role_unchanged`, `invalid_role_step` (not the next rung), `replacement_invalid`, `last_admin`,
    `person_inactive`; 422 `team_required`, `replacement_required`; 404 `person_not_found`, `team_not_found`.
    """
    roles.change_role(db, actor, person_id, body.role, body.reason, body.team_id, body.replacement_id, body.team_ids)
    return get_person(db, person_id)


@router.put("/people/{person_id}/leads", response_model=schemas.PersonResponse)
def set_leads(
    person_id: uuid.UUID,
    body: schemas.LeadsSet,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Set the teams a next-level manager leads. The list replaces the old one: teams added are led from now on, teams
    left out stop being led, and an empty list ends all of them.

    Who: admins only (403 `forbidden` otherwise).
    Body: {team_ids, reason?}. Audited as `team.lead_add` and `team.lead_remove`, one row per team.
    Errors: 409 `not_next_level` (the person does not hold that role), `leads_unchanged`; 404 `person_not_found`,
    `team_not_found`.
    """
    leads.set_leads(db, actor, person_id, body.team_ids, body.reason)
    return get_person(db, person_id)


@router.delete("/people/{person_id}", status_code=204)
def remove_next_level_manager(
    person_id: uuid.UUID,
    body: schemas.PersonRemoval,
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """Soft-remove a next-level manager, preserving their role and historical task names.

    Who: admins only (403 `forbidden`).
    Body: {reason} is required and recorded in the audit log (a body, not a query string, so it stays out of access logs).
    Errors: 409 `not_next_level`, `person_removed`, or `last_admin`; 404 `person_not_found`.
    Open tasks assigned to the person remain in place and show in Needs reassignment.
    """
    person_removal.remove_next_level_manager(db, actor, person_id, body.reason)


@router.get("/audit-log", response_model=schemas.Page[schemas.AuditEntryResponse])
def audit_log(
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    actor: Person = Depends(get_current_person),
):
    """One page of the history of team and access changes, newest first.

    Who: admins only (403 `forbidden` otherwise).
    Every team created or deleted, manager change, person added or removed, and admin granted or revoked is here,
    with who did it, to whom, and the reason. The log is append-only: the database itself refuses edits and deletes.
    """
    entries, total = audit.list_entries(db, actor, limit=limit, offset=offset)
    people, teams = audit.names_for(db, entries)
    items = []
    for e in entries:
        item = schemas.AuditEntryResponse.model_validate(e)
        item.actor_name = people.get(e.actor_id)
        item.person_name = people.get(e.person_id)
        # A deleted team keeps its name inside the entry's details.
        item.team_name = teams.get(e.team_id) or (e.details or {}).get("name")
        items.append(item)
    return schemas.Page(items=items, total=total, limit=limit, offset=offset)
