"""Soft-removing a next-level manager keeps task history and requires open tasks to be reassigned."""
import uuid

from sqlalchemy import select

from models import AccessAuditLog, Person, Task, TeamLead
from tasks import rules as task_rules
from tests.conftest import make_team


def test_admin_soft_removal_keeps_role_and_tasks_but_ends_live_leads(db, directory, admin):
    manager = directory.person("Manager")
    team = make_team(directory, admin, "NPI", manager)
    lead = directory.person("Lead", role="next_level")
    directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [team["id"]], "reason": "coverage"})
    task = Task(team_id=uuid.UUID(team["id"]), title="Prepare validation", assignee_id=lead.id)
    db.add(task)
    db.commit()
    session_version = lead.session_version

    response = directory.call(admin, "DELETE", f"/people/{lead.id}", params={"reason": "role ended"})

    assert response.status_code == 204
    db.expire_all()
    removed = db.get(Person, lead.id)
    saved_task = db.get(Task, task.id)
    assert removed.is_deleted and removed.deleted_at is not None and not removed.active
    assert removed.role == "next_level" and removed.session_version == session_version + 1
    assert saved_task.assignee_id == lead.id and saved_task.title == "Prepare validation"
    assert task_rules.needs_reassignment(saved_task, removed)
    assert not db.scalars(select(TeamLead).where(TeamLead.person_id == lead.id, TeamLead.is_deleted.is_(False))).all()
    assert directory.call(admin, "GET", "/people?q=Lead").json()["items"] == []
    audit = db.scalar(select(AccessAuditLog).where(AccessAuditLog.action == "person.remove"))
    assert audit.person_id == lead.id and audit.actor_id == admin.id and audit.reason == "role ended"


def test_removal_requires_admin_reason_and_a_next_level_target(db, directory, admin):
    manager = directory.person("Manager")
    team = make_team(directory, admin, "NPI", manager)
    lead = directory.person("Lead", role="next_level")

    assert directory.call(admin, "DELETE", f"/people/{lead.id}").status_code == 422
    blank = directory.call(admin, "DELETE", f"/people/{lead.id}", params={"reason": " "})
    assert blank.status_code == 422 and blank.json()["detail"]["code"] == "reason_required"
    forbidden = directory.call(manager, "DELETE", f"/people/{lead.id}", params={"reason": "cleanup"})
    assert forbidden.status_code == 403 and forbidden.json()["detail"]["code"] == "forbidden"
    wrong_role = directory.call(admin, "DELETE", f"/people/{manager.id}", params={"reason": "cleanup"})
    assert wrong_role.status_code == 409 and wrong_role.json()["detail"]["code"] == "not_next_level"
    assert directory.call(admin, "DELETE", f"/people/{uuid.uuid4()}", params={"reason": "cleanup"}).status_code == 404
    assert directory.call(admin, "GET", f"/teams/{team['id']}/members").status_code == 200


def test_removing_the_only_active_admin_is_refused(directory):
    only_admin = directory.person("Only", admin=True, role="next_level")

    response = directory.call(only_admin, "DELETE", f"/people/{only_admin.id}", params={"reason": "cleanup"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "last_admin"
