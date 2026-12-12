#!/bin/bash
# take_box_and_run.sh — claim the APU and launch the pre-registered C2 window (bench8 lane).
#
# Why this exists (2026-12-12T05:53-06:01Z observations, all read back on the box):
#   * a second lane was live on the same device — apu-swa1p-20261212's
#     `spanwin_swa1p.py --phase f2-profile --arm A|B`, one ssh invocation per cell, cells at
#     05:18:12, 05:32:17, 05:41:10, 05:53:34 (ok=False), 05:55:28 — and that lane's
#     serve_deck.sh is a stale 8764-byte copy with no flock line, so its deck swaps do not
#     serialize with ours (filed as investigation f95662bf-ca2c-4f7e-b2ee-3063aa4e495e);
#   * every one of those cells leaves `--device_profiling_*` flags in the production unit
#     (6ab27495 carried them three times over), and the C2 preflight refuses a unit that carries
#     one — filed as investigation 6a794a05-2bdb-4b34-92cd-41d63e746f82;
#   * the pre-registered production unit is 7f0f25a92c63… (the v1 snapshot, byte-identical to
#     the 02:54:53Z pre-c2v2-rehearsal backup); records/live-unit-fix-20261212.md documents the
#     05:52:16Z install of it and the fact that the next swa1p cell re-flagged it.
#
# So the window can only be launched in the gap where the other lane's driver is not holding the
# box. This script waits for that gap, re-restores the pinned unit, and launches the window.
#
#   1. poll every 30s until the box has no foreign driver process (spanwin/serve_deck/run_window
#      that is not ours). If one is still alive at DEADLINE (default 900s), SIGTERM the foreign
#      spanwin — its own EXIT trap restores production, the same path its normal exit takes.
#   2. restore the pinned production unit 7f0f25a9 (backup first; a backup is never overwritten).
#   3. restart loom-serve-apu, poll registration with the shared windowlib poller, start the guard.
#   4. launch `bash run_window_c2.sh` in $HOME/apu-two-20261212-c2 under setsid+timeout exactly
#      as the abort test did, streaming to that tree's window-run.out.
set -euo pipefail  # pipefail: several steps pipe ssh output through tail/sed LOCALLY; without it a failed ssh reads as success under set -e (same defect class as the c1 handoff "window rc=0" finding, 2026-12-12)
WT=/home/austinsr/wt/bench8
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
UNIT_SRC="$WT/tools/c2/apu-c2-20261211/work/results-window/restore/loom-serve-apu.service"
HOSTTREE=/home/austinsr/apu-two-20261212-c2
MODEL=inkling-apu-pool64-d3-rebased
DEADLINE=$(( $(date -u +%s) + ${1:-900} ))
say() { echo "[$(date -u +%FT%TZ)] $*"; }

[ "$(sha256sum "$UNIT_SRC" | cut -d' ' -f1)" = "7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5" ] \
  || { say "FATAL: $UNIT_SRC is not the pinned production unit"; exit 1; }

# ---- 1. wait for the box to be free -------------------------------------------------------
while :; do
  P=$(timeout 30 $SSH 'pgrep -af "spanwin|serve_deck|run_window" | grep -v "bash -c" | grep -v apu-two-20261212-c2 || true' 2>/dev/null || true)
  if [ -z "$P" ]; then say "box free (no foreign driver process)"; break; fi
  if [ "$(date -u +%s)" -ge "$DEADLINE" ]; then
    PID=$(echo "$P" | awk '/spanwin/ {print $1; exit}')
    say "DEADLINE reached, foreign driver still live: $(echo "$P" | head -1 | cut -c1-90)"
    say "SIGTERM $PID (its own EXIT trap restores production before it exits)"
    timeout 30 $SSH "kill -TERM $PID" || true
    sleep 60
    break
  fi
  sleep 30
done

# ---- 2. restore the pinned production unit ------------------------------------------------
TS=$(date -u +%Y%m%dT%H%M%SZ)
scp -q "$UNIT_SRC" "austinsr@192.168.6.143:/tmp/loom-serve-apu.service.claim.$TS"
timeout 120 $SSH "
set -e
cd /home/austinsr
[ -e deploy-backups/loom-serve-apu.service.pre-bench8-claim.$TS ] && { echo 'FATAL: backup exists'; exit 1; }
sudo -n cp /etc/systemd/system/loom-serve-apu.service deploy-backups/loom-serve-apu.service.pre-bench8-claim.$TS
sha256sum /etc/systemd/system/loom-serve-apu.service /etc/systemd/system/loom-pool-guard-apu.service \
  > deploy-backups/shas.pre-bench8-claim.$TS
echo 'previous unit backed up:'; cat deploy-backups/shas.pre-bench8-claim.$TS
cp /tmp/loom-serve-apu.service.claim.$TS /tmp/u.claim.$TS
sudo -n cp /tmp/u.claim.$TS /etc/systemd/system/loom-serve-apu.service
echo 'installed:'; sha256sum /etc/systemd/system/loom-serve-apu.service
sudo -n systemctl daemon-reload
sudo -n systemctl restart loom-serve-apu
echo 'restart issued'
" 2>&1 | sed 's/^/    /'

# ---- 3. wait for registration, then bring the guard back ---------------------------------
timeout 400 $SSH "cd $HOSTTREE && python3 windowlib/registration_poll.py --model $MODEL --timeout 300 --status-file /tmp/status.claim.$TS" 2>&1 | tail -3 | sed 's/^/    /'
timeout 60 $SSH "sudo -n systemctl start loom-pool-guard-apu; sleep 2; systemctl is-active loom-serve-apu loom-pool-guard-apu" 2>&1 | sed 's/^/    /'
timeout 120 $SSH "curl -s -m 90 http://127.0.0.1:8402/v1/chat/completions -H 'content-type: application/json' \
  -d '{\"model\":\"$MODEL\",\"max_tokens\":4,\"temperature\":0,\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single number that is 17 times 23. No prose.\"}]}' \
  | head -c 300" 2>&1 | sed 's/^/    /'

# ---- 4. launch the pre-registered window ---------------------------------------------------
timeout 60 $SSH "cd $HOSTTREE && rm -f window-run.out && setsid bash -c 'exec timeout -k 600 14400 bash run_window_c2.sh' >> window-run.out 2>&1 < /dev/null & echo launched pid=\$!" 2>&1 | sed 's/^/    /'
say "window launched; follow with: ssh austinsr@192.168.6.143 'tail -f /home/austinsr/apu-two-20261212-c2/window-run.out'"
