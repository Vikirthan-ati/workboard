# standups

Tasks proposed from the standup notes. The standup app (another team's, SQLite) keeps the notes; we only read them, through a read-only connection set by `STANDUP_DB_URL`. A team's members are matched to standup authors by Slack ID across channels, with email fallback only when the standup author has no Slack ID. The team's mapped Slack channel is still used for pulling people and bulk task announcements, not for suggestion reads. A manual Suggest call asks the language model for tasks and stores checked results; nothing is on a board until an authorized reviewer adds it.

**Automatic sync.** The `scheduler` service (`python -m standups.scheduler`; `make scheduler-dev` locally) reads teams with people at the times in `STANDUP_SYNC_SCHEDULE` (India time, for example `tue 12:00, wed 12:00`) and runs suggestion generation. Unchanged posts are skipped by the scheduled job. Empty means never automatically. A whole-team Sync button checks the standup database without calling the model; it records `teams.standup_synced_at` even when no posts are found. After a successful current-week sync, old suggestion cards are hidden for people who did not post. A person with no post this week reads "Standup not found · checked <date, time>" (before the first sync it reads "Not synced yet"). A manual Suggest call can be repeated for an unchanged post. The model comes from `LLM_PROVIDER`, `LLM_MODEL` and `LLM_API_KEY` in `.env`.

How a suggestion lives: `pending` until the manager edits, rejects or adds it. A rejected one can be restored for 3 days. Pending and rejected ones are removed 3 days after they last changed (at the next sync), and also as soon as the same person's newer standup is read: a newer standup replaces what their older ones proposed (done before the model reads it, and undone if the model call fails). After a successful sync in a new week, previous-week cards are hidden for people who have not posted; when a newer post is visible, that person's older cards are hidden too. Approved suggestions remain stored and linked to their tasks, but old cards leave the Suggestions page. The page shows the day each person actually posted (`posted_at`, the standup app's `created_at`, stored there in UTC), not the standup's date. Manual Suggest can be run repeatedly for the same post; identical suggestions from that post are still filtered. The scheduled job skips posts whose text hash has not changed, avoiding repeated model calls. Adding is all or nothing: the first task that breaks a task rule stops it and none are created.

## Endpoints

All under `/api`. Every endpoint needs a signed-in person (401 otherwise).

| Method and path | Who | File | What it does |
| --- | --- | --- | --- |
| `GET /api/standups/channels` | admin, manager, next-level manager | `routers/channels.py` | Every channel in the standup database, by name (`slack_channel_id`, `name`), for the channel picker. Read-only next-level managers can use it to view their teams. |
| `GET /api/standups/channels/{channel_id}` | admin, manager, next-level manager | `routers/channels.py` | A query: the name of a channel id (letters and digits, 3 to 32), shown beside the id on the team page. The standup database's own list answers first (no Slack call); an id it does not list is asked of Slack. 404 `channel_not_found`, 409 `bot_not_in_channel`, 501 `slack_not_configured` (neither is set up), 502 `slack_failed`, 422 for a malformed id. |
| `GET /api/suggestions?team=<id or all>` | manager, lead or admin with access to the selected team(s) | `routers/suggestions.py` | One or all authorized team pages; each includes its people, latest standup and recent suggestions. The per-team `/teams/{id}/suggestions` route remains available. |
| `GET /api/teams/{id}/suggestions` | manager, lead or admin with access to the team | `routers/suggestions.py` | Per-team page: each person, the latest current-week standup and suggestions still visible under the lifecycle rules above. |
| `POST /api/teams/{id}/suggestions/sync` | manager, lead or admin for the team | `routers/suggestions.py` | Read this week's submissions across channels (dated on or after this week's Monday), record "Last sync", return the fresh page. No model call. |
| `POST /api/teams/{id}/suggestions/suggest?person_id=` | manager, lead or admin for the team | `routers/suggestions.py` | Propose tasks from this week's posts. Manual requests can rerun unchanged posts; duplicate and similar suggestions from this week's standup are filtered. With `person_id`, process only that person. |
| `POST /api/teams/{id}/suggestions/add` | manager, lead or admin for the team | `routers/suggestions.py` | Body `{suggestion_ids, due_dates?}`. A due date is required for every selected suggestion; creates tasks assigned to each suggestion's person, all or nothing. |
| `PATCH /api/suggestions/{id}` | manager, lead or admin for the suggestion's team | `routers/suggestions.py` | Change a pending suggestion: title, description, priority, person, start or due date. |
| `POST /api/suggestions/{id}/reject` | manager, lead or admin for the suggestion's team | `routers/suggestions.py` | Reject a pending suggestion. |
| `POST /api/suggestions/{id}/restore` | manager, lead or admin for the suggestion's team | `routers/suggestions.py` | Bring back one rejected in the last 3 days. |

The server allows the team's manager, a next-level manager who leads it, or an admin to act on its suggestions.

## Rate limits

Every signed-in endpoint counts against 300 calls a minute per login (one signed-in manager or admin; all their browsers and tabs share it). Two are tighter, per login, because they cost something: **suggest** (`POST /api/teams/{id}/suggestions/suggest`, whole team or one person) is 3 a minute since it runs the language model, and the Slack-backed lookups (`GET /api/standups/channels/{id}` here and `GET /api/teams/{id}/channel-members` in identity, and the read-only `POST .../suggestions/sync`) share 20 a minute. Over a limit is 429 `rate_limited` with a `Retry-After` hint. The scheduled sync is not counted. Constants: `SYNC_PER_MINUTE`, `SLACK_READ_PER_MINUTE` in `server/security/rate_limit.py`.

## Errors

Every failure is `{"detail": {"code", "message"}}`; match on `code`.

| Code | Status | When |
| --- | --- | --- |
| `forbidden` | 403 | Not allowed on this team (see the table). |
| `suggestion_not_found` | 404 | The suggestion is gone (including one removed after 3 days). |
| `suggestion_not_pending` | 409 | It was already added or rejected. |
| `not_restorable` | 409 | It is not rejected, or was rejected over 3 days ago. |
| `standup_channel_not_set` | 409 | The team has no standup channel; an admin sets one. |
| `invalid_title`, `invalid_description`, `invalid_priority`, `invalid_assignee` | 422 | An edit broke a rule. |
| `due_date_required`, `invalid_due_dates` | 422 | Adding: a chosen suggestion has no due date (the message names it), or a date was sent for a suggestion that is not being added. |
| `due_date_past` and the other task rules | 422 | Adding: a task rule failed; the message starts with the suggestion's title. |
| `standups_not_configured` | 501 | `STANDUP_DB_URL` is not set (the sync and the channel list need it; the page works without it). |
| `llm_not_configured` | 501 | `LLM_PROVIDER`, the model, or the key is missing; the message names it. |
| `llm_failed` | 502 | The language model could not be reached or its answer was unusable. |

## Folder map

```
standups/
├── schemas.py                 request and response models
├── states.py                  KEEP_DAYS (3), week_start (this week's Monday: the earliest standup a sync or the page reads)
├── routers/                   channels.py, suggestions.py (assembled into one router in __init__.py)
├── services/
│   ├── channels.py            the channel list and a channel's name (queries; admin or manager)
│   ├── queries.py             the page for a team, one suggestion, last sync time
│   ├── suggestions.py         edit, reject, restore, add to the board, expire (commands)
│   ├── sync.py                sync_team (read the channel, stamp Last sync) and suggest_team (run the model, store suggestions); commands
│   └── matching.py            which team member posted a submission
├── llm/
│   ├── provider.py            one call to Groq, Claude or an OpenAI-compatible host, from env settings
│   ├── prompt.py              the extraction prompt, its answer schema and its hash
│   └── extract.py             one submission in, checked suggestions out (quote, duplicates, cap of 10)
└── standup_db/reader.py       read-only reader of the standup app's database (channels, submissions)
```

In production `STANDUP_DB_URL` points at a copy of the standup database (the live file is in WAL mode, which the API's read only mount cannot open), kept fresh by `make prod-standup-snapshot` (`scripts/standup_snapshot.py`; `docs/DEPLOYMENT.md`, "The standup database copy"). Settings (`core/config.py`, all from the environment): `STANDUP_DB_URL`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL`; see `.env.example`. Tables: `task_suggestions`, `standup_reads` (`models/suggestions.py`).
