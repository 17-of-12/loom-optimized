#!/usr/bin/env bash
# w22d-compile-receipts.sh — regenerate honest compile receipts for the W22-D gates (venus,
# SDK 0.3.0, gfx1201). The earlier gate run wrote the hsaco binaries but left the success logs
# empty (loom-compile is silent on success); this re-runs each rooted compile, records the
# command + exit + output hsaco sha, and asserts the sha against the expected value. Fail
# closed: any exit != 0 or sha mismatch is a named error.
#
# Gates (matching records/w22d-inputs-20261217.json compile_gates):
#   cap-pkg-armD / cap-pkg-oldfp8 / cap-pkg-oldf16 : g_logits_capture rooted from each
#     patched package llm -> must be 21fb8573... (the W20-D capture kernel)
#   spanl1-armD : g_ink_attn_split_span_l1 rooted from the arm-D unpatched source
#     (534f6e73 + twin span_l1 def) -> clean compile
#   kvprep-Pf16 : g_ink_kv_prep_store rooted from the reconstructed P' -> clean compile
set -u
T=/home/user/projects/loom-optimized/tmp/w22d-kl-followup
EV=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22d-kl-followup/evidence
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
CAP_SHA=21fb8573677068db316bcad06910429da20f2844e20e7f7fcd2183656f145409
SPANL1_SHA=1f52c96ba31ba8fbcec333f85668b12f466da1df210326211f50c271b267a44a
KVPREP_SHA=a3e49e9b6bb3697f763714546bd71fda6a6ba265590751c881c60d50fcb2ed93
mkdir -p "$T/hsaco-receipts"
rc_all=0

run() { # <label> <file> <root> <expected-sha|-> <out.hsaco> <tmo>
  local label=$1 file=$2 root=$3 expect=$4 out=$5 tmo=$6 rc hs
  local log="$EV/$label.log"
  echo "loom-compile $file --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@$root --output=$out" > "$log"
  timeout "$tmo" "$LC" "$file" --target=amdgpu:gfx1201 --format=amdgpu-hsaco \
    --root="@$root" --output="$out" --compile-report=details \
    --compile-report-output="$T/hsaco-receipts/$label.report.json" >> "$log" 2>&1
  rc=$?
  hs=$( [ -f "$out" ] && sha256sum "$out" | cut -d' ' -f1 || echo none )
  echo "exit=$rc hsaco=$hs" >> "$log"
  if [ "$rc" != 0 ]; then echo "FAIL-CLOSED: $label compile exit=$rc"; rc_all=1; return; fi
  if [ "$expect" != "-" ] && [ "$hs" != "$expect" ]; then
    echo "FAIL-CLOSED: $label hsaco $hs != expected $expect"; echo "expected=$expect" >> "$log"; rc_all=1; return
  fi
  echo "OK $label exit=0 hsaco=${hs:0:16}"
}

echo "=== capture kernels (must all be $CAP_SHA) ==="
run cap-pkg-armD   "$T/pkg-armD/program/llm.loom"   g_logits_capture "$CAP_SHA" "$T/hsaco-receipts/cap-pkg-armD.hsaco"   900
run cap-pkg-oldfp8 "$T/pkg-oldfp8/program/llm.loom" g_logits_capture "$CAP_SHA" "$T/hsaco-receipts/cap-pkg-oldfp8.hsaco" 900
run cap-pkg-oldf16 "$T/pkg-oldf16/program/llm.loom" g_logits_capture "$CAP_SHA" "$T/hsaco-receipts/cap-pkg-oldf16.hsaco" 900
echo "=== arm-D reader-def-revert: twin-form span_l1 on the fp8 program (clean compile) ==="
run spanl1-armD "$T/armD-llm.loom" g_ink_attn_split_span_l1 "$SPANL1_SHA" "$T/hsaco-receipts/spanl1-armD.hsaco" 900
echo "=== reconstructed P' f16: kv_prep_store (clean compile) ==="
run kvprep-Pf16 "$T/P-f16-reconstructed.loom" g_ink_kv_prep_store "$KVPREP_SHA" "$T/hsaco-receipts/kvprep-Pf16.hsaco" 900

echo
if [ "$rc_all" = 0 ]; then echo "COMPILE-RECEIPTS PASS"; else echo "COMPILE-RECEIPTS FAIL"; fi
exit "$rc_all"