#!/usr/bin/env python3
"""
tools/graph.py — knowledge-graph layer over the wiki.

Walks wiki/, extracts nodes (one per .md file) and typed edges from:
  1. Frontmatter fields:  sources, relations.{cites,contradicts,depends_on,part_of,supersedes}
  2. Free-text [[wikilinks]] in the body (emitted as type="link")

Emits wiki/.graph.json and supports queries from the CLI.

Usage
-----
    ./tools/graph.py build
    ./tools/graph.py neighbors "Transformer Architecture"
    ./tools/graph.py neighbors "Transformer Architecture" --type cites
    ./tools/graph.py orphans
    ./tools/graph.py broken          # wikilinks pointing to non-existent pages
    ./tools/graph.py paths "A" "B" --max-hops 4
    ./tools/graph.py stats

No third-party deps — stdlib only, works on macOS default python3.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIKI = ROOT / "wiki"
GRAPH_PATH = WIKI / ".graph.json"

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+?)(?:\|[^\]]+)?\]\]")

# Typed edges we recognize in frontmatter.
# They live under `relations:` as a mapping of type -> list[page].
# `sources:` is a parallel top-level list treated as edges of type "cites_source".
TYPED_REL_KEYS = ["cites", "contradicts", "depends_on", "part_of", "supersedes"]


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Minimal YAML-ish frontmatter parser. Handles:
         key: value
         key: [a, b, c]
         key:
           - item
           - item
         relations:
           cites: [A, B]
           supersedes:
             - C
    Good enough for this wiki's schema; returns (frontmatter_dict, body_text)."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    fm_text = m.group(1)
    body = text[m.end():]

    fm: dict = {}
    lines = fm_text.split("\n")
    i = 0
    current_key: str | None = None
    current_sub: str | None = None  # for relations.<sub>

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        if not line.strip():
            i += 1
            continue

        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        if indent == 0 and ":" in stripped:
            key, _, rest = stripped.partition(":")
            key = key.strip()
            rest = rest.strip()
            current_key = key
            current_sub = None
            if rest == "":
                fm[key] = None  # block scalar — list or dict to come
            elif rest.startswith("[") and rest.endswith("]"):
                fm[key] = _parse_inline_list(rest)
            else:
                fm[key] = _strip_quotes(rest)
            i += 1
            continue

        # Indented list item under a top-level key
        if stripped.startswith("- ") and current_key is not None and current_sub is None:
            val = _strip_quotes(stripped[2:].strip())
            if not isinstance(fm.get(current_key), list):
                fm[current_key] = []
            fm[current_key].append(val)
            i += 1
            continue

        # Nested mapping for relations
        if current_key == "relations" and indent >= 2 and ":" in stripped and not stripped.startswith("- "):
            sub_key, _, sub_rest = stripped.partition(":")
            sub_key = sub_key.strip()
            sub_rest = sub_rest.strip()
            current_sub = sub_key
            if not isinstance(fm.get("relations"), dict):
                fm["relations"] = {}
            if sub_rest.startswith("[") and sub_rest.endswith("]"):
                fm["relations"][sub_key] = _parse_inline_list(sub_rest)
            elif sub_rest == "":
                fm["relations"][sub_key] = []
            else:
                fm["relations"][sub_key] = [_strip_quotes(sub_rest)]
            i += 1
            continue

        if current_key == "relations" and current_sub and stripped.startswith("- "):
            val = _strip_quotes(stripped[2:].strip())
            fm["relations"].setdefault(current_sub, []).append(val)
            i += 1
            continue

        i += 1

    return fm, body


def _parse_inline_list(s: str) -> list[str]:
    inner = s.strip()[1:-1].strip()
    if not inner:
        return []
    return [_strip_quotes(x.strip()) for x in inner.split(",")]


def _strip_quotes(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


def _page_id_from_path(p: Path) -> str:
    """Canonical page id — relative path without .md.
    Matches how wikilinks are written: [[Name]] or [[sources/slug]]."""
    rel = p.relative_to(WIKI).with_suffix("")
    return rel.as_posix()


def _resolve_wikilink(target: str, id_set: set[str], title_index: dict[str, str]) -> str | None:
    """Wikilinks can be: bare title ("Transformer"), path ("sources/foo"),
    or an alias/title declared in frontmatter. Resolve to canonical id."""
    t = target.strip()
    if t in id_set:
        return t
    # try basename match (e.g. "Transformer Architecture" -> page with that title)
    for pid in id_set:
        if pid.split("/")[-1] == t:
            return pid
    # try title_index (titles and aliases -> id)
    return title_index.get(t.lower())


def build_graph() -> dict:
    if not WIKI.exists():
        print(f"error: {WIKI} does not exist", file=sys.stderr)
        sys.exit(1)

    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    md_files = [p for p in WIKI.rglob("*.md") if not p.name.startswith(".")]
    id_set: set[str] = {_page_id_from_path(p) for p in md_files}

    # First pass: collect titles/aliases so wikilinks can resolve by display text
    title_index: dict[str, str] = {}
    parsed: dict[str, tuple[dict, str]] = {}
    for p in md_files:
        text = p.read_text(encoding="utf-8", errors="replace")
        fm, body = parse_frontmatter(text)
        pid = _page_id_from_path(p)
        parsed[pid] = (fm, body)
        if fm.get("title"):
            title_index.setdefault(str(fm["title"]).lower(), pid)
        for a in (fm.get("aliases") or []):
            title_index.setdefault(str(a).lower(), pid)
        title_index.setdefault(pid.lower(), pid)
        title_index.setdefault(pid.split("/")[-1].lower(), pid)

    # Second pass: build nodes + edges
    broken_targets: dict[str, list[str]] = defaultdict(list)
    for pid, (fm, body) in parsed.items():
        nodes[pid] = {
            "id": pid,
            "title": fm.get("title") or pid.split("/")[-1],
            "type": fm.get("type"),
            "tags": fm.get("tags") or [],
            "confidence": fm.get("confidence"),
            "status": fm.get("status"),
            "aliases": fm.get("aliases") or [],
        }

        # sources -> cites_source edges
        for s in (fm.get("sources") or []):
            tgt = _extract_wikilink_target(s)
            resolved = _resolve_wikilink(tgt, id_set, title_index) if tgt else None
            if resolved:
                edges.append({"src": pid, "dst": resolved, "type": "cites_source"})
            elif tgt:
                broken_targets[pid].append(tgt)

        # relations.<type> -> typed edges
        rels = fm.get("relations") or {}
        if isinstance(rels, dict):
            for rel_type, items in rels.items():
                if rel_type not in TYPED_REL_KEYS:
                    continue
                for item in (items or []):
                    tgt = _extract_wikilink_target(item)
                    resolved = _resolve_wikilink(tgt, id_set, title_index) if tgt else None
                    if resolved:
                        edges.append({"src": pid, "dst": resolved, "type": rel_type})
                    elif tgt:
                        broken_targets[pid].append(tgt)

        # Free-text [[wikilinks]] in body -> "link" edges (weaker signal)
        seen_in_body: set[str] = set()
        for m in WIKILINK_RE.finditer(body):
            tgt = m.group(1).strip()
            if tgt in seen_in_body:
                continue
            seen_in_body.add(tgt)
            resolved = _resolve_wikilink(tgt, id_set, title_index)
            if resolved and resolved != pid:
                edges.append({"src": pid, "dst": resolved, "type": "link"})
            elif not resolved:
                broken_targets[pid].append(tgt)

    # Dedup edges
    seen = set()
    deduped = []
    for e in edges:
        key = (e["src"], e["dst"], e["type"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(e)

    return {
        "nodes": list(nodes.values()),
        "edges": deduped,
        "broken": {k: sorted(set(v)) for k, v in broken_targets.items() if v},
    }


def _extract_wikilink_target(s: str) -> str | None:
    """Accepts '[[Foo]]', '[[sources/x]]', or a bare string. Returns the target."""
    if not isinstance(s, str):
        return None
    m = WIKILINK_RE.search(s)
    if m:
        return m.group(1).strip()
    return s.strip()


# ---------------- CLI commands ----------------


def cmd_build(args):
    graph = build_graph()
    GRAPH_PATH.write_text(json.dumps(graph, indent=2), encoding="utf-8")
    print(f"wrote {GRAPH_PATH}")
    print(f"  nodes: {len(graph['nodes'])}")
    print(f"  edges: {len(graph['edges'])}")
    if graph["broken"]:
        total = sum(len(v) for v in graph["broken"].values())
        print(f"  broken wikilinks: {total} (run `graph.py broken` to list)")


def _load_graph() -> dict:
    if not GRAPH_PATH.exists():
        return build_graph()
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8"))


def _resolve_query(g: dict, q: str) -> str | None:
    ids = {n["id"] for n in g["nodes"]}
    if q in ids:
        return q
    index = {}
    for n in g["nodes"]:
        index.setdefault(n["title"].lower(), n["id"])
        for a in n.get("aliases") or []:
            index.setdefault(str(a).lower(), n["id"])
        index.setdefault(n["id"].lower(), n["id"])
        index.setdefault(n["id"].split("/")[-1].lower(), n["id"])
    return index.get(q.lower())


def cmd_neighbors(args):
    g = _load_graph()
    pid = _resolve_query(g, args.page)
    if not pid:
        print(f"no page matching '{args.page}'", file=sys.stderr)
        sys.exit(1)
    out = {"outgoing": [], "incoming": []}
    for e in g["edges"]:
        if args.type and e["type"] != args.type:
            continue
        if e["src"] == pid:
            out["outgoing"].append(e)
        if e["dst"] == pid:
            out["incoming"].append(e)
    print(f"# {pid}")
    print(f"## outgoing ({len(out['outgoing'])})")
    for e in out["outgoing"]:
        print(f"  --{e['type']}--> {e['dst']}")
    print(f"## incoming ({len(out['incoming'])})")
    for e in out["incoming"]:
        print(f"  {e['src']} --{e['type']}-->")


def cmd_orphans(args):
    g = _load_graph()
    has_inbound = {e["dst"] for e in g["edges"]}
    orphans = [n for n in g["nodes"] if n["id"] not in has_inbound and n["type"] != "overview"]
    for n in orphans:
        print(f"{n['id']}  ({n.get('type') or '-'})")
    if not orphans:
        print("(no orphans)")


def cmd_broken(args):
    g = _load_graph()
    broken = g.get("broken", {})
    if not broken:
        print("(no broken wikilinks)")
        return
    for src, tgts in broken.items():
        print(f"{src}:")
        for t in tgts:
            print(f"  -> [[{t}]]   (not found)")


def cmd_paths(args):
    g = _load_graph()
    src = _resolve_query(g, args.src)
    dst = _resolve_query(g, args.dst)
    if not src or not dst:
        print("could not resolve endpoints", file=sys.stderr)
        sys.exit(1)
    adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for e in g["edges"]:
        adj[e["src"]].append((e["dst"], e["type"]))
    # BFS with path reconstruction
    q = deque([(src, [(src, None)])])
    visited = {src}
    found = []
    while q:
        node, path = q.popleft()
        if len(path) - 1 > args.max_hops:
            continue
        if node == dst and len(path) > 1:
            found.append(path)
            if len(found) >= args.limit:
                break
            continue
        for nxt, rel in adj.get(node, []):
            if nxt in visited and nxt != dst:
                continue
            visited.add(nxt)
            q.append((nxt, path + [(nxt, rel)]))
    if not found:
        print(f"no path from {src} to {dst} within {args.max_hops} hops")
        return
    for path in found:
        parts = []
        for i, (n, rel) in enumerate(path):
            if i == 0:
                parts.append(n)
            else:
                parts.append(f" --{rel}--> {n}")
        print("".join(parts))


def cmd_stats(args):
    g = _load_graph()
    by_type = defaultdict(int)
    for e in g["edges"]:
        by_type[e["type"]] += 1
    print(f"nodes: {len(g['nodes'])}")
    print(f"edges: {len(g['edges'])}")
    for t, n in sorted(by_type.items(), key=lambda x: -x[1]):
        print(f"  {t:20s} {n}")
    has_inbound = {e["dst"] for e in g["edges"]}
    orphans = [n for n in g["nodes"] if n["id"] not in has_inbound and n["type"] != "overview"]
    print(f"orphans: {len(orphans)}")
    broken_total = sum(len(v) for v in g.get("broken", {}).values())
    print(f"broken wikilinks: {broken_total}")


def main():
    p = argparse.ArgumentParser(prog="graph.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("build", help="rebuild wiki/.graph.json").set_defaults(fn=cmd_build)

    s = sub.add_parser("neighbors", help="list neighbors of a page")
    s.add_argument("page")
    s.add_argument("--type", help="filter edge type")
    s.set_defaults(fn=cmd_neighbors)

    sub.add_parser("orphans", help="pages with zero inbound edges").set_defaults(fn=cmd_orphans)
    sub.add_parser("broken", help="wikilinks pointing to non-existent pages").set_defaults(fn=cmd_broken)

    s = sub.add_parser("paths", help="find paths between two pages (BFS)")
    s.add_argument("src")
    s.add_argument("dst")
    s.add_argument("--max-hops", type=int, default=4)
    s.add_argument("--limit", type=int, default=5)
    s.set_defaults(fn=cmd_paths)

    sub.add_parser("stats", help="graph size + edge type histogram").set_defaults(fn=cmd_stats)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
