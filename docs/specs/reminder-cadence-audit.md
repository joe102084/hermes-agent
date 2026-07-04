# Reminder Cadence Audit

## Problem

Joe keeps durable reminder intent in Markdown operating notes, while runnable Hermes cron jobs live separately in `$HERMES_HOME/cron/jobs.json`. It is easy for a reminder like "air-conditioner cleaning: every 3 months" to exist in notes but never get scheduled.

## Goals

- Scan a Markdown/plain-text note for bullet-style reminder candidates with explicit cadences.
- Normalize common cadences (`daily`, `weekly`, `monthly`, `quarterly`, `yearly`, `every N days/weeks/months`).
- Optionally compare candidates against a Hermes cron jobs JSON export.
- Emit a concise Markdown report with actionable `hermes cron create ...` suggestions for unscheduled candidates.
- Stay read-only: no cron creation, no file modification beyond the report stdout.

## Non-goals

- Do not infer vague reminders without an explicit cadence.
- Do not mutate cron jobs.
- Do not require access to Joe's private memory file in tests.

## Acceptance checks

- Candidate extraction ignores non-cadenced bullets.
- Existing enabled cron jobs suppress duplicate suggestions.
- Disabled cron jobs are reported as disabled rather than missing.
- CLI can read `--notes`, optional `--jobs`, and stdout Markdown.
