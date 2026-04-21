#!/usr/bin/env bash
# tools/search.sh — lightweight retrieval over the wiki.
# Usage: ./tools/search.sh "query terms"
#
# Returns a ranked list of wiki pages matching the query. Uses ripgrep if
# available, falls back to grep. Designed for the <500-page regime. Swap to
# qmd (https://github.com/tobi/qmd) once the wiki grows past that.
set -euo pipefail

QUERY="${1:-}"
if [[ -z "$QUERY" ]]; then
  echo "usage: $0 \"query terms\"" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if command -v rg >/dev/null 2>&1; then
  GREP="rg -i --no-heading"
  GREPC="rg -c -i"
  GREPL="rg -l -i"
else
  GREP="grep -ri -n --include=*.md"
  GREPC="grep -cri --include=*.md"
  GREPL="grep -lri --include=*.md"
fi

echo "# Hits in titles / aliases (highest priority)"
$GREPL -e "^title:.*${QUERY}" -e "^aliases:.*${QUERY}" wiki/ 2>/dev/null | sort -u || true

echo
echo "# Pages ranked by match count"
$GREPC -e "$QUERY" wiki/ 2>/dev/null \
  | awk -F: '$2 > 0' \
  | sort -t: -k2 -rn \
  | head -20

echo
echo "# Recent log.md mentions"
if [[ -f wiki/log.md ]]; then
  $GREP -e "$QUERY" wiki/log.md 2>/dev/null | head -10 || true
fi
