#!/usr/bin/env bash
# run_all.sh — regenerate every record in this campaign, in dependency order.
#
#   bash plan/run_all.sh          # ~90 s, no card, no ROCm, no strix-play contact
#
# Order matters: the arm directories are built first (build_arms.py), the fallback storage
# variants are derived from them (storage_gate_variant.py), and the merge/compile check reads
# both.  The anchor census reads only the sources, so it can run anywhere.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/.."

fail=0
run() {
  echo
  echo "=== $* ==="
  python3 "$@" || { echo "FAILED: $*"; fail=1; }
}

run plan/anchor_census.py
run plan/build_arms.py
run plan/check_identity.py
run plan/storage_gate_variant.py
run plan/link_compile_verify.py
run plan/summarize.py

echo
echo "records:"
ls -1 records/
[ "$fail" -eq 0 ] && echo "ALL STEPS PASS" || echo "A STEP FAILED — see above"
exit "$fail"