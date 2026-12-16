#!/usr/bin/env bash
# run_window.sh — W17-A deck-swap A/B window driver (2026-12-16).
# Runs AS austinsr ON CASPER. Pre-registered in PLAN.md (venus tree:
# tools/c2/refbase-20261215/w17a-draft-ab/PLAN.md, frozen 2026-12-16T17:27:18Z)
# BEFORE any measurement; this driver is mechanical — every decision number is
# analyze_w17a.py's output, never this driver's.
#
# THE PROGRAM IS CONSTANT: 534f6e73… (production) is never swapped; it is
# re-verified on disk at every slot (anti-tamper). The treatment is the DECK:
#   arm A = production deck ab5de9d3… (draft_depth 2) via drop-in 7c5804bf…
#   arm B = d0 deck 7581042b… (draft_depth 0, same name/bytes otherwise) via
#           staged drop-in b4cc82ed… (W4-A recipe: only --model= differs)
# Both arms serve model id inkling-4x192k-agent (the d0 deck keeps the name).
#
# Phases: P preflight pins -> backups -> C arm C (rows=1 33K draft2 acceptance
#         confirmation, PLAN §4) -> W 17 timing cycles (1 warm-up + 16 measured
#         adjacent pairs, AB/BA alternating, fresh restart per slot via drop-in
#         swap; /metrics before+after every slot -> acceptance.py record) ->
#         S c4_steady (5 passes per arm, fresh restart per arm; W4-A script) ->
#         R final restore -> drift-control c4 pass on the restored service.
# There is NO extension phase (PLAN §3).
#
# Safety: every exit path — normal, refusal, cap stop, ERR, SIGINT, SIGTERM —
# runs the same final restore: production drop-in (7c5804bf…) byte-verified +
# production program re-copy (534f6e73…, a no-op in the normal path — the
# program is never swapped) + unit restarted + full verification (program/
# prepare sha, model id, real completion, deck read-back, page-fault state).
# A window that leaves the service down is an outage on the fleet host.
#
# CARD_FAULT (page-fault delta > 0 in any run): halt, restore ONCE, no retry
# (trap 46).
set -Eeuo pipefail

W=/home/austinsr/wt/w17a-draft-ab/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
PROF_DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf
MODEL=inkling-4x192k-agent            # BOTH decks carry this name
DECK_PROD=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
DECK_D0=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.draft0.json
C4DIR=/home/austinsr/refwin-20261214
CYCLES=17            # 1 warm-up + 16 measured
CAP_S=$((240 * 60))
BUF_S=$((15 * 60))
MAX_SLOTTED_FAILURES=3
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
  local i r st
  for i in $(seq 1 90); do
    st=$(systemctl is-active "$SVC" 2>/dev/null || echo "unknown")
    if [ "$st" = "failed" ] || [ "$st" = "inactive" ]; then
      mark "service state $st during wait-ready"
      return 1
    fi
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

restart_svc() {
  sudo -n systemctl stop "$SVC" || { mark "CRITICAL: stop failed"; return 1; }
  sudo -n systemctl reset-failed "$SVC" || true
  sudo -n systemctl start "$SVC" || { mark "CRITICAL: start failed"; return 1; }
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

# Install the arm's drop-in (staged file -> /etc, sha verify), daemon-reload,
# restart, wait ready. The program is NEVER touched.
install_dropin() # <A|B>
{
  local arm=$1 src exp
  if [ "$arm" = "A" ]; then src=$W/dropins/dropin_prod.conf; exp=$(pin dropin_sha.PROD);
  else src=$W/dropins/dropin_d0.conf; exp=$(pin dropin_sha.D0); fi
  [ "$(sha "$src")" = "$exp" ] || { mark "REFUSING: staged dropin ($arm) sha $(sha "$src") != pinned $exp"; return 1; }
  sudo -n cp "$src" "$DROPIN" || { mark "CRITICAL: drop-in install failed ($arm)"; return 1; }
  [ "$(sha "$DROPIN")" = "$exp" ] || { mark "CRITICAL: installed drop-in sha mismatch ($arm)"; return 1; }
  sudo -n systemctl daemon-reload || { mark "CRITICAL: daemon-reload failed"; return 1; }
  restart_svc || return 1
  wait_ready || { mark "CRITICAL: service not ready after 900s (drop-in $arm)"; return 1; }
  mark "drop-in $arm installed ($exp) + restarted + ready"
}

# Verify the service now running: program bytes untouched (anti-tamper), the
# arm's drop-in + deck in place, model id, completion.
verify_served() # <A|B>
{
  local arm=$1 act mid exp_line deck_path
  act=$(sha "$PKG/program/llm.loom")
  [ "$act" = "$(pin program_sha)" ] || { mark "VERIFY FAIL $arm: program sha $act != pinned $(pin program_sha) (program must never change)"; return 1; }
  [ "$(sha $PKG/program/prepare.loom)" = "$(pin prepare_sha)" ] || { mark "VERIFY FAIL $arm: prepare sha changed"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "VERIFY FAIL $arm: unit not active"; return 1; }
  if [ "$arm" = "A" ]; then
    [ "$(sha "$DROPIN")" = "$(pin dropin_sha.PROD)" ] || { mark "VERIFY FAIL $arm: drop-in sha != PROD"; return 1; }
    exp_line="--model=$DECK_PROD"
  else
    [ "$(sha "$DROPIN")" = "$(pin dropin_sha.D0)" ] || { mark "VERIFY FAIL $arm: drop-in sha != D0"; return 1; }
    exp_line="--model=$DECK_D0"
  fi
  grep -q -- "$exp_line" "$DROPIN" || { mark "VERIFY FAIL $arm: drop-in --model= line wrong"; return 1; }
  [ "$(sha $DECK_PROD)" = "$(pin deck_sha.prod)" ] || { mark "VERIFY FAIL $arm: production deck sha changed"; return 1; }
  [ "$(sha $DECK_D0)" = "$(pin deck_sha.d0)" ] || { mark "VERIFY FAIL $arm: d0 deck sha changed"; return 1; }
  mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$MODEL" ] || { mark "VERIFY FAIL $arm: model id $mid != $MODEL"; return 1; }
  completion_check "$MODEL" || { mark "VERIFY FAIL $arm: completion failed"; return 1; }
  mark "VERIFY $arm OK: program $(pin program_sha) untouched, drop-in $( [ "$arm" = A ] && echo PROD || echo D0 ), deck ok, model $mid, completion ok"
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

# Workload arguments for a phase family.
workload_args() # <family>
{
  case "$1" in
    measure)
      echo "--prompts $W/prompts.json --expect-sha $(pin prompts_sha.tim33k) --nsess 4" ;;
    armc)
      echo "--prompts $W/prompts_33k1.json --expect-sha $(pin prompts_sha.armc33k1) --nsess 1" ;;
    *) echo "unknown workload family: $1" >&2; return 1 ;;
  esac
}

run_slot() # <label> <cycle> <phase> <arm> <mode> <family> <acc_depth>
{
  local label=$1 cycle=$2 phase=$3 arm=$4 mode=$5 family=$6 acc_depth=$7
  local wargs
  wargs=$(workload_args "$family") || { mark "REFUSING: bad workload family $family"; return 1; }
  mark "RUN $label start (phase $phase, cycle $cycle, arm $arm, mode $mode, family $family, acc_depth $acc_depth)"
  if ! install_dropin "$arm"; then
    mark "CRITICAL: drop-in install/restart failed at $label — halting window (service state unknown)"
    exit 1
  fi
  if ! verify_served "$arm"; then mark "CRITICAL: verify failed at $label"; exit 1; fi
  local pre post rc=0 t0 t1
  if ! fetch_metrics "$W/runs/$label.metrics-before.txt"; then
    mark "RUN $label FAILED: /metrics before-dump unreadable after 3 tries (acceptance field is mandatory per PLAN §3)"
    FAILS=$((FAILS + 1)); return 1
  fi
  pre=$(gpu_state); t0=$(date +%s)
  # shellcheck disable=SC2086
  timeout 900 python3 "$BIN/w6a_workload.py" "$label" --model "$MODEL" \
    $wargs --max-new 256 --temperature 0.0 --seed 7 \
    --text-dir "$W/runs/text" \
    --out "$W/runs/$label.summary.json" > "$W/runs/$label.stdout" 2>&1 || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  if ! fetch_metrics "$W/runs/$label.metrics-after.txt"; then
    mark "RUN $label FAILED: /metrics after-dump unreadable after 3 tries (acceptance field is mandatory per PLAN §3)"
    FAILS=$((FAILS + 1)); return 1
  fi
  # acceptance record (tools/c2/acceptance.py, sha pinned; A: depth 2 measured
  # counters; B: depth 0 -> acceptance null + note, the undrafted confirmation)
  if ! python3 "$BIN/acceptance.py" --json --depth "$acc_depth" --model "$MODEL" \
        "$W/runs/$label.metrics-before.txt" "$W/runs/$label.metrics-after.txt" \
        > "$W/runs/$label.acceptance.json" 2> "$W/runs/$label.acceptance.err"; then
    mark "RUN $label FAILED: acceptance.py refused (see $W/runs/$label.acceptance.err)"
    FAILS=$((FAILS + 1)); return 1
  fi
  local ctx=$W/runs/$label.context.json
  python3 - "$label" "$cycle" "$phase" "$arm" "$mode" "$pre" "$post" "$rc" "$t0" "$t1" "$ctx" \
      "$W/runs/$label.summary.json" "$(pin program_sha)" "$(sha $PKG/program/llm.loom)" \
      "$MODEL" "$acc_depth" "$W/runs/$label.acceptance.json" "$( [ "$arm" = A ] && echo "$DECK_PROD" || echo "$DECK_D0" )" <<'EOF'
import json, os, sys
(label, cycle, phase, arm, mode, pre, post, rc, t0, t1, ctx, summary_path,
 psha_pin, psha_disk, model, acc_depth, acc_path, deck) = sys.argv[1:19]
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
    "restart": "yes",
    "rc": int(rc), "program_sha_pinned": psha_pin, "program_sha_onDisk": psha_disk,
    "model_id": model, "acc_depth": int(acc_depth), "deck": deck,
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
      mark "CRITICAL: strict-phase run $label failed rc=$rc — halting"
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

# One c4_steady invocation (W4-A script/flags; cwd for bench_common).
run_c4_pass() # <arm> <pass_label>
{
  local arm=$1 plabel=$2
  local pre post rc=0 t0 t1
  mark "C4 $plabel start (arm $arm)"
  pre=$(gpu_state); t0=$(date +%s)
  ( cd "$C4DIR" && timeout 300 python3 c4_steady.py "http://127.0.0.1:$PORT" 4 --model "$MODEL" ) \
    > "$W/runs/$plabel.jsonl" 2> "$W/runs/$plabel.stderr" || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  local ctx=$W/runs/$plabel.context.json
  python3 - "$plabel" "$arm" "$pre" "$post" "$rc" "$t0" "$t1" "$ctx" <<'EOF'
import json, sys
(plabel, arm, pre, post, rc, t0, t1, ctx) = sys.argv[1:9]
line = None
try:
    for l in open(ctx.replace(".context.json", ".jsonl")):
        l = l.strip()
        if l.startswith("{"):
            line = json.loads(l)
except Exception:
    line = None
json.dump({"label": plabel, "phase": "c4", "arm": arm, "rc": int(rc),
           "t0_epoch": int(t0), "t1_epoch": int(t1),
           "gpu_before": json.loads(pre), "gpu_after": json.loads(post),
           "page_fault_delta": int(json.loads(post)["gpu_page_faults_cum"])
                              - int(json.loads(pre)["gpu_page_faults_cum"]),
           "pass_line": line}, open(ctx, "w"), indent=1)
EOF
  local pf_delta
  pf_delta=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["page_fault_delta"])' "$ctx")
  if [ "$pf_delta" -gt 0 ]; then
    mark "CARD_FAULT: GPU-1 page-fault delta $pf_delta at $plabel — halting, restore once, NO RETRY (trap 46)"
    echo "{\"card_fault_at\": \"$plabel\", \"page_fault_delta\": $pf_delta}" > "$W/card_fault.json"
    exit 77
  fi
  if [ "$rc" -ne 0 ]; then
    mark "C4 $plabel FAILED rc=$rc (see $W/runs/$plabel.stderr) — pass is not data; counted incomplete"
    return 1
  fi
  mark "C4 $plabel done rc=0 (wall $((t1 - t0))s): $(head -c 200 "$W/runs/$plabel.jsonl")"
  return 0
}

final_restore() {
  mark "FINAL RESTORE: production drop-in + production program + full verification"
  # 1. program from backup, .new + sha verify + mv (no-op re-copy normally; the
  #    program is never swapped — kept so the contract is identical on every path)
  local exp; exp=$(pin program_sha)
  [ "$(sha $W/backup/llm.loom.prod)" = "$exp" ] || { mark "CRITICAL: program backup sha mismatch — not installing"; return 1; }
  cp "$W/backup/llm.loom.prod" "$PKG/program/llm.loom.new"
  [ "$(sha $PKG/program/llm.loom.new)" = "$exp" ] || { rm -f "$PKG/program/llm.loom.new"; mark "CRITICAL: restored .new sha mismatch"; return 1; }
  mv "$PKG/program/llm.loom.new" "$PKG/program/llm.loom" || { mark "CRITICAL: mv over llm.loom failed"; return 1; }
  [ "$(sha $PKG/program/llm.loom)" = "$exp" ] || { mark "CRITICAL: restored llm.loom sha mismatch"; return 1; }
  mark "program restored: $exp"
  # 2. production drop-in byte-identical; no profiling drop-in may remain
  [ ! -e "$PROF_DROPIN" ] || { sudo -n rm -f "$PROF_DROPIN"; mark "removed stray 99-profile.conf"; }
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: drop-in backup sha mismatch"; return 1; }
  sudo -n cp "$W/backup/10-variant.conf.prod" "$DROPIN" || { mark "CRITICAL: drop-in install failed"; return 1; }
  [ "$(sha "$DROPIN")" = "$(pin dropin_sha.PROD)" ] || { mark "CRITICAL: installed drop-in sha mismatch"; return 1; }
  mark "drop-in restored byte-identical: $(pin dropin_sha.PROD)"
  sudo -n systemctl daemon-reload
  restart_svc
  # 3. verify
  wait_ready || { mark "CRITICAL: service not ready after restore — MANUAL INTERVENTION REQUIRED"; return 1; }
  [ "$(systemctl is-active $SVC)" = "active" ] || { mark "CRITICAL: unit not active after restore"; return 1; }
  [ "$(sha $PKG/program/llm.loom)" = "$exp" ] || { mark "CRITICAL: program sha wrong after restore"; return 1; }
  [ "$(sha $PKG/program/prepare.loom)" = "$(pin prepare_sha)" ] || { mark "CRITICAL: prepare sha wrong after restore"; return 1; }
  local mid; mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
  [ "$mid" = "$MODEL" ] || { mark "CRITICAL: model id $mid != $MODEL after restore"; return 1; }
  completion_check "$MODEL" || { mark "CRITICAL: completion failed after restore"; return 1; }
  # 4. deck read-back: drop-in --model= line + production deck file sha
  local model_line deck_sha
  model_line=$(grep -o -- '--model=[^ ]*' "$DROPIN" | head -1)
  deck_sha=$(sha $DECK_PROD)
  [ "$deck_sha" = "$(pin deck_sha.prod)" ] || { mark "CRITICAL: production deck sha wrong after restore"; return 1; }
  [ "$model_line" = "--model=$DECK_PROD" ] || { mark "CRITICAL: drop-in --model= line wrong after restore: $model_line"; return 1; }
  mark "deck read-back: drop-in $model_line; deck sha $deck_sha"
  local gs; gs=$(gpu_state)
  python3 - "$gs" "$(sha $DROPIN)" "$(sha $PKG/program/llm.loom)" "$(sha $PKG/program/prepare.loom)" \
      "$(systemctl is-active $SVC)" "$mid" "$model_line" "$deck_sha" "$W/restore_receipt.json" "$(ts)" <<'EOF'
import json, sys
gs, dropin_sha, prog, prep, unit, model, model_line, deck_sha, path, now = sys.argv[1:11]
json.dump({
    "at": now, "gpu": json.loads(gs),
    "dropin_sha": dropin_sha, "program_sha": prog, "prepare_sha": prep,
    "unit_active": unit == "active", "model_id": model,
    "dropin_model_line": model_line, "prod_deck_sha": deck_sha,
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
  proj=$(python3 - "$W" "$done" "$CAP_S" "$BUF_S" "$START_EPOCH" "$cap_total" <<'EOF'
import glob, json, os, sys, time
w, done, cap, buf, start, cap_total = (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]),
                                   int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]))
walls = []
for f in glob.glob(os.path.join(w, "runs", "c*.summary.json")):
    try:
        walls.append(float(json.load(open(f))["wall_s"]))
    except Exception:
        pass
avg = sum(walls) / len(walls) if walls else 120.0
left = max(0, cap_total - done)
print("%.0f" % ((time.time() - start) + left * (avg + 90)))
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
[ "$(sha $W/dropins/dropin_prod.conf)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: staged prod drop-in sha"; exit 1; }
[ "$(sha $W/dropins/dropin_d0.conf)" = "$(pin dropin_sha.D0)" ] || { mark "PREFLIGHT FAIL: staged d0 drop-in sha"; exit 1; }
[ "$(sha $PKG/program/llm.loom)" = "$(pin program_sha)" ] || { mark "PREFLIGHT FAIL: live program sha != production 534f6e73"; exit 1; }
[ "$(sha $DROPIN)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: live drop-in sha != production"; exit 1; }
[ "$(sha $PKG/program/prepare.loom)" = "$(pin prepare_sha)" ] || { mark "PREFLIGHT FAIL: prepare sha"; exit 1; }
[ "$(sha $W/prompts.json)" = "$(pin prompts_sha.tim33k)" ] || { mark "PREFLIGHT FAIL: 33k prompts sha"; exit 1; }
[ "$(sha $W/prompts_33k1.json)" = "$(pin prompts_sha.armc33k1)" ] || { mark "PREFLIGHT FAIL: arm-C prompts sha"; exit 1; }
[ "$(sha $DECK_PROD)" = "$(pin deck_sha.prod)" ] || { mark "PREFLIGHT FAIL: prod deck sha"; exit 1; }
[ "$(sha $DECK_D0)" = "$(pin deck_sha.d0)" ] || { mark "PREFLIGHT FAIL: d0 deck sha"; exit 1; }
[ "$(systemctl is-active $SVC)" = "active" ] || { mark "PREFLIGHT FAIL: unit not active"; exit 1; }
MID0=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID0" = "$MODEL" ] || { mark "PREFLIGHT FAIL: model id $MID0 != $MODEL"; exit 1; }
mark "preflight ok: all pins match; live deck = production draft_depth 2 (model $MID0); baseline gpu: $(gpu_state)"

# ---- backups (once; never overwritten) --------------------------------------
if [ -f "$W/backup/llm.loom.prod" ]; then
  [ "$(sha $W/backup/llm.loom.prod)" = "$(pin program_sha)" ] || { mark "PREFLIGHT FAIL: existing program backup sha mismatch"; exit 1; }
else
  cp "$PKG/program/llm.loom" "$W/backup/llm.loom.prod"
  echo "$(pin program_sha)  llm.loom.prod" > "$W/backup/llm.loom.prod.sha256"
  [ "$(sha $W/backup/llm.loom.prod)" = "$(pin program_sha)" ] || { mark "PREFLIGHT FAIL: program backup sha"; exit 1; }
  mark "backup: program saved $(pin program_sha)"
fi
if [ -f "$W/backup/10-variant.conf.prod" ]; then
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: existing drop-in backup sha mismatch"; exit 1; }
else
  cp "$DROPIN" "$W/backup/10-variant.conf.prod"
  echo "$(pin dropin_sha.PROD)  10-variant.conf.prod" > "$W/backup/10-variant.conf.prod.sha256"
  [ "$(sha $W/backup/10-variant.conf.prod)" = "$(pin dropin_sha.PROD)" ] || { mark "PREFLIGHT FAIL: drop-in backup sha"; exit 1; }
  mark "backup: drop-in saved $(pin dropin_sha.PROD)"
fi

python3 - "$W" "$(sha256sum $BIN/run_window.sh | cut -d' ' -f1)" "$(sha256sum $BIN/w6a_workload.py | cut -d' ' -f1)" "$(sha256sum $BIN/analyze_w17a.py | cut -d' ' -f1)" "$(sha256sum $BIN/acceptance.py | cut -d' ' -f1)" "$START_EPOCH" <<EOF
import json, sys
w, driver_sha, workload_sha, analyzer_sha, acceptance_sha, start = sys.argv[1:7]
json.dump({
  "window": "w17a-draft-ab-20261216",
  "start_epoch": int(start),
  "design": "deck-swap A/B on CONSTANT program 534f6e73: arm A production deck "
            "ab5de9d3 (draft_depth 2) vs arm B d0 deck 7581042b (draft_depth 0, "
            "same name/bytes otherwise); 17 timing cycles (1 warm-up + 16 "
            "measured adjacent pairs, AB/BA alternating, fresh restart per slot "
            "via drop-in swap, /metrics before+after each slot -> acceptance.py "
            "record); arm C rows=1 33K draft2 acceptance confirmation; c4_steady "
            "5 passes per arm (W4-A script); final restore + drift pass. No "
            "equivalence gate (program byte-identical across arms — PLAN §5). "
            "33k full-text equality is NOT a gate (W5-A/W6-B).",
  "program_sha": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
  "deck": {"prod_draft2": "ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed",
           "d0": "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e"},
  "workload": "timing: 4 fixed prompts (33,390 prompt tokens each, sha 9beebe04), "
              "256 decode, temperature 0.0, seed 7; arm C: first prompt, 1 session",
  "decision": "PASS_DRAFT0 iff median(rT)<=0.995 and count(rT<1)>=12/16; "
              "PASS_DRAFT2 iff median(rT)>=1.005 and count(rT>1)>=12/16; else "
              "INCONCLUSIVE-BAND (rT = decode_time_sum(draft0)/decode_time_sum("
              "draft2)); deck-identity clause on every B slot (drafter did not "
              "run); analyzer decides",
  "hard_cap_s": $CAP_S, "stop_buffer_s": $BUF_S,
  "driver_sha": driver_sha, "workload_sha": workload_sha,
  "analyzer_sha": analyzer_sha, "acceptance_sha": acceptance_sha,
  "pins": json.load(open(w + "/pins.json")),
}, open(w + "/window_meta.json", "w"), indent=1)
EOF

# ---- phase C: arm C — rows=1 33K draft2 acceptance confirmation (PLAN §4) ---
mark "ARM C start: single session, first pinned 33K prompt, production deck draft_depth 2"
STATE="arm C"
run_slot armc_d2 0 armc A strict armc 2
STATE=clean

# ---- phase W: 17 timing cycles (warm-up + 16 measured) ----------------------
CAP_STOPPED=0
for i in $(seq 1 $CYCLES); do
  if [ $((i % 2)) -eq 1 ]; then order="A B"; else order="B A"; fi
  for arm in $order; do
    STATE="cycle $i arm $arm"
    acc_depth=$([ "$arm" = "A" ] && echo 2 || echo 0)
    run_slot "$(printf 'c%02d_%s' "$i" "${arm,}")" "$i" measure "$arm" lenient measure "$acc_depth"
    STATE=clean
  done
  if ! check_cap "$i" "$CYCLES"; then
    CAP_STOPPED=1
    break
  fi
done
mark "timing phase complete (cycles 1..$CYCLES; cap_stopped=$CAP_STOPPED; failed_slots=$FAILS)"

# ---- phase S: c4_steady (5 passes per arm; W4-A script/flags) ----------------
STATE="c4 draft0 arm"
if ! install_dropin B; then mark "CRITICAL: c4 d0 arm install failed — halting"; exit 1; fi
if ! verify_served B; then mark "CRITICAL: c4 d0 arm verify failed"; exit 1; fi
C4_FAILS=0
for k in 1 2 3 4 5; do
  run_c4_pass B "c4_d0_p$k" || C4_FAILS=$((C4_FAILS + 1))
done
mark "c4 draft0 arm done ($C4_FAILS/5 failed passes)"

STATE="c4 draft2 arm"
if ! install_dropin A; then mark "CRITICAL: c4 d2 arm install failed — halting"; exit 1; fi
if ! verify_served A; then mark "CRITICAL: c4 d2 arm verify failed"; exit 1; fi
for k in 1 2 3 4 5; do
  run_c4_pass A "c4_d2_p$k" || C4_FAILS=$((C4_FAILS + 1))
done
mark "c4 draft2 arm done (cumulative failed passes $C4_FAILS)"

final_restore

# ---- drift control: one c4 pass on the restored production service ------------
STATE="drift control"
if [ "$RESTORED" = "1" ]; then
  mark "drift-control c4 pass on the restored production service (W4-A pattern)"
  run_c4_pass A "c4_d2_drift" || mark "drift-control pass failed (report-level; restore already verified)"
fi

mark "=== driver complete: production restored, window done: $(ts) ==="