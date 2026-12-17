#!/usr/bin/env bash
# w24c-selftests.sh — re-run every W23-B selftest with the interpreter each one names, and
# reproduce the ids artefacts from their inputs (W24-C, 2026-12-17).
#
# W23-B's tools are split across two interpreters and the split is not cosmetic:
#   * `w23b-build-ids.py`            needs the tokenizers venv  (tmp/w15a/tok-venv,
#                                    tokenizers 0.21.0 — the version its ids receipt names);
#                                    it has NO --selftest, so the reproduction here is a full
#                                    re-build into work/ids-rebuild plus a sha diff against
#                                    the ids the lane shipped (the strongest form of the test).
#   * the four --selftest tools      need plain `python3` (numpy is the scorer dependency;
#                                    the tokenizers venv has no numpy, so running rowdiff or
#                                    kl_npz there fails with "numpy is required" /
#                                    ModuleNotFoundError, which is an interpreter error, not a
#                                    tool failure -- W23-B's own stage-check uses python3).
# Usage: bash w24c-selftests.sh            (run from the lane root)
set -uo pipefail
LANE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
W23B=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23b-exp2-logit
TOKPY=/home/user/projects/loom-optimized/tmp/w15a/tok-venv/bin/python3
PY=python3
fail=0

run() {  # run <label> <python> <script> [args...] -- print the last lines and the real rc
  local label="$1" py="$2" script="$3"; shift 3
  local out rc
  out=$(timeout 300 "$py" "$script" "$@" 2>&1); rc=$?
  printf '%s\n  cmd: %s %s %s\n' "$label" "$(basename "$py")" "$(basename "$script")" "$*"
  printf '%s\n' "$out" | tail -3 | sed 's/^/  | /'
  if [ "$rc" -eq 0 ]; then printf '  RESULT rc=0 PASS\n'
  else printf '  RESULT rc=%s FAIL\n' "$rc"; fail=1; fi
}

echo "# W24-C selftest re-run — $(date -u +%FT%TZ)"
echo "# audited lane: $W23B"
echo "# interpreters: python3 ($($PY -V 2>&1)), $TOKPY (tokenizers $($TOKPY -c 'import tokenizers;print(tokenizers.__version__)' 2>&1))"
echo
echo "## 1. the four --selftest tools (system python3, the interpreter W23-B's stage-check uses)"
echo "#    kl_npz.py has no --selftest interface (its CLI is 'prefix out'), so it is"
echo "#    exercised instead on a real capture from the W20-D window it is a pin of."
run "w22b-rowdiff.py --selftest"    "$PY" "$W23B/bin/w22b-rowdiff.py"    --selftest
run "w22b-kl-multi.py --selftest"   "$PY" "$W23B/bin/w22b-kl-multi.py"   --selftest
run "w23b-dedupe.py --selftest"     "$PY" "$W23B/bin/w23b-dedupe.py"     --selftest
run "w23b-meta-convert.py --selftest" "$PY" "$W23B/bin/w23b-meta-convert.py" --selftest
run "kl_npz.py (w15a scorer, ab319690) on a real capture: w20d-twin-kl-window/work/B1" \
    "$PY" /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin/kl_npz.py \
    /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window/work/B1 \
    "$LANE/work/kl_npz-w20d-B1.npz"
echo
echo "## 2. the same pure selftests under the tokenizers venv (proves they are interpreter-independent)"
run "w23b-dedupe.py --selftest (tok-venv)"     "$TOKPY" "$W23B/bin/w23b-dedupe.py"     --selftest
run "w23b-meta-convert.py --selftest (tok-venv)" "$TOKPY" "$W23B/bin/w23b-meta-convert.py" --selftest
echo
echo "## 3. w23b-build-ids.py — no --selftest exists; re-run the build and diff every output"
OUT="$LANE/work/ids-rebuild"; RC="$LANE/work/ids-rebuild-receipt.json"
rm -rf "$OUT" "$RC"; mkdir -p "$OUT"
cmd_out=$(timeout 600 "$TOKPY" "$W23B/bin/w23b-build-ids.py" \
    --base /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w10a-deploy/evidence/casper-work/prompts_base.json \
    --tokenizer /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w13a-p1-sequence/tokenizer.json \
    --p1025 /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w22a-exact-bisect/work/scan/pin-1025/prompts1.json \
    --outdir "$OUT" --receipt-out "$RC" 2>&1); rc=$?
printf '  cmd: tok-venv/python3 w23b-build-ids.py --base ... --outdir work/ids-rebuild\n'
printf '%s\n' "$cmd_out" | tail -6 | sed 's/^/  | /'
[ "$rc" -eq 0 ] || { printf '  RESULT rc=%s FAIL (build)\n' "$rc"; fail=1; }
if [ -s "$RC" ]; then
  python3 - "$W23B" "$RC" <<'PYEOF'
import json, sys
w23b, new = sys.argv[1], sys.argv[2]
old = json.load(open(f"{w23b}/records/w23b-ids-build-receipt.json"))
n = json.load(open(new))


def out_sha(rec, name):
    """receipts store either 'name': '<sha>' or 'name': {'sha256': '<sha>', ...}"""
    v = rec["outputs"].get(name)
    if v is None:
        return None
    return v["sha256"] if isinstance(v, dict) else v


ok = True
for k in ("base_sha256", "tokenizer_sha256", "tokenizers_version", "python"):
    same = old[k] == n[k]
    print(f"  input {k}: {'MATCH ' + str(n[k]) if same else f'DIFF new={n[k]} old={old[k]}'}")
    ok = ok and same
for name, v in sorted(n["outputs"].items()):
    s_new = out_sha(n, name)
    s_old = out_sha(old, name)
    same = s_old == s_new
    print(f"  output {name}: {'MATCH ' + s_new[:12] if same else 'DIFF new=' + str(s_new)[:12] + ' old=' + str(s_old)[:12]}")
    ok = ok and same
for g in ("G-id-1", "G-id-2"):
    same = old["gates"].get(g) == n["gates"].get(g)
    print(f"  gate {g}: {'MATCH ' + str(n['gates'].get(g, '-')) if same else 'DIFF new=' + str(n['gates'].get(g)) + ' old=' + str(old['gates'].get(g))}")
    ok = ok and same
missing = sorted(set(old["outputs"]) - set(n["outputs"]))
if missing:
    print(f"  outputs present in the shipped receipt but not rebuilt: {missing}")
    ok = False
print(f"  RESULT {'PASS' if ok else 'FAIL'} (rebuild reproduces every shipped id byte-for-byte)")
sys.exit(0 if ok else 1)
PYEOF
  [ $? -eq 0 ] || fail=1
fi
echo
if [ "$fail" -eq 0 ]; then echo "W24-C SELFTESTS: ALL PASS"; else echo "W24-C SELFTESTS: FAILURES PRESENT"; fi
exit "$fail"
