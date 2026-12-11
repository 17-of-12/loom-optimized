#!/usr/bin/bash
# C4 residual-add lane: before/after HSACO compile matrix for the live kernel set.
# Usage: compile_matrix.sh <target> <roots-file> <prog> <outdir>
# Bounded: each compile has a 120 s timeout; at most 2 concurrent compiles.
set -u
LOOM=${LOOM:-/home/austinsr/loom-0.3.0/.venv/bin/loom-compile}
TARGET=$1 ROOTS=$2 PROG=$3 OUT=$4
mkdir -p "$OUT"
compile_one() {
  local root=${1#--root=}
  local name=${root#@}
  local t0=$(date +%s.%N)
  if timeout 120 "$LOOM" "$PROG" --format=amdgpu-hsaco --target="$TARGET" --root="$root" \
      --output="$OUT/$name.hsaco" >/dev/null 2>"$OUT/$name.stderr"; then
    local sha; sha=$(sha256sum "$OUT/$name.hsaco" | cut -d' ' -f1)
    local size; size=$(stat -c%s "$OUT/$name.hsaco")
    printf '%s\t%s\t%s\t%s\n' "$name" "ok" "$sha" "$size"
  else
    printf '%s\t%s\t%s\t%s\n' "$name" "fail" "$(head -1 "$OUT/$name.stderr" | cut -c1-160)" "-"
  fi
}
export -f compile_one
export LOOM TARGET PROG OUT
tr '\n' '\0' < "$ROOTS" | xargs -0 -n1 -P2 -I{} bash -c 'compile_one "$@"' _ {} | sort -k1,1 > "$OUT/matrix.tsv"
echo "done: $(wc -l < "$OUT/matrix.tsv") kernels, $(awk -F'\t' '$2=="ok"' "$OUT/matrix.tsv" | wc -l) ok, $(awk -F'\t' '$2=="fail"' "$OUT/matrix.tsv" | wc -l) fail"
