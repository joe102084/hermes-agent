#!/usr/bin/env python3
"""Generate a read-only inventory report for Hermes skills.

The script is intentionally small and dependency-free so it can run from cron
pre-checks, local shells, or CI without requiring Hermes runtime imports.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


DEFAULT_STALE_AFTER_DAYS = 90


def _parse_scalar(value: str) -> Any:
    value = value.strip()
    if not value:
        return ""
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return value


def parse_frontmatter(text: str) -> dict[str, Any]:
    """Parse the simple YAML frontmatter shape used by skill files.

    This deliberately handles only top-level ``key: value`` pairs because the
    report needs a few metadata fields and should not depend on PyYAML.
    """

    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}

    metadata: dict[str, Any] = {}
    for line in text[4:end].splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        if key and not key.startswith("-"):
            metadata[key.strip()] = _parse_scalar(value)
    return metadata


def _iso_to_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_usage(root: Path) -> dict[str, dict[str, Any]]:
    usage_path = root / ".usage.json"
    if not usage_path.exists():
        return {}
    try:
        payload = json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    if isinstance(payload, dict) and isinstance(payload.get("skills"), dict):
        return {
            str(name): data
            for name, data in payload["skills"].items()
            if isinstance(data, dict)
        }
    return {
        str(name): data
        for name, data in payload.items()
        if isinstance(data, dict)
    }


def _relative_skill_path(skill_file: Path, root: Path) -> str:
    try:
        return str(skill_file.parent.relative_to(root))
    except ValueError:
        return str(skill_file.parent)


def _category_for(rel_path: str) -> str:
    parts = Path(rel_path).parts
    return parts[0] if parts else "."


def discover_skills(roots: Iterable[Path]) -> list[dict[str, Any]]:
    skills: list[dict[str, Any]] = []
    for raw_root in roots:
        root = raw_root.expanduser().resolve()
        if not root.exists():
            continue
        usage = _load_usage(root)
        for skill_file in sorted(root.rglob("SKILL.md")):
            try:
                text = skill_file.read_text(encoding="utf-8")
            except OSError:
                continue
            metadata = parse_frontmatter(text)
            name = str(metadata.get("name") or "").strip()
            rel_path = _relative_skill_path(skill_file, root)
            skill_usage = usage.get(name, {}) if name else {}
            skills.append(
                {
                    "name": name,
                    "description": str(metadata.get("description") or "").strip(),
                    "created_by": str(metadata.get("created_by") or "").strip(),
                    "path": rel_path,
                    "root": str(root),
                    "location": str(root / rel_path),
                    "category": _category_for(rel_path),
                    "usage": skill_usage,
                }
            )
    return skills


def _metadata_issues(skill: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if not skill["name"]:
        issues.append("missing name")
    if not skill["description"]:
        issues.append("missing description")
    elif len(skill["description"]) > 1024:
        issues.append("description over 1024 chars")
    return issues


def build_report(
    roots: Iterable[Path],
    *,
    now: str | datetime | None = None,
    stale_after_days: int = DEFAULT_STALE_AFTER_DAYS,
    max_items: int = 20,
) -> dict[str, Any]:
    now_dt = (
        _iso_to_datetime(now) if isinstance(now, str) else now.astimezone(timezone.utc) if now else None
    ) or datetime.now(timezone.utc)
    skills = discover_skills(roots)

    categories = dict(sorted(Counter(skill["category"] for skill in skills).items()))

    locations_by_name: dict[str, list[str]] = defaultdict(list)
    for skill in skills:
        if skill["name"]:
            locations_by_name[skill["name"]].append(skill["location"])
    duplicates = {
        name: locations
        for name, locations in sorted(locations_by_name.items())
        if len(locations) > 1
    }

    metadata_issues = []
    for skill in skills:
        issues = _metadata_issues(skill)
        if issues:
            metadata_issues.append({"path": skill["path"], "issues": issues})

    stale_candidates: list[dict[str, Any]] = []
    for skill in skills:
        usage = skill.get("usage") or {}
        state = str(usage.get("state") or "").strip()
        last_activity = str(usage.get("last_activity_at") or "").strip()
        last_activity_dt = _iso_to_datetime(last_activity)
        age_days = None
        if last_activity_dt:
            age_days = max(0, (now_dt - last_activity_dt).days)

        agent_created = skill.get("created_by") == "agent"
        flagged_by_state = state in {"stale", "archived", "needs_review"}
        flagged_by_age = bool(agent_created and age_days is not None and age_days >= stale_after_days)
        if flagged_by_state or flagged_by_age:
            stale_candidates.append(
                {
                    "name": skill["name"],
                    "path": skill["path"],
                    "state": state or "inactive",
                    "last_activity_at": last_activity or None,
                    "use_count": int(usage.get("use_count") or 0),
                    "age_days": age_days,
                }
            )

    stale_candidates.sort(key=lambda item: (item["age_days"] is None, -(item["age_days"] or 0), item["path"]))

    return {
        "total_skills": len(skills),
        "roots": [str(Path(root).expanduser().resolve()) for root in roots],
        "categories": categories,
        "duplicates": duplicates,
        "metadata_issues": metadata_issues[:max_items],
        "stale_candidates": stale_candidates[:max_items],
    }


def _bullet_lines(items: Iterable[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def format_markdown(report: dict[str, Any]) -> str:
    lines = ["# Hermes Skill Inventory Report", ""]
    lines.append(f"Total skills: {report['total_skills']}")
    lines.append("")

    lines.append("## Categories")
    if report["categories"]:
        lines.append(_bullet_lines(f"{name}: {count}" for name, count in report["categories"].items()))
    else:
        lines.append("No skills found in scanned roots.")
    lines.append("")

    lines.append("## Duplicate names")
    if report["duplicates"]:
        lines.append(_bullet_lines(f"{name}: {', '.join(paths)}" for name, paths in report["duplicates"].items()))
    else:
        lines.append("No duplicate skill names found.")
    lines.append("")

    lines.append("## Metadata issues")
    if report["metadata_issues"]:
        lines.append(_bullet_lines(f"{item['path']}: {', '.join(item['issues'])}" for item in report["metadata_issues"]))
    else:
        lines.append("No metadata issues found.")
    lines.append("")

    lines.append("## Stale candidates")
    if report["stale_candidates"]:
        lines.append(
            _bullet_lines(
                f"{item['name'] or '(unnamed)'} ({item['path']}): state={item['state']}, "
                f"age_days={item['age_days']}, use_count={item['use_count']}"
                for item in report["stale_candidates"]
            )
        )
    else:
        lines.append("No stale candidates found.")

    return "\n".join(lines) + "\n"


def _default_roots() -> list[Path]:
    hermes_home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
    repo_root = Path(__file__).resolve().parents[1]
    return [hermes_home / "skills", repo_root / "skills", repo_root / "optional-skills"]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        type=Path,
        help="Skill root to scan. Repeatable. Defaults to Hermes home and repo skill roots.",
    )
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--now", help="ISO timestamp for deterministic age calculations.")
    parser.add_argument("--stale-after-days", type=int, default=DEFAULT_STALE_AFTER_DAYS)
    parser.add_argument("--max-items", type=int, default=20)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    roots = args.root or _default_roots()
    report = build_report(
        roots,
        now=args.now,
        stale_after_days=args.stale_after_days,
        max_items=args.max_items,
    )
    if args.format == "json":
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(format_markdown(report), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
