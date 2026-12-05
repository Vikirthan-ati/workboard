# Next-level managers, admin write access and standups by Slack ID

Status: implementation in progress. The agreed look and behaviour is in the clickable mockup (`refdocs/org-mock/`, git-ignored because it uses real names from the org chart). This file has no names or emails.

## 1. Goal

Today one manager runs one team and sees only that team. The company has people above managers (heads, a VP, a CTO) who need to see and run several teams. This plan adds that without changing the one-team-per-person, one-manager-per-team rule.

Three changes, in one piece of work:

1. A **next-level manager** role that leads any number of teams.
2. **Admin** gets write access to every team (it was read-only on boards).
3. **Standups are matched to people by Slack ID**, in any channel. A team's mapped Slack channel is used only to pull people and for the bulk task post.

## 2. Roles

| Role | Sits on | Leads | Notes |
| --- | --- | --- | --- |
| Member | one team | nothing | an assignee; never signs in |
| Manager | one team | that team | one manager per team |
| Next-level manager | no team | many teams | manages the managers of teams, not members |
| Admin | no team | every team | `is_admin` flag, shown as the role "Admin" |

**Ladder.** A role moves one step at a time, because a next-level manager manages managers, not members:

| From | To |
| --- | --- |
| No role yet | Member, Manager |
| Member | Manager |
| Manager | Member, Next-level manager |
| Next-level manager | Manager, Admin |
| Admin | Next-level manager |

Only an admin can set Next-level manager or Admin. A next-level manager can set Member or Manager on people in teams they lead. Every change is audited with who made it, what and when; the reason is optional for everyone (section 10, decision 7).

Side effects, all in one transaction:

- A manager who leaves the post needs a replacement chosen from the team's members, and the old manager becomes a member (or leaves the team for the two top roles).
- Making someone manager demotes the current manager to member.
- Leaving "next-level manager" removes their `team_leads` rows.
- The last admin cannot be changed.
- Moving to Member or Manager from a role that sits on no team means choosing the team.

## 3. Permission matrix

| Action | Member | Manager | Next-level manager | Admin |
| --- | --- | --- | --- | --- |
| Sign in | no | yes | yes | yes |
| See teams | none | own | teams they lead | all |
| Add or remove people, set the team's Slack channel, Pull from Slack | no | own team (as today) | teams they lead | all |
| Create, rename, delete a team | no | no | teams they lead; creating a team makes them lead it | all |
| Change Member / Manager | no | no | people in teams they lead | all |
| Set Next-level manager, Admin; choose teams a next-level manager leads | no | no | no | yes |
| Assign tasks, move cards, comment | own tasks via Slack | own team | teams they lead | all |
| Edit, reject, add suggestions | no | own team | teams they lead | all |

One rule serves tasks and suggestions: you may act on a team if you manage it, lead it, or are an admin. It lives in `server/security/authorization.py`, nowhere else.

## 4. Database: migration `0014`

No existing data moves. Existing admins keep `is_admin`; nobody has the new role yet.

**`people`**
- Widen `ck_people_role` to `member`, `manager`, `next_level`.
- Add `CHECK (role <> 'next_level' OR team_id IS NULL)`.

**`team_leads`** (new): which teams a next-level manager leads.
- `person_id` and `team_id`, both foreign keys with `ON DELETE CASCADE`; primary key `(person_id, team_id)`; index on `team_id`; `created_at`.
- A team can have several next-level managers; each can lead many teams.
- The service checks that `person_id` really holds the role.

**`task_suggestions`**
- Add `decided_by_id` (FK to `people`, set null): who approved or rejected, since more than one person can.
- No flag columns, no channel column.

**Soft delete and `updated_at`** on `teams`, `tasks`, `team_leads`, `task_suggestions`:
- `updated_at` (default now, refreshed on update), `is_deleted boolean not null default false`, `deleted_at timestamptz null`, and a check that keeps the two in step.
- Unique rules ignore deleted rows: team name (case-insensitive) and one-manager-per-team become partial indexes `WHERE NOT is_deleted`.
- Not on `access_audit_log` and `task_activity` (append-only), `login_codes`, `slack_*`, `standup_reads`. Not on `people` (never deleted; `active` covers it).
- Soft delete changes behaviour: `db.delete` for tasks and teams becomes a flag; `ON DELETE CASCADE` does not fire, so the service hides a team's tasks and `team_leads` itself; every query filters `is_deleted = false` through one shared helper; there is a restore path for admins.

`downgrade` drops `team_leads` and the added columns and restores the role check. It first turns any `next_level` people into `member`, or the check would fail.

## 5. Standups by Slack ID

Today every read is by one channel (`reader.list_submissions(channel_id, since)`), and sync, suggest and the team page stop with 409 `standup_channel_not_set` when a team has none.

- **Reader:** new `list_submissions_for(slack_ids, emails, since)` matches `persons.slack_user_id` in any channel. Slack ID is the key; email is only a fallback for standup-app persons without a Slack ID.
- **Sync, suggest, team page:** drop the channel requirement and the 409 on these paths. `channel_empty` becomes `no_posts`.
- **Scheduler:** runs every team that has people, not only teams with a channel.
- **Suggestions stay per person and per team** (`person_id`, `team_id`).
- **No duplicate check across channels:** a person posts one standup, in one channel.
- **A person who changes teams:** their pending and rejected suggestions move to the new team in the same transaction (`move_person_suggestions`). Approved ones stay on the old team with their task. A person who leaves to no team loses their pending and rejected suggestions. Every path that changes a team calls it: add, remove, role change, team delete.
- **No change to `standup_reads`.** The new team has not "read" the person's post, so its next sync reads it once more. The suggest step already skips any title stored for that team and post, so moved suggestions are not duplicated. The only cost is one extra model call for a post that had found nothing.
- The standup channel is no longer shown on suggestions; a post is shown because its author is on a team.

## 6. Mapped channel and the bulk task post

`teams.standup_channel_id` stays, as the team's **mapped Slack channel** (UI label "Slack channel"). It is used for exactly two things:

1. **Pull from Slack**: listing a channel's members to add people.
2. **The bulk task post**: after a bulk upload or a batch of suggestions is added, the bot posts one message and one PDF in the team's mapped channel.

Both keep the "team has no channel" error. `slack/services/announce.py` already posts only to that channel, per team, so a task goes to its own team's channel whoever created it. No change there.

**Assigned by.** The assignee's DM card (`slack/blocks.py: card`) gains `Assigned by: <@creator slack id>`, with a bold-name fallback for demo people as `messages.person()` does. `tasks.creator_id` already holds it. The channel post (`slack/messages.announcement`) gets the team name in its first line (for example "Added tasks · <team>") and the same "Assigned by" line, tagged.

## 7. API

- `PATCH /api/people/{id}/role`: body `{role, reason?, team_id?, replacement_id?}`; enforces the ladder, replacement, last-admin and team rules.
- `PUT /api/people/{id}/leads`: the team ids a next-level manager leads; admin only.
- People and team responses carry `role`, `is_admin` shown as the role, and `lead_team_ids`.
- Suggestions: one endpoint for several teams (`all` or a team id) for the Suggestions page; per-team endpoints stay.
- Tasks: the board query already returns `creator`; the client shows "Assigned by".
- New audit actions: `person.role`, `team.lead_add`, `team.lead_remove`.

## 8. Client (current user-approved behavior)

- **Manage page** keeps the current UI and adds tabs: Teams, Users, and admin-only Audit log. The profile dropdown label is **Manage**.
- **Users tab:** searchable list with a role filter and collapsible Admins, Next-level managers, Managers and Members groups. No "No role yet" group. Role controls show only allowed next steps; leads can be assigned to next-level managers. Trash actions are available where removal is allowed.
- **Teams tab:** retain the existing team sections, search, role filter, rename, Slack channel, Pull from Slack, Add person and delete controls.
- **Board:** show only the selected team's board. Admins and next-level managers choose a team from the dropdown; do not show an aggregate all-team board. Keep the existing search and filters; By Team has a status filter. Create, import and report stay scoped to the selected team. Task creation on a team board uses that team automatically. Cards show "Assigned by".
- **Suggestions:** the team dropdown includes teams outside the signed-in user's own team when they have access, and shares selection with Board. Manual Suggest may be rerun for an unchanged post; cards from older standups are hidden after a newer post appears or a successful current-week sync.
- Keep the existing component colors, styling and modal layout. The create-task dialog has no Slack DM preview.

## 9. Order of work (one reviewable step at a time, on `feature/team-hierarchy` off `dev`)

Progress (tick `[x]` when a step is done and checked; a note after it says what is left):

- [x] 1. Migration `0014` and the models, with a migration test that old rows survive. Done 5 Dec: `server/migrations/versions/0014_team_hierarchy.py`, `models/soft_delete.py`, `models/team_leads.py`; 1082 server tests pass. Not done here (belongs to step 3): no query filters `is_deleted` yet, `db.delete` still erases.
- [x] 2. Authorization rules and the role-change and leads services, with tests. Done 5 Dec: the `can_manage_team` rule (admin, manager or lead), `Person.lead_team_ids`, the role-change service (`PATCH /api/people/{id}/role`), ladder rules in `security/authorization.py`, and the leads service (`PUT /api/people/{id}/leads`) with `team.lead_add` / `team.lead_remove` audit. Role changes and lead assignments follow the approved one-step ladder; leads are restored when reassigned. Step 5 completes the lead-aware team and board queries and multi-team suggestions access. The full backend suite passes 1171 tests.
- [x] 2b. Team slug rule (section 11). Done 5 Dec: migration `0015` stores canonical slugs for existing teams and adds a partial unique index for live teams; server slugification matches the client; create and rename reject slug collisions and the reserved `manageusers` / `suggestions` slugs; tests cover migration backfill and collision refusal, create and rename rules, and slug reuse after soft delete. All 1152 server tests pass.
- [x] 3. Soft delete behaviour and restore, with tests. Done 5 Dec: soft delete for tasks (`delete_task` → `mark_deleted`; `restore_task` added) and teams (`delete_team` → `mark_deleted` for the team, its tasks and its `team_leads` rows, sharing one stamp; pending `slack_outbox` row explicitly hard-deleted since `ON DELETE CASCADE` no longer fires); `set_leads` loads deleted rows too so a re-add restores the existing row; `restore_team` brings back the team and all tasks/leads deleted at the same stamp (5 tests in `test_team_delete.py`); test fixes for the global filter (`include_deleted=True` on three test queries for deleted `TeamLead` rows) and for the new timeline-stays behaviour; two hidden-row tests (`test_a_soft_deleted_task_does_not_appear_on_the_board`, `test_a_soft_deleted_team_is_not_visible_to_the_admin` in `test_task_side_effects.py`). Decided: `task_suggestions` for a deleted team are covered by the existing 3-day purge — no extra handling needed.
- [x] 4. Standups by Slack ID and moving suggestions with a person, with tests. Done 5 Dec: standup reads match team members across channels by Slack ID, with email fallback only for standup-app people that have no Slack ID; sync, suggest and the team page no longer require a mapped channel; the scheduler selects teams that have people. Pending and rejected suggestions move with a person on team changes and are removed when they leave a team; approved suggestions stay with their task. Tests cover cross-channel reads, strict Slack ID matching, email fallback, scheduler selection, channel-free sync and suggestion moves. 131 focused server tests pass; the full backend suite passes 1160 tests.
- [x] 5. Slack "Assigned by" and the endpoints. Done 5 Dec: DM cards include the creator mention or bold-name fallback; channel posts name the team and who assigned the tasks. Team lists include led teams, lead-authorized board queries work, and `GET /suggestions?team=all` or a team UUID returns the caller's suggestions pages. 169 endpoint/Slack tests and 89 API security-surface tests pass.
- [x] 6. Client: Teams page tabs, Users tab, Board, Suggestions. Done 5 Dec: Manage has Teams, Users and admin-only Audit log tabs; Users reuses the team people search, role filter and table styling, with role groups, allowed role changes, lead assignment and removal controls. Admins and next-level managers can select authorized team boards and suggestions; task create/import follows the selected team, while a team page stays team-scoped. Suggestions supports the selected team and removes old-cycle cards after a newer standup or successful current-week sync; manual Suggest can rerun unchanged submissions and the prompt tracks existing work to avoid repeats. Tests updated for the current role, team, task and suggestion behavior.
- [x] 7. Docs: server and client READMEs, `CLAUDE.md`, the work log. Done 5 Dec: hierarchy behavior documented across the server/client feature guides and project instructions; this plan and the work log record the decisions and verified results. `make test`: 296 frontend, 1171 backend and 5 production bundle checks passed. `make typecheck` passed. `make e2e`: all 8 Playwright checks passed.

## 10. Decisions on the open questions

All six are settled.

| # | Question | Decision |
| --- | --- | --- |
| 1 | Soft delete: are team and task deletes restorable, and for how long? | Decided: yes, for teams, tasks and `team_leads`; kept forever. Suggestions keep their existing 3-day purge |
| 2 | Read-records when a person changes team | Decided: no new column; one extra model call at most (see section 5) |
| 3 | Team name in the first line of the channel post, and "Assigned by" in the channel post too? | Decided: add both |
| 4 | Skip duplicate suggestions across channels? | Decided: not needed, one standup per person in one channel |
| 5 | Should a next-level manager see only teams and their managers, or members too? | Decided: they see everything in the teams they lead, members included |
| 6 | An admin who runs a team today: keep them as they are until changed? | Decided: yes |
| 7 | Reasons on admin actions? | Decided: optional for everyone (admin and manager) on create team, change manager, delete team, make or revoke admin, remove person, rename, set channel and role change; add person was already optional. The audit log still records the actor, action and time. Delete team still asks to type the team name. Board reasons (Blocked, back to To Do, send back, reopen) and Done remarks stay required |

## 11. Team names are unique by slug

Two teams must never share a name. The client already turns a name into the URL slug (`slugify`: "NPI Team!" becomes `npi-team`), and it says in its own comment that "A B" and "A-B" collapse to one slug. Today only the lower-cased name is unique, so those two can both exist and share a URL. The rule moves to the slug:

- **Uniqueness is on the slug.** A create or a rename is refused when its slug matches another live team's slug. This covers the same-name case too (same name, any capitals, gives the same slug). Deleted teams do not count, as for the name today.
- **Reserved slugs: `manageusers` and `suggestions`.** A create or rename that gives either slug is refused, because they share the slot of `/manager/:team`.
- **Where.** One `slugify` on the server that gives exactly what the client's does (same steps, same test cases), used by `create_team` and `rename_team` in `identity/services/teams.py`. Errors: 409 `team_name_taken` for a clash (the code that exists today), 422 `team_name_reserved` for the two reserved slugs. A name whose slug is empty (only symbols) is refused as `name_required`.
- **Database.** Migration `0015` adds `teams.slug` (filled for existing teams from their names, `NOT NULL`) and a partial unique index `uq_teams_slug` `WHERE NOT is_deleted`, so two requests at once cannot both pass the check. The case-insensitive name index stays. If two existing teams already share a slug the migration stops and names them; nobody is renamed silently.
- **Client.** `slugify` stays as is; the Teams page shows the server's error on the name field. The client does not decide uniqueness.
- **Tests.** Same name in different capitals; "A B" against "A-B"; a deleted team's slug can be reused; each reserved slug on create and on rename; renaming a team to its own slug (a capital changed) is allowed; the migration test that old teams get slugs.

## 12. Risks

- Soft delete is only as good as the filter: one query without `is_deleted = false` shows deleted data. Mitigation: one shared helper and a test per list endpoint.
- Model calls: the scheduled run now covers every team that has people, not only teams with a mapped channel. It still calls the model only for posts it fetched that match a team member's Slack ID and are new or edited; a team with no new posts, or a post by someone on no team, costs nothing. The existing already-read hash stops repeats.
- A tag in the channel post does not notify someone who is not in that channel; their DM card still arrives.
- Docs now out of date and to be rewritten: `CLAUDE.md` says "Admins read every team's board, read-only", "only the team's manager can change its tasks" and describes standups as read per team channel.
