#!/usr/bin/env python3
"""Audit Markdown reminder notes against Hermes cron jobs.

This script is intentionally read-only. It scans bullet-style notes for explicit
cadence phrases and prints a small Markdown report that highlights reminders
that appear to be scheduled, disabled, or missing from cron.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?P<body>.+?)\s*$")
CADENCE_RE = re.compile(
    r"\b(?P<cadence>"
    r"daily|weekly|biweekly|fortnightly|monthly|quarterly|yearly|annually|annual|"
    r"every\s+\d+\s+(?:day|days|week|weeks|month|months|quarter|quarters|year|years)"
    r")\b",
    re.IGNORECASE,
)

STOPWORDS = {
    "a",
    "an",
    "and",
    "clean",
    "cleaning",
    "for",
    "joe",
    "me",
    "my",
    "of",
    "remind",
    "reminder",
    "review",
    "the",
    "to",
}


@dataclass(frozen=True)
class ReminderCandidate:
    title: str
    cadence: str
    schedule_hint: str
    source_line: str

    @property
    def tokens(self) -> set[str]:
        return meaningful_tokens(self.title)


@dataclass(frozen=True)
class CronJob:
    job_id: str
    name: str
    prompt: str
    enabled: bool

    @property
    def search_text(self) -> str:
        return f"{self.name} {self.prompt}".strip().lower()


@dataclass(frozen=True)
class AuditRow:
    candidate: ReminderCandidate
    status: str
    matched_job: CronJob | None = None


def normalize_cadence(raw: str) -> str:
    return " ".join(raw.lower().split())


def schedule_hint_for(cadence: str) -> str:
    cadence = normalize_cadence(cadence)
    mapping = {
        "daily": "every 1 day",
        "weekly": "every 1 week",
        "biweekly": "every 2 weeks",
        "fortnightly": "every 2 weeks",
        "monthly": "every 1 month",
        "quarterly": "every 3 months",
        "annually": "every 1 year",
        "annual": "every 1 year",
        "yearly": "every 1 year",
    }
    if cadence in mapping:
        return mapping[cadence]
    cadence = re.sub(r"\bevery\s+(\d+)\s+quarter(s?)\b", r"every \1 quarter\2", cadence)
    return cadence


def clean_title(body: str, cadence_match: re.Match[str]) -> str:
    before = body[: cadence_match.start()].strip(" -—–:;,.\t")
    after = body[cadence_match.end() :].strip(" -—–:;,.\t")
    title = before or after or body
    title = re.sub(r"\s+", " ", title).strip(" -—–:;,.\t")
    return title[:1].upper() + title[1:] if title else "Untitled reminder"


def extract_candidates(notes: str) -> list[ReminderCandidate]:
    candidates: list[ReminderCandidate] = []
    seen: set[tuple[str, str]] = set()
    for line in notes.splitlines():
        bullet = BULLET_RE.match(line)
        if not bullet:
            continue
        body = bullet.group("body")
        match = CADENCE_RE.search(body)
        if not match:
            continue
        cadence = normalize_cadence(match.group("cadence"))
        # Treat bare cadence words ("daily", "monthly", etc.) as cadence only
        # when they follow a title separator. This avoids false positives like
        # "Joe's daily work happens..." while still accepting "Review: monthly".
        if not cadence.startswith("every ") and body[: match.start()].rstrip()[-1:] not in {":", "-", "—", "–"}:
            continue
        candidate = ReminderCandidate(
            title=clean_title(body, match),
            cadence=cadence,
            schedule_hint=schedule_hint_for(cadence),
            source_line=line.strip(),
        )
        key = (candidate.title.lower(), candidate.cadence)
        if key not in seen:
            candidates.append(candidate)
            seen.add(key)
    return candidates


def load_jobs_from_text(raw_text: str) -> list[CronJob]:
    if not raw_text.strip():
        return []
    raw = json.loads(raw_text)
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict) and isinstance(raw.get("jobs"), dict):
        items = [dict(value, id=job_id) for job_id, value in raw["jobs"].items()]
    elif isinstance(raw, dict) and isinstance(raw.get("jobs"), list):
        items = raw["jobs"]
    elif isinstance(raw, dict):
        items = [dict(value, id=job_id) for job_id, value in raw.items() if isinstance(value, dict)]
    else:
        return []

    jobs: list[CronJob] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("id") or item.get("job_id") or index)
        name = str(item.get("name") or item.get("title") or "")
        prompt = str(item.get("prompt") or item.get("message") or "")
        enabled = bool(item.get("enabled", not item.get("disabled", False)))
        jobs.append(CronJob(job_id=job_id, name=name, prompt=prompt, enabled=enabled))
    return jobs


def meaningful_tokens(text: str) -> set[str]:
    raw_tokens = re.findall(r"[a-z0-9][a-z0-9-]{2,}", text.lower())
    tokens = {token for token in raw_tokens if token not in STOPWORDS}
    synonyms: dict[str, set[str]] = {
        "air-conditioner": {"aircon", "air-conditioner", "conditioner"},
        "aircon": {"aircon", "air-conditioner", "conditioner"},
        "fridge": {"fridge", "refrigerator"},
        "refrigerator": {"fridge", "refrigerator"},
    }
    expanded = set(tokens)
    for token in tokens:
        expanded.update(synonyms.get(token, set()))
    return expanded


def match_job(candidate: ReminderCandidate, jobs: Iterable[CronJob]) -> CronJob | None:
    candidate_tokens = candidate.tokens
    if not candidate_tokens:
        return None
    best: tuple[int, CronJob] | None = None
    for job in jobs:
        job_tokens = meaningful_tokens(job.search_text)
        overlap = len(candidate_tokens & job_tokens)
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, job)
    return best[1] if best else None


def audit(candidates: Iterable[ReminderCandidate], jobs: Iterable[CronJob]) -> list[AuditRow]:
    job_list = list(jobs)
    rows: list[AuditRow] = []
    for candidate in candidates:
        job = match_job(candidate, job_list)
        if job is None:
            rows.append(AuditRow(candidate=candidate, status="missing"))
        elif job.enabled:
            rows.append(AuditRow(candidate=candidate, status="scheduled", matched_job=job))
        else:
            rows.append(AuditRow(candidate=candidate, status="disabled", matched_job=job))
    return rows


def shell_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def suggestion_for(candidate: ReminderCandidate) -> str:
    return (
        "hermes cron create "
        f"{shell_single_quote(candidate.schedule_hint)} "
        f"--name {shell_single_quote(candidate.title)} "
        f"--prompt {shell_single_quote('Remind Joe: ' + candidate.title)}"
    )


def build_report(candidates: list[ReminderCandidate], jobs: list[CronJob]) -> str:
    rows = audit(candidates, jobs)
    lines = ["# Reminder cadence audit", ""]
    lines.append(f"Scanned reminder candidates: **{len(candidates)}**")
    lines.append(f"Cron jobs loaded: **{len(jobs)}**")
    lines.append("")
    if not rows:
        lines.append("No explicit cadence reminders found.")
        return "\n".join(lines).rstrip() + "\n"

    for row in rows:
        candidate = row.candidate
        if row.status == "scheduled" and row.matched_job:
            lines.append(f"- ✅ {candidate.title} — `{candidate.cadence}` matched enabled cron job `{row.matched_job.job_id}`.")
        elif row.status == "disabled" and row.matched_job:
            lines.append(f"- ⚠️ {candidate.title} — `{candidate.cadence}` matched disabled cron job `{row.matched_job.job_id}`; consider resuming it.")
        else:
            lines.append(f"- ❌ {candidate.title} — `{candidate.cadence}` appears unscheduled.")
            lines.append(f"  - Suggested command: `{suggestion_for(candidate)}`")
    return "\n".join(lines).rstrip() + "\n"


def read_text(path: Path | None) -> str:
    if path is None:
        import sys

        return sys.stdin.read()
    return path.read_text(encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notes", type=Path, help="Markdown/plain-text notes to scan. Defaults to stdin.")
    parser.add_argument("--jobs", type=Path, help="Optional Hermes cron jobs JSON file/export.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    notes = read_text(args.notes)
    jobs = load_jobs_from_text(args.jobs.read_text(encoding="utf-8")) if args.jobs else []
    print(build_report(extract_candidates(notes), jobs), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
