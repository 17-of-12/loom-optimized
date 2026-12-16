#!/bin/bash
# compile-all.sh — W17-C gfx1201 compile sweep (SDK 0.3.0 loom-compile).
# Pattern copied from ../w14b-cov-rebuild/bin/compile-all.sh (166-root form).
#
#   base    <- ../w8a-combined/build/casper-deployed.w8a-combined.loom   (deployed 534f6e73, PRISTINE)
#   patched <- ./casper-deployed.w17c-hb.loom                            (this lane's H-B candidate)
#
# Every exported kernel root is compiled from both files; bin/parity.py requires equal exit
# codes/status and byte-identical .hsaco for every root except the four edited roots
# (build/expected_changed_roots.json, derived by bin/mkw17c.py).
#
# ROOT LIST — 166 roots: 136 unqualified `kernel.def export("k")` + 30 target-qualified
# (`kernel.def target(@rdna3|@rdna4) export("k")`). The earlier lanes (W11-A/W12-B/W13-B)
# compiled 136; the qualified subset was invisible to their grep. Both forms are extracted
# with awk here; the unqualified subset is cross-checked against W11-A's build/roots.txt and
# against the deployed 534f6e73 monolith.
#
# usage: bin/compile-all.sh            compile both sides (332 compiles)
#        bin/compile-all.sh --list     print the root list and the cross-checks, no compile
#        bin/compile-all.sh --verify   re-run the patcher (pins + round-trip) and parity
#                                      over whatever build/ already holds, no recompile
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w17c-hb-determinism
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
REF=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
BASE=$HERE/../w8a-combined/build/casper-deployed.w8a-combined.loom
PATCHED=$HERE/casper-deployed.w17c-hb.loom
BD=$HERE/build/base; PD=$HERE/build/patched
SWEEP=$HERE/build/sweep.log
ROOTS=$HERE/build/roots.txt
ROOTS_PLAIN=$HERE/build/roots_unqualified.txt

[ -x "$LC" ] || { echo "ABORT: $LC missing" >&2; exit 1; }
for f in "$BASE" "$PATCHED" "$REF"; do [ -f "$f" ] || { echo "ABORT: missing $f" >&2; exit 1; }; done

# every kernel name a file exports, qualified or not: take the quoted name of every op that
# starts a root definition. One root can carry several names (a qualified and an unqualified
# definition of the same kernel), hence the sort -u.
all_names() {
  awk '/^kernel\.def/ && match($0, /export\("[^"]*"\)/) {print substr($0, RSTART+8, RLENGTH-10)}' "$1" \
    | sort -u
}
plain_names() {
  grep -o '^kernel\.def export("[^"]*")' "$1" | sed 's/^kernel\.def export("//; s/")$//' | sort -u
}

mkdir -p "$BD" "$PD"
all_names "$BASE" > "$ROOTS"
all_names "$PATCHED" > "$ROOTS.all"
plain_names "$BASE" > "$ROOTS_PLAIN"

fail() { echo "ABORT: $*" >&2; exit 1; }
cmp -s "$ROOTS" "$ROOTS.all" || fail "root sets of base and patched differ"
cmp -s "$ROOTS_PLAIN" "$HERE/../w11a-determinism-a/build/roots.txt" \
  || fail "unqualified roots of base differ from W11-A's build/roots.txt"
cmp -s "$ROOTS_PLAIN" <(plain_names "$REF") \
  || fail "unqualified roots of base differ from the deployed 534f6e73 monolith"
[ "${1:-}" = "--list" ] && { echo "roots: $(wc -l < "$ROOTS") total, $(wc -l < "$ROOTS_PLAIN") unqualified"; exit 0; }

if [ "${1:-}" = "--verify" ]; then
  before=$(sha256sum "$PATCHED" | cut -d' ' -f1)
  python3 "$HERE/bin/mkw17c.py" || exit 1
  after=$(sha256sum "$PATCHED" | cut -d' ' -f1)
  [ "$before" = "$after" ] || fail "artifact changed on re-render"
  python3 "$HERE/bin/parity.py"
  exit $?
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
rm -f "$ROOTS.all"
echo "sweep done: $(wc -l < "$SWEEP") lines" >> "$SWEEP"
tail -2 "$SWEEP"
