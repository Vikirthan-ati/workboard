# Work Board client: architecture

Follows `frontend-architecture-template.md` (React + Vite + React Router + React Query + axios). This document says what the app actually looks like today and where it deviates.

**Stage:** all five growth steps are in use except `shared/`, which is deliberately empty until a third feature needs something. (The `team` panel, reason dialog and status dropdown are used by `team` and `admin`: two consumers, so they stay in `team` and `admin` imports them through its barrel.)

**Model:** managers only. A *user* signs in (admin or manager); a *person* is in the people directory and is only an assignee. One team has one manager, a manager runs one team, a person is on at most one team, a team has one board.

```
client/src/
├── app/
│   ├── App.tsx             Role-based route tree
│   ├── components/         AppShell, HomeRedirect, RequireRole, ui/* (AtiUI copies + sheet.tsx)
│   ├── constants/          queryKeys.ts
│   ├── domain/             dates.ts, report.ts  (pure helpers; permission rules live on the server)
│   ├── lib/                utils.ts (cn), theme.tsx, format.ts
│   └── types/types.ts      Frontend types
├── features/               each has a README.md (endpoints + folder map)
│   ├── auth/               LoginPage, DevAccountChooser (dev builds only), hooks/ (Google exchange, dev sign-in, sign out)
│   ├── board/              BoardView, components/ (Kanban, card, detail sheet, dialogs, report), hooks/
│   ├── team/               TeamView, TeamMembersPanel, TeamSection, filters, add / remove dialogs, reason dialog, NoTeamPage, hooks/
│   └── admin/              ManageUsersView (Teams, Users, Audit log tabs), create / delete team, manager and admin dialogs, hooks/
├── hooks/                  useCurrentUser (global)
├── shared/                 empty
├── services/               api.ts barrel, axiosInstance.ts, backendTypes.ts, mappers.ts, auth / tasks / teams / admin / reports .ts, session.ts
└── styles/                 AtiUI tokens (globals.css) + fonts
```

## Data flow

View -> feature hook (`useQuery` / `useMutation`) -> `services/api` -> `apiClient` -> response in `backendTypes` shape (snake_case) -> mapper in `services/mappers.ts` -> frontend type (camelCase) -> React Query cache -> view. Task mutations invalidate `BOARD_KEY`, `TASK_KEY` and `ME_KEY` (header counts); team and admin mutations invalidate `TEAMS_KEY`, `UNASSIGNED_KEY`, `AUDIT_KEY`, `USERS_KEY` plus the board and `ME_KEY`. All keys come from `app/constants/queryKeys.ts`.

401 is handled once in `services/axiosInstance.ts`: it clears the session and dispatches `workboard:unauthorized`; `AppShell` listens and redirects to `/login`.
403 dispatches `workboard:forbidden`; `AppShell` invalidates `ME_KEY` so route guards refresh the cached role after a blocked request.

## Routing

```
/login                       public; `?next=` returns to a safe local path after sign-in
/                            role-aware redirect to `/manager` or `/admin/manageusers`; a person without team access sees NoTeamPage
/tasks/:taskId               signed-in deep link; one task lookup redirects to the authorized team route
/manager                     manager or lead board; a lead can choose an authorized team
/manager/:team               one authorized manager/lead team board
/manager/:team/:taskId       team board with the task panel open
/manager/manageusers         own team or led-team people
/manager/suggestions         manager or lead suggestions
/admin                       redirects to `/admin/manageusers`
/admin/manageusers           Teams, Users and Audit log tabs (admin)
/admin/teamboards            admin board picker
/admin/teamboards/:team      one team's board (admin)
/admin/teamboards/:team/:taskId  team board with the task panel open
/admin/suggestions           suggestions across teams (admin)
```

The AppShell requires a signed-in session; `/admin` and `/manager` layouts also check the cached role. The session token is in same-origin `localStorage` so links from Slack can open in a new tab without losing the login; the server token expiry still applies. The task id is in the URL so a task can be opened from Slack or the notification panel. Team selection, person, filters and search stay per-team in `sessionStorage` (`wb_board:<team>`, `useBoardParams`). The `ME_KEY` role is cached for the login session and refreshed after sign-in, sign-out, or a 401/403 path. Nothing in the URL grants access: the server checks every request. Old `/boards`, `/team` and `/suggestions` paths redirect to the role-based routes for a release.

## Deviations from the template

| Deviation | Why |
|---|---|
| Rules live on the server | The permission and transition rules are in `server/security/authorization.py` only. The UI never re-implements a rule; it reads the `actions` each task comes back with (and `read_only` on a board). The in-browser mock and the client's `permissions.ts` were removed on 17 Oct. |
| Dev-only code behind `import.meta.env.DEV` | The dev account chooser, "Sign in as…" and the `X-Dev-User-Email` header are compiled out of a production build; the `bundle` suite in `make test` fails if any of it ships. |
| `app/lib/` | AtiUI's `cn()` and theme code. The copied components import `../../lib/utils`. |
| `app/components/ui/sheet.tsx` | AtiUI has no drawer yet. Candidate to upstream. |
| Two local edits to AtiUI copies | `Select` and `DatePicker` panels raised to `z-[300]` so they open above dialogs/sheets (AtiUI's `z-50` renders them behind the scrim). Upstream these. |
| `admin` reuses `team` | The Teams portal manages any team's people with the same `TeamSection`, filters and dialogs the manager uses for their own (the admin adds role and admin controls), imported through the `features/team` barrel. |
| Cross-feature imports | `board` and `team` use `NoTeamPage` from `features/team`; `admin` uses `features/team`. All go through a barrel, as the template allows. |

## Error boundaries

`app/components/ErrorBoundary.tsx` shows "Something went wrong" and a Reload button when a child throws while rendering, so one failing part does not blank the page. A `label` names the panel ("The audit log could not be shown"); `resetKey` clears the error when it changes. It does not catch failed network calls: the screens show those themselves. Where it is used:

| Level | Where | What it covers |
|---|---|---|
| Page | `app/components/AppShell.tsx:105` | Every routed page; the header stays; `resetKey` is the path, so another page tries again |
| Panel | `features/board/BoardView.tsx:215` | The Kanban board ("The board") |
| Panel | `features/team/TeamView.tsx:19` | My team's people list ("The team list") |
| Panel | `features/admin/TeamsView.tsx:76` | Teams tab ("The teams list") |
| Panel | `features/admin/TeamsView.tsx:108` | Admins tab ("The admins list") |
| Panel | `features/admin/TeamsView.tsx:110` | Audit log tab ("The audit log") |

Tests: `app/components/ErrorBoundary.test.tsx` (the component: fallback, label, reset key, children untouched) and `app/components/boundaries.test.tsx` (the wiring: a page that throws leaves the header working and recovers on navigation, a failing My team list keeps the page heading, Reload calls `location.reload`, the error is logged); the Teams portal's Audit log tab is covered in `features/admin/AdminScreens.test.tsx` (fallback shown, heading and the other tabs still work). Not covered: the board panel in `BoardView` (its screen needs too many mocks; the boundary there is the same component). Update this table when a boundary is added or moved.

## Auth

Google OAuth contract (same as Mdm Duro): `/login?code=...` -> `GET /auth/google/exchange` -> `{token, email, name}`; `/login?error=<code>` for failures. Only onboarded users sign in. In development the login page lists the server's dev accounts instead (or goes to real Google). There is no email/password sign-in.

## Tests

`make client-test` (vitest, 180 tests; also the admin screens `TeamsView`, `AdminsPanel`, `AuditLog`, the task form and detail sheet, `DatePicker`, the searchable `Select` and the login page) covers the pure code, the routes the services call, the error boundary, the team components (`TeamSection`, `PeopleFilters`, `PeopleHeader`, `ReasonFormDialog`) and the member and admin dialogs (add / remove member, create / delete team, change manager, admin toggle, add admin). Dialog tests mock the feature's `hooks` module (and `useToast`) with `vi.hoisted` handles, so they check what the dialog asks the mutation to do, not the network. Component tests sit beside the component as `X.test.tsx`; `src/test/setup.ts` (vitest `setupFiles`) registers the jest-dom matchers, cleans up after each test and fills the jsdom gaps Radix needs (`ResizeObserver`, pointer capture, `scrollIntoView`); `src/test/fixtures.ts` holds synthetic `person()` and `team()` builders (never real directory rows). `services/requests.test.ts` replaces the mappers and spies on `apiClient`, pinning each method, path, params and body in `teams.ts`, `admin.ts`, `tasks.ts`, `reports.ts` and `auth.ts`. The pure code: the wire-to-app mappers and the server's wire contract (`services/mappers.test.ts`), error codes (`errors.test.ts`), the report maths (`app/domain/report.test.ts`), the people search and role filter (`features/team/memberFilter.test.ts`) and the audit sentences (`features/admin/auditText.test.ts`). The permission and transition rules are tested on the server (605 tests). `make test` also builds the production bundle and checks no dev-only sign-in code is in it.

**End to end (Playwright):** `make e2e` (not part of `make test`: it needs a browser, two servers and the dev database). `scripts/test_all.py e2e` creates a throwaway database `workboard_e2e_<pid>` (`scripts/e2e_db.py`), migrates it, loads the demo world, adds two standup suggestions (`scripts/e2e_seed.py`, because a sync needs a standup database and a model the throwaway server does not have), runs `client/playwright.config.ts` (which starts the API on :8100 with `DEV_AUTH` and Vite on :5174, so `make dev` can keep running, with the Slack tokens blanked so a browser test never reaches the real workspace) and drops the database. `client/e2e/smoke.spec.ts` has two specs: Admin creates a team (typing its standup channel id) and finds it in the audit log; Manager 1 adds a task with a due date (the Add task button is disabled until the title is filled), drags it to In Progress with real pointer events, and finds it there after a reload. `client/e2e/process.spec.ts` has six more, one flow each: search by title and by task number; "Needs attention" and "Needs review" only in the Filters menu; a manager adds suggestions and the one with no due date needs a date first, then both appear on the board numbered; an admin reads any team's suggestions and may sync but sees no Add or Select; Pull from Slack opens a review and says Slack is not set up; a manager has the button on their own team page. One-time browser install: `cd client && npx playwright install chromium`. Traces of a failed run land in `client/test-results/` (gitignored). The unit tests (`vitest`) ignore `e2e/`.

**Walkthrough (screenshots and video):** `make walkthrough` runs one tour of the whole app (`client/walkthrough/tour.spec.ts` on the generic `client/walkthrough/helpers.ts`, config `client/playwright.walkthrough.config.ts`, settings `walkthrough.json`, the database for each run from `scripts/walkthrough_prepare.py` and `scripts/walkthrough_cleanup.py`, and the runner `scripts/walkthrough.py`, a copy of the standalone `walkthrough` skill's tool, whose `explore` and `crawl` commands also map the code and the running app) twice on fresh throwaway databases with the demo world. The `screenshots` project (1440x900 at 1.5x, 2160x1350 pixels) saves 31 numbered PNGs to `deliverables/screenshots/`: login and the dev account picker, the manager board, needs attention and filters, the task sheet (detail, timeline, comments), moves that need a reason or remarks, Add task, the team report, My team with the open-task warning, the admin's read-only boards, the Teams portal (change manager, delete team, create team), Admins, the audit log, and dark theme. The `video` project (1366x768) records `deliverables/Work-Board-Phase1-walkthrough.mp4` (about 2.5 minutes, silent) with caption bubbles and a visible cursor. A set that this script did not make is moved to `deliverables/_earlier/<date>/`, never deleted. `deliverables/` is gitignored. Needs ffmpeg.
