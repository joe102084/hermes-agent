#!/usr/bin/env python3
"""Build an offline brief for recurring household maintenance tasks.

Input format (Markdown checklist lines):

- [ ] Fridge cleaning | every 30d | last: 2026-06-01 | lead: 7 | notes: clear expired food
- [ ] Air-conditioner cleaning | every 3 months | last: 2026-04-15

The script is intentionally read-only: it parses local notes and prints either a
Markdown brief, JSON, or [SILENT] when nothing needs attention.
"""

from __future__ import annotations

import argparse
import calendar
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable

CHECKLIST_RE = re.compile(r"^\s*-\s*\[ \]\s*(?P<body>.+?)\s*$")
CADENCE_RE = re.compile(
    r"^every\s+(?:(?P<amount>\d+)\s*)?(?P<unit>d|day|days|w|week|weeks|mo|month|months|y|year|years)$",
    re.IGNORECASE,
)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

UNIT_ALIASES = {
    "d": "day",
    "day": "day",
    "days": "day",
    "w": "week",
    "week": "week",
    "weeks": "week",
    "mo": "month",
    "month": "month",
    "months": "month",
    "y": "year",
    "year": "year",
    "years": "year",
}

GROUP_LABELS = {
    "overdue": "Overdue",
    "due_today": "Due today",
    "upcoming": "Upcoming",
}


@dataclass(frozen=True)
class MaintenanceTask:
    name: str
    cadence_amount: int
    cadence_unit: str
    last_done: date
    lead_days: int = 7
    notes: str = ""

    @property
    def next_due(self) -> date:
        return add_interval(self.last_done, self.cadence_amount, self.cadence_unit)


@dataclass(frozen=True)
class ClassifiedTask:
    task: MaintenanceTask
    days_delta: int

    @property
    def next_due(self) -> date:
        return self.task.next_due


def add_interval(start: date, amount: int, unit: str) -> date:
    if unit == "day":
        return start + timedelta(days=amount)
    if unit == "week":
        return start + timedelta(weeks=amount)
    if unit == "month":
        return add_months(start, amount)
    if unit == "year":
        return add_months(start, amount * 12)
    raise ValueError(f"Unsupported cadence unit: {unit}")


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(start.day, last_day))


def parse_date(raw: str) -> date:
    if not DATE_RE.match(raw):
        raise ValueError(f"Expected YYYY-MM-DD date, got {raw!r}")
    return datetime.strptime(raw, "%Y-%m-%d").date()


def parse_cadence(raw: str) -> tuple[int, str] | None:
    match = CADENCE_RE.match(raw.strip())
    if not match:
        return None
    amount = int(match.group("amount") or "1")
    unit = UNIT_ALIASES[match.group("unit").lower()]
    if amount <= 0:
        return None
    return amount, unit


def parse_tasks(text: str) -> list[MaintenanceTask]:
    tasks: list[MaintenanceTask] = []
    for line in text.splitlines():
        match = CHECKLIST_RE.match(line)
        if not match:
            continue
        task = parse_task_line(match.group("body"))
        if task is not None:
            tasks.append(task)
    return tasks


def parse_task_line(body: str) -> MaintenanceTask | None:
    parts = [part.strip() for part in body.split("|") if part.strip()]
    if not parts:
        return None

    name = parts[0]
    cadence: tuple[int, str] | None = None
    last_done: date | None = None
    lead_days = 7
    notes = ""

    for part in parts[1:]:
        lower = part.lower()
        if lower.startswith("every "):
            cadence = parse_cadence(part)
        elif lower.startswith("last:"):
            raw_date = part.split(":", 1)[1].strip()
            try:
                last_done = parse_date(raw_date)
            except ValueError:
                return None
        elif lower.startswith("lead:"):
            raw_lead = part.split(":", 1)[1].strip()
            try:
                lead_days = max(0, int(raw_lead))
            except ValueError:
                return None
        elif lower.startswith("notes:"):
            notes = part.split(":", 1)[1].strip()

    if not name or cadence is None or last_done is None:
        return None

    amount, unit = cadence
    return MaintenanceTask(
        name=name,
        cadence_amount=amount,
        cadence_unit=unit,
        last_done=last_done,
        lead_days=lead_days,
        notes=notes,
    )


def classify_tasks(
    tasks: Iterable[MaintenanceTask], *, today: date | None = None
) -> dict[str, list[ClassifiedTask]]:
    today = today or date.today()
    grouped: dict[str, list[ClassifiedTask]] = {
        "overdue": [],
        "due_today": [],
        "upcoming": [],
    }

    for task in tasks:
        days_delta = (task.next_due - today).days
        item = ClassifiedTask(task=task, days_delta=days_delta)
        if days_delta < 0:
            grouped["overdue"].append(item)
        elif days_delta == 0:
            grouped["due_today"].append(item)
        elif days_delta <= task.lead_days:
            grouped["upcoming"].append(item)

    for items in grouped.values():
        items.sort(key=lambda item: (item.next_due, item.task.name.lower()))
    return grouped


def render_markdown(grouped: dict[str, list[ClassifiedTask]], *, today: date) -> str:
    counts = {name: len(items) for name, items in grouped.items()}
    total = sum(counts.values())
    if total == 0:
        return "[SILENT]"

    lines = [
        f"TL;DR: {counts['overdue']} overdue, {counts['due_today']} due today, {counts['upcoming']} upcoming.",
        "",
        f"Date: {today.isoformat()}",
    ]

    for key in ("overdue", "due_today", "upcoming"):
        items = grouped[key]
        if not items:
            continue
        lines.extend(["", f"## {GROUP_LABELS[key]}"])
        for item in items:
            due = item.next_due.isoformat()
            suffix = format_delta(item.days_delta)
            note = f" — {item.task.notes}" if item.task.notes else ""
            lines.append(f"- {item.task.name}: due {due} ({suffix}){note}")
    return "\n".join(lines)


def format_delta(days_delta: int) -> str:
    if days_delta < 0:
        days = abs(days_delta)
        return f"{days} day{'s' if days != 1 else ''} overdue"
    if days_delta == 0:
        return "today"
    return f"in {days_delta} day{'s' if days_delta != 1 else ''}"


def render_json(grouped: dict[str, list[ClassifiedTask]], *, today: date) -> str:
    payload = {
        "today": today.isoformat(),
        "counts": {key: len(items) for key, items in grouped.items()},
    }
    for key, items in grouped.items():
        payload[key] = [item_to_dict(item) for item in items]
    return json.dumps(payload, indent=2, sort_keys=True)


def item_to_dict(item: ClassifiedTask) -> dict[str, object]:
    task = item.task
    return {
        "name": task.name,
        "next_due": item.next_due.isoformat(),
        "days_delta": item.days_delta,
        "cadence": {
            "amount": task.cadence_amount,
            "unit": task.cadence_unit,
        },
        "last_done": task.last_done.isoformat(),
        "lead_days": task.lead_days,
        "notes": task.notes,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build an offline morning brief for recurring maintenance tasks."
    )
    parser.add_argument("path", type=Path, help="Markdown file containing maintenance checklist lines")
    parser.add_argument(
        "--today",
        type=parse_date,
        default=date.today(),
        help="Override today's date for deterministic runs (YYYY-MM-DD)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON instead of Markdown")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        text = args.path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {args.path}: {exc}", file=sys.stderr)
        return 2

    tasks = parse_tasks(text)
    grouped = classify_tasks(tasks, today=args.today)
    output = render_json(grouped, today=args.today) if args.json else render_markdown(grouped, today=args.today)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
