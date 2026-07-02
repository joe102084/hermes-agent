from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "life_maintenance_brief.py"


def load_module():
    spec = importlib.util.spec_from_file_location("life_maintenance_brief", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_parse_records_ignores_guidance_and_malformed_lines():
    mod = load_module()
    text = """
# Household ops

- Use this file to track maintenance.
- [ ] Fridge cleaning | every 30d | last: 2026-06-01 | lead: 7 | notes: clear expired food
- [ ] Missing cadence | last: 2026-06-01
- [x] Done line | every 1 month | last: 2026-06-01
- [ ] Aircon filters | every 3 months | last: 2026-04-15
"""

    records = mod.parse_tasks(text)

    assert [record.name for record in records] == ["Fridge cleaning", "Aircon filters"]
    assert records[0].cadence_amount == 30
    assert records[0].cadence_unit == "day"
    assert records[0].lead_days == 7
    assert records[0].notes == "clear expired food"
    assert records[1].cadence_amount == 3
    assert records[1].cadence_unit == "month"


def test_calendar_aware_month_and_year_recurrence_clamps_to_last_day():
    mod = load_module()

    monthly = mod.MaintenanceTask("Monthly", 1, "month", mod.date(2026, 1, 31), 7, "")
    yearly = mod.MaintenanceTask("Yearly", 1, "year", mod.date(2024, 2, 29), 7, "")

    assert monthly.next_due == mod.date(2026, 2, 28)
    assert yearly.next_due == mod.date(2025, 2, 28)


def test_classify_tasks_groups_overdue_due_today_and_upcoming():
    mod = load_module()
    tasks = [
        mod.MaintenanceTask("Overdue", 30, "day", mod.date(2026, 6, 1), 7, ""),
        mod.MaintenanceTask("Due", 30, "day", mod.date(2026, 6, 3), 7, ""),
        mod.MaintenanceTask("Upcoming", 30, "day", mod.date(2026, 6, 8), 7, ""),
        mod.MaintenanceTask("Later", 30, "day", mod.date(2026, 6, 20), 7, ""),
    ]

    grouped = mod.classify_tasks(tasks, today=mod.date(2026, 7, 3))

    assert [item.task.name for item in grouped["overdue"]] == ["Overdue"]
    assert [item.task.name for item in grouped["due_today"]] == ["Due"]
    assert [item.task.name for item in grouped["upcoming"]] == ["Upcoming"]


def test_render_markdown_outputs_tldr_and_actionable_groups():
    mod = load_module()
    tasks = [
        mod.MaintenanceTask("Fridge cleaning", 30, "day", mod.date(2026, 6, 1), 7, "clear expired food"),
        mod.MaintenanceTask("Aircon filters", 3, "month", mod.date(2026, 4, 3), 14, ""),
    ]
    grouped = mod.classify_tasks(tasks, today=mod.date(2026, 7, 3))

    output = mod.render_markdown(grouped, today=mod.date(2026, 7, 3))

    assert output.startswith("TL;DR: 1 overdue, 1 due today, 0 upcoming.")
    assert "## Overdue" in output
    assert "Fridge cleaning" in output
    assert "2026-07-01" in output
    assert "clear expired food" in output
    assert "## Due today" in output
    assert "Aircon filters" in output


def test_cli_json_output(tmp_path, capsys):
    mod = load_module()
    source = tmp_path / "maintenance.md"
    source.write_text(
        "- [ ] Fridge cleaning | every 30d | last: 2026-06-01 | lead: 7\n",
        encoding="utf-8",
    )

    exit_code = mod.main([str(source), "--today", "2026-07-03", "--json"])

    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["today"] == "2026-07-03"
    assert payload["counts"] == {"overdue": 1, "due_today": 0, "upcoming": 0}
    assert payload["overdue"][0]["name"] == "Fridge cleaning"


def test_cli_prints_silent_when_nothing_actionable(tmp_path, capsys):
    mod = load_module()
    source = tmp_path / "maintenance.md"
    source.write_text(
        "- [ ] Aircon filters | every 3 months | last: 2026-06-20 | lead: 7\n",
        encoding="utf-8",
    )

    exit_code = mod.main([str(source), "--today", "2026-07-03"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out.strip() == "[SILENT]"
