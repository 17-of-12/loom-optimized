#!/bin/bash
# compile-e.sh — compile arm E and record it in work/compile-e.log.
#
# Arm E changes four `kernel.def` lines (known.json:arm_a_target_by_export), so there
# are two kinds of E source:
#     e_<short>.llm   one kernel de-targeted            (patch_arm_e.py --kernel X)
#     e_generic.llm   all four de-targeted at once      (patch_arm_e.py)
# The question arm E answers -- "does target(@rdna3) change codegen?" -- is answered per
# root, so this script compiles every kernel from its single-kernel E source AND from the
# whole-family source, and checks the two ELFs agree.  Any disagreement would mean the
# attribute interacts across kernels in a program and the per-kernel arms are not
# composable, which is exactly what the single compile.sh invocations cannot show.
#
#   usage: compile-e.sh [--dry-run]        (needs work/compile.sh + the E sources)
set -u
cd "$(dirname "$0")"
CS=./compile.sh
GEN=e_generic.llm
PAIRS="ts2:g_ink_attention_flash2_ts2 swa:g_ink_attention_flash2_swa
       partial:g_ink_attention_flash2_partial partial_swa:g_ink_attention_flash2_partial_swa"

[[ -f $CS ]] || { echo "compile-e: no $CS" >&2; exit 2; }
[[ -f $GEN ]] || { echo "compile-e: no $GEN (run patch_arm_e.py first)" >&2; exit 2; }

if [[ "${1:-}" == "--dry-run" ]]; then
  echo "# compile-e.sh --dry-run: would compile, from each single-kernel E source and"
  echo "# from $GEN, the roots:"
  echo "$PAIRS" | tr -s ' \n' '\n' | sed -n 'n;p'
  exit 0
fi

{
  echo "# compile-e.log — $(date -u +%FT%TZ) via ./compile.sh (loom-compile 0.3.0,"
  echo "# target amdgpu:gfx1151, one root per invocation)"
  echo "# src(gen) $GEN sha256 $(sha256sum $GEN | cut -d' ' -f1)"
  missing=0
  for pair in $PAIRS; do
    short=${pair%%:*}; long=${pair#*:}
    src=e_${short}.llm
    if [[ -f $src ]]; then
      single=$(bash $CS "$src" "e_$short" "$long" 2>&1)
      sshash=$(sha256sum "e_$short.$long.hsaco" 2>/dev/null | cut -d' ' -f1)
    else
      single="absent"; sshash="-"; missing=1
    fi
    gen=$(bash $CS "$GEN" "gen_$short" "$long" 2>&1)
    genhash=$(sha256sum "gen_$short.$long.hsaco" 2>/dev/null | cut -d' ' -f1)
    same=$([[ $sshash == "$genhash" && $sshash != "-" ]] && echo same || echo DIFFERENT)
    printf '%-26s single-kernel-E: %-8s %-64s\n' "$long" "${single%% *}" "$sshash"
    printf '%-26s whole-family-E : %-8s %-64s  [%s]\n' "" "${gen%% *}" "$genhash" "$same"
  done
  [[ $missing == 1 ]] && echo "# note: some e_<short>.llm sources are absent (see 'absent')"
} | tee compile-e.log
