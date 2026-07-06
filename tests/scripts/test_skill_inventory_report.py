from __future__ import annotations

import json
from pathlib import Path

from scripts.skill_inventory_report import build_report, format_markdown, main


def write_skill(root: Path, rel: str, body: str) -> Path:
    skill_dir = root / rel
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(body, encoding="utf-8")
    return skill_dir


def test_build_report_detects_categories_duplicates_metadata_and_stale(tmp_path: Path) -> None:
    user_root = tmp_path / "user-skills"
    bundled_root = tmp_path / "bundled-skills"
    write_skill(
        user_root,
        "product/alpha",
        """---
name: alpha
description: Alpha skill
created_by: agent
---

# Alpha
""",
    )
    write_skill(
        bundled_root,
        "ops/alpha-copy",
        """---
name: alpha
description: Bundled duplicate
---

# Alpha copy
""",
    )
    write_skill(
        user_root,
        "broken/missing-name",
        """---
description: Missing name
---

# Broken
""",
    )
    (user_root / ".usage.json").write_text(
        json.dumps(
            {
                "skills": {
                    "alpha": {
                        "state": "stale",
                        "last_activity_at": "2026-01-01T00:00:00Z",
                        "use_count": 3,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    report = build_report([user_root, bundled_root], now="2026-07-06T00:00:00Z")

    assert report["total_skills"] == 3
    assert report["categories"] == {"broken": 1, "ops": 1, "product": 1}
    assert report["duplicates"] == {
        "alpha": [
            f"{user_root.resolve()}/product/alpha",
            f"{bundled_root.resolve()}/ops/alpha-copy",
        ]
    }
    assert report["metadata_issues"] == [
        {"path": "broken/missing-name", "issues": ["missing name"]}
    ]
    assert report["stale_candidates"] == [
        {
            "name": "alpha",
            "path": "product/alpha",
            "state": "stale",
            "last_activity_at": "2026-01-01T00:00:00Z",
            "use_count": 3,
            "age_days": 186,
        }
    ]


def test_format_markdown_reports_silent_when_no_attention_items(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    write_skill(
        root,
        "utility/clean",
        """---
name: clean
description: Clean skill
---

# Clean
""",
    )

    report = build_report([root], now="2026-07-06T00:00:00Z")
    markdown = format_markdown(report)

    assert "Total skills: 1" in markdown
    assert "No duplicate skill names found." in markdown
    assert "No stale candidates found." in markdown
    assert "utility: 1" in markdown


def test_main_json_output_uses_explicit_roots(tmp_path: Path, capsys) -> None:
    root = tmp_path / "skills"
    write_skill(
        root,
        "ai/example",
        """---
name: example
description: Example skill
---

# Example
""",
    )

    exit_code = main(["--root", str(root), "--format", "json", "--now", "2026-07-06T00:00:00Z"])

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_skills"] == 1
    assert payload["categories"] == {"ai": 1}
