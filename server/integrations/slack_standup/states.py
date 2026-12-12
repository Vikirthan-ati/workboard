"""Names and windows for the Slack standup bot integration.

The sections are shown to the person in this order; a task appears once, under the first section it fits.
"""
SECTION_BLOCKERS = "blockers"  # status Blocked, however old
SECTION_OVERDUE = "overdue"  # due date before today, however old
SECTION_DUE_SOON = "due_soon"  # due today or within the next DUE_SOON_DAYS days
SECTION_PREVIOUS_WEEK = "previous_week"  # anything else open that was updated within the last PREVIOUS_WEEK_DAYS days
SECTIONS = (SECTION_BLOCKERS, SECTION_OVERDUE, SECTION_DUE_SOON, SECTION_PREVIOUS_WEEK)

DUE_SOON_DAYS = 2
PREVIOUS_WEEK_DAYS = 7

MAX_SLACK_ID_LENGTH = 64
MAX_MOVES_PER_SUBMIT = 100  # the form holds at most about 80 cards (Slack's 100-block limit), so this never bites a real Submit

MAX_NO_UPDATES_PER_SUBMIT = 100

# The comment left on a task whose "No updates" box was ticked in the standup form.
NO_UPDATE_COMMENT = "No updates yet - from standup submit"

# Marks a timeline entry made from the standup form (allowed by migration 0023, `models.tasks.SOURCES`).
SOURCE_STANDUP = "standup"
