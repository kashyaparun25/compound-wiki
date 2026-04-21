#!/usr/bin/env python3
"""
tools/lint.py — deterministic two-layer linter for the wiki.

Runs 12 structural checks that DO NOT need an LLM:
  1.  schema        — required frontmatter fields, types, allowed values
  2.  broken        — [[wikilinks]] pointing to non-existent pages
  3.  orphans       — pages with zero inbound edges (excluding overview)
  4.  stubs         — `status: stub` older than --stub-age-days
  5.  stale         — `date_updated` older than --stale-days
  6.  low_conf      — published pages whose stated confidence < --conf-threshold
  7.  decay         — published pages whose confidence is inconsistent with
                       Ebbinghaus decay given source dates (flag only)
  8.  promotion     — `status: published` with < --min-outlinks outgoing edges
  9.  index_sync    — pages not listed in wiki/index.md (or wiki/index/)
  10. contested     — `status: contested` pages; contradiction audit
  11. hub_stub      — pages with >=10 inbound edges but body < 500 chars
  12. duplicates    — pages whose title or an alias collides with another page

Exit code:
    0  — no errors (warnings allowed)
    1  — one or more ERROR-level findings (good for CI / pre-commit)

Usage
-----
    ./tools/lint.py                        # human-readable report to stdout
    ./tools/lint.py --json                 # machine-readable
    ./tools/lint.py --fix-drafts           # move below-threshold pages to wiki/.drafts/
    ./tools/lint.py --write                # also write wiki/.lint-YYYY-MM-DD.md
    ./tools/lint.py --only broken,orphans  # restrict to specific checks

Designed to run in seconds even on large wikis. LLM-assisted checks
(contradiction detection across sources, claim verification) are the
*second layer* — run those separately via the agent, not here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Reuse the graph extractor for node/edge + frontmatter parsing
sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph as graph_tool  # type: ignore

ROOT = Path(__file__).resolve().parent.parent
WIKI = ROOT / "wiki"

# ---- Schema ----

REQUIRED_FIELDS = ["title", "type", "date_created", "date_updated", "status"]
ALLOWED_TYPES = {"concept", "entity", "source", "query", "overview"}
ALLOWED_STATUS = {"published", "draft", "contested", "stub"}

# Structural pages that are exempt from the page-content schema (they have
# their own shape: an index catalog, a chronological log, lint reports, etc.)
EXEMPT_IDS = {"index", "log"}
EXEMPT_PREFIXES = ("index/", ".drafts/", ".lint-")

# Ebbinghaus-inspired half-lives per content type (in days).
# Taken from community practice (e.g. Pratiyush/llm-wiki).
HALF_LIVES_DAYS = {
    "architecture": 180,
    "concept": 365,
    "entity": 730,
    "empirical": 90,
    "api": 60,
    "bug": 14,
    # default for anything not tagged
    "default": 180,
}

# Default thresholds (CLI-overridable)
DEFAULTS = {
    "stub_age_days": 14,
    "stale_days": 90,
    "conf_threshold": 0.5,
    "min_outlinks": 2,
    "hub_inbound": 10,
    "hub_min_chars": 500,
}

SEVERITY_ERROR = "ERROR"
SEVERITY_WARN = "WARN"
SEVERITY_INFO = "INFO"


def parse_date(s: str) -> dt.date | None:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(str(s).strip())
    except Exception:
        return None


def days_since(d: dt.date | None, now: dt.date) -> int | None:
    if not d:
        return None
    return (now - d).days


def ebbinghaus_confidence(age_days: int, half_life_days: int) -> float:
    """Confidence decay: 1.0 -> 0.5 at one half-life, exponential."""
    if age_days <= 0:
        return 1.0
    return 0.5 ** (age_days / max(half_life_days, 1))


def infer_half_life(node: dict) -> int:
    tags = {t.lower() for t in (node.get("tags") or [])}
    # Explicit tag wins
    for tag, hl in HALF_LIVES_DAYS.items():
        if tag in tags:
            return hl
    # Otherwise fall back to type
    t = node.get("type")
    if t in HALF_LIVES_DAYS:
        return HALF_LIVES_DAYS[t]
    return HALF_LIVES_DAYS["default"]


def _body_for(pid: str) -> str:
    p = WIKI / f"{pid}.md"
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8", errors="replace")
    _, body = graph_tool.parse_frontmatter(text)
    return body


def _fm_for(pid: str) -> dict:
    p = WIKI / f"{pid}.md"
    if not p.exists():
        return {}
    text = p.read_text(encoding="utf-8", errors="replace")
    fm, _ = graph_tool.parse_frontmatter(text)
    return fm


# ---- Checks ----


def _is_exempt(pid: str) -> bool:
    return pid in EXEMPT_IDS or any(pid.startswith(pfx) for pfx in EXEMPT_PREFIXES)


def check_schema(nodes, edges, ctx):
    findings = []
    for node in nodes:
        if _is_exempt(node["id"]):
            continue
        fm = _fm_for(node["id"])
        missing = [f for f in REQUIRED_FIELDS if not fm.get(f)]
        if missing:
            findings.append((SEVERITY_ERROR, node["id"], f"missing required fields: {', '.join(missing)}"))
            continue
        if fm.get("type") not in ALLOWED_TYPES:
            findings.append((SEVERITY_ERROR, node["id"], f"invalid type: {fm.get('type')!r} (allowed: {sorted(ALLOWED_TYPES)})"))
        if fm.get("status") not in ALLOWED_STATUS:
            findings.append((SEVERITY_ERROR, node["id"], f"invalid status: {fm.get('status')!r} (allowed: {sorted(ALLOWED_STATUS)})"))
        if parse_date(fm.get("date_created")) is None:
            findings.append((SEVERITY_ERROR, node["id"], f"date_created is not ISO (YYYY-MM-DD): {fm.get('date_created')!r}"))
        if parse_date(fm.get("date_updated")) is None:
            findings.append((SEVERITY_ERROR, node["id"], f"date_updated is not ISO (YYYY-MM-DD): {fm.get('date_updated')!r}"))
        conf = fm.get("confidence")
        if conf is not None:
            try:
                c = float(conf)
                if not (0.0 <= c <= 1.0):
                    findings.append((SEVERITY_ERROR, node["id"], f"confidence out of range: {c}"))
            except Exception:
                findings.append((SEVERITY_ERROR, node["id"], f"confidence not a number: {conf!r}"))
    return findings


def check_broken(nodes, edges, ctx):
    findings = []
    broken = ctx["graph"].get("broken", {})
    for src, tgts in broken.items():
        for t in tgts:
            findings.append((SEVERITY_ERROR, src, f"broken wikilink: [[{t}]]"))
    return findings


def check_orphans(nodes, edges, ctx):
    findings = []
    has_inbound = {e["dst"] for e in edges}
    for n in nodes:
        if n["id"] in has_inbound:
            continue
        if n.get("type") == "overview":
            continue
        if n["id"] in {"index", "log"}:
            continue
        findings.append((SEVERITY_WARN, n["id"], "orphan — zero inbound edges"))
    return findings


def check_stubs(nodes, edges, ctx):
    findings = []
    now = ctx["now"]
    max_age = ctx["args"].stub_age_days
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") != "stub":
            continue
        age = days_since(parse_date(fm.get("date_created")), now)
        if age is not None and age > max_age:
            findings.append((SEVERITY_WARN, n["id"], f"stub older than {max_age} days ({age}d)"))
    return findings


def check_stale(nodes, edges, ctx):
    findings = []
    now = ctx["now"]
    threshold = ctx["args"].stale_days
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") != "published":
            continue
        age = days_since(parse_date(fm.get("date_updated")), now)
        if age is not None and age > threshold:
            findings.append((SEVERITY_INFO, n["id"], f"not updated in {age}d (threshold: {threshold}d)"))
    return findings


def check_low_conf(nodes, edges, ctx):
    findings = []
    threshold = ctx["args"].conf_threshold
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") != "published":
            continue
        conf = fm.get("confidence")
        if conf is None:
            continue
        try:
            c = float(conf)
        except Exception:
            continue
        if c < threshold:
            findings.append((SEVERITY_WARN, n["id"], f"published page with confidence {c:.2f} < {threshold} — move to wiki/.drafts/"))
    return findings


def check_decay(nodes, edges, ctx):
    findings = []
    now = ctx["now"]
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") != "published":
            continue
        stated = fm.get("confidence")
        try:
            stated = float(stated)
        except Exception:
            continue
        age = days_since(parse_date(fm.get("date_updated")), now)
        if age is None:
            continue
        hl = infer_half_life(n)
        decayed = ebbinghaus_confidence(age, hl)
        # Flag when stated confidence is materially higher than the decayed ceiling
        if stated - decayed > 0.25:
            findings.append((SEVERITY_INFO, n["id"], f"confidence {stated:.2f} exceeds decayed ceiling {decayed:.2f} (age {age}d, half-life {hl}d) — re-verify"))
    return findings


def check_promotion(nodes, edges, ctx):
    findings = []
    out_by_src = defaultdict(int)
    for e in edges:
        if e["type"] == "link" or e["type"] in {"cites", "depends_on", "part_of"}:
            out_by_src[e["src"]] += 1
    min_out = ctx["args"].min_outlinks
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") != "published":
            continue
        if n.get("type") in {"source", "overview"}:
            continue  # sources are leaves; overview is the hub
        if out_by_src[n["id"]] < min_out:
            findings.append((SEVERITY_WARN, n["id"], f"published with only {out_by_src[n['id']]} outgoing link(s); promotion gate requires >= {min_out}"))
    return findings


def check_index_sync(nodes, edges, ctx):
    findings = []
    # Collect wikilink targets referenced by index.md and any wiki/index/*.md
    referenced = set()
    candidates = [WIKI / "index.md"]
    idx_dir = WIKI / "index"
    if idx_dir.exists():
        candidates.extend(idx_dir.glob("*.md"))
    for idx_path in candidates:
        if not idx_path.exists():
            continue
        text = idx_path.read_text(encoding="utf-8", errors="replace")
        for m in graph_tool.WIKILINK_RE.finditer(text):
            referenced.add(m.group(1).strip())

    # Build a set of all resolvable forms for each page (id + title + aliases + basename)
    for n in nodes:
        if n["id"] in {"index", "log"}:
            continue
        if n["id"].startswith("index/") or n["id"].startswith(".drafts/"):
            continue
        forms = {n["id"], n["id"].split("/")[-1], (n.get("title") or "")}
        forms |= {str(a) for a in (n.get("aliases") or [])}
        if not (forms & referenced):
            findings.append((SEVERITY_WARN, n["id"], "not listed in index.md (or wiki/index/)"))
    return findings


def check_contested(nodes, edges, ctx):
    findings = []
    for n in nodes:
        fm = _fm_for(n["id"])
        if fm.get("status") == "contested":
            findings.append((SEVERITY_INFO, n["id"], "contested — contradiction unresolved"))
    contradiction_edges = [e for e in edges if e["type"] == "contradicts"]
    for e in contradiction_edges:
        findings.append((SEVERITY_INFO, e["src"], f"declares contradiction with {e['dst']}"))
    return findings


def check_hub_stub(nodes, edges, ctx):
    findings = []
    inbound = Counter(e["dst"] for e in edges)
    for n in nodes:
        body = _body_for(n["id"])
        if inbound[n["id"]] >= ctx["args"].hub_inbound and len(body) < ctx["args"].hub_min_chars:
            findings.append((SEVERITY_WARN, n["id"], f"hub-stub: {inbound[n['id']]} inbound edges but body only {len(body)} chars"))
    return findings


def check_duplicates(nodes, edges, ctx):
    findings = []
    by_name = defaultdict(list)
    for n in nodes:
        names = {n.get("title")} | {str(a) for a in (n.get("aliases") or [])}
        for name in names:
            if name:
                by_name[name.strip().lower()].append(n["id"])
    for name, ids in by_name.items():
        if len(ids) > 1:
            findings.append((SEVERITY_WARN, ids[0], f"title/alias '{name}' shared by: {', '.join(sorted(ids))} — propose merge"))
    return findings


CHECKS = {
    "schema": check_schema,
    "broken": check_broken,
    "orphans": check_orphans,
    "stubs": check_stubs,
    "stale": check_stale,
    "low_conf": check_low_conf,
    "decay": check_decay,
    "promotion": check_promotion,
    "index_sync": check_index_sync,
    "contested": check_contested,
    "hub_stub": check_hub_stub,
    "duplicates": check_duplicates,
}


def main():
    p = argparse.ArgumentParser(prog="lint.py")
    p.add_argument("--only", help="comma-separated check names to run")
    p.add_argument("--skip", help="comma-separated check names to skip")
    p.add_argument("--json", action="store_true", help="emit JSON instead of text")
    p.add_argument("--write", action="store_true", help="also write wiki/.lint-YYYY-MM-DD.md")
    p.add_argument("--fix-drafts", action="store_true",
                   help="move low-confidence published pages to wiki/.drafts/")
    p.add_argument("--stub-age-days", type=int, default=DEFAULTS["stub_age_days"])
    p.add_argument("--stale-days", type=int, default=DEFAULTS["stale_days"])
    p.add_argument("--conf-threshold", type=float, default=DEFAULTS["conf_threshold"])
    p.add_argument("--min-outlinks", type=int, default=DEFAULTS["min_outlinks"])
    p.add_argument("--hub-inbound", type=int, default=DEFAULTS["hub_inbound"])
    p.add_argument("--hub-min-chars", type=int, default=DEFAULTS["hub_min_chars"])
    args = p.parse_args()

    # Always rebuild graph first — cheap and ensures lint sees current state
    g = graph_tool.build_graph()
    ctx = {
        "graph": g,
        "now": dt.date.today(),
        "args": args,
    }

    to_run = list(CHECKS.keys())
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        to_run = [c for c in to_run if c in wanted]
    if args.skip:
        skipped = {s.strip() for s in args.skip.split(",")}
        to_run = [c for c in to_run if c not in skipped]

    all_findings = []
    for name in to_run:
        findings = CHECKS[name](g["nodes"], g["edges"], ctx)
        for sev, pid, msg in findings:
            all_findings.append({"check": name, "severity": sev, "page": pid, "message": msg})

    # Output
    errors = [f for f in all_findings if f["severity"] == SEVERITY_ERROR]
    warns = [f for f in all_findings if f["severity"] == SEVERITY_WARN]
    infos = [f for f in all_findings if f["severity"] == SEVERITY_INFO]

    if args.json:
        print(json.dumps({
            "date": str(ctx["now"]),
            "nodes": len(g["nodes"]),
            "edges": len(g["edges"]),
            "summary": {"error": len(errors), "warn": len(warns), "info": len(infos)},
            "findings": all_findings,
        }, indent=2))
    else:
        _print_text(ctx, g, all_findings)

    if args.write:
        _write_report(ctx, g, all_findings)

    if args.fix_drafts:
        _fix_drafts(all_findings)

    sys.exit(1 if errors else 0)


def _print_text(ctx, g, findings):
    now = ctx["now"]
    errors = [f for f in findings if f["severity"] == SEVERITY_ERROR]
    warns = [f for f in findings if f["severity"] == SEVERITY_WARN]
    infos = [f for f in findings if f["severity"] == SEVERITY_INFO]
    print(f"# wiki lint — {now}")
    print(f"nodes: {len(g['nodes'])}  edges: {len(g['edges'])}")
    print(f"errors: {len(errors)}  warnings: {len(warns)}  info: {len(infos)}")
    print()
    by_check = defaultdict(list)
    for f in findings:
        by_check[f["check"]].append(f)
    for check in CHECKS:
        fs = by_check.get(check, [])
        if not fs:
            continue
        print(f"## {check}  ({len(fs)})")
        for f in fs:
            print(f"  [{f['severity']}] {f['page']}  {f['message']}")
        print()
    if not findings:
        print("clean — no findings")


def _write_report(ctx, g, findings):
    now = ctx["now"]
    path = WIKI / f".lint-{now}.md"
    lines = [f"# Lint report — {now}", ""]
    lines.append(f"- nodes: {len(g['nodes'])}")
    lines.append(f"- edges: {len(g['edges'])}")
    counts = Counter(f["severity"] for f in findings)
    lines.append(f"- errors: {counts.get(SEVERITY_ERROR, 0)} / warnings: {counts.get(SEVERITY_WARN, 0)} / info: {counts.get(SEVERITY_INFO, 0)}")
    lines.append("")
    by_check = defaultdict(list)
    for f in findings:
        by_check[f["check"]].append(f)
    for check in CHECKS:
        fs = by_check.get(check, [])
        if not fs:
            continue
        lines.append(f"## {check} ({len(fs)})")
        for f in fs:
            lines.append(f"- **[{f['severity']}]** `{f['page']}` — {f['message']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    # Append to log
    log = WIKI / "log.md"
    if log.exists():
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"\n## [{now}] lint | {counts.get(SEVERITY_ERROR, 0)}E/{counts.get(SEVERITY_WARN, 0)}W/{counts.get(SEVERITY_INFO, 0)}I\n")
            fh.write(f"- report: wiki/.lint-{now}.md\n")
    print(f"\nwrote {path}", file=sys.stderr)


def _fix_drafts(findings):
    drafts_dir = WIKI / ".drafts"
    drafts_dir.mkdir(exist_ok=True)
    moved = 0
    for f in findings:
        if f["check"] != "low_conf":
            continue
        src = WIKI / f"{f['page']}.md"
        if not src.exists():
            continue
        dst = drafts_dir / src.name
        src.rename(dst)
        moved += 1
        print(f"moved {src} -> {dst}", file=sys.stderr)
    if moved:
        print(f"fix-drafts: moved {moved} page(s)", file=sys.stderr)


if __name__ == "__main__":
    main()
