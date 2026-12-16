#!/usr/bin/env bash
# W11-B compile suite for the expert-tap package (gfx1201, SDK 0.3.0).
# 1) root compile of the new tap kernel from the patched file
# 2) g_ink_moe_topk root-compiled from pristine AND patched -> byte-identical proof
#    (the patch adds launches around it, it does not touch the kernel)
# 3) an untouched kernel adjacent to the kernel-def insertion point (g_ink_sconv_stat_c1024)
#    from pristine AND patched -> byte-identical proof
# 4) unrooted compile of the patched file: expect ONLY the documented mixed-entry-category
#    rejection, no STRUCTURE errors (whole-file structural signal, w8a ASSEMBLY pattern)
set -u
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11b-expert-tap
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=work/base.llm.loom
TAP=work/llm.expert-tap.loom
mkdir -p build/hsaco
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
  echo "[$label] exit=$rc hsaco=${hs:-none} log=$(grep -m1 -E 'error \[|COMPILE/REQUEST|status' build/${label}.log | cut -c1-140)"
}
echo "=== tap kernel (new) from patched file ==="
run tap-kernel "$TAP" g_ink_expert_tap build/hsaco/tap.hsaco 1800
echo "=== topk: pristine vs patched (expect byte-identical) ==="
run topk-pristine "$BASE" g_ink_moe_topk build/hsaco/topk-pristine.hsaco 1800
run topk-patched  "$TAP"  g_ink_moe_topk build/hsaco/topk-patched.hsaco 1800
echo "=== untouched kernel (w8a-pinned g_ink_sconv_stat_add_c2304): base vs tap (expect byte-identical) ==="
run sconvtadd-base "$BASE" g_ink_sconv_stat_add_c2304 build/hsaco/sconvtadd-base.hsaco 1800
run sconvtadd-tap  "$TAP"  g_ink_sconv_stat_add_c2304 build/hsaco/sconvtadd-tap.hsaco 1800
echo "=== unrooted patched file (expect mixed-entry-category rejection, NO STRUCTURE errors) ==="
run unrooted-tap "$TAP" - build/hsaco/unrooted-tap.hsaco 1800
echo "=== comparisons ==="
if cmp -s build/hsaco/topk-pristine.hsaco build/hsaco/topk-patched.hsaco; then
  echo "topk: IDENTICAL ($(sha256sum build/hsaco/topk-pristine.hsaco | cut -d' ' -f1))"
else
  echo "topk: DIFFER — investigate"
fi
if cmp -s build/hsaco/sconvtadd-base.hsaco build/hsaco/sconvtadd-tap.hsaco; then
  echo "sconvtadd: IDENTICAL ($(sha256sum build/hsaco/sconvtadd-base.hsaco | cut -d' ' -f1))"
else
  echo "sconvtadd: DIFFER — investigate"
fi
echo "w8a pin for combined-sconvt-stat-add: e56f9c34b8dbb655824e9e20b0766c9203e56c9599d0ba7aef58880dcb54a14e"
sha256sum build/hsaco/sconvtadd-base.hsaco 2>/dev/null
echo "unrooted errors: $(grep -c 'error \[' build/unrooted-tap.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/unrooted-tap.log 2>/dev/null || echo 0)"
grep -m2 'error \[' build/unrooted-tap.log 2>/dev/null | cut -c1-160
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="