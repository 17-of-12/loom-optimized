#!/usr/bin/env bash
# W18-C compile gate (venus, SDK 0.3.0, gfx1201) for the f16 twin of 534f6e73.
# Proof structure:
#  1) harness validation: fp8-form sconvt_dyn from 534f6e73 reproduces the recorded
#     w7b-d hsaco (e56f9c34...)
#  2) all 12 reverted kernels root-compile from the twin in f16 form
#  3) untouched-kernel codegen stability: 534f6e73 vs twin -> byte-identical hsaco,
#     and equal to the recorded 10e2ef11... (W18-D a-sconvtadd)
#  4) the kl-patch capture kernel from the patched twin == W18-D's b-klcapture (21fb8573...)
#  5) unrooted twin: only the documented mixed-entry-category rejection
set -u
HERE=/home/user/projects/loom-optimized/tmp/w18c-fp8-twin
BASE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
TWIN=$HERE/build/twin-f16-llm.loom
PATCHED=$HERE/build/pkg-kl-C/program/llm.loom
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
mkdir -p "$HERE/build/hsaco"
cd "$HERE"
run() { # <label> <file> <root|-> <out.hsaco> <timeout_s>
  local label=$1 file=$2 root=$3 out=$4 tmo=$5 rc
  if [ "$root" = "-" ]; then
    timeout "$tmo" $LC "$file" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --output="$out" \
      > "build/${label}.log" 2>&1
  else
    timeout "$tmo" $LC "$file" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$root" \
      --output="$out" --compile-report=details --compile-report-output="build/${label}.report.json" \
      > "build/${label}.log" 2>&1
  fi
  rc=$?
  local hs=""
  [ -f "$out" ] && hs=$(sha256sum "$out" | cut -d' ' -f1)
  echo "[$label] exit=$rc hsaco=${hs:-none} log=$(grep -m1 -E 'error \[|COMPILE/REQUEST|status' "build/${label}.log" | cut -c1-110)"
}
echo "=== 1) harness validation: fp8 sconvt_dyn from 534f6e73 == recorded w7b-d ==="
run c-harness-sconvt-fp8 "$BASE" g_ink_sconvt_dyn_kv_prep_store build/hsaco/c-harness-sconvt-fp8.hsaco 1200
echo "=== 2) the 12 reverted kernels, f16 form, from the twin ==="
run c-twin-sconv1-w        "$TWIN" g_ink_sconv1_dyn_kv_prep_store   build/hsaco/c-twin-sconv1-w.hsaco 1200
run c-twin-sconvt-w        "$TWIN" g_ink_sconvt_dyn_kv_prep_store   build/hsaco/c-twin-sconvt-w.hsaco 1200
run c-twin-kvprep-w        "$TWIN" g_ink_kv_prep_store              build/hsaco/c-twin-kvprep-w.hsaco 1200
run c-twin-kvprep-lv-w     "$TWIN" g_ink_kv_prep_store_lv           build/hsaco/c-twin-kvprep-lv-w.hsaco 1200
run c-twin-attn-split      "$TWIN" g_ink_attn_split                 build/hsaco/c-twin-attn-split.hsaco 1200
run c-twin-attn-span       "$TWIN" g_ink_attn_split_span            build/hsaco/c-twin-attn-span.hsaco 1200
run c-twin-attn-span-l1    "$TWIN" g_ink_attn_split_span_l1         build/hsaco/c-twin-attn-span-l1.hsaco 1200
run c-twin-g16-listed      "$TWIN" g16_ink_attn_split_listed        build/hsaco/c-twin-g16-listed.hsaco 1200
run c-twin-flash-ts2       "$TWIN" g_ink_attention_flash2_ts2       build/hsaco/c-twin-flash-ts2.hsaco 1200
run c-twin-flash-ts2r4     "$TWIN" g_ink_attention_flash2_ts2_rdna4 build/hsaco/c-twin-flash-ts2r4.hsaco 1200
run c-twin-flash-part      "$TWIN" g_ink_attention_flash2_partial   build/hsaco/c-twin-flash-part.hsaco 1200
run c-twin-flash-partr4    "$TWIN" g_ink_attention_flash2_partial_rdna4 build/hsaco/c-twin-flash-partr4.hsaco 1200
echo "=== 3) untouched-kernel stability: 534f6e73 vs twin ==="
run c-stab-base  "$BASE" g_ink_sconvt_stat_add_c2304 build/hsaco/c-stab-base.hsaco 1200
run c-stab-twin  "$TWIN" g_ink_sconvt_stat_add_c2304 build/hsaco/c-stab-twin.hsaco 1200
echo "=== 4) kl-patch capture kernel from the patched twin ==="
run c-klcapture-twin "$PATCHED" g_logits_capture build/hsaco/c-klcapture-twin.hsaco 1200
echo "=== 5) unrooted twin (expect documented mixed-entry-category rejection only) ==="
run c-unrooted "$TWIN" - build/hsaco/c-unrooted.hsaco 1200
echo "=== comparisons ==="
cmp3() { if cmp -s "build/hsaco/$1" "build/hsaco/$2"; then echo "$1 == $2: IDENTICAL ($(sha256sum "build/hsaco/$1" | cut -d' ' -f1))"; else echo "$1 vs $2: DIFFER"; fi; }
echo "harness vs recorded w7b-d e56f9c34...:" 
sha256sum build/hsaco/c-harness-sconvt-fp8.hsaco 2>/dev/null | cut -d' ' -f1
cmp3 c-stab-base c-stab-twin
echo "stab vs recorded W18-D 10e2ef11...:"
sha256sum build/hsaco/c-stab-base.hsaco 2>/dev/null | cut -d' ' -f1
echo "klcapture vs W18-D b-klcapture 21fb8573...:"
sha256sum build/hsaco/c-klcapture-twin.hsaco 2>/dev/null | cut -d' ' -f1
if cmp -s build/hsaco/c-klcapture-twin.hsaco /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/build/hsaco/b-klcapture.hsaco; then
  echo "klcapture-twin == W18-D b-klcapture: IDENTICAL"
else
  echo "klcapture-twin vs W18-D b-klcapture: DIFFER"
fi
echo "unrooted errors: $(grep -c 'error \[' build/c-unrooted.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/c-unrooted.log 2>/dev/null || echo 0)"
grep -m2 'error \[' build/c-unrooted.log 2>/dev/null | cut -c1-160
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="