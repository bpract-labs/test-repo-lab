#!/bin/sh
# Static review of a run's change for a plain static site. The worker runs it as PF_REVIEW_CMD inside the task container,
# with the worktree as the current folder. It prints one evidence line the worker reads:
#   PF_EVIDENCE <nonce> {"review":{"serious":S,"minor":M}}
# Serious: a script or stylesheet loaded from another site, an inline secret-looking assignment, a form that posts anywhere.
# Minor: a plain http:// link, an image without alt text.
# This file is in scripts/, a protected path: an agent cannot edit it, a human review must.
set -u
case "${PF_EVIDENCE_NONCE:-}" in ''|*[!A-Za-z0-9]*) echo "review: missing or bad PF_EVIDENCE_NONCE" >&2; exit 2 ;; esac
BASE="${PF_BASE_SHA:-HEAD~1}"
S=0
M=0
for f in $(git diff --name-only "$BASE" HEAD -- '*.html' '*.htm' '*.css' '*.js' '*.mjs' '*.json' '*.md'); do
  [ -f "$f" ] || continue
  if grep -qiE '<(script|link)[^>]*(src|href)=["'"'"']?https?://' "$f"; then S=$((S+1)); echo "serious: $f loads code from another site"; fi
  if grep -qiE '(api[_-]?key|secret|passw(or)?d|token)["'"'"']?[[:space:]]*[:=][[:space:]]*["'"'"'][^"'"'"']{8,}' "$f"; then S=$((S+1)); echo "serious: $f holds a secret-looking value"; fi
  if grep -qiE '<form[^>]*action=' "$f"; then S=$((S+1)); echo "serious: $f posts a form (out of scope)"; fi
  if grep -q 'http://' "$f"; then M=$((M+1)); echo "minor: $f has a plain http:// link"; fi
  if grep -qiE '<img(([^>](alt=))*[^>])*>' "$f" && ! grep -qiE '<img[^>]*alt=' "$f"; then M=$((M+1)); echo "minor: $f has an image without alt text"; fi
done
echo "PF_EVIDENCE $PF_EVIDENCE_NONCE {\"review\":{\"serious\":$S,\"minor\":$M}}"
