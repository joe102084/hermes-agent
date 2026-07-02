# feat: Add offline life maintenance reminder brief

## Goal

Create a small, offline helper script that turns Joe-style recurring household maintenance notes into an actionable morning brief. It should never send messages, mutate live systems, or require platform credentials.

## Input contract

A Markdown file may contain checklist bullets using this format:

```markdown
- [ ] Fridge cleaning | every 30d | last: 2026-06-01 | lead: 7 | notes: clear expired food
- [ ] Air-conditioner cleaning | every 3 months | last: 2026-04-15
```

The parser should ignore ordinary prose, guidance bullets, and malformed checklist lines.

## Output contract

The script should classify tasks relative to a supplied date:

- `overdue`: due date before today.
- `due_today`: due date equals today.
- `upcoming`: due date is after today and within the task lead window.

Markdown output should be compact and Joe-readable: TL;DR first, then grouped actionable bullets. A `--json` flag should expose structured data for future cron or dashboard use.

## Implementation units

### U1. Markdown parser and recurrence model

Files:
- `scripts/life_maintenance_brief.py`
- `tests/scripts/test_life_maintenance_brief.py`

Behavior:
- Parse checklist records only.
- Support day, week, month, and year cadences using deterministic date arithmetic.
- Treat month/year increments as calendar-aware and clamp to the last day when needed.

### U2. Brief generation and CLI

Files:
- `scripts/life_maintenance_brief.py`
- `tests/scripts/test_life_maintenance_brief.py`

Behavior:
- Provide `--today`, `--json`, and positional input path options.
- Print `[SILENT]` only when no task is overdue, due, or upcoming.
- Never edit the source file.

## Verification

- Focused tests for parser, recurrence classification, malformed guidance exclusion, Markdown output, JSON output, and no-change silence.
- Smoke check against a temporary sample file.
