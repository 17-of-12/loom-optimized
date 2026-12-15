#!/usr/bin/env bash
# run_window.sh — W9-A combined-candidate window driver (2026-12-15), PRODUCTION deck.
# Runs AS austinsr ON CASPER. Pre-registered in PLAN.md (venus tree:
# tools/c2/refbase-20261215/w9a-combined-proddeck/PLAN.md) BEFORE any
# measurement; this driver is mechanical — every decision number is
# analyze_w9a.py's output, never this driver's.
#
# Arms: A = pristine monolith 113c95b7 (= production), B = combined candidate
#       534f6e73 (W4-B gemv group fusion + W6-D FK1-lite + W7-B FK3-sound).
# Deck: PRODUCTION deck ab5de9d3… (draft_depth 2, model inkling-4x192k-agent)
#       for the whole window. The production drop-in (7c5804bf…) is NEVER
#       modified, except on the FB-2 fallback branch (PLAN §4), which swaps to
#       the staged draft0 drop-in for the fallback suite and restores the
#       production drop-in byte-verified before any timing.
#
# Phases: P preflight pins -> backup -> E equivalence gate (G1a t=4 x2/arm,
#           G1b t=1 x2/arm, G2a t=2 x2/arm, G2b same-restart; draft_depth 2;
#           on GATE_UNSTABLE -> FB-2 draft0 fallback suite + frozen mapping;
#           abort unless the mapping proceeds; 33k full-text equality is NOT
#           a gate — W5-A/W6-B evidence, PLAN §4) ->
#         W 17 timing cycles (1 warm-up + 16 measured adjacent pairs, AB/BA
#           alternating, fresh restart per slot; /metrics before+after every
#           slot -> acceptance.py record, PLAN §3) ->
#         R final restore.
# There is NO extension phase (PLAN §3).
#
# Safety: every exit path — normal, gate abort, refusal, cap stop, ERR,
# SIGINT, SIGTERM — runs the same final restore: production program
# (113c95b7…) + production drop-in (7c5804bf…) byte-verified, unit restarted,
# program/prepare sha, model id, a real completion, deck read-back,
# page-fault state verified. A window that leaves the service down is an
# outage on the fleet host.
#
# CARD_FAULT (page-fault delta > 0 in any run): halt, restore ONCE, no retry
# (trap 46).
set -Eeuo pipefail

W=/home/austinsr/wt/w9a-combined-proddeck/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
MODEL_WINDOW=inkling-4x192k-agent   # production deck (draft_depth 2) = window deck
MODEL_D0=inkling-fp8-4x192k         # FB-2 fallback deck only
MODEL_PROD=inkling-4x192k-agent
CYCLES=17            # 1 warm-up + 16 measured
CAP_S=$((240 * 60))
BUF_S=$((15 * 60))
MAX_SLOTTED_FAILURES=3
TRANS_S=45
PINS=$W/pins.json
LOG=$W/driver.log
FAILS=0
RESTORED=0
STATE=clean
GATE_MODE=""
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

completion_check() # <model>
{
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

# Verify the service now running serves the given arm's pinned program under
# the given model id (deck). Model id comes from the deck, not the program:
# both arms serve inkling-4x192k-agent under the production deck.
verify_served() # <A|B> <model_id>
{
  local arm=$1 mid_expected=$2 exp act mid
  exp=$(pin "program_sha.$arm")
  act=$(sha "$PKG/program/llm.loom")
  [ "$act" = "$exp" ] || { mark "VERIFY FAIL $arm: program sha $act != pinned $exp"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "VERIFY FAIL $arm: unit not active"; return 1; }
  mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$mid_expected" ] || { mark "VERIFY FAIL $arm: model id $mid != $mid_expected"; return 1; }
  completion_check "$mid_expected" || { mark "VERIFY FAIL $arm: completion failed"; return 1; }
  mark "VERIFY $arm OK: program $act, unit active, model $mid, completion ok"
}

# Install an arm's program: staged file -> .new -> sha verify -> atomic mv -> read-back.
install_program() # <A|B>
{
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

fetch_metrics() # <outfile> — /metrics is mandatory per slot (PLAN §3: acceptance field each round)
{
  local i
  for i in 1 2 3; do
    if timeout 30 curl -sS -m 20 "http://127.0.0.1:$PORT/metrics" -o "$1" 2>>"$LOG" && [ -s "$1" ] \
       && grep -q 'loom_serve_model_output_tokens_total' "$1"; then
      return 0
    fi
    sleep 2
  done
  return 1
}

# Workload arguments for a phase family. $1 = workload family key.
workload_args() # <family>
{
  case "$1" in
    g1a|g2b)
      echo "--prompts $W/prompts_short4.json --expect-sha $(pin prompts_sha.short4) --nsess 4 --pmin 50 --pmax 500 --min-chars 100" ;;
    g1b)
      echo "--prompts $W/prompts_t1.json --expect-sha $(pin prompts_sha.t1) --nsess 1 --pmin 50 --pmax 500 --min-chars 100" ;;
    g2a)
      echo "--prompts $W/prompts_short2.json --expect-sha $(pin prompts_sha.short2) --nsess 2 --pmin 50 --pmax 500 --min-chars 100" ;;
    measure)
      echo "--prompts $W/prompts.json --expect-sha $(pin prompts_sha.tim33k) --nsess 4" ;;
    *) echo "unknown workload family: $1" >&2; return 1 ;;
  esac
}

run_slot() # <label> <cycle> <phase> <arm> <strict|lenient> <restart yes|no> <family> <model_id> <acc_depth>
{
  local label=$1 cycle=$2 phase=$3 arm=$4 mode=$5 restart=$6 family=$7 model=$8 acc_depth=$9
  local wargs
  wargs=$(workload_args "$family") || { mark "REFUSING: bad workload family $family"; return 1; }
  mark "RUN $label start (phase $phase, cycle $cycle, arm $arm, mode $mode, restart $restart, family $family, model $model, acc_depth $acc_depth)"
  if [ "$restart" = "yes" ]; then
    if ! install_program "$arm"; then
      mark "CRITICAL: install $arm failed — halting window (service state unknown)"
      exit 1
    fi
    sudo -n systemctl restart "$SVC" || { mark "CRITICAL: restart failed"; exit 1; }
    if ! wait_ready; then mark "CRITICAL: service not ready after 900s at $label"; exit 1; fi
  fi
  if ! verify_served "$arm" "$model"; then mark "CRITICAL: verify failed at $label"; exit 1; fi
  # deck-config immutability checks (PLAN §5): drop-in + deck file + model id.
  [ "$(sha "$DROPIN")" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: drop-in sha changed at $label"; return 1; }
  [ "$(sha /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json)" = "$(pin deck_sha.prod)" ] || { mark "CRITICAL: prod deck sha changed at $label"; return 1; }
  local pre post rc=0 t0 t1
  if ! fetch_metrics "$W/runs/$label.metrics-before.txt"; then
    mark "RUN $label FAILED: /metrics before-dump unreadable after 3 tries (acceptance field is mandatory per PLAN §3)"
    FAILS=$((FAILS + 1)); return 1
  fi
  pre=$(gpu_state); t0=$(date +%s)
  # shellcheck disable=SC2086
  timeout 900 python3 "$BIN/w6a_workload.py" "$label" --model "$model" \
    $wargs --max-new 256 --temperature 0.0 --seed 7 \
    --text-dir "$W/runs/text" \
    --out "$W/runs/$label.summary.json" > "$W/runs/$label.stdout" 2>&1 || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  if ! fetch_metrics "$W/runs/$label.metrics-after.txt"; then
    mark "RUN $label FAILED: /metrics after-dump unreadable after 3 tries (acceptance field is mandatory per PLAN §3)"
    FAILS=$((FAILS + 1)); return 1
  fi
  # acceptance record (tools/c2/acceptance.py, sha pinned; measured schema-1 counters at depth 2)
  if ! python3 "$BIN/acceptance.py" --json --depth "$acc_depth" --model "$model" \
        "$W/runs/$label.metrics-before.txt" "$W/runs/$label.metrics-after.txt" \
        > "$W/runs/$label.acceptance.json" 2> "$W/runs/$label.acceptance.err"; then
    mark "RUN $label FAILED: acceptance.py refused (see $W/runs/$label.acceptance.err)"
    FAILS=$((FAILS + 1)); return 1
  fi
  local ctx=$W/runs/$label.context.json
  python3 - "$label" "$cycle" "$phase" "$arm" "$mode" "$restart" "$pre" "$post" "$rc" "$t0" "$t1" "$ctx" \
      "$W/runs/$label.summary.json" "$(pin program_sha.$arm)" "$(sha $PKG/program/llm.loom)" \
      "$model" "$acc_depth" "$W/runs/$label.acceptance.json" <<'EOF'
import json, os, sys
(label, cycle, phase, arm, mode, restart, pre, post, rc, t0, t1, ctx, summary_path,
 psha_pin, psha_disk, model, acc_depth, acc_path) = sys.argv[1:19]
summary = None
if os.path.exists(summary_path):
    summary = json.load(open(summary_path))
acceptance = None
if os.path.exists(acc_path):
    try:
        acceptance = json.load(open(acc_path))
    except Exception:
        acceptance = None
ctx_ = {
    "label": label, "cycle": int(cycle), "phase": phase, "arm": arm, "mode": mode,
    "restart": restart,
    "rc": int(rc), "program_sha_pinned": psha_pin, "program_sha_onDisk": psha_disk,
    "model_id": model, "acc_depth": int(acc_depth),
    "t0_epoch": int(t0), "t1_epoch": int(t1),
    "gpu_before": json.loads(pre), "gpu_after": json.loads(post),
    "page_fault_delta": int(json.loads(post)["gpu_page_faults_cum"])
                       - int(json.loads(pre)["gpu_page_faults_cum"]),
    "summary": summary,
    "acceptance": acceptance,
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
      mark "CRITICAL: strict-phase run $label failed rc=$rc — halting (gate data incomplete)"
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
  # 2. production drop-in byte-identical + restart (no-op re-copy unless FB-2 ran)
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
  # 4. deck read-back: drop-in --model= line + production deck file sha
  local model_line deck_sha
  model_line=$(grep -o -- '--model=[^ ]*' "$DROPIN" | head -1)
  deck_sha=$(sha /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json)
  [ "$deck_sha" = "$(pin deck_sha.prod)" ] || { mark "CRITICAL: production deck sha wrong after restore"; return 1; }
  mark "deck read-back: drop-in $model_line; deck sha $deck_sha"
  local gs; gs=$(gpu_state)
  python3 - "$gs" "$(sha $DROPIN)" "$(sha $PKG/program/llm.loom)" "$(sha $PKG/program/prepare.loom)" \
      "$(systemctl is-active $SVC)" "$mid" "$model_line" "$deck_sha" "$W/restore_receipt.json" "$(ts)" "$GATE_MODE" <<'EOF'
import json, sys
gs, dropin_sha, prog, prep, unit, model, model_line, deck_sha, path, now, gate_mode = sys.argv[1:12]
json.dump({
    "at": now, "gpu": json.loads(gs),
    "dropin_sha": dropin_sha, "program_sha": prog, "prepare_sha": prep,
    "unit_active": unit == "active", "model_id": model,
    "dropin_model_line": model_line, "prod_deck_sha": deck_sha,
    "gate_mode": gate_mode or "full",
}, open(path, "w"), indent=1)
print("restore evidence written: " + path)
EOF
  RESTORED=1
  mark "FINAL RESTORE VERIFIED: program $exp, prepare ok, unit active, model $mid, completion ok, deck $model_line"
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
check_cap() # <cycles_done> <cap_total_cycles>
{
  local done=$1 cap_total=$2 proj
  proj=$(python3 - "$W" "$done" "$CAP_S" "$BUF_S" "$START_EPOCH" "$TRANS_S" "$cap_total" <<'EOF'
import glob, json, os, sys, time
w, done, cap, buf, start, trans, cap_total = (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]),
                                   int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]), int(sys.argv[7]))
walls = []
for f in glob.glob(os.path.join(w, "runs", "c*.summary.json")):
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
[ "$(sha $W/prompts.json)" = "$(pin prompts_sha.tim33k)" ] || { mark "PREFLIGHT FAIL: 33k prompts sha"; exit 1; }
[ "$(sha $W/prompts_short4.json)" = "$(pin prompts_sha.short4)" ] || { mark "PREFLIGHT FAIL: short4 prompts sha"; exit 1; }
[ "$(sha $W/prompts_short2.json)" = "$(pin prompts_sha.short2)" ] || { mark "PREFLIGHT FAIL: short2 prompts sha"; exit 1; }
[ "$(sha $W/prompts_t1.json)" = "$(pin prompts_sha.t1)" ] || { mark "PREFLIGHT FAIL: t1 prompts sha"; exit 1; }
[ "$(sha /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json)" = "$(pin deck_sha.draft0)" ] || { mark "PREFLIGHT FAIL: draft0 deck sha"; exit 1; }
[ "$(sha /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json)" = "$(pin deck_sha.prod)" ] || { mark "PREFLIGHT FAIL: prod deck sha"; exit 1; }
[ "$(systemctl is-active $SVC)" = "active" ] || { mark "PREFLIGHT FAIL: unit not active"; exit 1; }
MID0=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID0" = "$MODEL_WINDOW" ] || { mark "PREFLIGHT FAIL: model id $MID0 != $MODEL_WINDOW"; exit 1; }
mark "preflight ok: all pins match; live deck = production draft_depth 2 (model $MID0); baseline gpu: $(gpu_state)"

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

python3 - "$W" "$(sha256sum $BIN/run_window.sh | cut -d' ' -f1)" "$(sha256sum $BIN/w6a_workload.py | cut -d' ' -f1)" "$(sha256sum $BIN/analyze_w9a.py | cut -d' ' -f1)" "$(sha256sum $BIN/compare_gates.py | cut -d' ' -f1)" "$(sha256sum $BIN/compare_gates_d0.py | cut -d' ' -f1)" "$(sha256sum $BIN/acceptance.py | cut -d' ' -f1)" "$START_EPOCH" <<EOF
import json, sys
w, driver_sha, workload_sha, analyzer_sha, gates_sha, gates_d0_sha, acceptance_sha, start = sys.argv[1:9]
json.dump({
  "window": "w9a-combined-proddeck-20261215",
  "start_epoch": int(start),
  "design": "equivalence gate G1a(t=4)/G1b(t=1)/G2a(t=2)/G2b(same-restart) at "
            "~102-tok depth UNDER THE PRODUCTION DECK (draft_depth 2) -> "
            "[FB-2 fallback suite under the draft0 deck only if the draft2 gate is "
            "within-arm unstable; frozen mapping PLAN 4 FB-3] -> 17 timing cycles "
            "(1 warm-up + 16 measured adjacent pairs, AB/BA alternating, fresh "
            "restart per slot, /metrics before+after each slot -> acceptance.py "
            "record) -> restore. No extension phase. 33k full-text equality is "
            "NOT a gate (W5-A EQUIV_UNSTABLE / W6-B evidence).",
  "arms": {"A": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
           "B": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"},
  "deck": {"prod_window_deck": "ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed",
           "draft_depth": 2,
           "fb2_draft0_deck": "50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516"},
  "workload": "timing: 4 fixed prompts (33,390 prompt tokens each), 256 decode, "
              "temperature 0.0, seed 7; gate: ~102-token prompts at t=4/t=1/t=2",
  "decision": "PASS iff median(rT)<=0.995 and >=12/16 favor B (rT = "
              "decode_time_sum(B)/decode_time_sum(A)) AND ACC_OK (aggregate "
              "measured acceptance B >= A - 0.02); median pass but <12/16 or "
              "ACC regression or acceptance not evaluable -> REPORT-ONLY (PLAN "
              "3); median>0.995 -> FAIL; analyzer decides",
  "hard_cap_s": $CAP_S, "stop_buffer_s": $BUF_S,
  "driver_sha": driver_sha, "workload_sha": workload_sha,
  "analyzer_sha": analyzer_sha, "compare_gates_sha": gates_sha,
  "compare_gates_d0_sha": gates_d0_sha, "acceptance_sha": acceptance_sha,
  "pins": json.load(open(w + "/pins.json")),
}, open(w + "/window_meta.json", "w"), indent=1)
EOF

# ---- phase E: equivalence gate, PRODUCTION deck draft_depth 2 (PLAN §4) -----
mark "EQUIVALENCE GATE start — PRODUCTION deck draft_depth 2 (33k full-text equality is NOT a gate — PLAN §4)"
run_slot g1a_a1 0 gate A strict yes g1a "$MODEL_WINDOW" 2
run_slot g1a_a2 0 gate A strict yes g1a "$MODEL_WINDOW" 2
run_slot g1a_b1 0 gate B strict yes g1a "$MODEL_WINDOW" 2
run_slot g1a_b2 0 gate B strict yes g1a "$MODEL_WINDOW" 2
run_slot g1b_a1 0 gate A strict yes g1b "$MODEL_WINDOW" 2
run_slot g1b_a2 0 gate A strict yes g1b "$MODEL_WINDOW" 2
run_slot g1b_b1 0 gate B strict yes g1b "$MODEL_WINDOW" 2
run_slot g1b_b2 0 gate B strict yes g1b "$MODEL_WINDOW" 2
run_slot g2a_a1 0 gate A strict yes g2a "$MODEL_WINDOW" 2
run_slot g2a_a2 0 gate A strict yes g2a "$MODEL_WINDOW" 2
run_slot g2a_b1 0 gate B strict yes g2a "$MODEL_WINDOW" 2
run_slot g2a_b2 0 gate B strict yes g2a "$MODEL_WINDOW" 2
run_slot g2b_a_r1 0 gate A strict yes g2b "$MODEL_WINDOW" 2
run_slot g2b_a_r2 0 gate A strict no  g2b "$MODEL_WINDOW" 2
run_slot g2b_b_r1 0 gate B strict yes g2b "$MODEL_WINDOW" 2
run_slot g2b_b_r2 0 gate B strict no  g2b "$MODEL_WINDOW" 2
timeout 60 python3 "$BIN/compare_gates.py" "$W" 2>&1 | tee -a "$LOG"
GATE_DEC=$(python3 -c 'import json; print(json.load(open("'"$W"'/equivalence_gate.json"))["decision"])')

if [ "$GATE_DEC" = "GATE_PASS" ]; then
  GATE_MODE=full
  mark "EQUIVALENCE GATE GATE_PASS (draft_depth 2) — G1a/G1b/G2a/G2b all byte-identical"
elif [ "$GATE_DEC" = "GATE_UNSTABLE" ]; then
  # ---- FB-1 diagnostic note + FB-2 draft0 fallback suite (PLAN §4) ----------
  mark "EQUIVALENCE GATE GATE_UNSTABLE at draft_depth 2 — FB-1: within-arm mismatch is reported verbatim by the analyzer from the embedded diffs; running FB-2 fallback suite under the draft0 deck (W5-A/W6-A deterministic regime)"
  [ "$(sha $W/dropins/dropin_draft0.conf)" = "$(pin dropin_sha.D0)" ] || { mark "REFUSING: FB-2 drop-in sha mismatch vs pins"; exit 1; }
  sudo -n cp "$W/dropins/dropin_draft0.conf" "$DROPIN" || { mark "REFUSING: FB-2 drop-in install failed"; exit 1; }
  [ "$(sha "$DROPIN")" = "$(pin dropin_sha.D0)" ] || { mark "REFUSING: installed FB-2 drop-in sha mismatch"; exit 1; }
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart "$SVC"
  wait_ready || { mark "REFUSING: not ready after FB-2 draft0 install"; exit 1; }
  MIDF=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$MIDF" = "$MODEL_D0" ] || { mark "REFUSING: FB-2 model id $MIDF != $MODEL_D0"; exit 1; }
  mark "FB-2 draft0 deck active: model $MIDF"
  run_slot g1a_d0_a1 0 gate_fb2 A strict yes g1a "$MODEL_D0" 0
  run_slot g1a_d0_a2 0 gate_fb2 A strict yes g1a "$MODEL_D0" 0
  run_slot g1a_d0_b1 0 gate_fb2 B strict yes g1a "$MODEL_D0" 0
  run_slot g1a_d0_b2 0 gate_fb2 B strict yes g1a "$MODEL_D0" 0
  run_slot g1b_d0_a1 0 gate_fb2 A strict yes g1b "$MODEL_D0" 0
  run_slot g1b_d0_a2 0 gate_fb2 A strict yes g1b "$MODEL_D0" 0
  run_slot g1b_d0_b1 0 gate_fb2 B strict yes g1b "$MODEL_D0" 0
  run_slot g1b_d0_b2 0 gate_fb2 B strict yes g1b "$MODEL_D0" 0
  run_slot g2a_d0_a1 0 gate_fb2 A strict yes g2a "$MODEL_D0" 0
  run_slot g2a_d0_a2 0 gate_fb2 A strict yes g2a "$MODEL_D0" 0
  run_slot g2a_d0_b1 0 gate_fb2 B strict yes g2a "$MODEL_D0" 0
  run_slot g2a_d0_b2 0 gate_fb2 B strict yes g2a "$MODEL_D0" 0
  run_slot g2b_d0_a_r1 0 gate_fb2 A strict yes g2b "$MODEL_D0" 0
  run_slot g2b_d0_a_r2 0 gate_fb2 A strict no  g2b "$MODEL_D0" 0
  run_slot g2b_d0_b_r1 0 gate_fb2 B strict yes g2b "$MODEL_D0" 0
  run_slot g2b_d0_b_r2 0 gate_fb2 B strict no  g2b "$MODEL_D0" 0
  # restore the production drop-in BEFORE any timing (byte-verified)
  sudo -n cp "$W/backup/10-variant.conf.prod" "$DROPIN" || { mark "CRITICAL: FB-2 prod drop-in restore failed"; exit 1; }
  [ "$(sha "$DROPIN")" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: FB-2 restored drop-in sha mismatch"; exit 1; }
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart "$SVC"
  wait_ready || { mark "CRITICAL: not ready after FB-2 prod drop-in restore"; exit 1; }
  MIDR=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$MIDR" = "$MODEL_WINDOW" ] || { mark "CRITICAL: FB-2 restore model id $MIDR != $MODEL_WINDOW"; exit 1; }
  completion_check "$MODEL_WINDOW" || { mark "CRITICAL: FB-2 restore completion failed"; exit 1; }
  mark "FB-2: production drop-in restored byte-verified (model $MIDR)"
  timeout 60 python3 "$BIN/compare_gates_d0.py" "$W" 2>&1 | tee -a "$LOG"
  # ---- FB-3 frozen mapping (PLAN §4): proceed iff draft0 suite GATE_PASS and
  #      every P-suite within-arm diff is text_sha256-only ---------------------
  FB2_GO=$(python3 - "$W" <<'EOF'
import json, sys
w = sys.argv[1]
d0 = json.load(open(w + "/equivalence_gate_draft0.json"))
p = json.load(open(w + "/equivalence_gate.json"))
if d0.get("decision") != "GATE_PASS":
    print("NO"); raise SystemExit
text_only = True
for name, g in (p.get("groups") or {}).items():
    for key in ("diffs_within_A", "diffs_within_B"):
        for d in g.get(key, []):
            if d.get("field") != "text_sha256":
                text_only = False
print("YES" if text_only else "NO")
EOF
)
  if [ "$FB2_GO" = "YES" ]; then
    GATE_MODE=partial
    mark "FB-3 mapping: GATE_PARTIAL — draft2 gate within-arm unstable (text_sha256-only diffs), FB-2 draft0 suite GATE_PASS; byte-equivalence claim moves to the deterministic regime; proceeding to timing with the GATE_PARTIAL caveat"
  else
    mark "FB-3 mapping: NO PROCEED (FB2_GO=$FB2_GO) — aborting window before timing; restore via trap"
    exit 1
  fi
else
  mark "EQUIVALENCE GATE $GATE_DEC — aborting window (no timing on a build that has not passed the gate); restore via trap"
  exit 1
fi

# ---- phase W: 17 timing cycles (warm-up + 16 measured) ----------------------
CAP_STOPPED=0
for i in $(seq 1 $CYCLES); do
  if [ $((i % 2)) -eq 1 ]; then order="A B"; else order="B A"; fi
  for arm in $order; do
    STATE="cycle $i arm $arm"
    run_slot "$(printf 'c%02d_%s' "$i" "${arm,}")" "$i" measure "$arm" lenient yes measure "$MODEL_WINDOW" 2
    STATE=clean
  done
  if ! check_cap "$i" "$CYCLES"; then
    CAP_STOPPED=1
    break
  fi
done

# No extension phase (W9-A PLAN §3).
mark "timing phase complete (cycles 1..$CYCLES; cap_stopped=$CAP_STOPPED; failed_slots=$FAILS; gate_mode=$GATE_MODE)"

final_restore
mark "=== driver complete: production restored, window done: $(ts) ==="