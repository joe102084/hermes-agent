# Skill Inventory Report Script

## Goal

Add a small read-only script that helps Joe and Hermes operators see what skills are installed, where they live, and which local/agent-created skills may need attention before they become stale liabilities.

## Scope

- Add `scripts/skill_inventory_report.py`.
- Add focused tests under `tests/scripts/test_skill_inventory_report.py`.
- Keep it offline/read-only: no network, no writes, no deletion.

## Requirements

1. Discover skill directories by finding `SKILL.md` under one or more root directories.
2. Parse simple YAML frontmatter fields needed for reporting: `name`, `description`, and `created_by`.
3. Read optional `.usage.json` sidecar files from each scanned root and join by skill name.
4. Emit Markdown by default with:
   - Total skill count.
   - Counts by category/root-relative parent directory.
   - Duplicate skill names across roots, with full locations so similarly named roots are distinguishable.
   - Skills with missing/invalid metadata.
   - Agent-created/user-local stale candidates from usage sidecar state or inactivity age.
5. Support JSON output for automation.
6. Support explicit `--root` values and avoid requiring a real Hermes home in tests.

## Non-goals

- Do not install/update/remove/archive skills.
- Do not call external services.
- Do not mutate curator usage state.
