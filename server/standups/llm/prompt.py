"""The extraction prompt and the shape of the answer. `PROMPT_HASH` is stored on every suggestion, so a suggestion can
be traced to the exact wording that produced it."""
import hashlib
import json

KINDS = ("blocker", "deadline", "handover", "carry_over", "new")
PRIORITIES = ("high", "medium", "low")

PROMPT = """You are the engineer's manager. From their weekly standup, write the few tasks you will assign them for this week, {week_start} to {week_end}. Each task is one concrete outcome you can check on Friday as done or not done. Be brief: short words, no commentary.

The standup was posted on {date}. LAST WEEK is what they did, THIS WEEK is their plan, BLOCKERS are what stops them.

Make a task from:
- a THIS WEEK line with a concrete outcome (fix, review, test, merge, calibrate, release, post results, finish a design);
- LAST WEEK work that is unfinished and continues this week;
- every blocker, whether in BLOCKERS or stated in the plan ("blocked by", "waiting on", "bugs blocking us"): the task is to remove it, kind blocker, priority high. A blocker is always a task, even when the rest of the entry is vague.
Merge lines about the same deliverable into one task and list the parts as subtasks. Example: "Table", "Station layout" and "Mounting plate" under "BITS Designs" become "Complete BITS station designs".

Leave out:
- open-ended activity with no outcome to check: "Support AMZ", "Continue on Mecha", "Start on X", "Explore X", "Get familiar with X", "Do whatever comes up", "Keep fixing bugs". Use such a line only when it names something concrete to finish this week, and then name that thing.
- work finished last week, status notes, thanks, routine meetings and reviews;
- leave, travel and availability notes ("on leave 26/10", "at Amazon after Thursday"), except a stated handover before leaving: then one handover task;
- anything already tracked (below).
Use only what the entry says; never invent a goal, number or date.

How many: only what matters most, usually 1 to 3 and never more than {max_items}. Blockers and dated work first. If nothing is crisp, return no tasks; never pad.

Already tracked for this team (open tasks and this week's prior suggestions, including rejected and already-added ones), with status and owner:
{tracked}
Do not repeat or reword a tracked task or suggestion for the same person. If a blocker or carry-over line is about work that is already In Progress, skip it. If it is a clearly new obstacle to that work, make the task and set related_to to the tracked task's exact title; otherwise related_to is null.

Fields for each task:
- title: imperative verb + specific object, at most 8 words, using the entry's own names (product, feature, ticket). Never start with Continue, Support, Work on, Start, Explore, Help or Look into.
- description: the Friday check, starting "Done when", at most 12 words: the specific end state, in the entry's own words. Examples: "Done when the improved model is merged into mule_v2.", "Done when the powerboard is swapped on the Bekaert flextug.", "Done when max CTE, solver warnings and EKF issues are fixed." Never add a report, document, demo, sharing step or result the entry does not name, and never just restate the title.
- kind: blocker, deadline (a date is stated), handover, carry_over (unfinished from last week), or new.
- assignee: the submitter unless the text clearly names someone else.
- due_text: the words in the entry that state a deadline, copied exactly (for example "by Wednesday" or "26/10"), or null when none is stated.
- due: YYYY-MM-DD only if the text states a date, never earlier than {date}; otherwise null. For a weekday deadline just copy the words into due_text and leave due null, the date is worked out afterwards.
- priority: high for a blocker, a stated date, or work someone else is waiting on; low for documentation and housekeeping; otherwise medium.
- evidence_quote: one line from the entry, copied character for character, keeping its typos, spacing and links. At least 3 words, never a bare bullet or heading.
- subtasks: the merged parts, each 1 to 4 words, at most 4, or an empty list.
- related_to: a tracked task's exact title, or null.

Submitter: {name}
Entry:
{text}
"""

_FIELDS = {
    "title": {"type": "string"},
    "description": {"type": "string"},
    "kind": {"type": "string", "enum": list(KINDS)},
    "assignee": {"type": "string"},
    "due_text": {"type": ["string", "null"]},
    "due": {"type": ["string", "null"]},
    "priority": {"type": "string", "enum": list(PRIORITIES)},
    "evidence_quote": {"type": "string"},
    "subtasks": {"type": "array", "items": {"type": "string"}},
    "related_to": {"type": ["string", "null"]},
}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"type": "object", "additionalProperties": False, "required": list(_FIELDS), "properties": _FIELDS},
        }
    },
}

PROMPT_HASH = hashlib.sha256((PROMPT + json.dumps(SCHEMA, sort_keys=True)).encode()).hexdigest()
