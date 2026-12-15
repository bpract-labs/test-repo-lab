#!/usr/bin/env bash
# The gate harness (rule M-05): every check prints its DENOMINATOR and refuses to pass
# below a plausible floor. Nothing checked and everything passed fail the same way.
#
# Usage:  bash scripts/gate.sh <name> <min> <command...>
#   The command prints the number of items it examined on its own line: DENOMINATOR=<n>
#   A missing marker is a FAIL (vacuous). A non-zero exit from the command is a FAIL.
#   A count below <min> is a FAIL (vacuous).
set -uo pipefail
gate() {
  local name="$1" min="$2"; shift 2
  local out rc n
  out=$("$@" 2>&1); rc=$?
  n=$(printf '%s\n' "$out" | sed -n 's/^DENOMINATOR=\([0-9][0-9]*\)$/\1/p' | tail -1)
  if [ $rc -ne 0 ]; then
    echo "GATE $name: FAIL (command exit $rc), denominator=${n:-?}" >&2; return 1
  fi
  if [ -z "${n:-}" ] || [ "$n" -lt "$min" ]; then
    echo "GATE $name: FAIL (VACUOUS, measured ${n:-nothing}, floor $min)" >&2; return 1
  fi
  echo "GATE $name: PASS, denominator=$n (floor $min)"
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  [ "$#" -ge 3 ] || { echo "usage: gate.sh <name> <min> <command...>" >&2; exit 2; }
  gate "$@"
fi
