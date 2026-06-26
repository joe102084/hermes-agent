from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "worktree_hygiene_brief.py"


def load_module():
    spec = importlib.util.spec_from_file_location("worktree_hygiene_brief", MODULE_PATH)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_parse_worktree_porcelain_keeps_prunable_and_branch_metadata():
    module = load_module()
    raw = """
worktree /repo/main
HEAD abc123
branch refs/heads/main

worktree /tmp/missing
HEAD def456
branch refs/heads/joe/nightly-old
prunable gitdir file points to non-existent location
""".strip()

    worktrees = module.parse_worktree_porcelain(raw)

    assert [w.path for w in worktrees] == ["/repo/main", "/tmp/missing"]
    assert worktrees[0].branch == "main"
    assert worktrees[0].is_mainline is True
    assert worktrees[1].branch == "joe/nightly-old"
    assert worktrees[1].prunable_reason == "gitdir file points to non-existent location"


def test_classify_worktrees_prioritizes_prunable_dirty_and_missing_pr():
    module = load_module()
    now = dt.datetime(2026, 6, 27, tzinfo=dt.timezone.utc)
    worktrees = [
        module.Worktree(path="/repo/main", head="a", branch="main"),
        module.Worktree(path="/repo/dirty", head="b", branch="joe/dirty"),
        module.Worktree(path="/repo/clean-no-pr", head="c", branch="joe/no-pr"),
        module.Worktree(path="/repo/clean-pr", head="d", branch="joe/with-pr"),
        module.Worktree(path="/tmp/gone", head="e", branch="joe/gone", prunable_reason="missing"),
    ]
    status_by_path = {
        "/repo/main": "## main...origin/main\n",
        "/repo/dirty": "## joe/dirty...joe/joe/dirty\n M scripts/foo.py\n?? scratch.txt\n",
        "/repo/clean-no-pr": "## joe/no-pr...joe/joe/no-pr\n",
        "/repo/clean-pr": "## joe/with-pr...joe/joe/with-pr\n",
    }
    prs = [
        {
            "number": 42,
            "title": "Nightly helper",
            "url": "https://github.test/pr/42",
            "headRefName": "joe/with-pr",
            "isDraft": False,
            "updatedAt": "2026-06-26T00:00:00Z",
        }
    ]

    items = module.classify_worktrees(worktrees, status_by_path=status_by_path, raw_prs=prs, now=now)

    by_branch = {item.worktree.branch: item for item in items}
    assert by_branch["joe/gone"].priority == "Needs attention"
    assert "Prunable" in by_branch["joe/gone"].reasons
    assert "Dirty: 1 modified, 1 untracked" in by_branch["joe/dirty"].reasons
    assert "No open PR found" in by_branch["joe/no-pr"].reasons
    assert by_branch["joe/with-pr"].priority == "Clean / low-touch"
    assert by_branch["main"].priority == "Info"


def test_render_markdown_includes_safe_commands_not_cleanup_actions():
    module = load_module()
    now = dt.datetime(2026, 6, 27, tzinfo=dt.timezone.utc)
    items = module.classify_worktrees(
        [module.Worktree(path="/repo/dirty", head="b", branch="joe/dirty")],
        status_by_path={"/repo/dirty": "## joe/dirty\n M scripts/foo.py\n"},
        raw_prs=[],
        now=now,
    )

    rendered = module.render_markdown(items, now=now)

    assert "# Worktree hygiene brief" in rendered
    assert "Needs attention: 1" in rendered
    assert "git -C /repo/dirty status --short --branch" in rendered
    assert "git worktree remove" not in rendered
    assert "gh pr close" not in rendered
