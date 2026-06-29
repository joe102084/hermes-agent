from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "decision_options_brief.py"
sys.path.insert(0, str(ROOT / "scripts"))

import decision_options_brief as brief  # noqa: E402


def sample_payload() -> dict:
    return {
        "decision": "Which side project should Joe prototype next?",
        "criteria": [
            {"name": "speed", "weight": 2},
            {"name": "leverage", "weight": 3},
            {"name": "maintenance", "weight": 1},
        ],
        "options": [
            {
                "name": "PR triage bot",
                "scores": {"speed": 5, "leverage": 4, "maintenance": 4},
                "evidence": ["Reuses GitHub metadata already available."],
                "risks": ["May duplicate existing notification noise."],
                "next_step": "Run it against open PRs for one week.",
            },
            {
                "name": "Portfolio dashboard",
                "scores": {"speed": 2, "leverage": 5, "maintenance": 2},
                "evidence": ["Would support investment review cadence."],
                "risks": ["Needs private broker/data access."],
                "next_step": "Draft data-source requirements first.",
            },
        ],
    }


def test_rank_options_uses_weighted_scores() -> None:
    decision = brief.parse_decision(sample_payload())

    ranked = brief.rank_options(decision)

    assert [item.option.name for item in ranked] == ["PR triage bot", "Portfolio dashboard"]
    assert ranked[0].weighted_score == 26
    assert ranked[0].max_score == 30
    assert ranked[0].percentage == 86.7


def test_format_report_separates_evidence_risks_and_next_step() -> None:
    report = brief.format_report(brief.parse_decision(sample_payload()))

    assert "TL;DR: Pick **PR triage bot**" in report
    assert "## Ranked options" in report
    assert "- evidence: Reuses GitHub metadata already available." in report
    assert "- risks: May duplicate existing notification noise." in report
    assert "- next step: Run it against open PRs for one week." in report


def test_missing_scores_are_reported_as_gaps() -> None:
    payload = sample_payload()
    del payload["options"][1]["scores"]["maintenance"]

    ranked = brief.rank_options(brief.parse_decision(payload))

    portfolio = next(item for item in ranked if item.option.name == "Portfolio dashboard")
    assert portfolio.missing_criteria == ["maintenance"]
    assert "gaps: missing scores for maintenance" in brief.format_report(brief.parse_decision(payload))


def test_template_is_valid_decision_json() -> None:
    template = json.loads(brief.TEMPLATE_JSON)

    decision = brief.parse_decision(template)

    assert decision.decision
    assert decision.criteria
    assert decision.options


def test_cli_reads_stdin_json() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "-"],
        input=json.dumps(sample_payload()),
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "TL;DR: Pick **PR triage bot**" in result.stdout


def test_cli_rejects_empty_options(tmp_path: Path) -> None:
    path = tmp_path / "decision.json"
    path.write_text(json.dumps({"decision": "Empty", "criteria": [{"name": "speed"}], "options": []}), encoding="utf-8")

    result = subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, check=False)

    assert result.returncode == 1
    assert "at least one option" in result.stderr
