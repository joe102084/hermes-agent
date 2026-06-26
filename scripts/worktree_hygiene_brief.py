#!/usr/bin/env python3
"""Build a read-only hygiene brief for local Git worktrees.

Spec / plan:
- Input: `git worktree list --porcelain`, per-worktree `git status --short --branch`,
  and optional `gh pr list` JSON.
- Output: deterministic Markdown grouping worktrees by attention needed.
- Safety: read-only; prints inspection commands only and never removes worktrees,
  closes PRs, merges, pushes, or deletes branches.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

GH_FIELDS = "number,title,url,headRefName,state,isDraft,updatedAt"
PRIORITY_ORDER = ("Needs attention", "Clean / low-touch", "Info")
MAINLINE_BRANCHES = {"main", "master", "develop", "dev"}


@dataclasses.dataclass(frozen=True)
class Worktree:
    path: str
    head: str = ""
    branch: str = ""
    detached: bool = False
    bare: bool = False
    prunable_reason: str = ""

    @property
    def is_mainline(self) -> bool:
        return self.branch in MAINLINE_BRANCHES


@dataclasses.dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    url: str
    branch: str
    state: str
    is_draft: bool
    updated_at: dt.datetime


@dataclasses.dataclass(frozen=True)
class BriefItem:
    worktree: Worktree
    priority: str
    reasons: tuple[str, ...]
    status_summary: str
    pr: PullRequest | None = None


def _strip_ref(value: str) -> str:
    prefix = "refs/heads/"
    return value[len(prefix) :] if value.startswith(prefix) else value


def parse_worktree_porcelain(raw: str) -> list[Worktree]:
    """Parse `git worktree list --porcelain` output."""
    worktrees: list[Worktree] = []
    current: dict[str, Any] = {}

    def flush() -> None:
        nonlocal current
        if current.get("path"):
            branch = _strip_ref(str(current.get("branch") or ""))
            worktrees.append(
                Worktree(
                    path=str(current["path"]),
                    head=str(current.get("HEAD") or current.get("head") or ""),
                    branch=branch,
                    detached=bool(current.get("detached")) or not bool(branch),
                    bare=bool(current.get("bare")),
                    prunable_reason=str(current.get("prunable") or ""),
                )
            )
        current = {}

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if " " in stripped:
            key, value = stripped.split(" ", 1)
        else:
            key, value = stripped, "true"
        if key == "worktree":
            if current.get("path"):
                flush()
            current["path"] = value
            continue
        current[key if key != "HEAD" else "HEAD"] = value
    flush()
    return worktrees


def _parse_time(value: str) -> dt.datetime:
    if not value:
        return dt.datetime.fromtimestamp(0, tz=dt.timezone.utc)
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def normalize_prs(raw_prs: Iterable[dict[str, Any]]) -> dict[str, PullRequest]:
    prs: dict[str, PullRequest] = {}
    for raw in raw_prs:
        branch = str(raw.get("headRefName") or "")
        if not branch:
            continue
        prs[branch] = PullRequest(
            number=int(raw.get("number") or 0),
            title=str(raw.get("title") or "(untitled)"),
            url=str(raw.get("url") or ""),
            branch=branch,
            state=str(raw.get("state") or "OPEN"),
            is_draft=bool(raw.get("isDraft", False)),
            updated_at=_parse_time(str(raw.get("updatedAt") or "")),
        )
    return prs


def _dirty_summary(status_output: str) -> tuple[bool, str]:
    modified = staged = untracked = other = 0
    for line in status_output.splitlines():
        if not line or line.startswith("##"):
            continue
        if line.startswith("??"):
            untracked += 1
        elif len(line) >= 2:
            index, working_tree = line[0], line[1]
            if index != " ":
                staged += 1
            if working_tree != " ":
                modified += 1
            if index == " " and working_tree == " ":
                other += 1
        else:
            other += 1
    parts: list[str] = []
    if staged:
        parts.append(f"{staged} staged")
    if modified:
        parts.append(f"{modified} modified")
    if untracked:
        parts.append(f"{untracked} untracked")
    if other:
        parts.append(f"{other} other")
    return bool(parts), ", ".join(parts) if parts else "clean"


def _age_label(updated_at: dt.datetime, now: dt.datetime) -> str:
    days = max(0, int((now - updated_at).total_seconds() // 86_400))
    if days:
        return f"{days}d ago"
    hours = max(0, int((now - updated_at).total_seconds() // 3600))
    return f"{hours}h ago"


def classify_worktrees(
    worktrees: Sequence[Worktree],
    *,
    status_by_path: Mapping[str, str],
    raw_prs: Iterable[dict[str, Any]],
    now: dt.datetime | None = None,
) -> list[BriefItem]:
    """Classify worktrees into a morning-review priority order."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    prs = normalize_prs(raw_prs)
    items: list[BriefItem] = []

    for worktree in worktrees:
        status = status_by_path.get(worktree.path, "")
        is_dirty, dirty_summary = _dirty_summary(status)
        pr = prs.get(worktree.branch)
        reasons: list[str] = []
        priority = "Clean / low-touch"

        if worktree.prunable_reason:
            priority = "Needs attention"
            reasons.append("Prunable")
        if worktree.detached:
            priority = "Needs attention"
            reasons.append("Detached HEAD")
        if is_dirty:
            priority = "Needs attention"
            reasons.append(f"Dirty: {dirty_summary}")
        if worktree.is_mainline:
            priority = "Info" if priority != "Needs attention" else priority
            if not reasons:
                reasons.append("Mainline worktree")
        elif not pr and not worktree.prunable_reason:
            priority = "Needs attention"
            reasons.append("No open PR found")
        elif pr:
            if pr.is_draft:
                reasons.append(f"Draft PR #{pr.number}")
            else:
                reasons.append(f"Open PR #{pr.number}")
            age_days = int((now - pr.updated_at).total_seconds() // 86_400)
            if age_days >= 14:
                priority = "Needs attention"
                reasons.append(f"PR stale: {_age_label(pr.updated_at, now)}")

        items.append(
            BriefItem(
                worktree=worktree,
                priority=priority,
                reasons=tuple(reasons or ("Clean",)),
                status_summary=dirty_summary,
                pr=pr,
            )
        )

    order = {name: index for index, name in enumerate(PRIORITY_ORDER)}
    return sorted(items, key=lambda item: (order.get(item.priority, 99), item.worktree.branch or item.worktree.path))


def render_markdown(items: Sequence[BriefItem], *, now: dt.datetime | None = None) -> str:
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    counts = Counter(item.priority for item in items)
    lines = [
        "# Worktree hygiene brief",
        "",
        f"Generated: {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "## TL;DR",
        "",
        f"- Total worktrees: {len(items)}",
        f"- Needs attention: {counts.get('Needs attention', 0)}",
        f"- Clean / low-touch: {counts.get('Clean / low-touch', 0)}",
        f"- Info: {counts.get('Info', 0)}",
        "",
    ]

    for priority in PRIORITY_ORDER:
        bucket = [item for item in items if item.priority == priority]
        if not bucket:
            continue
        lines.extend([f"## {priority}", ""])
        for item in bucket:
            wt = item.worktree
            title = wt.branch or wt.head[:12] or wt.path
            lines.append(f"- **{title}** — `{wt.path}`")
            lines.append(f"  - Why: {', '.join(item.reasons)}")
            if item.pr:
                draft = " draft" if item.pr.is_draft else ""
                lines.append(f"  - PR: #{item.pr.number}{draft} {item.pr.title} ({item.pr.url})")
            if wt.prunable_reason:
                lines.append(f"  - Prunable reason: {wt.prunable_reason}")
            lines.append(f"  - Inspect: `git -C {wt.path} status --short --branch`")
        lines.append("")

    lines.extend(
        [
            "## Safety",
            "",
            "- This helper is read-only. It does not remove worktrees, close PRs, merge, push, or delete branches.",
            "- Treat commands above as inspection starting points; cleanup still needs deliberate human approval.",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _run(cmd: Sequence[str], *, cwd: str | Path | None = None, retries: int = 0) -> str:
    last_error: subprocess.CalledProcessError | None = None
    for attempt in range(retries + 1):
        try:
            return subprocess.check_output(cmd, cwd=cwd, text=True, stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1)
    if last_error is not None:
        raise last_error
    return ""


def _read_json_file(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("PR JSON must be a list")
    return [item for item in data if isinstance(item, dict)]


def load_inputs(args: argparse.Namespace) -> tuple[list[Worktree], dict[str, str], list[dict[str, Any]]]:
    if args.worktree_porcelain_file:
        porcelain = Path(args.worktree_porcelain_file).read_text(encoding="utf-8")
    else:
        porcelain = _run(["git", "worktree", "list", "--porcelain"], cwd=args.repo)
    worktrees = parse_worktree_porcelain(porcelain)

    status_by_path: dict[str, str] = {}
    if args.status_json_file:
        raw_status = json.loads(Path(args.status_json_file).read_text(encoding="utf-8"))
        if not isinstance(raw_status, dict):
            raise ValueError("status JSON must be an object mapping path to status output")
        status_by_path = {str(key): str(value) for key, value in raw_status.items()}
    else:
        for worktree in worktrees:
            if worktree.prunable_reason:
                continue
            try:
                status_by_path[worktree.path] = _run(["git", "-C", worktree.path, "status", "--short", "--branch"])
            except subprocess.CalledProcessError:
                status_by_path[worktree.path] = ""

    if args.pr_json_file:
        raw_prs = _read_json_file(Path(args.pr_json_file))
    elif args.no_gh:
        raw_prs = []
    else:
        try:
            raw = _run(["gh", "pr", "list", "--state", "open", "--limit", "200", "--json", GH_FIELDS], cwd=args.repo, retries=2)
            raw_prs = json.loads(raw) if raw.strip() else []
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            raw_prs = []
    return worktrees, status_by_path, raw_prs


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a read-only Markdown hygiene brief for Git worktrees.")
    parser.add_argument("--repo", default=".", help="Repository directory used for live git/gh commands (default: cwd).")
    parser.add_argument("--worktree-porcelain-file", help="Fixture file containing `git worktree list --porcelain` output.")
    parser.add_argument("--status-json-file", help="Fixture JSON mapping worktree path to `git status --short --branch` output.")
    parser.add_argument("--pr-json-file", help="Fixture JSON array shaped like `gh pr list --json ...`.")
    parser.add_argument("--no-gh", action="store_true", help="Skip live `gh pr list`; useful for offline smoke checks.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    worktrees, status_by_path, raw_prs = load_inputs(args)
    items = classify_worktrees(worktrees, status_by_path=status_by_path, raw_prs=raw_prs)
    sys.stdout.write(render_markdown(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
