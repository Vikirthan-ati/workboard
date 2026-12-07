#!/usr/bin/env python3
"""Make dev teams from a copy of the real standup database, so Suggestions run on real standup text.

    server/.venv/bin/python seed/standup_backup_teams.py [--standup-db standup-snapshot/standup.db]
                                                       [--channels standup-autonomy,standup-validation,standup-cloud]

For each chosen channel it makes a team (named after the channel) whose people are the ones who posted there, matched by
Slack id. A person who posted in several chosen channels joins the one they posted in most; the top poster with no other
role becomes the manager. People are added to the dev database by Slack id and email; posters without either are skipped.
Teams and members go through the real services, so the audit log shows them. Teams that already exist are skipped, so it
is safe to run again.

Development only: it refuses to run unless DEV_AUTH is on, and needs an active admin (make db-demo makes one). The
standup database is only read. Its people are real: they stay in the dev database, never in a tracked file.
"""
import argparse
import sqlite3
import sys
import uuid
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from sqlalchemy import func, select  # noqa: E402

from core.config import settings  # noqa: E402
from database.config import SessionLocal  # noqa: E402
from identity.services import members, teams  # noqa: E402
from models import Person, Team  # noqa: E402

DEFAULT_CHANNELS = "standup-autonomy,standup-validation,standup-cloud"


def read_posters(path: Path, channels: list[str]) -> tuple[dict, dict]:
    """Per channel name: (slack channel id, Counter of slack user id -> posts); and slack user id -> (name, email)."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = con.execute(
        f"""
        SELECT c.name, c.slack_channel_id, p.slack_user_id, p.display_name, p.email, count(*)
        FROM submissions s JOIN standups st ON st.id = s.standup_id JOIN channels c ON c.id = st.channel_id
        JOIN persons p ON p.id = s.person_id
        WHERE c.name IN ({",".join("?" * len(channels))}) AND p.slack_user_id IS NOT NULL AND p.email IS NOT NULL
        GROUP BY c.id, p.id
        """,
        channels,
    ).fetchall()
    con.close()
    by_channel, people = {}, {}
    for channel, channel_id, slack_id, name, email, posts in rows:
        by_channel.setdefault(channel, (channel_id, Counter()))[1][slack_id] = posts
        people[slack_id] = (name, email.strip().lower())
    return by_channel, people


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--standup-db", type=Path, default=ROOT / "standup-snapshot" / "standup.db")
    parser.add_argument("--channels", default=DEFAULT_CHANNELS)
    args = parser.parse_args()
    if not settings.dev_auth:
        sys.exit("Refusing to run: development only (DEV_AUTH is off).")
    channels = [c.strip() for c in args.channels.split(",") if c.strip()]
    by_channel, people = read_posters(args.standup_db, channels)
    missing = [c for c in channels if c not in by_channel]
    if missing:
        sys.exit(f"No posters with a Slack id and email in: {', '.join(missing)}")

    # Each person joins the chosen channel they posted in most.
    home = {}
    for slack_id in people:
        home[slack_id] = max(by_channel, key=lambda c: by_channel[c][1][slack_id])

    db = SessionLocal()
    admin = db.scalar(select(Person).where(Person.is_admin, Person.active, ~Person.is_deleted).limit(1))
    if admin is None:
        sys.exit("No active admin in the dev database: run make db-demo first.")

    ids, skipped = {}, []
    for slack_id, (name, email) in people.items():
        person = db.scalar(select(Person).where(Person.slack_user_id == slack_id))
        if person is None:
            if db.scalar(select(Person.id).where(func.lower(Person.email) == email)):
                skipped.append(f"{name} (email already used by another Slack id)")
                continue
            person = Person(slack_user_id=slack_id, email=email, name=name)
            db.add(person)
            db.flush()
        ids[slack_id] = person.id
    db.commit()

    for channel, (channel_id, posts) in by_channel.items():
        name = channel.removeprefix("standup-").replace("-", " ").title()
        if db.scalar(select(Team.id).where(func.lower(Team.name) == name.lower())):
            name = f"{name} (standup)"
        if db.scalar(select(Team.id).where(func.lower(Team.name) == name.lower())):
            print(f"{name}: already there, skipped")
            continue
        free = [
            s for s, _ in posts.most_common()
            if home[s] == channel and s in ids and (p := db.get(Person, ids[s])).team_id is None and p.role == "member" and p.active
        ]
        if not free:
            print(f"{name}: nobody free to run it, skipped")
            continue
        team_id = uuid.uuid4()
        teams.create_team(db, admin, team_id, name, ids[free[0]], "Demo from the standup backup", channel_id)
        members.add_members(db, admin, team_id, [ids[s] for s in free[1:]], None)
        print(f"{name}: manager {people[free[0]][0]}, {len(free) - 1} members, channel {channel_id}")
    for line in skipped:
        print(f"skipped {line}")
    db.close()


if __name__ == "__main__":
    main()
