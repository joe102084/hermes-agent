#!/usr/bin/env python3
"""Build an offline research scaffold from an investor social watchlist.

The script is deliberately read-only. It parses local Markdown and emits a
manual brief or JSON payload; it never logs in, scrapes, sends messages, or
interacts with social accounts.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


ACCOUNT_RE = re.compile(
    r"^-\s+(?P<handle>[A-Za-z0-9_.-]+)\s*(?:—|–|-|:)\s*(?P<url>https?://\S+)\s*$"
)
SECTION_RE = re.compile(r"^##\s+(?P<title>.+?)\s*$")
ACCOUNT_SECTION_RE = re.compile(r"(?P<platform>.+?)\s+accounts?$", re.IGNORECASE)


@dataclass(frozen=True)
class Account:
    platform: str
    handle: str
    url: str


def _platform_from_heading(heading: str) -> str | None:
    match = ACCOUNT_SECTION_RE.fullmatch(heading.strip())
    if not match:
        return None
    return match.group("platform").strip().title()


def parse_watchlist(path: Path | str) -> list[Account]:
    """Parse account bullets from platform account sections in a Markdown file."""
    watchlist_path = Path(path).expanduser()
    current_platform: str | None = None
    accounts: list[Account] = []

    for raw_line in watchlist_path.read_text(encoding="utf-8").splitlines():
        section = SECTION_RE.match(raw_line)
        if section:
            current_platform = _platform_from_heading(section.group("title"))
            continue

        if not current_platform:
            continue

        match = ACCOUNT_RE.match(raw_line)
        if not match:
            continue

        accounts.append(
            Account(
                platform=current_platform,
                handle=match.group("handle").strip(),
                url=match.group("url").strip().rstrip(")"),
            )
        )

    return accounts


def queries_for_account(account: Account) -> list[str]:
    """Return manual search queries for one account."""
    handle = account.handle
    url = account.url
    platform = account.platform
    return [
        f"{handle} recent notable posts {platform}",
        f"site:{url} {handle} investing thesis OR market view",
        f"{handle} fintech OR neobank OR payments OR stablecoin",
        f"{handle} side project ideas OR startup ideas OR AI tools",
    ]


def _dedupe_preserving_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def build_research_queue(accounts: Iterable[Account]) -> list[str]:
    """Build a de-duplicated queue of manual research queries."""
    return _dedupe_preserving_order(
        query for account in accounts for query in queries_for_account(account)
    )


def build_json_payload(source: Path | str, accounts: list[Account]) -> dict:
    """Build the stable JSON payload for downstream read-only workflows."""
    return {
        "source": str(Path(source).expanduser()),
        "accounts": [
            {**asdict(account), "queries": queries_for_account(account)}
            for account in accounts
        ],
        "research_queue": build_research_queue(accounts),
    }


def _accounts_by_platform(accounts: Iterable[Account]) -> dict[str, list[Account]]:
    grouped: dict[str, list[Account]] = {}
    for account in accounts:
        grouped.setdefault(account.platform, []).append(account)
    return grouped


def render_markdown(source: Path | str, accounts: list[Account]) -> str:
    """Render a compact Markdown research brief scaffold."""
    source_path = Path(source).expanduser()
    lines = [
        "# Investor Watchlist Research Brief",
        "",
        f"Source: `{source_path}`",
        "",
        "> Safety: Read-only scaffold. Do not like, reply, repost, follow, DM, "
        "or otherwise interact with real people unless Joe explicitly authorizes it.",
        "",
    ]

    if not accounts:
        lines.extend(
            [
                "No accounts found.",
                "",
                "Expected account bullets like `- handle — https://example.com/@handle` "
                "under headings like `## Threads accounts`.",
            ]
        )
        return "\n".join(lines).rstrip() + "\n"

    for platform, platform_accounts in _accounts_by_platform(accounts).items():
        lines.extend([f"## {platform}", ""])
        for account in platform_accounts:
            lines.extend(
                [
                    f"### @{account.handle}",
                    f"- URL: {account.url}",
                    "- Manual query suggestions:",
                ]
            )
            lines.extend(f"  - `{query}`" for query in queries_for_account(account))
            lines.append("")

    lines.extend(["### Next research queue", ""])
    for index, query in enumerate(build_research_queue(accounts), start=1):
        lines.append(f"{index}. `{query}`")

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build an offline investor-watchlist research brief scaffold."
    )
    parser.add_argument("watchlist", help="Markdown investor watchlist path")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = parser.parse_args(argv)

    source = Path(args.watchlist).expanduser()
    accounts = parse_watchlist(source)
    if args.json:
        print(json.dumps(build_json_payload(source, accounts), ensure_ascii=False, indent=2))
    else:
        print(render_markdown(source, accounts), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
