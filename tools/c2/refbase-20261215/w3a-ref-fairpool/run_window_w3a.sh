#!/usr/bin/env bash
# run_window_w3a.sh — W3-A fair-pool reference window driver (2026-12-15). Runs AS austinsr ON CASPER.
# Pre-registered in loom-optimized:tools/c2/refbase-20261215/w3a-ref-fairpool/PLAN.md
# (sha256 acbb8eecd74bae2171d4c0676f2c1ae2f999b6ebac8f0d804e9dc6795dddbe96).
#
# Extends w2a-ref256-window/run_window.sh (casper-run sha 64c61894...) with ONE changed
# variable: the pool policy. W2-A served the reference with --pool_backing=fixed (SDK
# default size = one context_capacity = 131,072 positions shared across rows, which holds
# only 3 of 4 sessions' 33K KV and serializes the 4th). W3-A serves the SAME package from
# the SAME model.json (sha-pinned, unedited) with --pool_backing=elastic --memory_bytes=
# 32256mib — the exact pool policy under which our 164.36 baseline was measured and under
# which production runs. Elastic derives addressable KV pages from physical capacity and
# commits demand slabs (contract: "Elastic backing derives each model's addressable page
# count from the selected backing pool's physical capacity and the source-declared bytes
# per cache page"); the per-round concurrency gate (TTFT spread <= 1.0 s) is the empirical
# check that all 4 sessions are held, computed by analyze_w3a.py, never by this driver.
#
# 17 rounds = 1 warm-up (discarded) + 16 measured; EVERY round a fresh service restart;
# 4x33K workload (prompts sha 9beebe04...), max_new 256, temperature 0, seed 7.
# The decision is analyze_w3a.py's output (frozen rule), not this driver's.
#
# Safety: every exit path — normal, failure, cap stop, ERR, SIGINT, SIGTERM — runs the
# same final restore: 99-refwin.conf removed, production restarted, model id + program
# sha 113c95b7... + a real completion verified, restore_final.json written. A window that
# leaves the service down or on a non-production program is an outage on the fleet host.
#
# CARD_FAULT (page-fault delta > 0): halt, restore ONCE, no retry (AGENTS.md trap 46).
set -Eeuo pipefail

W=/home/austinsr/refw3a-20261215
SVC=loom-serve-gfx12
PORT=8402
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/99-refwin.conf
REF=/home/austinsr/ref9700-scratch
GGUF_LINK=$REF/parameter/Inkling-2-Mini-UD-Q4_K_XL.gguf
BUNDLE=$W/ref-round.irpf
LOG=$W/driver.log
RUNS=$W/runs
PROG=/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom

EXPECT_PROG=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
EXPECT_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
EXPECT_WORKLOAD=960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713
EXPECT_MODELJSON=81c47371aec3b190662cfbff361a354a98a2f9c92827fd0a7a54ef40a2768de6
EXPECT_GGUF=e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3
EXPECT_GGUF_SIZE=17629760736
MODEL=thinkingmachines/Inkling-2-Mini
MODEL_PROD=inkling-4x192k-agent

ROUNDS=17
CAP_S=$((120 * 60))
BUF_S=$((15 * 60))
MAX_FAILS=3
TRANS_S=60

FAILS=0
RESTORED=0
STATE=init
START_EPOCH=$(date +%s)

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
die() { mark "REFUSING: $*"; exit 3; }

gpu_state() {
  local mclk temp vram faults pid
  mclk=$(rocm-smi -d 1 --showclocks 2>/dev/null | grep -m1 -oE 'mclk clock level: [0-9]+: \([0-9]+Mhz\)' || echo "?")
  temp=$(rocm-smi -d 1 --showtemp 2>/dev/null | grep -m1 -oE 'junction\) \(C\): [0-9]+' || echo "?")
  vram=$(rocm-smi -d 1 --showmeminfo vram 2>/dev/null | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || echo "?")
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value 2>/dev/null || echo "")
  python3 -c 'import json, sys
def i(x):
    try: return int(x)
    except Exception: return 0
print(json.dumps({"mclk": sys.argv[1], "temp_junction_C": sys.argv[2],
                  "vram_used_b": sys.argv[3],
                  "gpu_page_faults_cum": i(sys.argv[4]),
                  "ExecMainPID": i(sys.argv[5])}))' \
    "$mclk" "$temp" "$vram" "$faults" "$pid"
}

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

wait_ref() { # prints status; returns 0 ready, 3 registration failed, 1 timeout (<=900s)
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

wait_prod() { # prints model id when listed; <=180s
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

completion_check() { # <model> — real completion or non-zero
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

final_restore() {
  if [ "$RESTORED" = "1" ]; then return 0; fi
  mark "FINAL RESTORE: production drop-in removal + verification (last state: $STATE)"
  sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
  sudo -n rm -f "$DROPIN"
  sudo -n systemctl daemon-reload
  sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
  sudo -n systemctl start "$SVC" || true
  local m act prog ok=1
  if m=$(wait_prod); then
    act=$(systemctl is-active "$SVC" 2>/dev/null || echo "?")
    prog=$(sha "$PROG")
    [ "$prog" = "$EXPECT_PROG" ] || ok=0
    [ "$m" = "$MODEL_PROD" ] || ok=0
    [ "$act" = "active" ] || ok=0
    mark "restore: model=$m active=$act program=$prog"
    if [ "$ok" = "1" ] && completion_check "$MODEL_PROD" >>"$LOG" 2>&1; then
      mark "restore: completion ok"
    else
      ok=0
      mark "restore: COMPLETION/VERIFY FAILED"
    fi
  else
    ok=0
    mark "restore: FAIL — production model not listed"
  fi
  python3 - "$W/restore_final.json" "$(ts)" "$(gpu_state)" \
      "$([ -e "$DROPIN" ] && echo present || echo absent)" \
      "$(sha "$PROG")" "$(systemctl is-active $SVC 2>/dev/null || echo unknown)" \
      "${m:-none}" "$ok" <<'EOF'
import json, sys
path, now, gs, dropin, prog, unit, model, ok = sys.argv[1:9]
json.dump({"at": now, "gpu": json.loads(gs), "dropin_99_refwin": dropin,
           "program_sha": prog, "unit_active": unit, "model_id": model,
           "verify_ok": ok == "1"}, open(path, "w"), indent=1)
print("restore evidence written: " + path)
EOF
  RESTORED=1
  local vok
  vok=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["verify_ok"])' \
        "$W/restore_final.json" 2>/dev/null || echo "?")
  mark "restore done (verify_ok=$vok)"
  [ "$vok" = "True" ] || mark "CRITICAL: RESTORE VERIFY FAILED — MANUAL INTERVENTION MAY BE REQUIRED"
  return 0
}

halt() {
  if [ "$RESTORED" = "1" ]; then return 0; fi
  final_restore || mark "CRITICAL: restore path errored — MANUAL INTERVENTION REQUIRED"
}

# Cap guard: project completion after the just-finished round.
check_cap() { # <rounds_done>
  local done=$1 proj
  proj=$(python3 - "$RUNS" "$done" "$ROUNDS" "$TRANS_S" "$START_EPOCH" <<'EOF'
import glob, json, os, sys, time
runs, done, rounds, trans, start = (sys.argv[1], int(sys.argv[2]), int(sys.argv[3]),
                                    int(sys.argv[4]), int(sys.argv[5]))
walls = []
for f in glob.glob(os.path.join(runs, "*.summary.json")):
    try:
        walls.append(float(json.load(open(f))["wall_s"]))
    except Exception:
        pass
avg = sum(walls) / len(walls) if walls else 150.0
left = rounds - done
print("%.0f" % ((time.time() - start) + left * (avg + trans)))
EOF
)
  echo "cap guard after round $done: projected ${proj}s (cap ${CAP_S}s, buffer ${BUF_S}s)" | tee -a "$LOG"
  if [ "$proj" -gt $((CAP_S - BUF_S)) ]; then
    echo "{\"stopped_after_round\": $done, \"projected_s\": $proj, \"hard_cap_s\": $CAP_S}" > "$W/cap_stop.json"
    mark "CAP GUARD: projected ${proj}s exceeds cap-buffer — stopping after round $done"
    return 1
  fi
  return 0
}

start_ref() {
  sudo -n tee "$DROPIN" >/dev/null <<'CONF'
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=amdgpu://GPU-df296ae94fa9916a?completion_spin_ns=4294967295 --model=/home/austinsr/ref9700-scratch/model.json --preset=chat-r9700 --pool_backing=elastic --memory_bytes=32256mib --workers=8 --listen=127.0.0.1:8402 --device_profiling_mode=dispatch-events --device_profiling_output=/home/austinsr/refw3a-20261215/ref-round.irpf --device_profiling_flush_interval_ms=100
CONF
  sudo -n systemctl daemon-reload
  sudo -n systemctl stop "$SVC"
  local i
  for i in $(seq 1 30); do
    [ "$(systemctl is-active "$SVC" || true)" = "inactive" ] && break
    sleep 2
  done
  sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
  rm -f "$BUNDLE"
  sudo -n systemctl start "$SVC"
}

run_round() { # <round> ; returns 0 measured-or-refused (counted), 2 hard failure (halt)
  local r=$1
  local label; label=$(printf 'w3a_r%02d' "$r")
  mark "ROUND $label start"
  start_ref || { mark "ROUND $label: drop-in install/restart FAILED"; return 2; }
  local m wrc=0
  m=$(wait_ref) || wrc=$?
  if [ "$wrc" -ne 0 ]; then
    mark "ROUND $label: REFERENCE NOT READY wrc=$wrc: $m"
    return 2
  fi
  mark "ROUND $label: reference ready: $m"
  local pre post t0 t1 rc=0
  pre=$(gpu_state); t0=$(date +%s)
  timeout 900 python3 "$W/workload.py" "$label" --model "$MODEL" \
    --prompts "$W/prompts.json" --expect-sha "$EXPECT_PROMPTS" \
    --max-new 256 --temperature 0.0 --seed 7 --nsess 4 \
    --out "$RUNS/$label.summary.json" > "$RUNS/$label.stdout" 2>&1 || rc=$?
  t1=$(date +%s); post=$(gpu_state)
  python3 - "$label" "$r" "$pre" "$post" "$rc" "$t0" "$t1" \
      "$RUNS/$label.context.json" "$RUNS/$label.summary.json" "$MODEL" <<'EOF'
import json, os, sys
(label, rnd, pre, post, rc, t0, t1, ctx, summary_path, model) = sys.argv[1:11]
summary = None
if os.path.exists(summary_path):
    try:
        summary = json.load(open(summary_path))
    except Exception:
        summary = None
ctx_ = {
    "label": label, "round": int(rnd), "arm": "REF-FAIR", "rc": int(rc),
    "package": "540ca170082badc9f8f257c47ed1bf71b8f19562948f9bb59355971d59bbf63e",
    "pool_policy": "--pool_backing=elastic --memory_bytes=32256mib",
    "model_id": model, "max_new": 256, "temperature": 0.0, "seed": 7,
    "t0_epoch": int(t0), "t1_epoch": int(t1),
    "gpu_before": json.loads(pre), "gpu_after": json.loads(post),
    "page_fault_delta": int(json.loads(post)["gpu_page_faults_cum"])
                       - int(json.loads(pre)["gpu_page_faults_cum"]),
    "summary": summary,
}
with open(ctx, "w") as fh:
    json.dump(ctx_, fh, indent=1)
EOF
  # stop the service (flush the profiling bundle), record it, delete it (disk hygiene)
  sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
  sleep 2
  if [ -f "$BUNDLE" ]; then
    mark "ROUND $label bundle: $(stat -c %s "$BUNDLE") B sha256 $(sha "$BUNDLE")"
    rm -f "$BUNDLE"
  else
    mark "ROUND $label: NO BUNDLE"
  fi
  local pf_delta
  pf_delta=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["page_fault_delta"])' \
             "$RUNS/$label.context.json")
  if [ "$pf_delta" -gt 0 ]; then
    mark "CARD_FAULT: GPU-1 page-fault delta $pf_delta at $label — halting, restore once, NO RETRY (trap 46)"
    echo "{\"card_fault_at\": \"$label\", \"page_fault_delta\": $pf_delta}" > "$W/card_fault.json"
    exit 77
  fi
  if [ "$rc" -ne 0 ]; then
    FAILS=$((FAILS + 1))
    mark "ROUND $label workload rc=$rc (cumulative failed rounds $FAILS/$MAX_FAILS); round does not count"
    if [ "$FAILS" -ge "$MAX_FAILS" ]; then
      mark "HALT: $FAILS failed rounds — systematic problem"
      exit 1
    fi
  else
    mark "ROUND $label done rc=0 (wall $((t1 - t0))s)"
  fi
  return 0
}

trap 'halt' EXIT
trap 'mark "DRIVER ERR line $LINENO: $BASH_COMMAND"; exit 1' ERR
trap 'mark "DRIVER received signal — halting"; exit 130' INT TERM

mkdir -p "$RUNS"
mark "=== driver start: $(ts) (pid $$) ==="

# ---------------- preflight (fail-closed, PLAN.md) ----------------
[ "$(systemctl is-active "$SVC" 2>/dev/null || true)" = "active" ] \
  || die "unit $SVC not active at preflight"
[ "$(sha "$PROG")" = "$EXPECT_PROG" ] \
  || die "production program sha mismatch: $(sha "$PROG")"
if [ -e "$DROPIN" ]; then
  mark "leftover 99-refwin.conf present at preflight — removing (returns unit to production)"
  sudo -n rm -f "$DROPIN"
  sudo -n systemctl daemon-reload
fi
[ "$(sha "$W/prompts.json")" = "$EXPECT_PROMPTS" ] || die "prompts.json sha mismatch"
[ "$(sha "$W/workload.py")" = "$EXPECT_WORKLOAD" ] || die "workload.py sha mismatch"
[ "$(sha "$REF/model.json")" = "$EXPECT_MODELJSON" ] || die "reference model.json sha mismatch"
gsize=$(stat -Lc %s "$GGUF_LINK" 2>/dev/null || echo 0)
[ "$gsize" = "$EXPECT_GGUF_SIZE" ] || die "reference GGUF size $gsize != $EXPECT_GGUF_SIZE"
gsha=$(timeout 600 sha256sum "$GGUF_LINK" | cut -d' ' -f1) || die "GGUF sha256sum failed"
[ "$gsha" = "$EXPECT_GGUF" ] || die "reference GGUF sha mismatch: $gsha"
mark "preflight ok: prod program $EXPECT_PROG, prompts/workload/model.json shas pinned, GGUF $gsha ($gsize B)"
pmid=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" | python3 -c '
import json,sys
try: print(json.load(sys.stdin)["data"][0]["id"])
except Exception: print("")')
[ "$pmid" = "$MODEL_PROD" ] || die "production model not listed (got '$pmid')"
free_kb=$(df -Pk /home/austinsr | awk 'NR==2{print $4}')
[ "${free_kb:-0}" -gt 5242880 ] || die "low disk on /home/austinsr: ${free_kb} KiB free"
mark "baseline: $(gpu_state)"

python3 - "$W" "$START_EPOCH" <<'EOF'
import json, sys
w, start = sys.argv[1], int(sys.argv[2])
json.dump({
  "window": "w3a-ref-fairpool-20261215",
  "start_epoch": start,
  "design": "17 rounds (round 1 warm-up discarded; rounds 2..17 measured); "
            "every round a fresh reference-service restart; 4x33K prompts, "
            "max_new 256, temperature 0.0, seed 7",
  "arm": "REF-FAIR: reference package 540ca170082badc9f8f257c47ed1bf71b8f19562948f9bb59355971d59bbf63e "
         "on Mainline checkpoint e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3, "
         "pool policy --pool_backing=elastic --memory_bytes=32256mib "
         "(baseline-identical; W2-A had --pool_backing=fixed default = one context_capacity "
         "shared across rows, which under-provisions 4x33K)",
  "baseline": {"window": "attnvar-window-20261213 arm A",
               "program": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
               "median_tok_s": 164.36, "min_tok_s": 160.80, "max_tok_s": 166.28,
               "n": 16, "pool_policy": "--pool_backing=elastic --memory_bytes=32256mib"},
  "pins": {"prompts_sha": "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c",
           "workload_sha": "960dc56dc2d8f3198825f985a272b8454c5b64faf408f596d6f93311fcb9f713",
           "model_json_sha": "81c47371aec3b190662cfbff361a354a98a2f9c92827fd0a7a54ef40a2768de6",
           "prod_program_sha": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"},
  "decision_rule": "ratio = median(ref CONCURRENT measured aggs)/164.36; <0.95 FALSIFIED-KEEP-OURS; "
                   ">=1.05 REBASE-STANDS; else INCONCLUSIVE; concurrency gate TTFT spread <= 1.0 s; "
                   "serialized rounds reported, excluded from the decision",
  "hard_cap_s": 7200, "stop_buffer_s": 900,
}, open(w + "/window_meta.json", "w"), indent=1)
EOF

# ---------------- rounds ----------------
for r in $(seq 1 $ROUNDS); do
  STATE="round $r"
  rrc=0
  run_round "$r" || rrc=$?
  if [ "$rrc" -eq 2 ]; then
    mark "HALT: hard failure at round $r (reference not ready / restart failed) — restoring"
    exit 1
  fi
  STATE=clean
  if ! check_cap "$r"; then
    exit 0
  fi
done

final_restore
mark "=== driver complete: production restored, window done: $(ts) ==="