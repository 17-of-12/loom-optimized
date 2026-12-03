#!/bin/bash
# runarm192k.sh <deck.json> <model-id> <tag> <chars> [mode]
#   mode: "" (default, timed block) | smoke (start + registration + snapshot, no requests)
#         | quality (quality.py, mt 128) | quality2 (quality2.py, mt 512)
#         | quality192k (quality192k.py, mt 512 at the measured 192K depth)
#   one 192K arm on strix-play for the apu192k-20261203 A/B window.
#   In smoke mode PROMPT_TARGET=<tokens> additionally runs promptchars.py against the live server
#   (that is how the window measures its prompt on the same server it measures with) before that
#   server is stopped.
#
# Derived from ~/apuprof/runarmN.sh (itself the strix-play copy of the balthasar harness). The
# server invocation is identical to the harness: same binary (~/apuprof/apuproc, sha256
# 1db8c4d0cdf4787af6a685dd945802eb559e15e3948a931b446fb6a6570fa71d — byte-identical to
# /home/austinsr/loom03/bin/loom-serve), same device URI, --pool_backing=elastic
# --memory_bytes=28gib, --listen=0.0.0.0:8402, same dispatch-events/executable-metadata profiling
# flags, same TERM-then-KILL sequence, same driver.py invocation shape.
#
# Three deliberate changes, all required by the window spec:
#  1. driver args are `--new 5 --cached 0 --max-tokens 512 --chars $CHARS` (the pre-registered
#     per-block shape: 5 fresh 192K requests at max_tokens 512) instead of `--new 4` / mt 256.
#     The two built-in pings driver.py always sends stay in the log as harness burn-in and are
#     never measured by the gate. In quality/quality2 mode the timed driver pass is skipped.
#  2. the /v1/status + /metrics snapshot (pool committed/cached/peak, prefix_cache_endpoints) is
#     taken BEFORE the server is stopped: runarmN.sh kills the server first and never reads it,
#     and pool state only exists while the server is up. (The IREE dispatch dump in the serve log
#     is itself only written at exit, so kernel totals are still read after the kill.)
#  3. the regime sampler runs for exactly the measured window — started after registration, stopped
#     once the measurement and the snapshot are done — so the gate never averages samples taken
#     after the arm finished (runarmN.sh callers passed regime.sh a fixed wall duration).
#
# Outputs in $OUT (default /home/austinsr/apu192k-20261203):
#   serve-<TAG>.log  driver-<TAG>.jsonl  regime-<TAG>.log  status-<TAG>.json  metrics-<TAG>.txt
#   snapshot-<TAG>.json  kern-<TAG>.json  quality-<TAG>.jsonl (quality modes)  dmesg-<TAG>.txt
set -u
DECK="$1"; MODEL="$2"; TAG="$3"; CHARS="${4:-0}"; MODE="${5:-}"
OUT="${OUT:-/home/austinsr/apu192k-20261203}"
PROF=/home/austinsr/apuprof
URL=http://127.0.0.1:8402
BIN=$PROF/apuproc
LOG=$OUT/serve-$TAG.log

[ -f "$DECK" ] || { echo "ARM $TAG: ABORT deck missing $DECK"; exit 2; }
case "$MODE" in
  smoke) [ -n "${PROMPT_TARGET:-}" ] || CHARS=0 ;;   # smoke without a prompt target needs no chars
  *)     [ "$CHARS" -gt 0 ] 2>/dev/null || { echo "ARM $TAG: ABORT chars=$CHARS"; exit 2; } ;;
esac
[ -x "$BIN" ] || { echo "ARM $TAG: ABORT no $BIN"; exit 2; }
[ -f "$PROF/driver.py" ] || { echo "ARM $TAG: ABORT no $PROF/driver.py"; exit 2; }
mkdir -p "$OUT" || exit 2
LIBDIR=$(dirname $(find ~/loom03 -name libiree.so | head -1))
[ -n "$LIBDIR" ] || { echo "ARM $TAG: ABORT no libiree under ~/loom03"; exit 2; }

if [ -f "$OUT/pid" ] && kill -0 "$(cat "$OUT/pid")" 2>/dev/null; then
  kill -TERM "$(cat "$OUT/pid")" 2>/dev/null; sleep 3; fi
if ss -ltn | grep -q ":8402 "; then echo "ARM $TAG: ABORT port 8402 busy"; exit 2; fi

: > "$LOG"
env LD_LIBRARY_PATH=$LIBDIR nohup "$BIN" \
  --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
  --model="$DECK" --pool_backing=elastic --memory_bytes=28gib --listen=0.0.0.0:8402 \
  --device_profiling_mode=dispatch-events,executable-metadata \
  --device_profiling_flush_interval_ms=5 --print_device_statistics >> "$LOG" 2>&1 &
PID=$!; echo $PID > "$OUT/pid"

T0=$(date +%s); READY=""
for i in $(seq 1 200); do                    # 200 x 3 s = the spec's 600 s registration budget
  sleep 3
  grep -q "\"address\":\"0.0.0.0:8402\"" "$LOG" 2>/dev/null && READY=1 && break
  kill -0 $PID 2>/dev/null || { echo "ARM $TAG: ABORT process died t=$(( $(date +%s)-T0 ))s"; tail -3 "$LOG"; exit 3; }
done
[ -z "$READY" ] && { echo "ARM $TAG: ABORT not ready in 600s"; tail -5 "$LOG"; exit 3; }
echo "ARM $TAG: ready t=$((i*3))s pid=$PID $(date -u +%FT%TZ)" | tee -a "$OUT/arms.log"

REG=""
for j in $(seq 1 200); do                    # registration: ready (spec step 3, 600 s)
  REG=$(curl -s -m 5 $URL/v1/status 2>/dev/null | python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print(d[\"data\"][0][\"loom\"][\"registration\"])
except Exception: print(\"\")" 2>/dev/null)
  [ "$REG" = "ready" ] && break
  kill -0 $PID 2>/dev/null || { echo "ARM $TAG: ABORT server died while polling registration"; exit 3; }
  sleep 3
done
echo "ARM $TAG: registration=$REG t=$(( $(date +%s)-T0 ))s" | tee -a "$OUT/arms.log"
curl -s -m 5 $URL/v1/models > "$OUT/models-$TAG.json"
if [ "$REG" != "ready" ]; then
  python3 $PROF/snap192k.py $URL "$OUT" "$TAG" || true
  kill -TERM $PID 2>/dev/null; sleep 5; kill -9 $PID 2>/dev/null
  echo "ARM $TAG: FAILED registration=$REG" >> "$OUT/arms.log"
  exit 3
fi

# smoke mode with a prompt target: measure the prompt on this live server, then stop
if [ "$MODE" = "smoke" ] && [ -n "${PROMPT_TARGET:-}" ]; then
  timeout 1800 python3 $PROF/promptchars.py $URL "$MODEL" "$PROMPT_TARGET" 512 196608 \
      "$OUT/prompt$PROMPT_TARGET.json" | tee "$OUT/promptchars-$TAG.txt"
  RC=$?
  python3 $PROF/snap192k.py $URL "$OUT" "$TAG" || true
  kill -TERM $PID 2>/dev/null; sleep 5; kill -9 $PID 2>/dev/null
  echo "ARM $TAG: smoke+bisect rc=$RC $(date -u +%FT%TZ)" >> "$OUT/arms.log"
  exit $RC
fi

# --- measurement --------------------------------------------------------------
REGIME_PID=""
if [ "${NOREGIME:-}" != "1" ] && [ "$MODE" != "smoke" ]; then
  bash $PROF/regime192k.sh "$TAG" "$OUT" "${REGIME_DELAY:-12}" "${REGIME_INTERVAL:-30}" >/dev/null 2>&1 &
  REGIME_PID=$!
fi

RC_DRIVER=0
if [ -z "$MODE" ]; then
  timeout ${DRIVER_TIMEOUT:-5400} python3 $PROF/driver.py --url $URL --model $MODEL --tag $TAG \
      --mode run --chars $CHARS --new 5 --cached 0 --max-tokens 512 2>&1 \
    | tee "$OUT/driver-$TAG.jsonl"
  RC_DRIVER=${PIPESTATUS[0]}
fi

# --- quality probes (winning arm only), same live server ----------------------
QSCRIPT=""
[ "$MODE" = "quality" ] && QSCRIPT=$PROF/quality.py
[ "$MODE" = "quality2" ] && QSCRIPT=$PROF/quality2.py
if [ -n "$QSCRIPT" ]; then
  : > "$OUT/quality-$TAG.jsonl"
  for check in needle arith; do
    timeout 3600 python3 $QSCRIPT $URL $MODEL "$TAG" "$check" 2>&1 | tee -a "$OUT/quality-$TAG.jsonl"
  done
fi
if [ "$MODE" = "quality192k" ]; then
  : > "$OUT/quality-$TAG.jsonl"
  for check in needle arith; do
    timeout 3600 python3 $PROF/quality192k.py $URL $MODEL "$TAG" "$check" "$CHARS" 512 2>&1 \
      | tee -a "$OUT/quality-$TAG.jsonl"
  done
fi

# --- snapshot BEFORE the server stops ----------------------------------------
SNAP_OK=1
python3 $PROF/snap192k.py $URL "$OUT" "$TAG" || SNAP_OK=0
[ -n "$REGIME_PID" ] && kill -TERM $REGIME_PID 2>/dev/null
# (regime192k.sh writes straight into $OUT; the harness ~/apuprof/regime.sh hardcodes its own path,
#  which is why the window has its own sampler — see the header of regime192k.sh)

# --- stop the server, then read the exit-time IREE dispatch dump --------------
kill -TERM $PID
for i in $(seq 1 45); do kill -0 $PID 2>/dev/null || break; sleep 2; done
kill -9 $PID 2>/dev/null
sleep 2
grep -q "no profiling records" "$LOG" && echo "ARM $TAG: WARNING no profiling records" | tee -a "$OUT/arms.log"
python3 $PROF/kern192k.py "$LOG" "$OUT/kern-$TAG.json" | tee -a "$OUT/arms.log"
(dmesg 2>/dev/null || sudo -n dmesg 2>/dev/null) | grep -iE "gcvm|amdgpu|kfd" | tail -40 > "$OUT/dmesg-$TAG.txt" 2>/dev/null
echo "ARM $TAG: done rc_driver=$RC_DRIVER snap=$SNAP_OK $(date -u +%FT%TZ)" >> "$OUT/arms.log"
exit $RC_DRIVER
