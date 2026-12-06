"""The read-only next-level manager switch and its server-side enforcement."""
import uuid

from models import AccessAuditLog, Person
from tests.conftest import make_team


def code(response):
    return response.json()["detail"]["code"]


def test_admin_can_toggle_read_only_and_the_setting_is_audited(directory, admin, db):
    manager = directory.person("Asha")
    team = make_team(directory, admin, "NPI", manager)
    lead = directory.person("Nel", role="next_level")
    assert directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [team["id"]]}).status_code == 200

    enabled = directory.call(admin, "PATCH", f"/people/{lead.id}/read-only", json={"read_only": True})

    assert enabled.status_code == 200 and enabled.json()["read_only"] is True
    db.expire_all()
    assert db.get(Person, lead.id).read_only is True
    entry = db.query(AccessAuditLog).filter_by(action="person.read_only", person_id=lead.id).one()
    assert entry.details == {"read_only": True}

    disabled = directory.call(admin, "PATCH", f"/people/{lead.id}/read-only", json={"read_only": False})
    assert disabled.status_code == 200 and disabled.json()["read_only"] is False


def test_non_admin_cannot_set_read_only(directory, admin):
    lead = directory.person("Nel", role="next_level")

    response = directory.call(lead, "PATCH", f"/people/{lead.id}/read-only", json={"read_only": True})

    assert response.status_code == 403 and code(response) == "forbidden"


def test_read_only_lead_can_read_board_but_server_rejects_task_and_membership_changes(directory, admin, db):
    manager = directory.person("Asha")
    lead = directory.person("Nel", role="next_level")
    member = directory.person("Ravi")
    team = make_team(directory, admin, "NPI", manager)
    directory.call(admin, "POST", f"/teams/{team['id']}/members", json={"person_id": str(member.id)})
    directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [team["id"]]})
    directory.call(admin, "PATCH", f"/people/{lead.id}/read-only", json={"read_only": True})

    board = directory.call(lead, "GET", f"/board?team={team['id']}")
    assert board.status_code == 200 and board.json()["read_only"] is True
    for method, path, body in (
        ("POST", "/tasks", {"title": "Blocked", "assignee_id": str(member.id)}),
        ("POST", f"/teams/{team['id']}/members", {"person_id": str(uuid.uuid4())}),
        ("PATCH", f"/people/{member.id}/role", {"role": "manager"}),
        ("PATCH", f"/teams/{team['id']}/name", {"name": "Changed"}),
    ):
        response = directory.call(lead, method, path, json=body)
        assert response.status_code == 403 and code(response) == "forbidden", (method, path, response.text)
