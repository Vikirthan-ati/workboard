# Task updates: Slack DMs, Home-tab Updates, header bell and task links

Status: steps 1–6 are implemented on `feature/reply-notifications`, stacked on the existing `team-hierarchy` PR, but have not been tested or tried in the browser. The database is the source of truth for unread replies and status changes. The bot Home tab has an **Updates** button beside its task filters; each item offers **Open task** and **Mark as read**. Members keep the existing task DM thread and do not see the manager Updates button. This file has no names or emails.

## 1. Goal

When an assignee replies or anyone changes a task's status, the managers responsible for that team hear about it and can jump straight to the task. The activity is saved on the task timeline and shown in the assignee's Slack task thread.

Three parts, one piece of work:

1. A **notification** per recipient, stored in the database.
2. Three ways to see it: a **Slack DM** from the Work Board app, a manager-only **Updates** view in the bot Home tab, and one **bell in the app header** listing only the signed-in person's unread updates, plus a task-card dot scoped to that same person. Rows, counts, task dots and read actions are private to each recipient.
3. A **link to the task** that opens its side panel: a role-neutral `/tasks/:taskId` inside a role-based route map, `/admin/...` and `/manager/...` (section 5), with the role checked once per tab. The same piece renames Teams (admin) and My team (manager) to **Manage users**.

Not in scope: separate manager-style update notifications for members, notifications for task edits or reassignments, email, browser push. Members continue to see task activity in their existing Slack DM thread.

## 2. Who gets it

Triggers are assignee replies and status changes. The person who caused the update is never a recipient.

| Person | Gets it? |
| --- | --- |
| The team's manager | Yes, if active and not the actor. |
| An active next-level manager assigned to lead the team | Yes, if not the actor. |
| The task creator | Only if they are an active manager or next-level manager who can manage the team. |
| A member, admin-only person, unrelated manager or unrelated lead | No. |

- Duplicates are removed: one person gets one notification per activity.
- Recipients must be active managers who can manage the team's board. The responder is excluded, and duplicate roles produce one notice. If the task creator is removed or deactivated, the team manager and active assigned leads can still get it. A team with no eligible managers produces no notification (the reply is still on the timeline).
- `creator_id` is set once when the task is created and does not change on reassignment, so "assigned by" is stable.

## 3. Read state

The database `read_at` value is the source of truth, scoped per recipient. An update is read only after the database commit succeeds. A notification is read when its recipient does any of:

1. clicks it in the Work Board bell panel;
2. clicks **Mark as read** in the bot Home-tab Updates view;
3. clicks **Open task** in a Slack DM or Home update and opens its Comments tab (`?n=<id>`);
4. opens that task's Comments tab by another route. This marks all of that person's unread updates for that task.

One person reading does not clear another person's copy. The Home-tab Updates view includes unread Done tasks and keeps each item until a database read succeeds. Read rows are kept with `read_at` set for 30 days, then may be pruned. Read notifications are not shown in the bell or Updates view.

## 4. Slack message

A DM from the Work Board app to each manager recipient for a reply or status change, recorded in the activity transaction and sent after commit.

```
Task #42 · Wire harness drawing review
Assignee @Ravi Kumar sent a reply:
> Checked the drawing. Can we move the due date to Friday? ...
NPI · In Progress · Due 12 Dec
[ Open task ]
```

- `Task #<n>` is `tasks.number` (it exists: one counter for every task).
- The assignee is a real Slack mention built from their Slack ID, with a bold-name fallback for demo people, as `messages.person()` does.
- The reply is cut to about 200 characters.
- **Open task** is a link button to `<app url>/tasks/<task id>?tab=comments&n=<notification id>`.
- Status DMs show the actor and transition, for example `To Do → In Progress`, with any reason or remarks.
- Block Kit lives in `slack/blocks.py` next to the other cards. Message text for the fallback notification: `Task #42: <name> sent a reply`.
- If Slack is not configured (`slack_configured` false) or the recipient has no Slack ID, no DM is sent; the bell and Home-tab Updates view still use database state.

## 5. Routes and role guards

This reverses one earlier rule. `CLAUDE.md` and `client/ARCHITECTURE.md` say the URL is only the page and the open task is kept in `sessionStorage`. A link has to carry the task, so the URL carries it now. Everything else about the board view (tick, person, filters, search) stays in `sessionStorage`.

Decided 5 Dec: the URL says which area you are in. Everything an admin uses is under `/admin`, everything a manager or a next-level manager uses is under `/manager`. The team comes before the task id in a task URL, and the task id alone follows it (no `/task` or `/tasks` segment). Only `/`, `/login` and `/tasks/:taskId` are role-neutral. Team names in the examples (`npi`) are slugs of the team name.

| URL | Who | Page |
| --- | --- | --- |
| `/login` | anyone | Sign-in; `?next=<path>` returns to a link after sign-in |
| `/` | signed in | No screen of its own. Redirects (replace) to `/manager` for anyone who runs or leads a team (an admin who runs a team included), else to `/admin/manageusers` for an admin. Anyone else sees the "not on any team yet" page here, with no redirect |
| `/tasks/:taskId` | signed in | The only link put in Slack and the bell. One `GET /tasks/{id}`, then a replace-redirect to `/manager/<team>/<id>` (a task on a team they manage or lead) or `/admin/teamboards/<team>/<id>` (admin). Neither: "You cannot open this task". Keeps `?tab=` and `?n=` |
| `/admin` | admin | No screen; redirects to `/admin/manageusers` |
| `/admin/manageusers` | admin | **Manage users** (was Teams): tabs Teams, Users, Audit log, every team |
| `/admin/teamboards` | admin | Every team's board with the team dropdown ("All teams" first; was `/boards`) |
| `/admin/teamboards/:team` | admin | One team's board (was `/boards/:team`) |
| `/admin/teamboards/:team/:taskId` | admin | That team's board with the task's side panel open; `?tab=comments`, `?n=<notification id>` (marks it read) |
| `/admin/suggestions` | admin | Suggestions across teams |
| `/manager` | manager, next-level manager | A manager's own board; a next-level manager's team-wise board of every team they lead, with the team dropdown |
| `/manager/:team` | same | One team's board (for a plain manager the same as `/manager`) |
| `/manager/:team/:taskId` | same | That team's board with the side panel open; `?tab=`, `?n=` |
| `/manager/manageusers` | same | **Manage users** for their own team, or for the teams a next-level manager leads (was My team at `/team`) |
| `/manager/suggestions` | same | Suggestions for their team or teams (was `/suggestions`) |
| anything else | | A wrong URL, or an area the person is not in, redirects (replace) to their home: an admin to `/admin/manageusers`; a manager or next-level manager (and an admin who runs or leads a team) to `/manager` |

- `/tasks/:taskId` makes one `GET /tasks/{id}` (exists) to learn the team, and that response seeds the task query cache so the panel does not fetch it again.
- A task URL with a valid task id but the wrong team slug (for example after a team was renamed) redirects to the right slug. The task id is the key.
- Closing the panel goes to `/manager/<team>` or `/admin/teamboards/<team>`.
- `/manager/manageusers` and `/manager/suggestions` share the slot of `/manager/:team`, and the fixed path wins, so a team named "Manage users" or "Suggestions" would be unreachable. The server refuses team names whose slug is `manageusers` or `suggestions`, on create and rename (with a test). The admin routes are safe: `/admin/teamboards/:team` and `/admin/teamboards/:team/:taskId` differ in length.
- Access is always checked on the server. A 403 shows a plain "You cannot open this task" page. A deleted or missing task (`task_not_found`) returns the person to their board. The panel shows whatever `actions` the server returns for that person (the read-only gate is gone, hierarchy plan). Not checked: whether two team names can give the same slug (for example "A B" and "A-B"); if they can, team names need a uniqueness check on the slug.
- `next` after sign-in is only followed when it starts with `/` and not `//` (no open redirect).

**Verify the role once per tab, no repeated calls**

- Who you are comes from one query, `ME_KEY` (`GET /me`), fetched once by `AppShell` after sign-in. The session already lives in `sessionStorage`, so a new tab is a new session and one fetch.
- Change `useCurrentUser` from `staleTime: 15_000` (it refetches on navigation after 15 s) to `Infinity`, with no refetch on focus, mount or reconnect, and `gcTime: Infinity` so it is not dropped while the app is open. The cached role lives exactly as long as the login session: it is cleared when the session ends (sign-out, a 401 from an expired or revoked token, "Sign in as…") and the next sign-in fetches it fresh. Not checked: whether session tokens expire on a timer; if they do, the 401 path above is what ends the cache.
- The guards are layout routes, one for `/admin` and one for `/manager`. They read the cached `me` and make no network call; the views stop re-checking `me.isAdmin` themselves (`BoardView` does today).
- The cached role is refreshed only on: sign-in, sign-out and "Sign in as…" (`qc.clear()`), the person changing their own role or team, and a 401 or 403 from the server (invalidate `ME_KEY` once, then the guard re-runs). A role changed by someone else while a tab is open shows at the next blocked call or on reload. That is acceptable because the server is the real gate; the guard only decides what to show.
- Anything that changes often (header counts, the bell, assignable people) is its own query with its own polling and does not live in the once-only `me`. Not checked: what else `getMe` returns today; step 1 starts by listing it.

**Old URLs.** Kept as client-side redirects for one release, no calls: `/boards` to `/admin/teamboards`, `/boards/:team` to `/admin/teamboards/:team`, `/team` to `/manager/manageusers`, `/suggestions` to the person's own suggestions page. The old `/admin` (Teams) is now the prefix, so a bookmark of it lands on `/admin/manageusers`.

**Rename Teams to Manage users.** The avatar-menu entry, the page title and the route (`/admin/manageusers`, and `/manager/manageusers` for My team) change; inside the page the tabs stay Teams, Users and Audit log. In code `TeamsView` becomes `ManageUsersView` in `features/admin` (folder unchanged). Places that say "Teams portal" or "Teams page" to update: `CLAUDE.md` (several lines), `client/ARCHITECTURE.md`, `features/admin/README.md`, the e2e specs and the walkthrough, and `plan/TEAM_HIERARCHY.md` ("Teams page" and its Users tab), which is its owner's to change when that branch merges.

## 6. Database: migrations `0017`–`0019`

New table `notifications`:

| Column | Notes |
| --- | --- |
| `id` | UUID, primary key |
| `recipient_id` | the person notified, foreign key to `people` |
| `task_id` | foreign key to `tasks` |
| `activity_id` | the `task_activity` row that caused it |
| `kind` | checked values: `reply`, `status` |
| `created_at` | |
| `read_at` | nullable; empty means unread |

- Index on `(recipient_id, read_at, created_at desc)` for the bell and Home-tab Updates view.
- Unique `(recipient_id, activity_id)`, so a retry cannot notify twice.
- `0019` extends the original reply-only kind check to accept `status` for existing databases; `0017` includes both kinds for fresh installs.
- Task deletion: the hierarchy plan makes task and team deletion a soft delete (`is_deleted`), so the cascade does not fire. Notification queries join `tasks` and filter on the shared not-deleted helper from `server/models/soft_delete.py`; a hard purge, if one ever exists, cascades.
- Notification rows are not audit records; they can be pruned. Nothing here goes in `access_audit_log`.
- Add the model under `server/models/` and cover it in `test_migrations.py` and `test_database_rules.py`, as the hierarchy work does.

## 7. API and code

New server feature folder `server/notifications/` (`routers/`, `services/`, `schemas.py`, `states.py`, `README.md`), following command-query separation:

| Method and path | Kind | What it does |
| --- | --- | --- |
| `GET /notifications` | query | The manager's unread replies and status changes, newest first. Each row includes kind, actor, summary, task, team and time |
| `GET /notifications/unread-count` | query | The number for the bell badge |
| `POST /notifications/{id}/read` | command | Marks one of the caller's notifications read (404 for someone else's) |
| `POST /notifications/read-all` | command | Marks all the caller's unread read |
| `POST /tasks/{id}/comments-seen` | command | Marks the caller's unread notifications for that task read (rule 3 in section 3) |

- Commands `notify_reply` and `notify_status`: pick recipients (section 2), insert rows, and record one Slack DM per recipient in the same transaction as the activity. Status changes are recorded from Work Board and Slack task controls.
- The Slack send lives in `server/slack/services/` beside `dm.py` (one concern per file), reusing its outbox pattern.
- Board query: each task returns `unread_updates` (true when the caller has an unread notification for it) for the card dot.
- Permission: a person only ever lists, counts, reads or marks their own rows. A manager, lead or admin who is not a recipient sees no copy in their bell; task access still follows the normal server authorization rules. Nothing about notifications goes in a router; recipient selection reuses the "can act on this team" function in `server/security/authorization.py`.
- Tests: recipient rules (team manager, assigned next-level lead, eligible manager creator, member/admin/unrelated lead, removed people and the replier), read rules (the three), isolation between recipients, soft-deleted tasks hidden, retry does not duplicate, `next` redirect only accepts local paths.

## 8. Client

New feature folder `client/src/features/notifications/` (components, `hooks/`, `index.ts`, `README.md`), following the architecture rules: calls in `services/`, wire types in `backendTypes.ts`, mappers, query keys through `app/constants/queryKeys.ts`.

- **Bell** in `AppShell`'s header, left of the avatar, Phosphor `Bell` icon, red count badge, hidden at zero. Count polled every 30 seconds.
- **Updates panel** in Slack Home, opened by a button beside the task filter dropdowns; each unread item has **Open task** and **Mark as read**. Members do not see the manager Updates button.
- **Bell panel** (Radix menu): header "Updates" with **Mark all read** and the unread count; items identify reply or status change, actor, task and team. The empty state is "No unread updates". Opening an item goes to `/tasks/:id?tab=comments`; the server checks access again.
- **Card dot** on `TaskCard` from `unread_updates`.
- **Routes** in `App.tsx` as in section 5: `/admin` and `/manager` layout routes with `RequireRole`, the task routes, the `/tasks/:taskId` redirector, old-URL redirects, and a catch-all that sends a wrong URL to the person's home. `?next=` on the login page, `useBoardParams` seeds `taskId` from the route, the task sheet reads `?tab=`, `useCurrentUser` with `staleTime: Infinity`. Menu items in `AppShell` point at the new paths; "Teams" becomes "Manage users".
- AtiUI tokens only, no hex, no `dark:`; check in light and dark. Component tests for the panel and the route; add the flow to the Playwright smoke test and the walkthrough.
- Docs to change in the same work: the "URL is only the page" lines in `CLAUDE.md` and `client/ARCHITECTURE.md`, the feature READMEs, `docs/WORKLOG.md`.

## 9. Depends on `TEAM_HIERARCHY`

- Migration number `0017` follows `0016_people_soft_delete` (which follows the hierarchy PR's `0014` and `0015` migrations).
- "Can act on this team" (manage, lead or admin) in `server/security/authorization.py`, used to pick and to check recipients.
- Next-level manager role and `team_leads`.
- Soft delete helper for tasks and teams.
- The read-only board gate is removed, so the task panel needs no `read_only` branch.
- Team names are unique, checked on the slug and not only on the name. Today `uq_teams_name_lower` makes names unique ignoring case (among teams not deleted), but `slugify` also drops punctuation and collapses spaces, so "A B" and "A-B" are different names with the same slug `a-b`, and `/manager/a-b` could not tell them apart. The hierarchy work should refuse a create or rename whose slug matches another team's, and refuse the slugs `manageusers` and `suggestions` (section 5).

## 10. Order of work (one reviewable step at a time)

- [x] 1. Routes and guards: the `/admin` and `/manager` map, `RequireRole`, the catch-all, old-URL redirects, `/tasks/:taskId`, `?tab=`, `?next=` on login, `useBoardParams` seeding, once-per-tab `ME_KEY`, reserved team-name slugs on the server, and Teams / My team renamed to Manage users. Targeted client tests pass; browser review has not been done.
- [x] 2. Migrations `0017`–`0019`, notification model, and database constraints for reply and status items (implemented; not run).
- [x] 3. Manager-scoped reply/status notifications, read API, task dot, and tests (implemented; not run).
- [x] 4. Slack DM outbox for replies and status changes (implemented; fake Slack tests not run).
- [x] 5. Work Board bell and per-task unread marker (implemented; client tests not run).
- [x] 6. Slack Home-tab Updates button, database-backed Mark as read, Open task, and member visibility (implemented; Slack tests not run).
- [ ] 7. Run full tests using synthetic/fake credentials, then commit and open the PR.

Keep each step a separate, reviewable slice with its tests and docs. This work branches from `main` and stacks on the existing `team-hierarchy` PR; do not wait for that PR to merge first. The user requested the full test suite (with fake external credentials), then a commit and PR.

## 11. Open questions

| # | Question | Proposed |
| --- | --- | --- |
| 1 | Recipients | Team manager and assigned next-level leads; task creator only when they are an eligible manager; exclude members, admins, unrelated leads and the replier |
| 2 | Task link button text | "Open task" |
| 3 | Should next-level managers have a "follow this team" switch to get every reply? | Not needed; assigned team leads receive replies for their team |
| 4 | How long are read notification rows kept? | 30 days; they are not shown in the bell |
| 5 | Reply preview length in Slack | About 200 characters |
| 6 | Poll or push for the bell count? | Poll every 30 seconds; push is not worth it for this |
| 7 | Route layout | Decided 5 Dec: `/admin` and `/manager` prefixes (next-level managers use `/manager`), `/manageusers` under each, team then task id in task URLs, wrong URL goes to the person's home (section 5) |
| 8 | An admin who also runs or leads a team: where does a wrong URL send them? | `/manager`, same as `/` |

## 12. Risks

- Reply storms: a chatty assignee creates one notification and one DM per reply. If that proves noisy, collapse replies on the same task within a few minutes into one row. Not built in the first cut.
- The Comments-tab rule (3 in section 3) clears notifications the person has not looked at in the bell; that is intended, since the reply is on screen.
- The once-per-tab role means a changed role is not seen live in an open tab. The server still refuses what the person may no longer do, and a 401 or 403 refreshes the role.
- Deep links change the "no ids in the URL" decision. Nothing grants access through the URL; the server checks every request.
- Slack DMs can fail or be delayed. The bell is the source of truth; the DM is a convenience and is sent through the outbox so a failure does not lose the notification.
