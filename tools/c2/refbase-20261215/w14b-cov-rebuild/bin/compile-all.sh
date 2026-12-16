#!/bin/bash
# compile-all.sh — W14-B gfx1201 compile sweep (SDK 0.3.0 loom-compile).
#
#   build/base    <- ../w11a-determinism-a/casper-deployed.w11a-det.loom  (the file W14-B patches)
#   build/patched <- ./casper-deployed.w14b-cov.loom                      (this lane's artifact)
#
# Every exported kernel root is compiled from both files; bin/parity.py requires equal exit
# codes/status and byte-identical .hsaco for every root except the roots the patch can affect
# (derived by bin/mkw14b.py: the edited kernel plus every kernel that calls an edited func.def).
#
# ROOT LIST — W14-B compiles 166 roots, W11-A/W12-B/W13-B compiled 136. 30 of the 166 kernel
# defs are target-qualified:
#     kernel.def target(@rdna3) export("g_ink_attention_flash2_swa")
#     kernel.def target(@rdna4) export("g_ink_attention_flash2_swa_rdna4")
# and the earlier lanes extracted names with `grep -o '^kernel\.def export("[^"]*")'`, which
# cannot see those 30 (15 @rdna3 + 15 @rdna4). Here both forms are extracted with awk; the
# unqualified subset is still cross-checked against W11-A's build/roots.txt and against the
# deployed 534f6e73 monolith, so "the patch moved or renamed a root" is still caught.
#
# usage: bin/compile-all.sh            compile both sides (writes build/, 332 compiles, ~55 s)
#        bin/compile-all.sh --list     print the root list and the two cross-checks, no compile
#        bin/compile-all.sh --verify   re-run the patcher (pins + patch round-trip) and parity
#                                      over whatever build/ already holds, no recompile
set -u
HERE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w14b-cov-rebuild
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
REF=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
BASE=$HERE/../w11a-determinism-a/casper-deployed.w11a-det.loom
PATCHED=$HERE/casper-deployed.w14b-cov.loom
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
  python3 "$HERE/bin/mkw14b.py" || exit 1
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
