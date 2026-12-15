#!/usr/bin/env bash
# The verify entry point of the One worker (and of any human or CI run): runs the project's tests, counts them, prints the denominator.
#
#   bash scripts/verify.sh
#
# What it prints (rule M-05, every gate prints its denominator):
#   DENOMINATOR=<n>                       tests counted (always printed, last line of the count)
#   PF_DENOMINATOR <nonce> <n>            only when PF_EVIDENCE_NONCE is set (the worker sets it per run)
#   PF_EVIDENCE <nonce> {"tests":{"passed":P,"total":T,"floor":F}}
# The worker accepts a machine line only with the nonce of its run, so text printed by a test or a page cannot forge it.
#
# Exit code: 0 only when the tests ran, T >= floor (PF_TESTS_FLOOR, default 1) and every counted test passed.
# A project with no tests FAILS (nothing checked and everything passed fail the same way).
#
# Which tests: PF_TEST_CMD if the host sets it, else the first of: package.json "test" script (npm test), pytest (pytest.ini, pyproject,
# setup.cfg or tests/), go.mod (go test), a Makefile "test" target. Counted from the output of node:test, jest, vitest, pytest and go test.
# Any other runner: the host sets PF_TEST_CMD to a command that prints `DENOMINATOR=<n>` (and optionally `PASSED=<n>`) itself.
#
# This file is in scripts/, a protected path: an agent cannot edit it, a human review must.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

FLOOR=${PF_TESTS_FLOOR:-1}
case "$FLOOR" in *[!0-9]* | "") echo "verify: PF_TESTS_FLOOR must be a whole number" >&2; exit 2 ;; esac
[ "$FLOOR" -ge 1 ] || FLOOR=1   # zero tests never passes, whatever the floor says

pick_cmd() {
  if [ -n "${PF_TEST_CMD:-}" ]; then printf '%s' "$PF_TEST_CMD"; return 0; fi
  if [ -f package.json ] && command -v node >/dev/null 2>&1 \
     && node -e 'const s=((require("./package.json").scripts)||{}).test;process.exit(s&&!/no test specified/.test(s)?0:1)' 2>/dev/null; then
    printf 'npm test'; return 0
  fi
  if [ -f pytest.ini ] || [ -f pyproject.toml ] || [ -f setup.cfg ] || [ -d tests ]; then
    if command -v python3 >/dev/null 2>&1 && python3 -c 'import pytest' >/dev/null 2>&1; then printf 'python3 -m pytest -q -p no:cacheprovider'; return 0; fi
  fi
  if [ -f go.mod ] && command -v go >/dev/null 2>&1; then printf 'go test ./... -v'; return 0; fi
  if [ -f Makefile ] && grep -Eq '^test:' Makefile; then printf 'make test'; return 0; fi
  return 1
}

# count_tests <output file> <exit code> -> sets PASSED and TOTAL (TOTAL=0 when the output cannot be counted)
count_tests() {
  local f=$1 rc=$2 p t fl er
  PASSED=0; TOTAL=0
  # 1. a test command the HOST chose (PF_TEST_CMD) says it itself; output of the project's own tests is never trusted for this
  t=""
  [ -z "${PF_TEST_CMD:-}" ] || t=$(sed -nE 's/^DENOMINATOR=([0-9]+)$/\1/p' "$f" | tail -n 1)
  if [ -n "$t" ]; then
    p=$(sed -nE 's/^PASSED=([0-9]+)$/\1/p' "$f" | tail -n 1)
    TOTAL=$t
    if [ -n "$p" ]; then PASSED=$p; elif [ "$rc" -eq 0 ]; then PASSED=$t; fi
    return 0
  fi
  # 2. node:test (TAP and spec reporters)
  t=$(sed -nE 's/^(# |ℹ )tests ([0-9]+)$/\2/p' "$f" | tail -n 1)
  if [ -n "$t" ]; then
    TOTAL=$t
    PASSED=$(sed -nE 's/^(# |ℹ )pass ([0-9]+)$/\2/p' "$f" | tail -n 1)
    PASSED=${PASSED:-0}
    return 0
  fi
  # 3. jest
  if grep -Eq '^Tests:[[:space:]].*[0-9]+ total' "$f"; then
    TOTAL=$(sed -nE 's/^Tests:.* ([0-9]+) total.*/\1/p' "$f" | tail -n 1)
    PASSED=$(sed -nE 's/^Tests:.* ([0-9]+) passed.*/\1/p' "$f" | tail -n 1)
    PASSED=${PASSED:-0}
    return 0
  fi
  # 4. vitest
  if grep -Eq '^[[:space:]]*Tests[[:space:]]+.*\([0-9]+\)' "$f"; then
    TOTAL=$(sed -nE 's/^[[:space:]]*Tests[[:space:]]+.*\(([0-9]+)\).*/\1/p' "$f" | tail -n 1)
    PASSED=$(sed -nE 's/^[[:space:]]*Tests[[:space:]]+.*[^0-9]([0-9]+) passed.*/\1/p;s/^[[:space:]]*Tests[[:space:]]+([0-9]+) passed.*/\1/p' "$f" | tail -n 1)
    PASSED=${PASSED:-0}
    return 0
  fi
  # 5. pytest summary line ("12 passed, 1 skipped in 3s" / "2 failed, 10 passed in 1s"); skipped tests are not counted
  if grep -Eq '[0-9]+ (passed|failed|errors?)' "$f" && grep -Eq ' in [0-9.]+s' "$f"; then
    p=$(sed -nE '/ in [0-9.]+s/{s/(^|.*[^0-9])([0-9]+) passed.*/\2/p;}' "$f" | tail -n 1)
    fl=$(sed -nE '/ in [0-9.]+s/{s/(^|.*[^0-9])([0-9]+) failed.*/\2/p;}' "$f" | tail -n 1)
    er=$(sed -nE '/ in [0-9.]+s/{s/(^|.*[^0-9])([0-9]+) errors?.*/\2/p;}' "$f" | tail -n 1)
    PASSED=${p:-0}; TOTAL=$((${p:-0} + ${fl:-0} + ${er:-0}))
    return 0
  fi
  # 6. go test -v
  p=$(grep -Ec '^[[:space:]]*--- PASS' "$f"); fl=$(grep -Ec '^[[:space:]]*--- FAIL' "$f")
  if [ $((p + fl)) -gt 0 ]; then PASSED=$p; TOTAL=$((p + fl)); return 0; fi
  return 0
}

CMD=$(pick_cmd) || { echo "verify: FAIL no test command found (no test script, pytest, go test or make test). A project with no tests does not pass." >&2; echo "DENOMINATOR=0"; exit 1; }
OUT=$(mktemp "${TMPDIR:-/tmp}/pf-verify.XXXXXX") || exit 2
trap 'rm -f "$OUT"' EXIT
echo "verify: running: $CMD"
bash -c "$CMD" > "$OUT" 2>&1
RC=$?
tail -n 200 "$OUT"

PASSED=0; TOTAL=0
count_tests "$OUT" "$RC"
echo "DENOMINATOR=$TOTAL"
if [ -n "${PF_EVIDENCE_NONCE:-}" ]; then
  case "$PF_EVIDENCE_NONCE" in *[!A-Za-z0-9]* ) echo "verify: bad PF_EVIDENCE_NONCE" >&2; exit 2 ;; esac
  echo "PF_DENOMINATOR $PF_EVIDENCE_NONCE $TOTAL"
  echo "PF_EVIDENCE $PF_EVIDENCE_NONCE {\"tests\":{\"passed\":$PASSED,\"total\":$TOTAL,\"floor\":$FLOOR}}"
fi

if [ "$TOTAL" -lt 1 ]; then echo "verify: FAIL no tests were counted (vacuous): a green run that checked nothing is a failure" >&2; exit 1; fi
if [ "$TOTAL" -lt "$FLOOR" ]; then echo "verify: FAIL $TOTAL tests counted, floor is $FLOOR (vacuous)" >&2; exit 1; fi
if [ "$RC" -ne 0 ]; then echo "verify: FAIL the test command exited $RC (passed $PASSED of $TOTAL)" >&2; exit 1; fi
if [ "$PASSED" -lt "$TOTAL" ]; then echo "verify: FAIL passed $PASSED of $TOTAL" >&2; exit 1; fi
echo "verify: PASS passed $PASSED of $TOTAL (floor $FLOOR)"
