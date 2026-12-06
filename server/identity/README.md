# identity

Who exists, who is on which team, who runs it, and who can sign in. Everything is under `/api`.

Rules in one paragraph: the directory (people) comes from the Slack workspace: a sync reads `users.list` (200 a page, following Slack's cursor) once on start, every week at `DIRECTORY_SYNC_SCHEDULE`, and when an admin presses "Sync people from Slack"; each run is audited as `directory.sync`, and the people in `BOOTSTRAP_ADMIN_EMAILS` are made admin by it, which is how the first admin gets in. A person has a team role (`member`, `manager` or `next_level`) and, separately, an `is_admin` flag. Only active managers, next-level managers and admins can sign in. An admin creates teams (each starts with one person, who becomes its manager), changes managers, deletes teams, and can add or remove people on any team. A next-level manager must lead at least one team; a manager promoted to next-level starts by leading the team they managed. A manager adds and removes people on their own team. An admin who is also a member or manager keeps both. Every team or membership change is written to an append-only audit log (a database trigger refuses `UPDATE` and `DELETE` on it); role changes are audited, with optional reasons. Removing a next-level manager soft-deletes their directory record and ends their live team leads, while preserving their role and task history. Their open tasks show as needing reassignment. Slack sync can restore them and their previous team leads. The tasks feature writes to the same log: `task.delete` (a snapshot of the deleted task and its timeline, since the timeline goes with the task) and `task.reassign`. The auth feature writes `auth.login` on each Google sign-in (`auth/services/login_audit.py`): the signed-in person is the actor, nothing else is stored. A refused sign-in is written as `auth.login_failed` (reason = the error code `domain_not_allowed` or `not_onboarded`, `details.email`, and the person as actor when the directory knows the email), but only when Google has verified who it is: a cancelled sign-in, a forged `state` or a bad Google answer have no one to name, and anyone could send those without an account. The same email and reason is written once per 10 minutes (`auth/states.py`, `REFUSED_LOGIN_QUIET_SECONDS`).

## Endpoints

| Method and path | Who | File | What it does |
| --- | --- | --- | --- |
| `GET /api/health` | anyone | `server/main.py` | Liveness check. |
| `GET /api/me` | signed in | `routers/people.py` | The signed-in person, with team name. |
| `GET /api/dev/accounts` | nobody (dev only) | `routers/dev.py` | The dev login's account list: every active admin, manager and next-level manager, then up to two plain members flagged `can_sign_in: false` so the refusal can be shown. A 404 `not_found` unless `DEV_AUTH` is on, so it does not exist in production. |
| `GET /api/people?unassigned=&admins=&q=&limit=&offset=` | signed in | `routers/people.py` | One page of the directory for the "Add person" and "Add admin" pickers and the admins list: active people, optionally only those on no team (never managers) or only those with admin access (on a team or not), filtered by name or email (`%` and `_` match literally). Paged, see below. |
| `POST /api/people/sync` | admin | `routers/people.py` | Refresh the directory from Slack. People in Slack are added or refreshed and marked active; if soft-deleted, the person and their previous team leads are restored. People who have left are marked inactive; roles and team assignments are otherwise left alone. Bots, guests and people outside `ALLOWED_EMAIL_DOMAIN` are not listed. A run that would deactivate more than the larger of 20 people or 10% of the directory is refused (`directory_removal_too_large`; forced only from the command line). Written to the audit log as `directory.sync`; at most 3 a minute. Returns `{people, added, reactivated, deactivated, deactivated_on_a_team, new_admins, skipped}`. 501 `slack_not_configured`, 502 `slack_failed` or `directory_empty`. |
| `PATCH /api/people/{id}/role` | admin; a next-level manager for member <-> manager on teams they lead | `routers/people.py`, `services/roles.py` | Move one step along the role ladder. A manager promoted to next-level automatically leads their former team; a teamless admin becoming next-level must choose a team. Body `{role, reason?, team_id?, replacement_id?}`. Audited as `person.role` and `team.lead_add` / `team.lead_remove` as appropriate. 409 `role_unchanged`, `invalid_role_step`, `replacement_invalid`, `last_admin`, `person_inactive`; 422 `team_required`, `replacement_required`. |
| `PUT /api/people/{id}/leads` | admin | `routers/people.py`, `services/leads.py` | Replace the teams a next-level manager leads (`team_ids`; at least one is required). Body `{team_ids, reason?}`. Audited as `team.lead_add` / `team.lead_remove`, one row per team. Ended rows are flagged deleted, and leading the team again clears the flag. 409 `not_next_level`, `leads_unchanged`; 422 `lead_required`; 404 `team_not_found`. People responses carry `lead_team_ids`. |
| `DELETE /api/people/{id}?reason=` | admin | `routers/people.py`, `services/person_removal.py` | Soft-remove a next-level manager. The reason is required and audited as `person.remove`; active team leads end, role and task history remain, and open tasks need reassignment. A removed admin cannot be the last active admin. 409 `not_next_level`, `person_removed`, `last_admin`; 404 `person_not_found`. Returns 204. |
| `PATCH /api/people/{id}/admin` | admin | `routers/people.py` | Make or revoke admin. Body `{is_admin, reason}`. Refuses a no-op and the last active admin. |
| `PATCH /api/people/{id}/read-only` | admin | `routers/people.py`, `services/read_only.py` | Set `{read_only, reason?}` for a non-admin next-level manager. Read-only leads can view led teams but cannot change tasks, comments, suggestions, membership, roles or team settings. Audited as `person.read_only`. |
| `GET /api/audit-log?limit=&offset=` | admin | `routers/people.py` | One page of audit entries, newest first. Paged, see below. Each entry carries `actor_name`, `person_name` and `team_name`, looked up when the page is built (`audit.names_for`); deleted teams use their stored name, and soft-deleted people retain their historical name. |
| `GET /api/teams` | signed in | `routers/teams.py` | Admin: every team. Manager: only their own. |
| `POST /api/teams` | admin | `routers/teams.py` | Create a team. Body `{name, initial_manager_person_id, reason, standup_channel_id}`; the standup channel is required (422 `channel_required` when blank). The person becomes manager. Returns 201. |
| `PATCH /api/teams/{id}/name` | admin, or that team's manager | `routers/teams.py` | Rename a team. Body `{name, reason}`; an admin must give a reason, the manager need not. Audited as `team.rename`. 409 `same_name` and `team_name_taken` (slug unique), 422 `name_required` and `team_name_reserved`. |
| `PATCH /api/teams/{id}/standup-channel` | admin, or that team's manager | `routers/teams.py` | Set, change or clear the standup channel the team's suggestions are read from (`teams.standup_channel_id`). Body `{standup_channel_id (null or blank clears), reason}`; an admin must give a reason, the manager need not. Audited as `team.standup_channel_change`. 409 `same_channel`, 422 `invalid_channel`. |
| `DELETE /api/teams/{id}` | admin | `routers/teams.py` | Delete a team for good. Body `{confirm_name, reason}`. Members go back to no team; the manager returns to member. Returns 204. |
| `PATCH /api/teams/{id}/manager` | admin | `routers/teams.py` | Make another person the manager; the old one becomes a member and stays on the team. Body `{person_id, reason}`. |
| `GET /api/teams/{id}/members` | admin, or that team's manager | `routers/teams.py` | People on the team, manager first. Each person carries `open_task_count`: the tasks assigned to them that are not Done (one grouped query, `members.open_task_counts`). It is `null` on every other endpoint that returns a person. The remove dialog warns with it. |
| `GET /api/teams/{id}/channel-members` | admin, or that team's manager | `routers/teams.py` | A query: who is in the team's Slack channel (its standup channel) and in the directory, for the "Pull from Slack" review. Each person has a `state`: `available`, `on_this_team`, `on_other_team` (with `team_name`) or `unavailable` (inactive, or a manager); `not_in_directory` counts the Slack members the directory does not know. Asks Slack with the bot token (`conversations.members`); a private channel needs the bot invited. Errors say what is wrong: 409 `standup_channel_not_set`, 404 `channel_not_found`, 409 `bot_not_in_channel`, 501 `slack_not_configured`, 502 `slack_failed`. |
| `POST /api/teams/{id}/members/bulk` | admin, or that team's manager | `routers/teams.py` | A command: add the ticked people together. Body `{person_ids (1 to 200), reason}`, reason optional. All or none: the first person who is inactive, on a team or a manager stops it with nothing added (409, the message names them). One audit row per person. Returns the people added. |
| `POST /api/teams/{id}/members` | admin, or that team's manager | `routers/teams.py` | Add a person who is on no team. Body `{person_id, reason}`; the reason is optional. Returns 201. |
| `DELETE /api/teams/{id}/members/{person_id}` | admin, or that team's manager | `routers/teams.py` | Take a person off the team (the dustbin). Optional body `{reason}`. The manager cannot be removed. Returns 204. |

Sign-in: with `DEV_AUTH=true` the caller is named by the `X-Dev-User-Email` header (local only). Otherwise every route except `/api/health` answers 501 `auth_not_configured` until Google sign-in is built.

## Paging

`/api/people` and `/api/audit-log` are paged on the server (the database applies `LIMIT` and `OFFSET`; nothing is sliced in the client). Query parameters: `limit` (1 to 200, default 50) and `offset` (0 or more). A value outside those ranges, or not a whole number, is refused with 422; it is never silently changed. The reply is:

```json
{ "items": [ ... ], "total": 262, "limit": 50, "offset": 100 }
```

`total` counts every match for the filters, not just this page, so a UI can show "101 to 150 of 262". An `offset` past the end returns `items: []` with the same `total`. Order is fixed: people by name then id, audit entries newest first then id, so equal names or equal timestamps never repeat or skip between pages. Teams and a team's members are not paged: there are a handful of teams and a team has tens of people at most. Limits live in `states.py` (`DEFAULT_PAGE_SIZE`, `MAX_PAGE_SIZE`).

## Errors

Every failure is `{"detail": {"code", "message"}}`; match on `code`.

| Status | Codes |
| --- | --- |
| 401 | `not_authenticated` |
| 403 | `domain_not_allowed`, `not_onboarded`, `forbidden` |
| 404 | `team_not_found`, `person_not_found`, `not_on_team`, `channel_not_found` |
| 409 | `team_name_taken`, `person_inactive`, `already_manager`, `already_on_team`, `same_manager`, `person_unavailable`, `is_manager`, `admin_unchanged`, `last_admin`, `not_next_level`, `leads_unchanged`, `person_removed` |
| 422 | `reason_required`, `reason_too_long`, `name_required`, `team_name_reserved`, `confirmation_mismatch`, `lead_required`, `team_required`, `replacement_required`, `invalid_input` (text the database cannot store, such as a NUL character; any endpoint, nothing is written). A malformed body, id or paging value is also 422, but in FastAPI's own shape (`detail` is a list), not `{code, message}`. |
| 501 | `auth_not_configured`, `slack_not_configured` |
| 502 | `slack_failed` |

## Folder map

```
server/identity/
├── routers/
│   ├── __init__.py        assembles the one `router` (teams + people)
│   ├── teams.py           team and member endpoints
│   ├── people.py          /me, /people, admin toggle, audit log
│   └── dev.py             /dev/accounts (only while DEV_AUTH is on)
├── services/
│   ├── lookup.py          get_team / get_person (queries, 404 if missing)
│   ├── teams.py           list_teams, get_team_with_count; create_team, change_manager, delete_team
│   ├── members.py         list_members, get_member; add_member, add_members, remove_member
│   ├── channel_members.py list_channel_members (a query: the team's Slack channel matched to the directory)
│   ├── directory_sync.py  sync_directory, sync_from_slack (commands: the people from Slack); members_from_slack, people_in_slack, last_run (queries)
│   ├── person_removal.py  remove_next_level_manager (soft-remove command)
│   ├── admin_access.py    set_admin
│   ├── directory.py       search_people (the picker, one page + total)
│   ├── dev_accounts.py    list_dev_accounts (the dev login's list)
│   └── audit.py           record, clean_reason, list_entries (one page + total)
├── directory_scheduler.py the weekly people sync from Slack: `python -m identity.directory_scheduler [--once] [--allow-large-removal]` (the `directory-sync` service; `make db-sync-people`, `make prod-sync-people`)
├── schemas.py             request and response models
└── states.py              audit action names (including `directory.sync`)
```

Shared code used here, kept outside the feature: `server/models/` (tables), `server/security/` (`authentication.py` who is calling, `authorization.py` what they may do), `server/database/`, `server/core/` (settings, `AppError`), `server/migrations/` (Alembic).

## Conventions

- **Command-query separation.** A service function either changes data (a command: checks, writes, records the audit row, commits once, returns nothing) or reads data (a query: changes nothing). A router runs the command, then a query to build the response. A command that creates something takes the new id from the caller.
- Permission rules live in `security/authorization.py` and nowhere else (the client has no copy; it reads what the API says). Change a rule there with a test.
- The database also enforces what it can: unique team manager, unique lowercase team names, one manager-role person per team, and an append-only audit log (a trigger refuses `UPDATE` and `DELETE`). The rule "a team's manager is on that team" is enforced by the services and tested, not by a trigger.

## Not built yet

- Google sign-in (last): `GET /auth/google`, `GET /auth/google/callback`, `GET /auth/google/exchange?code=`, a new `server/auth/` feature; planned in `docs/DEPLOYMENT.md` and `docs/WORKLOG.md` (step 9).
- (Reassigning a task now sends the new assignee a Slack DM card with the earlier thread under it; see `server/slack/README.md`.)

Tasks are built (`server/tasks/README.md`): a removed person's open tasks show as "needs a new owner", and a deleted team takes its tasks with it.

Tests: `server/tests/README.md`.
