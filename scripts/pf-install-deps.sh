#!/usr/bin/env bash
# Installs the signature library by HASH from a lock file (One project flow, I38). Used by the job that holds the deploy key.
#   bash scripts/pf-install-deps.sh scripts/pf-requirements.lock
# Refuses when the lock file has no hash line (the owner has not generated it yet): nothing is fetched then. With the lock, pip installs only
# files whose sha256 is listed, pulls no dependency that is not listed (--no-deps) and accepts no source build (--only-binary :all:).
# Generate the lock on any machine with network access:
#   pip install pip-tools && pip-compile --generate-hashes --allow-unsafe --strip-extras scripts/pf-requirements.txt -o scripts/pf-requirements.lock
set -euo pipefail
lock="${1:-}"
[ -n "$lock" ] && [ -f "$lock" ] || { echo "pf-install-deps: lock file not found: $lock" >&2; exit 1; }
n=$(grep -cE '^[A-Za-z0-9_.-]+==[^ ]+' "$lock" || true)
h=$(grep -cE -- '--hash=sha256:[0-9a-f]{64}' "$lock" || true)
if [ "$n" -lt 1 ] || [ "$h" -lt "$n" ]; then
  echo "pf-install-deps: REFUSED. $lock lists $n packages and $h hashes. Every package needs a hash." >&2
  echo "Generate it (docs/deploy.md, owner step 6), review it in a pull request, then deploy again." >&2
  echo "Malayalam: ലോക്ക് ഫയലിൽ ഹാഷ് ഇല്ല. docs/deploy.md ലെ ആറാം ഘട്ടം ചെയ്യുക." >&2
  exit 1
fi
echo "pf-install-deps: $n packages, $h hashes"
python -m pip install --disable-pip-version-check --no-input --require-hashes --no-deps --only-binary :all: -r "$lock"
