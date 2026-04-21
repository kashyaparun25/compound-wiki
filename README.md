# LLM Wiki

A personal, LLM-maintained knowledge base. Drop raw sources into `raw/`; an LLM agent (Claude Code) reads them, incrementally builds the `wiki/` layer, and answers questions against the compiled wiki instead of re-deriving from raw sources every time. Knowledge compounds; cross-references stay current because the LLM does the bookkeeping.

## Three layers

1. `raw/` — **immutable** sources. Articles, PDFs, transcripts, images. You own this. The LLM never modifies it.
2. `wiki/` — LLM-generated, interlinked markdown pages (concepts, entities, source summaries, saved queries, index, log). The LLM owns this.
3. [`CLAUDE.md`](CLAUDE.md) — the schema. Tells the LLM how to ingest, query, lint, cite, resolve contradictions. This is the most important file in the repo.

## How to use it

Open the repo in Claude Code (or any agent that reads `CLAUDE.md` / `AGENTS.md`) alongside Obsidian pointed at this folder. Then:

- **Ingest:** "Read `raw/<file>` and integrate it into the wiki."
- **Query:** "Using the wiki, answer: <question>. Save if useful."
- **Lint:** "Run a wiki health check and write the report."

The LLM follows the workflows in `CLAUDE.md`. You browse the results in Obsidian — follow `[[wikilinks]]`, check the graph view, spot-check citations.

## Layout

```
llm-wiki/
├── CLAUDE.md             # schema — the operating manual for the LLM
├── Makefile              # make lint / make graph / make doctor / ...
├── README.md
├── raw/                  # your sources (immutable, enforced by pre-commit hook)
│   └── assets/
├── wiki/
│   ├── <Concept>.md      # Title Case, one concept per page
│   ├── sources/          # one summary per raw file
│   ├── queries/          # saved Q&A
│   ├── .drafts/          # low-confidence pages awaiting review
│   ├── index.md          # catalog; splits to wiki/index/ once >300 lines
│   ├── log.md            # append-only event log
│   └── .graph.json       # generated: typed-edge knowledge graph
├── tools/
│   ├── search.sh         # grep/ripgrep retrieval
│   ├── graph.py          # knowledge graph extractor + queries
│   └── lint.py           # 12-check deterministic linter
├── skills/               # reusable playbooks (ingest / query / lint)
├── eval/                 # golden-question regression harness
└── .githooks/pre-commit  # raw/ immutability + lint gate
```

## Commands

```bash
make graph        # rebuild wiki/.graph.json
make stats        # edge type histogram
make lint         # 12 deterministic checks; exit 1 on ERRORs
make lint-write   # also write wiki/.lint-<date>.md + append to log
make lint-drafts  # move low-confidence pages into wiki/.drafts/
make search q=Foo # ripgrep/grep over the wiki
make orphans      # pages with zero inbound edges
make broken       # broken wikilinks
make doctor       # graph + stats + lint, one pass
make hook         # install pre-commit hook
make clean        # remove generated files
```

## Knowledge graph

Every wiki page is a node. Edges come from:

- `sources:` frontmatter → `cites_source` edges
- `relations:` frontmatter (`cites`, `contradicts`, `depends_on`, `part_of`, `supersedes`) → typed edges
- `[[wikilinks]]` in body → untyped `link` edges

```bash
./tools/graph.py build                   # writes wiki/.graph.json
./tools/graph.py stats                   # edge histogram + orphan/broken counts
./tools/graph.py neighbors "Page Name"   # outgoing + incoming edges
./tools/graph.py neighbors "Page" --type contradicts
./tools/graph.py paths "A" "B" --max-hops 4
./tools/graph.py orphans
./tools/graph.py broken                  # wikilinks to non-existent pages
```

Lint uses the graph instead of re-scanning files. Scoping is deterministic (graph), reasoning is probabilistic (LLM over the filtered set).

## Linter

`make lint` runs 12 deterministic checks in seconds:

| Check | Catches |
|---|---|
| `schema` | missing required frontmatter fields, bad types/statuses, out-of-range confidence |
| `broken` | `[[wikilinks]]` pointing to non-existent pages |
| `orphans` | pages with zero inbound edges |
| `stubs` | `status: stub` older than 14 days |
| `stale` | published pages not updated in >90 days |
| `low_conf` | published pages with `confidence < 0.5` |
| `decay` | stated confidence exceeds Ebbinghaus-decayed ceiling for the page's age |
| `promotion` | `status: published` with < 2 outgoing links (promotion gate) |
| `index_sync` | pages missing from `wiki/index.md` |
| `contested` | surfaces unresolved `status: contested` pages |
| `hub_stub` | high-inbound pages with skeletal bodies |
| `duplicates` | title/alias collisions across pages |

Layer 2 (semantic) checks — claim-source agreement, undeclared contradictions, TLDR drift — are the agent's responsibility; see [skills/lint.md](skills/lint.md).

## Git workflow

The pre-commit hook (`.githooks/pre-commit`) blocks two things:
1. Modifications to files already in `raw/` (additions are fine — the raw layer is append-only).
2. Any commit where the linter reports `schema` or `broken` errors.

Install: `make hook`  (runs `git config core.hooksPath .githooks`).

Bypass only if you know what you're doing: `git commit --no-verify`.

## Skills

Reusable operation playbooks in [skills/](skills/):
- [ingest.md](skills/ingest.md) — three-pass ingest, confidence formula, supersession rules
- [query.md](skills/query.md) — three-depth query, citation contract, save-if-valuable
- [lint.md](skills/lint.md) — two-layer lint, fix workflow

The agent loads the relevant skill for each operation; CLAUDE.md is the baseline contract skills override.

## Eval

[eval/](eval/) is a golden-question regression harness. Author cases as YAML; re-run after ingests to catch compiled-claim drift. Format spec in [eval/README.md](eval/README.md).

## Scaling

| Wiki size | Retrieval |
|---|---|
| < 100 pages | Read `wiki/index.md` directly. |
| 100–500 pages | Split to `wiki/index/{entities,concepts,sources,queries}.md`. |
| 500+ pages | Use [`qmd`](https://github.com/tobi/qmd) (BM25 + vector + rerank via MCP) or equivalent. |

Scoping should be deterministic (grep, BM25, index). Reasoning should be probabilistic (LLM over a small pre-filtered set).

## Obsidian tips

- Enable the **Graph view** to see the wiki's shape.
- Install **Dataview** — frontmatter fields like `source_count`, `confidence`, `status` become queryable.
- Install **Obsidian Web Clipper** for fast URL → `raw/` captures.
- **Marp** plugin if you want to render query outputs as slides.

## Privacy model — what gets committed

This repo is designed so your personal wiki stays local while the scaffold can be public on GitHub.

**Committed to git (public):**
- `CLAUDE.md`, `README.md`, `Makefile`, `.gitignore`, `.githooks/`
- `tools/` (graph, lint, search), `skills/`, `eval/README.md`
- `wiki/index.md.template` and `wiki/log.md.template` — clean scaffold versions
- `.gitkeep` markers so the directory structure clones intact

**Stays local (gitignored):**
- `raw/*` — your source documents
- `wiki/*.md` — all user-generated pages (the live `index.md` and `log.md` included; they're private because they contain your actual content)
- `wiki/sources/`, `wiki/queries/`, `wiki/.drafts/`
- `wiki/.graph.json`, `wiki/.lint-*.md`
- `eval/cases/`, `eval/runs/`
- `.local/`, `.obsidian/`

**First-time setup on a fresh clone:**
```bash
git clone <your-repo> && cd llm-wiki
make init-content   # copies wiki/*.md.template → real files
make hook           # install the pre-commit guard
```

**Push the scaffold to GitHub (first time):**
```bash
make github-init    # prints the exact commands
make status         # preview: what will commit vs. what stays local
```

## Credits

Built by Kashyap Arun.

The compile-at-ingest pattern this implementation is based on was proposed by Andrej Karpathy in his April 2026 [LLM Wiki gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f).

Community implementations surveyed while designing the schema:

- [kytmanov/obsidian-llm-wiki-local](https://github.com/kytmanov/obsidian-llm-wiki-local)
- [rohitg00 — LLM Wiki v2](https://gist.github.com/rohitg00/2067ab416f7bbe447c1977edaaa681e2)
- [redmizt — Beyond the Wiki](https://gist.github.com/redmizt/968165ae7f1a408b0e60af02d68b90b6)
- [tobi/qmd](https://github.com/tobi/qmd)
- [NicholasSpisak/second-brain](https://github.com/NicholasSpisak/second-brain)
- [kogarashi86/WikiStrata](https://github.com/kogarashi86/WikiStrata)
- [ussumant/llm-wiki-compiler](https://github.com/ussumant/llm-wiki-compiler)
- [Michał Nasternak — LLM Wiki at Scale](https://michalnasternak.medium.com/the-llm-wiki-at-scale-from-personal-research-tool-to-production-rag-247710a1284c)
- [dev.to — When Your AI Wiki Outgrows the Context Window](https://dev.to/zaferdace/when-your-ai-wiki-outgrows-the-context-window-a-practical-guide-to-rag-kc2)

The schema in `CLAUDE.md` is built to be edited. When you and the LLM agree on a new convention, update `CLAUDE.md` first, then apply it.
