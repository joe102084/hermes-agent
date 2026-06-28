"""Tests for scripts/pr_morning_brief.py."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "pr_morning_brief.py"


def load_module():
    spec = importlib.util.spec_from_file_location("pr_morning_brief", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NonInteractiveStdin(io.StringIO):
    def isatty(self):
        return False


def pr(**overrides):
    data = {
        "number": 42,
        "title": "Improve cron brief",
        "url": "https://github.com/NousResearch/hermes-agent/pull/42",
        "isDraft": False,
        "mergeStateStatus": "CLEAN",
        "reviewDecision": "REVIEW_REQUIRED",
        "statusCheckRollup": [],
        "author": {"login": "octo"},
        "updatedAt": "2026-06-29T00:00:00Z",
    }
    data.update(overrides)
    return data


def test_reads_piped_json_without_gh(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module.sys, "stdin", NonInteractiveStdin(json.dumps([pr()])))

    def fail_run(*args, **kwargs):  # pragma: no cover - should never be called
        raise AssertionError("gh should not be called when stdin has JSON")

    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert module.load_prs("owner/repo", limit=20) == [pr()]


def test_empty_noninteractive_stdin_falls_back_to_live_gh(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module.sys, "stdin", NonInteractiveStdin(""))

    calls = []

    def fake_run(cmd, capture_output, text, timeout):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([pr(number=7)]), stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.load_prs("owner/repo", limit=20)[0]["number"] == 7
    assert calls and calls[0][:4] == ["gh", "pr", "list", "--repo"]


def test_empty_discovered_prs_emit_silent(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module.sys, "stdin", NonInteractiveStdin("[]"))

    assert module.main(["--repo", "owner/repo"]) == 0
    # main writes through print; format_report is the stable behavior check.
    assert module.format_report([]) == "[SILENT]"


def test_transient_gh_failure_retries(monkeypatch):
    module = load_module()
    attempts = []

    def fake_run(cmd, capture_output, text, timeout):
        attempts.append(cmd)
        if len(attempts) == 1:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="GraphQL: unexpected EOF")
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([pr(number=99)]), stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.fetch_live_prs("owner/repo", limit=5)[0]["number"] == 99
    assert len(attempts) == 2


def test_next_action_prioritizes_review_conflicts_checks_and_draft():
    module = load_module()

    assert "wait for draft" in module.next_action(pr(isDraft=True))
    assert "resolve conflicts" in module.next_action(pr(mergeStateStatus="DIRTY"))
    assert "address requested changes" in module.next_action(pr(reviewDecision="CHANGES_REQUESTED"))
    assert "fix failing checks" in module.next_action(
        pr(statusCheckRollup=[{"name": "tests", "conclusion": "FAILURE", "status": "COMPLETED"}])
    )
    assert "wait for checks" in module.next_action(
        pr(statusCheckRollup=[{"name": "tests", "status": "IN_PROGRESS", "conclusion": None}])
    )
    assert "review" in module.next_action(pr(reviewDecision="REVIEW_REQUIRED"))


def test_report_includes_actionable_fields():
    module = load_module()
    report = module.format_report([
        pr(number=1, title="A", reviewDecision="APPROVED"),
        pr(number=2, title="B", mergeStateStatus="DIRTY"),
    ])

    assert "TL;DR" in report
    assert "PR #1" in report
    assert "next action:" in report
    assert "resolve conflicts" in report
