"""Audit action names written to access_audit_log."""
TEAM_CREATE = "team.create"
TEAM_RENAME = "team.rename"
TEAM_MANAGER_CHANGE ="team.manager_change"
TEAM_STANDUP_CHANNEL_CHANGE = "team.standup_channel_change"
TEAM_DELETE = "team.delete"
TEAM_RESTORE = "team.restore"
MEMBER_ADD = "member.add"
MEMBER_REMOVE = "member.remove"
PERSON_ROLE = "person.role"
PERSON_REMOVE = "person.remove"
TEAM_LEAD_ADD = "team.lead_add"
TEAM_LEAD_REMOVE = "team.lead_remove"
ADMIN_GRANT = "admin.grant"
ADMIN_REVOKE = "admin.revoke"
PERSON_READ_ONLY = "person.read_only"
DIRECTORY_SYNC = "directory.sync"  # one run of the people sync from Slack; the counts are in the entry's details
# Written by the tasks feature into the same append-only log. A deleted task takes its own timeline with it, so the
# delete entry carries a snapshot of the task and that timeline in `details`.
TASK_DELETE = "task.delete"
TASK_REASSIGN = "task.reassign"
TASK_RESTORE = "task.restore"

# Written by the auth feature when someone signs in with Google: the actor is the person, nothing else is stored.
AUTH_LOGIN = "auth.login"
# A refused sign-in by someone Google has verified (the reason is the error code; the email is in `details`).
AUTH_LOGIN_FAILED = "auth.login_failed"

MAX_REASON_LENGTH = 500
MAX_CHANNEL_ID_LENGTH = 32  # a Slack channel id is about 11 characters; this only stops absurd input

# Slack ids of the development demo accounts (seed/demo_db.py) start with this. The directory load leaves them alone.
DEMO_SLACK_PREFIX = "DEMO-"

# Paged lists (/people, /audit-log): the page size a client gets by default, and the most it may ask for.
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
