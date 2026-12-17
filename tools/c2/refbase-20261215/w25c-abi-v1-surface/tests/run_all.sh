#!/usr/bin/env bash
# W25-C: run every gate for the v1 epoch-ABI lane.
#
# Gates:
#   1. source pins (sha256 -c)
#   2. loom-test on sources/abi_v1.loom + tests/abi_v1_golden.loom (19 cases)
#   3. loom-test on sources/abi_v1.loom + SDK abi_v1_test.loom (2 cases)
#   4. C golden + property tests on the real sources/packing.c
#   5. loom-check round-trip parse of sources/control.loom and, when present,
#      patch/control.loom.patched
#
# Exits non-zero on the first failure. Logs land in records/.
set -euo pipefail

LANE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$LANE/sources"
TST="$LANE/tests"
REC="$LANE/records"
DATE="$(date -u +%Y%m%dT%H%M%SZ)"
LOADER=/home/austinsr/loom/glibc/ld-linux-x86-64.so.2
GLIBC_DIR=/home/austinsr/loom/glibc
VENV_BIN=/home/austinsr/loom-0.3.0/.venv/bin

run_venv() { # tool args...
  local tool="$1"; shift
  env LD_LIBRARY_PATH="$GLIBC_DIR" "$LOADER" --library-path "$GLIBC_DIR:$VENV_BIN" "$VENV_BIN/$tool" "$@"
}

echo "== [1/5] source pins"
(cd "$SRC" && sha256sum -c "$TST/source-pins.sha256")

echo "== [2/5] loom-test: golden module (abi_v1.loom + abi_v1_golden.loom)"
cat "$SRC/abi_v1.loom" "$TST/abi_v1_golden.loom" > /tmp/w25c-golden.loom
run_venv loom-test /tmp/w25c-golden.loom > "$REC/loom-test-golden-$DATE.log" 2>&1
tail -3 "$REC/loom-test-golden-$DATE.log"

echo "== [3/5] loom-test: SDK abi_v1_test.loom (decls dropped, defs come from abi_v1.loom)"
sed '/^func.decl @catalog/d; /^func.decl @packets/d' "$SRC/abi_v1_test.loom" > /tmp/w25c-sdk-cases.loom
cat "$SRC/abi_v1.loom" /tmp/w25c-sdk-cases.loom > /tmp/w25c-sdk.loom
run_venv loom-test /tmp/w25c-sdk.loom > "$REC/loom-test-sdk-$DATE.log" 2>&1
tail -3 "$REC/loom-test-sdk-$DATE.log"

echo "== [4/5] C golden + property tests on the real packing.c"
mkdir -p /tmp/w25c-build/loom/serve/service/text
cp "$SRC/packing.h" /tmp/w25c-build/loom/serve/service/text/packing.h
g++ -std=c++11 -O2 -Wall -I"$TST/shim" -I/tmp/w25c-build "$TST/packing_split_test.cc" "$SRC/packing.c" -o /tmp/w25c-build/packing_test
/tmp/w25c-build/packing_test > "$REC/packing-test-$DATE.log" 2>&1
tail -6 "$REC/packing-test-$DATE.log"

echo "== [5/5] loom-check verify (parse + verify): control.loom (and patched, if present)"
{ echo "// RUN: verify"; cat "$SRC/control.loom"; } > /tmp/w25c-verify-control.loom-test
run_venv loom-check /tmp/w25c-verify-control.loom-test > "$REC/loom-check-control-$DATE.log" 2>&1
tail -2 "$REC/loom-check-control-$DATE.log"
PATCHED="$LANE/patch/control.loom.patched"
if [[ -f "$PATCHED" ]]; then
  { echo "// RUN: verify"; cat "$PATCHED"; } > /tmp/w25c-verify-patched.loom-test
  run_venv loom-check /tmp/w25c-verify-patched.loom-test > "$REC/loom-check-patched-$DATE.log" 2>&1
  tail -2 "$REC/loom-check-patched-$DATE.log"
else
  echo "   (patch/control.loom.patched not present yet; gate 5a only)"
fi

# ---------------------------------------------------------------- summary record
golden_cases="$(grep -o '"case_count": *[0-9]*' "$REC/loom-test-golden-$DATE.log" | head -1 | grep -o '[0-9]*' || true)"
golden_passed="$(grep -o '"passed_count": *[0-9]*' "$REC/loom-test-golden-$DATE.log" | head -1 | grep -o '[0-9]*' || true)"
golden_failed="$(grep -o '"failed_sample_count": *[0-9]*' "$REC/loom-test-golden-$DATE.log" | head -1 | grep -o '[0-9]*' || true)"
sdk_cases="$(grep -o '"case_count": *[0-9]*' "$REC/loom-test-sdk-$DATE.log" | head -1 | grep -o '[0-9]*' || true)"
sdk_failed="$(grep -o '"failed_sample_count": *[0-9]*' "$REC/loom-test-sdk-$DATE.log" | head -1 | grep -o '[0-9]*' || true)"
cat > "$REC/w25c-abi-test-$DATE.json" <<EOF
{
  "lane": "w25c-abi-v1-surface",
  "generated_utc": "$DATE",
  "gates": {
    "source_pins": "pass",
    "loom_test_golden": {
      "log": "loom-test-golden-$DATE.log",
      "case_count": ${golden_cases:-null},
      "failed_sample_count": ${golden_failed:-0}
    },
    "loom_test_sdk": {
      "log": "loom-test-sdk-$DATE.log",
      "case_count": ${sdk_cases:-null},
      "failed_sample_count": ${sdk_failed:-0}
    },
    "packing_c_tests": {"log": "packing-test-$DATE.log"},
    "loom_check_control": {"log": "loom-check-control-$DATE.log", "mode": "verify"},
    "loom_check_patched": $( [[ -f "$PATCHED" ]] && echo "{\"log\": \"loom-check-patched-$DATE.log\", \"mode\": \"verify\"}" || echo "skipped" )
  },
  "pins": "sources/PINS.md"
}
EOF
echo "== records written to $REC (summary: w25c-abi-test-$DATE.json)"
