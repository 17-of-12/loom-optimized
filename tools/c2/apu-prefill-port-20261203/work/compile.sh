#!/bin/bash
# compile.sh — compile single kernels (or whole programs) with the SDK the fleet uses,
# exactly as ../apu-prefill-gemm-20261203/work/compile.sh does it: one root per
# invocation, `--target=amdgpu:gfx1151 --format=amdgpu-hsaco --compile-report=details`,
# bounded with `timeout`, failures recorded rather than fatal.
#
#   compile.sh <program.llm> <outprefix> <kernel> [<kernel> ...]   (one root each)
#   compile.sh --all <program.llm> <outprefix>                      (all roots, one ELF)
#
# Results are cached: an existing <outprefix>.<kernel>.report.json means the compile is
# skipped (say `force` next to it to rename the pair aside — see compile-e.sh, which
# always uses a fresh prefix for the second source of the same root).
set -u
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
if [ ! -x "$LC" ]; then echo "compile.sh: no loom-compile at $LC" >&2; exit 2; fi

if [ "${1:-}" = "--all" ]; then
  PROG="${2:?program}"; OUT="${3:?outdir}"
  [ -f "$PROG" ] || { echo "compile.sh: no such file: $PROG" >&2; exit 2; }
  for alt in "$(dirname "$(readlink -f "$0")")/compile_all_compare.sh" \
             ../../apu-spanl1-wide-20261203/compile_all_compare.sh \
             ../../apu-spanl1-lds-20261203/compile_all_compare.sh \
             ../../apu-prefill-gemm-20261203/work/compile_all_compare.sh; do
    if [ -f "$alt" ]; then exec bash "$alt" "$PROG" "$PROG" "$OUT"; fi
  done
  echo "compile.sh --all: no compile_all_compare.sh found next to this script or in" >&2
  echo "  ../../apu-spanl1-{wide,lds}-20261203 or ../../apu-prefill-gemm-20261203/work" >&2
  exit 2
fi

PROG="${1:?program (or --all)}"; OUT="${2:?outprefix}"; shift 2
[ -f "$PROG" ] || { echo "compile.sh: no such file: $PROG" >&2; exit 2; }
mkdir -p "$(dirname "$OUT")" 2>/dev/null
for k in "$@"; do
  if [ -s "$OUT.$k.report.json" ]; then echo "skip $k (have report)"; continue; fi
  if [ -s "$OUT.$k.report.json.gz" ]; then
    echo "skip $k (have gzipped report; add force.$k to force a rebuild)"; continue
  fi
  if timeout 900 "$LC" "$PROG" --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
       --root="@$k" --output="$OUT.$k.hsaco" \
       --compile-report=details --compile-report-output="$OUT.$k.report.json" \
       >"$OUT.$k.log" 2>&1; then
    echo "ok   $k $(stat -c%s "$OUT.$k.hsaco")"
  else
    echo "FAIL $k $(head -3 "$OUT.$k.log" | tr '\n' ' ')"
  fi
done
