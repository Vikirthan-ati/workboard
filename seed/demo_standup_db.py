#!/usr/bin/env python3
"""Write a small, made-up standup database for a team that already exists in the DEVELOPMENT database, so Suggestions
can be tried end to end without the real standup data.

    server/.venv/bin/python seed/demo_standup_db.py [--team NPI] [--path seed/demo-standup.db]    (or: make db-demo-standup)

It reads the team's people (name, email, Slack id) from the dev database and writes a SQLite file shaped like the standup
app's (channels, persons, standups, submissions): this week's standup and last week's for each person. Each person gets a
different kind of entry, chosen to exercise the extraction prompt: a clean one, one that repeats work already on the
board, one with weekday deadlines and a handover before leave, one that is mostly noise, one written as free text with no
sections (and posted late), and one about a task that is already blocked. The text is invented, nothing here is a real
standup, and deadlines are weekday names rather than dates so the seed does not go stale. If the team has no standup
channel yet it gives it one (through the real service, so the audit log shows it). The file is gitignored and only ever
replaced if it is one this script made.

Development only: it refuses to run unless DEV_AUTH is on. Then point the API at the file (in .env):
    STANDUP_DB_URL=sqlite:////<repo>/seed/demo-standup.db    (the script prints the exact line)
"""
import argparse
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from sqlalchemy import func, select  # noqa: E402

from core.config import settings  # noqa: E402
from database.config import SessionLocal  # noqa: E402
from identity.services import teams as team_service  # noqa: E402
from models import ROLE_MANAGER, Person, Team  # noqa: E402

SCHEMA = """
CREATE TABLE demo_marker (note TEXT);
CREATE TABLE channels (id INTEGER PRIMARY KEY, slack_channel_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL);
CREATE TABLE persons (id INTEGER PRIMARY KEY, display_name TEXT NOT NULL, slack_user_id TEXT UNIQUE, email TEXT);
CREATE TABLE standups (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, standup_date DATE NOT NULL, UNIQUE (channel_id, standup_date));
CREATE TABLE submissions (
    id INTEGER PRIMARY KEY, standup_id INTEGER NOT NULL, person_id INTEGER NOT NULL, last_week TEXT, this_week TEXT,
    blockers TEXT, combined TEXT, raw_content TEXT NOT NULL, is_late_reply BOOLEAN, source TEXT, created_at TEXT,
    UNIQUE (standup_id, person_id)
);
"""

# One invented standup per person, keyed by that person's name: the LAST WEEK / THIS WEEK / BLOCKERS sections, or a
# single "combined" post for someone who typed free text instead of the three blocks (a "late": "1" marks a post made
# after the window closed). Empty sections are left out of the post, so the entry reaches the model with only the
# headings it really has. A person whose name is not here gets the first entry no one claimed by name, so a team of
# strangers still sees every kind of post; FALLBACK is only for a team bigger than PERSONAS. The text is invented
# engineering work, nothing here is a real standup.
PERSONAS: dict[str, dict[str, str]] = {
    # A clean entry: three outcomes, one of them unfinished from last week, one weekday deadline, one blocker.
    "Manager 1": {
        "last": "- Closed the review of the bracket assembly BOM\n- Drafted the pilot build test plan",
        "this": "- Finish the BOM sign-off before Friday's design gate\n"
                "- Review the pilot build test plan with the validation team by Wednesday\n"
                "- Merge the weld jig design for the rear axle",
        "blockers": "- Waiting on the supplier's confirmation for the bracket samples",
    },
    # Two lines about work already on his board (one blocked, one in review) plus a new blocker sitting in the plan
    # rather than in BLOCKERS, and a genuinely new obstacle to tracked work.
    "Aarav Menon": {
        "last": "- Reproduced the CAN parser flake on the shared runner\n- Reviewed the PR that moves telemetry ingest to the new queue",
        "this": "- Fix the flaky CAN-bus parser tests once the CI runners are free\n"
                "- Move the remaining telemetry dashboards onto the new queue\n"
                "- Waiting on the platform team for the Kafka ACL before the new topic can be written to",
        "blockers": "- CI runners are queued behind the release build, cannot reproduce locally",
    },
    # Weekday deadlines, a carry-over, a handover before leave, a leave line to drop, one item already in review and one
    # already in progress. No BLOCKERS section at all.
    "Meera Pillai": {
        "last": "- Ran the backoff test matrix on the OTA client\n- Started the OTA rollback test plan",
        "this": "- Cap the backoff ceiling at 30s and add a test by Wednesday\n"
                "- Finish the OTA rollback test plan for the field trial\n"
                "- Hand over the diagnostics service notes to Rohan before my leave\n"
                "- On leave from Thursday to next Wednesday",
        "blockers": "",
    },
    # A quiet week: open-ended activity, routine meetings and thanks, against one line that is crisp and one that is
    # already tracked. Nothing here should be padded into tasks.
    "Rohan Shetty": {
        "last": "- Reviewed the audit logging PR\n- Attended the release sync and the CI triage",
        "this": "- Continue on the admin API audit logging\n"
                "- Support the AMZ integration requests\n"
                "- Keep fixing the flaky build issues\n"
                "- Document the release checklist with QA by Friday\n"
                "- Send the parser flake report to the team by Thursday",
        "blockers": "",
    },
    # Free text with no LAST WEEK / THIS WEEK / BLOCKERS blocks, posted late on the Wednesday: a blocker stated in prose,
    # work that is already on her board, and a leave line.
    "Sana Qureshi": {
        "late": "1",
        "combined": "Sorry for the late post, I was travelling on Monday.\n\n"
                    "Last week I compiled the field-test feedback from the pilot build and sent it to Aarav.\n"
                    "This week I need to finish compiling the field-test feedback and get it to the design team.\n"
                    "Blocked by customs: the connector samples are held and nobody has given me a clearance contact.\n"
                    "I also need to update the BOM rev C before Friday's design gate.\n"
                    "On leave next week from Monday.",
    },
    # The other team's manager: a clean entry with no blockers section.
    "Manager 2": {
        "last": "- Closed the harness drawing review with the team\n- Signed off the connector BOM revision",
        "this": "- Review the BMS validation results for pack rev C by Thursday\n"
                "- Close the second connector quote with procurement\n"
                "- Draft the test-rig calibration schedule for next week",
        "blockers": "",
    },
    # Both her open tasks are already tracked (one in progress, one in review), and the parts of the drawing review
    # should merge into one task with subtasks. The blocker is a new obstacle to tracked work.
    "Divya Nair": {
        "last": "- Collected quotes for the replacement connectors\n- Checked drawing rev B against the harness pinout",
        "this": "- Order the replacement connectors for the harness once the second quote is in\n"
                "- Finish the review of harness drawing rev B: table, station layout and mounting plate\n"
                "- Share the connector lead times with the procurement team by Wednesday",
        "blockers": "- The supplier has not returned the second quote for the connectors",
    },
    # A blocker that is the same obstacle as the task already Blocked on his board, a routine meeting, and a line about
    # work that was finished last week.
    "Ishaan Rao": {
        "last": "- Ran the hot-soak profile on pack rev C\n- Calibrated the load cell on the current sensor rig",
        "this": "- Re-run the hot-soak profile once the chamber is free and compare against the cell datasheet\n"
                "- Finish the current sensor calibration and record the results\n"
                "- Attend the supplier review meeting\n"
                "- Update the lab test-bench inventory sheet",
        "blockers": "- The thermal chamber is booked until Friday and facilities have not confirmed a slot",
    },
}
FALLBACK = [
    {
        "last": "- Closed the review of the bracket assembly BOM",
        "this": "- Finish the BOM sign-off before Friday's design gate\n- Review the pilot build test plan by Wednesday",
        "blockers": "- Waiting on the supplier's confirmation for the bracket samples",
    },
    {
        "last": "- Reviewed the audit logging PR",
        "this": "- Continue on the admin API audit logging\n- Support the AMZ integration requests\n"
                "- Send the parser flake report to the team by Thursday",
        "blockers": "",
    },
]


def build(path: Path, channel_id: str, channel_name: str, people: list[Person]) -> None:
    if path.exists():
        with sqlite3.connect(path) as old:
            try:
                old.execute("SELECT 1 FROM demo_marker").fetchone()
            except sqlite3.DatabaseError:
                sys.exit(f"{path} exists and was not made by this script, so it is left alone. Choose another --path.")
        path.unlink()

    today = date.today()
    monday = today - timedelta(days=today.weekday())
    now = datetime.now(timezone.utc)

    def posted(day: date, days_after: int = 0) -> str:
        moment = min(datetime.combine(day + timedelta(days=days_after), time(4, 0), timezone.utc), now - timedelta(hours=1))
        return moment.strftime("%Y-%m-%d %H:%M:%S")  # the standup app stores UTC without a zone

    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.execute("INSERT INTO demo_marker VALUES ('made by seed/demo_standup_db.py')")
    con.execute("INSERT INTO channels VALUES (1, ?, ?)", (channel_id, channel_name))
    for week_id, day in ((1, monday - timedelta(days=7)), (2, monday)):
        con.execute("INSERT INTO standups VALUES (?, 1, ?)", (week_id, day.isoformat()))
    # A person whose name has an entry gets it. The others take the entries nobody claimed by name, in order, so a team
    # of strangers still sees every kind of post; FALLBACK only when there are more people than entries.
    spare = [entry for name, entry in PERSONAS.items() if name not in {p.name for p in people}]
    spare_at = 0
    sub_id = 0
    for i, person in enumerate(people, start=1):
        con.execute("INSERT INTO persons VALUES (?, ?, ?, ?)", (i, person.name, person.slack_user_id, person.email))
        sections = PERSONAS.get(person.name)
        if sections is None and spare_at < len(spare):
            sections, spare_at = spare[spare_at], spare_at + 1
        if sections is None:
            sections = FALLBACK[(i - 1) % len(FALLBACK)]
        combined = sections.get("combined") or None
        last = None if combined else sections.get("last") or None
        this = None if combined else sections.get("this") or None
        blockers = None if combined else sections.get("blockers") or None
        raw = combined or "\n\n".join(
            f"{heading}:\n{body}"
            for heading, body in (("Last week", last), ("This week", this), ("Blockers", blockers))
            if body
        )
        # Last week's standup: what this person planned last week, which is what they now report having done. Nothing
        # reads it (only this week's posts are read for suggestions); it is there so the file looks like a real one.
        old_this = sections.get("last") or sections.get("this") or sections.get("combined") or "- Planned the week's work"
        for week_id, day in ((1, monday - timedelta(days=7)), (2, monday)):
            sub_id += 1
            if week_id == 1:
                row = (None, old_this, None, None, f"This week:\n{old_this}", 0, posted(day))
            else:
                late = int(sections.get("late") == "1")
                row = (last, this, blockers, combined, raw, late, posted(day, 2 if late else 0))
            con.execute(
                "INSERT INTO submissions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'slackbot_modal', ?)",
                (sub_id, week_id, i, *row),
            )
    con.commit()
    con.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--team", default="NPI", help="the team's name (default NPI, Manager 1's team in the demo world)")
    parser.add_argument("--path", default=str(ROOT / "seed" / "demo-standup.db"))
    args = parser.parse_args()
    if not settings.dev_auth:
        sys.exit("This is for development only: DEV_AUTH is off.")

    with SessionLocal() as db:
        team = db.scalar(select(Team).where(func.lower(Team.name) == args.team.lower()))
        if team is None:
            sys.exit(f"No team called {args.team}. Run `make db-demo` first, or pass --team.")
        people = list(db.scalars(select(Person).where(Person.team_id == team.id).order_by((Person.role == ROLE_MANAGER).desc(), Person.name)))
        if not people:
            sys.exit(f"{team.name} has no people yet.")
        channel_id = team.standup_channel_id or f"C0DEMO{team.name.upper().replace(' ', '')}"
        if not team.standup_channel_id:
            admin = db.scalar(select(Person).where(Person.is_admin.is_(True), Person.active.is_(True)).order_by(Person.created_at))
            if admin is None:
                sys.exit("No admin in the database to give the team a standup channel.")
            team_service.set_standup_channel(db, admin, team.id, channel_id, "Demo standup data")
            print(f"Gave {team.name} the standup channel {channel_id}.")
        path = Path(args.path).resolve()
        build(path, channel_id, f"standup-{team.name.lower().replace(' ', '-')}-demo", people)
        print(f"Wrote {path} for {len(people)} people on {team.name}: {', '.join(p.name for p in people)}.")
        print(f"\nPut this in .env (then restart the API), together with the LLM settings:\n  STANDUP_DB_URL=sqlite:///{path}")


if __name__ == "__main__":
    main()
