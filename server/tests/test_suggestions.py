"""What a manager does with suggestions (edit, reject, restore, add to the board, expiry) and the list the page reads.
Suggestions are stored directly; the standup database is a fake. People and work are made up."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from core.config import settings
from core.exceptions import AppError
from models import Person, Task, TaskActivity, TaskSuggestion, Team
from standups.llm import extract
from standups.services import queries, suggestions as service, sync
from standups.standup_db import reader
from tests.conftest import make_team
from tasks.services import commands as task_commands

TODAY = date.today()
LONG_AGO = datetime.now(timezone.utc) - timedelta(days=4)


@pytest.fixture
def world(directory, admin):
    asha, ravi = directory.person("Asha"), directory.person("Ravi")
    team = make_team(directory, admin, "NPI", asha)
    directory.call(asha, "POST", f"/teams/{team['id']}/members", json={"person_id": str(ravi.id)})
    return {"asha": asha, "ravi": ravi, "admin": admin, "team_id": uuid.UUID(team["id"]), "directory": directory}


@pytest.fixture
def make(db, world):
    count = {"n": 0}

    def _make(title=None, person=None, **over):
        count["n"] += 1
        title = title or f"Task number {count['n']} about something unique{count['n']}"
        values = dict(
            team_id=world["team_id"], person_id=(person or world["ravi"]).id, source_submission_id=1, standup_date=TODAY,
            title=title, title_key=extract.norm(title), description="It is done.", kind="new", priority="medium",
            evidence_quote="a line from the standup", model="m", prompt_hash="h", due_at=TODAY + timedelta(days=3),
        )
        s = TaskSuggestion(**{**values, **over})
        db.add(s)
        db.commit()
        return s
    return _make


def refetch(db, s):
    db.refresh(s)
    return s


# ---- edit ----

def test_editing_a_pending_suggestion_changes_it_and_a_new_date_is_no_longer_the_default(db, world, make):
    s = make(due_is_default=True)
    due = TODAY + timedelta(days=6)

    service.edit_suggestion(db, world["asha"], s.id, {
        "title": "  Build the weld jig  ", "description": "Jig built.", "priority": "high", "person_id": world["asha"].id, "due_at": due,
    })

    s = refetch(db, s)
    assert (s.title, s.title_key, s.description, s.priority, s.person_id) == (
        "Build the weld jig", "build the weld jig", "Jig built.", "high", world["asha"].id)
    assert (s.due_at, s.due_is_default) == (due, False)


@pytest.mark.parametrize("changes,code", [
    ({"title": "   "}, "invalid_title"),
    ({"description": ""}, "invalid_description"),
    ({"priority": "urgent"}, "invalid_priority"),
    ({"person_id": uuid.uuid4()}, "invalid_assignee"),
])
def test_an_invalid_edit_is_refused_and_changes_nothing(db, world, make, changes, code):
    s = make()

    with pytest.raises(AppError) as err:
        service.edit_suggestion(db, world["asha"], s.id, changes)

    assert (err.value.code, err.value.status_code) == (code, 422)
    assert refetch(db, s).title == s.title


def test_an_admin_may_change_suggestions_on_any_team(db, world, make):
    s = make()

    service.reject_suggestion(db, world["admin"], s.id)
    assert refetch(db, s).state == "rejected"
    service.restore_suggestion(db, world["admin"], s.id)
    service.edit_suggestion(db, world["admin"], s.id, {"priority": "low"})

    assert (refetch(db, s).state, s.priority) == ("pending", "low")


def test_only_the_teams_manager_lead_or_an_admin_may_change_suggestions(db, world, make, directory):
    s = make()
    outsider = directory.person("Zoe")
    make_team(directory, world["admin"], "QA", outsider)

    for actor in (world["ravi"], outsider):
        for call in (service.reject_suggestion, service.restore_suggestion):
            with pytest.raises(AppError) as err:
                call(db, actor, s.id)
            assert err.value.status_code == 403
        with pytest.raises(AppError) as err:
            service.edit_suggestion(db, actor, s.id, {"priority": "low"})
        assert err.value.status_code == 403
        with pytest.raises(AppError) as err:
            service.add_to_board(db, actor, world["team_id"], [s.id])
        assert err.value.status_code == 403


def test_an_unknown_suggestion_is_a_404(db, world):
    with pytest.raises(AppError) as err:
        service.reject_suggestion(db, world["asha"], uuid.uuid4())
    assert (err.value.code, err.value.status_code) == ("suggestion_not_found", 404)


# ---- reject and restore ----

def test_a_rejected_suggestion_can_be_restored_for_three_days(db, world, make):
    fresh, old = make(), make()

    service.reject_suggestion(db, world["asha"], fresh.id)
    service.reject_suggestion(db, world["asha"], old.id)
    old.state_at = LONG_AGO
    db.commit()

    assert refetch(db, fresh).state == "rejected"
    service.restore_suggestion(db, world["asha"], fresh.id)
    assert refetch(db, fresh).state == "pending"
    with pytest.raises(AppError) as err:
        service.restore_suggestion(db, world["asha"], old.id)
    assert (err.value.code, err.value.status_code) == ("not_restorable", 409)


def test_a_rejected_suggestion_cannot_be_edited_or_rejected_again(db, world, make):
    s = make()
    service.reject_suggestion(db, world["asha"], s.id)

    for call in (lambda: service.reject_suggestion(db, world["asha"], s.id),
                 lambda: service.edit_suggestion(db, world["asha"], s.id, {"priority": "low"})):
        with pytest.raises(AppError) as err:
            call()
        assert err.value.code == "suggestion_not_pending"


# ---- add to the board ----

def test_a_suggestion_without_a_due_date_cannot_be_added_and_nothing_is_created(db, world, make):
    dated = make("Design weld jig")
    undated = make("Order bracket samples", due_at=None)

    with pytest.raises(AppError) as err:
        service.add_to_board(db, world["asha"], world["team_id"], [dated.id, undated.id])

    assert (err.value.code, err.value.status_code) == ("due_date_required", 422)
    assert "Order bracket samples" in err.value.message
    assert db.scalar(select(func.count()).select_from(Task)) == 0
    assert refetch(db, dated).state == "pending" and refetch(db, undated).state == "pending"  # the dated one was not added either


def test_the_manager_can_give_the_missing_due_date_while_adding_and_it_is_kept(db, world, make):
    undated = make("Order bracket samples", due_at=None, due_is_default=True)
    due = TODAY + timedelta(days=6)

    service.add_to_board(db, world["asha"], world["team_id"], [undated.id], {undated.id: due})

    task = db.scalar(select(Task))
    assert task.due_at == due and task.title == "Order bracket samples"
    kept = refetch(db, undated)
    assert (kept.state, kept.due_at, kept.due_is_default) == ("approved", due, False)  # the manager's own date, not a default


def test_the_manager_can_change_a_date_a_suggestion_already_has_while_adding(db, world, make):
    s = make("Design weld jig", due_at=TODAY + timedelta(days=3))
    later = TODAY + timedelta(days=9)

    service.add_to_board(db, world["asha"], world["team_id"], [s.id], {s.id: later})

    assert db.scalar(select(Task)).due_at == later


def test_a_date_given_for_a_suggestion_that_is_not_being_added_is_refused(db, world, make):
    added, other = make("Design weld jig"), make("Order bracket samples")

    with pytest.raises(AppError) as err:
        service.add_to_board(db, world["asha"], world["team_id"], [added.id], {other.id: TODAY + timedelta(days=2)})

    assert (err.value.code, err.value.status_code) == ("invalid_due_dates", 422)
    assert db.scalar(select(func.count()).select_from(Task)) == 0


def test_a_date_given_while_adding_still_may_not_be_in_the_past(db, world, make):
    undated = make("Order bracket samples", due_at=None)

    with pytest.raises(AppError) as err:
        service.add_to_board(db, world["asha"], world["team_id"], [undated.id], {undated.id: TODAY - timedelta(days=1)})

    assert err.value.code == "due_date_past" and "Order bracket samples" in err.value.message
    assert db.scalar(select(func.count()).select_from(Task)) == 0

def test_adding_creates_a_task_for_each_suggestion_assigned_to_its_person(db, world, make):
    one = make("Design weld jig", priority="high", subtasks=["table", "mounting plate"], start_at=TODAY)
    two = make("Order bracket samples", person=world["asha"])

    service.add_to_board(db, world["asha"], world["team_id"], [one.id, two.id, one.id])  # a repeated id counts once

    tasks = {t.title: t for t in db.scalars(select(Task))}
    assert set(tasks) == {"Design weld jig", "Order bracket samples"}
    jig = tasks["Design weld jig"]
    assert (jig.assignee_id, jig.priority, jig.status, jig.creator_id, jig.start_at) == (world["ravi"].id, "high", "todo", world["asha"].id, TODAY)
    assert jig.description == "It is done.\n\nParts:\n- table\n- mounting plate"
    assert tasks["Order bracket samples"].assignee_id == world["asha"].id
    assert db.scalar(select(func.count()).select_from(TaskActivity)) == 2  # each task has its "created" entry
    assert [(refetch(db, s).state, s.task_id) for s in (one, two)] == [("approved", jig.id), ("approved", tasks["Order bracket samples"].id)]


def test_an_approved_suggestion_follows_its_task_when_reassigned(db, world, make):
    suggestion = make("Design weld jig")
    service.add_to_board(db, world["asha"], world["team_id"], [suggestion.id])
    task_id = suggestion.task_id

    task_commands.update_task(db, world["asha"], task_id, {"assignee_id": world["asha"].id})

    db.refresh(suggestion)
    assert suggestion.person_id == world["asha"].id
    assert suggestion.team_id == world["team_id"] and suggestion.task_id == task_id


def test_pending_and_rejected_suggestions_move_with_a_person(db, world, make, directory):
    pending = make("Pending from standup")
    rejected = make("Rejected from standup", state="rejected")
    approved = make("Approved from standup", state="approved")
    qa = make_team(directory, world["admin"], "QA", directory.person("Zoe"))
    new_team_id = uuid.UUID(qa["id"])

    service.move_person_suggestions(db, world["ravi"].id, new_team_id)
    db.commit()

    for suggestion in (pending, rejected):
        db.refresh(suggestion)
        assert suggestion.team_id == new_team_id
    db.refresh(approved)
    assert approved.team_id == world["team_id"]


def test_suggestion_move_drops_a_duplicate_already_on_the_new_team(db, world, make, directory):
    original = make("Same standup task")
    qa = make_team(directory, world["admin"], "QA", directory.person("Zoe"))
    existing = make("Same standup task", team_id=uuid.UUID(qa["id"]))

    service.move_person_suggestions(db, world["ravi"].id, uuid.UUID(qa["id"]))

    assert db.get(TaskSuggestion, original.id) is None
    assert db.get(TaskSuggestion, existing.id) is not None


def test_pending_and_rejected_suggestions_are_removed_when_a_person_leaves(db, world, make):
    pending = make("Pending from standup")
    rejected = make("Rejected from standup", state="rejected")
    approved = make("Approved from standup", state="approved")

    service.move_person_suggestions(db, world["ravi"].id, None)
    db.commit()

    assert db.get(TaskSuggestion, pending.id) is None
    assert db.get(TaskSuggestion, rejected.id) is None
    assert db.get(TaskSuggestion, approved.id) is not None


def test_adding_is_all_or_nothing(db, world, make):
    good = make("Design weld jig")
    stale = make("Order bracket samples", due_at=TODAY - timedelta(days=2))  # a task cannot be due in the past

    with pytest.raises(AppError) as err:
        service.add_to_board(db, world["asha"], world["team_id"], [good.id, stale.id])

    assert "Order bracket samples" in err.value.message
    assert db.scalar(select(func.count()).select_from(Task)) == 0
    assert [refetch(db, s).state for s in (good, stale)] == ["pending", "pending"]

    service.edit_suggestion(db, world["asha"], stale.id, {"due_at": TODAY + timedelta(days=1)})
    service.add_to_board(db, world["asha"], world["team_id"], [good.id, stale.id])
    assert db.scalar(select(func.count()).select_from(Task)) == 2


def test_a_start_date_after_the_due_date_is_dropped_not_refused(db, world, make):
    s = make("Design weld jig", start_at=TODAY + timedelta(days=5), due_at=TODAY + timedelta(days=2))

    service.add_to_board(db, world["asha"], world["team_id"], [s.id])

    assert db.scalar(select(Task.start_at)) is None


def test_adding_refuses_what_is_gone_or_already_done_or_another_teams(db, world, make, directory):
    added, rejected = make(), make()
    service.add_to_board(db, world["asha"], world["team_id"], [added.id])
    service.reject_suggestion(db, world["asha"], rejected.id)
    zoe = directory.person("Zoe")
    qa = make_team(directory, world["admin"], "QA", zoe)

    for ids in ([added.id], [rejected.id]):
        with pytest.raises(AppError) as err:
            service.add_to_board(db, world["asha"], world["team_id"], ids)
        assert (err.value.code, err.value.status_code) == ("suggestion_not_pending", 409)
    for actor, team_id, ids in ((world["asha"], world["team_id"], [uuid.uuid4()]), (zoe, uuid.UUID(qa["id"]), [added.id])):
        with pytest.raises(AppError) as err:
            service.add_to_board(db, actor, team_id, ids)
        assert (err.value.code, err.value.status_code) == ("suggestion_not_found", 404)


# ---- expiry ----

def test_old_pending_and_rejected_suggestions_are_removed_but_approved_and_fresh_ones_stay(db, world, make):
    make(state="pending", state_at=LONG_AGO)
    make(state="rejected", state_at=LONG_AGO)
    old_approved, fresh = make(state="approved", state_at=LONG_AGO), make()
    kept = {old_approved.id, fresh.id}

    service.expire(db, world["team_id"])

    assert {s.id for s in db.scalars(select(TaskSuggestion))} == kept


# ---- the list the page reads ----

def submission(person, day=TODAY, this_week="- Start the weld jig design"):
    return reader.Submission(
        id=1, standup_date=day, person_name=person.name, email=person.email, slack_user_id=None, last_week="- done",
        this_week=this_week, blockers=None, combined=None, raw_content="raw", is_late_reply=False, source="bot",
    )


def test_the_list_has_each_person_with_their_latest_standup_and_recent_suggestions(db, world, make, monkeypatch):
    monkeypatch.setattr(queries.reader, "list_submissions_for", lambda slack_ids, emails, since: [
        submission(world["ravi"], TODAY - timedelta(days=7)), submission(world["ravi"], TODAY, "- newer"),
    ])
    older = make("Old standup task", person=world["ravi"], standup_date=TODAY - timedelta(days=7))
    old_approved = make("Old added task", person=world["ravi"], standup_date=TODAY - timedelta(days=7), state="approved")
    mine = make(person=world["ravi"])
    make(person=world["ravi"], state="rejected", state_at=LONG_AGO)  # too old to show

    page = queries.list_for_team(db, world["asha"], world["team_id"])
    entries = page.people

    by_name = {e.person.name: e for e in entries}
    assert page.standup_problem is None
    assert [e.person.name for e in entries] == ["Asha", "Ravi"]  # the manager first
    assert by_name["Asha"].standup is None and by_name["Asha"].suggestions == []  # posted nothing
    assert by_name["Ravi"].standup.this_week == "- newer"
    assert [s.id for s in by_name["Ravi"].suggestions] == [mine.id]
    assert older.id not in [s.id for s in by_name["Ravi"].suggestions]
    assert old_approved.id not in [s.id for s in by_name["Ravi"].suggestions]


def test_a_successful_current_week_sync_hides_old_cards_when_someone_did_not_post(db, world, make, monkeypatch):
    older = make("Old standup task", person=world["ravi"], standup_date=TODAY - timedelta(days=7))
    old_approved = make("Old added task", person=world["ravi"], standup_date=TODAY - timedelta(days=7), state="approved")
    monkeypatch.setattr(queries.reader, "list_submissions_for", lambda slack_ids, emails, since: [])

    before_sync = queries.list_for_team(db, world["asha"], world["team_id"])
    ravi_before = next(e for e in before_sync.people if e.person.id == world["ravi"].id)
    assert {s.id for s in ravi_before.suggestions} == {older.id, old_approved.id}

    team = db.get(Team, world["team_id"])
    team.standup_synced_at = datetime.now(timezone.utc)
    db.commit()

    after_sync = queries.list_for_team(db, world["asha"], world["team_id"])
    ravi_after = next(e for e in after_sync.people if e.person.id == world["ravi"].id)
    assert ravi_after.standup is None and ravi_after.suggestions == []
    assert db.get(TaskSuggestion, older.id) is not None and db.get(TaskSuggestion, old_approved.id) is not None


def test_the_list_still_works_when_the_standup_database_is_not_set_up(db, world, make):
    make()  # no fake reader: the real one answers 501 standups_not_configured, which the list absorbs

    page = queries.list_for_team(db, world["asha"], world["team_id"])

    assert page.standup_problem == "not_configured"
    assert all(e.standup is None for e in page.people) and sum(len(e.suggestions) for e in page.people) == 1


def test_the_list_still_works_when_the_standup_database_cannot_be_opened(db, world, make, monkeypatch, tmp_path):
    make()
    monkeypatch.setattr(settings, "standup_db_url", f"sqlite:///{tmp_path / 'missing' / 'standup.db'}")  # a folder that is not there
    reader._engine.cache_clear()
    try:
        page = queries.list_for_team(db, world["asha"], world["team_id"])
    finally:
        reader._engine.cache_clear()

    assert page.standup_problem == "unreadable"  # not a 500, and not mistaken for "nobody posted"
    assert all(e.standup is None for e in page.people) and sum(len(e.suggestions) for e in page.people) == 1


def test_no_posts_by_team_members_are_reported(db, world, make, monkeypatch):
    monkeypatch.setattr(queries.reader, "list_submissions_for", lambda slack_ids, emails, since: [])

    page = queries.list_for_team(db, world["asha"], world["team_id"])

    assert page.standup_problem == "no_posts" and all(e.standup is None for e in page.people)


def test_no_standup_channel_does_not_stop_reading_team_members(db, world, make, monkeypatch):
    team = db.get(Team, world["team_id"])
    team.standup_channel_id = None
    db.commit()
    monkeypatch.setattr(queries.reader, "list_submissions_for", lambda slack_ids, emails, since: [])

    page = queries.list_for_team(db, world["asha"], world["team_id"])
    assert page.standup_problem == "no_posts" and all(e.standup is None for e in page.people)


def test_who_may_read_the_list(db, world, directory):
    zoe = directory.person("Zoe")
    make_team(directory, world["admin"], "QA", zoe)

    assert len(queries.list_for_team(db, world["admin"], world["team_id"]).people) == 2  # an admin reads any team
    for actor in (zoe, world["ravi"]):
        with pytest.raises(AppError) as err:
            queries.list_for_team(db, actor, world["team_id"])
        assert err.value.status_code == 403


def test_last_synced_is_none_until_the_whole_team_is_read_and_is_set_even_when_no_standup_is_found(db, world, monkeypatch):
    monkeypatch.setattr(sync.reader, "list_submissions_for", lambda slack_ids, emails, since: [])  # nobody posted
    assert queries.last_synced(db, world["team_id"]) is None

    sync.suggest_team(db, world["asha"], world["team_id"], world["ravi"].id)  # one person only: says nothing about the team
    assert queries.last_synced(db, world["team_id"]) is None

    sync.sync_team_scheduled(db, world["team_id"])  # the whole team, and nothing was found
    assert queries.last_synced(db, world["team_id"]) is not None
