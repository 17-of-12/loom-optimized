#!/bin/bash
# w20a-driver.sh — W20-A determinism ablation window on casper.
# Implements tools/c2/refbase-20261215/w18b-det-ablation-stage/RUN-SHEET.md
# as amended by ADDENDUM.md (D1 deck staging, D3 cap-0 rejection path, D4 mkdir,
# D6 scan scorer separation, D7 S1 gate, D8 timing), in the task order:
# arm A -> arm B -> verdict -> H-B arm -> S1 -> restore.
# The depth scan is a separate driver (w20a-scan.sh), run only if time remains.
# Every command bounded; every pin read back; any mismatch => named stop + restore.
set -u
W=/home/austinsr/w20a-20261216T202445Z
STAGE=$W/stage; DECKS=$W/decks; LOG=$W/log; REC=$W/records; BACKUP=$W/backup; BIN=$W/bin
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE=amdgpu://GPU-df296ae94fa9916a
PORT=8402
MODEL_ID=inkling-4x192k-agent
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_HB=0a080d3553e0f6b83c1c6e160c80e9f60659b3bb2397d4b0a550c939a02e369c
PROMPTS_SHA=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
S1_SHA=c8d7752a64bf71ac0aed810ac6ba7b27f3ed1cfabf08701c15434992a4e2e665
DECKA=$DECKS/deckA-draft0-7581042b.json
DECKB=$DECKS/deckB-draft0-cap0.json

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG/driver.log"; }

restore_production() {  # best effort; drop-ins out, program files back from backup, unit up
  local f b g
  sudo -n rm -f "$DDIR/30-w20a-armA.conf" "$DDIR/30-w20a-armB.conf" 2>/dev/null
  sudo -n systemctl daemon-reload 2>/dev/null
  for f in program/llm.loom program/prepare.loom program/control.loom program/service.loom \
           program/storage.loom model.json; do
    b="$BACKUP/$(echo $f | tr / _)"
    [ -f "$b" ] || continue
    if [ "$(sha_of "$PKG/$f")" != "$(sha_of "$b")" ]; then
      cp "$b" "$PKG/$f.w20a-new" 2>/dev/null && mv "$PKG/$f.w20a-new" "$PKG/$f" 2>/dev/null
    fi
  done
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
  if ! systemctl is-active "$UNIT" 2>/dev/null | grep -q active; then
    sudo -n systemctl start "$UNIT" 2>/dev/null
  fi
}

die() {
  log "DIE: $*"
  echo "$*" > "$W/STOP_REASON"
  log "RESTORE_ON_ERROR begin"
  restore_production
  log "RESTORE_ON_ERROR end (unit: $(systemctl is-active $UNIT 2>/dev/null))"
  exit 1
}

verify_pkg_pins() {
  local f g
  for f in "program/llm.loom:$PIN_LLM" "program/prepare.loom:$PIN_PREPARE" \
           "program/control.loom:$PIN_CONTROL" "program/service.loom:$PIN_SERVICE" \
           "program/storage.loom:$PIN_STORAGE" "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "PKG_PIN_MISMATCH $PKG/${f%%:*}: $g != ${f##*:}"
  done
}

# W10-A swap pattern: cp .new -> verify -> atomic mv (package files are hardlinked)
install_file() { # <src> <dst> <expected-sha>
  local src=$1 dst=$2 want=$3 g
  cp "$src" "$dst.w20a-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w20a-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w20a-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w20a-new" "$dst" || die "mv failed $dst"
  g=$(sha_of "$dst")
  [ "$g" = "$want" ] || die "post-mv sha mismatch $dst: $g != $want"
}

stop_unit() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sleep 2
  systemctl is-active "$UNIT" | grep -q inactive || die "unit still active after stop"
  if ss -ltn 2>/dev/null | grep -qE ':(8402|8405)\b'; then
    ss -ltnp 2>/dev/null | grep -E ':(8402|8405)\b' | tee -a "$LOG/driver.log"
    die "stale listener on 8402/8405 after stop — serialize first"
  fi
}

install_dropin() { # <arm> <deck> — removes any previous arm drop-in first (no stacking)
  sudo -n rm -f "$DDIR/30-w20a-"*.conf || die "drop-in cleanup failed"
  cat > "$W/dd/30-w20a-$1.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic \
  --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT \
  --model=$2
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$W/dd/30-w20a-$1.conf" "$DDIR/30-w20a-$1.conf" || die "drop-in install failed (arm $1)"
  sudo -n systemctl daemon-reload || die "daemon-reload failed (arm $1)"
}

poll_reg() { # <tag> ; exit 0 ready
  timeout 900 python3 "$STAGE/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1
}

start_unit_poll() { # <tag> — dies on any failure (non cap-0 arms)
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
  sudo -n systemctl start "$UNIT" || die "start failed ($1)"
  if ! poll_reg "$1"; then
    tail -5 "$LOG/poll-$1.log" | tee -a "$LOG/driver.log"
    die "registration failed ($1)"
  fi
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" \
    || die "model not served ($1)"
}

pce() { # prefix_cache_endpoints gauge from /metrics
  timeout 30 python3 - "$PORT" <<'PY'
import re, sys, urllib.request
raw = urllib.request.urlopen("http://127.0.0.1:%s/metrics" % sys.argv[1], timeout=20).read().decode()
m = re.search(r'field="prefix_cache_endpoints"[^}]*\}\s+([0-9.eE+-]+)', raw)
print(m.group(1) if m else "NA")
PY
}

served_readback() { # <arm> <deck>
  timeout 60 python3 - "$1" "$2" "$PORT" "$MODEL_ID" > "$REC/served-$1.json" <<'PY'
import datetime, hashlib, json, re, sys, urllib.request
arm, deck, port, model = sys.argv[1:5]
raw = urllib.request.urlopen("http://127.0.0.1:%s/metrics" % port, timeout=20).read().decode()
def gauge(field):
    m = re.search(r'field="%s"[^}]*\}\s+([0-9.eE+-]+)' % field, raw)
    return float(m.group(1)) if m else None
models = json.load(urllib.request.urlopen("http://127.0.0.1:%s/v1/models" % port, timeout=20))
reg = None
for m in models.get("data", []):
    if m.get("id") == model:
        reg = (m.get("loom") or {}).get("registration")
out = {"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "arm": arm,
       "deck_path": deck, "deck_sha256": hashlib.sha256(open(deck, 'rb').read()).hexdigest(),
       "prefix_cache_endpoints": gauge("prefix_cache_endpoints"),
       "session_cache_endpoints": gauge("session_cache_endpoints"),
       "registration": reg}
json.dump(out, sys.stdout, indent=1); print()
PY
  [ $? -eq 0 ] || die "served readback failed ($1)"
  cat "$REC/served-$1.json"
}

run_canary() {
  timeout 700 python3 "$BIN/canary.py" "$PORT" "$MODEL_ID" "$STAGE/prompts_base.json" \
    "$REC/canary.txt" || die "CANARY_ERROR"
  timeout 30 python3 - "$REC/canary.txt" <<'PY' || die "CAP0_NOT_HONOURED (canary cached_tokens>0)"
import json, sys
d = json.load(open(sys.argv[1]))
v = d["cached_tokens_per_probe"]
assert len(v) == 2, v
assert v[1] == 0, v
print("canary ok:", v)
PY
}

# <arm> <outdir> <timing_gate 0|1> <target>
# Rounds run until <target> round summaries exist (refusals do not count, RUN-SHEET §2).
# Resumable: existing *.json in outdir are counted; labels continue from there.
run_main_arm() {
  local arm=$1 outdir=$2 gate1=$3 target=$4
  mkdir -p "$outdir" || die "mkdir -p $outdir"   # ADDENDUM D4
  local n r attempts ok_call t0 t1 dt rc label g
  n=$(ls "$outdir"/*.json 2>/dev/null | wc -l)
  r=$n; attempts=0; ok_call=0
  while [ "$n" -lt "$target" ]; do
    if [ "$attempts" -ge 40 ]; then die "ATTEMPT_CAP arm $arm (40 attempts this call, $n/$target)"; fi
    r=$((r+1)); attempts=$((attempts+1))
    label=$(printf '%s_%02d' "$arm" "$r")
    t0=$(date +%s); rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
    if [ $rc -eq 0 ]; then
      timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
        --prompts "$STAGE/prompts_base.json" --expect-sha "$PROMPTS_SHA" \
        --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
        --pmin 30000 --pmax 34000 --out "$outdir/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
    fi
    t1=$(date +%s); dt=$((t1-t0))
    if [ $rc -eq 0 ]; then
      n=$((n+1)); ok_call=$((ok_call+1))
      log "round $label ok wall=${dt}s ($n/$target)"
      if [ "$gate1" = 1 ] && [ "$n" = 1 ]; then
        [ "$dt" -le 320 ] || die "ROUND1_TIMEOUT_REGIME wall=${dt}s > 320s (PLAN §4)"
      fi
      if [ "$arm" = armB ] && [ "$n" = 1 ]; then
        g=$(pce)
        echo "prefix_cache_endpoints after armB round 1: $g" | tee "$REC/armB-gauge-after-round1.txt"
        if [ "$g" = "NA" ]; then
          log "GAUGE_UNREADABLE after armB round 1 — canary is the deciding check (recorded)"
        else
          timeout 30 python3 -c "import sys; sys.exit(0 if float('$g') == 0.0 else 1)" \
            || die "CAP0_NOT_HONOURED (telemetry prefix_cache_endpoints=$g after arm B round 1)"
        fi
        run_canary
      fi
    else
      log "round $label REFUSED rc=$rc wall=${dt}s workload:$(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~') poll:$(tail -2 "$LOG/poll-$label.log" 2>/dev/null | tr '\n' '~')"
      if [ "$attempts" -ge 6 ] && [ "$ok_call" -eq 0 ]; then
        die "ROUND_FAILURE_STREAK arm $arm (6 attempts this call, 0 rounds)"
      fi
    fi
  done
  log "arm $arm complete: $n/$target rounds"
}

run_s1() { # <p|b> — 3 cold-restart rounds on the current program + deckA
  local arm="s1$1" r label t0 t1 rc
  mkdir -p "$W/s1" || die "mkdir -p $W/s1"
  for r in 1 2 3; do
    label="${arm}_$r"
    t0=$(date +%s); rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
    if [ $rc -eq 0 ]; then
      timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
        --prompts "$STAGE/s1-prompts.json" --expect-sha "$S1_SHA" \
        --temperature 0.0 --seed 7 --nsess 4 --max-new 64 \
        --pmin 1 --pmax 1024 --out "$W/s1/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
    fi
    t1=$(date +%s)
    if [ $rc -ne 0 ]; then
      log "round $label REFUSED rc=$rc: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
      die "S1_ROUND_FAILED $label"
    fi
    log "round $label ok wall=$((t1-t0))s"
  done
}

V_RC=0
score_phase() { # sets global V_RC; writes verdict json/txt; agreement check
  local A_RC B_RC
  python3 "$STAGE/fingerprint_gate.py" "$W/armA" > "$REC/armA-verdict.txt" 2>&1; A_RC=$?
  log "armA fingerprint_gate exit $A_RC (expect 1 FAIL; 0 does not stop the window)"; cat "$REC/armA-verdict.txt"
  python3 "$STAGE/fingerprint_gate.py" "$W/armB" > "$REC/armB-verdict.txt" 2>&1; B_RC=$?
  log "armB fingerprint_gate exit $B_RC"; cat "$REC/armB-verdict.txt"
  python3 "$STAGE/ablation_decision.py" --armA "$W/armA" --armB "$W/armB" \
    --json "$REC/ablation-verdict.json" > "$REC/ablation-verdict.txt" 2>&1; V_RC=$?
  cat "$REC/ablation-verdict.txt"; log "ablation_decision exit $V_RC"
  [ "$V_RC" -le 2 ] || die "SCORER_INPUT_ERROR exit $V_RC"
  timeout 30 python3 - "$REC/ablation-verdict.json" "$A_RC" "$B_RC" <<'PY' || die "SCORER_DISAGREEMENT"
import json, sys
d = json.load(open(sys.argv[1])); a = int(sys.argv[2]); b = int(sys.argv[3])
word = {0: "PASS", 1: "FAIL", 2: "INCONCLUSIVE"}
assert d["armA"]["verdict"] == word[a], (d["armA"]["verdict"], word[a])
assert d["armB"]["verdict"] == word[b], (d["armB"]["verdict"], word[b])
print("AGREEMENT_OK: scorer per-arm gates == fingerprint_gate exit verdicts")
PY
  log "VERDICT_EXIT $V_RC"
}

hb_phase() {
  log "=== H-B phase: deckA drop-in + patched program $PIN_HB ==="
  stop_unit
  install_dropin armA "$DECKA"
  install_file "$STAGE/casper-deployed.w17c-hb.loom" "$PKG/program/llm.loom" "$PIN_HB"
  # the other five package files stay at production pins
  local f g
  for f in "program/prepare.loom:$PIN_PREPARE" "program/control.loom:$PIN_CONTROL" \
           "program/service.loom:$PIN_SERVICE" "program/storage.loom:$PIN_STORAGE" \
           "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}"); [ "$g" = "${f##*:}" ] || die "PKG_PIN_MISMATCH $f: $g"
  done
  log "llm.loom now $(sha_of $PKG/program/llm.loom) (patched), other five at pins"
  start_unit_poll hb-start
  served_readback hb "$DECKA"
  run_main_arm hb "$W/hb" 0 32
  python3 "$STAGE/fingerprint_gate.py" "$W/hb" > "$REC/hb-verdict.txt" 2>&1
  log "hb fingerprint_gate exit $?"; cat "$REC/hb-verdict.txt"
  # S1: production program 3 rounds, then patched program 3 rounds, same deck both directions
  log "=== S1 phase: production program first ==="
  stop_unit
  install_file "$BACKUP/program_llm.loom" "$PKG/program/llm.loom" "$PIN_LLM"
  run_s1 p
  log "=== S1 phase: patched program second ==="
  stop_unit
  install_file "$STAGE/casper-deployed.w17c-hb.loom" "$PKG/program/llm.loom" "$PIN_HB"
  run_s1 b
  timeout 60 python3 "$BIN/s1_compare.py" "$W" || die "S1_REGRESSION (patch changed short-context behaviour)"
  log "S1_IDENTICAL: cross-program identity within the window"
}

restore_phase() {
  log "=== restore phase ==="
  stop_unit
  sudo -n rm -f "$DDIR/30-w20a-armA.conf" "$DDIR/30-w20a-armB.conf" || die "drop-in removal failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  install_file "$BACKUP/program_llm.loom" "$PKG/program/llm.loom" "$PIN_LLM"
  verify_pkg_pins
  sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
  diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "drop-in dir not restored"
  g=$(sha_of "$LIVE_DECK")
  [ "$g" = "$PIN_LIVE_DECK" ] || die "LIVE_DECK_MODIFIED $g != $PIN_LIVE_DECK"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
  sudo -n systemctl start "$UNIT" || die "production start failed"
  poll_reg restore || { tail -5 "$LOG/poll-restore.log"; die "production registration failed after restore"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die "model not served after restore"
  # 8-token probe (W15-A restore pattern; no dependence on message.reasoning)
  curl -s --max-time 60 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H "Content-Type: application/json" \
    -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"Say"}],"max_tokens":8,"temperature":0}' \
    > "$REC/restore-completion.json" 2>&1
  timeout 30 python3 - "$REC/restore-completion.json" <<'PY' || die "restore completion check failed"
import json, sys
d = json.load(open(sys.argv[1]))
c = d["choices"][0]
assert c["finish_reason"] in ("length", "stop"), c["finish_reason"]
assert d["usage"]["completion_tokens"] == 8, d["usage"]
print("restore completion ok:", d["usage"]["completion_tokens"], "tokens")
PY
  # independent 64-token probe
  curl -s --max-time 120 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H "Content-Type: application/json" \
    -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"Count from one to twenty slowly."}],"max_tokens":64,"temperature":0}' \
    > "$REC/restore-64tok.json" 2>&1
  timeout 30 python3 - "$REC/restore-64tok.json" <<'PY' || die "restore 64tok probe check failed"
import json, sys
d = json.load(open(sys.argv[1]))
c = d["choices"][0]
assert c["finish_reason"] in ("length", "stop"), c["finish_reason"]
u = d["usage"]
assert u["completion_tokens"] > 0, u
print("restore 64tok probe ok: completion_tokens =", u["completion_tokens"])
PY
  { sha256sum "$PKG/program/llm.loom" "$PKG/program/prepare.loom" "$PKG/program/control.loom" \
        "$PKG/program/service.loom" "$PKG/program/storage.loom" "$PKG/model.json" \
        "$LIVE_DECK"; } > "$REC/pins-after.txt"
  cat "$REC/pins-after.txt"
  log "RESTORE VERIFIED: pins, drop-ins, live deck, registration, completions"
}

# ================================================================ main
log "=== W20-A driver start (RUN-SHEET W18-B staged; arm A deck = deckA-draft0-7581042b per P9) ==="
systemctl is-active "$UNIT" | grep -q active || die PRODUCTION_NOT_ACTIVE_AT_START
sha_of "$LIVE_DECK" | grep -q "^$PIN_LIVE_DECK" || die LIVE_DECK_UNEXPECTED
[ "$(sha_of "$PKG/program/llm.loom")" = "$PIN_LLM" ] || die PKG_PIN_MISMATCH program/llm.loom

stop_unit
install_dropin armA "$DECKA"
start_unit_poll armA-start
served_readback armA "$DECKA"
run_main_arm armA "$W/armA" 1 32

log "=== arm B ==="
stop_unit
install_dropin armB "$DECKB"
sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
sudo -n systemctl start "$UNIT" || die "start failed (armB)"
if ! poll_reg armB-start; then
  tail -5 "$LOG/poll-armB-start.log" | tee -a "$LOG/driver.log"
  die "DECK_REJECTED_CAP0"
fi
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die "model not served (armB)"
served_readback armB "$DECKB"
run_main_arm armB "$W/armB" 0 32

score_phase
if [ "$V_RC" = 2 ]; then
  if grep -q "under-powered" "$REC/ablation-verdict.txt"; then
    cp "$REC/ablation-verdict.json" "$REC/ablation-verdict-first.json"
    cp "$REC/ablation-verdict.txt" "$REC/ablation-verdict-first.txt"
    EXT=$(timeout 30 python3 -c "
import json
d = json.load(open('$REC/ablation-verdict.json'))
print('both' if d['armA']['verdict'] == 'INCONCLUSIVE' and d['armB']['verdict'] == 'INCONCLUSIVE'
      else ('armA' if d['armA']['verdict'] == 'INCONCLUSIVE' else 'armB'))")
    log "INVALID under-powered on $EXT -> extend to 48 rounds (pre-registered), re-score"
    [ "$EXT" = armA ] || [ "$EXT" = both ] && run_main_arm armA "$W/armA" 1 48
    [ "$EXT" = armB ] || [ "$EXT" = both ] && run_main_arm armB "$W/armB" 0 48
    score_phase
  else
    die "INVALID_DEFECT_NOT_REPRODUCED — STOP per PLAN §5 (no mechanism claim); H-B arm not run"
  fi
fi
hb_phase
restore_phase
log "=== W20-A driver complete ==="