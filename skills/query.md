# Skill: Query

Answer a question against the compiled wiki. Three depth levels. Always cite.

## Invocation
> "Using the wiki, answer: <question>."

## Depth selection (pick one)
- **quick**  — index-only lookup; answer from titles + one-liners. Used for navigation questions ("do we have a page on X?").
- **standard** — default. Read the index, identify 3–7 candidate pages, read them, synthesize. Most questions land here.
- **deep** — standard + traverse the graph 1–2 hops for context + fall back to `raw/` when the wiki is thin. Used for cross-cutting questions.

## Workflow

### 1. Scope deterministically
- For <100 wiki pages: read `wiki/index.md`.
- For 100–500: read the relevant chunk in `wiki/index/<type>.md`.
- For 500+: call `./tools/search.sh "<terms>"` (or `qmd`) and use the ranked hits as your candidate set.
- Never ask the LLM to pick relevant pages from a long list — that's lossy. Filter first, reason second.

### 2. Expand via the graph (optional, for deep queries)
Use `./tools/graph.py neighbors "<Page>"` to pull in:
- `cites_source` — what the page is grounded in
- `depends_on`, `part_of` — structural context
- `contradicts` — competing claims
- `supersedes` — what this page replaces

### 3. Synthesize with citations
For every non-trivial claim in the answer, cite at both layers:
- `[[Wiki Page Name]]` — where the claim lives
- `[[sources/<slug>]]` — the raw source backing it

Example:
> Transformers replaced recurrence with self-attention [[Transformer Architecture]], a shift introduced in 2017 [[sources/attention-is-all-you-need]].

If a claim can't be traced to a source, say so explicitly: "The wiki states X but does not cite a source — treat as low confidence."

### 4. Confidence reporting
Before answering, scan the confidence of pages you're drawing from. If any `confidence < 0.5` or `status: contested`, surface that in the answer:
> "Note: [[Page Y]] is contested (`[[sources/a]] ↔ [[sources/b]]`); the claim could go either way."

### 5. Save if valuable
If the answer is non-trivial and reusable:
- Ask the human: "Save this as a query page?"
- If yes, write `wiki/queries/YYYY-MM-DD-<kebab-slug>.md` with `type: query` frontmatter + the question + the answer + all citations.
- Append to `log.md`: `## [YYYY-MM-DD] query | <question>` with a one-line summary.

### 6. Flag gaps
If the wiki couldn't answer — say so explicitly. Recommend: (a) sources to ingest, (b) web searches to run, (c) pages worth creating.

## Minimum bar
- Every substantive claim has a `[[wikilink]]` citation AND a `[[sources/<slug>]]` citation, OR the answer explicitly flags the claim as uncited.
- If you read `raw/` instead of the wiki, say so — that's a gap to fix.

## Anti-patterns
- Answering without citations "because it's obvious". Cite anyway.
- Scanning many pages in-context when `tools/search.sh` would pre-filter.
- Silently resolving contradictions between pages — surface them.
- Saving every query answer. Only save when reusable.
