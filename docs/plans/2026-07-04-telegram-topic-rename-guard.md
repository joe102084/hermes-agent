---
title: Telegram topic auto-rename guard regression
execution: code
artifact_readiness: implementation-ready
---

# Telegram topic auto-rename guard regression

## Goal

Prevent Hermes gateway auto-title generation from renaming long-lived Telegram topic lanes when operators disable topic auto-renames in config.

## Why this helps

Joe uses Telegram topic lanes as durable routing surfaces for cron/job output. Auto-generated session titles must not overwrite those lane names, especially in unattended gateway runs where a topic rename creates operational noise and misroutes attention.

## Requirements

- Respect `platforms.telegram.extra.disable_topic_auto_rename: true` before any Telegram topic rename call.
- Support both typed `GatewayConfig` objects and raw `dict` config shapes, because live/test config can arrive in either representation.
- Keep existing operator-declared `extra.dm_topics` protection intact.
- Avoid changing topic names, delivery routing, or session title behavior outside the Telegram topic rename guard.

## Implementation Plan

1. Add a focused helper on `GatewayRunner` that determines whether Telegram topic auto-renaming is disabled for the current source.
2. Make `_rename_telegram_topic_for_session_title` return before adapter calls when the helper says renames are disabled.
3. Add regression tests for both typed gateway config and raw dict config.
4. Run the focused gateway topic-mode tests.

## Test Scenarios

- Typed `runner.config.platforms[Platform.TELEGRAM].extra["disable_topic_auto_rename"] = True` blocks `rename_dm_topic`.
- Raw dict `runner.config = {"platforms": {"telegram": {"extra": {"disable_topic_auto_rename": True}}}}` blocks `rename_dm_topic`.
- Existing operator-declared topic guard remains covered by existing tests.

## Non-goals

- Do not rename Joe's live Telegram topics.
- Do not restart or deploy the live gateway.
- Do not change global title-generation logic.
