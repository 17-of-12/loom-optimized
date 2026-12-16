#!/usr/bin/env bash
# W15-B compile suite for the origins-tap package (gfx1201, SDK 0.3.0 /home/austinsr/loom-0.3.0).
#   1) root compile of the new g_ink_origins_tap kernel from the patched file
#   2) g_ink_copy_buf root-compiled from the pinned base AND from the patched file
#      -> byte-identical proof (the kernel the tap kernel def was inserted above; the patch
#         adds a launch next to it, it does not touch it)
#   3) g_ink_moe_topk base vs patched -> byte-identical proof (the command body around it grew)
#   4) unrooted compile of the patched file: expect only the documented mixed-entry-category
#      rejection, and crucially NO STRUCTURE errors (the whole-file structural signal,
#      the W8-A / W11-B habit)
# Regenerate the work/*.loom files first: python3 bin/patch_origins_tap.py --check
set -u
cd "$(dirname "$(dirname "$(readlink -f "$0")")")" || exit 1
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
TAP=work/llm.origins-tap.loom
TMO=${COMPILE_TIMEOUT:-1800}
mkdir -p build/hsaco
[ -f "$TAP" ] || { echo "missing $TAP — run bin/patch_origins_tap.py"; exit 1; }

run() { # <label> <file> <root|-> <out.hsaco>
  local label=$1 file=$2 root=$3 out=$4 rc
  rm -f "$out"
  if [ "$root" = "-" ]; then
    timeout "$TMO" $LC "$file" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --output="$out" \
      > "build/${label}.log" 2>&1
  else
    timeout "$TMO" $LC "$file" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$root" \
      --output="$out" --compile-report=details --compile-report-output="build/${label}.report.json" \
      > "build/${label}.log" 2>&1
  fi
  rc=$?
  local hs=""
  [ -f "$out" ] && hs=$(sha256sum "$out" | cut -d' ' -f1)
  echo "[$label] exit=$rc hsaco=${hs:-none} $(wc -c < "$out" 2>/dev/null || echo 0)B :: $(grep -m1 -E 'error \[|STRUCTURE' "build/${label}.log" | cut -c1-160)"
}

echo "start $(date -u +%Y-%m-%dT%H:%M:%SZ)  target=amdgpu:gfx1201  sdk=$LC"
echo "=== 1. new tap kernel from the patched file ==="
run tap-kernel "$TAP" g_ink_origins_tap build/hsaco/origins-tap.hsaco
echo "=== 2/3. untouched kernels: pinned base vs patched (expect byte-identical) ==="
run copybuf-base    "$BASE" g_ink_copy_buf      build/hsaco/copybuf-base.hsaco
run copybuf-patched "$TAP"  g_ink_copy_buf      build/hsaco/copybuf-patched.hsaco
run topk-base       "$BASE" g_ink_moe_topk      build/hsaco/topk-base.hsaco
run topk-patched    "$TAP"  g_ink_moe_topk      build/hsaco/topk-patched.hsaco
echo "=== 4. unrooted patched file (expect mixed-entry-category rejection, no STRUCTURE) ==="
run unrooted-patched "$TAP" - build/hsaco/unrooted-patched.hsaco

echo "=== comparisons ==="
for pair in "copybuf build/hsaco/copybuf-base.hsaco build/hsaco/copybuf-patched.hsaco" \
            "topk    build/hsaco/topk-base.hsaco    build/hsaco/topk-patched.hsaco"; do
  set -- $pair
  if [ ! -s "$2" ] || [ ! -s "$3" ]; then
    echo "$1: MISSING HSACO"
  elif cmp -s "$2" "$3"; then
    echo "$1: IDENTICAL ($(sha256sum "$2" | cut -d' ' -f1))"
  else
    echo "$1: DIFFER — investigate"
  fi
done
echo "w8a pin g_ink_copy_buf (check against the copybuf-base hsaco):"
grep -rn "g_ink_copy_buf" /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/evidence/pins.json 2>/dev/null | cut -c1-200
echo "unrooted errors: $(grep -c 'error \[' build/unrooted-patched.log 2>/dev/null || echo 0); STRUCTURE: $(grep -c 'STRUCTURE' build/unrooted-patched.log 2>/dev/null || echo 0)"
echo "=== DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
