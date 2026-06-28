---
title: PR morning brief helper
execution: code
artifact_readiness: implementation-ready
---

# PR Morning Brief Helper

## Goal

Add a small read-only helper script that turns open GitHub PR metadata into an actionable morning brief for unattended cron jobs.

## Requirements

- Accept PR JSON from stdin when provided by another job.
- If stdin is non-interactive but empty, fall back to a live `gh pr list` query instead of treating the result as genuinely empty.
- Retry transient GitHub CLI/API failures once before failing.
- Emit `[SILENT]` only when PR discovery succeeds and the resulting PR list is genuinely empty.
- For every listed PR, include a deterministic `next action` hint so Joe can act without translating raw status labels.
- Keep the helper read-only: no GitHub mutations, no messages, no deployment.

## Scope Boundaries

- No gateway delivery code; cron final-response delivery handles that.
- No CI watching loop; this is a snapshot summarizer.
- No writes to GitHub.

## Verification

- Unit tests cover stdin JSON, empty non-interactive stdin fallback, transient retry, `[SILENT]`, and next-action classification.
- Focused tests run through `scripts/run_tests.sh`.
