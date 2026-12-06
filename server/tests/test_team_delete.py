import uuid

from sqlalchemy import select

from models import AccessAuditLog, Task, TaskActivity, Team, TeamLead
from tests.conftest import make_team


def restore(directory, who, team):
    return directory.call(who, "POST", f"/teams/{team['id']}/restore")


def delete(directory, who, team, **body):
    body.setdefault("confirm_name", team["name"])
    body.setdefault("reason", "wound up")
    return directory.call(who, "DELETE", f"/teams/{team['id']}", json=body)


def test_deleting_a_team_releases_everyone_and_revokes_the_managers_access(directory, admin, db):
    asha, ravi = directory.person("Asha"), directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    directory.call(asha, "POST", f"/teams/{team['id']}/members", json={"person_id": str(ravi.id)})
    assert directory.call(asha, "GET", "/me").status_code == 200

    assert delete(directory, admin, team).status_code == 204

    assert db.scalar(select(Team).where(Team.name == "NPI")) is None
    for person in (asha, ravi):
        db.refresh(person)
        assert person.team_id is None
    assert asha.role == "member"
    # Asha is no longer a manager or admin, so she cannot sign in; both are back in the picker.
    assert directory.call(asha, "GET", "/me").json()["detail"]["code"] == "not_onboarded"
    assert directory.call(admin, "GET", "/teams").json() == []


def test_deleting_a_team_keeps_one_audit_snapshot_per_task(directory, admin, db):
    asha, ravi = directory.person("Asha"), directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    for title in ("Wire harness", "Test rig"):
        db.add(Task(team_id=team["id"], title=title, creator_id=asha.id, assignee_id=ravi.id))
    db.commit()

    assert delete(directory, admin, team).status_code == 204

    db.expire_all()
    entries = db.scalars(select(AccessAuditLog).where(AccessAuditLog.action == "task.delete")).all()
    assert sorted(e.details["title"] for e in entries) == ["Test rig", "Wire harness"]
    assert {e.reason for e in entries} == {"wound up"}
    assert {e.details["assignee"] for e in entries} == {"Ravi"}


def test_deleting_a_team_hides_it_and_its_tasks_but_keeps_the_rows(directory, admin, db):
    asha = directory.person("Asha")
    team = make_team(directory, admin, "NPI", asha)
    db.add(Task(team_id=team["id"], title="Wire harness", creator_id=asha.id, assignee_id=asha.id))
    db.commit()

    assert delete(directory, admin, team).status_code == 204

    db.expire_all()
    team_row = db.scalar(select(Team).where(Team.id == uuid.UUID(team["id"])).execution_options(include_deleted=True))
    task_row = db.scalar(select(Task).where(Task.team_id == uuid.UUID(team["id"])).execution_options(include_deleted=True))
    assert team_row.is_deleted and team_row.deleted_at is not None
    assert task_row.is_deleted and task_row.deleted_at == team_row.deleted_at
    assert db.scalar(select(Task).where(Task.team_id == uuid.UUID(team["id"]))) is None


def test_an_admin_who_ran_the_team_keeps_admin_access(directory, admin, db):
    helper = directory.person("Helper", admin=True)
    team = make_team(directory, admin, "NPI", helper)

    assert delete(directory, admin, team).status_code == 204

    db.refresh(helper)
    assert helper.role == "member" and helper.is_admin is True
    assert directory.call(helper, "GET", "/me").status_code == 200


def test_only_an_admin_can_delete_a_team(directory, admin, db):
    asha = directory.person("Asha")
    team = make_team(directory, admin, "NPI", asha)

    res = delete(directory, asha, team)
    assert res.status_code == 403
    assert db.scalar(select(Team).where(Team.name == "NPI")) is not None


def test_a_wrong_name_or_missing_reason_stops_the_delete(directory, admin, db):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))

    wrong = delete(directory, admin, team, confirm_name="QA")
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "confirmation_mismatch"
    blank = delete(directory, admin, team, reason=" ")
    assert blank.status_code == 422 and blank.json()["detail"]["code"] == "reason_required"
    assert db.scalar(select(Team).where(Team.name == "NPI")) is not None


def test_the_name_check_ignores_case_and_spaces(directory, admin):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))
    assert delete(directory, admin, team, confirm_name="  npi ").status_code == 204


def test_the_audit_log_keeps_a_record_of_the_deletion(directory, admin, db):
    asha, ravi = directory.person("Asha"), directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    directory.call(asha, "POST", f"/teams/{team['id']}/members", json={"person_id": str(ravi.id)})
    delete(directory, admin, team)

    entry = db.scalar(select(AccessAuditLog).where(AccessAuditLog.action == "team.delete"))
    assert entry.reason == "wound up"
    assert entry.details["name"] == "NPI"
    assert entry.details["manager_id"] == str(asha.id)
    assert sorted(entry.details["member_ids"]) == sorted([str(asha.id), str(ravi.id)])
    # The earlier rows survive too: the team's history is not erased with the team.
    logged = directory.call(admin, "GET", "/audit-log").json()["items"]
    assert {e["action"] for e in logged} >= {"team.create", "team.delete"}


# ---- restore ----

def test_restoring_a_team_brings_it_and_its_tasks_back(directory, admin, db):
    asha = directory.person("Asha")
    ravi = directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    directory.call(asha, "POST", f"/teams/{team['id']}/members", json={"person_id": str(ravi.id)})
    from models import Task as TaskModel
    db.add(TaskModel(team_id=team["id"], title="Wire harness", creator_id=asha.id, assignee_id=ravi.id))
    db.commit()
    delete(directory, admin, team)

    res = restore(directory, admin, team)

    assert res.status_code == 200 and res.json()["name"] == "NPI"
    db.expire_all()
    assert db.scalar(select(Team).where(Team.name == "NPI")) is not None
    assert db.scalar(select(Task).where(Task.team_id == uuid.UUID(team["id"]))) is not None


def test_restoring_does_not_bring_back_tasks_deleted_before_the_team(directory, admin, db):
    asha = directory.person("Asha")
    ravi = directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    directory.call(asha, "POST", f"/teams/{team['id']}/members", json={"person_id": str(ravi.id)})
    # Create and independently delete a task before the team is deleted.
    t = directory.call(asha, "POST", "/tasks", json={"title": "Early delete", "assignee_id": str(ravi.id)}).json()
    directory.call(asha, "DELETE", f"/tasks/{t['id']}")
    # Now delete the team (also creates a second task to show that one comes back).
    db.add(Task(team_id=team["id"], title="With team", creator_id=asha.id, assignee_id=ravi.id))
    db.commit()
    delete(directory, admin, team)

    restore(directory, admin, team)

    db.expire_all()
    titles = [row.title for row in db.scalars(select(Task).where(Task.team_id == uuid.UUID(team["id"])))]
    assert "With team" in titles and "Early delete" not in titles


def test_only_an_admin_can_restore_a_team(directory, admin, db):
    asha = directory.person("Asha")
    team = make_team(directory, admin, "NPI", asha)
    delete(directory, admin, team)

    assert restore(directory, asha, team).status_code == 403


def test_restoring_a_live_team_is_refused(directory, admin):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))

    res = restore(directory, admin, team)
    assert res.status_code == 409 and res.json()["detail"]["code"] == "team_not_deleted"


def test_restore_writes_an_audit_entry(directory, admin, db):
    team = make_team(directory, admin, "NPI", directory.person("Asha"))
    delete(directory, admin, team)
    restore(directory, admin, team)

    entry = db.scalar(select(AccessAuditLog).where(AccessAuditLog.action == "team.restore"))
    assert entry is not None and entry.details["name"] == "NPI"
