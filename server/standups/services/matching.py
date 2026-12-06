"""Which of a team's people posted a standup submission. The standup app has its own list of persons, so the match is
by Slack id first and then by email; anyone who matches neither is not read."""
from datetime import date
from typing import Callable

from models import Person
from standups.standup_db import reader
from standups.standup_db.reader import Submission


def team_submissions(members: list[Person], since: date) -> list[Submission]:
    """Read this team's people from any standup channel, by Slack id or fallback email."""
    return reader.list_submissions_for(
        [person.slack_user_id for person in members if person.slack_user_id],
        [person.email for person in members if person.email],
        since,
    )


def person_matcher(members: list[Person]) -> Callable[[Submission], Person | None]:
    by_slack = {p.slack_user_id: p for p in members if p.slack_user_id}
    by_email = {p.email.lower(): p for p in members if p.email}

    def match(sub: Submission) -> Person | None:
        if sub.slack_user_id:
            return by_slack.get(sub.slack_user_id)
        return by_email.get((sub.email or "").lower())

    return match
