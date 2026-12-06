# admin

Manage users is at `/admin/manageusers` for admins. Its Users tab has one **Add user** flow for synced Slack people: Member and Manager take one team, a Manager replacement is confirmed when that team already has a manager, a Next-level manager can lead multiple teams, and Admin takes no team. The list has shared search and role filters, collapsible Admins / Next-level managers / Managers / Members groups, role changes and lead-team selection. Admins also have an Audit log tab. User rows include a trash action: it revokes admin access, soft-removes a next-level manager, or removes a team member; a manager must be replaced before removal. Next-level managers must lead at least one team. Removing one ends their live team-lead assignments, keeps their role and task history, and makes open tasks need reassignment. The removal is audited. Admin boards are under `/admin/teamboards`; next-level managers use `/manager` and can select an authorized team.

One team has one manager and a manager runs one team. A manager is replaced, never demoted on their own: the manager's row is fixed, and picking Manager on a member's row makes them the manager (the old one stays on the team as a member). The role ladder moves one step at a time. The last active admin cannot be revoked (the server refuses and its message shows in the dialog).

## Endpoints used (all real, see `server/identity/README.md`)

| Method and path | Where it is called | What it does |
|---|---|---|
| `GET /api/teams` | `services/teams.ts` `getTeams`, `hooks/useAdmin.ts` `useTeams` (also feeds the board's team dropdown) | Every team, with manager and member count |
| `GET /api/teams/{id}/members` | `getTeamMembers`, `useAllTeamMembers` | The people of each team, for the grouped list |
| `POST /api/teams` | `createTeam`, `CreateTeamDialog.tsx` | Create a team with a first person (becomes manager) and a reason |
| `DELETE /api/teams/{id}` | `deleteTeam`, `DeleteTeamDialog.tsx` | Soft-delete the team after name confirmation and reason |
| `PATCH /api/teams/{id}/manager` | `changeManager`, `ManagerChangeDialog` in `PersonDialogs.tsx` | Make a member the manager |
| `PATCH /api/people/{id}/admin` | `setAdmin`, `AdminToggleDialog` in `PersonDialogs.tsx`, `AddAdminDialog.tsx` | Make or revoke admin |
| `PATCH /api/people/{id}/role` | `changePersonRole`, `ManageUsersPanel.tsx` | Move one rung in the role ladder; can require a team or manager replacement |
| `PUT /api/people/{id}/leads` | `setPersonLeads`, `ManageUsersPanel.tsx` | Set the next-level manager's led teams |
| `DELETE /api/people/{id}?reason=` | `removeNextLevelManager`, `ManageUsersPanel.tsx` | Soft-remove a next-level manager and preserve task history |
| `GET /api/people?limit=&offset=` | `getPeopleDirectory`, `ManageUsersPanel.tsx` | Read the full active directory for the Users tab |
| `GET /api/people?admins=true` | `getAdmins`, `AdminsPanel.tsx` | Everyone with admin access |
| `GET /api/people?q=` | `searchPeople`, `AddAdminDialog.tsx` | The "Add admin" picker |
| `GET /api/audit-log?limit=&offset=` | `getAudit` in `services/admin.ts`, `AuditLog.tsx` | One page of the audit log, with names |

Add person and the dustbin are the shared ones in `features/team` (`POST` and `DELETE /api/teams/{id}/members`).

## Folder map

```
admin/
├── TeamsView.tsx          ManageUsersView page: header, filters, grouped teams, audit tab, and which dialog is open
├── ManageUsersPanel.tsx   Searchable Users tab, role groups, role and lead changes, removal actions
├── AdminsPanel.tsx        The Admins tab
├── AddAdminDialog.tsx     Pick anyone in the directory and make them admin
├── AuditLog.tsx           Audit table with Newer / Older paging
├── auditText.ts           describeAudit (one sentence per action), pageRange
├── CreateTeamDialog.tsx   Name + first person + reason
├── DeleteTeamDialog.tsx   Type the team's name + reason
├── PersonDialogs.tsx      ManagerChangeDialog, AdminToggleDialog
├── hooks/                 useTeams, useAllTeamMembers, useAudit, useCreateTeam, useDeleteTeam, useChangeManager, useSetAdmin
├── auditText.test.ts
└── index.ts
```

Imports the grouped list, filters, add and remove dialogs and the reason dialog from `features/team`.

**Error boundaries.** Each tab is wrapped in `ErrorBoundary` in `TeamsView.tsx`: Teams (line 76, "The teams list"), Admins (line 108, "The admins list"), Audit log (line 110, "The audit log"). One failing tab shows a fallback and the others keep working. All boundaries: `client/ARCHITECTURE.md`, "Error boundaries".

## Not built here

- The remove dialog does not warn how many open tasks the person has: no endpoint gives that count yet (see the worklog, step 4).
