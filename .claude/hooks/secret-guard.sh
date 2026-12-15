#!/usr/bin/env bash
# PreToolUse guard (rule M-23): refuse tool calls that read or dump secret files or
# process environments. Reads the tool call JSON on stdin; exit 2 blocks the call.
input=$(cat)
block() {
  echo "BLOCKED by secret-guard (M-23): $1. Ask the owner to handle it; the agent never reads secrets." >&2
  exit 2
}
has() { printf '%s' "$input" | grep -qiE "$1"; }

# Env files: every env-file token is checked on its own; only .env.example is allowed,
# so mentioning the example shape never lets a real env file through.
env_tokens=$(printf '%s' "$input" | tr -c 'A-Za-z0-9_.-' '\n' | tr 'A-Z' 'a-z' | grep -E '^\.env(\..+)?$')
if [ -n "$env_tokens" ] && printf '%s\n' "$env_tokens" | grep -qvE '^\.env\.(example|sample|template)$'; then
  block "an env file is referenced"
fi
# Keys, credentials, secrets folders.
if has '\.(pem|key|p12|pfx|tfplan)($|[^A-Za-z0-9_-])|/\.ssh/|id_(rsa|ed25519|ecdsa)|(^|[/" ])secrets/|\.CONFIDENTIAL|credentials\.json|gcp-sa\.json|\.netrc'; then
  block "a key, credential or secrets path is referenced"
fi
# Cloud and CLI credential files.
if has '(^|[/" ])\.(aws|kube|npmrc|pypirc)($|[/" ])|\.config/gh/|hosts\.yml|\.docker/config\.json'; then
  block "a cloud or CLI credential file is referenced"
fi
# Globs that can expand to an env file (.e*, .en?, .env*).
if printf '%s' "$input" | grep -qE '(^|[ /"'"'"'=])\.(e|en)[*?[]|(^|[ /"'"'"'=])\.env[A-Za-z0-9_.-]*[*?[]'; then
  block "a glob that can expand to an env file"
fi
# Process environment dumps.
if has '(^|[ ;&|"])(printenv|env)([ ;&|"]|$)|export -p|/proc/[^ ]*/environ|docker (compose )?config'; then
  block "a process environment dump"
fi
exit 0
