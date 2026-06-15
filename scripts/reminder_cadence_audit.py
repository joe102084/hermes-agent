#!/usr/bin/env python3
"""Audit recurring reminders from a Markdown note.

The script is intentionally offline: it does not create reminders, send
messages, call external services, or mutate live state. It converts a
human-maintained recurring-task note into a deterministic review brief.
"""

from __future__ import annotations

import argparse
import calendar
import json
import re
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Sequence

BULLET_RE = re.compile(r"^[-*+]\s+(?P<body>.+?)\s*$")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+(?P<title>.+?)\s*$")
FIELD_RE = re.compile(
    r"(?:^|\s)(?P<key>cadence|last|last_done|next|owner|status)\s*:\s*(?P<value>.*?)(?=\s*(?:[;|]|\s+—\s+|\s+-\s+|\s+--\s+|$))",
    re.IGNORECASE,
)
GUIDANCE_SECTION_RE = re.compile(
    r"\b(format|instructions?|notes?|safety|permission|template|output|example|contract|verification|goal|input)\b",
    re.IGNORECASE,
)

_BLOCKED_TERMS = ("blocked", "waiting", "paused", "parked", "hold")


@dataclass(frozen=True)
class RecurringTask:
    """One recurring task extracted from a Markdown bullet."""

    title: str
    section: str
    cadence: str | None
    last_done: str | None
    next_due: str | None
    owner: str | None
    status: str | None
    raw: str


@dataclass(frozen=True)
class AuditedTask:
    """A task with computed due-date state."""

    task: RecurringTask
    due_date: date
    days_delta: int


@dataclass(frozen=True)
class ReminderAudit:
    count: int
    overdue: list[AuditedTask]
    due_today: list[AuditedTask]
    upcoming: list[AuditedTask]
    later: list[AuditedTask]
    blocked: list[RecurringTask]
    missing_metadata: list[RecurringTask]


def _normalize_field(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip(" -—;|,.")
    return cleaned or None


def _extract_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in FIELD_RE.finditer(body):
        key = match.group("key").lower()
        if key == "last":
            key = "last_done"
        value = _normalize_field(match.group("value"))
        if value:
            fields[key] = value
    return fields


def _title_from_body(body: str) -> str:
    field_match = re.search(
        r"(?:^|[;|]|\s+—\s+|\s+-\s+|\s+--\s+)\s*(cadence|last|last_done|next|owner|status)\s*:",
        body,
        re.IGNORECASE,
    )
    title_source = body[: field_match.start()] if field_match else body
    title = re.split(r"\s*(?:—|--|\|)\s*", title_source, maxsplit=1)[0]
    title = re.sub(r"\s+", " ", title).strip(" -—:;|")
    return title or "Untitled task"


def parse_date(value: str) -> date:
    """Parse an ISO date string."""

    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:  # pragma: no cover - exact message is Python-owned
        raise ValueError(f"Expected YYYY-MM-DD date, got {value!r}") from exc


def _add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _parse_cadence(cadence: str) -> tuple[str, int]:
    normalized = cadence.strip().lower()
    aliases = {
        "daily": ("days", 1),
        "weekly": ("weeks", 1),
        "biweekly": ("weeks", 2),
        "fortnightly": ("weeks", 2),
        "monthly": ("months", 1),
        "quarterly": ("months", 3),
        "yearly": ("years", 1),
        "annually": ("years", 1),
        "annual": ("years", 1),
    }
    if normalized in aliases:
        return aliases[normalized]

    match = re.fullmatch(r"(?:(\d+)\s*)?(day|days|week|weeks|month|months|quarter|quarters|year|years)", normalized)
    if not match:
        raise ValueError(f"Unsupported cadence {cadence!r}")

    amount = int(match.group(1) or "1")
    unit = match.group(2)
    if unit.startswith("quarter"):
        return ("months", amount * 3)
    if unit.endswith("s"):
        return (unit, amount)
    return (unit + "s", amount)


def compute_due_date(last_done: str, cadence: str) -> date:
    """Compute due date from an ISO last-done date and cadence phrase."""

    start = parse_date(last_done)
    unit, amount = _parse_cadence(cadence)
    if unit == "days":
        return start + timedelta(days=amount)
    if unit == "weeks":
        return start + timedelta(weeks=amount)
    if unit == "months":
        return _add_months(start, amount)
    if unit == "years":
        return _add_months(start, amount * 12)
    raise ValueError(f"Unsupported cadence unit {unit!r}")


def parse_tasks(path: str | Path) -> list[RecurringTask]:
    """Parse top-level Markdown bullets into recurring tasks."""

    reminder_path = Path(path).expanduser()
    text = reminder_path.read_text(encoding="utf-8")
    tasks: list[RecurringTask] = []
    section = "Unsectioned"

    for line in text.splitlines():
        heading = HEADING_RE.match(line)
        if heading:
            section = heading.group("title").strip()
            continue

        bullet = BULLET_RE.match(line)
        if not bullet or GUIDANCE_SECTION_RE.search(section):
            continue

        raw = bullet.group("body").strip()
        fields = _extract_fields(raw)
        tasks.append(
            RecurringTask(
                title=_title_from_body(raw),
                section=section,
                cadence=fields.get("cadence"),
                last_done=fields.get("last_done"),
                next_due=fields.get("next"),
                owner=fields.get("owner"),
                status=fields.get("status"),
                raw=raw,
            )
        )

    return tasks


def _is_blocked(task: RecurringTask) -> bool:
    status = (task.status or "").lower()
    return any(term in status for term in _BLOCKED_TERMS)


def _due_for(task: RecurringTask) -> date | None:
    if task.next_due:
        return parse_date(task.next_due)
    if task.last_done and task.cadence:
        return compute_due_date(task.last_done, task.cadence)
    return None


def _sort_audited(items: Iterable[AuditedTask]) -> list[AuditedTask]:
    return sorted(items, key=lambda item: (item.due_date, item.task.section.lower(), item.task.title.lower()))


def audit_tasks(tasks: Iterable[RecurringTask], *, today: date | None = None, upcoming_days: int = 30) -> ReminderAudit:
    """Bucket recurring tasks by due-date state."""

    today = today or date.today()
    overdue: list[AuditedTask] = []
    due_today: list[AuditedTask] = []
    upcoming: list[AuditedTask] = []
    later: list[AuditedTask] = []
    blocked: list[RecurringTask] = []
    missing_metadata: list[RecurringTask] = []
    count = 0

    for task in tasks:
        count += 1
        if _is_blocked(task):
            blocked.append(task)
            continue

        due_date = _due_for(task)
        if due_date is None:
            missing_metadata.append(task)
            continue

        item = AuditedTask(task=task, due_date=due_date, days_delta=(due_date - today).days)
        if item.days_delta < 0:
            overdue.append(item)
        elif item.days_delta == 0:
            due_today.append(item)
        elif item.days_delta <= upcoming_days:
            upcoming.append(item)
        else:
            later.append(item)

    blocked.sort(key=lambda task: (task.section.lower(), task.title.lower()))
    missing_metadata.sort(key=lambda task: (task.section.lower(), task.title.lower()))
    return ReminderAudit(
        count=count,
        overdue=_sort_audited(overdue),
        due_today=_sort_audited(due_today),
        upcoming=_sort_audited(upcoming),
        later=_sort_audited(later),
        blocked=blocked,
        missing_metadata=missing_metadata,
    )


def _format_audited(item: AuditedTask) -> str:
    task = item.task
    if item.days_delta < 0:
        timing = f"{abs(item.days_delta)}d overdue"
    elif item.days_delta == 0:
        timing = "due today"
    else:
        timing = f"due in {item.days_delta}d"

    bits = [task.section, f"due {item.due_date.isoformat()}", timing]
    if task.cadence:
        bits.append(f"cadence {task.cadence}")
    if task.owner:
        bits.append(f"owner {task.owner}")
    return f"- {task.title} ({'; '.join(bits)})"


def _format_task(task: RecurringTask) -> str:
    bits = [task.section]
    if task.cadence:
        bits.append(f"cadence {task.cadence}")
    if task.last_done:
        bits.append(f"last {task.last_done}")
    if task.next_due:
        bits.append(f"next {task.next_due}")
    if task.status:
        bits.append(f"status {task.status}")
    return f"- {task.title} ({'; '.join(bits)})"


def build_markdown_brief(audit: ReminderAudit) -> str:
    """Render a compact Markdown reminder audit brief."""

    lines = ["# Reminder Cadence Audit", "", f"Tasks: {audit.count}"]

    lines.extend(["", "## Due / overdue"])
    due_items = audit.overdue + audit.due_today
    if due_items:
        lines.extend(_format_audited(item) for item in due_items)
    else:
        lines.append("- None")

    lines.extend(["", "## Upcoming"])
    if audit.upcoming:
        lines.extend(_format_audited(item) for item in audit.upcoming)
    else:
        lines.append("- None")

    lines.extend(["", "## Blocked / paused"])
    if audit.blocked:
        lines.extend(_format_task(task) for task in audit.blocked)
    else:
        lines.append("- None")

    lines.extend(["", "## Missing cadence or last-done"])
    if audit.missing_metadata:
        lines.extend(_format_task(task) for task in audit.missing_metadata)
    else:
        lines.append("- None")

    return "\n".join(lines) + "\n"


def _audited_to_dict(item: AuditedTask) -> dict[str, object]:
    payload = asdict(item.task)
    payload["due_date"] = item.due_date.isoformat()
    payload["days_delta"] = item.days_delta
    return payload


def build_json_payload(audit: ReminderAudit) -> dict[str, object]:
    return {
        "count": audit.count,
        "overdue": [_audited_to_dict(item) for item in audit.overdue],
        "due_today": [_audited_to_dict(item) for item in audit.due_today],
        "upcoming": [_audited_to_dict(item) for item in audit.upcoming],
        "later": [_audited_to_dict(item) for item in audit.later],
        "blocked": [asdict(task) for task in audit.blocked],
        "missing_metadata": [asdict(task) for task in audit.missing_metadata],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reminders", help="Markdown recurring-reminders path")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--today", help="Override today's date as YYYY-MM-DD")
    parser.add_argument("--upcoming-days", type=int, default=30, help="Window for upcoming reminders")
    args = parser.parse_args(argv)

    today = parse_date(args.today) if args.today else date.today()
    audit = audit_tasks(parse_tasks(args.reminders), today=today, upcoming_days=args.upcoming_days)
    if args.format == "json":
        print(json.dumps(build_json_payload(audit), indent=2, sort_keys=True))
    else:
        print(build_markdown_brief(audit), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke tests
    raise SystemExit(main())
