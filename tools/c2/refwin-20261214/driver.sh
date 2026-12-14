#!/usr/bin/env bash
# driver.sh — reference R9700 program on casper: c4_steady + 4x33K workload + dispatch capture.
set -Eeuo pipefail
W=/home/austinsr/refwin-20261214
SVC=loom-serve-gfx12
PORT=8402
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/99-refwin.conf
REF=/home/austinsr/ref9700-scratch
BUNDLE=$W/ref-step.irpf
LOG=$W/driver.log
PROG=/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom
EXPECT_PROG=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
EXPECT_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
MODEL=thinkingmachines/Inkling-2-Mini

mkdir -p "$W"; touch "$LOG"
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }

status_json() {
  curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin)
    m=(d.get("data") or [{}])[0].get("loom", {}) if isinstance(d, dict) else {}
    print(m.get("registration","?"), "|", json.dumps(m.get("error"))[:300])
except Exception:
    print("?")' || true
}

wait_ref() { # returns 0 ready, 3 failed, 1 timeout
  local i s
  for i in $(seq 1 300); do
    s=$(status_json)
    case "$s" in
      ready*) echo "$s"; return 0;;
      failed*) echo "$s"; return 3;;
    esac
    sleep 3
  done
  echo "timeout: $s"; return 1
}

wait_prod() {
  local i mid
  for i in $(seq 1 90); do
    mid=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin); print(d["data"][0]["id"] if d.get("data") else "")
except Exception: print("")' || true)
    if [ -n "$mid" ]; then echo "$mid"; return 0; fi
    sleep 2
  done
  return 1
}

restore() {
  local rc=$?
  trap - EXIT
  mark "restore start (rc=$rc)"
  sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
  sudo -n rm -f "$DROPIN"
  sudo -n systemctl daemon-reload
  sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
  sudo -n systemctl start "$SVC" || true
  if m=$(wait_prod); then mark "restore: model $m active=$(systemctl is-active $SVC)"; else mark "RESTORE FAIL: model not listed"; fi
  mark "restore: program=$(sha256sum $PROG | cut -d' ' -f1)"
  mark "restore done"
  exit "$rc"
}
trap restore EXIT

mark "PRE unit=$(systemctl is-active $SVC) pid=$(systemctl show $SVC -p ExecMainPID --value) program=$(sha256sum $PROG | cut -d' ' -f1)"
[ "$(sha256sum $PROG | cut -d' ' -f1)" = "$EXPECT_PROG" ] || { mark "REFUSING: prod program sha mismatch"; exit 3; }

sudo -n tee "$DROPIN" >/dev/null <<'CONF'
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295 --model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700 --pool_backing=fixed --workers=8 --listen=127.0.0.1:8402 --device_profiling_mode=dispatch-events --device_profiling_output=/home/austinsr/refwin-20261214/ref-step.irpf --device_profiling_flush_interval_ms=100
CONF
sudo -n systemctl daemon-reload
sudo -n systemctl stop "$SVC"
for i in $(seq 1 30); do [ "$(systemctl is-active $SVC || true)" = "inactive" ] && break; sleep 2; done
sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
rm -f "$BUNDLE"
sudo -n systemctl start "$SVC"
if m=$(wait_ref); then mark "reference ready: $m"; else rc=$?; mark "REFERENCE NOT READY rc=$rc: $m"; exit 1; fi

mark "c4_steady start"
python3 "$W/c4_steady.py" "http://127.0.0.1:$PORT" 4 --model "$MODEL" --log "$W/perf_log.jsonl" 2>&1 | tee -a "$LOG"

mark "4x33K workload start"
python3 "$W/workload.py" refwin --model "$MODEL" --prompts "$W/prompts.json" \
  --expect-sha "$EXPECT_PROMPTS" --max-new 16 --temperature 0.0 --seed 7 --nsess 4 \
  --out "$W/summary.json" 2>&1 | tee -a "$LOG"
mark "workload done"

mark "stopping reference to flush bundle"
sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
sleep 2
ls -la "$BUNDLE" 2>/dev/null | tee -a "$LOG" || mark "NO BUNDLE"
sha256sum "$BUNDLE" 2>/dev/null | tee -a "$LOG" || true
exit 0
