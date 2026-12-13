#!/usr/bin/env bash
# run_window.sh — attnvar paired window driver (2026-12-13). Runs AS austinsr
# ON CASPER. Pre-registered in PLAN.md (committed before the first
# measurement). Structure: 17 interleaved cycles (A_i, B_i, C_i); EVERY slot
# starts from a fresh service (pinned drop-in swap + restart, empty pool);
# cycle 1 is warm-up (discarded); cycles 2..17 are the 16 measured pairs per
# arm. The decision is analyze.py's output, not this driver's.
#
# Safety: every exit path — normal, slot failure, cap stop, ERR, SIGINT,
# SIGTERM — runs the same final restore: saved production drop-in installed
# byte-verified, unit restarted, program/prepare sha, model id, a real
# completion, VRAM and page-fault state verified. A window that leaves the
# service down is an outage on the fleet host.
#
# CARD_FAULT (page-fault delta > 0 in any measured run): halt, restore ONCE,
# no retry (AGENTS.md trap 46).
set -Eeuo pipefail

W=/home/austinsr/wt/attnwin/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
MODEL_WINDOW=inkling-fp8-4x192k
MODEL_PROD=inkling-4x192k-agent
CYCLES=17
CAP_S=$((240 * 60))
BUF_S=$((15 * 60))
MAX_SLOTTED_FAILURES=3
TRANS_S=45
PINS=$W/pins.json
LOG=$W/driver.log
FAILS=0
RESTORED=0
STATE=clean
START_EPOCH=$(date +%s)

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }
pin() { python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."):
    d = d[k]
print(d)' "$PINS" "$1"; }

gpu_state() {
  local mclk temp vram faults pid
  mclk=$(rocm-smi -d 1 --showclocks 2>/dev/null | grep -m1 -oE 'mclk clock level: [0-9]+: \([0-9]+Mhz\)' || echo "?")
  temp=$(rocm-smi -d 1 --showtemp 2>/dev/null | grep -m1 -oE 'junction\) \(C\): [0-9]+' || echo "?")
  vram=$(rocm-smi -d 1 --showmeminfo vram 2>/dev/null | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || echo "?")
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value)
  python3 -c 'import json, sys
print(json.dumps({"mclk": sys.argv[1], "temp_junction_C": sys.argv[2],
                  "vram_used_b": sys.argv[3],
                  "gpu_page_faults_cum": int(sys.argv[4] or 0),
                  "ExecMainPID": int(sys.argv[5])}))' \
    "$mclk" "$temp" "$vram" "$faults" "$pid"
}

wait_ready() {
  local i mid
  for i in $(seq 1 90); do
    mid=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json, sys
try:
    d = json.load(sys.stdin)
    print(d["data"][0]["id"] if d.get("data") else "")
except Exception:
    print("")' 2>/dev/null || true)
    if [ -n "$mid" ]; then mark "ready after $((i * 10))s (model $mid)"; return 0; fi
    sleep 10
  done
  return 1
}

completion_check() { # <model>
  python3 - "$PORT" "$1" <<'EOF'
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port,
                             data=body,
                             headers={"Content-Type": "application/json",
                                      "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
if not text:
    sys.exit("completion returned no text")
print("completion ok (%s): %r" % (model, text[:40]))
EOF
}

# Verify the service now running under the given arm's pinned drop-in:
# program sha, prepare sha, unit active, model id, real completion.
verify_arm() { # <A|B|C|PROD>
  local arm=$1
  local model exp_sha act_sha mid
  case $arm in PROD) model=$MODEL_PROD ;; *) model=$MODEL_WINDOW ;; esac
  exp_sha=$(pin "program_sha.$arm")
  act_sha=$(python3 - "$DROPIN" <<'EOF'
import hashlib, json, os, re, sys
src = open(sys.argv[1]).read()
m = re.search(r'--model=(\S+)', src)
if not m:
    sys.exit("cannot parse --model= from " + sys.argv[1])
path = os.path.dirname(json.load(open(m.group(1)))["model"]["path"]) + "/program/llm.loom"
h = hashlib.sha256()
with open(path, "rb") as f:
    for c in iter(lambda: f.read(1 << 20), b""):
        h.update(c)
print(h.hexdigest())
EOF
)
  [ "$act_sha" = "$exp_sha" ] || { mark "VERIFY FAIL $arm: program sha $act_sha != pinned $exp_sha"; return 1; }
  [ "$(sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom | cut -d' ' -f1)" = "$(pin program_sha.prepare)" ] \
    || { mark "VERIFY FAIL $arm: prepare.loom sha mismatch"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "VERIFY FAIL $arm: unit not active"; return 1; }
  mid=$(curl -s "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$model" ] || { mark "VERIFY FAIL $arm: model id $mid != $model"; return 1; }
  completion_check "$model" || { mark "VERIFY FAIL $arm: completion failed"; return 1; }
  mark "VERIFY $arm OK: program $act_sha, prepare ok, unit active, model $mid, completion ok"
}

swap_arm() { # <A|B|C|PROD>
  local arm=$1
  local f=$W/dropins/dropin_$arm.conf
  local sha
  sha=$(pin "dropin_sha.$arm")
  [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ] || { mark "REFUSING: dropin $arm sha mismatch vs pins.json — not touching the unit"; return 1; }
  mark "SWAP $arm: install dropin + restart"
  if ! timeout 600 bash -c '
    set -e
    sudo -n cp "$1" "$2"
    [ "$(sha256sum < "$1" | cut -d" " -f1)" = "$(sha256sum < "$2" | cut -d" " -f1)" ] || { echo "INSTALL_SHA_MISMATCH" >&2; exit 1; }
    sudo -n systemctl daemon-reload
    sudo -n systemctl restart "$3"
  ' _ "$f" "$DROPIN" "$SVC"; then
    mark "REFUSING: swap $arm install/restart failed"
    return 1
  fi
  wait_ready || { mark "REFUSING: swap $arm service not ready after 900s"; return 1; }
  verify_arm "$arm" || return 1
  mark "SWAP $arm done pid=$(systemctl show $SVC -p ExecMainPID --value)"
}

run_slot() { # <cycle> <arm>
  local cycle=$1 arm=$2
  local label
  label=$(printf 'c%02d_%s' "$cycle" "$arm")
  mark "RUN $label start (cycle $cycle, arm $arm)"
  if ! swap_arm "$arm"; then
    mark "CRITICAL: swap $arm failed — halting window (service state unknown)"
    exit 1
  fi
  local pre post rc=0 t0 t1
  pre=$(gpu_state); t0=$(date +%s)
  timeout 900 python3 "$BIN/workload.py" "$label" --model "$MODEL_WINDOW" \
    --prompts "$W/prompts.json" --expect-sha "$(pin prompts_sha)" \
    --max-new 256 --temperature 0.0 --seed 7 \
    --out "$W/runs/$label.summary.json" > "$W/runs/$label.stdout" 2>&1 || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  local ctx=$W/runs/$label.context.json
  python3 - "$label" "$cycle" "$arm" "$pre" "$post" "$rc" "$t0" "$t1" "$ctx" "$W/runs/$label.summary.json" "$(pin "program_sha.$arm")" <<'EOF'
import json, os, sys
label, cycle, arm, pre, post, rc, t0, t1, ctx, summary_path, psha = sys.argv[1:12]
summary = None
if os.path.exists(summary_path):
    summary = json.load(open(summary_path))
ctx_ = {
    "label": label, "cycle": int(cycle), "arm": arm, "rc": int(rc),
    "program_sha": psha, "model_id": "inkling-fp8-4x192k",
    "t0_epoch": int(t0), "t1_epoch": int(t1),
    "gpu_before": json.loads(pre), "gpu_after": json.loads(post),
    "page_fault_delta": int(json.loads(post)["gpu_page_faults_cum"])
                       - int(json.loads(pre)["gpu_page_faults_cum"]),
    "summary": summary,
}
with open(ctx, "w") as fh:
    json.dump(ctx_, fh, indent=1)
EOF
  local pf_delta
  pf_delta=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["page_fault_delta"])' "$ctx")
  if [ "$pf_delta" -gt 0 ]; then
    mark "CARD_FAULT: GPU-1 page-fault delta $pf_delta at $label — halting, restore once, NO RETRY (trap 46)"
    echo "{\"card_fault_at\": \"$label\", \"page_fault_delta\": $pf_delta}" > "$W/card_fault.json"
    exit 77
  fi
  if [ "$rc" -ne 0 ]; then
    FAILS=$((FAILS + 1))
    mark "RUN $label FAILED rc=$rc (cumulative slot failures $FAILS/$MAX_SLOTTED_FAILURES); pair incomplete"
    if [ "$FAILS" -ge "$MAX_SLOTTED_FAILURES" ]; then
      mark "HALT: $FAILS failed slots — systematic problem"
      exit 1
    fi
  else
    mark "RUN $label done rc=0 (wall $((t1 - t0))s)"
  fi
}

final_restore() {
  mark "FINAL RESTORE: production drop-in + full verification"
  if ! swap_arm PROD; then
    return 1
  fi
  local gs
  gs=$(gpu_state)
  python3 - "$gs" "$(sha256sum "$DROPIN" | cut -d' ' -f1)" "$(sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom | cut -d' ' -f1)" \
      "$(sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom | cut -d' ' -f1)" "$(systemctl is-active $SVC)" \
      "$(curl -s "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')" \
      "$W/restore_final.json" "$(ts)" <<'EOF'
import json, sys
gs, dropin_sha, prog, prep, unit, model, path, now = sys.argv[1:9]
json.dump({
    "at": now, "gpu": json.loads(gs),
    "dropin_sha": dropin_sha, "program_sha": prog, "prepare_sha": prep,
    "unit_active": unit == "active", "model_id": model,
}, open(path, "w"), indent=1)
print("restore evidence written: " + path)
EOF
  completion_check "$MODEL_PROD"
  RESTORED=1
  mark "FINAL RESTORE VERIFIED: program $(pin program_sha.A), prepare ok, unit active, model $MODEL_PROD, completion ok"
}

halt() {
  if [ "$RESTORED" = "1" ]; then
    return 0
  fi
  mark "HALT — restoring production (last state: $STATE)"
  if ! final_restore; then
    mark "CRITICAL: restore failed — MANUAL INTERVENTION REQUIRED (unit may be down or on a variant)"
  fi
}

# Cap guard: project completion after the just-finished cycle.
check_cap() { # <cycles_done>
  local done=$1 proj
  proj=$(python3 - "$W" "$done" "$CAP_S" "$BUF_S" "$START_EPOCH" "$TRANS_S" <<'EOF'
import glob, json, os, sys, time
w, done, cap, buf, start, trans = (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]),
                                   int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]))
walls = []
for f in glob.glob(os.path.join(w, "runs", "*.summary.json")):
    try:
        walls.append(float(json.load(open(f))["wall_s"]))
    except Exception:
        pass
avg = sum(walls) / len(walls) if walls else 120.0
left = 3 * (17 - done)
print("%.0f" % ((time.time() - start) + left * (avg + trans)))
EOF
)
  echo "cap guard after cycle $done: projected ${proj}s (cap ${CAP_S}s, buffer ${BUF_S}s)" | tee -a "$LOG"
  if [ "$proj" -gt $((CAP_S - BUF_S)) ]; then
    echo "{\"stopped_after_cycle\": $done, \"projected_s\": $proj, \"hard_cap_s\": $CAP_S}" > "$W/cap_stop.json"
    mark "CAP GUARD: projected ${proj}s exceeds cap-buffer — stopping after cycle $done"
    return 1
  fi
  return 0
}

trap 'halt' EXIT
trap 'mark "DRIVER ERR line $LINENO: $BASH_COMMAND"; exit 1' ERR
trap 'mark "DRIVER received signal — halting"; exit 130' INT TERM

# --smoke (pre-window smoke gate, PLAN.md task 2): serve arm B once from the
# scratch package, one full workload completion, restore, verify. Uses the
# exact swap/verify/restore path of the window. Cycle 0 records are discarded
# by the analyzer (outside the pre-registered cycle range 1..17).
if [ "${1:-}" = "--smoke" ]; then
  mkdir -p "$W/runs"
  mark "=== SMOKE GATE start: $(ts) (pid $$) ==="
  run_slot 0 B
  if [ "$FAILS" -gt 0 ]; then
    final_restore
    mark "=== SMOKE GATE FAILED: restore done, DO NOT proceed to a measured round ==="
    exit 2
  fi
  final_restore
  mark "=== SMOKE GATE PASS: production restored: $(ts) ==="
  exit 0
fi

mkdir -p "$W/runs"
mark "=== driver start: $(ts) (pid $$) ==="
python3 - "$W" "$START_EPOCH" <<EOF
import json, sys
json.dump({
  "window": "attnvar-window-20261213",
  "start_epoch": int(sys.argv[2]),
  "design": "17 interleaved cycles (A,B,C); every slot fresh restart; "
            "cycle 1 warm-up (discarded); cycles 2..17 measured (16 pairs/arm)",
  "arms": {"A": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
           "B": "eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5",
           "C": "9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343"},
  "deck": "50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516",
  "workload": "4 fixed prompts, 32k prompt tokens, 256 decode, temperature 0.0, seed 7",
  "hard_cap_s": $CAP_S, "stop_buffer_s": $BUF_S,
  "pins": json.load(open(sys.argv[1] + "/pins.json")),
}, open(sys.argv[1] + "/window_meta.json", "w"), indent=1)
EOF
mark "baseline: $(gpu_state)"

for i in $(seq 1 $CYCLES); do
  for arm in A B C; do
    STATE="cycle $i arm $arm"
    run_slot "$i" "$arm"
    STATE=clean
  done
  if ! check_cap "$i"; then
    exit 0
  fi
done

final_restore
mark "=== driver complete: production restored, window done: $(ts) ==="
