"""The text of the announcement in the team's channel: who got how many new tasks."""
import re

from slack.pdf import AnnouncedTask, by_person

REAL_SLACK_ID = re.compile(r"^[UW][A-Z0-9]{6,}$")


def escape(text: str) -> str:
    """Slack reads &, < and > in a message as markup, so a task title cannot carry them as they are."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def person(task: AnnouncedTask) -> str:
    """A tag that notifies them when the directory has their real Slack id, otherwise just their name in bold
    (the demo people have made-up ids, which Slack would show as plain text)."""
    return person_ref(task.assignee_name, task.assignee_slack_id)


def person_ref(name: str, slack_id: str | None) -> str:
    """A real Slack ID becomes a mention; demo or missing IDs use a bold, escaped name."""
    if slack_id and REAL_SLACK_ID.match(slack_id):
        return f"<@{slack_id}>"
    return f"*{escape(name)}*"


# The first line of the channel post: change the wording here.
HEADING_BULK = "Added tasks"  # a bulk upload
HEADING_STANDUP = "Tasks from Standup"  # tasks added from the standup suggestions


def announcement(
    tasks: list[AnnouncedTask],
    heading: str = HEADING_BULK,
    *,
    team_name: str | None = None,
    assigned_by_name: str | None = None,
    assigned_by_slack_id: str | None = None,
) -> str:
    """Who got how many, who assigned the work, and which team it belongs to; details are in the PDF."""
    title = f"{heading} · {escape(team_name)}" if team_name else heading
    lines = [f"*{title}*"]
    if assigned_by_name is not None:
        lines += ["", f"Assigned by: {person_ref(assigned_by_name, assigned_by_slack_id)}"]
    for rows in by_person(tasks).values():
        lines += ["", f"{person(rows[0])} - {len(rows)} {'task' if len(rows) == 1 else 'tasks'}"]
    lines += ["", "The PDF has the details. For updates, see your Slack DM from the Workboard bot."]
    return "\n".join(lines)
