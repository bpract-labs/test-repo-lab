#!/usr/bin/env bash
# PROJECT HOOK: build the site into ./dist (static files, index.html at the root). Run by ci.yml, build.yml and preview.yml.
#   bash scripts/pf-build.sh
# The default works for the two shapes a new project starts as; a person may replace it with the project's own build in a reviewed pull request.
# 1. package.json has a "build" script: the dependencies are installed from package-lock.json only (npm ci; the lock file is a protected
#    path, so a new dependency always passes a person's review), the build runs, and its output folder (dist/, build/ or out/, the first one
#    holding index.html) becomes dist/.
# 2. Otherwise a plain static site at the repo root: an allow list is copied (never the whole repo, so no test, script, note or package file
#    reaches the live site).
# Either way dist/ gets build.json, which names the commit: the live check reads it (.pf/probe.json) to prove which commit is served.
# Nothing to build (no index.html and no build script) fails: a green build that built nothing is a failure.
set -euo pipefail
cd "$(dirname "$0")/.."

has_build_script() {
  [ -f package.json ] && command -v node >/dev/null 2>&1 \
    && node -e 'const s=((require("./package.json").scripts)||{}).build;process.exit(typeof s==="string"&&s.trim()?0:1)' 2>/dev/null
}
has_dependencies() {
  node -e 'const p=require("./package.json");const n=["dependencies","devDependencies","optionalDependencies"].reduce((a,k)=>a+Object.keys(p[k]||{}).length,0);process.exit(n>0?0:1)' 2>/dev/null
}

build_script=0
if has_build_script; then build_script=1; fi
if [ "$build_script" = 0 ] && [ ! -f index.html ]; then
  echo "REFUSED: nothing to build: no index.html at the repo root and no build script in package.json / ബിൽഡ് ചെയ്യാൻ ഒന്നുമില്ല: index.html ഇല്ല" >&2; exit 1
fi
sha="${GITHUB_SHA:-$(git rev-parse HEAD 2>/dev/null || true)}"
printf '%s' "$sha" | grep -Eq '^[0-9a-f]{40}$' || { echo "REFUSED: the commit of this build is not known / കമ്മിറ്റ് അറിയില്ല" >&2; exit 1; }

if [ "$build_script" = 1 ]; then
  if has_dependencies; then
    [ -f package-lock.json ] || { echo "REFUSED: package.json lists dependencies but package-lock.json is missing; a person adds the lock file in a reviewed pull request / package-lock.json ഇല്ല" >&2; exit 1; }
    npm ci --no-audit --no-fund
  fi
  rm -rf dist
  npm run build
  out=""
  for d in dist build out; do
    if [ -d "$d" ] && [ ! -L "$d" ] && [ -f "$d/index.html" ]; then out="$d"; break; fi
  done
  [ -n "$out" ] || { echo "REFUSED: the build script made no dist/, build/ or out/ folder with index.html / ബിൽഡിൽ index.html ഇല്ല" >&2; exit 1; }
  stage=$(mktemp -d "${TMPDIR:-/tmp}/pf-build.XXXXXX")
  cp -R "$out/." "$stage/"
  rm -rf dist
  mkdir -p dist
  cp -R "$stage/." dist/
  rm -rf "$stage"
else
  rm -rf dist
  mkdir -p dist
  # Files at the root, by type (tests and tool configs are not part of the site).
  for f in *.html *.css *.js *.mjs *.png *.jpg *.jpeg *.webp *.avif *.gif *.svg *.ico *.woff2 *.webmanifest robots.txt sitemap.xml; do
    case "$f" in *.test.* | *.spec.* | *.config.*) continue ;; esac
    if [ -f "$f" ] && [ ! -L "$f" ]; then cp "$f" dist/; fi
  done
  # Asset folders, whole.
  for d in assets css js img images fonts; do
    if [ -d "$d" ] && [ ! -L "$d" ]; then cp -R "$d" dist/; fi
  done
fi

if [ -n "$(find dist -type l -print -quit)" ]; then echo "REFUSED: a symbolic link is in the site / സിംലിങ്ക് അനുവദിക്കില്ല" >&2; exit 1; fi
find dist -mindepth 1 -name '.*' -prune -exec rm -rf {} +
[ -f dist/index.html ] || { echo "REFUSED: the site has no index.html at its root / index.html ഇല്ല" >&2; exit 1; }
printf '{"build":{"sha":"%s"}}\n' "$sha" > dist/build.json

n=$(find dist -type f | wc -l | tr -d ' ')
[ "$n" -ge 2 ] || { echo "REFUSED: the site has $n files, at least 2 expected (index.html and build.json) / ഫയലുകൾ കുറവാണ്" >&2; exit 1; }
echo "built $n of $n files into dist/ for commit $sha"
