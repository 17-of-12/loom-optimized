#!/usr/bin/env bash
# attnsib compile driver: stock / swa_v2p8 / swa_v2p16 / swa_v2badp8 /
# swa_v2badp16 for gfx1151 + gfx1201. Each compile: timeout 300.
# Failures are recorded, not fatal; the summary lists every result.
set -u
cd "$(dirname "$0")"
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
PROGS=(stock swa_v2p8 swa_v2p16 swa_v2badp8 swa_v2badp16)
TARGETS=(gfx1151 gfx1201)
FAILS=0
for p in "${PROGS[@]}"; do
  for t in "${TARGETS[@]}"; do
    out="${p}_swa_${t}.hsaco"
    rep="${p}_swa_${t}.report.json"
    echo "=== compile ${p} ${t} ==="
    if timeout 300 $LC "${p}.loom" --target=amdgpu:$t \
        --format=amdgpu-hsaco --root=@g_ink_attn_split_swa \
        --output="$out" --compile-report=details \
        --compile-report-output="$rep" > "compile-${p}-${t}.log" 2>&1; then
      echo "  OK"
    else
      echo "  COMPILE_FAILED (exit $?)"
      FAILS=$((FAILS+1))
    fi
  done
done
echo "compile fails: $FAILS"
exit $FAILS
