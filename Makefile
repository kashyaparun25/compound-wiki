# LLM Wiki — command surface.
#
# Usage:
#   make              # show help
#   make graph        # rebuild wiki/.graph.json
#   make stats        # graph size + edge type histogram
#   make lint         # run deterministic linter (fails on ERRORs)
#   make lint-write   # also write wiki/.lint-YYYY-MM-DD.md and append to log
#   make lint-drafts  # move below-threshold pages into wiki/.drafts/
#   make search q=Foo # search wiki pages
#   make orphans      # list pages with zero inbound edges
#   make broken       # list broken wikilinks
#   make doctor       # graph + stats + lint, all in one pass
#   make hook         # install the git pre-commit hook
#   make clean        # remove .graph.json and .lint-*.md

PY   := python3
WIKI := wiki

.DEFAULT_GOAL := help

.PHONY: help graph stats lint lint-write lint-drafts search orphans broken doctor hook clean init-content github-init status

help:
	@echo "LLM Wiki — available targets:"
	@echo "  make graph        rebuild wiki/.graph.json"
	@echo "  make stats        graph size + edge type histogram"
	@echo "  make lint         run deterministic linter (exit 1 on errors)"
	@echo "  make lint-write   write wiki/.lint-<date>.md and append to log"
	@echo "  make lint-drafts  move low-confidence pages to wiki/.drafts/"
	@echo "  make search q=Foo ripgrep-backed wiki search"
	@echo "  make orphans      pages with zero inbound edges"
	@echo "  make broken       broken wikilinks"
	@echo "  make doctor       graph build + stats + lint"
	@echo "  make hook         install .githooks/pre-commit"
	@echo "  make clean        remove generated .graph.json and .lint-*.md"
	@echo "  make init-content copy wiki/*.md.template -> real files (fresh clone)"
	@echo "  make github-init  show the commands to push the clean scaffold to GitHub"
	@echo "  make status       show what git would commit vs. what stays local"

graph:
	@$(PY) tools/graph.py build

stats: graph
	@$(PY) tools/graph.py stats

lint:
	@$(PY) tools/lint.py

lint-write:
	@$(PY) tools/lint.py --write

lint-drafts:
	@$(PY) tools/lint.py --fix-drafts

search:
	@./tools/search.sh "$(q)"

orphans: graph
	@$(PY) tools/graph.py orphans

broken: graph
	@$(PY) tools/graph.py broken

doctor: graph stats
	@echo "---"
	@$(PY) tools/lint.py || true

hook:
	@git config core.hooksPath .githooks && echo "installed .githooks/pre-commit"

clean:
	@rm -f $(WIKI)/.graph.json $(WIKI)/.lint-*.md
	@echo "cleaned generated files"

# --- First-time setup on a fresh clone ---
# Templates (wiki/*.md.template) are committed to git; the real files
# (wiki/index.md, wiki/log.md) are .gitignored so personal wikis stay private.
# This target restores the real files from templates if they're missing.
init-content:
	@if [ ! -f $(WIKI)/index.md ]; then \
	  cp $(WIKI)/index.md.template $(WIKI)/index.md; \
	  echo "created $(WIKI)/index.md from template"; \
	else \
	  echo "$(WIKI)/index.md already exists — skipping"; \
	fi
	@if [ ! -f $(WIKI)/log.md ]; then \
	  cp $(WIKI)/log.md.template $(WIKI)/log.md; \
	  echo "created $(WIKI)/log.md from template"; \
	else \
	  echo "$(WIKI)/log.md already exists — skipping"; \
	fi

# --- Push the clean scaffold to GitHub ---
github-init:
	@echo "To push only the scaffold (no raw docs, no ingested wiki content):"
	@echo ""
	@echo "  git init"
	@echo "  git add -A                      # .gitignore excludes your private content"
	@echo "  git status                      # review — make sure no raw/ or user wiki pages appear"
	@echo "  git commit -m 'Initial scaffold'"
	@echo "  gh repo create llm-wiki --private --source=. --remote=origin"
	@echo "  git push -u origin main"
	@echo ""
	@echo "After the first commit, run 'make hook' on every clone to install the pre-commit guard."
	@echo ""
	@echo "Run 'make status' first to double-check the file list."

status:
	@echo "=== Files that WILL be committed ==="
	@git check-ignore -v * .* 2>/dev/null > /dev/null; \
	find . -type f \
	  -not -path './.git/*' \
	  -not -name '.DS_Store' \
	  | git check-ignore --stdin --verbose --non-matching 2>/dev/null \
	  | awk '$$1 == "::" { print $$2 }' \
	  | sort
	@echo ""
	@echo "=== Files that will STAY LOCAL (gitignored) ==="
	@find . -type f \
	  -not -path './.git/*' \
	  -not -name '.DS_Store' \
	  | git check-ignore --stdin 2>/dev/null \
	  | sort
