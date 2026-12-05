#!/bin/bash
# compile.sh — compile single kernels (or every kernel) of a Loom program with the
# SDK the fleet uses, exactly as ../../apu-prefill-port-20261203/work/compile.sh does
# it: one root per invocation, `--target=amdgpu:gfx1151 --format=amdgpu-hsaco
# --compile-report=details`, bounded with `timeout`, failures recorded, not fatal.
#
#   compile.sh <program.llm> <outprefix> [<kernel> ...]   one root each
#   compile.sh --all <program.llm> <outprefix>            every root of the program
#
# Results are cached: an existing <outprefix>.<kernel>.hsaco means the compile is
# skipped (delete or rename the pair to force a rebuild). `--all` derives the root
# list the way tools/c2/apu-spanl1-lds-20261203/compile_all_compare.sh does: every
# `export("...")` in the program, minus the `_rdna4` twins, minus the 14 roots that
# only typecheck inside the full program (the sconv_stat/commit family — AGENTS.md
# trap 15). The exclusions are a fixed list, so two programs being compared always
# cover the same set of roots.
#
# JOBS=n controls parallelism (default 6).
set -u
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
TARGET=amdgpu:gfx1151
JOBS="${JOBS:-6}"
[ -x "$LC" ] || { echo "compile.sh: no loom-compile at $LC" >&2; exit 2; }

# the roots compile_all_compare.sh always excludes (identical on both sides)
EXCL="@g_ink_concat_rms @g_ink_rms_norm_q8 @g_ink_rms_norm_plane @g_ink_sconv_stat_c1024 \
@g_ink_sconv_commit_c1024 @g_ink_sconv_commit_cap_c1024 @g_ink_sconv_dyn_c1024 \
@g_ink_sconv_stat_c2304 @g_ink_sconv_commit_c2304 @g_ink_sconv_commit_cap_c2304 \
@g_ink_sconv1_stat_c2304 @g_ink_sconv1_stat_add_c2304 @g_ink_concat_rms_lv \
@g_ink_rms_norm_plane_lv"

# one <program> <outprefix> <kernel>  -- compile one root, cache the pair.
# The kernel name may be given with or without its leading '@'.
one() {
  local prog="$1" out="$2" k="${3#@}"
  if [ -s "$out.$k.hsaco" ]; then echo "skip  $k"; return 0; fi
  if timeout 900 "$LC" "$prog" --target=$TARGET --format=amdgpu-hsaco \
       --root="@$k" --output="$out.$k.hsaco" \
       --compile-report=details --compile-report-output="$out.$k.report.json" \
       >"$out.$k.log" 2>&1; then
    gzip -f "$out.$k.report.json" 2>/dev/null
    if [ -s "$out.$k.hsaco" ]; then
      echo "ok    $k $(stat -c%s "$out.$k.hsaco")"
      return 0
    fi
    echo "FAIL  $k (no output file)"
    return 1
  fi
  echo "FAIL  $k $(head -3 "$out.$k.log" | tr '\n' ' ')"
  rm -f "$out.$k.hsaco"
  return 1
}
export -f one
export LC TARGET

case "${1:-}" in
  "")   echo "usage: compile.sh <program.llm> <outprefix> [<kernel> ...]" >&2; exit 2 ;;
esac

if [ "${1}" = "--all" ]; then
  PROG="${2:?--all <program.llm> <outprefix>}"
  OUTP="${3:?--all <program.llm> <outprefix>}"
  [ -f "$PROG" ] || { echo "compile.sh: no such file: $PROG" >&2; exit 2; }
  ROOTS="$(grep -oE 'kernel.def (target\(@[A-Za-z0-9_]+\) )?export\("[^"]+"\)' "$PROG" \
             | sed -E 's/.*export\("([^"]+)"\)/@\1/' | grep -v '_rdna4' | sort -u)"
  for e in $EXCL; do ROOTS="$(printf '%s\n' "$ROOTS" | grep -v "^${e}\$" || true)"; done
  shift 3 2>/dev/null || true
else
  PROG="${1:?program}"; OUTP="${2:?outprefix}"; shift 2
  [ -f "$PROG" ] || { echo "compile.sh: no such file: $PROG" >&2; exit 2; }
  if [ "$#" -gt 0 ]; then
    ROOTS=""
    for k in "$@"; do ROOTS="$ROOTS ${k#@}"; done
  else
    ROOTS="$(grep -oE 'kernel.def (target\(@[A-Za-z0-9_]+\) )?export\("[^"]+"\)' "$PROG" \
               | sed -E 's/.*export\("([^"]+)"\)/@\1/' | grep -v '_rdna4' | sort -u)"
    for e in $EXCL; do ROOTS="$(printf '%s\n' "$ROOTS" | grep -v "^${e}\$" || true)"; done
  fi
fi
[ -n "$ROOTS" ] || { echo "compile.sh: no roots to compile" >&2; exit 2; }

mkdir -p "$(dirname "$OUTP")" 2>/dev/null
export PROG OUTP
printf '%s\n' $ROOTS \
  | xargs -P "$JOBS" -I{} bash -c 'one "$PROG" "$OUTP" "{}"' \
  | sort
