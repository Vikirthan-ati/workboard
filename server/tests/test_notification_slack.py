"""Slack reply notification delivery uses fake client calls and synthetic people only."""
import uuid

from sqlalchemy import select

from core.config import settings
from models import Notification, SlackNotificationDm
from slack import client
from slack.client import SlackError
from slack.services import home, notification_dm
from tasks.services import commands


def fake_slack(monkeypatch, *, fail=False):
    sent = []
    monkeypatch.setattr(settings, "slack_bot_token", "xoxb-test-only")
    monkeypatch.setattr(settings, "workboard_url", "https://board.example.test")
    monkeypatch.setattr(home, "publish", lambda *args, **kwargs: None)
    monkeypatch.setattr(client, "open_dm", lambda token, slack_id: "DTEST123")

    def post(token, channel, text, blocks, *, top_level_blocks=False, **kwargs):
        if top_level_blocks or kwargs.get("color") or kwargs.get("thread_ts"):
            # Task cards and their thread controls are sent during task creation; record manager update DMs only.
            return "task-card-ts"
        if fail:
            raise SlackError("Slack refused it: test_failure.")
        sent.append({"token": token, "channel": channel, "text": text, "blocks": blocks})
        return "123.456"

    monkeypatch.setattr(client, "post_message", post)
    return sent


def reply(db, directory, npi):
    npi["asha"].slack_user_id = "UASHA123456"
    npi["ravi"].slack_user_id = "URAVI123456"
    db.commit()
    task = npi["team"]
    result = directory.call(
        npi["asha"], "POST", "/tasks",
        json={"title": "Wire harness review", "assignee_id": str(npi["ravi"].id), "team_id": task["id"]},
    )
    assert result.status_code == 201, result.text
    task_id = uuid.UUID(result.json()["id"])
    commands.add_comment_as_assignee(db, npi["ravi"], task_id, uuid.uuid4(), "Can we move the due date?", source="slack")
    return task_id


def test_reply_dm_is_compact_and_has_open_and_mark_read_actions(db, directory, npi, monkeypatch):
    sent = fake_slack(monkeypatch)
    task_id = reply(db, directory, npi)

    notification_dm.send_pending(uuid.UUID(npi["team"]["id"]))

    [message] = sent
    assert message["token"] == "xoxb-test-only"
    assert message["channel"] == "DTEST123"
    assert "Task #" in message["text"] and "Ravi sent a reply" in message["text"]
    joined = str(message["blocks"])
    assert "<@URAVI123456>" in joined
    assert "NPI" not in joined and "To Do" not in joined and "No due date" not in joined
    buttons = next(block["elements"] for block in message["blocks"] if block["type"] == "actions")
    notice = db.scalar(select(Notification).where(Notification.task_id == task_id))
    open_task = next(button for button in buttons if button["text"]["text"] == "Open task")
    mark_read = next(button for button in buttons if button["text"]["text"] == "Mark as read")
    assert open_task["url"] == f"https://board.example.test/tasks/{task_id}?tab=comments&n={notice.id}"
    assert mark_read["action_id"] == "wb_notification_read" and mark_read["value"] == str(notice.id)
    delivery = db.scalar(select(SlackNotificationDm).where(SlackNotificationDm.notification_id == notice.id))
    assert (delivery.status, delivery.attempts, delivery.last_error) == ("sent", 0, None)
    assert delivery.sent_at is not None


def test_slack_failure_keeps_reply_and_retries_delivery(db, directory, npi, monkeypatch):
    sent = fake_slack(monkeypatch, fail=True)
    task_id = reply(db, directory, npi)
    [delivery] = list(db.scalars(select(SlackNotificationDm)))

    notification_dm.send_pending(uuid.UUID(npi["team"]["id"]))

    db.refresh(delivery)
    assert db.scalar(select(Notification.id).where(Notification.task_id == task_id)) is not None
    assert (delivery.status, delivery.attempts) == ("pending", 1)
    assert delivery.last_error == "Slack refused it: test_failure."
    assert sent == []

    fake_slack(monkeypatch)
    notification_dm.send_pending(uuid.UUID(npi["team"]["id"]))

    db.refresh(delivery)
    assert delivery.status == "sent" and delivery.attempts == 1


def test_no_slack_id_means_no_dm_outbox_row_but_notification_stays(db, directory, npi, monkeypatch):
    monkeypatch.setattr(settings, "slack_bot_token", "xoxb-test-only")
    npi["asha"].slack_user_id = "DEMO-MANAGER"
    db.commit()
    task_id = uuid.UUID(directory.call(
        npi["asha"], "POST", "/tasks",
        json={"title": "Local task", "assignee_id": str(npi["ravi"].id), "team_id": npi["team"]["id"]},
    ).json()["id"])
    commands.add_comment_as_assignee(db, npi["ravi"], task_id, uuid.uuid4(), "Reply", source="slack")

    assert db.scalar(select(Notification.id).where(Notification.task_id == task_id)) is not None
    assert db.scalars(select(SlackNotificationDm)).all() == []


def test_status_change_dm_shows_actor_transition_and_open_task(db, directory, npi, monkeypatch):
    sent = fake_slack(monkeypatch)
    npi["asha"].slack_user_id = "UASHA123456"
    npi["ravi"].slack_user_id = "URAVI123456"
    db.commit()
    task_id = uuid.UUID(directory.call(
        npi["asha"], "POST", "/tasks",
        json={"title": "Wire harness review", "assignee_id": str(npi["ravi"].id), "team_id": npi["team"]["id"]},
    ).json()["id"])
    commands.move_task_as_assignee(db, npi["ravi"], task_id, "in_progress", None, source="slack")

    notification_dm.send_pending(uuid.UUID(npi["team"]["id"]))

    [message] = sent
    assert "status changed from To Do to In Progress" in message["text"]
    assert "<@URAVI123456>" in str(message["blocks"])
    assert "To Do → In Progress" in str(message["blocks"])
    button = next(element for block in message["blocks"] if block["type"] == "actions" for element in block["elements"])
    assert button["text"]["text"] == "Open task"
    assert button["url"].startswith(f"https://board.example.test/tasks/{task_id}?tab=comments&n=")
