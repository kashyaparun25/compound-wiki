# Skill: Ingest

Three-pass ingest for adding a source in `raw/` to the wiki. Inspired by community practice: atomic claim extraction, smart-merge preserving provenance, touch-tracking in frontmatter.

## Invocation
> "Ingest `raw/<file>` into the wiki."

## Preconditions
- `raw/<file>` exists and is readable.
- You've read [CLAUDE.md](../CLAUDE.md) — schema and page contract are authoritative there.

## Pass 1 — Extract (read-only)
1. Read the raw file end-to-end. Note pagination / section anchors for citations.
2. Emit (to the human, not to disk yet) a structured summary:
   ```
   Entities:  <bullet list>
   Claims:    <numbered list of atomic claims, each ~1 sentence>
   Contradictions with existing wiki: <list or "none">
   Relations: depends_on / cites / contradicts / supersedes edges suggested
   ```
3. Ask the human what to emphasize or skip. Do not write anything to disk until they approve.

## Pass 2 — Write source page
Create `wiki/sources/<slug>.md` with:
- Required frontmatter (`title`, `type: source`, `date_created`, `date_updated`, `status`, `confidence`)
- `raw_path: raw/<file>` and `raw_locator: <section / page refs>`
- TLDR, key claims (paraphrase + raw locator), entities, open questions
- No verbatim quotes >15 words; max one quoted phrase total

## Pass 3 — Merge into concepts & entities
For each entity/concept the source touches:
- **If page exists**: append new claims with `[[sources/<slug>]]` inline. Bump `source_count` and `date_updated`. Re-evaluate `confidence` (see §Confidence below).
- **If contradiction detected**: keep both claims, add `## Contradictions` entry citing both sources, set `status: contested`, add `relations.contradicts: [Other Page]`.
- **If new**: create the page with frontmatter and a short body. Link bidirectionally — add inbound edges to at least two related pages.
- **If supersession**: mark new source `supersedes: [[sources/<old>]]` in its frontmatter, update the concept page's claim, keep a historical note.

## Post-ingest
1. Update `wiki/index.md` — add new pages, revise one-line summaries of changed ones.
2. Append to `wiki/log.md`:
   ```
   ## [YYYY-MM-DD] ingest | <source title>
   - source: raw/<file>
   - added: [[Page A]], [[Page B]]
   - updated: [[C]], [[D]]
   - contradictions: [[X]] ↔ [[Y]]   (if any)
   ```
3. Rebuild graph: `make graph`
4. Run linter with only fast checks: `./tools/lint.py --only schema,broken`. Fix any errors before finishing.
5. Report to the human: which pages you touched, any contradictions, suggested follow-up sources.

## Confidence formula (four-factor)
Compute `confidence ∈ [0,1]` as a blend; round to two decimals:

- `source_count_score` = min(source_count / 3, 1.0) — diminishing returns after 3
- `source_quality_score` — 1.0 peer-reviewed, 0.8 mainstream reporting, 0.6 blog/post, 0.4 forum, 0.2 unverified
- `recency_score` — Ebbinghaus decay per content type (see `tools/lint.py` `HALF_LIVES_DAYS`)
- `crossref_score` = min(inbound_edges / 5, 1.0)

`confidence = 0.4 * source_count_score + 0.3 * source_quality_score + 0.2 * recency_score + 0.1 * crossref_score`

If computed confidence < 0.5, write the page under `wiki/.drafts/` instead of `wiki/`.

## Minimum bar
You're done only when: source page exists, ≥3 concept pages touched, index updated, log appended, graph rebuilt, linter schema+broken pass.

## Common mistakes
- Writing the source page but forgetting to update concept pages (leaves orphans).
- Adding `[[Wikilink]]` to pages that don't exist instead of creating a stub.
- Bumping `source_count` without actually adding the source to `sources:` frontmatter.
- Resolving a contradiction silently — always mark `status: contested` and let the human adjudicate.
