"""Read team members' standups from any channel and store the tasks they suggest.

A command: it checks who is asking, writes, and returns nothing (the caller reads the suggestions with a query).
It commits once per submission, not once per run, because every submission costs a model call and a failure half way
must not throw away the ones already paid for. A submission is recorded as read only after its suggestions are saved,
so one that failed is tried again on the next sync.

Only people on the team are read, matched across channels by Slack id, with email as a fallback.
"""
import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import get_settings
from core.exceptions import AppError
from identity.services.lookup import get_team
from models import Person, StandupRead, Task, TaskSuggestion, Team
from security.authorization import require_sync_standups
from standups.llm import extract, prompt
from standups.services import suggestions as suggestions_service
from standups.services.matching import person_matcher, team_submissions
from standups.standup_db import reader
from standups.states import week_start

STATUS_LABEL = {"todo": "To Do", "in_progress": "In Progress", "blocked": "Blocked", "review": "Review"}


def sync_team(db: Session, actor: Person, team_id: uuid.UUID) -> None:
    """Read the team's members' submissions (no model call): check the standup database can be read, drop suggestions past
    their keep time and record the look as the team's "Last sync"."""
    team = get_team(db, team_id)
    require_sync_standups(actor, team)
    _read(db, team)


def suggest_team(db: Session, actor: Person, team_id: uuid.UUID, person_id: uuid.UUID | None = None) -> None:
    """Ask the model for tasks from the team's standup posts. Manual requests may be repeated for unchanged posts.
    With `person_id`, only that person's posts, so a manager can go one person at a time."""
    team = get_team(db, team_id)
    require_sync_standups(actor, team)
    _suggest(db, team, person_id, force=True)


def sync_team_scheduled(db: Session, team_id: uuid.UUID) -> None:
    """Both steps for the scheduler (`standups.scheduler`): nobody is signed in, so there is no actor to check. It only
    proposes suggestions, which wait for the manager to review; it never creates a task."""
    team = get_team(db, team_id)
    _read(db, team)
    _suggest(db, team, None)


def _read(db: Session, team: Team) -> None:
    members = list(db.scalars(select(Person).where(Person.team_id == team.id)))
    team_submissions(members, week_start(date.today()))  # raises when the standup database is not set up
    suggestions_service.expire(db, team.id)
    team.standup_synced_at = datetime.now(timezone.utc)
    db.commit()


def _suggest(db: Session, team: Team, person_id: uuid.UUID | None, *, force: bool = False) -> None:
    members = list(db.scalars(select(Person).where(Person.team_id == team.id)))
    if person_id is not None and not any(m.id == person_id for m in members):
        raise AppError("person_not_on_team", "That person is not on this team.", 404)

    today = date.today()
    suggestions_service.expire(db, team.id)
    match = person_matcher(members)

    for sub in team_submissions(members, week_start(today)):
        person = match(sub)
        if person is None or (person_id is not None and person.id != person_id):
            continue
        digest = _hash(sub)
        read = db.scalar(select(StandupRead).where(StandupRead.team_id == team.id, StandupRead.source_submission_id == sub.id))
        if not force and read is not None and read.content_hash == digest:
            continue

        # The person's older pending suggestions go first, so the model does not skip this week's work as "already tracked".
        suggestions_service.delete_older_uncommitted(db, team.id, person.id, sub.standup_date)
        try:
            suggestions = extract.extract(sub, _tracked(db, team.id, person, week_start(sub.standup_date)))
        except AppError:
            db.rollback()  # a failed model call must not cost the person their old suggestions
            raise
        have = set(db.scalars(select(TaskSuggestion.title_key).where(
            TaskSuggestion.team_id == team.id, TaskSuggestion.source_submission_id == sub.id)))
        for s in suggestions:
            key = extract.norm(s.title)
            if key in have:
                continue
            have.add(key)
            due, is_default = _due(s.due, sub.standup_date, today)
            db.add(TaskSuggestion(
                team_id=team.id, person_id=person.id, source_submission_id=sub.id, standup_date=sub.standup_date,
                late_reply=sub.is_late_reply, title=s.title, title_key=key, description=s.description, kind=s.kind,
                priority=s.priority, start_at=sub.standup_date, due_at=due, due_is_default=is_default,
                subtasks=s.subtasks, evidence_quote=s.evidence_quote, related_to=s.related_to,
                model=get_settings().llm_model, prompt_hash=prompt.PROMPT_HASH,
            ))
        if read is None:
            db.add(StandupRead(team_id=team.id, source_submission_id=sub.id, content_hash=digest))
        else:
            read.content_hash, read.read_at = digest, datetime.now(timezone.utc)
        db.commit()


def _hash(sub: reader.Submission) -> str:
    """A hash of everything the model reads. The standup app overwrites a resubmitted row without touching its
    created_at, so this is the only way an edit shows."""
    text = "\x1f".join(str(part or "") for part in (sub.last_week, sub.this_week, sub.blockers, sub.combined, sub.raw_content))
    return hashlib.sha256(text.encode()).hexdigest()


def _tracked(db: Session, team_id: uuid.UUID, person: Person, since: date) -> list[extract.Tracked]:
    """The team's open tasks and this week's suggestions, including rejected and added work, to prevent rerun duplicates."""
    names = {p.id: p.name for p in db.scalars(select(Person).where(Person.team_id == team_id))}
    tracked = [
        extract.Tracked(t.title, STATUS_LABEL[t.status], names.get(t.assignee_id, "nobody"), t.assignee_id == person.id)
        for t in db.scalars(select(Task).where(Task.team_id == team_id, Task.status != "done").order_by(Task.created_at))
    ]
    tracked += [
        extract.Tracked(
            s.title,
            {"pending": "suggestion waiting", "rejected": "previously rejected suggestion", "approved": "already added suggestion"}[s.state],
            names.get(s.person_id, "nobody"),
            s.person_id == person.id,
        )
        for s in db.scalars(select(TaskSuggestion).where(TaskSuggestion.team_id == team_id, TaskSuggestion.standup_date >= since))
    ]
    return tracked


def _due(stated: date | None, standup_date: date, today: date) -> tuple[date | None, bool]:
    """Decide a suggestion's due date by the same rule a task has: never in the past.

    | the standup states a date | that date is today or later | result                                  |
    | yes                       | yes                         | that date (the manager's, not a default)|
    | yes                       | no, it has passed           | no date (the manager can set one)       |
    | no                        | Friday of its week is today or later | that Friday, shown as a default |
    | no                        | that Friday has passed      | no date                                 |
    """
    if stated is not None:
        return (stated, False) if stated >= today else (None, False)
    friday = standup_date - timedelta(days=standup_date.weekday()) + timedelta(days=4)
    return (friday, True) if friday >= today else (None, False)
