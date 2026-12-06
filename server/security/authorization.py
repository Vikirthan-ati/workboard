"""What a signed-in person may do. Mirrors client/src/app/domain/permissions.ts; keep the two in step."""
from typing import NamedTuple

from core.exceptions import AppError
from models import ROLE_MANAGER, ROLE_MEMBER, ROLE_NEXT_LEVEL, Person, Task, Team


def is_admin(person: Person) -> bool:
    return person.is_admin


def can_login(person: Person) -> bool:
    """Only active, non-deleted managers, next-level managers and admins sign in."""
    return not person.is_deleted and person.active and (person.is_admin or person.role in (ROLE_MANAGER, ROLE_NEXT_LEVEL))


def require_admin(actor: Person) -> None:
    if not is_admin(actor):
        raise AppError("forbidden", "Only an admin can do this.", 403)


def can_manage_team(actor: Person, team: Team) -> bool:
    """The one rule for a team: you may see it and act on it (members, board, tasks, standups) if you are an admin, you
    manage it, or you are a next-level manager who leads it. Everything below that is about a team goes through this."""
    return is_admin(actor) or team.manager_id == actor.id or team.id in actor.lead_team_ids


def require_team_access(actor: Person, team: Team) -> None:
    if not can_act(actor, team):
        raise AppError("forbidden", "You can only manage a team you run or lead.", 403)


def require_writable_lead(actor: Person) -> None:
    if actor.role == ROLE_NEXT_LEVEL and actor.read_only and not actor.is_admin:
        raise AppError("forbidden", "Read-only next-level managers cannot change people or roles.", 403)


# ---- roles: the ladder (plan/TEAM_HIERARCHY.md section 2) ----

ROLE_NONE = "none"  # in the directory, on no team, not an admin
ROLE_ADMIN = "admin"
ROLE_STEPS: dict[str, set[str]] = {
    ROLE_NONE: {ROLE_MEMBER, ROLE_MANAGER},
    ROLE_MEMBER: {ROLE_MANAGER},
    ROLE_MANAGER: {ROLE_MEMBER, ROLE_NEXT_LEVEL},
    ROLE_NEXT_LEVEL: {ROLE_MANAGER, ROLE_ADMIN},
    ROLE_ADMIN: {ROLE_NEXT_LEVEL},
}


def effective_role(person: Person) -> str:
    """The rung of the ladder a person is on. An admin who is on a team (or runs one) stays on their team rung until changed."""
    if person.role == ROLE_MEMBER and person.team_id is None:
        return ROLE_ADMIN if person.is_admin else ROLE_NONE
    return person.role


def require_role_change(actor: Person, target: Person, to: str, *, onboarding_next_level: bool = False) -> None:
    """An admin may take any step. A next-level manager may only switch someone between Member and Manager, and only on
    a team they lead. Nobody else changes roles."""
    require_writable_lead(actor)
    now = effective_role(target)
    if not is_admin(actor):
        team_step = now in (ROLE_MEMBER, ROLE_MANAGER) and to in (ROLE_MEMBER, ROLE_MANAGER)
        if not (team_step and target.team_id in actor.lead_team_ids):
            raise AppError("forbidden", "You can only switch people between Member and Manager on teams you lead.", 403)
    if to == now:
        raise AppError("role_unchanged", "That person already has that role.", 409)
    if to not in ROLE_STEPS[now] and not (now == ROLE_NONE and to == ROLE_NEXT_LEVEL and onboarding_next_level and is_admin(actor)):
        raise AppError("invalid_role_step", "A role moves one step at a time.", 409)


# ---- boards and tasks: the same rule as membership ----

DELETABLE_STATUSES = ("todo", "in_progress")


class Transition(NamedTuple):
    to: str
    kind: str
    label: str  # the button text, as in client permissions.ts
    needs_reason: bool  # a reason, or for Done the remarks; always stored on the timeline entry


# from status -> {to status: (kind, label, needs_reason)}. Every road into Done needs remarks.
_TRANSITIONS: dict[str, dict[str, tuple[str, str, bool]]] = {
    "todo": {
        "in_progress": ("start", "Move to In Progress", False),
        "blocked": ("block", "Mark blocked", True),
    },
    "in_progress": {
        "review": ("submit", "Move to Review", False),
        "done": ("complete", "Mark done", True),
        "blocked": ("block", "Mark blocked", True),
        "todo": ("move_back", "Move back to To Do", True),
    },
    "blocked": {
        "in_progress": ("resume", "Resume", False),
        "done": ("complete", "Mark done", True),
        "todo": ("move_back", "Move back to To Do", True),
    },
    "review": {"done": ("accept", "Accept", True), "in_progress": ("send_back", "Send back", True)},
    "done": {"in_progress": ("reopen", "Reopen", True)},
}


def can_view_team(actor: Person, team: Team) -> bool:
    return can_manage_team(actor, team)


def can_act(actor: Person, team: Team) -> bool:
    """Create, edit, move, delete and comment: the team's manager, a lead of the team, or any admin."""
    return can_manage_team(actor, team) and not (actor.role == ROLE_NEXT_LEVEL and actor.read_only and not actor.is_admin)


def can_sync_standups(actor: Person, team: Team) -> bool:
    """Read people's standups and propose suggestions. It only stores suggestions to review; it never creates a task."""
    return can_act(actor, team)


def require_view_team(actor: Person, team: Team) -> None:
    if not can_view_team(actor, team):
        raise AppError("forbidden", "You can only see the board of a team you run or lead.", 403)


def require_sync_standups(actor: Person, team: Team) -> None:
    if not can_sync_standups(actor, team):
        raise AppError("forbidden", "Only the team's manager, its lead or an admin can sync its standups.", 403)


def require_act(actor: Person, team: Team) -> None:
    if not can_act(actor, team):
        raise AppError("forbidden", "Only the team's manager, its lead or an admin can change its tasks.", 403)


def can_delete_task(actor: Person, team: Team, status: str) -> bool:
    return can_act(actor, team) and status in DELETABLE_STATUSES


def can_comment(actor: Person, team: Team, status: str) -> bool:
    """Anyone who may act on the team may comment, until the task is Done."""
    return can_act(actor, team) and status != "done"


def transitions_for(actor: Person, team: Team, status: str) -> list[Transition]:
    if not can_act(actor, team):
        return []
    return [Transition(to, *rest) for to, rest in _TRANSITIONS[status].items()]


def transition_to(actor: Person, team: Team, status: str, to: str) -> Transition | None:
    return next((t for t in transitions_for(actor, team, status) if t.to == to), None)


# ---- the assignee's own moves, from Slack. Assignees never sign in; this is all they may do, and only to their own task ----

# The statuses an assignee may set on their own task, in the order the Slack dropdown lists them. They may move freely
# between these, backwards included (To Do, In Progress, Blocked, Review), and never to Done: the manager decides that. A
# task that is Done is locked: from Done they can move it nowhere (only the manager reopens it).
ASSIGNEE_STATUSES = ("todo", "in_progress", "blocked", "review")
# Going to Blocked, or back to To Do, needs a reason, as on the board.
ASSIGNEE_REASON_STATUSES = ("blocked", "todo")


def is_assignee(actor: Person, task: Task) -> bool:
    return actor.active and task.assignee_id is not None and task.assignee_id == actor.id


def can_assignee_comment(actor: Person, task: Task) -> bool:
    """The person a task is assigned to may comment on it until it is Done, as the manager may."""
    return is_assignee(actor, task) and task.status != "done"


def assignee_transitions_for(actor: Person, task: Task) -> list[Transition]:
    """The statuses the person a task is assigned to may move it to, from where it is now: every other status in
    ASSIGNEE_STATUSES, none from Done. A move the board also has keeps the board's label; a reason is needed for Blocked and
    for going back to To Do."""
    if not is_assignee(actor, task) or task.status not in ASSIGNEE_STATUSES:
        return []
    moves = []
    for to in ASSIGNEE_STATUSES:
        if to == task.status:
            continue
        kind, label, _ = _TRANSITIONS.get(task.status, {}).get(to, ("move", f"Move to {to.replace('_', ' ')}", False))
        moves.append(Transition(to, kind, label, to in ASSIGNEE_REASON_STATUSES))
    return moves
