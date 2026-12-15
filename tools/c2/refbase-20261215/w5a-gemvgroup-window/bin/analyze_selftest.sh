#!/usr/bin/env bash
# analyze_selftest.sh — synthetic-record selftest for analyze_w5a.py.
# Builds evidence trees in a temp dir with known statistics and checks the
# frozen decision logic. No network, no card. Run on venus.
set -Eeuo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
T=$(mktemp -d /tmp/w5a-selftest-XXXXXX)
trap 'rm -rf "$T"' EXIT

pass=0; fail=0
ok()  { pass=$((pass+1)); echo "  ok: $1"; }
bad() { fail=$((fail+1)); echo "  FAIL: $1"; }

# helper: build one synthetic window tree $1 with given parameters
#   $2 = python expression file producing per-pair (dsumA, dsumB) list
make_tree() { # <dir> <pairs-python-file> [t1_ratio] [drift] [fault_cycle] [breach_cycle] [eq_decision] [n_pairs]
  local d=$1 pairs=$2 t1r=${3:-1.0} drift=${4:-0.0} fault=${5:-0} breach=${6:-0} eqd=${7:-EQUIV_PASS} npairs=${8:-16}
  python3 - "$d" "$pairs" "$t1r" "$drift" "$fault" "$breach" "$eqd" "$npairs" <<'EOF'
import json, os, sys
d, pairs_file, t1r, drift, fault, breach, eqd, npairs = (
    sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]),
    int(sys.argv[5]), int(sys.argv[6]), sys.argv[7], int(sys.argv[8]))
pairs = eval(open(pairs_file).read())  # list of (dsumA, dsumB) for cycles 2..2+n
os.makedirs(d + "/runs/text", exist_ok=True)
# drift shaping: scale A dsums in cycles 14..17 by (1+drift)
def ctx(cycle, arm, phase, dsum, agg, text_sha, rc=0, pf=0):
    return {"label": "c%02d_%s" % (cycle, arm.lower()), "cycle": cycle, "phase": phase,
            "arm": arm, "mode": "lenient", "rc": rc, "program_sha_pinned": "x"*64,
            "program_sha_onDisk": "x"*64, "model_id": "inkling-fp8-4x192k",
            "t0_epoch": 0, "t1_epoch": 0, "gpu_before": {}, "gpu_after": {},
            "page_fault_delta": pf,
            "summary": None if rc else {"decode_time_sum": dsum, "aggregate_tok_s": agg,
                "rows": [{"session": k, "text_sha256": text_sha(k), "decode_s": dsum/4,
                          "tok_s": agg/4, "tokens": 256, "prompt_tokens": 33390,
                          "cached_tokens": 0} for k in range(4)]}}
# equivalence records
for lab in ("e0_a", "e1_a", "e2_b"):
    c = ctx(0, "A" if lab != "e2_b" else "B", "equiv", 25.0, 100.0, lambda k: "eqsha")
    c["label"] = lab
    json.dump(c, open("%s/runs/%s.context.json" % (d, lab), "w"))
json.dump({"decision": eqd, "e0_vs_e1": {"match": eqd in ("EQUIV_PASS",)},
           "e0_vs_e2": {"match": eqd == "EQUIV_PASS"}},
          open(d + "/equivalence_gate.json", "w"))
# t=1 probe records
t1shas = {("A" if "a" in l.split("_")[1] else "B"): "t1sha" for l in
          ("t1_a1","t1_b1","t1_a2","t1_b2","t1_a3","t1_b3")}
for i, lab in enumerate(("t1_a1","t1_b1","t1_a2","t1_b2","t1_a3","t1_b3")):
    arm = "A" if "_a" in lab else "B"
    c = ctx(0, arm, "t1probe", 10.0 * (t1r if arm == "B" else 1.0), 40.0, lambda k: t1shas[arm])
    c["label"] = lab
    json.dump(c, open("%s/runs/%s.context.json" % (d, lab), "w"))
json.dump({"decision": "T1_TEXT_PASS"}, open(d + "/t1_probe.json", "w"))
# measured cycles
for i, (a, b) in enumerate(pairs):
    cyc = 2 + i
    aa = a * (1 + drift) if cyc in (14, 15, 16, 17) else a
    sha_a = "nsha%d" % cyc
    sha_b = "brsha" if cyc == breach else sha_a
    pf = 1 if cyc == fault else 0
    json.dump(ctx(cyc, "A", "measure", aa, 4 * 1000.0 / aa, lambda k: sha_a, pf=pf),
              open("%s/runs/c%02d_a.context.json" % (d, cyc), "w"))
    json.dump(ctx(cyc, "B", "measure", b, 4 * 1000.0 / b, lambda k: sha_b),
              open("%s/runs/c%02d_b.context.json" % (d, cyc), "w"))
EOF
}

# pair generators
cat > "$T/p_flat099.py" <<'EOF'
[(25.0, 24.75)] * 16   # flat -1% -> PASS
EOF
cat > "$T/p_fav10.py" <<'EOF'
[(25.0, 24.8)] * 10 + [(25.0, 25.1)] * 6   # fav 10 -> EXTEND_REQUIRED
EOF
# extension pair generators (cycles 2..17 then 18..33), built explicitly:
python3 - "$T/p_ext1.py" <<'EOF'
import sys
# cycles 2..17: fav 10/16 with median <= 0.995; cycles 18..33: 14 more fav -> pooled 24/32
pairs = [(25.0, 24.8)] * 10 + [(25.0, 25.1)] * 6      # cycles 2..17 (16)
pairs += [(25.0, 24.7)] * 14 + [(25.0, 25.1)] * 2      # cycles 18..33 (16) -> fav 24/32
open(sys.argv[1], "w").write(repr(pairs))
EOF
python3 - "$T/p_ext2.py" <<'EOF'
import sys
pairs = [(25.0, 24.8)] * 10 + [(25.0, 25.1)] * 6      # cycles 2..17 (16)
pairs += [(25.0, 25.1)] * 12 + [(25.0, 24.7)] * 4      # pooled fav 14/32 -> FAIL
open(sys.argv[1], "w").write(repr(pairs))
EOF
cat > "$T/p_regress.py" <<'EOF'
[(25.0, 25.3)] * 16   # +1.2% regression -> FAIL
EOF
cat > "$T/p_14.py" <<'EOF'
[(25.0, 24.7)] * 14   # 14 pairs -> UNDERPOWERED, no decision
EOF

verdict_of() { python3 "$BIN/analyze_w5a.py" "$1" 2>/dev/null | grep "^FINAL VERDICT:" | sed 's/FINAL VERDICT: \([A-Z_-]*\).*/\1/'; }

echo "== analyze_w5a.py synthetic selftest =="
# 1. flat -1% -> PASS
make_tree "$T/t1" "$T/p_flat099.py"
v=$(verdict_of "$T/t1"); [ "$v" = "PASS" ] && ok "flat -1% -> PASS ($v)" || bad "flat -1% -> expected PASS got $v"

# 2. fav 10/16, median pass, no extension -> EXTEND_REQUIRED
make_tree "$T/t2" "$T/p_fav10.py"
v=$(verdict_of "$T/t2"); [ "$v" = "EXTEND_REQUIRED" ] && ok "fav 10/16 -> EXTEND_REQUIRED ($v)" || bad "fav 10/16 -> expected EXTEND_REQUIRED got $v"

# 3. extension pooled fav 24/32 -> PASS
make_tree "$T/t3" "$T/p_ext1.py"
v=$(verdict_of "$T/t3"); [ "$v" = "PASS" ] && ok "pooled 24/32 -> PASS ($v)" || bad "pooled 24/32 -> expected PASS got $v"

# 4. extension pooled fav 14/32 -> FAIL
make_tree "$T/t4" "$T/p_ext2.py"
v=$(verdict_of "$T/t4"); [ "$v" = "FAIL" ] && ok "pooled 14/32 -> FAIL ($v)" || bad "pooled 14/32 -> expected FAIL got $v"

# 5. regression +1.2% -> FAIL
make_tree "$T/t5" "$T/p_regress.py"
v=$(verdict_of "$T/t5"); [ "$v" = "FAIL" ] && ok "regression -> FAIL ($v)" || bad "regression -> expected FAIL got $v"

# 6. t=1 probe +2% regression blocks a PASS
make_tree "$T/t6" "$T/p_flat099.py" 1.02
v=$(verdict_of "$T/t6"); [ "$v" = "FAIL" ] && ok "t=1 +2% -> FAIL blocked ($v)" || bad "t=1 +2% -> expected FAIL got $v"

# 7. CARD_FAULT voids
make_tree "$T/t7" "$T/p_flat099.py" 1.0 0.0 7
v=$(verdict_of "$T/t7"); [ "$v" = "INCONCLUSIVE-CARD_FAULT" ] && ok "page fault -> void ($v)" || bad "page fault -> expected INCONCLUSIVE-CARD_FAULT got $v"

# 8. DRIFT voids
make_tree "$T/t8" "$T/p_flat099.py" 1.0 0.06
v=$(verdict_of "$T/t8"); [ "$v" = "INCONCLUSIVE-DRIFT" ] && ok "drift 6% -> void ($v)" || bad "drift -> expected INCONCLUSIVE-DRIFT got $v"

# 9. text-sha breach between arms voids
make_tree "$T/t9" "$T/p_flat099.py" 1.0 0.0 0 9
v=$(verdict_of "$T/t9"); [ "$v" = "INCONCLUSIVE-EQUIV_BREACH" ] && ok "text breach -> void ($v)" || bad "text breach -> expected INCONCLUSIVE-EQUIV_BREACH got $v"

# 10. equivalence gate failed -> INCONCLUSIVE-EQUIV
make_tree "$T/t10" "$T/p_flat099.py" 1.0 0.0 0 0 EQUIV_FAIL
v=$(verdict_of "$T/t10"); [ "$v" = "INCONCLUSIVE-EQUIV" ] && ok "EQUIV_FAIL gate -> INCONCLUSIVE-EQUIV ($v)" || bad "EQUIV_FAIL -> expected INCONCLUSIVE-EQUIV got $v"

# 11. 14 pairs -> UNDERPOWERED, no PASS
make_tree "$T/t11" "$T/p_14.py"
v=$(verdict_of "$T/t11"); [ "$v" = "INCONCLUSIVE" ] && ok "14 pairs -> INCONCLUSIVE/UNDERPOWERED ($v)" || bad "14 pairs -> expected INCONCLUSIVE got $v"
python3 "$BIN/analyze_w5a.py" "$T/t11" 2>/dev/null | grep -q "UNDERPOWERED" && ok "14 pairs flagged UNDERPOWERED" || bad "missing UNDERPOWERED flag"

echo "== selftest: $pass passed, $fail failed =="
[ "$fail" = "0" ]