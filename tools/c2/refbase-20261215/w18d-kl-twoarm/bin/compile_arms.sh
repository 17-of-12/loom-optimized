#!/usr/bin/env bash
# compile_arms.sh — W18-D compile gate for BOTH kl-patched arms (venus, SDK 0.3.0, gfx1201).
# Same proof structure as W15-A bin/compile_kl.sh (which covered arm B only):
# 1) g_logits_capture (the patch's new kernel) root-compiles from EACH patched file
# 2) g_ink_swa_fork_copy_all pristine vs patched -> byte-identical (patch adds a launch only)
# 3) an untouched kernel adjacent to the insertion point, pristine vs patched
# 4) unrooted patched file: expect ONLY the documented mixed-entry-category rejection
set -u
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm
W18=/home/user/projects/loom-optimized/tmp/w18d-20261217
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tmp/w15a/pkg-base/program/llm.loom  # 534f6e73
KA=$W18/pkg-kl-A/program/llm.loom   # 113c95b7 + kl patch
KB=$W18/pkg-kl-B/program/llm.loom   # 534f6e73 + kl patch
mkdir -p "$LANE/build/hsaco"
cd "$LANE"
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
  echo "[$label] exit=$rc hsaco=${hs:-none}"
}
echo "=== arm A (113c95b7): logits-capture kernel (new) from patched file ==="
run a-klcapture-kernel "$KA" g_logits_capture build/hsaco/a-klcapture.hsaco 1200
echo "=== arm A: fork_copy_all pristine(113c95b7=BASE? no: base is 534f6e73) ==="
# NOTE: BASE is 534f6e73. For arm A the pristine neighbour is the 113c95b7 file itself.
A_SRC=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/step0-pristine.loom
run a-forkcopy-base "$A_SRC" g_ink_swa_fork_copy_all build/hsaco/a-forkcopy-base.hsaco 1200
run a-forkcopy-kl   "$KA"   g_ink_swa_fork_copy_all build/hsaco/a-forkcopy-kl.hsaco 1200
echo "=== arm A: untouched kernel (insertion neighbour) base vs kl ==="
run a-sconvtadd-base "$A_SRC" g_ink_sconvt_stat_add_c2304 build/hsaco/a-sconvtadd-base.hsaco 1200
run a-sconvtadd-kl   "$KA"   g_ink_sconvt_stat_add_c2304 build/hsaco/a-sconvtadd-kl.hsaco 1200
echo "=== arm A: unrooted patched file (expect mixed-entry-category rejection only) ==="
run a-unrooted "$KA" - build/hsaco/a-unrooted.hsaco 1200
echo "=== arm B re-proof (534f6e73): capture kernel from the d2edf75-patched file ==="
run b-klcapture-kernel "$KB" g_logits_capture build/hsaco/b-klcapture.hsaco 1200
run b-forkcopy-base "$BASE" g_ink_swa_fork_copy_all build/hsaco/b-forkcopy-base.hsaco 1200
run b-forkcopy-kl   "$KB"   g_ink_swa_fork_copy_all build/hsaco/b-forkcopy-kl.hsaco 1200
echo "=== comparisons ==="
for pair in "a-forkcopy-base a-forkcopy-kl" "a-sconvtadd-base a-sconvtadd-kl" "b-forkcopy-base b-forkcopy-kl"; do
  set -- $pair
  if cmp -s "build/hsaco/$1.hsaco" "build/hsaco/$2.hsaco"; then
    echo "$1 == $2: IDENTICAL ($(sha256sum "build/hsaco/$1.hsaco" | cut -d' ' -f1))"
  else
    echo "$1 vs $2: DIFFER — investigate"
  fi
done
echo "arm B capture kernel vs W15-A served klcapture.hsaco:"
if cmp -s build/hsaco/b-klcapture.hsaco /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/build/hsaco/klcapture.hsaco; then
  echo "  IDENTICAL ($(sha256sum build/hsaco/b-klcapture.hsaco | cut -d' ' -f1)) — comment-only patcher delta emits the same kernel"
else
  echo "  DIFFER — inspect (expected identical: d2edf75 changed a comment only)"
fi
echo "unrooted arm A errors: $(grep -c 'error \[' build/a-unrooted.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/a-unrooted.log 2>/dev/null || echo 0)"
grep -m2 'error \[' build/a-unrooted.log 2>/dev/null | cut -c1-160
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
