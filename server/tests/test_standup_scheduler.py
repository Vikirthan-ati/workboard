"""The scheduled standup sync selects teams by membership, not by their mapped Slack channel."""
import uuid

from models import Team
from standups import scheduler
from tests.conftest import make_team


def test_scheduler_runs_teams_with_people_even_without_a_channel_and_skips_empty_teams(db, directory, admin, monkeypatch):
    manager = directory.person("Asha")
    with_channel_missing = make_team(directory, admin, "NPI", manager)
    empty_team = Team(name="QA", slug="qa")
    db.add(empty_team)
    db.commit()
    no_channel_team = db.get(Team, uuid.UUID(with_channel_missing["id"]))
    no_channel_team.standup_channel_id = None
    db.commit()

    called = []
    monkeypatch.setattr(scheduler.sync, "sync_team_scheduled", lambda session, team_id: called.append(team_id))

    scheduler.sync_all_teams()

    assert called == [no_channel_team.id]
