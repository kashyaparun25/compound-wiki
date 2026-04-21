# Skill: Lint

Two-layer health check. Deterministic checks run via `tools/lint.py` (fast, no LLM). Semantic checks require the agent to read pages.

## Invocation
> "Run a wiki lint."  →  layer 1 only, default.
> "Run a deep lint."  →  layer 1 + layer 2.

## Layer 1 — deterministic (fast)

Run: `make lint-write`

This invokes `./tools/lint.py --write`, which rebuilds the graph and runs 12 checks:

| Check | What it catches |
|---|---|
| schema | missing required frontmatter fields, bad types/statuses, invalid dates, out-of-range confidence |
| broken | `[[wikilinks]]` pointing to non-existent pages |
| orphans | pages with zero inbound edges |
| stubs | `status: stub` older than 14 days |
| stale | `status: published` with `date_updated` > 90 days |
| low_conf | published pages with `confidence < 0.5` |
| decay | stated confidence materially exceeds Ebbinghaus-decayed ceiling |
| promotion | `status: published` with < 2 outgoing links |
| index_sync | pages missing from `wiki/index.md` (or `wiki/index/`) |
| contested | pages with `status: contested` + edges of type `contradicts` |
| hub_stub | pages with ≥10 inbound edges but body < 500 chars |
| duplicates | pages whose title or alias collides with another page |

Output is written to `wiki/.lint-YYYY-MM-DD.md` and a summary appended to `log.md`.

Exit code 1 on any ERROR finding — good for pre-commit hooks and CI.

## Layer 2 — semantic (LLM-required)

After layer 1 passes, the agent should also inspect:

1. **Claim-source agreement** — spot-check 5–10 random claims per lint; do the cited sources actually support them? Flag unsupported claims.
2. **Cross-source contradictions not yet declared** — read pages with ≥2 sources and check whether the sources disagree on any claim. If so, add `relations.contradicts:` and set `status: contested`.
3. **Missing obvious links** — read a sample of pages; are there concepts mentioned that deserve their own page (or should link to an existing one)?
4. **Summary drift** — for high-traffic pages (many inbound edges), re-read the top cited source and compare to the page's TLDR. If drifted, rewrite the TLDR.
5. **Open questions age** — pages with `## Open Questions` unchanged for >60 days. Either answer, remove, or convert to a "Backlog" note.

For each finding, append to the lint report under a `## layer-2` section with severity and recommended action.

## Fix workflow
- `ERROR` findings block the commit/ingest. Fix these first.
- `WARN` findings: triage. Most should be fixed within the next ingest cycle.
- `INFO` findings: backlog; skim during next lint.

Use `make lint-drafts` to auto-move below-threshold pages to `wiki/.drafts/`.

## Minimum bar
- `wiki/.lint-<date>.md` exists with a summary and at least one concrete recommendation.
- `log.md` has a `## [date] lint | <counts>` entry.
- If `ERROR` count > 0, lint is "failed" — fix and re-run before declaring done.

## Anti-patterns
- Running layer 2 without layer 1 first — layer 1 is 100x cheaper and usually covers most issues.
- Batch-fixing all warnings at once. Better to fix them as part of the next relevant ingest.
- Silently deleting orphan pages — they might be legitimate leaves (e.g. sources with no outbound links). Justify archival.
