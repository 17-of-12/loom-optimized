#!/bin/bash
# compile-all.sh — W11-A whole-monolith compile sweep, gfx1201, base vs patched.
# Every exported root is compiled from BOTH files; the sweep log records exit codes.
# Parity rule (bin/parity.py): a patched-only failure is a build fail; a root failing on
# BOTH with the same error codes is pre-existing target selection (W8-B canary precedent:
# @g_ink_attention_flash2_ts2, TARGET/052, fails identically on pristine).
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11a-determinism-a
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
PATCHED=$HERE/casper-deployed.w11a-det.loom
BD=$HERE/build/base; PD=$HERE/build/patched
mkdir -p "$BD" "$PD"
SWEEP=$HERE/build/sweep.log
: > "$SWEEP"
while read -r k; do
  for tag in base patched; do
    src=$BASE; out=$BD
    if [ "$tag" = patched ]; then src=$PATCHED; out=$PD; fi
    timeout 300 "$LC" "$src" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$k" \
      --output="$out/$k.hsaco" --compile-report=details \
      --compile-report-output="$out/$k.report.json" > "$out/$k.log" 2>&1
    rc=$?
    echo "$tag $k exit=$rc" | tee -a "$SWEEP"
  done
done < "$HERE/build/roots.txt"
echo "sweep done: $(wc -l < "$SWEEP") lines" | tee -a "$SWEEP"