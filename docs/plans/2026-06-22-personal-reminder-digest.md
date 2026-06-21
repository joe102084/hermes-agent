# Personal Reminder Digest Helper

## Problem

Joe has durable household/personal recurring reminders in memory, but a cron run needs a safe way to turn a simple local Markdown list into a concise due/upcoming digest without sending messages, touching external systems, or mutating the source note.

## Input Contract

A Markdown file may contain reminder rows as checkboxes:

```markdown
- [ ] Fridge cleaning | every 30d | last: 2026-05-15 | owner: Joe | notes: empty old sauces
- [ ] AC filter | every 3 months | last: 2026-04-01
```

Supported recurrence units: days, weeks, months, years, plus `d/w/mo/y` aliases. Lines without a checkbox, recurrence, and `last:` date are ignored so nearby guidance/template text does not become data.

## Output Contract

The script prints either:

- Markdown grouped into `Overdue`, `Due today`, and `Upcoming`; or
- JSON with `overdue`, `due_today`, and `upcoming` arrays.

Each item includes task name, last done date, next due date, cadence, days until due, owner, and notes when present.

## Scoring / Selection Logic

- `next_due = last + recurrence`.
- `overdue`: next due before `--today`.
- `due_today`: next due equals `--today`.
- `upcoming`: next due after `--today` and within `--horizon-days`.
- Sort by next due date, then task name.

## Safety

Read-only by default. The helper never edits reminder files, sends notifications, deploys, or calls external APIs.

## Verification Plan

- Unit-test valid rows, ignored instructional/template rows, date math, grouping, sorting, Markdown output, and JSON output.
- Smoke-test with a temporary sample note.
