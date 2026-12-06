# tasks

The board: tasks, their timeline and comments, the board query and the team report. Everything is under `/api`.

Rules in one paragraph: a task belongs to one team and is assigned to an active person on that team (the manager counts). The team's manager, a next-level manager who leads it, and an admin may act on that team's tasks. Admins and next-level managers choose one team board at a time; there is no all-team board. The moves between To Do, In Progress, Blocked, Review and Done are fixed (`security/authorization.py`); blocking, moving back, sending back and reopening need a reason, and every move into Done needs remarks, stored on the timeline entry. A task can be deleted only while To Do or In Progress. Comments are timeline entries of kind `comment`, allowed on any task that is not Done. Done cards stay on the board, the most recently closed on top. Overdue, due soon and "needs a new owner" are calculated, never stored.

## Endpoints

| Method and path | Who | File | What it does |
| --- | --- | --- | --- |
| `GET /api/board?team=&person=&filter=&attention=&limit=&show=&q=` | manager (own team), lead (led teams), admin (any) | `routers/board.py` | `q` is the search box: it keeps the cards whose title contains the text (any case) or whose task number is the one typed (`33` or `#33`, at most 100 characters); the stats, filter counts and column totals follow it. Returns the selected team's cards and actions. `filter` is a comma list of `needs_review`, `overdue`, `blocked`, `due_week`; an unknown one is 422. `attention=true` keeps only what needs attention. The caller must choose a team when not on one. Open columns come overdue first, then soonest due (undated last), then most recently changed; Done most recently closed first. `limit` caps the cards per column (all when left out) and `show=todo:10,done:15` raises it for single columns ("Load more"); a bad `show` is 422 `invalid_show`. The counts always cover every card. |
| `POST /api/tasks` | manager (own team), lead or admin (selected team) | `routers/tasks.py` | Create on the authorized team. Body `{title, description?, priority?, due_at?, assignee_id, team_id?}`. Returns 201 with the task. |
| `GET /api/tasks/import/template?team=` | manager (own team), lead or admin (selected team) | `routers/imports.py` | The `.xlsx` to fill in, built for the selected team's active members; the upload matches assignees by email. |
| `POST /api/tasks/import?team=` | manager (own team), lead or admin (selected team) | `routers/imports.py` | Multipart `file` (the filled-in `.xlsx`, at most 2 MB and 500 rows). Creates every task on the selected team in one transaction, or none. `?preview=true` runs every check and saves nothing; `?rows=2,5` adds only selected preview rows. Errors identify each invalid row and column. |
| `GET /api/tasks/{id}` | manager of that team, any admin | `routers/tasks.py` | The task and its timeline (oldest first, comments included). |
| `PATCH /api/tasks/{id}` | manager, lead or admin with access to the task's team | `routers/tasks.py` | Change only the fields sent; `due_at: null` clears the date. One timeline entry per field that really changed; a new assignee is a `reassign` entry and also a `task.reassign` row in the audit log. |
| `DELETE /api/tasks/{id}` | manager, lead or admin with access to the task's team | `routers/tasks.py` | Only while To Do or In Progress. Soft-delete the task; a `task.delete` audit row keeps a snapshot of the task and timeline. |
| `POST /api/tasks/{id}/status` | manager, lead or admin with access to the task's team | `routers/tasks.py` | Move a card using the allowed transition and reason rules. `completed_on` is the actual finish date for Done. |
| `POST /api/tasks/{id}/comments` | the team's manager, or any admin on any team | `routers/tasks.py` | Add a comment (not on a Done task). Body `{body}`. Returns 201 with the timeline entry. |
| `GET /api/reports/team?from=&to=&team=&person=` | manager (own team), lead (led teams), admin (any) | `routers/reports.py` | Per person and in total, for all time and for the period `from` to `to` (dates, `from` not after `to`). |

Every task comes back with `actions` (`can_edit`, `can_delete`, `can_change_assignee`, `can_comment`, `transitions`), so the UI shows only what the server would allow for the selected team.

## Errors

Every failure is `{"detail": {"code", "message"}}`; match on `code`.

| Status | Codes |
| --- | --- |
| 400 | `choose_team` (an admin with no team of their own asked for a board without `team`) |
| 401 | `not_authenticated` |
| 403 | `forbidden` (not this team's manager, or not allowed to read it), `no_team` |
| 404 | `task_not_found`, `team_not_found`, `activity_not_found` |
| 409 | `invalid_transition`, `not_deletable`, `task_done` |
| 422 | `import_invalid`, `invalid_file`, `empty_file`, `too_many_rows`, `file_too_large` (bulk upload), `reason_required`, `title_required`, `comment_required`, `invalid_assignee`, `unknown_filter`, `invalid_range`, `invalid_input` (text the database cannot store, such as a NUL character). A malformed body, id or date is also 422, in FastAPI's own shape. |

## Folder map

```
server/tasks/
├── routers/
│   ├── __init__.py        assembles the one `router` (board + reports + tasks)
│   ├── board.py           GET /board
│   ├── imports.py         GET /tasks/import/template, POST /tasks/import (before tasks.py)
│   ├── reports.py         GET /reports/team
│   └── tasks.py           the task endpoints
├── services/
│   ├── lookup.py          get_task, get_task_and_team (404 if missing), own_team
│   ├── import_template.py the spreadsheet template and the "Name (email)" labels
│   ├── import_parse.py    parse_upload: the sheet into rows, with per-row errors
│   ├── activity.py        record one timeline entry (adds the row; the command commits)
│   ├── commands.py        create_task, import_tasks, update_task, delete_task, move_task, add_comment
│   ├── queries.py         resolve_board_team, get_board, get_task, get_task_detail, get_activity
│   └── report.py          report_counts (pure), get_team_report
├── rules.py               overdue, due soon, due this week, needs a new owner, needs attention (pure)
├── schemas.py             request and response models
└── states.py              length limits and timeline field labels
```

Shared code used here, kept outside the feature: `server/models/tasks.py` (`Task`, `TaskActivity`), `server/security/authorization.py` (who may act, the allowed moves), `server/identity/services/lookup.py` (`get_team`, `get_person`), `server/database/`, `server/core/`, `server/migrations/versions/0002_tasks.py`.

## Conventions

- **Command-query separation.** `commands.py` functions check, write, commit once and return nothing; a command that creates something takes the new id from the caller. `queries.py` and `report.py` read and change nothing. A router runs the command, then a query to build the response.
- Permission rules live in `security/authorization.py` and nowhere else: the client has no copy and only reads the `actions` each task comes back with. The calculated facts (overdue, due soon) live in `rules.py`; the client's date helpers in `client/src/app/domain/dates.ts` only format them. Change a rule here with a test.
- Deleting a team writes one `task.delete` snapshot per task (`services/deletion_audit.py`, shared with the single-task delete) plus the team's own `team.delete` row.
- The database enforces what it can: check constraints on status, priority, kind and source; deleting a team deletes its tasks and their timeline; `task_activity` refuses `UPDATE` (a trigger), except that a person leaving may null `actor_id`. `DELETE` is allowed there only so a deleted task or team can take its history with it, so the timeline is edit-proof, not delete-proof.

## Not built yet

- Slack: `accepted_at` on tasks and the comment `source = slack` exist, nothing writes them (Phase 2).
- An open-task count per person is done (`open_task_count` on `GET /teams/{id}/members`, see `server/identity/README.md`; it lives in identity because the members list is identity's).
Tests: `server/tests/README.md`.
