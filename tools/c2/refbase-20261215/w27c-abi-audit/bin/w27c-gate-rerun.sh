#!/usr/bin/env bash
# W27-C audit: re-run the W25-C 5-gate suite on venus WITHOUT the vendored-loader
# bridge (the shipped tests/run_all.sh hard-codes /home/austinsr/loom/glibc/, which
# does not exist on this host -> rc 127 at gate 2; recorded in run-all-as-shipped.log).
# Same gates, same inputs, direct tool invocation. Logs + JSON summary in records/.
set -uo pipefail

LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w25c-abi-v1-surface
AUD=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w27c-abi-audit
SRC="$LANE/sources"
TST="$LANE/tests"
REC="$AUD/records"
WORK="$AUD/work"
DATE="$(date -u +%Y%m%dT%H%M%SZ)"
VENV_BIN=/home/austinsr/loom-0.3.0/.venv/bin
export LD_LIBRARY_PATH="$VENV_BIN"

run_tool() { local tool="$1"; shift; timeout 600 "$VENV_BIN/$tool" "$@"; }

echo "== [1/5] source pins"
(cd "$SRC" && sha256sum -c "$TST/source-pins.sha256") | tee "$REC/w27c-gate1-$DATE.log"
g1=$?

echo "== [2/5] loom-test: golden module (abi_v1.loom + abi_v1_golden.loom, 19 cases)"
cat "$SRC/abi_v1.loom" "$TST/abi_v1_golden.loom" > "$WORK/w27c-golden.loom"
run_tool loom-test "$WORK/w27c-golden.loom" > "$REC/w27c-gate2-golden-$DATE.log" 2>&1
g2=$?
tail -3 "$REC/w27c-gate2-golden-$DATE.log"

echo "== [3/5] loom-test: SDK abi_v1_test.loom cases"
sed '/^func.decl @catalog/d; /^func.decl @packets/d' "$SRC/abi_v1_test.loom" > "$WORK/w27c-sdk-cases.loom"
cat "$SRC/abi_v1.loom" "$WORK/w27c-sdk-cases.loom" > "$WORK/w27c-sdk.loom"
run_tool loom-test "$WORK/w27c-sdk.loom" > "$REC/w27c-gate3-sdk-$DATE.log" 2>&1
g3=$?
tail -3 "$REC/w27c-gate3-sdk-$DATE.log"

echo "== [4/5] C golden + property tests on the real packing.c"
mkdir -p "$WORK/build/loom/serve/service/text"
cp "$SRC/packing.h" "$WORK/build/loom/serve/service/text/packing.h"
g++ -std=c++11 -O2 -Wall -I"$TST/shim" -I"$WORK/build" "$TST/packing_split_test.cc" "$SRC/packing.c" -o "$WORK/build/packing_test" 2> "$WORK/w27c-g4-compile.log"
g4c=$?
if [[ $g4c -eq 0 ]]; then
  timeout 300 "$WORK/build/packing_test" > "$REC/w27c-gate4-packing-$DATE.log" 2>&1
  g4=$?
else
  g4=$g4c
fi
tail -6 "$REC/w27c-gate4-packing-$DATE.log" 2>/dev/null || cat "$WORK/w27c-g4-compile.log"

echo "== [5/5] loom-check verify: control.loom + patched"
{ echo "// RUN: verify"; cat "$SRC/control.loom"; } > "$WORK/w27c-verify-control.loom-test"
run_tool loom-check "$WORK/w27c-verify-control.loom-test" > "$REC/w27c-gate5a-control-$DATE.log" 2>&1
g5a=$?
tail -2 "$REC/w27c-gate5a-control-$DATE.log"
{ echo "// RUN: verify"; cat "$LANE/patch/control.loom.patched"; } > "$WORK/w27c-verify-patched.loom-test"
run_tool loom-check "$WORK/w27c-verify-patched.loom-test" > "$REC/w27c-gate5b-patched-$DATE.log" 2>&1
g5b=$?
tail -2 "$REC/w27c-gate5b-patched-$DATE.log"

echo "== [negative control A] corrupted golden expectation must fail exactly one case"
# line 47 is the unique `value(3) : i64` (limit_2_catalog expected count 3 -> 4)
sed 's/check.literal value(3) : i64/check.literal value(4) : i64/' "$TST/abi_v1_golden.loom" > "$WORK/w27c-negA-golden.loom"
cat "$SRC/abi_v1.loom" "$WORK/w27c-negA-golden.loom" > "$WORK/w27c-negA.loom"
run_tool loom-test "$WORK/w27c-negA.loom" > "$REC/w27c-negA-$DATE.log" 2>&1
negA=$?
grep -E "passed|failed|FAILED|case" "$REC/w27c-negA-$DATE.log" | tail -3

echo "== [negative control B] corrupted C expectation must FAIL"
sed 's/CHECK(plan.token_count == 4096, "T1 token_count %zu", plan.token_count);/CHECK(plan.token_count == 4097, "T1 token_count %zu", plan.token_count);/' "$TST/packing_split_test.cc" > "$WORK/w27c-negB-test.cc"
g++ -std=c++11 -O2 -Wall -I"$TST/shim" -I"$WORK/build" "$WORK/w27c-negB-test.cc" "$SRC/packing.c" -o "$WORK/build/packing_test_negB" 2>> "$WORK/w27c-g4-compile.log"
timeout 300 "$WORK/build/packing_test_negB" > "$REC/w27c-negB-$DATE.log" 2>&1
negB=$?
grep -c "FAIL" "$REC/w27c-negB-$DATE.log" | sed 's/^/FAIL lines: /'

echo
echo "gate rc: 1=$g1 2=$g2 3=$g3 4=$g4 (compile $g4c) 5a=$g5a 5b=$g5b | negA rc=$negA (expect nonzero) negB rc=$negB (expect nonzero)"
if [[ $g1 -eq 0 && $g2 -eq 0 && $g3 -eq 0 && $g4 -eq 0 && $g5a -eq 0 && $g5b -eq 0 && $negA -ne 0 && $negB -ne 0 ]]; then
  echo "W27-C GATE RERUN: ALL PASS"
  verdict=pass
else
  echo "W27-C GATE RERUN: FAIL"
  verdict=fail
fi
cat > "$REC/w27c-gate-rerun-$DATE.json" <<EOF
{
  "lane": "w27c-abi-audit",
  "generated_utc": "$DATE",
  "host": "$(hostname)",
  "toolchain": "loom-0.3.0 venv direct (no glibc bridge; shipped run_all.sh rc=127 on this host)",
  "gates": {"pins": $g1, "loom_test_golden": $g2, "loom_test_sdk": $g3, "packing_c": $g4, "loom_check_control": $g5a, "loom_check_patched": $g5b},
  "negative_controls": {"corrupted_golden_rc": $negA, "corrupted_c_rc": $negB},
  "verdict": "$verdict"
}
EOF
echo "record: $REC/w27c-gate-rerun-$DATE.json"
