"""What Slack gets when someone submits the standup form: the assignee's thread message, and ONE digest DM per manager.
Slack is faked (never reached) and the people are synthetic."""
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from core.config import settings
from models import Notification, SlackNotificationDm
from slack import blocks, client
from slack.client import SlackError
from slack.services import home, interactions, notification_dm
from tests.conftest import Directory
from tests.test_slack_standup_api import TOKEN, make_task, move

REAL_SEND_DIGEST = notification_dm.send_standup_digest  # the tests that need to hold it back replace the module attribute


class FakeSlack:
    """Records every message the bot would post. Task cards get the ts "card-ts", digests "digest-ts"."""

    def __init__(self):
        self.calls, self.fail_digest = [], False

    def post(self, token, channel, text, message_blocks, *, top_level_blocks=False, **kwargs):
        thread_ts, is_card = kwargs.get("thread_ts"), bool(top_level_blocks or kwargs.get("color"))
        self.calls.append({"channel": channel, "text": text, "blocks": message_blocks, "thread_ts": thread_ts, "card": is_card})
        if thread_ts or is_card:
            return "card-ts"
        if self.fail_digest:
            raise SlackError("Slack refused it: test_failure.")
        return "digest-ts"

    @property
    def digests(self):
        return [c for c in self.calls if not c["thread_ts"] and not c["card"]]

    @property
    def threads(self):
        return [c for c in self.calls if c["thread_ts"]]


@pytest.fixture
def slack(monkeypatch):
    fake = FakeSlack()
    monkeypatch.setattr(settings, "slack_bot_token", "xoxb-test-only")
    monkeypatch.setattr(settings, "workboard_url", "https://board.example.test")
    monkeypatch.setattr(settings, "standup_integration_token", TOKEN)
    monkeypatch.setattr(home, "publish", lambda *args, **kwargs: None)
    monkeypatch.setattr(client, "open_dm", lambda token, slack_id: f"D{slack_id}")
    monkeypatch.setattr(client, "post_message", fake.post)
    return fake


@pytest.fixture
def team(db, npi):
    """Asha (manager, makes the tasks) and Ravi (assignee, submits the standup) have real-looking Slack ids."""
    npi["asha"].slack_user_id, npi["ravi"].slack_user_id = "UASHA123456", "URAVI123456"
    db.commit()
    return npi


def submit(api, team, tasks, to="review", note=None):
    return move(api, {"X-Service-Token": TOKEN}, team["ravi"].slack_user_id, *({"task_id": str(t.id), "to": to, "note": note} for t in tasks))


def pending_rows(db):
    db.expire_all()
    return list(db.scalars(select(SlackNotificationDm).order_by(SlackNotificationDm.created_at)))


# ---- the assignee's side ----

def test_the_assignee_gets_the_move_in_the_tasks_dm_thread(client, db, team, slack):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()  # the card and its thread controls were sent when the task was made

    submit(client, team, [task], to="in_progress")

    messages = [c for c in slack.threads if "by standup submit" in c["text"]]
    assert [(m["channel"], m["thread_ts"], m["text"]) for m in messages] == [("DURAVI123456", "card-ts", "Task moved To Do → In Progress by standup submit")]


def test_a_reason_goes_in_the_thread_message_too(client, db, team, slack):
    task = make_task(db, client_directory(db, client), team, "Wiring", status="in_progress")
    slack.calls.clear()

    submit(client, team, [task], to="blocked", note="Drawing not received")

    [message] = [c for c in slack.threads if "by standup submit" in c["text"]]
    assert message["text"] == "Task moved In Progress → Blocked by standup submit\nReason: Drawing not received"


# ---- the managers' digest ----

def test_one_submit_gives_the_manager_one_digest_with_a_button_for_each_task(client, db, team, slack):
    tasks = [make_task(db, client_directory(db, client), team, name) for name in ("First", "Second")]
    slack.calls.clear()

    submit(client, team, tasks, to="review")

    [digest] = slack.digests
    assert digest["channel"] == "DUASHA123456"  # the manager who assigned and runs the team; never the one who moved them
    assert "updated 2 tasks from the standup" in digest["text"]
    buttons = [b["accessory"] for b in digest["blocks"] if b.get("accessory")]
    notices = {n.task_id: n for n in db.scalars(select(Notification))}
    assert [b["url"] for b in buttons] == [f"https://board.example.test/tasks/{t.id}?tab=comments&n={notices[t.id].id}" for t in tasks]
    assert [b["action_id"] for b in buttons] == [blocks.NOTIFICATION_MARK_READ_ACTION] * 2
    assert [b["value"] for b in buttons] == [str(notices[t.id].id) for t in tasks]
    rows = pending_rows(db)
    assert {(r.status, r.message_ts, r.dm_channel) for r in rows} == {("sent", "digest-ts", "DUASHA123456")}
    assert len(rows) == 2


def test_the_person_who_moved_the_tasks_gets_no_digest(client, db, team, slack):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()

    submit(client, team, [task])

    assert all(c["channel"] != "DURAVI123456" for c in slack.digests)


def test_clicking_open_task_marks_that_notification_read(client, db, team, slack):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()
    submit(client, team, [task])
    button = next(b["accessory"] for b in slack.digests[0]["blocks"] if b.get("accessory"))

    interactions.mark_notification_read("UASHA123456", button["value"])  # what the listener runs for the button's action

    db.expire_all()
    assert db.get(Notification, uuid.UUID(button["value"])).read_at is not None


def test_send_pending_leaves_standup_notifications_to_the_digest(client, db, team, slack, monkeypatch):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()
    monkeypatch.setattr(notification_dm, "send_standup_digest", lambda actor_id: None)  # hold the digest back

    submit(client, team, [task])
    notification_dm.send_pending(uuid.UUID(team["team"]["id"]))

    assert slack.digests == [] and [r.status for r in pending_rows(db)] == ["pending"]  # not sent one by one
    REAL_SEND_DIGEST(team["ravi"].id)
    assert len(slack.digests) == 1 and [r.status for r in pending_rows(db)] == ["sent"]


def test_a_failed_digest_stays_pending_and_the_next_try_sends_it(client, db, team, slack, monkeypatch):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()
    slack.fail_digest = True

    submit(client, team, [task])  # Slack refuses

    [row] = pending_rows(db)
    assert (row.status, row.attempts) == ("pending", 1) and "test_failure" in row.last_error
    slack.fail_digest = False
    REAL_SEND_DIGEST(team["ravi"].id)
    [row] = pending_rows(db)
    assert (row.status, row.message_ts) == ("sent", "digest-ts")


def test_a_digest_that_keeps_failing_is_given_up_on_after_the_attempt_limit(client, db, team, slack):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.fail_digest = True

    submit(client, team, [task])  # attempt 1
    for _ in range(notification_dm.MAX_ATTEMPTS - 1):
        REAL_SEND_DIGEST(team["ravi"].id)

    [row] = pending_rows(db)
    assert (row.status, row.attempts) == ("failed", notification_dm.MAX_ATTEMPTS)
    slack.fail_digest = False
    slack.calls.clear()
    REAL_SEND_DIGEST(team["ravi"].id)
    assert slack.digests == []  # a failed row is not tried again


def test_a_manager_who_is_no_longer_active_is_marked_failed_not_retried(client, db, team, slack, monkeypatch):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()
    monkeypatch.setattr(notification_dm, "send_standup_digest", lambda actor_id: None)
    submit(client, team, [task])
    team["asha"].active = False
    db.commit()

    REAL_SEND_DIGEST(team["ravi"].id)

    [row] = pending_rows(db)
    assert row.status == "failed" and "no longer available" in row.last_error and slack.digests == []


def test_nothing_is_sent_when_slack_is_not_set_up(client, db, team, slack, monkeypatch):
    task = make_task(db, client_directory(db, client), team, "Wiring")
    slack.calls.clear()
    monkeypatch.setattr(settings, "slack_bot_token", "")

    res = submit(client, team, [task])

    assert res.json()["results"][0]["ok"] is True and slack.calls == []  # the move itself still works


# ---- the message builders (no database) ----

def person(name="Ravi", slack_id="URAVI123456"):
    return SimpleNamespace(name=name, slack_user_id=slack_id)


def item(n, title="Wiring", old="todo", new="review", note=None):
    return (SimpleNamespace(number=n, title=title, id=uuid.uuid4()), "NPI", old, new, note, f"https://x.test/t/{n}", uuid.uuid4())


def test_digest_wording_for_one_task_and_for_many():
    one_text, one = blocks.standup_digest_notification(person(), [item(1)])
    assert one_text == "Ravi updated 1 task from the standup" and "To Do → Review" in str(one)
    many_text, _ = blocks.standup_digest_notification(person(), [item(1), item(2)])
    assert many_text == "Ravi updated 2 tasks from the standup"


def test_digest_shows_the_reason_and_escapes_text_from_people():
    _, content = blocks.standup_digest_notification(person(), [item(1, title="A <b>&</b> B", new="blocked", note="Waiting on <vendor>")])
    text = str(content)
    assert "A &lt;b&gt;&amp;&lt;/b&gt; B" in text and "Waiting on &lt;vendor&gt;" in text and "<b>" not in text


def test_a_huge_submit_lists_the_first_tasks_and_counts_the_rest():
    over = blocks.DIGEST_MAX_TASKS + 5
    _, content = blocks.standup_digest_notification(person(), [item(n) for n in range(over)])
    assert len([b for b in content if b.get("accessory")]) == blocks.DIGEST_MAX_TASKS
    assert content[-1]["elements"][0]["text"] == "and 5 more"
    assert len(content) <= 50  # well inside Slack's block limit


@pytest.mark.parametrize(
    "old, new, note, text",
    [
        ("todo", "in_progress", None, "Task moved To Do → In Progress by standup submit"),
        ("in_progress", "blocked", "Vendor late", "Task moved In Progress → Blocked by standup submit\nReason: Vendor late"),
        (None, "review", "  ", "Task moved Unknown → Review by standup submit"),
    ],
)
def test_standup_move_line(old, new, note, text):
    fallback, content = blocks.standup_move_line(old, new, note)
    assert fallback == text
    assert "".join(e["text"] for e in content[0]["elements"][0]["elements"]) == text


def client_directory(db, api):
    """The `directory` fixture, built here so the tests above keep their short argument lists."""
    return Directory(db, api)
