#!/usr/bin/env bash
# PROJECT HOOK: put the verified site on the host. For this project the host is GitHub Pages, served from the branch gh-pages.
#   bash scripts/pf-deploy-apply.sh <site-dir> <target> <kind> <sha>
# Runs in the deploy job, from the TRUSTED checkout, inside the GitHub Environment named like the target. <site-dir> holds the artifact
# that was approved and hash-checked. <kind> is deploy or rollback. The job token (GITHUB_TOKEN, contents: write) pushes one new commit
# to gh-pages: no force push, so the branch keeps the history of what was live. The default branch is never written.
# After the push it waits until the live address shows the commit (build.json), so the report job probes a site that has caught up.
# Needs: GITHUB_TOKEN, GITHUB_REPOSITORY. For a local trial: PF_PAGES_REMOTE (a git remote) and PF_PAGES_WAIT_SECONDS=0 (no wait).
set -euo pipefail
site="${1:?usage: pf-deploy-apply.sh <site-dir> <target> <kind> <sha>}"
target="${2:?target}"; kind="${3:?kind}"; sha="${4:?sha}"
here="$(cd "$(dirname "$0")" && pwd)"
site="$(cd "$site" && pwd)"
branch=gh-pages

[ "$target" = "production" ] || { echo "REFUSED: this project has one host, production; target '$target' is not set up / ഈ ടാർഗറ്റ് ഇല്ല" >&2; exit 3; }
case "$kind" in deploy|rollback) ;; *) echo "REFUSED: kind must be deploy or rollback" >&2; exit 3;; esac
printf '%s' "$sha" | grep -Eq '^[0-9a-f]{40}$' || { echo "REFUSED: sha is not a full commit id" >&2; exit 3; }
[ -f "$site/index.html" ] || { echo "REFUSED: no index.html in the site folder / index.html കണ്ടില്ല" >&2; exit 3; }
# The artifact must be the build of the commit being deployed (scripts/pf-build.sh wrote build.json).
grep -q "\"sha\":\"$sha\"" "$site/build.json" 2>/dev/null || { echo "REFUSED: build.json of the site does not name commit $sha / build.json പൊരുത്തപ്പെടുന്നില്ല" >&2; exit 3; }
if [ -n "$(find "$site" -type l -print -quit)" ]; then echo "REFUSED: a symbolic link is in the site" >&2; exit 3; fi

remote="${PF_PAGES_REMOTE:-}"
auth=()
if [ -z "$remote" ]; then
  : "${GITHUB_TOKEN:?GITHUB_TOKEN is not set}" "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set}"
  remote="${GITHUB_SERVER_URL:-https://github.com}/$GITHUB_REPOSITORY.git"
  basic=$(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 | tr -d '\n')
  echo "::add-mask::$basic"
  auth=(-c "http.extraheader=AUTHORIZATION: basic $basic")
fi
g() { git ${auth[@]+"${auth[@]}"} "$@"; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
if g ls-remote --exit-code --heads "$remote" "$branch" >/dev/null 2>&1; then
  g clone -q --depth 1 --branch "$branch" "$remote" "$work/pages"
else
  git init -q "$work/pages"
  git -C "$work/pages" checkout -q --orphan "$branch"
  git -C "$work/pages" remote add origin "$remote"
fi
cd "$work/pages"
git rm -rq --ignore-unmatch . >/dev/null
git clean -fdxq
cp -R "$site"/. .
: > .nojekyll
git add -A
n=$(git ls-files | wc -l | tr -d ' ')
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q --allow-empty -m "Publish $sha ($kind to $target)"
g push -q origin "HEAD:refs/heads/$branch"
echo "pushed $n of $n files to $branch for commit $sha ($kind)"

wait_s="${PF_PAGES_WAIT_SECONDS:-420}"
if [ "$wait_s" -le 0 ]; then echo "live wait skipped (PF_PAGES_WAIT_SECONDS=0)"; exit 0; fi
url=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["url"])' "$here/../.pf/probe.json")
case "$url" in https://*) ;; *) echo "REFUSED: .pf/probe.json has no https url" >&2; exit 3;; esac
deadline=$(( $(date +%s) + wait_s )); tries=0
while :; do
  tries=$((tries + 1))
  body=$(curl -fsS --max-time 15 -H 'Cache-Control: no-cache' "$url?t=$(date +%s)" 2>/dev/null || true)
  if printf '%s' "$body" | grep -q "\"sha\":\"$sha\""; then echo "live: $url shows commit $sha (try $tries)"; exit 0; fi
  [ "$(date +%s)" -lt "$deadline" ] || break
  sleep 10
done
echo "FAILED: $url did not show commit $sha within ${wait_s}s ($tries tries) / ലൈവ് സൈറ്റിൽ പുതിയ കമ്മിറ്റ് കണ്ടില്ല" >&2
exit 1
