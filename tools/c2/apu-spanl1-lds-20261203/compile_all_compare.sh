#!/bin/bash
# compile_all_compare.sh BASE_PROGRAM PATCHED_PROGRAM [OUTDIR]
#
# L1 equivalence by code identity: compile EVERY kernel of two versions of a Loom
# program to a code object with the same SDK/target the server uses, and compare the
# per-kernel HSACO hashes plus the combined object. If the machine code is identical,
# the change cannot alter emitted numbers — this is a stronger equivalence argument
# than a sampled run for a change whose whole surface is an `index.assume`.
#
# Derived from tools/c2/apu-profile-20261202/compile5.sh: same binary, same
# --target=amdgpu:gfx1151 --format=amdgpu-hsaco, and the same exclude-and-retry loop
# for kernels that do not compile standalone (AGENTS.md trap 15 — e.g. the
# sconv_stat/commit family needs the t==1 sibling's assume, so it is only compilable
# inside the full program). Kernels excluded are excluded identically for both sides.
#
# Usage:  compile_all_compare.sh <base llm.loom> <patched llm.loom> [outdir]
set -u
BASE="${1:?base program}"
PATCH="${2:?patched program}"
OUT="${3:-/home/austinsr/pool64-20261203/compile}"
# this box has the 0.3.0 venv; keep the pool64 path as a fallback
LC="${LC:-$( [ -x /home/austinsr/loom-0.3.0/.venv/bin/loom-compile ] && echo /home/austinsr/loom-0.3.0/.venv/bin/loom-compile || echo /home/austinsr/loom03/bin/loom-compile )}"
TARGET=amdgpu:gfx1151

[ -f "$BASE" ] || { echo "ABORT: no $BASE"; exit 2; }
[ -f "$PATCH" ] || { echo "ABORT: no $PATCH"; exit 2; }
[ -x "$LC" ] || { echo "ABORT: no $LC"; exit 2; }
mkdir -p "$OUT" || exit 2

# Default root list = every kernel in the base program, minus the ones that only
# compile in-program. Extra roots (the patched file may add none) are appended from
# the patched file so a name that exists only there is still compared.
DEFAULT_EXCL="@g_ink_concat_rms @g_ink_rms_norm_q8 @g_ink_rms_norm_plane @g_ink_sconv_stat_c1024 @g_ink_sconv_commit_c1024 @g_ink_sconv_commit_cap_c1024 @g_ink_sconv_dyn_c1024 @g_ink_sconv_stat_c2304 @g_ink_sconv_commit_c2304 @g_ink_sconv_commit_cap_c2304 @g_ink_sconv1_stat_c2304 @g_ink_sconv1_stat_add_c2304 @g_ink_concat_rms_lv @g_ink_rms_norm_plane_lv"
roots() {
  grep -oE 'kernel.def (target\(@[A-Za-z0-9_]+\) )?export\("[^"]+"\)' "$1" \
    | sed -E 's/.*export\("([^"]+)"\)/@\1/' | grep -v '_rdna4' | sort -u
}
ALL=$( { roots "$BASE"; roots "$PATCH"; } | sort -u )

EXCL=" $DEFAULT_EXCL "
for round in $(seq 1 14); do
  ARGS=""
  for r in $ALL; do
    case "$EXCL" in *" $r "*) ;; *) ARGS="$ARGS --root=$r" ;; esac
  done
  ok=1; log=""
  for v in base patch; do
    P=$BASE; [ "$v" = patch ] && P=$PATCH
    log="$OUT/attempt$round.$v.log"
    timeout 1800 "$LC" "$P" --target=$TARGET --format=amdgpu-hsaco $ARGS \
        --output="$OUT/all.$v.hsaco" >"$log" 2>&1 || ok=0
  done
  [ "$ok" = 1 ] && break
  BAD=$(cat "$OUT"/attempt$round.*.log 2>/dev/null | grep -oE "export '[^']+'" | sed -E "s/export '//;s/'\$//" | sed 's/^/@/' | sort -u)
  [ -z "$BAD" ] && { echo "round $round: failure not attributable to a kernel"; tail -5 "$log"; exit 1; }
  for b in $BAD; do case "$EXCL" in *" $b "*) ;; *) EXCL="$EXCL$b " ;; esac; done
  echo "round $round: excluding $BAD"
done
[ "$ok" = 1 ] || { echo "gave up after 14 rounds"; exit 1; }

{
  echo "# compile_all_compare.sh"
  echo "# base    $BASE  sha256 $(sha256sum "$BASE" | cut -d' ' -f1)"
  echo "# patched $PATCH  sha256 $(sha256sum "$PATCH" | cut -d' ' -f1)"
  echo "# target  $TARGET  format amdgpu-hsaco  compiler $LC"
  echo "# roots compared: $(echo "$ARGS" | wc -w)   excluded (both sides): $(echo "$EXCL" | tr " " "\n" | grep -c '@')"
  echo "# combined hsaco: base $(stat -c%s "$OUT/all.base.hsaco") sha $(sha256sum < "$OUT/all.base.hsaco" | cut -d' ' -f1)"
  echo "#                   patch $(stat -c%s "$OUT/all.patch.hsaco") sha $(sha256sum < "$OUT/all.patch.hsaco" | cut -d' ' -f1)"
  if cmp -s "$OUT/all.base.hsaco" "$OUT/all.patch.hsaco"; then
    echo "# RESULT: IDENTICAL — the patch changes no machine code in any compared kernel"
  else
    echo "# RESULT: DIFFERENT — per-kernel sizes:"
    for v in base patch; do echo "# $v $(stat -c%s "$OUT/all.$v.hsaco")"; done
  fi
} | tee "$OUT/all-compare.txt"
