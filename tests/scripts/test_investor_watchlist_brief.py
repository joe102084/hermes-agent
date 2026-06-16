import importlib.util
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "investor_watchlist_brief.py"


def load_module():
    spec = importlib.util.spec_from_file_location("investor_watchlist_brief", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SAMPLE = """# Investor Social Watchlist

Purpose: track accounts.

## Threads accounts

- james93.lin — https://www.threads.com/@james93.lin
- aoyamaa._ - https://www.threads.com/@aoyamaa._
- stock_scholar: https://www.threads.com/@stock_scholar

## Intended output format for future monitoring

- New notable posts since last check
- Why it matters for Joe:
  - personal investment thesis
  - Movement BD / fintech / neobank relevance

## Safety / permission notes

- Read-only monitoring only unless Joe explicitly authorizes interaction.
- Do not like, reply, repost, follow, DM, or otherwise interact with real people.
"""


def test_parse_accounts_ignores_guidance_and_nested_bullets(tmp_path):
    mod = load_module()
    path = tmp_path / "watchlist.md"
    path.write_text(SAMPLE, encoding="utf-8")

    accounts = mod.parse_watchlist(path)

    assert [(a.platform, a.handle) for a in accounts] == [
        ("Threads", "james93.lin"),
        ("Threads", "aoyamaa._"),
        ("Threads", "stock_scholar"),
    ]
    assert all("threads.com" in a.url for a in accounts)


def test_build_research_queue_deduplicates_queries():
    mod = load_module()
    account = mod.Account(platform="Threads", handle="james93.lin", url="https://www.threads.com/@james93.lin")

    queue = mod.build_research_queue([account, account])

    assert len(queue) == len(set(queue))
    assert any("james93.lin recent notable posts" in query for query in queue)
    assert any("fintech OR neobank OR payments" in query for query in queue)


def test_render_markdown_includes_safety_banner_and_account_cards(tmp_path):
    mod = load_module()
    path = tmp_path / "watchlist.md"
    path.write_text(SAMPLE, encoding="utf-8")

    brief = mod.render_markdown(path, mod.parse_watchlist(path))

    assert "# Investor Watchlist Research Brief" in brief
    assert "Read-only scaffold" in brief
    assert "Do not like, reply, repost, follow, DM" in brief
    assert "## Threads" in brief
    assert "james93.lin" in brief
    assert "### Next research queue" in brief


def test_json_output_schema(tmp_path):
    mod = load_module()
    path = tmp_path / "watchlist.md"
    path.write_text(SAMPLE, encoding="utf-8")

    payload = mod.build_json_payload(path, mod.parse_watchlist(path))

    assert payload["source"] == str(path)
    assert payload["accounts"][0] == {
        "platform": "Threads",
        "handle": "james93.lin",
        "url": "https://www.threads.com/@james93.lin",
        "queries": mod.queries_for_account(mod.Account("Threads", "james93.lin", "https://www.threads.com/@james93.lin")),
    }
    assert payload["research_queue"]


def test_cli_json_smoke(tmp_path):
    path = tmp_path / "watchlist.md"
    path.write_text(SAMPLE, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path), "--json"],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(result.stdout)
    assert len(payload["accounts"]) == 3
    assert payload["accounts"][1]["handle"] == "aoyamaa._"
