# Read-only next-level manager option

## Goal

Allow an administrator to mark an individual next-level manager as read-only. They keep access to the teams they lead and can inspect boards and team information, but cannot change tasks or team membership.

## Behavior

- Add a persistent `read_only` setting to a person, defaulting to false so existing next-level managers retain their current access.
- Expose an administrator-only checkbox for next-level managers in Manage Users. Save the change and show the current setting in the people list.
- Apply the restriction on the server: read-only next-level managers may view their lead teams, boards and reports, but cannot create, edit, delete, assign/reassign, move tasks, add comments, add/remove/deactivate people, pull people from Slack, change roles, or modify team settings.
- Keep task state changes by assignees through Slack unchanged; this setting applies to the signed-in next-level manager.
- Hide or disable corresponding controls in the client, including Kanban drag/move controls, while retaining read access.
- Admins and team managers retain existing permissions. The setting is meaningful only for people whose role is `next_level` and who are not admins; role changes should not silently grant extra rights if the person later becomes a next-level manager again.

## Implementation sequence

1. Add a database migration and person model/response field for the setting, plus an admin-only command/API endpoint to update it with audit history.
2. Extend shared server authorization predicates so read-only leads can view but fail every mutation path, including task commands, suggestions, membership, Slack imports, and team administration.
3. Mirror the field in backend/client types and permission helpers; hide editing, assignment, membership and Kanban move affordances for read-only leads.
4. Add focused backend and frontend coverage for persistence, API rejection, UI visibility, and unchanged admin/manager/assignee behavior.
5. Update role and manager documentation with the option and its scope.

## Acceptance checks

- An admin can turn the option on and off for a next-level manager; non-admins cannot change it.
- A read-only lead can view each team they lead and cannot mutate tasks, comments, suggestions, team membership, or settings, even by calling the API directly.
- No Kanban drag or move controls are available to that lead.
- Existing next-level managers, team managers, admins, and Slack assignees retain their current behavior.
