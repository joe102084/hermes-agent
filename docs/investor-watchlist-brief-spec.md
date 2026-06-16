# Investor Watchlist Brief Spec

## Goal

Provide an offline helper that converts Joe's hand-maintained investor social watchlist into a compact research brief scaffold. The helper must not log in, scrape private platforms, send messages, follow accounts, or mutate any live system. It only reads Markdown and prints Markdown or JSON that Joe can use for manual review or feed into a later read-only research job.

## Input contract

- Markdown file with platform sections, e.g. `## Threads accounts`.
- Watchlist account bullets use either:
  - `- handle — https://example.com/@handle`
  - `- handle - https://example.com/@handle`
  - `- handle: https://example.com/@handle`
- Guidance, safety notes, and nested bullets must not be parsed as accounts.

## Output contract

Default Markdown output includes:

1. A title and source path.
2. A safety banner that the brief is read-only and no interaction is authorized.
3. One section per platform with account cards.
4. Per-account manual query suggestions for:
   - recent notable posts
   - investment thesis signal
   - fintech / neobank / payments relevance
   - side-project ideas
5. A de-duplicated "next research queue" of web-search style queries.

Optional `--json` emits a stable schema:

```json
{
  "source": "...",
  "accounts": [{"platform": "Threads", "handle": "...", "url": "...", "queries": ["..."]}],
  "research_queue": ["..."]
}
```

## Scoring / selection logic

This helper does not score claims or fetch posts. It only prioritizes query generation from local handles and URLs. Evidence labels belong to the future research phase, not this scaffold.

## Verification plan

- Unit tests cover valid account bullets, ignored guidance/safety bullets, Markdown rendering, JSON schema shape, and CLI smoke behavior.
- Smoke check against `/Users/hyc/.hermes/memories/INVESTOR_SOCIAL_WATCHLIST.md` when available, read-only.
