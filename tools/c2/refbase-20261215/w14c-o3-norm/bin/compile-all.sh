#!/bin/bash
# compile-all.sh — W14-C gfx1201 compile sweep (SDK 0.3.0 loom-compile).
#
#   base    <- w8a-combined/build/casper-deployed.w8a-combined.loom (deployed 534f6e73, pristine)
#   patched <- w14c-o3-norm/casper-deployed.w14c-o3norm.loom         (this lane's artifact)
#
# Every base-exported kernel root is compiled from BOTH files; bin/parity.py requires equal
# exit codes/status and byte-identical .hsaco for every root — W14-C edits no existing kernel
# def body, so EXPECTED_CHANGED = {} (the 3 NEW roots are compiled from the patched file only
# and asserted absent from the base). Root list regenerated from the files and cross-checked:
# patched exports == base exports + {g_ink_rms_norm_q8_c3, g_ink_rms_norm_q8_c3w, g_ink_rms_norm_q8_p3}.
# Unrooted baselines: the documented mixed-entry-categories rejection must match (no STRUCTURE
# diagnostics) — W8-A's catcher for zero-context/mid-body insertions.
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w14c-o3-norm
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
PATCHED=$HERE/casper-deployed.w14c-o3norm.loom
BD=$HERE/build/base; PD=$HERE/build/patched; NPD=$HERE/build/new
SWEEP=$HERE/build/sweep.log
ROOTS=$HERE/build/roots.txt
NEWROOTS="g_ink_rms_norm_q8_c3 g_ink_rms_norm_q8_c3w g_ink_rms_norm_q8_p3"

mkdir -p "$BD" "$PD" "$NPD"
grep -o '^kernel\.def export("[^"]*")' "$BASE" | sed 's/^kernel\.def export("//; s/")$//' | sort > "$ROOTS"
n_base=$(wc -l < "$ROOTS")
[ "$n_base" = 136 ] || { echo "ABORT: base export count $n_base != 136" >&2; exit 1; }
# patched export set = base + exactly the 3 new roots
grep -o '^kernel\.def export("[^"]*")' "$PATCHED" | sed 's/^kernel\.def export("//; s/")$//' | sort > "$HERE/build/roots_patched.txt"
for r in $NEWROOTS; do
  grep -qx "$r" "$HERE/build/roots_patched.txt" || { echo "ABORT: new root $r missing from patched exports" >&2; exit 1; }
  grep -qx "$r" "$ROOTS" && { echo "ABORT: new root $r unexpectedly in base exports" >&2; exit 1; }
done
sorted_base_new=$( { cat "$ROOTS"; for r in $NEWROOTS; do echo "$r"; done; } | LC_ALL=C sort )
extra=$(comm -13 <(echo "$sorted_base_new") <(LC_ALL=C sort "$HERE/build/roots_patched.txt"))
[ -z "$extra" ] || { echo "ABORT: patched exports contain roots beyond base+3: $extra" >&2; exit 1; }
# W12-B cross-check: the 136 base roots are the same set W11-A/W12-B swept
if [ -f "$HERE/../w12b-cov-programside/build/roots.txt" ]; then
  cmp -s "$ROOTS" "$HERE/../w12b-cov-programside/build/roots.txt" \
    || { echo "ABORT: base root list differs from W12-B's" >&2; exit 1; }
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
# the 3 new roots, patched file only
for k in $NEWROOTS; do
  timeout 300 "$LC" "$PATCHED" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$k" \
    --output="$NPD/$k.hsaco" --compile-report=details \
    --compile-report-output="$NPD/$k.report.json" > "$NPD/$k.log" 2>&1
  echo "new $k exit=$?" >> "$SWEEP"
done
# unrooted baselines (expect the documented mixed-entry-categories rejection, NOT structure errors)
for tag in base patched; do
  src=$BASE; out=$BD; [ $tag = patched ] && { src=$PATCHED; out=$PD; }
  timeout 900 "$LC" "$src" --target=amdgpu:gfx1201 --format=amdgpu-hsaco \
    --output="$out/unrooted.hsaco" > "$out/unrooted.log" 2>&1
  echo "unrooted $tag exit=$?" >> "$SWEEP"
done
echo "sweep done: $(wc -l < "$SWEEP") lines" >> "$SWEEP"
tail -3 "$SWEEP"