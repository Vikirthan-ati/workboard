# Task update notifications

An assignee reply received through Slack and a task status change create one unread notification per eligible recipient in the same database transaction as the task activity. The active team manager and active next-level managers assigned to lead that team receive it. The task creator also receives it when they are an active manager for that team. Members, admin-only people, unrelated leads, and the person who made the update do not receive a notice.

The bell is one shared control, but its contents are private to the signed-in manager: `GET /notifications`, the unread count, board `unread_updates`, and read commands filter by recipient and current team scope. A manager or lead who no longer has access to a team sees no old updates from it. `POST /tasks/{id}/comments-seen` checks access to the task's team and clears only the caller's updates for that task. Slack delivery uses `slack_notification_dms` as an outbox and `WORKBOARD_URL` as the base for Open task links.

The bot's Home tab has an **Updates** button beside the task filters for managers and next-level managers. It opens that person's unread replies and status changes, including Done tasks. Each item offers **Open task** and **Mark as read**. Both update the database first; a Work Board read refreshes the Home tab from the committed read state. Members keep their task DM thread and do not see this manager-only button.

Tests use synthetic directory people and the shared fixture that removes external OAuth, LLM and Slack credentials and blocks Slack network calls. Notification data never goes into the access audit log.
