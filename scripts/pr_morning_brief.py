#!/usr/bin/env python3
"""Build an actionable morning brief from GitHub pull request metadata.

This helper is intentionally read-only. It accepts PR JSON on stdin when used in
pipelines, but unattended cron wrappers often run with a non-interactive empty
stdin. In that case, it falls back to `gh pr list` instead of mistaking the empty
pipe for an empty PR set.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

DEFAULT_FIELDS = (
    "number,title,url,isDraft,mergeStateStatus,reviewDecision,"
    "statusCheckRollup,updatedAt,author"
)
TRANSIENT_ERROR_MARKERS = (
    "unexpected eof",
    "502",
    "503",
    "504",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
    "temporarily unavailable",
)
SUCCESSFUL_CHECK_CONCLUSIONS = {"SUCCESS", "SKIPPED", "NEUTRAL"}
PENDING_CHECK_STATUSES = {"QUEUED", "IN_PROGRESS", "PENDING", "REQUESTED", "WAITING"}


def _stdin_payload() -> str | None:
    """Return non-empty piped stdin, `None` when stdin should be ignored."""
    stdin = sys.stdin
    try:
        is_tty = stdin.isatty()
    except Exception:
        is_tty = True
    if is_tty:
        return None
    payload = stdin.read()
    if not payload.strip():
        return None
    return payload


def _parse_json_payload(payload: str) -> list[dict[str, Any]]:
    parsed = json.loads(payload)
    if isinstance(parsed, dict):
        if isinstance(parsed.get("pullRequests"), list):
            parsed = parsed["pullRequests"]
        elif isinstance(parsed.get("prs"), list):
            parsed = parsed["prs"]
        else:
            parsed = [parsed]
    if not isinstance(parsed, list):
        raise ValueError("PR input must be a JSON list or object")
    return [item for item in parsed if isinstance(item, dict)]


def _is_transient_error(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(marker in lowered for marker in TRANSIENT_ERROR_MARKERS)


def fetch_live_prs(repo: str, *, limit: int = 20, retries: int = 1, timeout: int = 45) -> list[dict[str, Any]]:
    """Fetch open PRs with the GitHub CLI, retrying transient failures."""
    cmd = [
        "gh",
        "pr",
        "list",
        "--repo",
        repo,
        "--state",
        "open",
        "--json",
        DEFAULT_FIELDS,
        "--limit",
        str(limit),
    ]
    last_error = ""
    for attempt in range(retries + 1):
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError as exc:
            raise RuntimeError("gh CLI is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            last_error = f"gh pr list timed out after {timeout}s"
            if attempt < retries:
                continue
            raise RuntimeError(last_error) from exc

        if result.returncode == 0:
            try:
                parsed = json.loads(result.stdout or "[]")
            except json.JSONDecodeError as exc:
                raise RuntimeError("gh pr list returned invalid JSON") from exc
            if not isinstance(parsed, list):
                raise RuntimeError("gh pr list returned a non-list JSON payload")
            return [item for item in parsed if isinstance(item, dict)]

        last_error = result.stderr.strip() or result.stdout.strip() or "unknown gh error"
        if attempt < retries and _is_transient_error(last_error):
            continue
        break

    raise RuntimeError(f"gh pr list failed: {last_error}")


def load_prs(repo: str, *, limit: int = 20) -> list[dict[str, Any]]:
    """Load PRs from stdin JSON, or live GitHub when stdin is empty/unavailable."""
    payload = _stdin_payload()
    if payload is not None:
        return _parse_json_payload(payload)
    return fetch_live_prs(repo, limit=limit)


def _check_state(check: dict[str, Any]) -> tuple[bool, bool]:
    status = str(check.get("status") or "").upper()
    conclusion = check.get("conclusion")
    conclusion_text = str(conclusion or "").upper()
    if status in PENDING_CHECK_STATUSES or (status and status != "COMPLETED" and not conclusion):
        return False, True
    if conclusion_text and conclusion_text not in SUCCESSFUL_CHECK_CONCLUSIONS:
        return True, False
    return False, False


def check_summary(pr: dict[str, Any]) -> tuple[int, int]:
    """Return `(failed, pending)` counts from a PR's statusCheckRollup."""
    failed = 0
    pending = 0
    checks = pr.get("statusCheckRollup") or []
    if not isinstance(checks, list):
        return failed, pending
    for check in checks:
        if not isinstance(check, dict):
            continue
        is_failed, is_pending = _check_state(check)
        failed += int(is_failed)
        pending += int(is_pending)
    return failed, pending


def next_action(pr: dict[str, Any]) -> str:
    """Return a deterministic action hint for a PR."""
    if pr.get("isDraft"):
        return "wait for draft / ask owner to mark ready"

    merge_state = str(pr.get("mergeStateStatus") or "").upper()
    if merge_state in {"DIRTY", "UNKNOWN"}:
        return "resolve conflicts / rebase"

    review_decision = str(pr.get("reviewDecision") or "").upper()
    if review_decision == "CHANGES_REQUESTED":
        return "address requested changes"

    failed_checks, pending_checks = check_summary(pr)
    if failed_checks:
        return "fix failing checks"
    if pending_checks:
        return "wait for checks"

    if review_decision in {"REVIEW_REQUIRED", "", "NONE"}:
        return "review"
    if review_decision == "APPROVED":
        return "merge when ready"
    return "review"


def _author_login(pr: dict[str, Any]) -> str:
    author = pr.get("author")
    if isinstance(author, dict):
        login = author.get("login")
        if login:
            return f"@{login}"
    if isinstance(author, str) and author:
        return f"@{author.lstrip('@')}"
    return "unknown author"


def format_report(prs: list[dict[str, Any]]) -> str:
    """Format PRs as a concise morning brief, or `[SILENT]` when empty."""
    if not prs:
        return "[SILENT]"

    lines = [
        f"TL;DR: {len(prs)} open PR(s) need triage.",
        "",
        "## PR morning brief",
    ]
    for item in prs:
        number = item.get("number", "?")
        title = item.get("title") or "Untitled PR"
        url = item.get("url") or ""
        failed, pending = check_summary(item)
        checks = []
        if failed:
            checks.append(f"{failed} failed")
        if pending:
            checks.append(f"{pending} pending")
        if not checks:
            checks.append("checks clear/unknown")
        lines.extend(
            [
                f"- PR #{number}: {title}",
                f"  - link: {url}" if url else "  - link: unavailable",
                f"  - author: {_author_login(item)}",
                f"  - state: draft={bool(item.get('isDraft'))}, merge={item.get('mergeStateStatus') or 'unknown'}, review={item.get('reviewDecision') or 'unknown'}, checks={', '.join(checks)}",
                f"  - next action: {next_action(item)}",
            ]
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="NousResearch/hermes-agent", help="GitHub owner/repo to query when stdin has no JSON")
    parser.add_argument("--limit", type=int, default=20, help="Maximum open PRs to fetch from GitHub")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        prs = load_prs(args.repo, limit=args.limit)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(format_report(prs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
