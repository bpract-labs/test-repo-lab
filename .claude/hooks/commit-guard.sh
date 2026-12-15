#!/usr/bin/env bash
# PreToolUse guard on Bash (rule M-17): refuse a git commit whose command line carries a
# co-author trailer or an AI or tool name. The commit-msg git hook is the second layer.
input=$(cat)
if printf '%s' "$input" | grep -qE 'git[^"]* commit' \
   && printf '%s' "$input" | grep -qiE 'co-authored-by|generated with|(^|[^./a-z])claude|anthropic|chatgpt|copilot'; then
  echo "BLOCKED by commit-guard (M-17): no co-author trailers or AI and tool names in commits." >&2
  exit 2
fi
# Flags that hide the message from this guard (-F / --file) or skip the commit-msg hook.
if printf '%s' "$input" | grep -qE 'git[^"]* commit' \
   && printf '%s' "$input" | grep -qE '[ ](-F|--file|--no-verify|--no-gpg-sign|-n)([ ="]|$)'; then
  echo "BLOCKED by commit-guard (M-17): do not use -F, --file, --no-verify, -n or --no-gpg-sign; pass the message with -m and let the hooks run." >&2
  exit 2
fi
exit 0
