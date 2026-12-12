#!/bin/bash
# abort_test.sh — the live abort test for the C2 driver (plan.json abort_test /
# APU-WINDOW-PREREG: "start the window, SIGTERM it after serve A, show the trap's restore
# path + restore-check + GATE.txt" before the measured window).
#
# Runs in $HOME/apu-two-20261212-c2-abort so the measured tree's data/ stays clean, exactly
# as the v1 dispatch did in $HOME/apu-c2-20261211-abort.
#
# The window's abort contract is `trap 'restore_now $?' EXIT` + `trap 'restore_now 130; exit
# 130' INT TERM`. bash runs a trap only after the foreground child exits, so the signal is
# sent to the whole process group (setsid + kill -TERM -PID): the child dies, the trap runs,
# the restore path executes.
set -u
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
T=/home/austinsr/apu-two-20261212-c2-abort

timeout 900 $SSH "bash -s" <<'REMOTE'
set -u
cd /home/austinsr/apu-two-20261212-c2-abort || exit 1
rm -f window-run.out
setsid bash -c 'echo $$ > .window.pid; exec bash run_window_c2.sh' >> window-run.out 2>&1 &
sleep 2
PID=$(cat .window.pid)
echo "abort-window pid=$PID pgid=$(ps -o pgid= -p $PID 2>/dev/null | tr -d ' ')"
# wait for serve A to finish (the log line 'warm A' is written immediately after it returns)
for i in $(seq 1 240); do
  grep -q "] warm A" data/window.log 2>/dev/null && break
  sleep 2
done
grep -n "serve A\|warm A" data/window.log | tail -3
echo "SIGTERM -> -$PID (process group) at $(date -u +%FT%TZ)"
kill -TERM -"$PID" 2>/dev/null || kill -TERM "$PID" 2>/dev/null
for i in $(seq 1 120); do kill -0 "$PID" 2>/dev/null || break; sleep 3; done
kill -0 "$PID" 2>/dev/null && echo "WARN: window still alive after SIGTERM" || echo "window exited"
echo "=== data/window.log ===";    cat data/window.log
echo "=== window-run.out ===";     cat window-run.out
echo "=== data/GATE.txt ===";      cat data/GATE.txt 2>/dev/null || echo "(no GATE.txt)"
echo "=== data/rounds.jsonl (rec types) ==="
python3 - <<'PY'
import json
for line in open('data/rounds.jsonl'):
    r = json.loads(line)
    print(r.get("rec"), r.get("arm", ""), r.get("round", ""), r.get("valid", ""), r.get("utc"))
PY
REMOTE
