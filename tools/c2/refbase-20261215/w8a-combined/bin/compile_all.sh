#!/usr/bin/env bash
# W8-A compile suite for the combined candidate (gfx1201, SDK 0.3.0).
# 1) unrooted baseline: pristine vs combined (documented rejection class must match)
# 2) root compiles from the combined file: the 3 changed/new kernels + w7b's 2 relaunched kernels
# 3) an UNTOUCHED kernel compiled from pristine AND combined -> byte-identical hsaco proof
set -u
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
P=/home/user/projects/loom-optimized/tools/c2/refbase-20261215
PRISTINE=/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom
COMB=build/casper-deployed.w8a-combined.loom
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
  echo "[$label] exit=$rc hsaco=${hs:-none} log=$(grep -m1 -E 'error \[|COMPILE/REQUEST|status' build/${label}.log | cut -c1-120)"
}
echo "=== unrooted baselines (expect the documented mixed-entry-categories rejection, NOT structure errors) ==="
run unrooted-pristine "$PRISTINE" - build/hsaco/unrooted-pristine.hsaco 900
run unrooted-combined "$COMB"     - build/hsaco/unrooted-combined.hsaco 900
echo "=== root compiles from the COMBINED file ==="
run comb-attngrp8  "$COMB" g_ink_attngrp8_t4_q8_r1        build/hsaco/comb-attngrp8.hsaco 1800
run comb-fk1lite   "$COMB" g_ink_sconv_stat_add_c2304_t4  build/hsaco/comb-fk1lite.hsaco 1800
run comb-w7b-a     "$COMB" g_ink_sconvt_swa_kv_prep_store build/hsaco/comb-w7b-a.hsaco 1800
run comb-w7b-d     "$COMB" g_ink_sconvt_dyn_kv_prep_store build/hsaco/comb-w7b-d.hsaco 1800
echo "=== untouched-kernel codegen stability: pristine vs combined ==="
run pristine-sconvt-stat-add "$PRISTINE" g_ink_sconvt_stat_add_c2304 build/hsaco/pristine-sconvt-stat-add.hsaco 1800
run combined-sconvt-stat-add "$COMB"     g_ink_sconvt_stat_add_c2304 build/hsaco/combined-sconvt-stat-add.hsaco 1800
echo "=== expected lane artifact shas (from w4b/w6d/w7b BUILD.md) ==="
cat <<'PIN'
714f50f1fe66e42fcf186bf6caba543ebc897723b30462a8a58c8ca203e5f9c4  comb-attngrp8 (w4b build/attngrp8.hsaco)
85946d2df41e255917288d6b7d0e13dab7772883e37b38155810f684c552eec6  comb-fk1lite (w6d build/monolith_fk1lite.hsaco)
ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f  comb-w7b-a (w7b build/monolith_w7b_a.hsaco, == sconvt16 card-verified)
e56f9c34b8dbb655824e9e20b0766c9203e56c9599d0ba7aef58880dcb54a14e  comb-w7b-d (w7b build/monolith_w7b_d.hsaco)
PIN
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="