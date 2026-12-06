"""What the database itself enforces, written to directly so the API's own checks cannot help.

Every refusal is asserted by constraint name, so a test cannot pass because of some other, unrelated error.
"""
import itertools

import pytest
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError

from models import AccessAuditLog, Notification, Person, SlackNotificationDm, Task, TaskActivity, Team, TeamLead

_counter = itertools.count(1)


def make_person(**overrides) -> Person:
    n = next(_counter)
    fields = {"slack_user_id": f"D{n:04d}", "email": f"db{n}@atimotors.com", "name": f"Db {n}"}
    return Person(**{**fields, **overrides})


def refused(db, constraint: str, *rows):
    """Adding these rows must be refused by the named constraint; the session is left usable."""
    with pytest.raises(IntegrityError, match=constraint):
        db.add_all(rows)
        db.commit()
    db.rollback()


# ---- uniqueness ----

def test_two_people_cannot_share_an_email_or_a_slack_id(db):
    db.add(make_person(slack_user_id="D-one", email="same@atimotors.com"))
    db.commit()

    refused(db, "people_email_key", make_person(email="same@atimotors.com"))
    refused(db, "people_slack_user_id_key", make_person(slack_user_id="D-one"))


def test_team_names_are_unique_ignoring_case(db):
    db.add(Team(name="NPI"))
    db.commit()

    refused(db, "uq_teams_name_lower", Team(name="npi"))


def test_team_slugs_are_unique_and_a_deleted_slug_can_be_reused(db):
    db.add(Team(name="A B"))
    db.commit()

    refused(db, "uq_teams_slug", Team(name="A-B"))
    db.execute(text("UPDATE teams SET is_deleted = true, deleted_at = now() WHERE name = 'A B'"))
    db.add(Team(name="A-B"))
    db.commit()


def test_a_person_cannot_manage_two_teams(db):
    manager = make_person()
    db.add(manager)
    db.commit()
    db.add(Team(name="NPI", manager_id=manager.id))
    db.commit()

    refused(db, "uq_teams_manager_id", Team(name="QA", manager_id=manager.id))


def test_a_deleted_team_frees_its_name_and_its_manager(db):
    manager = make_person()
    db.add(manager)
    db.commit()
    db.add(Team(name="NPI", manager_id=manager.id, is_deleted=True, deleted_at=func.now()))
    db.commit()

    db.add(Team(name="npi", manager_id=manager.id))
    db.commit()


def test_a_team_lead_row_is_unique_per_person_and_team(db):
    lead = make_person(role="next_level")
    team = Team(name="NPI")
    db.add_all([lead, team])
    db.commit()
    db.add(TeamLead(person_id=lead.id, team_id=team.id))
    db.commit()

    refused(db, "team_leads_pkey", TeamLead(person_id=lead.id, team_id=team.id))


def test_a_recipient_gets_at_most_one_notification_per_activity(db):
    task, person = make_task(db)
    activity = TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", source="slack", note="Reply")
    db.add(activity)
    db.commit()

    db.add(Notification(recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind="reply"))
    db.commit()
    refused(db, "uq_notifications_recipient_activity", Notification(
        recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind="reply"
    ))


def test_notifications_require_a_supported_kind_and_existing_rows(db):
    task, person = make_task(db)
    activity = TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", source="slack", note="Reply")
    db.add(activity)
    db.commit()

    refused(db, "ck_notifications_kind", Notification(
        recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind="reassignment"
    ))
    ghost = "00000000-0000-0000-0000-000000000000"
    refused(db, "notifications_recipient_id_fkey", Notification(
        recipient_id=ghost, task_id=task.id, activity_id=activity.id, kind="reply"
    ))


def test_notifications_have_database_id_and_created_at_defaults(db):
    task, person = make_task(db)
    activity = TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", source="slack", note="Reply")
    db.add(activity)
    db.commit()

    row = db.execute(text(
        "INSERT INTO notifications (recipient_id, task_id, activity_id, kind) "
        "VALUES (:person, :task, :activity, 'reply') RETURNING id, created_at, read_at"
    ), {"person": person.id, "task": task.id, "activity": activity.id}).one()
    assert row.id is not None and row.created_at is not None and row.read_at is None
    db.rollback()


def test_notifications_allow_status_updates_and_reject_other_kinds(db):
    task, person = make_task(db)
    activity = TaskActivity(task_id=task.id, actor_id=person.id, kind="status", old_value="todo", new_value="review")
    db.add(activity)
    db.commit()
    db.add(Notification(recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind="status"))
    db.commit()

    activity2 = TaskActivity(task_id=task.id, actor_id=person.id, kind="status", old_value="todo", new_value="blocked")
    db.add(activity2)
    db.commit()
    refused(db, "ck_notifications_kind", Notification(recipient_id=person.id, task_id=task.id, activity_id=activity2.id, kind="comment"))


def test_slack_notification_delivery_is_unique_and_has_a_valid_state(db):
    task, person = make_task(db)
    activity = TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", source="slack", note="Reply")
    db.add(activity)
    db.commit()
    notification = Notification(recipient_id=person.id, task_id=task.id, activity_id=activity.id, kind="reply")
    db.add(notification)
    db.commit()

    db.add(SlackNotificationDm(notification_id=notification.id))
    db.commit()
    refused(db, "slack_notification_dms_notification_id_key", SlackNotificationDm(notification_id=notification.id))
    activity2 = TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", source="slack", note="Another reply")
    db.add(activity2)
    db.commit()
    notification2 = Notification(recipient_id=person.id, task_id=task.id, activity_id=activity2.id, kind="reply")
    db.add(notification2)
    db.commit()
    refused(db, "ck_slack_notification_dms_status", SlackNotificationDm(notification_id=notification2.id, status="queued"))


@pytest.mark.parametrize("table", ["teams", "tasks", "task_suggestions", "team_leads"])
def test_the_deleted_flag_and_its_timestamp_must_agree(db, table):
    person, team = make_person(), Team(name="Parent")
    db.add_all([person, team])
    db.commit()
    ids = {"person": str(person.id), "team": str(team.id)}
    # Each row is valid except for the flag set without a timestamp.
    inserts = {
        "teams": "INSERT INTO teams (name, slug, is_deleted) VALUES ('Flagged', 'flagged', true)",
        "tasks": "INSERT INTO tasks (team_id, title, is_deleted) VALUES (:team, 'Flagged', true)",
        "team_leads": "INSERT INTO team_leads (person_id, team_id, is_deleted) VALUES (:person, :team, true)",
        "task_suggestions": (
            "INSERT INTO task_suggestions (team_id, person_id, source_submission_id, standup_date, title, title_key, "
            "description, kind, priority, evidence_quote, model, prompt_hash, is_deleted) VALUES (:team, :person, 1, "
            "current_date, 't', 't', 'd', 'new', 'low', 'q', 'm', 'h', true)"
        ),
    }
    with pytest.raises(IntegrityError, match=f"ck_{table}_deleted_in_step"):
        db.execute(text(inserts[table]), ids)
    db.rollback()


def test_a_team_cannot_have_two_manager_role_people(db):
    team = Team(name="NPI")
    db.add(team)
    db.commit()
    db.add(make_person(role="manager", team_id=team.id))
    db.commit()

    refused(db, "uq_people_one_manager_per_team", make_person(role="manager", team_id=team.id))
    # Plain members are unlimited, and a manager of a different team is fine.
    db.add_all([make_person(team_id=team.id), make_person(team_id=team.id)])
    db.commit()


# ---- value rules ----

def test_email_must_be_lowercase(db):
    refused(db, "ck_people_email_lower", make_person(email="Mixed.Case@atimotors.com"))


def test_role_must_be_member_manager_or_next_level(db):
    refused(db, "ck_people_role", make_person(role="admin"))
    refused(db, "ck_people_role", make_person(role="boss"))
    db.add(make_person(role="next_level"))
    db.commit()


def test_a_next_level_manager_cannot_sit_on_a_team(db):
    team = Team(name="NPI")
    db.add(team)
    db.commit()

    refused(db, "ck_people_next_level_no_team", make_person(role="next_level", team_id=team.id))


@pytest.mark.parametrize("column", ["slack_user_id", "email", "name", "role", "is_admin", "active"])
def test_required_person_columns_cannot_be_null(db, column):
    # Raw SQL on purpose: the ORM would replace an explicit None with the column's Python default.
    values = {"slack_user_id": "N1", "email": "n1@atimotors.com", "name": "N", "role": "member",
              "is_admin": False, "active": True, column: None}
    with pytest.raises(IntegrityError, match=f'null value in column "{column}"'):
        db.execute(text(
            "INSERT INTO people (slack_user_id, email, name, role, is_admin, active) "
            "VALUES (:slack_user_id, :email, :name, :role, :is_admin, :active)"
        ), values)
    db.rollback()


def test_a_team_must_have_a_name(db):
    with pytest.raises(IntegrityError, match='null value in column "name"'):
        db.execute(text("INSERT INTO teams (name, slug) VALUES (NULL, 'unnamed')"))
    db.rollback()


def test_a_team_must_point_at_a_real_person_and_a_person_at_a_real_team(db):
    ghost = "00000000-0000-0000-0000-000000000000"
    refused(db, "teams_manager_id_fkey", Team(name="Ghosted", manager_id=ghost))
    refused(db, "fk_people_team_id", make_person(team_id=ghost))


# ---- defaults ----

def test_the_database_fills_in_the_defaults(db):
    person = db.execute(text(
        "INSERT INTO people (slack_user_id, email, name) VALUES ('RAW1', 'raw1@atimotors.com', 'Raw One') "
        "RETURNING id, role, is_admin, active, team_id, created_at, updated_at"
    )).one()
    team = db.execute(text("INSERT INTO teams (name, slug) VALUES ('Raw Team', 'raw-team') RETURNING id, manager_id, active, created_at")).one()

    assert person.id is not None  # a UUID generated by gen_random_uuid()
    assert (person.role, person.is_admin, person.active, person.team_id) == ("member", False, True, None)
    assert person.created_at is not None and person.updated_at is not None
    assert team.id is not None and team.manager_id is None and team.active is True and team.created_at is not None
    db.rollback()


def test_updated_at_moves_when_the_app_changes_a_person(db):
    person = make_person()
    db.add(person)
    db.commit()
    created = person.updated_at

    person.name = "Renamed"
    db.commit()
    db.refresh(person)

    assert person.updated_at > created


# ---- what happens to related rows on delete ----

def test_deleting_a_team_releases_its_people_but_keeps_them(db):
    team = Team(name="NPI")
    db.add(team)
    db.commit()
    member = make_person(team_id=team.id)
    db.add(member)
    db.commit()

    db.execute(text("DELETE FROM teams WHERE id = :id"), {"id": team.id})
    db.commit()
    db.refresh(member)

    assert member.team_id is None


def test_deleting_a_manager_leaves_the_team_without_one(db):
    manager = make_person()
    db.add(manager)
    db.commit()
    team = Team(name="NPI", manager_id=manager.id)
    db.add(team)
    db.commit()

    db.execute(text("DELETE FROM people WHERE id = :id"), {"id": manager.id})
    db.commit()
    db.refresh(team)

    assert team.manager_id is None


def test_audit_rows_outlive_the_people_and_teams_they_mention(db):
    person, team = make_person(), Team(name="NPI")
    db.add_all([person, team])
    db.commit()
    person_id, team_id = person.id, team.id  # read now: the rows are about to be deleted
    db.add(AccessAuditLog(action="team.create", person_id=person_id, team_id=team_id, actor_id=person_id))
    db.commit()

    db.execute(text("DELETE FROM teams WHERE id = :t"), {"t": team_id})
    db.execute(text("DELETE FROM people WHERE id = :p"), {"p": person_id})
    db.commit()

    row = db.query(AccessAuditLog).one()
    assert (row.person_id, row.team_id, row.actor_id) == (person_id, team_id, person_id)


# ---- tasks ----

def make_task(db) -> tuple[Task, Person]:
    person, team = make_person(), Team(name="NPI")
    db.add_all([person, team])
    db.commit()
    task = Task(team_id=team.id, title="Wire harness", creator_id=person.id, assignee_id=person.id)
    db.add(task)
    db.commit()
    return task, person


def test_a_task_starts_as_a_medium_priority_to_do(db):
    task, _ = make_task(db)

    assert (task.status, task.priority, task.returned_count) == ("todo", "medium", 0)


def test_a_task_refuses_an_unknown_status_or_priority(db):
    task, _ = make_task(db)

    refused(db, "ck_tasks_status", Task(team_id=task.team_id, title="x", status="paused"))
    refused(db, "ck_tasks_priority", Task(team_id=task.team_id, title="x", priority="urgent"))


def test_activity_cannot_be_edited_but_survives_its_actor_leaving(db):
    task, person = make_task(db)
    db.add(TaskActivity(task_id=task.id, actor_id=person.id, kind="comment", note="first"))
    db.commit()

    with pytest.raises(Exception, match="append-only"):
        db.execute(text("UPDATE task_activity SET note = 'changed'"))
    db.rollback()
    db.execute(text("DELETE FROM people WHERE id = :p"), {"p": person.id})
    db.commit()

    row = db.query(TaskActivity).one()
    assert (row.note, row.actor_id) == ("first", None)


def test_deleting_a_team_erases_its_tasks_and_their_activity(db):
    task, _ = make_task(db)
    db.add(TaskActivity(task_id=task.id, kind="created"))
    db.commit()

    db.execute(text("DELETE FROM teams WHERE id = :t"), {"t": task.team_id})
    db.commit()

    assert db.query(Task).count() == 0
    assert db.query(TaskActivity).count() == 0
