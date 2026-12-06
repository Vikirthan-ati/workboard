# Slack app setup

How to create the Work Board's Slack app, for a test workspace first. The app posts task announcements to a team's standup channel and (later) sends task DMs with buttons. **None of that code is built yet**: this only creates the app and gets its two tokens, so the code can be tried against it. The standup posts themselves come from the standup app's database, not from Slack, so this app never reads channel messages.

## 1. Create the app

1. Go to <https://api.slack.com/apps> and choose **Create New App**, then **From an app manifest**.
2. Pick the workspace (use a test workspace or a dummy channel first).
3. Paste the contents of `docs/slack-app-manifest.json` as JSON and create the app. If Slack flags a field, tell whoever maintains this file: the manifest has not been tried in a real workspace yet.

What the manifest sets, and why:

| Setting | Why |
| --- | --- |
| Socket Mode on | The app connects out to Slack, so it needs no public URL. |
| Interactivity on | Buttons and modals in task cards. |
| Messages tab writable | Lets an assignee reply in a task card's thread using Slack's native composer. The listener accepts only replies to a current task card assigned to that Slack user. |
| `chat:write` | Post messages, and delete the bot's own. |
| `files:write` | Upload the PDF. |
| `im:write` | Open a DM with an assignee. |
| `im:history` | Receive direct-message events so task-thread replies can be saved to the Work Board timeline. |
| `files:read` | Preview Slack-hosted photos, audio and video, and download other attachments in the Work Board. File bytes stream to the signed-in viewer and are not stored. |
| `users:read`, `users:read.email` | Match a Slack person to the directory by email. |
| `channels:read`, `groups:read` | Look up a team's channel (public or private). |

The bot subscribes to `app_home_opened` and `message.im`. It ignores ordinary DMs and messages outside an assigned task card's thread.

After adding `im:history` and `files:read`, reinstall the app from **OAuth & Permissions** so the bot token receives the new scopes. Restart `make slack-dev` after deploying listener changes. Existing task cards redraw the next time a status changes or the old Comment button is clicked. New cards show the status dropdown in the task thread, and the thread composer is where assignees reply.

## 2. Get the two tokens

1. **App-level token:** *Basic Information*, then *App-Level Tokens*, then *Generate Token and Scopes*. Give it the `connections:write` scope. It starts with `xapp-`.
2. **Bot token:** *Install App*, then *Install to Workspace* (a Slack admin may need to approve it). Then *OAuth & Permissions*, **Bot User OAuth Token**. It starts with `xoxb-`.

Put them in `.env` yourself, as `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` (see `.env.example`). Never commit them or paste them in a chat.

## 3. Add the bot to the channel

In the team's standup channel (or the dummy one): `/invite @Work Board`. A bot can only post to channels it is in.

## 4. Give the team the channel

Copy the channel's id (channel details, at the bottom: it looks like `C0123ABCD`) and set it as the team's standup channel in the admin Teams portal. The same channel is used both for reading the team's standup and for posting the announcements.

## Current behavior

The bot posts each assignee a task card with the colored priority sidebar and no controls. Its thread contains a bot status panel; assignees use Slack's native thread composer to reply. Replies from the current assignee are saved to the Work Board timeline, and manager comments made on the board are posted by the bot in that thread. See `server/slack/README.md` for the full interaction flow.
