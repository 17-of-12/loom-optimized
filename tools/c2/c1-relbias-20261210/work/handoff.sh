#!/bin/bash
# handoff.sh — the ONE-COMMAND handoff for the C1 rel-bias window round (next session).
#
#   0. local gates: the L1 matrix still passes end-to-end, the program shas still match
#      the pre-registered plan, the gate selftest still passes
#   1. stage: the window tree + the arm-B package (production package, one swapped
#      program file) on strix-play - no service touched yet
#   2. window: 16 adjacent A pairs against 16 B pairs at four 192K decode prompts,
#      the restore discipline of run_window_c1.sh (production is restored and verified
#      on every exit path)
#   3. pull the gate + records back into the repo campaign dir and print GATE.txt
#
# Pre-registered rule (work/window/plan.json, written before any arm-B data exists):
# PASS iff n >= 16 pairs, median(d) > 0, median(d)/median(A) >= 2.5 % (fixed floor),
# and >= 13/16 pairs positive (k(16) = 13, one-sided p = 0.0106).
# Falsifier: if the emulator's wave-instruction saving does not clear 2.5 % at decode,
# C1 closes as a negative result (the loop_ctrl pattern) - the gate says FAIL, not "run
# it longer".
set -uo pipefail
D="$(cd "$(dirname "$0")" && pwd)"          # work/
SSH_TARGET="austinsr@192.168.6.143"

echo "=== [0/3] local gates"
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
                   ("B", os.path.join(D, "..", "programs", "variant.loom"))):
    want = plan["arms"][side]["program_sha256"]
    got = sha(prog)
    print("arm %s program sha %s  plan %s  %s" % (side, got[:12], want[:12], "OK" if got == want else "MISMATCH"))
    ok = ok and got == want
sys.exit(0 if ok else 1)
EOF
[ $? -eq 0 ] || { echo "FATAL: program shas no longer match the pre-registered plan; stop and reconcile"; exit 1; }
python3 "$D/window/gate_c1.py" --selftest | tail -1
grep -q "ALL EXPECTATIONS MET" <(python3 "$D/window/gate_c1.py" --selftest) || { echo "FATAL: gate selftest regressed"; exit 1; }

echo "=== [1/3] stage on strix-play"
bash "$D/stage_c1.sh" || { echo "FATAL: staging failed; the window was not started"; exit 1; }

echo "=== [2/3] window (~3 h nominal, 12 h hard cap)"
rc=0
timeout -k 600 43200 ssh -o BatchMode=yes -o ConnectTimeout=15 "$SSH_TARGET" \
  'cd $HOME/apu-c1-relbias-20261210 && bash run_window_c1.sh 2>&1 | tail -40' || rc=$?
echo "window rc=$rc"

echo "=== [3/3] pull records + gate back into the repo"
# Absolute remote path on purpose: scp (OpenSSH >= 9 sftp backend) does not run a
# remote shell, so $HOME there would be local-shell-expanded (a silent dependency
# on both users being named austinsr) or literal (broken).
scp -q -r "$SSH_TARGET":/home/austinsr/apu-c1-relbias-20261210/data "$D/results-window"
echo "--- GATE.txt ---"
cat "$D/results-window/GATE.txt" 2>/dev/null || echo "(no GATE.txt pulled)"
exit $rc
