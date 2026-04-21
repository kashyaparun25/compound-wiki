# Eval — regression harness

A golden-question set the agent re-runs after significant ingests to catch compiled-claim drift. This is the "silent corruption" failure mode: wiki pages look consistent to each other but have drifted from their sources.

Standard LLM-eval pattern (25–50 cases, exact-match or LLM-as-judge scoring, run on every ingest). No code yet — just the directory and a format spec. Add cases as the wiki grows.

## Format

`eval/cases/<slug>.yaml`:

```yaml
id: q-transformer-self-attention
question: "What replaced recurrence in the Transformer and why?"
expected_citations:
  - "[[Transformer Architecture]]"
  - "[[sources/attention-is-all-you-need]]"
expected_claims:
  - "self-attention"
  - "parallelization"
  - "long-range dependencies"
forbidden_claims:
  - "LSTM"        # would indicate a confusion
min_confidence: 0.7
notes: |
  Added 2026-04-21. Exercises the core claim from the seed paper;
  if this regresses after an ingest, a compiled-claim drift happened.
```

## Running (manual, for now)

1. For each case in `eval/cases/`, ask the agent the question using the query skill.
2. Score:
   - **citations**: all `expected_citations` present? (deterministic)
   - **claims**: all `expected_claims` present in the answer? any `forbidden_claims`? (substring / LLM-as-judge)
   - **confidence**: does the agent's self-reported confidence meet `min_confidence`?
3. Append the run to `eval/runs/YYYY-MM-DD.md` with per-case pass/fail and failure diagnosis.
4. If a case regresses, inspect the wiki page that changed most recently — usually the culprit.

## When to run
- After any ingest that touches >5 pages.
- Weekly, alongside lint.
- Before merging any bulk rewrite.

## Keep the set small and meaningful
Golden questions earn their place by catching real regressions. A question that's never failed and probably never will is noise; remove it. A question that caught a real drift is load-bearing; keep it even if trivially worded.
