#!/bin/bash
# stop-prof.sh — SIGTERM the profiled instance (serve.pid), bounded wait for exit and
# device release, then report every bundle that exists (size + sha256).
set -u
D="$HOME/apu-prof-20261203"
PIDF="$D/serve.pid"
[ -f "$PIDF" ] || { echo "NO PIDFILE"; exit 1; }
PID=$(cat "$PIDF")
if ! kill -0 "$PID" 2>/dev/null; then
  echo "ALREADY DEAD pid=$PID"
else
  kill -TERM "$PID"
  for i in $(seq 1 24); do kill -0 "$PID" 2>/dev/null || break; sleep 5; done
  if kill -0 "$PID" 2>/dev/null; then
    echo "STILL ALIVE after 120s — KILL"
    kill -KILL "$PID"; sleep 3
  fi
  echo "exited"
fi
for i in $(seq 1 12); do
  H=$(fuser /dev/dri/renderD128 /dev/kfd 2>/dev/null | tr -d ' ')
  [ -z "$H" ] && break
  sleep 5
done
fuser -v /dev/dri/renderD128 /dev/kfd 2>&1 || echo NO_HOLDERS
for b in "$D"/decode4x192k.irpf "$D"/prefill4x192k.irpf; do
  if [ -f "$b" ]; then ls -l "$b"; sha256sum "$b"; else echo "absent: $b"; fi
done
exit 0
