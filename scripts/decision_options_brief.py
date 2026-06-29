#!/usr/bin/env python3
"""Render an options-first decision brief from structured JSON.

The script is intentionally read-only and dependency-free. It is designed for
small recurring decisions where Joe wants clear trade-offs, evidence, risks, and
one measurable next step rather than a loose brainstorm.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TEMPLATE_JSON = json.dumps(
    {
        "decision": "Which side project should Joe prototype next?",
        "criteria": [
            {"name": "speed", "weight": 2},
            {"name": "leverage", "weight": 3},
            {"name": "maintenance", "weight": 1},
        ],
        "options": [
            {
                "name": "Example option",
                "scores": {"speed": 5, "leverage": 4, "maintenance": 3},
                "evidence": ["Concrete fact or observation supporting this option."],
                "risks": ["Failure mode, hidden cost, or uncertainty."],
                "next_step": "Small measurable action to validate or reject it.",
            }
        ],
    },
    indent=2,
)


@dataclass(frozen=True)
class Criterion:
    name: str
    weight: float = 1.0


@dataclass(frozen=True)
class Option:
    name: str
    scores: dict[str, float]
    evidence: list[str]
    risks: list[str]
    next_step: str


@dataclass(frozen=True)
class Decision:
    decision: str
    criteria: list[Criterion]
    options: list[Option]


@dataclass(frozen=True)
class RankedOption:
    option: Option
    weighted_score: float
    max_score: float
    percentage: float
    missing_criteria: list[str]


def _as_non_empty_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _as_text_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of strings")
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise ValueError(f"{field}[{index}] must be a string")
        if item.strip():
            items.append(item.strip())
    return items


def _as_score(value: Any, field: str) -> float:
    if not isinstance(value, int | float):
        raise ValueError(f"{field} must be a number from 1 to 5")
    score = float(value)
    if score < 1 or score > 5:
        raise ValueError(f"{field} must be a number from 1 to 5")
    return score


def _format_number(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return f"{value:.1f}".rstrip("0").rstrip(".")


def parse_decision(payload: dict[str, Any]) -> Decision:
    """Validate raw JSON and return a typed decision model."""
    if not isinstance(payload, dict):
        raise ValueError("decision input must be a JSON object")

    decision_text = _as_non_empty_text(payload.get("decision"), "decision")

    raw_criteria = payload.get("criteria")
    if not isinstance(raw_criteria, list) or not raw_criteria:
        raise ValueError("criteria must contain at least one criterion")

    criteria: list[Criterion] = []
    seen_criteria: set[str] = set()
    for index, raw in enumerate(raw_criteria):
        if isinstance(raw, str):
            name = _as_non_empty_text(raw, f"criteria[{index}]")
            weight = 1.0
        elif isinstance(raw, dict):
            name = _as_non_empty_text(raw.get("name"), f"criteria[{index}].name")
            weight_raw = raw.get("weight", 1)
            if not isinstance(weight_raw, int | float) or float(weight_raw) <= 0:
                raise ValueError(f"criteria[{index}].weight must be a positive number")
            weight = float(weight_raw)
        else:
            raise ValueError(f"criteria[{index}] must be a string or object")
        key = name.lower()
        if key in seen_criteria:
            raise ValueError(f"duplicate criterion: {name}")
        seen_criteria.add(key)
        criteria.append(Criterion(name=name, weight=weight))

    raw_options = payload.get("options")
    if not isinstance(raw_options, list) or not raw_options:
        raise ValueError("options must contain at least one option")

    criterion_names = {criterion.name for criterion in criteria}
    options: list[Option] = []
    for index, raw in enumerate(raw_options):
        if not isinstance(raw, dict):
            raise ValueError(f"options[{index}] must be an object")
        name = _as_non_empty_text(raw.get("name"), f"options[{index}].name")
        raw_scores = raw.get("scores") or {}
        if not isinstance(raw_scores, dict):
            raise ValueError(f"options[{index}].scores must be an object")
        scores: dict[str, float] = {}
        for criterion_name, value in raw_scores.items():
            if criterion_name not in criterion_names:
                raise ValueError(f"options[{index}].scores contains unknown criterion: {criterion_name}")
            scores[criterion_name] = _as_score(value, f"options[{index}].scores.{criterion_name}")
        options.append(
            Option(
                name=name,
                scores=scores,
                evidence=_as_text_list(raw.get("evidence"), f"options[{index}].evidence"),
                risks=_as_text_list(raw.get("risks"), f"options[{index}].risks"),
                next_step=_as_non_empty_text(raw.get("next_step", "Define the next validation step."), f"options[{index}].next_step"),
            )
        )

    return Decision(decision=decision_text, criteria=criteria, options=options)


def rank_options(decision: Decision) -> list[RankedOption]:
    """Rank options by weighted score, treating missing criteria as zero."""
    max_score = sum(criterion.weight * 5 for criterion in decision.criteria)
    ranked: list[RankedOption] = []
    for option in decision.options:
        weighted_score = 0.0
        missing: list[str] = []
        for criterion in decision.criteria:
            score = option.scores.get(criterion.name)
            if score is None:
                missing.append(criterion.name)
                continue
            weighted_score += score * criterion.weight
        percentage = round((weighted_score / max_score) * 100, 1) if max_score else 0.0
        ranked.append(
            RankedOption(
                option=option,
                weighted_score=weighted_score,
                max_score=max_score,
                percentage=percentage,
                missing_criteria=missing,
            )
        )
    return sorted(ranked, key=lambda item: (-item.weighted_score, item.option.name.lower()))


def format_report(decision: Decision) -> str:
    """Render a deterministic Markdown decision brief."""
    ranked = rank_options(decision)
    winner = ranked[0]
    lines = [
        f"TL;DR: Pick **{winner.option.name}** ({_format_number(winner.weighted_score)}/{_format_number(winner.max_score)}, {winner.percentage:.1f}%).",
        "",
        f"## Decision: {decision.decision}",
        "",
        "## Criteria",
    ]
    for criterion in decision.criteria:
        lines.append(f"- {criterion.name}: weight {_format_number(criterion.weight)}")

    lines.extend(["", "## Ranked options"])
    for index, item in enumerate(ranked, start=1):
        option = item.option
        lines.append(
            f"{index}. **{option.name}** - {_format_number(item.weighted_score)}/{_format_number(item.max_score)} ({item.percentage:.1f}%)"
        )
        if item.missing_criteria:
            lines.append(f"   - gaps: missing scores for {', '.join(item.missing_criteria)}")
        score_parts = [f"{criterion.name}={_format_number(option.scores[criterion.name])}" for criterion in decision.criteria if criterion.name in option.scores]
        lines.append(f"   - scores: {', '.join(score_parts) if score_parts else 'none provided'}")
        lines.append(f"   - evidence: {'; '.join(option.evidence) if option.evidence else 'not provided'}")
        lines.append(f"   - risks: {'; '.join(option.risks) if option.risks else 'not provided'}")
        lines.append(f"   - next step: {option.next_step}")
    return "\n".join(lines)


def load_payload(path_arg: str) -> dict[str, Any]:
    if path_arg == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path_arg).read_text(encoding="utf-8")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("decision input must be a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="-", help="Decision JSON path, or '-' for stdin (default)")
    parser.add_argument("--template", action="store_true", help="Print a starter JSON template and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.template:
        print(TEMPLATE_JSON)
        return 0
    try:
        decision = parse_decision(load_payload(args.path))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(format_report(decision))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
