#!/bin/bash
# Compile one kernel at a time from a Loom program to a gfx1151 HSACO + details report.
#   usage: compile.sh <program.llm> <outprefix> <kernel> [<kernel> ...]
# Bounded with `timeout` per kernel; failures are recorded, not fatal.
set -u
PROG="${1:?program}"; OUT="${2:?outprefix}"; shift 2
LC=/home/austinsr/loom-0.3.0/.venv/bin/loom-compile
mkdir -p "$(dirname "$OUT")"
for k in "$@"; do
  [ -s "$OUT.$k.report.json" ] && { echo "skip $k (have report)"; continue; }
  if timeout 900 "$LC" "$PROG" --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
       --root="@$k" --output="$OUT.$k.hsaco" \
       --compile-report=details --compile-report-output="$OUT.$k.report.json" \
       >"$OUT.$k.log" 2>&1; then
    echo "ok   $k $(stat -c%s "$OUT.$k.hsaco")"
  else
    echo "FAIL $k $(head -2 "$OUT.$k.log" | tr '\n' ' ')"
    rm -f "$OUT.$k.log"
  fi
done
