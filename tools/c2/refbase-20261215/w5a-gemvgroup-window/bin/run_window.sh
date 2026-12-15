#!/usr/bin/env bash
# run_window.sh — W5-A gemv-group fusion A/B window driver (2026-12-15).
# Runs AS austinsr ON CASPER. Pre-registered in PLAN.md (venus tree:
# tools/c2/refbase-20261215/w5a-gemvgroup-window/PLAN.md) BEFORE any
# measurement; this driver is mechanical — every decision number is
# analyze_w5a.py's output, never this driver's.
#
# Phases: P preflight pins -> backup -> draft0 drop-in -> A admission probe
# -> E equivalence gate (E0 A, E1 A, E2 B; abort on any difference) ->
# T t=1 no-regression probes (A,B,A,B,A,B) -> W 17 timing cycles
# (1 warm-up + 16 measured adjacent pairs, AB/BA alternating, fresh restart
# per slot) -> [X extension cycles 18..33 iff the pre-registered trigger
# fires: 16 complete pairs, median rT <= 0.995, count(rT<1) in {10,11}] ->
# R final restore.
#
# Safety: every exit path — normal, refusal, cap stop, ERR, SIGINT, SIGTERM —
# runs the same final restore: production program (113c95b7…) + production
# drop-in (7c5804bf…) byte-verified, unit restarted, program/prepare sha,
# model id, a real completion, page-fault state verified. A window that
# leaves the service down is an outage on the fleet host.
#
# CARD_FAULT (page-fault delta > 0 in any run): halt, restore ONCE, no retry
# (trap 46).
set -Eeuo pipefail

W=/home/austinsr/wt/w5a-gemvgroup/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
MODEL_WINDOW=inkling-fp8-4x192k
MODEL_PROD=inkling-4x192k-agent
CYCLES=17            # 1 warm-up + 16 measured
EXT_CYCLES=33        # extension end (16 more pairs) iff trigger fires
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
sha() { sha256sum "$1" | cut -d' ' -f1; }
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
  local i r
  for i in $(seq 1 90); do
    r=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?")
    if [ "$r" = "ready" ]; then mark "ready after $((i * 10))s"; return 0; fi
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

# Verify the service now running serves the given arm's pinned program.
verify_served() { # <A|B>
  local arm=$1 exp act mid
  exp=$(pin "program_sha.$arm")
  act=$(sha "$PKG/program/llm.loom")
  [ "$act" = "$exp" ] || { mark "VERIFY FAIL $arm: program sha $act != pinned $exp"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "VERIFY FAIL $arm: unit not active"; return 1; }
  mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$MODEL_WINDOW" ] || { mark "VERIFY FAIL $arm: model id $mid != $MODEL_WINDOW"; return 1; }
  completion_check "$MODEL_WINDOW" || { mark "VERIFY FAIL $arm: completion failed"; return 1; }
  mark "VERIFY $arm OK: program $act, unit active, model $mid, completion ok"
}

# Install an arm's program: staged file -> .new -> sha verify -> atomic mv -> read-back.
install_program() { # <A|B>
  local arm=$1 src exp nsha lsha
  src=$W/prog_$arm.loom
  exp=$(pin "program_sha.$arm")
  [ "$(sha "$src")" = "$exp" ] || { mark "REFUSING: staged prog_$arm.loom sha $(sha "$src") != pinned $exp"; return 1; }
  cp "$src" "$PKG/program/llm.loom.new" || { mark "REFUSING: cp to llm.loom.new failed"; return 1; }
  nsha=$(sha "$PKG/program/llm.loom.new")
  if [ "$nsha" != "$exp" ]; then
    rm -f "$PKG/program/llm.loom.new"
    mark "REFUSING: llm.loom.new sha $nsha != pinned $exp — removed, live program untouched"
    return 1
  fi
  mv "$PKG/program/llm.loom.new" "$PKG/program/llm.loom" || { mark "CRITICAL: mv over llm.loom failed"; return 1; }
  lsha=$(sha "$PKG/program/llm.loom")
  [ "$lsha" = "$exp" ] || { mark "CRITICAL: llm.loom sha after mv $lsha != pinned $exp"; return 1; }
  mark "program $arm installed + read back: $exp"
}

run_slot() { # <label> <cycle> <phase> <arm> [strict|lenient] [extra workload args...]
  local label=$1 cycle=$2 phase=$3 arm=$4 mode=$5; shift 5
  local extra="$*"
  mark "RUN $label start (phase $phase, cycle $cycle, arm $arm, mode $mode)"
  if ! install_program "$arm"; then
    mark "CRITICAL: install $arm failed — halting window (service state unknown)"
    exit 1
  fi
  sudo -n systemctl restart "$SVC" || { mark "CRITICAL: restart failed"; exit 1; }
  if ! wait_ready; then mark "CRITICAL: service not ready after 900s at $label"; exit 1; fi
  if ! verify_served "$arm"; then mark "CRITICAL: verify failed at $label"; exit 1; fi
  local pre post rc=0 t0 t1
  pre=$(gpu_state); t0=$(date +%s)
  # shellcheck disable=SC2086
  timeout 900 python3 "$BIN/w5a_workload.py" "$label" --model "$MODEL_WINDOW" \
    --prompts "$W/prompts.json" --expect-sha "$(pin prompts_sha)" \
    --max-new 256 --temperature 0.0 --seed 7 \
    --text-dir "$W/runs/text" $extra \
    --out "$W/runs/$label.summary.json" > "$W/runs/$label.stdout" 2>&1 || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  local ctx=$W/runs/$label.context.json
  python3 - "$label" "$cycle" "$phase" "$arm" "$mode" "$pre" "$post" "$rc" "$t0" "$t1" "$ctx" \
      "$W/runs/$label.summary.json" "$(pin program_sha.$arm)" "$(sha $PKG/program/llm.loom)" <<'EOF'
import json, os, sys
(label, cycle, phase, arm, mode, pre, post, rc, t0, t1, ctx, summary_path, psha_pin, psha_disk) = sys.argv[1:15]
summary = None
if os.path.exists(summary_path):
    summary = json.load(open(summary_path))
ctx_ = {
    "label": label, "cycle": int(cycle), "phase": phase, "arm": arm, "mode": mode,
    "rc": int(rc), "program_sha_pinned": psha_pin, "program_sha_onDisk": psha_disk,
    "model_id": "inkling-fp8-4x192k",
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
    if [ "$mode" = "strict" ]; then
      mark "CRITICAL: strict-phase run $label failed rc=$rc — halting (equivalence/probe data incomplete)"
      exit 1
    fi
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
  mark "FINAL RESTORE: production program + production drop-in + full verification"
  # 1. program from backup, .new + sha verify + mv
  local exp; exp=$(pin program_sha.A)
  [ "$(sha $W/backup/llm.loom.prod)" = "$exp" ] || { mark "CRITICAL: program backup sha mismatch — not installing"; return 1; }
  cp "$W/backup/llm.loom.prod" "$PKG/program/llm.loom.new"
  [ "$(sha $PKG/program/llm.loom.new)" = "$exp" ] || { rm -f "$PKG/program/llm.loom.new"; mark "CRITICAL: restored .new sha mismatch"; return 1; }
  mv "$PKG/program/llm.loom.new" "$PKG/program/llm.loom"
  [ "$(sha $PKG/program/llm.loom)" = "$exp" ] || { mark "CRITICAL: restored llm.loom sha mismatch"; return 1; }
  mark "program restored: $exp"
  # 2. production drop-in byte-identical + restart
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: drop-in backup sha mismatch"; return 1; }
  sudo -n cp "$W/backup/10-variant.conf.prod" "$DROPIN" || { mark "CRITICAL: drop-in install failed"; return 1; }
  [ "$(sha "$DROPIN")" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: installed drop-in sha mismatch"; return 1; }
  mark "drop-in restored byte-identical: $(pin dropin_sha.PROD)"
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart "$SVC"
  # 3. verify
  wait_ready || { mark "CRITICAL: service not ready after restore — MANUAL INTERVENTION REQUIRED"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "CRITICAL: unit not active after restore"; return 1; }
  [ "$(sha $PKG/program/llm.loom)" = "$exp" ] || { mark "CRITICAL: program sha wrong after restore"; return 1; }
  [ "$(sha $PKG/program/prepare.loom)" = "$(pin program_sha.prepare)" ] || { mark "CRITICAL: prepare sha wrong after restore"; return 1; }
  local mid; mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$MODEL_PROD" ] || { mark "CRITICAL: model id $mid != $MODEL_PROD after restore"; return 1; }
  completion_check "$MODEL_PROD" || { mark "CRITICAL: completion failed after restore"; return 1; }
  local gs; gs=$(gpu_state)
  python3 - "$gs" "$(sha $DROPIN)" "$(sha $PKG/program/llm.loom)" "$(sha $PKG/program/prepare.loom)" \
      "$(systemctl is-active $SVC)" "$mid" "$W/restore_receipt.json" "$(ts)" <<'EOF'
import json, sys
gs, dropin_sha, prog, prep, unit, model, path, now = sys.argv[1:9]
json.dump({
    "at": now, "gpu": json.loads(gs),
    "dropin_sha": dropin_sha, "program_sha": prog, "prepare_sha": prep,
    "unit_active": unit == "active", "model_id": model,
}, open(path, "w"), indent=1)
print("restore evidence written: " + path)
EOF
  RESTORED=1
  mark "FINAL RESTORE VERIFIED: program $exp, prepare ok, unit active, model $mid, completion ok"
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
  local done=$1 proj cap_total
  cap_total=$((CYCLES + (EXTENSION ? EXT_CYCLES - CYCLES : 0)))
  proj=$(python3 - "$W" "$done" "$CAP_S" "$BUF_S" "$START_EPOCH" "$TRANS_S" "$cap_total" <<'EOF'
import glob, json, os, sys, time
w, done, cap, buf, start, trans, cap_total = (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]),
                                   int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7]))
walls = []
for f in glob.glob(os.path.join(w, "runs", "*.summary.json")):
    try:
        walls.append(float(json.load(open(f))["wall_s"]))
    except Exception:
        pass
avg = sum(walls) / len(walls) if walls else 120.0
left = max(0, cap_total - done)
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

# Pre-registered extension trigger (mechanical, not a decision): after the 16
# measured pairs, EXTEND iff 16 complete pairs AND median(rT) <= 0.995 AND
# count(rT<1) in {10,11}, where rT = decode_time_sum(B)/decode_time_sum(A).
extension_trigger() {
  python3 - "$W" <<'EOF'
import glob, json, os, sys
w = sys.argv[1]
def load(cyc, arm):
    fn = os.path.join(w, "runs", "c%02d_%s.context.json" % (cyc, arm.lower()))
    if not os.path.exists(fn):
        return None
    ctx = json.load(open(fn))
    s = ctx.get("summary")
    if ctx.get("rc") != 0 or not s:
        return None
    return float(s["decode_time_sum"])
ratios = []
for c in range(2, 18):
    a, b = load(c, "A"), load(c, "B")
    if a and b:
        ratios.append(b / a)
if len(ratios) != 16:
    print("STOP n=%d complete pairs (need 16)" % len(ratios))
    sys.exit(1)
xs = sorted(ratios)
med = (xs[7] + xs[8]) / 2.0
fav = sum(1 for r in ratios if r < 1.0)
if med <= 0.995 and fav in (10, 11):
    print("EXTEND median(rT)=%.4f fav=%d/16" % (med, fav))
    sys.exit(0)
print("STOP median(rT)=%.4f fav=%d/16" % (med, fav))
sys.exit(1)
EOF
}

trap 'halt' EXIT
trap 'mark "DRIVER ERR line $LINENO: $BASH_COMMAND"; exit 1' ERR
trap 'mark "DRIVER received signal — halting"; exit 130' INT TERM

mkdir -p "$W/runs/text"
mark "=== driver start: $(ts) (pid $$) ==="

# ---- phase P: preflight pins (fail closed on any mismatch) -----------------
mark "PREFLIGHT"
[ "$(sha $W/prog_A.loom)" = "$(pin program_sha.A)" ] || { mark "PREFLIGHT FAIL: prog_A.loom sha"; exit 1; }
[ "$(sha $W/prog_B.loom)" = "$(pin program_sha.B)" ] || { mark "PREFLIGHT FAIL: prog_B.loom sha"; exit 1; }
[ "$(sha $PKG/program/llm.loom)" = "$(pin program_sha.A)" ] || { mark "PREFLIGHT FAIL: live program is not arm A / 113c95b7"; exit 1; }
[ "$(sha $DROPIN)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: live drop-in sha != production"; exit 1; }
[ "$(sha $PKG/program/prepare.loom)" = "$(pin program_sha.prepare)" ] || { mark "PREFLIGHT FAIL: prepare sha"; exit 1; }
[ "$(sha $W/prompts.json)" = "$(pin prompts_sha)" ] || { mark "PREFLIGHT FAIL: prompts sha"; exit 1; }
[ "$(sha /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json)" = "$(pin deck_sha.draft0)" ] || { mark "PREFLIGHT FAIL: draft0 deck sha"; exit 1; }
[ "$(sha /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json)" = "$(pin deck_sha.prod)" ] || { mark "PREFLIGHT FAIL: prod deck sha"; exit 1; }
[ "$(systemctl is-active $SVC)" = "active" ] || { mark "PREFLIGHT FAIL: unit not active"; exit 1; }
mark "preflight ok: all pins match; baseline gpu: $(gpu_state)"

# ---- backups (once; never overwritten) --------------------------------------
if [ -f "$W/backup/llm.loom.prod" ]; then
  [ "$(sha $W/backup/llm.loom.prod)" = "$(pin program_sha.A)" ] || { mark "PREFLIGHT FAIL: existing program backup sha mismatch"; exit 1; }
else
  cp "$PKG/program/llm.loom" "$W/backup/llm.loom.prod"
  echo "$(pin program_sha.A)  llm.loom.prod" > "$W/backup/llm.loom.prod.sha256"
  [ "$(sha $W/backup/llm.loom.prod)" = "$(pin program_sha.A)" ] || { mark "PREFLIGHT FAIL: program backup sha"; exit 1; }
  mark "backup: program saved $(pin program_sha.A)"
fi
if [ -f "$W/backup/10-variant.conf.prod" ]; then
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: existing drop-in backup sha mismatch"; exit 1; }
else
  cp "$DROPIN" "$W/backup/10-variant.conf.prod"
  echo "$(pin dropin_sha.PROD)  10-variant.conf.prod" > "$W/backup/10-variant.conf.prod.sha256"
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: drop-in backup sha"; exit 1; }
  mark "backup: drop-in saved $(pin dropin_sha.PROD)"
fi

python3 - "$W" "$(sha256sum $BIN/run_window.sh | cut -d' ' -f1)" "$(sha256sum $BIN/w5a_workload.py | cut -d' ' -f1)" "$START_EPOCH" <<EOF
import json, sys
w, driver_sha, workload_sha, start = sys.argv[1:5]
json.dump({
  "window": "w5a-gemvgroup-window-20261215",
  "start_epoch": int(start),
  "design": "equivalence gate E0/E1/E2 -> t=1 probes -> 17 cycles "
            "(1 warm-up + 16 measured adjacent pairs, AB/BA alternating, "
            "fresh restart per slot) -> optional extension 18..33 -> restore",
  "arms": {"A": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
           "B": "3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618"},
  "deck": "50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516",
  "workload": "4 fixed prompts (33,390 prompt tokens each), 256 decode, "
              "temperature 0.0, seed 7; t=1 probes single-session",
  "decision": "PASS iff median(rT)<=0.995 and >=12/16 favor B; 10-11 -> extend 32; "
              "t=1 probe >0.5% regression blocks PASS; analyzer decides",
  "hard_cap_s": $CAP_S, "stop_buffer_s": $BUF_S,
  "driver_sha": driver_sha, "workload_sha": workload_sha,
  "pins": json.load(open(w + "/pins.json")),
}, open(w + "/window_meta.json", "w"), indent=1)
EOF

# ---- phase D: draft0 drop-in (constant for the whole window) ----------------
mark "DROPIN: install draft0"
[ "$(sha $W/dropins/dropin_draft0.conf)" = "$(pin dropin_sha.D0)" ] || { mark "REFUSING: draft0 drop-in sha mismatch vs pins"; exit 1; }
sudo -n cp "$W/dropins/dropin_draft0.conf" "$DROPIN" || { mark "REFUSING: drop-in install failed"; exit 1; }
[ "$(sha "$DROPIN")" = "$(pin dropin_sha.D0)" ] || { mark "REFUSING: installed drop-in sha mismatch"; exit 1; }
sudo -n systemctl daemon-reload
sudo -n systemctl restart "$SVC"
wait_ready || { mark "REFUSING: not ready after draft0 install"; exit 1; }
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "$MODEL_WINDOW" ] || { mark "REFUSING: model id $MID != $MODEL_WINDOW"; exit 1; }
mark "dropin draft0 active: model $MID, program $(sha $PKG/program/llm.loom)"

# ---- phase A: admission-ceiling evidence (PLAN Addendum A) -------------------
# The first run of this window (2026-12-15T14:27Z) fired the 5-request admission
# probe, recorded 5 HTTP completions, and halted per PLAN §2 (fail closed).
# The decode-rate signature test (concurrency_probe.py) then established that
# the service multiplexes decode into <=4 rows and excess sessions QUEUE, so
# t>4 decode rows are unreachable (measured — Addendum A). This phase now
# verifies that evidence exists instead of re-firing the probe.
[ -f "$W/concurrency_probe.json" ] || { mark "PREFLIGHT FAIL: concurrency_probe.json missing — Addendum A evidence absent"; exit 1; }
ADMIT=$(python3 -c 'import json; d=json.load(open("'"$W"'/concurrency_probe.json")); print("probes=%d restored=%s error=%s" % (len(d.get("probes", [])), bool(d.get("restore")), d.get("error")))')
[ -n "$ADMIT" ] || { mark "PREFLIGHT FAIL: could not read concurrency_probe.json"; exit 1; }
mark "admission ceiling: Addendum A evidence present ($ADMIT); decode rows capped at 4 (excess sessions queue, measured); t=8 probe infeasible"

# ---- phase E: equivalence gate (BEFORE any timing) --------------------------
mark "EQUIVALENCE GATE start"
run_slot e0_a 0 equiv A strict
run_slot e1_a 0 equiv A strict
run_slot e2_b 0 equiv B strict
timeout 60 python3 "$BIN/compare_equiv.py" "$W" 2>&1 | tee -a "$LOG"
EQUIV_DEC=$(python3 -c 'import json; print(json.load(open("'"$W"'/equivalence_gate.json"))["decision"])')
if [ "$EQUIV_DEC" != "EQUIV_PASS" ]; then
  mark "EQUIVALENCE GATE $EQUIV_DEC — aborting window (no timing is collected on a build that is not content-identical); restore via trap"
  exit 1
fi
mark "EQUIVALENCE GATE EQUIV_PASS — E0==E1==E2 byte-identical on all 4 sessions"

# ---- phase T: t=1 no-regression probes (3 adjacent pairs per arm) -----------
mark "T=1 PROBES start (single-session; t=8 declared infeasible: max_sessions=4)"
i=1
for arm in A B A B A B; do
  run_slot "t1_${arm,,}${i}" 0 t1probe "$arm" strict
  if [ "$arm" = "B" ]; then i=$((i + 1)); fi
done
timeout 60 python3 "$BIN/compare_t1.py" "$W" 2>&1 | tee -a "$LOG"
T1_DEC=$(python3 -c 'import json; print(json.load(open("'"$W"'/t1_probe.json"))["decision"])')
if [ "$T1_DEC" != "T1_TEXT_PASS" ]; then
  mark "T=1 PROBE $T1_DEC — text mismatch across arms at t=1; aborting (EQUIV_BREACH); restore via trap"
  exit 1
fi
mark "t=1 probes recorded (text identical across arms; medians -> analyzer)"

# ---- phase W: 17 timing cycles (warm-up + 16 measured) ----------------------
EXTENSION=0
CAP_STOPPED=0
for i in $(seq 1 $CYCLES); do
  if [ $((i % 2)) -eq 1 ]; then order="A B"; else order="B A"; fi
  for arm in $order; do
    STATE="cycle $i arm $arm"
    run_slot "$(printf 'c%02d_%s' "$i" "${arm,}")" "$i" measure "$arm" lenient
    STATE=clean
  done
  if ! check_cap "$i"; then
    CAP_STOPPED=1
    break
  fi
done

# ---- phase X: extension trigger (mechanical application of the pre-reg) -----
if [ "$CAP_STOPPED" = "1" ]; then
  mark "extension skipped: window stopped by cap guard"
elif [ "$FAILS" -eq 0 ]; then
  if extension_trigger; then
    mark "EXTENSION TRIGGER FIRED — running cycles 18..$EXT_CYCLES (16 further pairs)"
    EXTENSION=1
    for i in $(seq $((CYCLES + 1)) $EXT_CYCLES); do
      if [ $((i % 2)) -eq 1 ]; then order="A B"; else order="B A"; fi
      for arm in $order; do
        STATE="extension cycle $i arm $arm"
        run_slot "$(printf 'c%02d_%s' "$i" "${arm,}")" "$i" extension "$arm" lenient
        STATE=clean
      done
      if ! check_cap "$i"; then
        break
      fi
    done
  else
    mark "extension trigger: not fired ($(extension_trigger || true)) — stopping at cycle $CYCLES"
  fi
else
  mark "extension trigger: skipped ($FAILS failed slots — window UNDERPOWERED path)"
fi

final_restore
mark "=== driver complete: production restored, window done: $(ts) ==="