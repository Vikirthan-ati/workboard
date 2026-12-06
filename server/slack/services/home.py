"""The Home tab of the bot: the person's open tasks and their latest finished ones, drawn fresh each time they open it and after each move they make there.

A query on the database and one call to Slack. It never raises: a Slack problem must not break the press that triggered it.

shortcut: each person's Show and Stage choices are kept in this process's memory, so a move made on the tab does not reset
them. They are forgotten when the listener restarts (the tab then opens on To Do); upgrade by keeping them in the database.
"""
import logging
from datetime import date

from sqlalchemy import select

from core.config import get_settings
from database.config import SessionLocal
from models import ROLE_MANAGER, ROLE_NEXT_LEVEL, Person, SlackDm, Task
from notifications.services import queries as notification_queries
from slack import blocks, client

logger = logging.getLogger(__name__)
KEEP = object()  # "leave that filter as it is", as opposed to None, which means All
_filters: dict[str, dict[str, str | bool | None]] = {}


def publish(
    slack_user_id: str, *, stage: str | None | object = KEEP, status: str | None | object = KEEP,
    updates: bool | object = KEEP,
) -> None:
    """Draw this person's Home tab. `stage` and `status` change that filter (None is All); left out, the person's last
    choice stays."""
    settings = get_settings()
    if not settings.slack_configured:
        return
    chosen = _filters.setdefault(slack_user_id, {"stage": None, "status": "todo", "updates": False})
    if stage is not KEEP:
        chosen["stage"] = stage
    if status is not KEEP:
        chosen["status"] = status
    if updates is not KEEP:
        chosen["updates"] = updates
    try:
        with SessionLocal() as db:
            person = db.scalar(select(Person).where(
                Person.slack_user_id == slack_user_id,
                Person.active.is_(True),
                Person.is_deleted.is_(False),
            ))
            if person is None:
                view = blocks.home_unknown_view()
            elif chosen["updates"] and person.role in (ROLE_MANAGER, ROLE_NEXT_LEVEL):
                notices = notification_queries.list_unread(db, person)
                view = blocks.home_updates_view(person, notices, settings.workboard_url)
            else:
                if person.role not in (ROLE_MANAGER, ROLE_NEXT_LEVEL):
                    chosen["updates"] = False
                mine = Task.assignee_id == person.id
                tasks = list(db.scalars(select(Task).where(mine, Task.status != "done")))
                # the newest finished ones only: the tab lists a handful, and a long history must not be read each time
                tasks += db.scalars(select(Task).where(mine, Task.status == "done").order_by(Task.closed_at.desc().nulls_last()).limit(blocks.HOME_DONE_FETCH))
                count = notification_queries.unread_count(db, person) if person.role in (ROLE_MANAGER, ROLE_NEXT_LEVEL) else 0
                reply_urls = {}
                if tasks:
                    refs = db.execute(select(
                        SlackDm.task_id, SlackDm.dm_channel, SlackDm.message_ts,
                    ).where(
                        SlackDm.task_id.in_([task.id for task in tasks]),
                        SlackDm.person_id == person.id,
                        SlackDm.status == "sent",
                        SlackDm.replaced_at.is_(None),
                    )).all()
                    for task_id, channel, message_ts in refs:
                        if not channel or not message_ts:
                            continue
                        try:
                            reply_urls[str(task_id)] = client.message_permalink(
                                settings.slack_bot_token, channel, message_ts,
                            )
                        except client.SlackError as err:
                            logger.warning("Could not get a Details link for task %s: %s", task_id, err)
                view = blocks.home_view(
                    person, tasks, date.today(), chosen["stage"], chosen["status"], count, reply_urls=reply_urls,
                )
        client.publish_home(settings.slack_bot_token, slack_user_id, view)
    except Exception:  # noqa: BLE001
        logger.exception("Drawing the Home tab failed")
