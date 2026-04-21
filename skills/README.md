# Skills

Reusable workflows the agent can load independently. Each skill file is self-contained — one playbook for one operation.

- [ingest.md](ingest.md) — three-pass ingest (extract → source page → concept merge) with confidence formula and supersession rules
- [query.md](query.md) — three-depth query workflow with citation contract and save-if-valuable heuristic
- [lint.md](lint.md) — two-layer lint (fast deterministic + semantic layer-2)

Skills are deliberately short and opinionated. They override the defaults in `CLAUDE.md` for their specific operation. If a skill and `CLAUDE.md` disagree, the skill wins for that operation — but flag the divergence so the human can reconcile.

## Adding a new skill
1. Write `skills/<name>.md` with: Invocation, Preconditions, Workflow (numbered steps), Minimum bar, Anti-patterns.
2. Link it in this README.
3. Optionally reference it from `CLAUDE.md` as the canonical playbook for that operation.
