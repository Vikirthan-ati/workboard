"""PATCH /people/{id}/role: the role ladder, its side effects, and who may take each step. People are made up."""
import uuid

import pytest
from sqlalchemy import select

from models import AccessAuditLog, Person, Team, TeamLead
from security.authorization import effective_role
from tests.conftest import make_team


@pytest.fixture
def world(db, directory, admin):
    """Admin; Asha runs NPI with members Ravi and Lena; Omar has no role yet; Nel is a next-level manager leading NPI."""
    asha, ravi, lena, omar = (directory.person(n) for n in ("Asha", "Ravi", "Lena", "Omar"))
    nel = directory.person("Nel", role="next_level")
    npi = make_team(directory, admin, "NPI", asha)
    for member in (ravi, lena):
        directory.call(asha, "POST", f"/teams/{npi['id']}/members", json={"person_id": str(member.id)})
    db.add(TeamLead(person_id=nel.id, team_id=uuid.UUID(npi["id"])))
    db.commit()
    db.expire_all()
    return {"admin": admin, "asha": asha, "ravi": ravi, "lena": lena, "omar": omar, "nel": nel, "npi": npi, "d": directory}


def set_role(world, who, person, role, **body):
    return world["d"].call(who, "PATCH", f"/people/{person.id}/role", json={"role": role, **body})


def reload(db, person) -> Person:
    db.expire_all()
    return db.get(Person, person.id)


def team_of(db, world) -> Team:
    db.expire_all()
    return db.get(Team, uuid.UUID(world["npi"]["id"]))


def code(res) -> str:
    return res.json()["detail"]["code"]


# ---- the ladder ----

def test_a_person_with_no_role_joins_a_team_as_member_or_manager_and_must_choose_the_team(db, world):
    res = set_role(world, world["admin"], world["omar"], "member")
    assert (res.status_code, code(res)) == (422, "team_required")

    assert set_role(world, world["admin"], world["omar"], "member", team_id=world["npi"]["id"]).status_code == 200
    omar = reload(db, world["omar"])
    assert (omar.role, str(omar.team_id)) == ("member", world["npi"]["id"])


def test_making_someone_manager_demotes_the_current_manager_to_member(db, world):
    res = set_role(world, world["admin"], world["ravi"], "manager")

    assert res.status_code == 200
    assert (reload(db, world["ravi"]).role, reload(db, world["asha"]).role) == ("manager", "member")
    assert team_of(db, world).manager_id == world["ravi"].id


def test_a_person_with_no_role_can_become_the_teams_manager(db, world):
    assert set_role(world, world["admin"], world["omar"], "manager", team_id=world["npi"]["id"]).status_code == 200

    assert (reload(db, world["omar"]).role, reload(db, world["asha"]).role) == ("manager", "member")
    assert team_of(db, world).manager_id == world["omar"].id


def test_a_manager_steps_down_to_member_and_the_replacement_takes_over(db, world):
    missing = set_role(world, world["admin"], world["asha"], "member")
    assert (missing.status_code, code(missing)) == (422, "replacement_required")

    res = set_role(world, world["admin"], world["asha"], "member", replacement_id=str(world["ravi"].id))

    assert res.status_code == 200
    assert (reload(db, world["asha"]).role, reload(db, world["ravi"]).role) == ("member", "manager")
    assert team_of(db, world).manager_id == world["ravi"].id


@pytest.mark.parametrize("pick", ["lena_elsewhere", "the_manager_herself", "nobody"])
def test_a_replacement_must_be_an_active_member_of_the_same_team(db, world, pick):
    other = world["d"].person("Zed")
    make_team(world["d"], world["admin"], "QA", other)
    chosen = {"lena_elsewhere": other, "the_manager_herself": world["asha"], "nobody": None}[pick]
    body = {"replacement_id": str(chosen.id)} if chosen else {"replacement_id": str(uuid.uuid4())}

    res = set_role(world, world["admin"], world["asha"], "member", **body)

    assert (res.status_code, code(res)) == (409, "replacement_invalid")
    assert reload(db, world["asha"]).role == "manager"


def test_a_manager_becomes_next_level_and_leaves_the_team(db, world):
    res = set_role(world, world["admin"], world["asha"], "next_level", replacement_id=str(world["lena"].id))

    assert res.status_code == 200
    asha = reload(db, world["asha"])
    assert (asha.role, asha.team_id) == ("next_level", None)
    assert team_of(db, world).manager_id == world["lena"].id
    assert db.scalar(select(TeamLead.is_deleted).where(
        TeamLead.person_id == asha.id, TeamLead.team_id == uuid.UUID(world["npi"]["id"])
    )) is False


def test_a_manager_of_a_team_with_nobody_else_can_step_up_and_leaves_the_post_empty(db, world):
    solo = world["d"].person("Solo")
    team = make_team(world["d"], world["admin"], "QA", solo)

    assert set_role(world, world["admin"], solo, "next_level").status_code == 200

    db.expire_all()
    assert db.get(Team, uuid.UUID(team["id"])).manager_id is None
    assert db.get(Person, solo.id).role == "next_level"
    assert db.scalar(select(TeamLead.is_deleted).where(
        TeamLead.person_id == solo.id, TeamLead.team_id == uuid.UUID(team["id"])
    )) is False


def test_next_level_becomes_manager_of_a_chosen_team_and_loses_their_lead_rows(db, world):
    res = set_role(world, world["admin"], world["nel"], "manager", team_id=world["npi"]["id"])

    assert res.status_code == 200
    nel = reload(db, world["nel"])
    assert (nel.role, str(nel.team_id)) == ("manager", world["npi"]["id"])
    assert db.scalar(select(TeamLead.is_deleted).where(TeamLead.person_id == nel.id).execution_options(include_deleted=True)) is True
    ended = db.scalars(select(AccessAuditLog).where(AccessAuditLog.action == "team.lead_remove")).all()
    assert [(str(e.team_id), e.person_id) for e in ended] == [(world["npi"]["id"], nel.id)]


def test_next_level_becomes_admin_and_admin_goes_back_to_next_level(db, world):
    assert set_role(world, world["admin"], world["nel"], "admin").status_code == 200
    nel = reload(db, world["nel"])
    assert (nel.is_admin, nel.role, effective_role(nel)) == (True, "member", "admin")
    assert db.scalar(select(TeamLead.is_deleted).where(TeamLead.person_id == nel.id).execution_options(include_deleted=True)) is True

    assert set_role(world, world["admin"], world["nel"], "next_level", team_id=world["npi"]["id"]).status_code == 200
    nel = reload(db, world["nel"])
    assert (nel.is_admin, nel.role) == (False, "next_level")
    assert db.scalar(select(TeamLead.is_deleted).where(
        TeamLead.person_id == nel.id, TeamLead.team_id == uuid.UUID(world["npi"]["id"])
    )) is False


def test_a_teamless_admin_must_choose_their_first_led_team(db, world):
    boss = world["d"].person("Boss", admin=True)

    missing = set_role(world, world["admin"], boss, "next_level")
    assert (missing.status_code, code(missing)) == (422, "team_required")

    res = set_role(world, world["admin"], boss, "next_level", team_id=world["npi"]["id"])
    assert res.status_code == 200
    assert res.json()["lead_team_ids"] == [world["npi"]["id"]]


def test_the_last_admin_cannot_step_down(db, world):
    res = set_role(world, world["admin"], world["admin"], "next_level")

    assert (res.status_code, code(res)) == (409, "last_admin")
    assert reload(db, world["admin"]).is_admin is True


def test_an_admin_who_runs_a_team_stays_on_the_team_rung_until_changed(db, world):
    boss = world["d"].person("Boss", admin=True)
    qa = make_team(world["d"], world["admin"], "QA", boss)
    db.expire_all()

    assert effective_role(db.get(Person, boss.id)) == "manager"
    assert set_role(world, world["admin"], boss, "next_level").status_code == 200  # no other member: the post is left empty
    boss = reload(db, boss)
    assert (boss.role, boss.team_id, boss.is_admin) == ("next_level", None, True)
    assert db.get(Team, uuid.UUID(qa["id"])).manager_id is None


@pytest.mark.parametrize("person,role,expected", [
    ("ravi", "next_level", "invalid_role_step"),
    ("ravi", "admin", "invalid_role_step"),
    ("omar", "next_level", "invalid_role_step"),
    ("omar", "admin", "invalid_role_step"),
    ("asha", "admin", "invalid_role_step"),
    ("nel", "member", "invalid_role_step"),
    ("ravi", "member", "role_unchanged"),
    ("asha", "manager", "role_unchanged"),
])
def test_a_role_moves_one_step_at_a_time_and_a_no_op_is_refused(world, person, role, expected):
    res = set_role(world, world["admin"], world[person], role)

    assert (res.status_code, code(res)) == (409, expected)


def test_an_inactive_person_cannot_become_manager_but_can_still_be_made_a_member(db, world):
    ghost = world["d"].person("Ghost")
    ghost.active = False
    db.commit()

    res = set_role(world, world["admin"], ghost, "manager", team_id=world["npi"]["id"])

    assert (res.status_code, code(res)) == (409, "person_inactive")
    assert set_role(world, world["admin"], ghost, "member", team_id=world["npi"]["id"]).status_code == 200


def test_an_unknown_person_or_team_is_a_404(world):
    nobody = type("P", (), {"id": uuid.uuid4()})
    assert code(set_role(world, world["admin"], nobody, "member")) == "person_not_found"
    res = set_role(world, world["admin"], world["omar"], "member", team_id=str(uuid.uuid4()))
    assert (res.status_code, code(res)) == (404, "team_not_found")


# ---- who may ----

def test_a_next_level_manager_switches_member_and_manager_on_a_team_they_lead(db, world):
    assert set_role(world, world["nel"], world["ravi"], "manager").status_code == 200
    assert (reload(db, world["ravi"]).role, reload(db, world["asha"]).role) == ("manager", "member")

    res = set_role(world, world["nel"], world["ravi"], "member", replacement_id=str(world["lena"].id))
    assert res.status_code == 200
    assert reload(db, world["lena"]).role == "manager"


def test_a_next_level_manager_cannot_go_beyond_member_and_manager_or_outside_their_teams(db, world):
    other = world["d"].person("Zed")
    qa = make_team(world["d"], world["admin"], "QA", other)
    member_of_qa = world["d"].person("Quinn")
    world["d"].call(other, "POST", f"/teams/{qa['id']}/members", json={"person_id": str(member_of_qa.id)})
    attempts = [
        (world["asha"], "next_level", {"replacement_id": str(world["ravi"].id)}),  # a step the admin alone takes
        (world["nel"], "admin", {}),  # their own promotion
        (world["omar"], "member", {"team_id": world["npi"]["id"]}),  # on no team yet: only an admin places people
        (member_of_qa, "manager", {}),  # a team they do not lead
    ]

    for person, role, body in attempts:
        res = set_role(world, world["nel"], person, role, **body)
        assert (res.status_code, code(res)) == (403, "forbidden"), (person.name, role)
    assert reload(db, world["asha"]).role == "manager"


@pytest.mark.parametrize("who,refusal", [("asha", "forbidden"), ("ravi", "not_onboarded"), ("omar", "not_onboarded")])
def test_a_manager_or_member_cannot_change_roles(world, who, refusal):
    # A plain member or someone with no role cannot even sign in; a manager can, and is refused here.
    res = set_role(world, world[who], world["ravi"], "manager")

    assert (res.status_code, code(res)) == (403, refusal)


def test_nobody_signed_out_changes_roles(world):
    assert world["d"].call(None, "PATCH", f"/people/{world['ravi'].id}/role", json={"role": "manager"}).status_code == 401


def test_an_unknown_role_is_a_422(world):
    assert set_role(world, world["admin"], world["ravi"], "boss").status_code == 422


# ---- audit ----

def test_a_role_change_is_audited_with_the_actor_the_steps_and_an_optional_reason(db, world):
    set_role(world, world["admin"], world["asha"], "member", replacement_id=str(world["ravi"].id), reason="  moves to QA  ")
    set_role(world, world["admin"], world["lena"], "manager")

    db.expire_all()
    first, second = db.scalars(select(AccessAuditLog).where(AccessAuditLog.action == "person.role").order_by(AccessAuditLog.created_at)).all()
    assert (first.actor_id, first.person_id, first.reason) == (world["admin"].id, world["asha"].id, "moves to QA")
    assert first.details == {"from": "manager", "to": "member", "replacement_id": str(world["ravi"].id)}
    assert (second.reason, second.details["from"], second.details["to"]) == (None, "member", "manager")
    assert str(second.team_id) == world["npi"]["id"]


def test_a_refused_change_leaves_nothing_behind(db, world):
    before = db.scalar(select(AccessAuditLog.id).order_by(AccessAuditLog.created_at.desc()).limit(1))

    set_role(world, world["admin"], world["asha"], "member")  # replacement_required

    assert db.scalar(select(AccessAuditLog.id).order_by(AccessAuditLog.created_at.desc()).limit(1)) == before
    assert reload(db, world["asha"]).role == "manager" and team_of(db, world).manager_id == world["asha"].id
