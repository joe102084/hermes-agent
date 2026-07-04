import importlib.util
import json
import sys
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "reminder_cadence_audit.py"
spec = importlib.util.spec_from_file_location("reminder_cadence_audit", SCRIPT_PATH)
assert spec is not None
assert spec.loader is not None
reminder_cadence_audit = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = reminder_cadence_audit
spec.loader.exec_module(reminder_cadence_audit)


def test_extract_candidates_from_bullets_with_explicit_cadence():
    notes = """
- Fridge cleaning: monthly
- Air-conditioner cleaning: every 3 months
- call family sometime
- Joe's daily work happens mainly across Telegram and email
- Portfolio review — quarterly
"""

    candidates = reminder_cadence_audit.extract_candidates(notes)

    assert [(c.title, c.cadence, c.schedule_hint) for c in candidates] == [
        ("Fridge cleaning", "monthly", "every 1 month"),
        ("Air-conditioner cleaning", "every 3 months", "every 3 months"),
        ("Portfolio review", "quarterly", "every 3 months"),
    ]


def test_audit_marks_enabled_and_disabled_jobs():
    notes = """
- Fridge cleaning: monthly
- Air-conditioner cleaning: every 3 months
- Portfolio review: quarterly
"""
    jobs = [
        {"id": "job-enabled", "name": "Monthly fridge cleaning", "prompt": "Nudge Joe to clean the fridge", "enabled": True},
        {"id": "job-disabled", "name": "Portfolio review", "prompt": "Review portfolio", "enabled": False},
    ]

    report = reminder_cadence_audit.build_report(
        reminder_cadence_audit.extract_candidates(notes),
        reminder_cadence_audit.load_jobs_from_text(json.dumps(jobs)),
    )

    assert "✅ Fridge cleaning" in report
    assert "⚠️ Portfolio review" in report
    assert "disabled cron job `job-disabled`" in report
    assert "❌ Air-conditioner cleaning" in report
    assert "hermes cron create 'every 3 months' --name 'Air-conditioner cleaning'" in report


def test_jobs_loader_accepts_mapping_shape_used_by_cron_store():
    raw = {
        "jobs": {
            "abc": {"name": "Aircon cleaning", "prompt": "Clean air-conditioner filters", "enabled": True}
        }
    }

    jobs = reminder_cadence_audit.load_jobs_from_text(json.dumps(raw))

    assert jobs[0].job_id == "abc"
    assert jobs[0].enabled is True
    assert "aircon cleaning" in jobs[0].search_text
