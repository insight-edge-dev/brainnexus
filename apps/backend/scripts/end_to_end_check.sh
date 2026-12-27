#!/usr/bin/env bash
# One client from its first record to what it learned, on a throwaway database with stand-in providers: no key, no money,
# nothing posted. Prints what is stored after every step and keeps it in .run/end-to-end-<time>.txt.
# Use from anywhere: bash apps/backend/scripts/end_to_end_check.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/../../.." && pwd)"
mkdir -p "$root/.run"
out="$root/.run/end-to-end-$(date +%Y%m%d-%H%M%S).txt"
native="$out"; command -v cygpath >/dev/null 2>&1 && native="$(cygpath -m "$out")"
rc=0
BN_EVIDENCE_FILE="$native" "$root/dev.sh" test backend src/brain_nexus/tests/test_m45_end_to_end.py || rc=$?
[ ! -f "$out" ] || cat "$out"
[ "$rc" = 0 ] && echo && echo "RESULT: every step was stored as expected. Kept in $out" || echo "RESULT: FAILED (exit $rc). What was stored until then: $out"
exit "$rc"
