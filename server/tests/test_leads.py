"""PUT /people/{id}/leads: which teams a next-level manager leads, who may set it, and what it audits. People are made up."""
import uuid

import pytest
from sqlalchemy import select

from models import AccessAuditLog, TeamLead
from tests.conftest import make_team


@pytest.fixture
def world(db, directory, admin):
    """Three teams (NPI, QA, Ops), each with a manager, and Nel, a next-level manager who leads nothing yet."""
    d = directory
    managers = {name: d.person(name) for name in ("Asha", "Zed", "Ola")}
    teams = {name: make_team(d, admin, name, person) for name, person in zip(("NPI", "QA", "Ops"), managers.values())}
    nel = d.person("Nel", role="next_level")
    db.expire_all()
    return {"d": d, "admin": admin, "nel": nel, "asha": managers["Asha"], "teams": teams}


def put_leads(world, who, person, names, **body):
    ids = [world["teams"][n]["id"] for n in names]
    return world["d"].call(who, "PUT", f"/people/{person.id}/leads", json={"team_ids": ids, **body})


def leads_of(db, person) -> set[str]:
    """The ids of the teams the person leads now (live rows only)."""
    db.expire_all()
    return {str(t) for t in db.scalars(select(TeamLead.team_id).where(TeamLead.person_id == person.id, TeamLead.is_deleted.is_(False)))}


def can_see(world, team_name) -> bool:
    """Whether Nel gets in to the team (the members list asks the one rule for a team)."""
    res = world["d"].call(world["nel"], "GET", f"/teams/{world['teams'][team_name]['id']}/members")
    return res.status_code == 200


def code(res) -> str:
    return res.json()["detail"]["code"]


def test_an_admin_gives_a_next_level_manager_teams_and_they_can_then_act_on_them(world, db):
    assert not can_see(world, "NPI")

    res = put_leads(world, world["admin"], world["nel"], ["NPI", "QA"])

    assert res.status_code == 200
    assert set(res.json()["lead_team_ids"]) == {world["teams"]["NPI"]["id"], world["teams"]["QA"]["id"]}
    assert can_see(world, "NPI") and can_see(world, "QA") and not can_see(world, "Ops")


def test_a_lead_sees_their_teams_in_the_team_list(world):
    put_leads(world, world["admin"], world["nel"], ["NPI", "QA"])

    res = world["d"].call(world["nel"], "GET", "/teams")

    assert res.status_code == 200
    assert {team["name"] for team in res.json()} == {"NPI", "QA"}


def test_setting_the_list_replaces_it_adds_and_ends_and_audits_each_change(world, db):
    put_leads(world, world["admin"], world["nel"], ["NPI", "QA"])

    res = put_leads(world, world["admin"], world["nel"], ["QA", "Ops"], reason="  Ops joins  ")

    assert res.status_code == 200
    assert leads_of(db, world["nel"]) == {world["teams"]["QA"]["id"], world["teams"]["Ops"]["id"]}
    assert not can_see(world, "NPI") and can_see(world, "Ops")
    entries = db.scalars(select(AccessAuditLog).where(AccessAuditLog.action.in_(["team.lead_add", "team.lead_remove"])).order_by(AccessAuditLog.created_at, AccessAuditLog.id)).all()
    last_two = {(e.action, str(e.team_id), e.reason) for e in entries[-2:]}
    assert last_two == {("team.lead_add", world["teams"]["Ops"]["id"], "Ops joins"), ("team.lead_remove", world["teams"]["NPI"]["id"], "Ops joins")}
    assert len(entries) == 4 and all(e.person_id == world["nel"].id and e.actor_id == world["admin"].id for e in entries)


def test_an_empty_list_cannot_leave_a_next_level_manager_without_a_team(world, db):
    put_leads(world, world["admin"], world["nel"], ["NPI", "QA"])

    response = put_leads(world, world["admin"], world["nel"], [])

    assert (response.status_code, code(response)) == (422, "lead_required")
    assert leads_of(db, world["nel"]) == {world["teams"]["NPI"]["id"], world["teams"]["QA"]["id"]}


def test_leading_a_team_again_clears_the_flag_on_the_same_row(world, db):
    put_leads(world, world["admin"], world["nel"], ["NPI"])
    put_leads(world, world["admin"], world["nel"], ["QA"])
    flagged = db.scalar(select(TeamLead).where(
        TeamLead.person_id == world["nel"].id, TeamLead.team_id == world["teams"]["NPI"]["id"]
    ).execution_options(include_deleted=True))
    assert flagged.is_deleted and flagged.deleted_at is not None

    put_leads(world, world["admin"], world["nel"], ["NPI", "QA"])

    db.expire_all()
    restored = db.scalar(select(TeamLead).where(
        TeamLead.person_id == world["nel"].id, TeamLead.team_id == world["teams"]["NPI"]["id"]
    ))
    assert restored.is_deleted is False and restored.deleted_at is None


def test_a_repeated_team_in_the_list_counts_once(world, db):
    team = world["teams"]["NPI"]["id"]
    res = world["d"].call(world["admin"], "PUT", f"/people/{world['nel'].id}/leads", json={"team_ids": [team, team]})

    assert res.status_code == 200 and res.json()["lead_team_ids"] == [team]


def test_sending_the_same_set_again_is_refused_and_writes_nothing(world, db):
    put_leads(world, world["admin"], world["nel"], ["NPI"])
    before = db.scalar(select(AccessAuditLog.id).order_by(AccessAuditLog.created_at.desc()).limit(1))

    res = put_leads(world, world["admin"], world["nel"], ["NPI"])

    assert (res.status_code, code(res)) == (409, "leads_unchanged")
    assert db.scalar(select(AccessAuditLog.id).order_by(AccessAuditLog.created_at.desc()).limit(1)) == before


def test_only_a_next_level_manager_can_lead_teams(world, db):
    res = put_leads(world, world["admin"], world["asha"], ["QA"])

    assert (res.status_code, code(res)) == (409, "not_next_level")
    assert leads_of(db, world["asha"]) == set()


def test_an_unknown_team_or_person_is_a_404_and_nothing_changes(world, db):
    res = world["d"].call(world["admin"], "PUT", f"/people/{world['nel'].id}/leads", json={"team_ids": [world["teams"]["NPI"]["id"], str(uuid.uuid4())]})
    assert (res.status_code, code(res)) == (404, "team_not_found")
    assert leads_of(db, world["nel"]) == set()

    ghost = world["d"].call(world["admin"], "PUT", f"/people/{uuid.uuid4()}/leads", json={"team_ids": []})
    assert (ghost.status_code, code(ghost)) == (404, "person_not_found")


@pytest.mark.parametrize("who", ["asha", "nel"])
def test_only_an_admin_sets_leads(world, who, db):
    res = put_leads(world, world[who], world["nel"], ["NPI"])

    assert (res.status_code, code(res)) == (403, "forbidden")
    assert leads_of(db, world["nel"]) == set()


def test_nobody_signed_out_sets_leads(world):
    assert world["d"].call(None, "PUT", f"/people/{world['nel'].id}/leads", json={"team_ids": []}).status_code == 401


def test_a_malformed_list_is_a_422(world):
    nel = world["nel"]
    assert world["d"].call(world["admin"], "PUT", f"/people/{nel.id}/leads", json={"team_ids": ["nope"]}).status_code == 422
    assert world["d"].call(world["admin"], "PUT", f"/people/{nel.id}/leads", json={}).status_code == 422


def test_the_lead_list_is_on_every_people_response(world, db):
    put_leads(world, world["admin"], world["nel"], ["QA"])

    people = world["d"].call(world["admin"], "GET", "/people?q=nel").json()["items"]

    assert people[0]["lead_team_ids"] == [world["teams"]["QA"]["id"]]
    assert world["d"].call(world["admin"], "GET", "/me").json()["lead_team_ids"] == []
