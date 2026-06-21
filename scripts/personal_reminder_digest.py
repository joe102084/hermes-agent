#!/usr/bin/env python3
"""Render a read-only digest from a simple Markdown recurring-reminder list.

Expected row shape:
    - [ ] Fridge cleaning | every 30d | last: 2026-05-15 | owner: Joe

The script intentionally ignores incomplete/template rows so it is safe to run
against human-maintained notes that include nearby instructions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX])]\s+(?P<body>.+?)\s*$")
EVERY_RE = re.compile(r"^every\s+(?P<count>\d+)\s*(?P<unit>[a-zA-Z]+)$", re.IGNORECASE)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UNIT_ALIASES = {
    "d": "days",
    "day": "days",
    "days": "days",
    "w": "weeks",
    "week": "weeks",
    "weeks": "weeks",
    "mo": "months",
    "mos": "months",
    "month": "months",
    "months": "months",
    "y": "years",
    "yr": "years",
    "yrs": "years",
    "year": "years",
    "years": "years",
}


@dataclass(frozen=True)
class Recurrence:
    count: int
    unit: str
    label: str


@dataclass(frozen=True)
class Reminder:
    name: str
    recurrence: Recurrence
    last_done: date
    owner: str | None = None
    notes: str | None = None
    source_line: int = 0


@dataclass(frozen=True)
class ReminderStatus:
    name: str
    cadence: str
    last_done: date
    next_due: date
    days_until_due: int
    owner: str | None
    notes: str | None
    source_line: int


@dataclass(frozen=True)
class Digest:
    today: date
    horizon_days: int
    overdue: list[ReminderStatus]
    due_today: list[ReminderStatus]
    upcoming: list[ReminderStatus]


def _parse_recurrence(value: str) -> Recurrence | None:
    match = EVERY_RE.match(value.strip())
    if not match:
        return None
    count = int(match.group("count"))
    if count <= 0:
        return None
    unit = UNIT_ALIASES.get(match.group("unit").lower())
    if unit is None:
        return None
    return Recurrence(count=count, unit=unit, label=value.strip())


def _parse_date(value: str) -> date | None:
    value = value.strip()
    if not DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    max_day = _days_in_month(year, month)
    return date(year, month, min(start.day, max_day))


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        following = date(year + 1, 1, 1)
    else:
        following = date(year, month + 1, 1)
    return (following - timedelta(days=1)).day


def next_due_date(reminder: Reminder) -> date:
    recurrence = reminder.recurrence
    if recurrence.unit == "days":
        return reminder.last_done + timedelta(days=recurrence.count)
    if recurrence.unit == "weeks":
        return reminder.last_done + timedelta(weeks=recurrence.count)
    if recurrence.unit == "months":
        return _add_months(reminder.last_done, recurrence.count)
    if recurrence.unit == "years":
        return _add_months(reminder.last_done, recurrence.count * 12)
    raise ValueError(f"unsupported recurrence unit: {recurrence.unit}")


def parse_reminders(markdown: str) -> list[Reminder]:
    reminders: list[Reminder] = []
    for line_number, line in enumerate(markdown.splitlines(), start=1):
        match = CHECKBOX_RE.match(line)
        if not match or match.group(1).strip().lower() == "x":
            continue

        parts = [part.strip() for part in match.group("body").split("|")]
        if len(parts) < 3 or not parts[0]:
            continue

        name = parts[0]
        recurrence: Recurrence | None = None
        last_done: date | None = None
        owner: str | None = None
        notes: str | None = None

        for part in parts[1:]:
            lowered = part.lower()
            if lowered.startswith("every "):
                recurrence = _parse_recurrence(part)
            elif lowered.startswith("last:"):
                last_done = _parse_date(part.split(":", 1)[1])
            elif lowered.startswith("owner:"):
                owner = part.split(":", 1)[1].strip() or None
            elif lowered.startswith("notes:"):
                notes = part.split(":", 1)[1].strip() or None

        if recurrence is None or last_done is None:
            continue

        reminders.append(
            Reminder(
                name=name,
                recurrence=recurrence,
                last_done=last_done,
                owner=owner,
                notes=notes,
                source_line=line_number,
            )
        )
    return reminders


def build_digest(
    reminders: list[Reminder], *, today: date | None = None, horizon_days: int = 14
) -> Digest:
    today = today or date.today()
    horizon = max(0, horizon_days)
    overdue: list[ReminderStatus] = []
    due_today: list[ReminderStatus] = []
    upcoming: list[ReminderStatus] = []

    for reminder in reminders:
        due = next_due_date(reminder)
        days_until_due = (due - today).days
        status = ReminderStatus(
            name=reminder.name,
            cadence=reminder.recurrence.label,
            last_done=reminder.last_done,
            next_due=due,
            days_until_due=days_until_due,
            owner=reminder.owner,
            notes=reminder.notes,
            source_line=reminder.source_line,
        )
        if days_until_due < 0:
            overdue.append(status)
        elif days_until_due == 0:
            due_today.append(status)
        elif days_until_due <= horizon:
            upcoming.append(status)

    sort_key = lambda item: (item.next_due, item.name.lower())
    return Digest(
        today=today,
        horizon_days=horizon,
        overdue=sorted(overdue, key=sort_key),
        due_today=sorted(due_today, key=sort_key),
        upcoming=sorted(upcoming, key=sort_key),
    )


def _status_line(item: ReminderStatus) -> str:
    if item.days_until_due < 0:
        timing = f"{abs(item.days_until_due)}d overdue"
    elif item.days_until_due == 0:
        timing = "due today"
    else:
        timing = f"in {item.days_until_due}d"

    line = (
        f"- **{item.name}** — due {item.next_due.isoformat()} ({timing}); "
        f"{item.cadence}"
    )
    if item.owner:
        line += f"; owner: {item.owner}"
    if item.notes:
        line += f"; notes: {item.notes}"
    return line


def render_markdown(digest: Digest) -> str:
    sections = [
        ("Overdue", digest.overdue),
        ("Due today", digest.due_today),
        (f"Upcoming within {digest.horizon_days}d", digest.upcoming),
    ]
    lines = [f"# Personal reminder digest — {digest.today.isoformat()}", ""]

    if not any(items for _, items in sections):
        lines.append(f"No due or upcoming reminders within {digest.horizon_days} days.")
        return "\n".join(lines) + "\n"

    for title, items in sections:
        lines.append(f"## {title} ({len(items)})")
        if items:
            lines.extend(_status_line(item) for item in items)
        else:
            lines.append("None.")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _status_to_dict(item: ReminderStatus) -> dict[str, object]:
    return {
        "name": item.name,
        "cadence": item.cadence,
        "last_done": item.last_done.isoformat(),
        "next_due": item.next_due.isoformat(),
        "days_until_due": item.days_until_due,
        "owner": item.owner,
        "notes": item.notes,
        "source_line": item.source_line,
    }


def render_json(digest: Digest) -> str:
    payload = {
        "today": digest.today.isoformat(),
        "horizon_days": digest.horizon_days,
        "overdue": [_status_to_dict(item) for item in digest.overdue],
        "due_today": [_status_to_dict(item) for item in digest.due_today],
        "upcoming": [_status_to_dict(item) for item in digest.upcoming],
    }
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Markdown reminder file to read")
    parser.add_argument(
        "--today",
        type=_parse_date_arg,
        default=date.today(),
        help="Override today's date (YYYY-MM-DD), useful for cron tests",
    )
    parser.add_argument(
        "--horizon-days",
        type=int,
        default=14,
        help="Include upcoming reminders due within this many days",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format",
    )
    return parser


def _parse_date_arg(value: str) -> date:
    parsed = _parse_date(value)
    if parsed is None:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        markdown = args.path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: could not read {args.path}: {exc}", file=sys.stderr)
        return 2

    reminders = parse_reminders(markdown)
    digest = build_digest(reminders, today=args.today, horizon_days=args.horizon_days)
    if args.format == "json":
        print(render_json(digest), end="")
    else:
        print(render_markdown(digest), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
