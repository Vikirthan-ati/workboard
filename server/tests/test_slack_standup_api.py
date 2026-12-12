"""The standup bot's two endpoints: the service-token guard, the person's pending tasks, and the batch move.
Synthetic people only. Slack is off here (no bot token), so only the board side is checked; see
test_slack_standup_notifications.py for the Slack side."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from core.config import settings
from main import app
from models import Notification, Task, TaskActivity

TOKEN = "s" * 40
BASE = "/api/integrations/slack-standup"


@pytest.fixture
def bot(monkeypatch):
    """The service token is set on the server; the returned headers are what the bot sends."""
    monkeypatch.setattr(settings, "standup_integration_token", TOKEN)
    return {"X-Service-Token": TOKEN}


def days_ago(n: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=n)


def make_task(db, directory, npi, title, assignee=None, **fields) -> Task:
    """A task made the normal way (as the manager), then adjusted directly: the API refuses past due dates."""
    who = assignee or npi["ravi"]
    res = directory.call(npi["asha"], "POST", "/tasks", json={"title": title, "assignee_id": str(who.id), "team_id": npi["team"]["id"]})
    assert res.status_code == 201, res.text
    task = db.get(Task, uuid.UUID(res.json()["id"]))
    for name, value in fields.items():
        setattr(task, name, value)
    db.commit()
    return task


def pending(client, bot, slack_id):
    res = client.get(f"{BASE}/tasks", params={"slack_user_id": slack_id}, headers=bot)
    assert res.status_code == 200, res.text
    return res.json()["tasks"]


def move(client, bot, slack_id, *moves):
    return client.post(f"{BASE}/moves", headers=bot, json={"slack_user_id": slack_id, "moves": list(moves)})


def status_entries(db, task_id):
    db.expire_all()
    return list(db.scalars(select(TaskActivity).where(TaskActivity.task_id == task_id, TaskActivity.kind == "status").order_by(TaskActivity.created_at)))


# ---- the service token ----

def test_endpoints_are_off_until_a_token_is_set(client, monkeypatch):
    monkeypatch.setattr(settings, "standup_integration_token", "")
    assert client.get(f"{BASE}/tasks", params={"slack_user_id": "U1"}, headers={"X-Service-Token": TOKEN}).json()["detail"]["code"] == "integration_not_configured"
    assert client.post(f"{BASE}/moves", json={"slack_user_id": "U1", "moves": []}).status_code == 503


def test_a_token_shorter_than_32_characters_does_not_switch_it_on(client, monkeypatch):
    monkeypatch.setattr(settings, "standup_integration_token", "short")
    assert client.get(f"{BASE}/tasks", params={"slack_user_id": "U1"}, headers={"X-Service-Token": "short"}).status_code == 503


def test_a_missing_or_wrong_token_is_refused_on_both_endpoints(client, bot):
    body = {"slack_user_id": "U1", "moves": [{"task_id": str(uuid.uuid4()), "to": "review"}]}
    for headers in ({}, {"X-Service-Token": "x" * 40}, {"X-Service-Token": TOKEN[:-1]}):
        res = client.get(f"{BASE}/tasks", params={"slack_user_id": "U1"}, headers=headers)
        assert (res.status_code, res.json()["detail"]["code"]) == (401, "invalid_service_token")
        res = client.post(f"{BASE}/moves", json=body, headers=headers)
        assert (res.status_code, res.json()["detail"]["code"]) == (401, "invalid_service_token")


def test_a_signed_in_person_alone_cannot_use_the_endpoints(client, bot, directory, npi):
    res = directory.call(npi["ravi"], "GET", "/integrations/slack-standup/tasks", params={"slack_user_id": npi["ravi"].slack_user_id})
    assert res.status_code == 401


def test_every_route_under_integrations_refuses_a_caller_without_the_token(client, bot, admin):
    """Read from the app itself, so a new integration route is covered the moment it exists. A signed-in admin's session
    is no substitute for the token: these routes are for a program."""
    routes = [(m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api/integrations/") for m in ops]
    assert len(routes) >= 2
    for method, path in routes:
        for headers in ({}, {"X-Service-Token": "x" * 40}, {"X-Dev-User-Email": admin.email}):
            res = client.request(method, path, headers=headers, json={}, params={})
            assert (res.status_code, res.json()["detail"]["code"]) == (401, "invalid_service_token"), (method, path, headers)


def test_bad_input_is_a_422(client, bot):
    assert client.get(f"{BASE}/tasks", headers=bot).status_code == 422
    assert client.get(f"{BASE}/tasks", params={"slack_user_id": ""}, headers=bot).status_code == 422
    assert move(client, bot, "U1").status_code == 422  # no moves
    assert move(client, bot, "U1", {"task_id": str(uuid.uuid4()), "to": "bogus"}).status_code == 422


# ---- the pending tasks ----

def test_pending_tasks_come_in_four_sections_newest_update_first(client, bot, db, directory, npi):
    today = date.today()
    ravi, asha = npi["ravi"], npi["asha"]
    leo = directory.person("Leo")
    directory.call(asha, "POST", f"/teams/{npi['team']['id']}/members", json={"person_id": str(leo.id)})
    make_task(db, directory, npi, "Old blocker", status="blocked", updated_at=days_ago(60))
    make_task(db, directory, npi, "Overdue 3 days", status="in_progress", due_at=today - timedelta(days=3), updated_at=days_ago(30))
    make_task(db, directory, npi, "Due in two", due_at=today + timedelta(days=2), updated_at=days_ago(30))
    make_task(db, directory, npi, "Week, newer", updated_at=days_ago(1))
    make_task(db, directory, npi, "Week, older", updated_at=days_ago(5))
    make_task(db, directory, npi, "Stale, no date", updated_at=days_ago(20))
    make_task(db, directory, npi, "Due later and stale", due_at=today + timedelta(days=10), updated_at=days_ago(20))
    make_task(db, directory, npi, "Finished", status="done", updated_at=days_ago(1))
    make_task(db, directory, npi, "With the manager", status="review", due_at=today - timedelta(days=2), updated_at=days_ago(1))
    make_task(db, directory, npi, "Someone else's", assignee=leo, status="blocked")

    tasks = pending(client, bot, ravi.slack_user_id)

    assert [(t["section"], t["title"]) for t in tasks] == [
        ("blockers", "Old blocker"),
        ("overdue", "Overdue 3 days"),
        ("due_soon", "Due in two"),
        ("previous_week", "Week, newer"),
        ("previous_week", "Week, older"),
    ]
    by_title = {t["title"]: t for t in tasks}
    assert by_title["Overdue 3 days"]["days_overdue"] == 3 and by_title["Overdue 3 days"]["days_until_due"] is None
    assert by_title["Due in two"]["days_until_due"] == 2 and by_title["Due in two"]["days_overdue"] is None
    assert by_title["Week, newer"]["days_overdue"] is None and by_title["Week, newer"]["days_until_due"] is None
    assert {"id", "number", "title", "priority", "status", "due_at", "updated_at", "moves"} <= set(tasks[0])


def test_a_task_that_is_blocked_and_overdue_appears_once_as_a_blocker(client, bot, db, directory, npi):
    make_task(db, directory, npi, "Both", status="blocked", due_at=date.today() - timedelta(days=4))
    tasks = pending(client, bot, npi["ravi"].slack_user_id)
    assert [(t["title"], t["section"], t["days_overdue"]) for t in tasks] == [("Both", "blockers", 4)]


def test_each_task_lists_the_moves_its_assignee_may_make_and_which_need_a_reason(client, bot, db, directory, npi):
    make_task(db, directory, npi, "Working", status="in_progress")
    [task] = pending(client, bot, npi["ravi"].slack_user_id)
    assert {m["to"]: m["needs_reason"] for m in task["moves"]} == {"todo": True, "blocked": True, "review": False}
    assert "done" not in {m["to"] for m in task["moves"]}


def test_an_unknown_inactive_or_removed_person_has_no_tasks(client, bot, db, directory, npi):
    make_task(db, directory, npi, "Mine")
    assert pending(client, bot, "UNOBODY99") == []
    assert pending(client, bot, npi["zoe"].slack_user_id) == []  # on no team, nothing assigned
    npi["ravi"].active = False
    db.commit()
    assert pending(client, bot, npi["ravi"].slack_user_id) == []


# ---- the moves ----

def test_a_move_changes_the_task_and_is_marked_standup_on_the_timeline(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Wiring")
    res = move(client, bot, npi["ravi"].slack_user_id, {"task_id": str(task.id), "to": "in_progress"})
    assert res.status_code == 200, res.text
    assert res.json()["results"] == [{"task_id": str(task.id), "ok": True, "status": "in_progress", "code": None, "message": None}]
    db.refresh(task)
    assert task.status == "in_progress"
    [entry] = status_entries(db, task.id)
    assert (entry.source, entry.old_value, entry.new_value, entry.actor_id) == ("standup", "todo", "in_progress", npi["ravi"].id)


def test_blocked_and_going_back_to_todo_need_a_reason_and_it_is_kept(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Wiring", status="in_progress")
    sid = npi["ravi"].slack_user_id
    for target in ("blocked", "todo"):
        for note in (None, "   "):
            result = move(client, bot, sid, {"task_id": str(task.id), "to": target, "note": note}).json()["results"][0]
            assert (result["ok"], result["code"]) == (False, "reason_required")
    db.refresh(task)
    assert task.status == "in_progress" and status_entries(db, task.id) == []

    res = move(client, bot, sid, {"task_id": str(task.id), "to": "blocked", "note": "Waiting for the drawing"})
    assert res.json()["results"][0]["ok"] is True
    [entry] = status_entries(db, task.id)
    assert (entry.new_value, entry.note, entry.source) == ("blocked", "Waiting for the drawing", "standup")


def test_one_refused_move_does_not_stop_the_others_and_results_keep_the_order_sent(client, bot, db, directory, npi):
    a, b, c = (make_task(db, directory, npi, name) for name in ("A", "B", "C"))
    res = move(
        client, bot, npi["ravi"].slack_user_id,
        {"task_id": str(a.id), "to": "in_progress"},
        {"task_id": str(b.id), "to": "blocked"},  # no reason: refused
        {"task_id": str(c.id), "to": "review"},
    )
    results = res.json()["results"]
    assert [r["task_id"] for r in results] == [str(a.id), str(b.id), str(c.id)]
    assert [r["ok"] for r in results] == [True, False, True]
    assert results[1]["code"] == "reason_required" and results[1]["message"]
    for task in (a, b, c):
        db.refresh(task)
    assert (a.status, b.status, c.status) == ("in_progress", "todo", "review")


def test_only_the_assignee_can_move_a_task(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Ravi's")
    result = move(client, bot, npi["zoe"].slack_user_id, {"task_id": str(task.id), "to": "in_progress"}).json()["results"][0]
    assert (result["ok"], result["code"]) == (False, "forbidden")
    db.refresh(task)
    assert task.status == "todo" and status_entries(db, task.id) == []


def test_the_form_can_never_finish_a_task(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Almost", status="review")
    result = move(client, bot, npi["ravi"].slack_user_id, {"task_id": str(task.id), "to": "done"}).json()["results"][0]
    assert (result["ok"], result["code"]) == (False, "invalid_transition")
    db.refresh(task)
    assert task.status == "review"


def comments(db, task_id):
    db.expire_all()
    return list(db.scalars(select(TaskActivity).where(TaskActivity.task_id == task_id, TaskActivity.kind == "comment")))


def no_updates(client, bot, slack_id, *task_ids, moves=()):
    return client.post(f"{BASE}/moves", headers=bot, json={"slack_user_id": slack_id, "moves": list(moves), "no_updates": [str(t) for t in task_ids]})


def test_no_updates_leaves_a_standup_comment_from_the_assignee_and_changes_nothing_else(client, bot, db, directory, npi):
    old = days_ago(30)
    task = make_task(db, directory, npi, "Quiet one", status="in_progress", updated_at=old)
    res = no_updates(client, bot, npi["ravi"].slack_user_id, task.id)
    assert res.status_code == 200, res.text
    assert res.json() == {"results": [], "no_update_results": [{"task_id": str(task.id), "ok": True, "status": None, "code": None, "message": None}]}
    [entry] = comments(db, task.id)
    assert (entry.note, entry.source, entry.actor_id) == ("No updates yet - from standup submit", "standup", npi["ravi"].id)
    db.refresh(task)
    assert task.status == "in_progress"
    assert abs((task.updated_at - old).total_seconds()) < 1  # so ticking it every week cannot keep a stale task on the form
    assert status_entries(db, task.id) == []


def test_a_no_update_comment_notifies_nobody(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Quiet one")
    no_updates(client, bot, npi["ravi"].slack_user_id, task.id)
    db.expire_all()
    assert list(db.scalars(select(Notification).where(Notification.task_id == task.id))) == []


def test_moves_and_no_updates_in_one_submit_are_both_applied_and_reported_separately(client, bot, db, directory, npi):
    moved, quiet, refused = (make_task(db, directory, npi, name) for name in ("Moved", "Quiet", "Refused"))
    res = no_updates(client, bot, npi["ravi"].slack_user_id, quiet.id, moves=[{"task_id": str(moved.id), "to": "in_progress"}])
    body = res.json()
    assert [r["ok"] for r in body["results"]] == [True] and [r["ok"] for r in body["no_update_results"]] == [True]
    assert len(comments(db, quiet.id)) == 1 and comments(db, moved.id) == []
    db.refresh(moved)
    assert moved.status == "in_progress"
    assert comments(db, refused.id) == []


def test_a_no_update_for_someone_elses_finished_or_unknown_task_is_a_failed_result_and_the_rest_go_on(client, bot, db, directory, npi):
    mine = make_task(db, directory, npi, "Mine")
    others = make_task(db, directory, npi, "Zoe's?")  # Ravi's task, so Zoe is not its assignee
    finished = make_task(db, directory, npi, "Done", status="done")
    zoe = no_updates(client, bot, npi["zoe"].slack_user_id, others.id).json()["no_update_results"][0]
    assert (zoe["ok"], zoe["code"]) == (False, "forbidden")
    res = no_updates(client, bot, npi["ravi"].slack_user_id, finished.id, uuid.uuid4(), mine.id).json()["no_update_results"]
    assert [(r["ok"], r["code"]) for r in res] == [(False, "task_done"), (False, "task_not_found"), (True, None)]
    assert comments(db, finished.id) == [] and comments(db, others.id) == [] and len(comments(db, mine.id)) == 1


def test_a_submit_with_neither_moves_nor_no_updates_is_a_422(client, bot):
    res = client.post(f"{BASE}/moves", headers=bot, json={"slack_user_id": "U1", "moves": [], "no_updates": []})
    assert res.status_code == 422


def test_an_unknown_person_is_404_and_an_unknown_task_is_a_failed_result(client, bot, db, directory, npi):
    res = move(client, bot, "UNOBODY99", {"task_id": str(uuid.uuid4()), "to": "review"})
    assert (res.status_code, res.json()["detail"]["code"]) == (404, "person_not_found")
    result = move(client, bot, npi["ravi"].slack_user_id, {"task_id": str(uuid.uuid4()), "to": "review"}).json()["results"][0]
    assert (result["ok"], result["code"]) == (False, "task_not_found")


def test_a_standup_move_notifies_the_manager_who_assigned_it_and_never_the_mover(client, bot, db, directory, npi):
    task = make_task(db, directory, npi, "Wiring")
    move(client, bot, npi["ravi"].slack_user_id, {"task_id": str(task.id), "to": "review"})
    db.expire_all()
    notices = list(db.scalars(select(Notification).where(Notification.task_id == task.id)))
    assert [(n.recipient_id, n.kind) for n in notices] == [(npi["asha"].id, "status")]  # Asha created it and runs the team
