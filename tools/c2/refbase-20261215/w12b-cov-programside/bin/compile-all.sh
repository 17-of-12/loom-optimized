#!/bin/bash
# compile-all.sh — W12-B gfx1201 compile sweep (SDK 0.3.0 loom-compile).
#
#   build/base    <- w11a-determinism-a/casper-deployed.w11a-det.loom   (the file W12-B patches)
#   build/patched <- w12b-cov-programside/casper-deployed.w12b-cov.loom (this lane's artifact)
#
# Every exported kernel root is compiled from both files; bin/parity.py requires equal exit
# codes/status and byte-identical .hsaco for every root EXCEPT the roots this patch edits.
# The root list is regenerated from the file and cross-checked against W11-A's build/roots.txt
# (both monoliths export the same 136 kernels; a mismatch means the patch moved a root).
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w12b-cov-programside
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
REF=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
BASE=$HERE/../w11a-determinism-a/casper-deployed.w11a-det.loom
PATCHED=$HERE/casper-deployed.w12b-cov.loom
BD=$HERE/build/base; PD=$HERE/build/patched
SWEEP=$HERE/build/sweep.log
ROOTS=$HERE/build/roots.txt

mkdir -p "$BD" "$PD"
grep -o '^kernel\.def export("[^"]*")' "$BASE" | sed 's/^kernel\.def export("//; s/")$//' | sort > "$ROOTS"
if ! cmp -s "$ROOTS" "$HERE/../w11a-determinism-a/build/roots.txt"; then
  echo "ABORT: root list rebuilt from casper-deployed.w11a-det.loom differs from W11-A's" >&2
  diff "$ROOTS" "$HERE/../w11a-determinism-a/build/roots.txt" | head >&2
  exit 1
fi
if ! cmp -s "$ROOTS" <(grep -o '^kernel\.def export("[^"]*")' "$REF" | sed 's/^kernel\.def export("//; s/")$//' | sort); then
  echo "ABORT: exported kernel set of the w11a monolith differs from the deployed 534f6e73" >&2
  exit 1
fi
: > "$SWEEP"
while read -r k; do
  for tag in base patched; do
    src=$BASE; out=$BD
    if [ "$tag" = patched ]; then src=$PATCHED; out=$PD; fi
    timeout 300 "$LC" "$src" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$k" \
      --output="$out/$k.hsaco" --compile-report=details \
      --compile-report-output="$out/$k.report.json" > "$out/$k.log" 2>&1
    echo "$tag $k exit=$?" >> "$SWEEP"
  done
done < "$ROOTS"
echo "sweep done: $(wc -l < "$SWEEP") lines" >> "$SWEEP"
tail -2 "$SWEEP"
