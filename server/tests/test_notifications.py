"""Reply notification tests use synthetic directory people and never configure external service credentials."""
import uuid

from models import Notification, Task, Team
from tasks.services import commands


def make_task(directory, manager, assignee, team_id):
    response = directory.call(
        manager, "POST", "/tasks", json={
            "title": "Wire harness review", "assignee_id": str(assignee.id), "team_id": str(team_id),
        }
    )
    assert response.status_code == 201, response.text
    return response.json()


def add_slack_reply(db, assignee, task_id, body="Reviewed the drawing"):
    commands.add_comment_as_assignee(db, assignee, uuid.UUID(task_id), uuid.uuid4(), body, source="slack")


def test_slack_reply_creates_unread_notice_for_assigner_and_excludes_replier(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])

    notices = directory.call(npi["asha"], "GET", "/notifications").json()
    count = directory.call(npi["asha"], "GET", "/notifications/unread-count").json()
    board = directory.call(npi["asha"], "GET", f"/board?team={npi['team']['id']}").json()

    assert len(notices) == 1
    assert notices[0]["task_id"] == task["id"]
    assert notices[0]["kind"] == "reply"
    assert notices[0]["actor_name"] == npi["ravi"].name
    assert notices[0]["summary"] == "Reviewed the drawing"
    assert count == {"count": 1}
    assert db.query(Notification).filter(Notification.recipient_id == npi["ravi"].id).count() == 0
    assert next(card for card in board["tasks"] if card["id"] == task["id"])["unread_updates"] is True


def test_read_notification_is_hidden_and_reading_is_per_recipient(db, directory, admin, npi):
    # A next-level assigner and team manager both receive one copy; reading one does not clear the other's.
    lead = directory.person("Lead", role="next_level")
    directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [npi["team"]["id"]]})
    task = make_task(directory, lead, npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])
    lead_notice = directory.call(lead, "GET", "/notifications").json()[0]
    manager_notice = directory.call(npi["asha"], "GET", "/notifications").json()[0]

    marked = directory.call(lead, "POST", f"/notifications/{lead_notice['id']}/read")

    assert marked.status_code == 204
    assert directory.call(lead, "GET", "/notifications").json() == []
    assert directory.call(lead, "GET", "/notifications/unread-count").json() == {"count": 0}
    assert len(directory.call(npi["asha"], "GET", "/notifications").json()) == 1
    assert directory.call(npi["asha"], "POST", f"/notifications/{manager_notice['id']}/read").status_code == 204


def test_comments_seen_marks_only_the_callers_task_notifications_read(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])

    response = directory.call(npi["asha"], "POST", f"/tasks/{task['id']}/comments-seen")

    assert response.status_code == 204
    assert directory.call(npi["asha"], "GET", "/notifications").json() == []


def test_non_recipient_cannot_read_another_persons_notification(db, directory, admin, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])
    notice_id = directory.call(npi["asha"], "GET", "/notifications").json()[0]["id"]

    response = directory.call(admin, "POST", f"/notifications/{notice_id}/read")

    assert response.status_code == 404


def test_workboard_comment_does_not_create_reply_notification(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    commands.add_comment_as_assignee(
        db, npi["ravi"], uuid.UUID(task["id"]), uuid.uuid4(), "A manual entry", source="workboard"
    )

    assert directory.call(npi["asha"], "GET", "/notifications").json() == []


def test_inactive_assigner_is_skipped_but_team_manager_still_gets_notice(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    stored_task = db.get(Task, uuid.UUID(task["id"]))
    stored_task.creator_id = npi["zoe"].id
    npi["zoe"].active = False
    db.commit()
    add_slack_reply(db, npi["ravi"], task["id"])

    assert len(directory.call(npi["asha"], "GET", "/notifications").json()) == 1
    assert db.query(Notification).filter(Notification.recipient_id == npi["zoe"].id).count() == 0


def test_inactive_assigner_and_team_without_manager_produce_no_notice(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    stored_task = db.get(Task, uuid.UUID(task["id"]))
    stored_task.creator_id = npi["zoe"].id
    npi["zoe"].active = False
    db.get(Team, uuid.UUID(npi["team"]["id"])).manager_id = None
    db.commit()
    add_slack_reply(db, npi["ravi"], task["id"])

    assert db.query(Notification).filter(Notification.task_id == stored_task.id).count() == 0
    assert directory.call(npi["asha"], "GET", "/notifications").json() == []


def test_scoped_next_level_manager_gets_notice_when_not_the_assigner(db, directory, admin, npi):
    lead = directory.person("Lead", role="next_level")
    directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [npi["team"]["id"]]})
    unrelated_lead = directory.person("Other lead", role="next_level")
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])

    assert len(directory.call(lead, "GET", "/notifications").json()) == 1
    assert directory.call(unrelated_lead, "GET", "/notifications").json() == []
    assert len(directory.call(npi["asha"], "GET", "/notifications").json()) == 1
    assert directory.call(admin, "GET", "/notifications").json() == []
    assert directory.call(npi["ravi"], "GET", "/notifications").status_code == 403


def test_mark_all_read_clears_only_the_callers_unread_rows(db, directory, npi):
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])
    add_slack_reply(db, npi["ravi"], task["id"])

    response = directory.call(npi["asha"], "POST", "/notifications/read-all")

    assert response.status_code == 204
    assert directory.call(npi["asha"], "GET", "/notifications").json() == []


def test_status_change_notifies_scoped_lead_but_not_the_manager_actor_or_assignee(db, directory, admin, npi):
    lead = directory.person("Lead", role="next_level")
    directory.call(admin, "PUT", f"/people/{lead.id}/leads", json={"team_ids": [npi["team"]["id"]]})
    task = make_task(directory, npi["asha"], npi["ravi"], npi["team"]["id"])

    moved = directory.call(npi["asha"], "POST", f"/tasks/{task['id']}/status", json={"to": "in_progress"})

    assert moved.status_code == 200, moved.text
    [notice] = directory.call(lead, "GET", "/notifications").json()
    assert notice["kind"] == "status"
    assert notice["actor_name"] == npi["asha"].name
    assert notice["summary"] == "To Do → In Progress"
    assert directory.call(npi["asha"], "GET", "/notifications").json() == []
    assert directory.call(npi["ravi"], "GET", "/notifications").status_code == 403

    response = directory.call(lead, "POST", f"/tasks/{task['id']}/comments-seen")
    assert response.status_code == 204
    assert directory.call(lead, "GET", "/notifications").json() == []
