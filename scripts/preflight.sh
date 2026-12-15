#!/usr/bin/env bash
# Read-only session preflight. Prints the facts every session needs before the first prompt,
# and points git at the repo's hooks (the only write: one local git config value).
set -uo pipefail
echo "-- branch --"; git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "(not a git repo)"
echo "-- uncommitted --"; git status --porcelain 2>/dev/null | head -20
echo "-- git hooks --"
if [ -d .githooks ]; then
  git config core.hooksPath .githooks 2>/dev/null && echo "core.hooksPath=.githooks"
else
  echo "MISSING .githooks"
fi
echo "-- behind origin deploy branches --"
git fetch -q origin 2>/dev/null
for b in main master production; do
  n=$(git log --oneline "HEAD..origin/$b" 2>/dev/null | wc -l | tr -d ' ')
  [ -n "$n" ] && [ "$n" != "0" ] && echo "behind origin/$b by $n"
done
echo "-- brief --"
if [ -f docs/brief.md ]; then grep -m1 '^Status:' docs/brief.md || echo "no status line"; else echo "MISSING docs/brief.md"; fi
echo "-- agent memory ignored --"
if git check-ignore -q .agent-memory/ 2>/dev/null; then echo "ok"; else echo "NOT ignored: add .agent-memory/ to .gitignore (M-24)"; fi
echo "-- secret-shape check (tracked files) --"
git ls-files 2>/dev/null | grep -iE '\.env|secret|confidential' | grep -v '\.example' || echo "clean"
