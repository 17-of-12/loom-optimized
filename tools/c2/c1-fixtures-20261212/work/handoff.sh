#!/bin/bash
# handoff.sh — the ONE-COMMAND handoff for the L2 C1 window round (repaired arm B, next session).
#
#   0. local gates: (C0) the pre-registration's arm-B program has a PASSING
#      serve-correctness (probe-only) record — fail closed otherwise; the L1
#      matrix still passes end-to-end on the rebuilt merged-layout fixtures,
#      the program shas still match the pre-registered plan v3, the gate
#      selftest still passes
#   1. stage: the fresh window tree ($HOME/apu-c1relbias-20261212) + the arm-B package
#      (production package with the ONE swapped program file e47eac5e) on strix-play —
#      no service touched yet
#   2. REHEARSAL (L4 contract, docs/50 row 116): probe-only load of arm B — serve the
#      treatment deck, poll /v1/status fail-fast, one real completion, restore production
#      and verify. ~5 min, NO measured rounds. Two consecutive card windows (C1 on
#      launch-ABI drift, C2 on the command-schedule check) lost their treatment arm to
#      load-time failures invisible to compile and L1; this step is the fix. A rehearsal
#      failure stops the handoff BEFORE the window: no card time is spent on rounds.
#      (C0 at step 0 is the FIRST gate: the pre-registered program must have passed
#      this same probe BEFORE it was pre-registered — the 2026-12-12 e47eac5e
#      incident. run_window_c1.sh re-probes after its own snapshot as a further
#      check; the gate ignores rec=probe.)
#   3. window: 16 adjacent A pairs against 16 B pairs at four 192K decode prompts,
#      the restore discipline of run_window_c1.sh (production restored and verified on
#      every exit path)
#   4. pull the gate + records back into the repo campaign dir and print GATE.txt
#
# Pre-registered (work/window/plan.json v3, written before any arm-B data exists):
# PASS iff n >= 16 pairs, median(d) > 0, median(d)/median(A) >= 2.5 % (fixed floor),
# and >= 13/16 pairs positive (k(16) = 13, one-sided p = 0.0106).
# Wall-time model prediction, pre-registered verbatim: FAIL — median(d)/median(A) =
# +0.4 %, interval -0.7 % ... +1.6 %, ~9/16 pairs positive. The window falsifies the
# model explicitly.
set -uo pipefail
D="$(cd "$(dirname "$0")" && pwd)"          # work/ of c1-fixtures-20261212
SSH_TARGET="austinsr@192.168.6.143"
REMOTE_HOSTDIR="/home/austinsr/apu-c1relbias-20261212"   # absolute: scp runs no remote shell

echo "=== [0/4] local gates"
echo "--- C0: pre-registration serve-correctness gate (probe-before-pre-register, L4)"
REPO="$(cd "$D/../../../.." && pwd)"
python3 "$REPO/tools/c2/windowlib/verify_pre_registration.py" \
  --pre-registration "$D/../records/pre-registration-20261212.json" \
  --serve-correctness-dir "$D/../records" --arm B \
  || { echo "FATAL: C0 gate — arm B is not serve-correct (NEVER-PROBED or KNOWN-NOT-SERVABLE); the handoff will not spend card time. Fix the program (or re-pin a new sha) and record a PASSING serve_deck.sh --probe-only result in records/ before re-running"; exit 1; }
L1_OUT=$(timeout 3600 python3 "$D/check_l1.py" dense-p128 dense-p2048 q1-long q1-short q2-long q4-long \
  span-4tok span-far swa-long swa-short swa-span-long swa-span-short 2>&1)
echo "$L1_OUT" | tail -3
echo "$L1_OUT" | grep -q "OVERALL: PASS" || { echo "FATAL: L1 matrix no longer passes; stop and reconcile"; exit 1; }
python3 - "$D" <<'EOF'
import hashlib, json, os, sys
D = sys.argv[1]
def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()
plan = json.load(open(os.path.join(D, "window", "plan.json")))
ok = True
for side, prog in (("A", os.path.join(D, "..", "programs", "base.loom")),
                   ("B", os.path.join(D, "..", "programs", "variant-l1.loom"))):
    want = plan["arms"][side]["program_sha256"]
    got = sha(prog)
    print("arm %s program sha %s  plan %s  %s" % (side, got[:12], want[:12], "OK" if got == want else "MISMATCH"))
    ok = ok and got == want
sys.exit(0 if ok else 1)
EOF
[ $? -eq 0 ] || { echo "FATAL: program shas no longer match the pre-registered plan; stop and reconcile"; exit 1; }
SELF=$(python3 "$D/window/gate_c1.py" --selftest 2>&1)
echo "$SELF" | tail -1
echo "$SELF" | grep -q "ALL EXPECTATIONS MET" || { echo "FATAL: gate selftest regressed"; exit 1; }

echo "=== [1/4] stage on strix-play (files only; no service)"
bash "$D/stage_c1f.sh" || { echo "FATAL: staging failed; the window was not started"; exit 1; }

echo "=== [2/4] rehearsal: probe-only load of arm B (~5 min, no measured rounds)"
# The | tail runs REMOTE (inside the quoted command), so the local pipefail at the top
# of this script cannot see it: ssh would exit with tail's status (0) and a failed
# probe would read as success. `set -o pipefail` therefore goes INSIDE the remote
# string so the probe's own exit status survives the pipeline (2026-12-12: a failed
# window printed RESTORE PATH (window exit=1) + GATE FAIL yet the handoff read
# "window rc=0").
rc=0
timeout 2700 ssh -o BatchMode=yes -o ConnectTimeout=15 "$SSH_TARGET" \
  "set -o pipefail; cd \$HOME/apu-c1relbias-20261212 && python3 spanwin_c1.py --phase probe --what B 2>&1 | tail -30" || rc=$?
if [ $rc -ne 0 ]; then
  echo "FATAL: rehearsal failed (rc=$rc) — arm B cannot load; the window was not started (the restore path inside the probe already ran; verify production is healthy before any retry)"
  exit $rc
fi

echo "=== [3/4] window (~3 h nominal, 12 h hard cap)"
rc=0
timeout -k 600 43200 ssh -o BatchMode=yes -o ConnectTimeout=15 "$SSH_TARGET" \
  "set -o pipefail; cd \$HOME/apu-c1relbias-20261212 && bash run_window_c1.sh 2>&1 | tail -40" || rc=$?
echo "window rc=$rc"

echo "=== [4/4] pull records + gate back into the repo"
scp -q -r "$SSH_TARGET:$REMOTE_HOSTDIR/data" "$D/results-window"
echo "--- GATE.txt ---"
cat "$D/results-window/GATE.txt" 2>/dev/null || echo "(no GATE.txt pulled)"
exit $rc
