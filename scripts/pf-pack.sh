#!/usr/bin/env bash
# Pack a built site into ONE deterministic artifact and print its digest (CONTRACT 5.C, W29).
#   bash scripts/pf-pack.sh <site-dir> <artifact.tar.gz>
# The pinned command needs GNU tar (the Ubuntu runners have it). artifact_digest = sha256: + the SHA-256 of that single file.
set -euo pipefail
dir="${1:?usage: pf-pack.sh <site-dir> <artifact.tar.gz>}"
dest="${2:?usage: pf-pack.sh <site-dir> <artifact.tar.gz>}"
[ -d "$dir" ] || { echo "REFUSED: site folder not found: $dir / സൈറ്റ് ഫോൾഡർ കണ്ടില്ല" >&2; exit 3; }
n=$(find "$dir" -type f | wc -l | tr -d ' ')
[ "$n" -ge 1 ] || { echo "REFUSED: the site folder is empty (0 files) / സൈറ്റ് ഫോൾഡർ ശൂന്യമാണ്" >&2; exit 3; }
tarbin=tar
if ! tar --version 2>/dev/null | grep -q 'GNU tar'; then
  if command -v gtar >/dev/null 2>&1; then tarbin=gtar; else
    echo "REFUSED: GNU tar is required for the pinned deterministic command / GNU tar വേണം" >&2; exit 3
  fi
fi
dest_abs="$(cd "$(dirname "$dest")" && pwd)/$(basename "$dest")"
( cd "$dir" && "$tarbin" --sort=name --mtime='1970-01-01 00:00Z' --owner=0 --group=0 --numeric-owner -cf - . | gzip -n > "$dest_abs" )
if command -v sha256sum >/dev/null 2>&1; then h=$(sha256sum "$dest_abs" | cut -d' ' -f1); else h=$(shasum -a 256 "$dest_abs" | cut -d' ' -f1); fi
echo "packed $n of $n files"
echo "artifact_digest=sha256:$h"
