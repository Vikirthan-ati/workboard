"""The task card an assignee gets in a DM, as Slack Block Kit. Pure: a task and who it is for in, blocks out.

The status control is a dropdown of the statuses the assignee may move the task to, taken from the same rule the server
enforces (`security.authorization.assignee_transitions_for`), so the card never offers something the server would refuse.
They can move between To Do, In Progress, Blocked and In Review, backwards included, and never to Done: the manager decides
that. Once the task is Done the card is locked (no dropdown, no Reply) and shows the reviewer's last remarks. A Reply button
opens a form; submitting posts the reply from the bot in the task's Slack thread and saves it to the task timeline.

Slack does not let an app colour its own controls, so the app's colour is the bar down the card's left side, by priority like
the board's cards.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from models import Person, Task
from security.authorization import ASSIGNEE_REASON_STATUSES, ASSIGNEE_STATUSES, assignee_transitions_for, can_assignee_comment
from slack import messages
from slack.messages import escape
from slack.messages import person_ref
from tasks.rules import is_due_soon, is_overdue

SITE_TZ = ZoneInfo("Asia/Kolkata")
STATUS_LABEL = {"todo": "To Do", "in_progress": "In Progress", "blocked": "Blocked", "review": "Review", "done": "Done"}
STATUS_ACTION = "wb_status"  # the dropdown's action_id; the chosen option's value is "<task id>|<status>"
REPLY_ACTION = "wb_reply"
COMMENT_ACTION = "wb_comment"  # Home-tab modal and old task cards still use this action id.
# The card's bar by priority, the board's own tokens (client/src/styles/globals.css): danger, warning and brand.
PRIORITY_COLOR = {"high": "#cf3f3f", "medium": "#a75c09", "low": "#3cbfad"}


def _status_note_label(to: str | None) -> str:
    return "Remarks" if to == "done" else "Reason"
HOME_STAGE_ACTION = "wb_home_stage"  # the Home tab's Stage dropdown; its value is the stage, or HOME_ALL
HOME_ALL = "__all__"
HOME_ORDER = ("blocked", "in_progress", "review", "todo")  # open statuses, what needs the person most first
HOME_STATUS_FILTER_ACTION = "wb_home_show"  # the Home tab's Show dropdown; its value is a status, or HOME_ALL
HOME_UPDATES_ACTION = "wb_home_updates"
HOME_TASKS_ACTION = "wb_home_tasks"
HOME_MARK_UPDATE_READ_ACTION = "wb_home_update_read"
NOTIFICATION_MARK_READ_ACTION = "wb_notification_read"
HOME_MAX_TASKS = 20  # a Home tab holds at most 100 blocks and a task is three of them (row, controls, divider)
# Slack cannot colour text on a Home tab, so colour is carried by emoji: a dot for the task's priority (the board's red,
# amber and green) and a square for each status group.
PRIORITY_DOT = {"high": ":red_circle:", "medium": ":large_yellow_circle:", "low": ":large_green_circle:"}
STATUS_MARK = {"blocked": ":large_red_square:", "in_progress": ":large_blue_square:", "review": ":large_purple_square:", "todo": ":white_large_square:", "done": ":large_green_square:"}
HOME_MAX_DONE = 8  # the most recently completed tasks the Home tab lists; a done row is two blocks, so the tab stays under 100
HOME_DONE_FETCH = 50  # how many done tasks the Home tab reads at most, newest first (home.py), so a long history costs nothing
HOME_DONE_DESCRIPTION = 200  # characters of a done task's description shown on its row
REASON_TITLE = {"blocked": "Why is it blocked?", "todo": "Why move it back?"}  # a modal's title is at most 24 characters


def _due(value: date | None) -> str:
    return value.strftime("%a %-d %b") if value else "No due date"


def _created(task: Task) -> str:
    """The day the task was created, on the Indian calendar like every other date in the app."""
    created = task.created_at or datetime.now(SITE_TZ)  # empty only on a task not yet saved
    return created.astimezone(SITE_TZ).strftime("%a %-d %b")


def _created_at(task: Task) -> str:
    """The day and time the task was created, Indian time, as the Home tab's row shows it."""
    created = task.created_at or datetime.now(SITE_TZ)
    return created.astimezone(SITE_TZ).strftime("%a %-d %b, %-I:%M %p")


def card_color(task: Task) -> str:
    return PRIORITY_COLOR.get(task.priority, PRIORITY_COLOR["medium"])


def task_code(task: Task) -> str:
    """The task's short id as the card shows it ("Task #33"), the same number the Workboard shows when the task is opened."""
    return f"Task #{task.number}"


def needs_reason(to: str) -> bool:
    return to in ASSIGNEE_REASON_STATUSES


def card(
    task: Task,
    assignee: Person,
    reviewer_note: tuple[str, str] | None = None,
    creator: Person | None = None,
) -> tuple[str, list[dict]]:
    """(text for notifications, blocks) for the task's DM card in its current state. `reviewer_note` is (who, remarks) of the
    manager's last Done entry, shown once the task is locked."""
    status = STATUS_LABEL.get(task.status, task.status)
    lines = [f"*{task_code(task)}*  {escape(task.title)}"]
    if task.description.strip():
        lines.append(escape(task.description.strip()))
    blocks: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}]
    tags = [f"`{escape(label)}`" for label in (task.project, task.stage) if label]
    if tags:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "  ".join(tags)}]})
    blocks += [
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Priority*\n{task.priority.capitalize()}"},
                {"type": "mrkdwn", "text": f"*Created*\n`{_created(task)}`"},
                {"type": "mrkdwn", "text": f"*Due*\n`{_due(task.due_at)}`"},
                {"type": "mrkdwn", "text": f"*Status*\n{status}"},
            ],
        },
    ]
    assigned_by = messages.person_ref(creator.name, creator.slack_user_id) if creator else "*a manager*"
    blocks.append({
        "type": "context",
        "elements": [{"type": "mrkdwn", "text": f"Assigned by: {assigned_by}"}],
    })
    if assignee_transitions_for(assignee, task):
        blocks.append({"type": "actions", "block_id": f"wb_card_actions_{task.id}_{task.status}", "elements": [_status_select(task)]})
    if task.status == "review":
        blocks.append(_note("Waiting for your manager to review it. You can still move it back."))
    elif task.status == "done":
        blocks.append(_note("Done. This task is locked, and this thread will be removed a few days after."))
        if reviewer_note and reviewer_note[1].strip():
            who, remarks = reviewer_note
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{escape(who)}* · reviewer\n{escape(remarks.strip())}"}})
    return f"{task_code(task)} {task.title} ({status})", blocks


def reply_notification(
    task: Task, replier: Person, reply: str, task_url: str, notification_id: str, *, read: bool = False,
) -> tuple[str, list[dict]]:
    """A compact reply DM with task link and a recipient-scoped mark-read action."""
    snippet = reply.strip()
    if len(snippet) > 200:
        snippet = snippet[:199].rstrip() + "…"
    who = person_ref(replier.name, replier.slack_user_id)
    fallback = f"{task_code(task)}: {replier.name} sent a reply"
    actions = [{
        "type": "button", "text": {"type": "plain_text", "text": "Open task"}, "url": task_url,
        "style": "primary",
    }]
    if not read:
        actions.append({
            "type": "button", "text": {"type": "plain_text", "text": "Mark as read"},
            "action_id": NOTIFICATION_MARK_READ_ACTION, "value": notification_id,
        })
    content = [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{task_code(task)}*\n{who} sent a reply: {escape(snippet or 'Media')}"}},
        {"type": "actions", "elements": actions},
    ]
    return fallback, content


def status_notification(task: Task, team_name: str, actor: Person, old: str | None, new: str | None, note: str | None, task_url: str) -> tuple[str, list[dict]]:
    """A manager-facing DM for a task status change."""
    old_label = STATUS_LABEL.get(old or "", old or "Unknown")
    new_label = STATUS_LABEL.get(new or "", new or "Unknown")
    transition = f"{old_label} → {new_label}"
    who = person_ref(actor.name, actor.slack_user_id)
    fallback = f"{task_code(task)}: status changed from {old_label} to {new_label}"
    body = f"*{task_code(task)}* · {escape(task.title)}\n{who} changed status: *{escape(transition)}*"
    if note and note.strip():
        note_text = note.strip()
        note_text = note_text[:199].rstrip() + ("…" if len(note_text) > 200 else "")
        body += f"\n{_status_note_label(new)}: {escape(note_text)}"
    content = [
        {"type": "section", "text": {"type": "mrkdwn", "text": body}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"Team: {escape(team_name)}"}]},
        {"type": "actions", "elements": [{
            "type": "button", "text": {"type": "plain_text", "text": "Open task"}, "url": task_url,
            "style": "primary",
        }]},
    ]
    return fallback, content


DIGEST_MAX_TASKS = 40  # a message holds at most 50 blocks: the header, one per task, and the "and N more" line


def standup_digest_notification(actor: Person, items: list[tuple]) -> tuple[str, list[dict]]:
    """One manager-facing DM for everything one person changed in one standup Submit.

    `items` is a list of (task, team_name, old_status, new_status, note, task_url, notification_id), in the order they were
    made. Each task is a line with the move and the reason (or remarks) when there is one, and an "Open task" button that
    also marks that task's notification read (the same action as a reply DM's "Mark as read"). Past DIGEST_MAX_TASKS the
    rest is only counted."""
    count = len(items)
    noun = "task" if count == 1 else "tasks"
    fallback = f"{actor.name} updated {count} {noun} from the standup"
    content = [{"type": "section", "text": {"type": "mrkdwn", "text": f"{person_ref(actor.name, actor.slack_user_id)} updated *{count} {noun}* from the standup"}}]
    for task, team_name, old, new, note, task_url, notification_id in items[:DIGEST_MAX_TASKS]:
        transition = f"{STATUS_LABEL.get(old or '', old or 'Unknown')} → {STATUS_LABEL.get(new or '', new or 'Unknown')}"
        body = f"*{task_code(task)}* · {escape(task.title)}\n*{escape(transition)}* · {escape(team_name)}"
        if note and note.strip():
            note_text = note.strip()
            note_text = note_text[:199].rstrip() + ("…" if len(note_text) > 200 else "")
            body += f"\n{_status_note_label(new)}: {escape(note_text)}"
        # the button is the row's accessory, so each task keeps its own "Open task" without the 25-button limit of an actions
        # block. Slack opens the link and also sends the click, which the listener turns into "mark this notification read".
        content.append({
            "type": "section", "text": {"type": "mrkdwn", "text": body},
            "accessory": {
                "type": "button", "text": {"type": "plain_text", "text": "Open task"}, "url": task_url,
                "action_id": NOTIFICATION_MARK_READ_ACTION, "value": str(notification_id),
            },
        })
    if count > DIGEST_MAX_TASKS:
        content.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"and {count - DIGEST_MAX_TASKS} more"}]})
    return fallback, content


def reply_prompt(task: Task) -> tuple[str, list[dict]]:
    """A bot-authored first thread reply that invites the assignee to reply in Slack."""
    text = f"Reply in this thread to update Task #{task.number} in the Work Board."
    return text, [{"type": "section", "text": {"type": "mrkdwn", "text": escape(text)}}]


def reassigned_card(task: Task, new_assignee: str, old_assignee: str | None = None) -> tuple[str, list[dict]]:
    """The old assignee's card once the task is someone else's: the title, who has it now, and no controls."""
    section = {"type": "section", "text": {"type": "mrkdwn", "text": f"*{task_code(task)}*  {escape(task.title)}"}}
    note_text = (
        f"Changed the assignee: {escape(old_assignee)} → {escape(new_assignee)}. "
        "This DM stays here as task history; it is no longer assigned to you."
        if old_assignee else f"Reassigned to {escape(new_assignee)}. It is no longer yours, so there is nothing to do here."
    )
    note = _note(note_text)
    return f"{task_code(task)} {task.title} (reassigned to {new_assignee})", [section, note]


def reassignment_notice(task: Task, old_assignee: str, new_assignee: str) -> tuple[str, list[dict]]:
    """A final thread entry for the former assignee; their DM is kept as history."""
    text = f"Changed the assignee: {old_assignee} → {new_assignee}"
    body = f"*{task_code(task)}* · {escape(text)}\nThis DM and thread stay here as task history."
    return text, [{"type": "section", "text": {"type": "mrkdwn", "text": body}}]


def handover(by: str, history: list[tuple], hidden: int = 0) -> tuple[str, list[dict]]:
    """The first message in the new assignee's thread: who reassigned the task to them, then what was already said and done
    on it, oldest first (the same lines as the Details popup). `hidden` is how many earlier entries are not shown."""
    blocks: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{escape(by)}* reassigned this task to you."}}]
    if history:
        blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text": "*Earlier on this task*"}}]
        blocks += [{"type": "section", "text": {"type": "mrkdwn", "text": _thread_entry(*entry)[:2900]}} for entry in history]
        if hidden:
            blocks.append(_note(f"{hidden} earlier {'entry is' if hidden == 1 else 'entries are'} not shown. Open the task in the Workboard for all of it."))
    else:
        blocks.append(_note("Nothing has been said on it yet."))
    return f"{by} reassigned this task to you", blocks


def _controls(task: Task, assignee: Person, *, comment_label: str = "Comment") -> list[dict]:
    """What the person may do: status dropdown and a comment or reply button, only while the server allows it."""
    controls: list[dict] = []
    if assignee_transitions_for(assignee, task):
        controls.append(_status_select(task))
    if can_assignee_comment(assignee, task):
        action_id = REPLY_ACTION if comment_label == "Reply" else COMMENT_ACTION
        controls.append({"type": "button", "action_id": action_id, "text": {"type": "plain_text", "text": comment_label}, "value": str(task.id)})
    return controls


def _option(task: Task, status: str) -> dict:
    return {"text": {"type": "plain_text", "text": STATUS_LABEL[status]}, "value": f"{task.id}|{status}"}


def _status_select(task: Task) -> dict:
    """The status dropdown: every status the assignee can set, with the current one selected."""
    return {
        "type": "static_select",
        "action_id": STATUS_ACTION,
        "placeholder": {"type": "plain_text", "text": "Change status"},
        "options": [_option(task, s) for s in ASSIGNEE_STATUSES],
        "initial_option": _option(task, task.status),
    }


def _note(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}


def comment_line(author: str, role: str, text: str) -> tuple[str, list[dict]]:
    """A comment as it appears in the card's thread: who said it and in what role, then what they said."""
    return f"{author}: {text}", [{
        "type": "rich_text",
        "elements": [{"type": "rich_text_section", "elements": [
            {"type": "text", "text": f"{author} · {role}", "style": {"underline": True}},
            {"type": "text", "text": f"\n{text}"},
        ]}],
    }]

def move_line(author: str, role: str, to: str, note: str) -> tuple[str, list[dict]]:
    """A status move in the card's thread, with a plain Reason or Remarks line when it has a note."""
    label = STATUS_LABEL.get(to, to)
    note_text = note.strip()
    note_label = _status_note_label(to)
    elements = [
        {"type": "text", "text": f"{author} · {role}", "style": {"underline": True}},
        {"type": "text", "text": "\nMoved it to "},
        {"type": "text", "text": label, "style": {"bold": True}},
    ]
    if note_text:
        elements.extend([
            {"type": "text", "text": "\n"},
            {"type": "text", "text": f"{note_label}: {note_text}", "style": {"bold": True}},
        ])
    fallback = f"{author} moved it to {label}" + (f": {note_label}: {note_text}" if note_text else "")
    return fallback, [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}]


def standup_move_line(old: str | None, to: str, note: str | None) -> tuple[str, list[dict]]:
    """A move made from the standup form, in the task's DM thread: "Task moved To Do → In Progress by standup submit", and
    the person's own Reason (or Remarks) on a second line when they gave one."""
    old_label = STATUS_LABEL.get(old or "", old or "Unknown")
    new_label = STATUS_LABEL.get(to, to)
    fallback = f"Task moved {old_label} → {new_label} by standup submit"
    elements = [
        {"type": "text", "text": "Task moved "},
        {"type": "text", "text": f"{old_label} → {new_label}", "style": {"bold": True}},
        {"type": "text", "text": " by standup submit"},
    ]
    note_text = (note or "").strip()
    if note_text:
        elements.extend([
            {"type": "text", "text": "\n"},
            {"type": "text", "text": f"{_status_note_label(to)}: {note_text}", "style": {"bold": True}},
        ])
        fallback += f"\n{_status_note_label(to)}: {note_text}"
    return fallback, [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}]


def reason_modal(task: Task, to: str) -> dict:
    """The small form asked when a move needs a reason (Blocked, or back to To Do): the same reason the board asks for.
    Closing it without sending tells the listener, which resets the dropdown to the task's real status."""
    return {
        "type": "modal",
        "callback_id": "wb_reason",
        "notify_on_close": True,
        "private_metadata": f"{task.id}|{to}",
        "title": {"type": "plain_text", "text": REASON_TITLE.get(to, "Why?")},
        "submit": {"type": "plain_text", "text": f"Move to {STATUS_LABEL.get(to, to)}"[:24]},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "reason",
                "label": {"type": "plain_text", "text": "Reason"},  # Slack needs a label; the task is already on the card behind
                "element": {"type": "plain_text_input", "action_id": "text", "multiline": True, "max_length": 500},
            }
        ],
    }


def comment_modal(task: Task) -> dict:
    """The Reply form. On submit the reply is saved on the task and posted by the bot in its thread."""
    return {
        "type": "modal",
        "callback_id": "wb_comment_submit",
        "private_metadata": str(task.id),
        "title": {"type": "plain_text", "text": "Reply to task"},
        "submit": {"type": "plain_text", "text": "Send reply"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "comment",
                "label": {"type": "plain_text", "text": task.title[:150]},
                "element": {"type": "plain_text_input", "action_id": "text", "multiline": True, "max_length": 1000},
            }
        ],
    }


# ---- the Home tab: the person's open tasks, with the same controls as the DM card ----

def _details_button(url: str) -> dict:
    return {"type": "button", "text": {"type": "plain_text", "text": "Go to thread"}, "url": url}


def _overdue_by(task: Task, today: date) -> str:
    days = (today - task.due_at).days
    return f"Overdue by {days} {'day' if days == 1 else 'days'}"


def _home_row(task: Task, today: date) -> dict:
    due = f"*{_overdue_by(task, today)}*" if is_overdue(task, today) else f"Due {_due(task.due_at)}" if task.due_at else "No due date"
    tags = [f"`{escape(label)}`" for label in (task.project, task.stage) if label]
    line = " · ".join([*(["  ".join(tags)] if tags else []), due, f"Created {_created_at(task)}"])
    text = f"{PRIORITY_DOT.get(task.priority, PRIORITY_DOT['medium'])} *{task_code(task)}*  {escape(task.title)}\n{line}"
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _completed(task: Task) -> str:
    """The day the task was marked Done, on the Indian calendar (a late completion is stored at midday of the day entered)."""
    return task.closed_at.astimezone(SITE_TZ).strftime("%a %-d %b") if task.closed_at else "date not recorded"


def _done_row(task: Task) -> dict:
    """A finished task, read-only (no controls): what it was, when it was completed, its due date, the day it was assigned
    (created) and its description, cut to a few lines."""
    due = f"Due {_due(task.due_at)}" if task.due_at else "No due date"
    lines = [
        f"{PRIORITY_DOT.get(task.priority, PRIORITY_DOT['medium'])} *{task_code(task)}*  {escape(task.title)}",
        " · ".join([f"Completed {_completed(task)}", due, f"Assigned {_created(task)}"]),
    ]
    description = " ".join(task.description.split())
    if description:
        cut = description[:HOME_DONE_DESCRIPTION].rstrip() + ("…" if len(description) > HOME_DONE_DESCRIPTION else "")
        lines.append(escape(cut))
    return {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}


def _stage_select(stages: list[str], chosen: str | None) -> dict:
    options = [{"text": {"type": "plain_text", "text": "All stages"}, "value": HOME_ALL}]
    options += [{"text": {"type": "plain_text", "text": s[:75]}, "value": s[:75]} for s in stages]
    initial = next((o for o in options if o["value"] == (chosen or HOME_ALL)), options[0])
    return {"type": "static_select", "action_id": HOME_STAGE_ACTION, "options": options, "initial_option": initial}


def _show_select(open_tasks: list[Task], done_count: int, chosen: str | None) -> dict:
    """The "Show" dropdown at the top: everything or one status, each with how many tasks it holds. Done is last; past the
    number of done tasks the tab reads it has no count, because the count would be wrong."""
    options = [{"text": {"type": "plain_text", "text": f"All ({len(open_tasks) + done_count})"}, "value": HOME_ALL}]
    for status in HOME_ORDER:
        n = sum(t.status == status for t in open_tasks)
        options.append({"text": {"type": "plain_text", "text": f"{STATUS_LABEL[status]} ({n})"}, "value": status})
    done_label = f"Done ({done_count})" if done_count < HOME_DONE_FETCH else "Done"
    options.append({"text": {"type": "plain_text", "text": done_label}, "value": "done"})
    initial = next((o for o in options if o["value"] == (chosen or HOME_ALL)), options[0])
    return {"type": "static_select", "action_id": HOME_STATUS_FILTER_ACTION, "options": options, "initial_option": initial}


def _updates_button(count: int) -> dict:
    label = f"Updates ({count})" if count else "Updates"
    return {"type": "button", "action_id": HOME_UPDATES_ACTION, "text": {"type": "plain_text", "text": label}, "value": "open"}


def home_updates_view(person: Person, updates: list, workboard_url: str) -> dict:
    first_name = (person.name or "there").split()[0]
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"Updates for {first_name}"[:150]}},
        {"type": "actions", "elements": [{"type": "button", "action_id": HOME_TASKS_ACTION, "text": {"type": "plain_text", "text": "Back to tasks"}, "value": "tasks"}]},
    ]
    if not updates:
        blocks.append(_note("You're all caught up."))
        return {"type": "home", "blocks": blocks}
    for item in updates[:HOME_MAX_TASKS]:
        if item.kind == "reply":
            detail = f"*{escape(item.actor_name)}* replied: {escape(item.summary)}"
        else:
            detail = f"*{escape(item.actor_name)}* changed status: *{escape(item.summary)}*"
        task_url = f"{workboard_url.rstrip('/')}/tasks/{item.task_id}?tab=comments&n={item.id}"
        blocks += [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Task #{item.task_number} · {escape(item.title)}*\n{escape(item.team)} · {detail}"}},
            {"type": "actions", "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": "Open task"}, "url": task_url, "style": "primary"},
                {"type": "button", "action_id": HOME_MARK_UPDATE_READ_ACTION, "text": {"type": "plain_text", "text": "Mark as read"}, "value": str(item.id)},
            ]},
        ]
    if len(updates) > HOME_MAX_TASKS:
        blocks.append(_note(f"Showing the latest {HOME_MAX_TASKS} of {len(updates)} unread updates."))
    return {"type": "home", "blocks": blocks}


def home_view(
    person: Person, tasks: list[Task], today: date, stage: str | None = None, status: str | None = None,
    updates_count: int = 0, *, reply_urls: dict[str, str] | None = None,
) -> dict:
    """The Home tab of the bot for `person`: their open tasks grouped by status (blocked first), each with its status dropdown
    and Comment button, then the most recently completed tasks (HOME_MAX_DONE), read-only. A Show dropdown (one status, or
    Done) and a Stage dropdown narrow the list. At most HOME_MAX_TASKS open tasks are shown."""
    open_tasks = [t for t in tasks if t.status != "done"]
    done_tasks = sorted((t for t in tasks if t.status == "done"), key=lambda t: t.closed_at.timestamp() if t.closed_at else 0, reverse=True)
    stages = sorted({t.stage for t in tasks if t.stage}, key=str.lower)
    shown = [t for t in open_tasks if (not stage or t.stage == stage) and (not status or t.status == status)]
    shown_done = [t for t in done_tasks if (not stage or t.stage == stage) and status in (None, "", "done")]
    first_name = (person.name or "there").split()[0]
    overdue, soon = sum(is_overdue(t, today) for t in open_tasks), sum(is_due_soon(t, today) for t in open_tasks)
    summary = f"{len(open_tasks)} open"
    summary += f" · *{overdue} overdue*" if overdue else ""
    summary += f" · {soon} due in the next 2 days" if soon else ""
    summary += f" · {len(done_tasks)}{'+' if len(done_tasks) >= HOME_DONE_FETCH else ''} done" if done_tasks else ""
    anything = bool(open_tasks or done_tasks)
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"Your tasks, {first_name}"[:150]}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": summary if anything else "Nothing open right now."}]},
    ]
    if anything:
        legend = "  ".join(f"{dot} {name}" for name, dot in (("High", PRIORITY_DOT["high"]), ("Medium", PRIORITY_DOT["medium"]), ("Low", PRIORITY_DOT["low"])))
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"Priority  {legend}"}]})
    filters = [_show_select(open_tasks, len(done_tasks), status)] + ([_stage_select(stages, stage)] if stages else [])
    if person.role in ("manager", "next_level"):
        filters.append(_updates_button(updates_count))
    if anything or person.role in ("manager", "next_level"):
        blocks.append({"type": "actions", "block_id": "wb_home_filter", "elements": filters})
    if not shown and not shown_done:
        if anything:
            blocks.append(_note("No tasks match this filter. Choose All to see everything."))
        return {"type": "home", "blocks": blocks}
    count = 0
    for group_status in HOME_ORDER:
        group = sorted((t for t in shown if t.status == group_status), key=lambda t: (t.due_at is None, t.due_at or date.max, t.number))
        if not group or count >= HOME_MAX_TASKS:
            continue
        blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text": f"{STATUS_MARK[group_status]}  *{STATUS_LABEL[group_status]}*  ({len(group)})"}}]
        for index, task in enumerate(group):
            if count >= HOME_MAX_TASKS:
                break
            if index:
                blocks.append({"type": "divider"})  # between the tasks of a group; the next group brings its own divider
            blocks.append(_home_row(task, today))
            actions = [_status_select(task)] if assignee_transitions_for(person, task) else []
            if url := (reply_urls or {}).get(str(task.id)):
                actions.append(_details_button(url))
            blocks.append({"type": "actions", "block_id": f"wb_home_{task.id}_{task.status}", "elements": actions})
            count += 1
    if count < len(shown):
        blocks.append(_note(f"Showing the first {count} of {len(shown)} tasks. Finish or move some to see the rest."))
    if shown_done:
        blocks += [{"type": "divider"}, {"type": "section", "text": {"type": "mrkdwn", "text": f"{STATUS_MARK['done']}  *{STATUS_LABEL['done']}*  ({len(shown_done)})"}}]
        for index, task in enumerate(shown_done[:HOME_MAX_DONE]):
            if index:
                blocks.append({"type": "divider"})
            blocks.append(_done_row(task))
        if len(shown_done) > HOME_MAX_DONE:
            blocks.append(_note(f"Showing the {HOME_MAX_DONE} most recently completed."))
    return {"type": "home", "blocks": blocks}


def _thread_entry(
    who: str, role: str, kind: str, field: str | None, old: str | None, new: str | None, note: str | None, source: str, when: datetime
) -> str:
    """One timeline entry as a few lines of Slack text: who (and their role), what they did, then the reason or comment."""
    stamp = when.astimezone(SITE_TZ).strftime("%a %-d %b, %-I:%M %p") + (" · from Slack" if source == "slack" else "")
    head = f"*{escape(who)}*{f' · {role}' if role else ''}  {stamp}"
    if kind == "comment":
        what = ""
    elif kind == "status":
        what = f"Moved it to *{STATUS_LABEL.get(new or '', escape(new or ''))}*"
        reason = (note or "").strip()
        note_line = f"{_status_note_label(new)}: {escape(reason)}" if reason else ""
        return "\n".join(line for line in (head, what, note_line) if line)
    elif kind == "created":
        what = "Created the task"
    elif kind == "reassign":
        what = f"Changed the assignee: {escape(old or 'nobody')} → {escape(new or 'nobody')}"
    else:
        what = f"Changed {escape((field or 'a field').lower())}: {escape(old or 'none')} → {escape(new or 'none')}"
    quote = "\n".join(f"> {escape(line)}" for line in (note or "").strip().splitlines())
    return "\n".join(f"> {line}" if not line.startswith("> ") else line for part in (head, what, quote) if part for line in part.splitlines())


def home_unknown_view() -> dict:
    return {
        "type": "home",
        "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": "I could not find you in the Work Board directory, so there are no tasks to show."}}],
    }
