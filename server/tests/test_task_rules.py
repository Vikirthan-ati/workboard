"""Task permission and transition rules (security/authorization.py). Pure functions, no database.
Mirrors client/src/app/domain/permissions.ts: change both together."""
import uuid

import pytest

from models import Person, Team, TeamLead
from security.authorization import (
    can_act,
    can_comment,
    can_delete_task,
    can_view_team,
    transition_to,
    transitions_for,
)

STATUSES = ("todo", "in_progress", "blocked", "review", "done")


def person(**fields) -> Person:
    return Person(id=uuid.uuid4(), name="P", email="p@atimotors.com", slack_user_id="S", **fields)


@pytest.fixture
def manager():
    return person(role="manager")


@pytest.fixture
def team(manager):
    return Team(name="NPI", manager_id=manager.id)


def test_the_teams_manager_and_any_admin_act_another_manager_does_not(manager, team):
    admin, other_manager = person(is_admin=True), person(role="manager")

    assert can_act(manager, team) and can_view_team(manager, team)
    assert can_act(admin, team) and can_view_team(admin, team)
    assert not can_view_team(other_manager, team) and not can_act(other_manager, team)


def test_an_admin_who_runs_a_team_acts_on_it_and_on_every_other_team(team):
    admin_manager = person(is_admin=True, role="manager")
    own = Team(name="QA", manager_id=admin_manager.id)

    assert can_act(admin_manager, own)
    assert can_act(admin_manager, team)


def test_a_next_level_manager_acts_only_on_the_teams_they_lead(team):
    team.id, other = uuid.uuid4(), Team(id=uuid.uuid4(), name="QA")
    lead = person(role="next_level")
    lead.leads = [TeamLead(person_id=lead.id, team_id=team.id)]

    assert can_act(lead, team) and can_view_team(lead, team) and can_comment(lead, team, "todo")
    assert transitions_for(lead, team, "todo")
    assert not can_act(lead, other) and not can_view_team(lead, other)
    assert transitions_for(lead, other, "todo") == []


def test_a_read_only_next_level_manager_can_view_but_cannot_change_led_teams(team):
    team.id = uuid.uuid4()
    lead = person(role="next_level", read_only=True)
    lead.leads = [TeamLead(person_id=lead.id, team_id=team.id)]

    assert can_view_team(lead, team)
    assert not can_act(lead, team)
    assert not can_comment(lead, team, "todo")
    assert transitions_for(lead, team, "todo") == []
    assert not can_delete_task(lead, team, "todo")


def test_admin_access_overrides_the_read_only_setting(team):
    admin = person(role="next_level", is_admin=True, read_only=True)
    admin.leads = []

    assert can_act(admin, team)


def test_lead_rows_mean_nothing_unless_the_person_holds_the_next_level_role(team):
    team.id = uuid.uuid4()
    manager_of_another = person(role="manager")
    manager_of_another.leads = [TeamLead(person_id=manager_of_another.id, team_id=team.id)]

    assert not can_act(manager_of_another, team)


@pytest.mark.parametrize(
    "status, expected",
    [
        ("todo", {"in_progress", "blocked"}),
        ("in_progress", {"review", "done", "blocked", "todo"}),
        ("blocked", {"in_progress", "done", "todo"}),
        ("review", {"done", "in_progress"}),
        ("done", {"in_progress"}),
    ],
)
def test_the_moves_each_status_allows(manager, team, status, expected):
    assert {t.to for t in transitions_for(manager, team, status)} == expected


def test_an_admin_gets_the_managers_moves_and_a_plain_person_gets_none(manager, team):
    assert transitions_for(person(is_admin=True), team, "todo") == transitions_for(manager, team, "todo") != []
    assert transitions_for(person(), team, "todo") == []


def test_every_road_into_done_and_every_step_back_needs_a_reason(manager, team):
    for status in STATUSES:
        for t in transitions_for(manager, team, status):
            if t.to == "done" or t.kind in {"block", "move_back", "send_back", "reopen"}:
                assert t.needs_reason, (status, t)
    assert not transition_to(manager, team, "todo", "in_progress").needs_reason


def test_a_move_that_is_not_listed_is_not_a_transition(manager, team):
    assert transition_to(manager, team, "todo", "done") is None
    assert transition_to(manager, team, "review", "todo") is None


def test_delete_only_while_to_do_or_in_progress(manager, team):
    assert [s for s in STATUSES if can_delete_task(manager, team, s)] == ["todo", "in_progress"]
    assert [s for s in STATUSES if can_delete_task(person(is_admin=True), team, s)] == ["todo", "in_progress"]
    assert not can_delete_task(person(), team, "todo")


def test_comments_on_anything_not_done(manager, team):
    assert [s for s in STATUSES if can_comment(manager, team, s)] == ["todo", "in_progress", "blocked", "review"]
    assert can_comment(person(is_admin=True), team, "todo")  # an admin may comment on any team's task...
    assert not can_comment(person(is_admin=True), team, "done")  # ...until it is Done
    assert not can_comment(person(), team, "todo")  # a plain person who runs no team may not
