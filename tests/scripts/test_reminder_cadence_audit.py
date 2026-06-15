import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "reminder_cadence_audit.py"

spec = importlib.util.spec_from_file_location("reminder_cadence_audit", SCRIPT_PATH)
assert spec is not None
assert spec.loader is not None
reminder_cadence_audit = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = reminder_cadence_audit
spec.loader.exec_module(reminder_cadence_audit)


def test_parse_tasks_extracts_metadata_and_sections(tmp_path):
    note = tmp_path / "reminders.md"
    note.write_text(
        """
# Household

## Cleaning
- Fridge cleaning — cadence: monthly; last_done: 2026-05-01; owner: Joe
- Aircon servicing | cadence: quarterly | next: 2026-07-15 | status: waiting for vendor
""".strip()
        + "\n",
        encoding="utf-8",
    )

    tasks = reminder_cadence_audit.parse_tasks(note)

    assert [task.title for task in tasks] == ["Fridge cleaning", "Aircon servicing"]
    assert tasks[0].section == "Cleaning"
    assert tasks[0].cadence == "monthly"
    assert tasks[0].last_done == "2026-05-01"
    assert tasks[0].owner == "Joe"
    assert tasks[1].next_due == "2026-07-15"
    assert tasks[1].status == "waiting for vendor"


def test_parse_tasks_skips_guidance_sections(tmp_path):
    note = tmp_path / "reminders.md"
    note.write_text(
        """
# Recurring Tasks

## Household
- Real task — cadence: monthly; last: 2026-05-01

## Output template
- Template task — cadence: weekly; last: 2026-06-01

## Safety notes
- Never send messages automatically

## Input contract
- This instruction should not become a task
""".strip()
        + "\n",
        encoding="utf-8",
    )

    tasks = reminder_cadence_audit.parse_tasks(note)

    assert [task.title for task in tasks] == ["Real task"]


def test_cadence_arithmetic_clamps_month_end_and_recognizes_phrases():
    assert reminder_cadence_audit.compute_due_date("2026-01-31", "monthly") == date(2026, 2, 28)
    assert reminder_cadence_audit.compute_due_date("2024-02-29", "yearly") == date(2025, 2, 28)
    assert reminder_cadence_audit.compute_due_date("2026-01-15", "quarterly") == date(2026, 4, 15)
    assert reminder_cadence_audit.compute_due_date("2026-06-01", "2 weeks") == date(2026, 6, 15)


def test_audit_buckets_due_upcoming_blocked_and_missing(tmp_path):
    note = tmp_path / "reminders.md"
    note.write_text(
        """
# Tasks
- Overdue fridge — cadence: monthly; last: 2026-05-01
- Due today — next: 2026-06-16
- Upcoming passport check — cadence: yearly; last: 2026-01-01
- Paused task — cadence: weekly; last: 2026-05-01; status: paused
- Missing metadata
""".strip()
        + "\n",
        encoding="utf-8",
    )

    audit = reminder_cadence_audit.audit_tasks(reminder_cadence_audit.parse_tasks(note), today=date(2026, 6, 16), upcoming_days=30)
    brief = reminder_cadence_audit.build_markdown_brief(audit)

    assert [item.task.title for item in audit.overdue] == ["Overdue fridge"]
    assert [item.task.title for item in audit.due_today] == ["Due today"]
    assert [item.task.title for item in audit.upcoming] == []
    assert [task.title for task in audit.blocked] == ["Paused task"]
    assert [task.title for task in audit.missing_metadata] == ["Missing metadata"]
    assert "## Due / overdue" in brief
    assert "Overdue fridge" in brief
    assert "Missing metadata" in brief


def test_cli_outputs_json(tmp_path):
    note = tmp_path / "reminders.md"
    note.write_text("- Fridge — cadence: monthly; last: 2026-05-01\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), str(note), "--today", "2026-06-16", "--format", "json"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )

    payload = json.loads(result.stdout)
    assert payload["count"] == 1
    assert payload["overdue"][0]["title"] == "Fridge"
    assert payload["overdue"][0]["due_date"] == "2026-06-01"


def test_cli_outputs_markdown(tmp_path):
    note = tmp_path / "reminders.md"
    note.write_text("- Aircon — cadence: quarterly; last: 2026-04-01\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), str(note), "--today", "2026-06-16", "--upcoming-days", "30"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )

    assert "# Reminder Cadence Audit" in result.stdout
    assert "Aircon" in result.stdout
    assert "2026-07-01" in result.stdout
