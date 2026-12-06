# board

The selected team's board: five columns (To Do, In Progress, Blocked, Review, Done), task detail with comments and an append-only timeline, create / edit, reasons for Blocked / send back / reopen / move back, remarks to close, and a team report. Managers see their own team. Admins and next-level managers can select one authorized team board at a time; there is no aggregate all-team board. `/` routes to the person's role area.

The board opens on **all tasks**; "Needs attention" (with its count) is the first option in the Filters menu, with "Needs my review" and the other filters, and narrows the cards; there is no separate tick beside the search box and no "Needs review" link in the header. The tick, person, filters and search stay per team in `sessionStorage` through `hooks/useBoardParams.ts`. An open task is in the route so links can open it.

Task cards show a per-person unread update dot from `unread_updates`. Opening the Comments tab marks that person's unread notifications for the task as read; see `features/notifications/README.md`.

**Multi-team board access** (`/manager/:team` for leads, `/admin/teamboards/:team` for admins): a person with several authorized teams gets a team dropdown and sees one selected team's board at a time. Task panel routes add `/:taskId`. Task actions follow the API's `actions`; create, import, report and filtering stay scoped to the selected team. The all-team aggregate view was removed. The team choice is shared with Suggestions.

**How a card moves:** by dragging. The detail sheet has one status button, Resume, on a blocked task. A Done task cannot be edited (the sheet says so); reopen it first. A due date cannot be in the past (the picker greys those days out and the server refuses them). In the person filter the signed-in manager appears as "Name (You)".

## Endpoints (all real, see `server/tasks/README.md`)

| Method and path | Where it is called | What it does |
|---|---|---|
| `GET /board?team=` | `services/tasks.ts` `getBoard`, `hooks/useBoard.ts` | The team's cards, stats, filter counts, attention count, tasks needing a new owner, `read_only`. `team` is for admins; a manager is refused another team |
| `GET /reports/team?team=` | `services/reports.ts`, `hooks/useTeamReport.ts` | Per-person and total numbers, all time and for a period (same team rule) |
| `POST /tasks` | `createTask`, `TaskFormDialog.tsx` | New manual task. The Add task / Save changes button stays disabled until the title is filled and, when the assignee can be picked, an assignee is chosen (both show a red star). Project (free text) and Support (anyone active in the directory, searched on the server through `GET /people?q=` as you type; "No support" clears it) are optional |
| `GET /tasks/import/template` | `services/imports.ts` `downloadImportTemplate`, `ImportDialog.tsx` | The .xlsx to fill in; its Assignee dropdown is the manager's team as it is at download time |
| `POST /tasks/import` | `uploadTasks`, `hooks/useTaskMutations.ts` `useImportTasks`, `ImportDialog.tsx` | The Import button (next to Add task, hidden on a read-only board): download the template, choose the filled-in file, Upload. All or nothing; a refused file lists each problem as "Row n, Column: message" |
| `GET /tasks/:id` | `getTask`, `hooks/useBoard.ts` `useTask` | Task and its timeline |
| `PATCH /tasks/:id` | `updateTask` | Edit or reassign |
| `DELETE /tasks/:id` | `deleteTask` | Only while To Do / In Progress |
| `POST /tasks/:id/status` | `moveTask` | Any move the server allows (`transitions` on the task) |
| `POST /tasks/:id/comments` | `addComment` | Comment (source `workboard`; `slack` in Phase 2); the team's manager or any admin |

Rules: `server/security/authorization.py`. The UI reads the `actions` the API returns and never re-implements a rule.

## Folder map

```
board/
├── BoardView.tsx
├── pdf.ts                 Report PDF download
├── components/            KanbanBoard, TaskCard, TaskDetailSheet, TaskFormDialog, ImportDialog, ReasonDialog,
│                          FilterMenu, BoardPanels (orphan banner), ReportDialog, ReportVisuals
├── hooks/                 useBoard / useTask, useTaskMutations, useBoardParams (URL state), useTeamReport
└── index.ts
```

**Error boundary.** The board is wrapped in `ErrorBoundary` (`BoardView.tsx:215`, label "The board"): a render error there shows a fallback and the header and the rest of the page keep working. All boundaries: `client/ARCHITECTURE.md`, "Error boundaries".
