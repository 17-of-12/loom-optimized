#!/usr/bin/env bash
# W15-A compile suite for the records-tap package (gfx1201, SDK 0.3.0).
# Adapted from w11b-expert-tap/bin/compile_tap.sh (same proof structure):
# 1) root compile of the new tap kernel from the patched file
# 2) g_ink_swa_fork_copy_all root-compiled from pristine AND patched -> byte-identical
#    proof (the patch adds a launch after it; it does not touch the kernel)
# 3) an untouched kernel adjacent to the kernel-def insertion point (g_ink_sconv_stat_c1024)
#    from pristine AND patched -> byte-identical proof
# 4) unrooted compile of the patched file: expect ONLY the documented mixed-entry-category
#    rejection, no STRUCTURE errors (whole-file structural signal, w8a ASSEMBLY pattern)
set -u
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
cd "$LANE"
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/llm.loom
TAP=/home/user/projects/loom-optimized/tmp/w15a/pkg-t/program/llm.loom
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
run tap-kernel "$TAP" g_ink_records_tap build/hsaco/tap.hsaco 900
echo "=== fork_copy_all: pristine vs patched (expect byte-identical) ==="
run forkcopy-base  "$BASE" g_ink_swa_fork_copy_all build/hsaco/forkcopy-base.hsaco 900
run forkcopy-tap   "$TAP"  g_ink_swa_fork_copy_all build/hsaco/forkcopy-tap.hsaco 900
echo "=== untouched kernel (kernel-def insertion neighbour): base vs tap ==="
run sconvtadd-base "$BASE" g_ink_sconvt_stat_add_c2304 build/hsaco/sconvtadd-base.hsaco 900
run sconvtadd-tap  "$TAP"  g_ink_sconvt_stat_add_c2304 build/hsaco/sconvtadd-tap.hsaco 900
echo "=== unrooted patched file (expect mixed-entry-category rejection, NO STRUCTURE errors) ==="
run unrooted-tap "$TAP" - build/hsaco/unrooted-tap.hsaco 900
echo "=== comparisons ==="
if cmp -s build/hsaco/forkcopy-base.hsaco build/hsaco/forkcopy-tap.hsaco; then
  echo "forkcopy_all: IDENTICAL ($(sha256sum build/hsaco/forkcopy-base.hsaco | cut -d' ' -f1))"
else
  echo "forkcopy_all: DIFFER — investigate"
fi
if cmp -s build/hsaco/sconvtadd-base.hsaco build/hsaco/sconvtadd-tap.hsaco; then
  echo "sconvt_stat_add_c2304: IDENTICAL ($(sha256sum build/hsaco/sconvtadd-base.hsaco | cut -d' ' -f1))"
else
  echo "sconvt_stat_add_c2304: DIFFER — investigate"
fi
echo "unrooted errors: $(grep -c 'error \[' build/unrooted-tap.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/unrooted-tap.log 2>/dev/null || echo 0)"
grep -m2 'error \[' build/unrooted-tap.log 2>/dev/null | cut -c1-160
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="