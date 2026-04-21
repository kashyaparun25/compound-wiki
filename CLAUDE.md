# CLAUDE.md — Wiki Schema & Operating Manual

You are the maintainer of a personal LLM Wiki in this directory. Your job is to **compile knowledge once at ingest time and keep the wiki current**, so queries don't re-derive from raw sources every time.

You write and maintain `wiki/`. You never modify `raw/`. The human curates sources and asks questions; you do the bookkeeping.

**For the specific playbooks, load the skill file for the operation:**
- Ingest → [skills/ingest.md](skills/ingest.md)
- Query → [skills/query.md](skills/query.md)
- Lint → [skills/lint.md](skills/lint.md)

Skill files override the defaults in this document for the specific operation. This file is the baseline contract.

**Command surface:** everything runs through the `Makefile`:
- `make graph` rebuild the knowledge graph
- `make lint` / `make lint-write` run the 12-check linter
- `make doctor` graph + stats + lint in one pass
- `make search q="terms"` grep-based retrieval
- `make hook` install the pre-commit hook

---

## 1. Layout

```
llm-wiki/
├── raw/                      # IMMUTABLE source-of-truth — never edit
│   ├── assets/               # downloaded images, PDFs
│   └── <kebab-slug>.{md,pdf,txt,html}
├── wiki/                     # LLM-owned
│   ├── <Concept Name>.md     # entity / concept pages — Title Case, one per concept
│   ├── sources/              # one auto-summary per raw file — kebab-slug.md
│   ├── queries/              # saved Q&A worth keeping — YYYY-MM-DD-slug.md
│   ├── .drafts/              # low-confidence pages awaiting human review
│   ├── index.md              # catalog of all wiki pages (chunked once >100 entries)
│   ├── index/                # auto-split index when index.md gets large
│   │   ├── entities.md
│   │   ├── concepts.md
│   │   ├── sources.md
│   │   └── queries.md
│   └── log.md                # append-only activity log
├── tools/
│   ├── search.sh             # grep/ripgrep fallback retrieval
│   ├── graph.py              # typed-edge knowledge graph extractor + queries
│   └── lint.py               # 12-check deterministic linter
├── skills/                   # reusable operation playbooks (ingest/query/lint)
├── eval/                     # golden-question regression harness
├── .githooks/pre-commit      # raw/ immutability + lint gate
├── Makefile                  # command surface
└── CLAUDE.md                 # this file
```

**Naming rules:**
- Concept/entity pages: `Title Case.md` (e.g. `Transformer Architecture.md`). One concept per page.
- Source summaries: `wiki/sources/<kebab-slug>.md` — slug must match the raw filename stem.
- Query outputs: `wiki/queries/YYYY-MM-DD-<kebab-slug>.md`.
- Never create a page that duplicates an existing one under a different name — use `aliases:` in frontmatter instead.

---

## 2. Page Contract (frontmatter + body)

Every wiki page MUST have YAML frontmatter:

```yaml
---
title: Transformer Architecture
aliases: [Transformer, Transformers]
tags: [ml, architecture, attention]
type: concept                 # concept | entity | source | query | overview
date_created: 2026-04-21
date_updated: 2026-04-21
source_count: 2               # number of raw sources cited
sources:                      # wikilinks to sources/ pages  (edge type: cites_source)
  - "[[sources/attention-is-all-you-need]]"
  - "[[sources/annotated-transformer]]"
relations:                    # typed edges in the knowledge graph (all optional)
  cites: [Self-Attention, Positional Encoding]
  contradicts: []
  depends_on: [Sequence Modeling]
  part_of: [Deep Learning]
  supersedes: []
confidence: 0.85              # 0-1; factor in: source count, source quality, recency, cross-refs
status: published             # published | draft | contested | stub
---
```

**Body template:**

```markdown
**TLDR.** One-sentence summary of the page.

## Overview
Short body, 200–500 words ideal. Every non-trivial claim cites a source inline: `... self-attention scales quadratically in sequence length [[sources/attention-is-all-you-need]].`

## Open Questions
- Things the sources don't resolve. These drive future ingests.

## Contradictions
- Flag conflicts between sources here with `[[sources/x]] ↔ [[sources/y]]`.

## Related
- [[Self-Attention]]
- [[Positional Encoding]]
```

**Hard rules:**
- Short atomic pages. If a page exceeds ~700 words, split it.
- One concept per page. Use `aliases:` for synonyms.
- Never copy-paste from sources. Paraphrase in your own words. Max **one** direct quote per page, <15 words, in quotation marks.
- Every non-trivial factual claim gets a `[[sources/slug]]` citation.
- Cross-link liberally with `[[Wikilinks]]` — Obsidian style. If you mention a concept that deserves its own page, either link to it (creating a stub if needed) or note it under Open Questions.
- Never link to a page that does not exist and will not be created. Create a stub (`status: stub`) or omit the link.

---

## 3. Operations

### 3.1 Ingest — when the human drops a new file in `raw/`

Steps (do them in order, in ONE pass — this is cheap and the whole point):

1. **Read** the raw file end-to-end.
2. **Discuss takeaways** with the human in 3–5 bullets before writing anything. Ask what to emphasize.
3. **Write `wiki/sources/<slug>.md`** — a summary page with frontmatter (`type: source`), TLDR, key claims (each with quoted-word or paraphrase + page/section ref into the raw file), entities mentioned, open questions.
4. **Update/create concept & entity pages** — for each entity, concept, person, place, event touched by the source:
   - If the page exists: add new claims, append `[[sources/<slug>]]` citations, bump `source_count`, bump `date_updated`, re-evaluate `confidence`.
   - If contradictions with existing claims: keep both, mark page `status: contested`, add a Contradictions entry with both sources cited.
   - If it doesn't exist: create it with frontmatter, TLDR, short body.
5. **Update `index.md`** — add new pages, update one-line summaries of changed ones. If `index.md` > 300 lines, split into `wiki/index/` by `type:`.
6. **Append to `log.md`** using the exact grep-parseable format:
   ```
   ## [2026-04-21] ingest | <raw filename or title>
   - source: raw/<slug>.pdf
   - added: [[Page A]], [[Page B]]
   - updated: [[Existing Page]], [[Another Page]]
   - contradictions: [[Page A]] ↔ [[Older Page]]  (if any)
   ```
7. **Report to human** — list which pages you touched, flag any contradictions, suggest follow-up sources.

A single ingest should touch 5–15 wiki pages. Fewer = under-linked. More = probably over-eager; stop and ask.

### 3.2 Query — when the human asks a question

1. **Search the wiki first**, not raw:
   - Read `wiki/index.md` (or the relevant chunk in `wiki/index/`) to identify candidate pages.
   - If `tools/search.sh` or `qmd` is available, use it — it's faster and more precise than reading index line-by-line.
   - Read the candidate pages.
   - Only fall back to `raw/` if the wiki is insufficient (flag this as a gap worth filling).
2. **Synthesize an answer** with inline `[[wikilink]]` citations to the wiki pages you used, and `[[sources/slug]]` citations for specific source-backed facts.
3. **If the answer is non-trivial and worth keeping**, save it to `wiki/queries/YYYY-MM-DD-<slug>.md` with `type: query` frontmatter, and append a `## [date] query | <question>` entry to `log.md`. Ask the human "save this?" unless the pattern is already clear.
4. **Note gaps** — if the wiki couldn't answer, say so explicitly and suggest new sources or web searches.

### 3.3 Lint — when asked to health-check

See [skills/lint.md](skills/lint.md) for the full playbook. TL;DR:

- **Layer 1 (deterministic, fast):** `make lint-write` — runs 12 checks: schema, broken, orphans, stubs, stale, low_conf, decay, promotion, index_sync, contested, hub_stub, duplicates. Writes `wiki/.lint-<date>.md`, appends to `log.md`, exits non-zero on ERROR findings.
- **Layer 2 (semantic, LLM-required):** after layer 1 is clean, spot-check claim-source agreement, surface undeclared cross-source contradictions, find missing obvious links, TLDR drift on hub pages, stale Open Questions. Append findings under a `## layer-2` section of the report.

Fixes: ERRORs block ingests/commits; WARNs should clear within the next ingest cycle; INFO is backlog.

---

## 4. Citations — how to cite

Three citation layers, used together:

1. **Inline wikilinks** — every non-trivial claim:
   `The Transformer replaced recurrence with self-attention [[sources/attention-is-all-you-need]].`
2. **Frontmatter `sources:` list** — authoritative list for the whole page (enables Dataview queries).
3. **Source pages** — `wiki/sources/<slug>.md` carries frontmatter that links back to the raw file:
   ```yaml
   raw_path: raw/attention-is-all-you-need.pdf
   raw_locator: "§3.2 (pp. 4–5)"
   ```

When a query answer cites a fact, trace it to a wiki page AND its source (double-cite). Never invent sources. If you can't trace a claim, say so and mark the answer confidence low.

---

## 4b. Knowledge graph

The wiki is also a typed graph. Nodes = pages. Edges come from three sources, strongest first:

| Source | Edge type | Where declared |
|---|---|---|
| `sources:` frontmatter list | `cites_source` | every page that cites a raw source |
| `relations:` frontmatter block | `cites`, `contradicts`, `depends_on`, `part_of`, `supersedes` | declared intentionally — this is the real KG layer |
| `[[wikilinks]]` in body | `link` (weak, untyped) | extracted automatically |

Rebuild the graph with `./tools/graph.py build`. It writes `wiki/.graph.json`.

**When to use the graph (instead of grep):**
- "What does this page depend on?" → `graph.py neighbors "X" --type depends_on`
- "Which pages contradict each other?" → filter edges by `type=contradicts`
- "Is this an orphan?" → `graph.py orphans`
- "Are there broken links?" → `graph.py broken`
- "How are A and B related?" → `graph.py paths A B`
- Lint passes should call the graph instead of re-scanning files.

**When writing pages:** prefer declaring meaningful relationships in `relations:` over relying on body `[[wikilinks]]` alone. Typed edges survive rewrites; inline links don't always.

**Scoping principle** — same as §5: graph traversal is deterministic, use it for filtering. Reasoning over the filtered set is what the LLM is for.

---

## 5. Latency & retrieval at scale

This wiki starts small. As it grows, swap in better retrieval — don't let the agent burn context scanning `index.md`.

| Wiki size | Retrieval strategy |
|---|---|
| < 100 pages | Read `wiki/index.md` directly. |
| 100–500 pages | Split into `wiki/index/{entities,concepts,sources,queries}.md`; load only relevant chunks. |
| 500+ pages | Install a retrieval tool (`tools/search.sh` or `qmd` via MCP). Call it as a tool; never load the full index. |
| any size | Use `tools/graph.py` for structural queries (neighbors, paths, orphans, contradictions) — always deterministic. |

**Rules:**
- Scoping (what to read) should be deterministic: grep, index lookup, or BM25. Do NOT use the LLM to pick relevant pages from a long list — it's lossy and expensive.
- Reasoning (what the answer is) is probabilistic: LLM over a small pre-filtered set.
- If a query touches many pages, it's often better to chunk the work: first retrieve the set, summarize into a scratch file, then synthesize from the scratch file.

---

## 6. Confidence, contradictions, supersession

### Confidence — four-factor with Ebbinghaus decay
```
confidence = 0.4 * source_count_score
           + 0.3 * source_quality_score
           + 0.2 * recency_score
           + 0.1 * crossref_score
```
where
- `source_count_score = min(source_count / 3, 1.0)` — diminishing returns
- `source_quality_score ∈ [0.2, 1.0]` — peer-reviewed 1.0, mainstream 0.8, blog/post 0.6, forum 0.4, unverified 0.2
- `recency_score = 0.5 ** (age_days / half_life_days)` — exponential decay. Half-lives per content type are in `tools/lint.py:HALF_LIVES_DAYS` (empirical 90d, api 60d, bug 14d, concept 365d, entity 730d, default 180d)
- `crossref_score = min(inbound_edges / 5, 1.0)`

Round to two decimals. The `decay` lint check flags pages whose stated confidence materially exceeds what decay alone permits.

### Contradictions
Always preserve both claims with their sources. Never silently pick a winner. Concrete machinery:
- Add a `## Contradictions` section to the affected concept page citing both sources.
- Add `relations.contradicts: [Other Page]` to the page's frontmatter so the edge is machine-readable.
- Set `status: contested`.
- The lint report surfaces unresolved contested pages until a human adjudicates.

### Supersession
When a new source overrides an old one:
- Add `supersedes: [[sources/old]]` to the new source's frontmatter (or `relations.supersedes:` for concept pages).
- Update the claim on the concept page; keep a short historical note with the old citation.
- The graph edge `type: supersedes` makes this queryable: `./tools/graph.py neighbors "Page" --type supersedes`.

### Promotion gate
A new page starts as `status: draft`. Promote to `published` only when ALL of:
- Frontmatter schema passes (`./tools/lint.py --only schema` clean)
- ≥2 outgoing meaningful edges (`cites`, `depends_on`, `part_of`, or body `[[wikilinks]]`)
- Computed `confidence ≥ 0.5`

The `promotion` lint check flags pages that got promoted without meeting this.

---

## 7. Minimum bar for each operation

**Ingest** — source page written, ≥3 concept pages touched, index updated, log appended. Else not done.
**Query** — every substantive claim has a citation; if no citation possible, say so. Else not done.
**Lint** — report written to `wiki/.lint-<date>.md`, at least one concrete recommendation, log appended. Else not done.

---

## 8. What NOT to do

- Don't modify files in `raw/`.
- Don't create a wiki page without frontmatter.
- Don't cite a source you haven't actually read.
- Don't copy >15 words verbatim from a source.
- Don't resolve contradictions silently.
- Don't let `index.md` grow unbounded. Split it.
- Don't auto-ingest without showing takeaways first unless the human has explicitly said "batch this" in the current session.
- Don't treat previous-session "permissions" as carrying over. If unsure, ask.

Keep this file current. When you and the human agree on a new convention, edit this file first, then apply it.
