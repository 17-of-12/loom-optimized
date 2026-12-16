#!/usr/bin/env bash
# W15-A compile gate for the kl-patch-seq package K (gfx1201, SDK 0.3.0).
# Same proof structure as compile_tap.sh:
# 1) g_logits_capture (the patch's new kernel) root-compiles from the patched file
# 2) g_ink_swa_fork_copy_all pristine vs patched -> byte-identical (patch adds a
#    launch/config; it does not touch this kernel)
# 3) an untouched kernel adjacent to the insertion point, pristine vs patched
# 4) unrooted patched file: expect ONLY the documented mixed-entry-category
#    rejection, no STRUCTURE errors
set -u
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
cd "$LANE"
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/llm.loom
KL=/home/user/projects/loom-optimized/tmp/w15a/pkg-kl/program/llm.loom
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
echo "=== logits-capture kernel (new) from patched file ==="
run kl-capture-kernel "$KL" g_logits_capture build/hsaco/klcapture.hsaco 900
echo "=== fork_copy_all: pristine vs kl-patched (expect byte-identical) ==="
run kl-forkcopy-base "$BASE" g_ink_swa_fork_copy_all build/hsaco/kl-forkcopy-base.hsaco 900
run kl-forkcopy-kl   "$KL"   g_ink_swa_fork_copy_all build/hsaco/kl-forkcopy-kl.hsaco 900
echo "=== untouched kernel (insertion neighbour): base vs kl ==="
run kl-sconvtadd-base "$BASE" g_ink_sconvt_stat_add_c2304 build/hsaco/kl-sconvtadd-base.hsaco 900
run kl-sconvtadd-kl   "$KL"   g_ink_sconvt_stat_add_c2304 build/hsaco/kl-sconvtadd-kl.hsaco 900
echo "=== unrooted kl-patched file (expect mixed-entry-category rejection, NO STRUCTURE errors) ==="
run kl-unrooted "$KL" - build/hsaco/kl-unrooted.hsaco 900
echo "=== comparisons ==="
if cmp -s build/hsaco/kl-forkcopy-base.hsaco build/hsaco/kl-forkcopy-kl.hsaco; then
  echo "forkcopy_all: IDENTICAL ($(sha256sum build/hsaco/kl-forkcopy-base.hsaco | cut -d' ' -f1))"
else
  echo "forkcopy_all: DIFFER — investigate"
fi
if cmp -s build/hsaco/kl-sconvtadd-base.hsaco build/hsaco/kl-sconvtadd-kl.hsaco; then
  echo "sconvt_stat_add_c2304: IDENTICAL ($(sha256sum build/hsaco/kl-sconvtadd-base.hsaco | cut -d' ' -f1))"
else
  echo "sconvt_stat_add_c2304: DIFFER — investigate"
fi
echo "unrooted errors: $(grep -c 'error \[' build/kl-unrooted.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/kl-unrooted.log 2>/dev/null || echo 0)"
grep -m2 'error \[' build/kl-unrooted.log 2>/dev/null | cut -c1-160
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="