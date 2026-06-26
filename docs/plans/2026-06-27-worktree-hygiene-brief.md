# Worktree Hygiene Brief

## Goal

Add a read-only helper that turns `git worktree list --porcelain`, local worktree status, and optional GitHub PR JSON into a compact Markdown brief. Joe has many nightly PR/worktree branches; the helper should show which ones are dirty, prunable, detached from PR review, or ready to ignore without deleting anything.

## Input contract

- Primary local input: `git worktree list --porcelain` output.
- Optional per-worktree status: `git -C <path> status --short --branch` output.
- Optional PR input: JSON array shaped like `gh pr list --json number,title,url,headRefName,state,isDraft,updatedAt`.
- CLI may read fixture files for deterministic tests or run live read-only commands by default.

## Output contract

- Deterministic Markdown with:
  - TL;DR counts.
  - `Needs attention` entries for prunable, dirty, detached, or stale/untracked-by-PR branches.
  - `Clean / low-touch` entries for clean branches with an open PR.
  - Safe manual commands only; never run cleanup, deletion, close, or merge actions.

## Scoring / selection logic

- `prunable` worktrees are highest priority.
- Dirty worktrees need attention.
- Clean topic branches without a matching open PR need attention.
- Clean topic branches with open PRs are low-touch.
- Main/default branches are informational, not noise.

## Verification plan

- Unit tests for porcelain parsing, status classification, PR matching, and Markdown rendering.
- A focused wrapper test run for the new test file.
- A live read-only smoke check against Joe's Hermes worktrees.
