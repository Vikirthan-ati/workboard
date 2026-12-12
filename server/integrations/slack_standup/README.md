# Slack standup bot integration

The standup bot's `/standup` form shows a person's pending Work Board tasks and, when they press Submit, moves the ones
they changed. This folder is the Work Board's half: two endpoints for the bot (a program, not a signed-in person).

## Endpoints (mounted under `/api`, see `routers/`)

Both need the header `X-Service-Token`, the shared secret `STANDUP_INTEGRATION_TOKEN` (32 or more characters,
`openssl rand -hex 32`). Without a usable token the endpoints are off (503 `integration_not_configured`); a missing or
wrong header is 401 `invalid_service_token`. The check is on the router (`security/service_token.py`), and a test fails if
any route under `/api/integrations` skips it. The token lets the bot act for any assignee: keep it in the two `.env`
files only, never in a browser, a log or git.

| Method and path | What it does |
| --- | --- |
| `GET /api/integrations/slack-standup/tasks?slack_user_id=U…` | The person's open tasks that the form shows, already in sections, with the moves each one allows |
| `POST /api/integrations/slack-standup/moves` | Applies the status changes the person made in one Submit (a batch) |

### Pending tasks

A task appears once, under the first section it fits; inside a section the newest update comes first. A Done task is never
shown, nor is a task in Review (it is waiting on the manager, so it is not the assignee's to update, whatever its dates),
and an open task that fits no section gets no card (rules in `services/sections.py`, windows in `states.py`):

1. `blockers`: status Blocked, however old
2. `overdue`: due before today, however old (`days_overdue`)
3. `due_soon`: due today or within 2 days (`days_until_due`)
4. `previous_week`: anything else open that was updated in the last 7 days

Each task carries `moves`: the statuses its assignee may move it to from where it is now, each with `needs_reason`
(from `security/authorization.assignee_transitions_for`; never Done). An unknown, inactive or removed person gets
`{"tasks": []}`, not an error.

### Moves

`{"slack_user_id", "moves": [{"task_id", "to", "note"}], "no_updates": [task_id]}`: up to 100 of each, at least one of the
two lists (otherwise 422). `no_updates` are the tasks whose "No updates" box was ticked in the form: each gets a comment
from its assignee, "No updates yet - from standup submit" (`services/commands.note_no_update`; `forbidden` if the task is
not theirs, `task_done` if it is finished), reported in `no_update_results`. That comment does not change the task's
`updated_at`, so ticking it every week cannot keep a stale task on the form, and it sends no notification. Each move is its own command
(`services/commands.py`, which calls the same `move_task_as_assignee` the assignee's Slack buttons use), so the assignee
rules apply unchanged: only the assignee, only up to Review, and a reason for Blocked and for going back to To Do. One
refused move does not stop the others. The reply has one result per move, in the order sent: `ok` and `status`, or
`code` and `message` (`reason_required`, `invalid_transition`, `forbidden`, `task_not_found`). An unknown person is 404
`person_not_found`.

## What a standup move leaves behind

- **Timeline:** a status entry under the assignee's name with `source = "standup"` (allowed by migration 0023). The board
  reads "moved it from To Do to In Progress by standup submit".
- **A "No updates" tick:** a comment "No updates yet - from standup submit" in the task's Comments, under the assignee's name.
- **The assignee's Slack:** the task's DM card is redrawn, and its thread gets "Task moved To Do → In Progress by standup
  submit" (with the reason on a second line when there is one). Both do nothing if the task has no sent card.
- **Managers:** the usual status notification rows (task creator if still a manager, the team manager and leads; never the
  person who moved it), so the board and Home tab list every task. In Slack each manager gets ONE digest DM per Submit
  instead of one DM per task: `slack/services/notification_dm.send_standup_digest`, which `send_pending` leaves alone for
  `standup` entries. Each task has an **Open task** button that also marks that notification read. A failed digest is
  retried (up to the usual attempt limit); the move itself is never undone by a Slack failure.

The Slack follow-ups run after the reply is sent (background tasks), so a slow Slack never slows the bot's Submit.

## Folder map

```
integrations/slack_standup/
  states.py          section names, windows (2 days, 7 days), limits, SOURCE_STANDUP
  schemas.py         request and response shapes
  services/
    sections.py      pure rule: which section a task is in
    queries.py       find_person, list_pending (reads only)
    commands.py      move_task (writes; one command per move)
  routers/
    pending.py       GET /tasks
    moves.py         POST /moves, then the Slack follow-ups
    __init__.py      one router carrying the service-token check
```

Tests: `tests/test_slack_standup_sections.py` (the section rule), `test_slack_standup_api.py` (token, pending list,
batch move, reason rules), `test_slack_standup_notifications.py` (thread message, digest, retries, skip, builders), and
`test_migrations.py` (0023 up, down and back, keeping standup entries as `slack` on the way down).
