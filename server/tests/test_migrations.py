"""The Alembic migrations, run on a scratch database of their own (not the one the other tests use).

The whole suite already builds its schema from the migrations; these tests check the things that only show
when you go the other way: downgrading cleanly, upgrading again, no drift from the models, and a single head.
"""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config import settings
from tests.conftest import BASE_URL

SCRATCH = "workboard_migration_test"
TABLES = {"people", "teams", "access_audit_log", "tasks", "task_activity", "task_activity_attachments", "login_codes", "task_suggestions", "standup_reads", "slack_outbox", "slack_dms", "slack_dm_messages", "team_leads", "notifications", "slack_notification_dms"}
SERVER_DIR = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    config = Config(str(SERVER_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    return config


@pytest.fixture
def scratch(monkeypatch):
    """An empty database, with the app's settings pointed at it for the length of the test."""
    admin = create_engine(BASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {SCRATCH}"))
    url = BASE_URL.set(database=SCRATCH)
    monkeypatch.setattr(settings, "database_url", url.render_as_string(hide_password=False))
    engine = create_engine(url)
    yield engine
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))


def tables(engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def audit_trigger_function_exists(engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.scalar(text("SELECT count(*) FROM pg_proc WHERE proname = 'access_audit_log_refuse_change'")))


def test_there_is_exactly_one_migration_head():
    # Two heads would mean two people branched the history; upgrade would then refuse to run.
    assert len(ScriptDirectory.from_config(alembic_config()).get_heads()) == 1


def test_upgrade_creates_every_table_and_the_audit_trigger(scratch):
    assert tables(scratch) == set()

    command.upgrade(alembic_config(), "head")

    assert tables(scratch) == TABLES | {"alembic_version"}
    assert audit_trigger_function_exists(scratch)


def test_downgrade_removes_everything_it_created(scratch):
    command.upgrade(alembic_config(), "head")

    command.downgrade(alembic_config(), "base")

    assert tables(scratch) == {"alembic_version"}
    assert not audit_trigger_function_exists(scratch)


def test_upgrade_downgrade_upgrade_ends_where_it_started(scratch):
    config = alembic_config()
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    assert tables(scratch) == TABLES | {"alembic_version"}
    with scratch.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM pg_indexes WHERE indexname = 'uq_people_one_manager_per_team'")) == 1


def test_0014_keeps_old_rows_and_downgrade_turns_next_level_people_into_members(scratch):
    config = alembic_config()
    command.upgrade(config, "0013")
    with scratch.begin() as conn:
        conn.execute(text("INSERT INTO people (slack_user_id, email, name, role) VALUES ('S1', 's1@atimotors.com', 'One', 'manager')"))
        conn.execute(text("INSERT INTO teams (name, manager_id) SELECT 'NPI', id FROM people WHERE slack_user_id = 'S1'"))
        conn.execute(text("INSERT INTO tasks (team_id, title) SELECT id, 'Old task' FROM teams"))

    command.upgrade(config, "0014")
    with scratch.begin() as conn:
        # Old rows survive, not deleted; the new role and a lead row work.
        assert conn.execute(text("SELECT is_deleted FROM teams WHERE name = 'NPI'")).scalar() is False
        assert conn.execute(text("SELECT is_deleted FROM tasks WHERE title = 'Old task'")).scalar() is False
        conn.execute(text("INSERT INTO people (slack_user_id, email, name, role) VALUES ('S2', 's2@atimotors.com', 'Two', 'next_level')"))
        conn.execute(text("INSERT INTO team_leads (person_id, team_id) SELECT p.id, t.id FROM people p, teams t WHERE p.slack_user_id = 'S2'"))

    command.downgrade(config, "0013")
    with scratch.connect() as conn:
        assert conn.execute(text("SELECT role FROM people WHERE slack_user_id = 'S2'")).scalar() == "member"
        assert conn.execute(text("SELECT count(*) FROM tasks")).scalar() == 1
    assert "team_leads" not in tables(scratch)


def test_0015_fills_team_slugs_for_existing_rows(scratch):
    config = alembic_config()
    command.upgrade(config, "0014")
    with scratch.begin() as conn:
        conn.execute(text("INSERT INTO teams (name) VALUES ('NPI Team!')"))

    command.upgrade(config, "0015")
    with scratch.connect() as conn:
        assert conn.execute(text("SELECT slug FROM teams WHERE name = 'NPI Team!' ")).scalar() == "npi-team"


def test_0015_stops_and_names_existing_live_slug_collisions(scratch):
    config = alembic_config()
    command.upgrade(config, "0014")
    with scratch.begin() as conn:
        conn.execute(text("INSERT INTO teams (name) VALUES ('A B'), ('A-B')"))

    with pytest.raises(RuntimeError) as error:
        command.upgrade(config, "0015")

    assert "Live teams share a slug" in str(error.value)
    assert "A B" in str(error.value) and "A-B" in str(error.value)


def test_upgrading_twice_is_a_harmless_no_op(scratch):
    config = alembic_config()
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    assert tables(scratch) == TABLES | {"alembic_version"}


def test_the_models_and_the_migrations_agree(scratch):
    """The same check as `alembic check`: autogenerate would find nothing to add, drop or change."""
    command.upgrade(alembic_config(), "head")
    command.check(alembic_config())  # raises if the models and the migrated schema differ


def test_0023_allows_standup_entries_and_downgrade_keeps_them_as_slack_entries(scratch):
    """The standup bot's moves are timeline entries with source 'standup'. Going back must keep them (as 'slack', the
    nearest old value) even though task_activity refuses UPDATE for everything but actor_id."""
    config = alembic_config()
    command.upgrade(config, "0022")
    with scratch.begin() as conn:
        conn.execute(text("INSERT INTO people (slack_user_id, email, name, role) VALUES ('S1', 's1@atimotors.com', 'One', 'manager')"))
        conn.execute(text("INSERT INTO teams (name, slug, manager_id) SELECT 'NPI', 'npi', id FROM people"))
        conn.execute(text("INSERT INTO tasks (team_id, title) SELECT id, 'Old task' FROM teams"))
    insert = text("INSERT INTO task_activity (task_id, kind, source, note) SELECT id, 'status', :source, 'n' FROM tasks")
    with pytest.raises(IntegrityError):  # before 0023 the constraint does not know 'standup'
        with scratch.begin() as conn:
            conn.execute(insert, {"source": "standup"})

    command.upgrade(config, "0023")
    with scratch.begin() as conn:
        conn.execute(insert, {"source": "standup"})
        conn.execute(insert, {"source": "workboard"})
    with pytest.raises(IntegrityError):  # and nothing else gets in
        with scratch.begin() as conn:
            conn.execute(insert, {"source": "bogus"})

    command.downgrade(config, "0022")
    with scratch.connect() as conn:
        rows = conn.execute(text("SELECT source FROM task_activity ORDER BY source")).scalars().all()
        assert rows == ["slack", "workboard"]  # kept, the standup one relabelled
        # the append-only guard is back in force after the downgrade
        with pytest.raises(DBAPIError):
            conn.execute(text("UPDATE task_activity SET note = 'changed'"))


def test_the_drift_check_really_does_catch_a_difference(scratch):
    """Guards the test above: a schema edited by hand must make the check fail, or it proves nothing."""
    command.upgrade(alembic_config(), "head")
    with scratch.begin() as conn:
        conn.execute(text("ALTER TABLE people ADD COLUMN sneaked_in text"))

    with pytest.raises(CommandError, match="New upgrade operations detected"):
        command.check(alembic_config())
