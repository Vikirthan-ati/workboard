# suggestions

Tasks proposed from the team's standup posts, for an authorized manager, next-level manager or admin to review. Posts are matched to people by Slack ID across channels, with email fallback only when the standup entry has no Slack ID. Sync checks for this week's posts without calling the model; Suggest can be run repeatedly for a person or the whole selected team. Nothing is on the board until a reviewer adds it. Previous cards are hidden when a newer post is visible or after a successful current-week sync; approved suggestions remain attached to their board tasks. The server owns every permission and lifecycle rule. Server side: `server/standups/README.md`.

The Suggestions page shares the selected team with the Board. Admins and next-level managers can choose a team; a team manager sees their own team. Suggestions remain read-only in the client where the caller cannot act.

## Endpoints used (all real, see `server/standups/README.md`)

| Method and path | Where it is called | What it does |
|---|---|---|
| `GET /api/teams/{id}/suggestions` | `services/standups.ts` `getSuggestions`, `hooks/useSuggestions.ts` `useSuggestions`, `usePendingSuggestionCount` | Selected team's people, latest standups and suggestions |
| `POST /api/teams/{id}/suggestions/sync` | `syncSuggestions`, `useSyncSuggestions` | The page's **Sync** button: read the channel (no model call), record "Last sync", return the page |
| `POST /api/teams/{id}/suggestions/suggest?person_id=` | `suggestTasks`, `useSuggestTasks` | The top **Suggest** button (everyone) and the per-person **Suggest for <name>** button: run the model on the posts, return the page |
| `POST /api/teams/{id}/suggestions/add` | `addSuggestions`, `useAddSuggestions` | Create a task from each chosen suggestion (all or nothing); also refreshes the board. Every task needs a due date: the Add dialog shows a required date picker per ticked suggestion (its own date, or empty, or one that has passed), Create stays disabled until each has one, and the dates are sent by suggestion id. The server refuses an add without them. |
| `PATCH /api/suggestions/{id}` | `editSuggestion`, `useEditSuggestion` | Change a pending suggestion; only the fields given |
| `POST /api/suggestions/{id}/reject` | `rejectSuggestion`, `useRejectSuggestion` | Reject (restorable for 3 days) |
| `POST /api/suggestions/{id}/restore` | `restoreSuggestion`, `useRestoreSuggestion` | Bring back a rejected one |

The team Slack-channel picker uses `GET /api/standups/channels` (`getStandupChannels`, `features/admin`) for Pull from Slack and team announcements. Suggestions read a person's post across standup channels and do not depend on the team's mapped channel.

Who sees what: the team's manager, a next-level manager leading that team, and an admin can read it; authorized reviewers can sync, suggest, edit, reject, restore and add. The server checks each team. A person with no post this week sees "Standup not found · checked <date>" after a successful sync, or "Not synced yet" before. Newer posts and a successful weekly sync clear old cards from the page, including accepted cards; accepted tasks remain on the board.

## Folder map

```
suggestions/
├── hooks/useSuggestions.ts   queries and mutations; query keys come from app/constants/queryKeys.ts
├── pendingCount.ts           how many suggestions wait for review (the header badge)
├── pendingCount.test.ts
└── index.ts                  the barrel other features import from
```

Wire shapes (snake_case) are in `services/backendTypes.ts`, the mapper in `services/mappers.ts` (`mapSuggestionsPage`), the app types in `app/types/types.ts`.
