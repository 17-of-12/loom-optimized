#!/bin/bash
# compile-all.sh — W13-B compile sweep (SDK 0.3.0 loom-compile), control program.
#
#   build/base    <- tmp/w10a-deploy/control.loom                       (deployed, ebe653e0…)
#   build/exact   <- w13b-cov-hostloom/casper-deployed.w13b-control-cov-exact.loom
#   build/dual    <- w13b-cov-hostloom/casper-deployed.w13b-control-cov-dual.loom
#
# Two formats per func.def root, because the VM artifact and the AMDGPU hsaco come from
# different passes:
#   r@<root>  --format=vm                        (VM module — what loom-serve loads)
#   h@<root>  --target=amdgpu:gfx1201 --format=amdgpu-hsaco
#
# bin/parity.py then compares every artifact of each variant against the base.
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w13b-cov-hostloom
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
BASE=/home/user/projects/loom-optimized/tmp/w10a-deploy/control.loom
BASE_PIN=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633

[ -f "$BASE" ] || { echo "ABORT: missing $BASE" >&2; exit 1; }
[ "$(sha256sum "$BASE" | cut -d' ' -f1)" = "$BASE_PIN" ] || {
  echo "ABORT: $BASE is not the pinned ebe653e0… control program" >&2; exit 1; }
for v in exact dual; do
  [ -f "$HERE/casper-deployed.w13b-control-cov-$v.loom" ] || {
    echo "ABORT: run mkw13b.py first (missing casper-deployed.w13b-control-cov-$v.loom)" >&2
    exit 1; }
done

ROOTS=$HERE/build/roots.txt
SWEEP=$HERE/build/sweep.log
mkdir -p "$HERE/build" "$HERE/build/base" "$HERE/build/exact" "$HERE/build/dual"
grep -o '^func\.def[^(]*@[A-Za-z0-9_]*' "$BASE" | sed 's/.*@//' | sort -u > "$ROOTS"
if [ "$(grep -o '^func\.def[^(]*@[A-Za-z0-9_]*' "$BASE" | wc -l)" != "$(wc -l < "$ROOTS")" ]; then
  echo "ABORT: duplicate func.def names in $BASE" >&2; exit 1
fi
for v in exact dual; do
  [ "$(grep -o '^func\.def[^(]*@[A-Za-z0-9_]*' "$HERE/casper-deployed.w13b-control-cov-$v.loom" \
        | sed 's/.*@//' | sort -u | wc -l)" = "$(wc -l < "$ROOTS")" ] || {
    echo "ABORT: the $v variant changes the set of func.def roots" >&2; exit 1; }
done

: > "$SWEEP"
compile_one() {           # compile_one <label> <source> <outdir> <root>
  local label=$1 src=$2 out=$3 r=$4
  timeout 300 "$LC" "$src" --format=vm --root="@$r" --output="$out/r@$r.bin" \
      --compile-report=details --compile-report-output="$out/r@$r.json" \
      > "$out/r@$r.log" 2>&1
  echo "$label r@$r exit=$?" >> "$SWEEP"
  timeout 300 "$LC" "$src" --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root="@$r" \
      --output="$out/h@$r.bin" --compile-report=details \
      --compile-report-output="$out/h@$r.json" > "$out/h@$r.log" 2>&1
  echo "$label h@$r exit=$?" >> "$SWEEP"
}

while read -r r; do
  compile_one base    "$BASE"                                        "$HERE/build/base"  "$r"
  compile_one exact   "$HERE/casper-deployed.w13b-control-cov-exact.loom" "$HERE/build/exact" "$r"
  compile_one dual    "$HERE/casper-deployed.w13b-control-cov-dual.loom"  "$HERE/build/dual"  "$r"
done < "$ROOTS"

# Whole-module compiles (no --root): this is the artifact loom-serve loads, so its bytes
# are the strongest available signal that a patch changed exactly what it should.
for v in base exact dual; do
  src=$BASE
  [ "$v" = exact ] && src=$HERE/casper-deployed.w13b-control-cov-exact.loom
  [ "$v" = dual ] && src=$HERE/casper-deployed.w13b-control-cov-dual.loom
  timeout 600 "$LC" "$src" --format=vm --output="$HERE/build/$v/r@__module__.bin" \
      --compile-report=details --compile-report-output="$HERE/build/$v/r@__module__.json" \
      > "$HERE/build/$v/r@__module__.log" 2>&1
  echo "$v r@__module__ exit=$?" >> "$SWEEP"
  timeout 600 "$LC" "$src" --target=amdgpu:gfx1201 --format=amdgpu-hsaco \
      --output="$HERE/build/$v/h@__module__.bin" --compile-report=details \
      --compile-report-output="$HERE/build/$v/h@__module__.json" \
      > "$HERE/build/$v/h@__module__.log" 2>&1
  echo "$v h@__module__ exit=$?" >> "$SWEEP"
done
echo "sweep done: $(wc -l < "$SWEEP") lines" >> "$SWEEP"
tail -2 "$SWEEP"
