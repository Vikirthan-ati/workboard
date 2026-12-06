# Notifications

The shared header bell is private to the signed-in manager. It shows only that person's unread assignee replies and status changes, polls the badge every 10 seconds, and refreshes the list while open. Each item carries its kind, actor, task, team, summary and time. Selecting it marks the caller's notification read and opens the role-checked `/tasks/:taskId` deep link.

Task cards show a per-person unread update dot from `unread_updates`. Replies and status changes share the same per-recipient database read state. Opening the Comments tab calls `POST /tasks/:id/comments-seen`, which clears that caller's unread updates for the task. The bell has no Read tab; read updates are not listed.

API calls live in `services/notifications.ts`, wire shapes in `services/backendTypes.ts`, and query hooks and keys under this feature and `app/constants/queryKeys.ts`.
