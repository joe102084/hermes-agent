# Nightly Reminder Cadence Audit Spec

## Goal

Provide a small offline helper that turns Joe's hand-maintained recurring-task notes into a due/overdue review queue. The helper must not create reminders, send messages, call external services, or mutate live systems; it only reads a Markdown file and prints Markdown or JSON for Joe to manually review.

## Input contract

- Markdown headings define sections/categories.
- Top-level bullets define recurring tasks.
- Optional metadata can appear as `key: value` fragments separated by semicolons, pipes, or em dashes.
- Supported metadata: `cadence`, `last`, `last_done`, `next`, `owner`, `status`.
- Cadence supports days/weeks/months/years plus common phrases: `weekly`, `monthly`, `quarterly`, `yearly`, `annually`.
- Guidance/safety/template/spec sections are ignored so instructional bullets do not become tasks.

## Output contract

- Markdown output includes total task count, due/overdue tasks, upcoming tasks, blocked/paused tasks, and tasks missing cadence or last-done metadata.
- JSON output includes normalized tasks, due dates, days remaining/overdue, and status buckets for automation.

## Due-date contract

- If `next` is present, it wins over `last_done + cadence`.
- If `next` is absent, compute due date from `last`/`last_done` plus cadence.
- Month/year arithmetic clamps to the last valid day of the target month.
- Ordering is deterministic: overdue first by oldest due date, then due soon, then category/title.

## Verification

- Unit tests cover parsing, guidance-section skipping, cadence/date arithmetic, due/overdue/upcoming/blocked/missing buckets, CLI JSON output, and a CLI Markdown smoke path.
