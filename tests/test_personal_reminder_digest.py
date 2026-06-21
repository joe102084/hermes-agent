from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "personal_reminder_digest.py"


def load_module():
    spec = importlib.util.spec_from_file_location("personal_reminder_digest", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_parse_ignores_guidance_and_groups_due_items(tmp_path: Path) -> None:
    mod = load_module()
    note = tmp_path / "reminders.md"
    note.write_text(
        """
# Household reminders

Guidance:
- Keep this list boring and local.
- [ ] Template row | every N days | last: YYYY-MM-DD

## Active
- [ ] Fridge cleaning | every 30d | last: 2026-05-15 | owner: Joe | notes: clear sauces
- [ ] AC filter wash | every 3 months | last: 2026-03-22 | owner: Joe
- [ ] Plants check | every 1w | last: 2026-06-21
- [x] Done archive | every 1d | last: 2026-01-01
- [ ] Missing recurrence | last: 2026-06-01
""".strip(),
        encoding="utf-8",
    )

    reminders = mod.parse_reminders(note.read_text(encoding="utf-8"))
    assert [item.name for item in reminders] == [
        "Fridge cleaning",
        "AC filter wash",
        "Plants check",
    ]

    digest = mod.build_digest(reminders, today=date(2026, 6, 22), horizon_days=14)
    assert [item.name for item in digest.overdue] == ["Fridge cleaning"]
    assert [item.name for item in digest.due_today] == ["AC filter wash"]
    assert [item.name for item in digest.upcoming] == ["Plants check"]
    assert digest.overdue[0].next_due.isoformat() == "2026-06-14"
    assert digest.due_today[0].next_due.isoformat() == "2026-06-22"
    assert digest.upcoming[0].days_until_due == 6


def test_markdown_output_is_concise_and_sorted() -> None:
    mod = load_module()
    reminders = mod.parse_reminders(
        """
- [ ] Later | every 10d | last: 2026-06-20
- [ ] Earlier | every 2d | last: 2026-06-20 | notes: first
- [ ] Overdue | every 1d | last: 2026-06-18 | owner: Joe
""".strip()
    )

    digest = mod.build_digest(reminders, today=date(2026, 6, 22), horizon_days=30)
    rendered = mod.render_markdown(digest)

    assert "# Personal reminder digest — 2026-06-22" in rendered
    assert "## Overdue (1)" in rendered
    assert "- **Overdue** — due 2026-06-19 (3d overdue); every 1d; owner: Joe" in rendered
    assert rendered.index("**Earlier**") < rendered.index("**Later**")
    assert "notes: first" in rendered


def test_json_output_uses_stable_schema() -> None:
    mod = load_module()
    reminders = mod.parse_reminders("- [ ] Fridge | every 30d | last: 2026-05-23")
    digest = mod.build_digest(reminders, today=date(2026, 6, 22), horizon_days=7)

    payload = json.loads(mod.render_json(digest))
    assert payload == {
        "today": "2026-06-22",
        "horizon_days": 7,
        "overdue": [],
        "due_today": [
            {
                "name": "Fridge",
                "cadence": "every 30d",
                "last_done": "2026-05-23",
                "next_due": "2026-06-22",
                "days_until_due": 0,
                "owner": None,
                "notes": None,
                "source_line": 1,
            }
        ],
        "upcoming": [],
    }


def test_cli_returns_zero_and_says_no_due_items(tmp_path: Path, capsys) -> None:
    mod = load_module()
    note = tmp_path / "reminders.md"
    note.write_text("- [ ] Deep clean | every 1y | last: 2026-01-01\n", encoding="utf-8")

    exit_code = mod.main([str(note), "--today", "2026-06-22", "--horizon-days", "30"])

    assert exit_code == 0
    assert "No due or upcoming reminders within 30 days." in capsys.readouterr().out
