# Decision Options Brief Helper Spec

## Goal

Add a small read-only script that turns a structured decision JSON file into Joe's preferred options-first brief: ranked options, explicit weighted criteria, evidence, risks, and a measurable next step.

## User value

Joe often wants fast, high-quality decisions across side projects, investments, BD ideas, and life ops. The helper should reduce repeated framing work without calling external services or touching private systems.

## Scope

- Add `scripts/decision_options_brief.py`.
- Accept either a JSON file path or stdin.
- Provide `--template` for a copyable starter JSON schema.
- Score options using criteria weights and 1-5 option scores.
- Render a deterministic Markdown brief with:
  - TL;DR winner line.
  - Ranked options with weighted score.
  - Evidence and risks separated.
  - Missing criteria called out as gaps.
  - Next step for each option.
- Return `[SILENT]` only when explicitly given an empty option set is not appropriate; for this helper, invalid or empty inputs should fail loudly because the user is actively asking for a decision brief.

## Non-goals

- No LLM calls.
- No network calls.
- No YAML dependency.
- No persistence or writes outside normal stdout.

## Verification

- Unit tests cover ranking, missing score gaps, stdin path, template validity, and validation failures.
- Run focused tests with `scripts/run_tests.sh tests/scripts/test_decision_options_brief.py`.
