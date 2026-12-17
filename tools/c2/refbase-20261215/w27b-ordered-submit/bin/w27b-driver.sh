#!/usr/bin/env bash
# w27b-driver.sh — W27-B ordered-submission test for the packing race (RUNS ON CASPER).
# Pre-registered in ../PLAN.md (w27b-ordered-submit/PLAN.md), frozen before any round.
#
# Arms (all 4x1025-exact-cut texts, W22-A pin f76e7bf6, temperature 0, seed 7, max_new 256,
# fresh restart per round, empty-prefix-cache receipt cached_tokens==0):
#   A   control: 4 concurrent, N=6                      [expect 4 distinct fingerprints]
#   B1  stagger 250 ms, N=6                             [arrival-race prediction: 1 fp]
#   B2  stagger 1000 ms, N=6                            [threshold mapping]
#   B3  event-gated (s(k+1) sent after s(k) first SSE event), N=4, timeout 420 s
#   C   OPTIONAL prefill_capacity 8192 deck (temp drop-in swap; live deck never written):
#       C1 4x1025 concurrent N=6 (no overrun: expect det), C2 4x2049 concurrent N=4
#       (8196 > 8192: expect nondet). Skipped by elapsed guard or on registration refusal.
# Template: w22a-driver.sh (window-1 style + window-2 trap-guarded swap pattern).
# Hard rules: never GPU 0 / loom-serve-qwen35 / casper-gpu-api; timeout on every
# restart/poll/workload; fail closed on pins (named error); records under $REC.
set -u
W=${W:-/home/austinsr/w27b-$(date -u +%Y%m%dT%H%M%SZ)}
STAGE=$W/stage; LOG=$W/log; REC=$W/records
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DROPIN=$DDIR/10-variant.conf
PORT=8402
MODEL_ID=inkling-4x192k-agent
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
P8192_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w27b-prefill8192.json
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
PIN_DROPIN_STOP=4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e
# arm-C pins: filled at staging (work/staging-shas.txt is the venus-side receipt)
PIN_P8192_DECK=${PIN_P8192_DECK:-UNSET_FILL_ME}
PIN_P8192_DROPIN=${PIN_P8192_DROPIN:-UNSET_FILL_ME}
mkdir -p "$LOG" "$REC" "$STAGE" "$W/backup"

WITH_ARM_C=${WITH_ARM_C:-1}
CAP_B3=700     # elapsed guard (s from T0): skip B3 above
CAP_C=1000     # elapsed guard (s from T0): skip arm C above

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG/driver.log"; }
die() { log "DIE: $*"; echo "$*" > "$W/STOP_REASON"; exit 1; }

SWAP_ACTIVE=0; RESTORED=0
restore_prod_dropin() {
  [ "$SWAP_ACTIVE" = 1 ] && [ "$RESTORED" = 0 ] || return 0
  log "RESTORING production drop-in from backup"
  sudo -n cp "$W/backup/10-variant.conf.prod" "$DROPIN" \
    || log "RESTORE FAILED: cp"
  [ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] \
    || log "RESTORE FAILED: sha $(sha_of "$DROPIN") != $PIN_DROPIN_PROD"
  sudo -n systemctl daemon-reload || log "RESTORE FAILED: daemon-reload"
  sudo -n systemctl restart "$UNIT" || log "RESTORE FAILED: restart"
  RESTORED=1
}
trap restore_prod_dropin EXIT

verify_prod() {
  local f g
  for f in "program/llm.loom:$PIN_LLM" "program/prepare.loom:$PIN_PREPARE" \
           "program/control.loom:$PIN_CONTROL" "program/service.loom:$PIN_SERVICE" \
           "program/storage.loom:$PIN_STORAGE" "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "PROD_PIN_MISMATCH $PKG/${f%%:*}: $g != ${f##*:}"
  done
  g=$(sha_of "$LIVE_DECK"); [ "$g" = "$PIN_LIVE_DECK" ] || die "LIVE_DECK_UNEXPECTED $g"
}

poll_reg() { # <tag>
  timeout 900 python3 "$STAGE/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1
}

# ---------------------------------------------------------------- preflight
log "host $(hostname) user $(whoami); W=$W; WITH_ARM_C=$WITH_ARM_C"
systemctl is-active "$UNIT" | grep -q active || die PRODUCTION_NOT_ACTIVE
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die MODEL_NOT_SERVED
sudo -n systemctl is-active "$UNIT" > /dev/null || die SUDO_N_UNAVAILABLE
verify_prod
sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
[ "$(tr '\n' ' ' < "$LOG/ddir-before.txt")" = "10-variant.conf 20-stop-timeout.conf " ] || die "DDIR_UNEXPECTED: $(tr '\n' ' ' < "$LOG/ddir-before.txt")"
[ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_PROD_UNEXPECTED $(sha_of "$DROPIN")"
[ "$(sha_of "$DDIR/20-stop-timeout.conf")" = "$PIN_DROPIN_STOP" ] || die "DROPIN_STOP_UNEXPECTED"
( cd "$STAGE" && sha256sum -c PINS --quiet ) || die STAGED_PIN_MISMATCH
python3 "$STAGE/w6a_workload.py" --selftest > "$LOG/selftest-workload.txt" 2>&1 || die WORKLOAD_SELFTEST
python3 "$STAGE/w27b_stagger.py" --selftest > "$LOG/selftest-stagger.txt" 2>&1 || die STAGGER_SELFTEST
tail -1 "$LOG/selftest-workload.txt"; tail -1 "$LOG/selftest-stagger.txt"
python3 - "$REC/preflight.json" "$W" <<EOF
import json, sys, hashlib
def sha(p): return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": sys.argv[2], "unit_active": True, "prod_pins_ok": True,
       "ddir_before": open(sys.argv[2]+"/log/ddir-before.txt").read().split(),
       "staged_pins": open(sys.argv[2]+"/stage/PINS").read().split(),
       "live_deck": sha("/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json"),
       "with_arm_c": "$WITH_ARM_C"}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
log "preflight ok"

# ---------------------------------------------------------------- cut exactness verification
cut_verify() { # <depth>
  local D=$1
  timeout 600 python3 - "$D" "$STAGE" "$PORT" "$MODEL_ID" "$REC/cutverify-$D.json" "$LOG/cutverify-$D.log" <<'PY'
import json, sys, urllib.request
D, stage, port, model, out_json, out_log = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6]
k = D - 15
def post(path, body, timeout_s):
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout_s)
prompts4 = json.load(open(stage + "/scan/pin-%d/prompts.json" % D))
res = {"depth": D, "expected_local": k, "prompts": []}
for i, text in enumerate(prompts4):
    with post("/tokenize", {"model": model, "content": text}, 60) as r:
        n_tok = len(json.load(r)["tokens"])
    line = "prompt[%d] /tokenize=%d want=%d" % (i, n_tok, k)
    open(out_log, "a").write(line + "\n")
    if n_tok != k:
        res["status"] = "TOKENIZE_MISMATCH"; res["achieved"] = n_tok
        json.dump(res, open(out_json, "w"), indent=1); sys.exit("CUT_VERIFY_FAILED depth=%d prompt=%d: /tokenize %d != %d" % (D, i, n_tok, k))
    body = {"model": model, "messages": [{"role": "user", "content": text}],
            "max_tokens": 1, "temperature": 0, "seed": 7,
            "stream": True, "stream_options": {"include_usage": True}}
    pt = None
    with post("/v1/chat/completions", body, 300) as r:
        for raw in r:
            ln = raw.decode("utf-8", "replace").strip()
            if not ln.startswith("data:"):
                continue
            try:
                ev = json.loads(ln[5:].strip())
            except Exception:
                continue
            if ev.get("usage"):
                pt = ev["usage"].get("prompt_tokens")
    open(out_log, "a").write("prompt[%d] usage.prompt_tokens=%s want=%d\n" % (i, pt, D))
    if pt != D:
        res["status"] = "USAGE_MISMATCH"; res["achieved"] = pt
        json.dump(res, open(out_json, "w"), indent=1)
        sys.exit("CUT_VERIFY_FAILED depth=%d prompt=%d: usage %s != %d (accept only ==)" % (D, i, pt, D))
    res["prompts"].append({"prompt": i, "tokenize": n_tok, "usage": pt})
res["status"] = "exact"
json.dump(res, open(out_json, "w"), indent=1)
print("cut_verify exact depth=%d" % D)
PY
}

# ---------------------------------------------------------------- rounds
# run_rounds <tag> <outdir> <depth> <N> <script> <wl-timeout> [extra workload args...]
run_rounds() {
  local tag=$1 outdir=$2 depth=$3 n=$4 script=$5 wlto=$6; shift 6
  local pfile="$STAGE/scan/pin-$depth/prompts.json"
  local psha; psha=$(sha_of "$pfile")
  grep -q "^$psha " "$STAGE/cut-shas.txt" || die "CUT_SHA_NOT_PINNED $pfile"
  mkdir -p "$outdir"
  for r in $(seq 1 "$n"); do
    label="${tag}_${depth}_$r"
    rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
    if [ $rc -eq 0 ]; then
      poll_reg "$label" || { log "round $label REGISTRATION_FAILED"; tail -3 "$LOG/poll-$label.log"; rc=22; }
    fi
    if [ $rc -eq 0 ]; then
      timeout "$wlto" python3 "$STAGE/$script" "$label" --model "$MODEL_ID" \
        --prompts "$pfile" --expect-sha "$psha" \
        --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
        --pmin "$depth" --pmax "$depth" "$@" \
        --out "$outdir/x4_${depth}_$r.json" > "$LOG/$label.log" 2>&1 || rc=23
      [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
    fi
    [ $rc -eq 0 ] && log "round $label ok"
  done
}

echo "T0=$(date +%s)" > "$W/work-TS.txt"
T0=$(date +%s)
cp "$STAGE/cut-shas.txt" "$REC/cut-shas.txt"

# ---- cut exactness for the mandatory arms (1025) ----
if cut_verify 1025 > "$LOG/cutverify-stdout-1025.log" 2>&1; then
  log "cut_verify 1025 exact"
else
  die "cut_verify 1025 FAILED: $(tail -1 "$LOG/cutverify-stdout-1025.log") — mandatory arm input unproven"
fi

# ---- arm A: concurrent control ----
log "ARM A: 4x1025 concurrent N=6 (elapsed $(($(date +%s) - T0))s)"
run_rounds a1025 "$W/scanA" 1025 6 w6a_workload.py 300
log "ARM A COMPLETE (elapsed $(($(date +%s) - T0))s)"

# ---- arm B1: stagger 250 ms ----
log "ARM B1: 4x1025 stagger-250ms N=6 (elapsed $(($(date +%s) - T0))s)"
run_rounds b250 "$W/scanB250" 1025 6 w27b_stagger.py 300 --stagger-ms 250
log "ARM B1 COMPLETE (elapsed $(($(date +%s) - T0))s)"

# ---- arm B2: stagger 1000 ms ----
log "ARM B2: 4x1025 stagger-1000ms N=6 (elapsed $(($(date +%s) - T0))s)"
run_rounds b1000 "$W/scanB1000" 1025 6 w27b_stagger.py 300 --stagger-ms 1000
log "ARM B2 COMPLETE (elapsed $(($(date +%s) - T0))s)"

# ---- arm B3: event-gated ----
EL=$(($(date +%s) - T0))
if [ "$EL" -gt "$CAP_B3" ]; then
  echo "not_attempted: elapsed ${EL}s > ${CAP_B3}s guard" > "$REC/skip-b3.txt"
  log "SKIP B3 (elapsed ${EL}s > ${CAP_B3}s)"
else
  log "ARM B3: 4x1025 event-gated N=4 (elapsed ${EL}s)"
  run_rounds beg "$W/scanBEG" 1025 4 w27b_stagger.py 420 --event-gated --gate-timeout 120
  log "ARM B3 COMPLETE (elapsed $(($(date +%s) - T0))s)"
fi

# ---- arm C (optional): prefill_capacity 8192 deck ----
EL=$(($(date +%s) - T0))
if [ "$WITH_ARM_C" != 1 ] || [ "$EL" -gt "$CAP_C" ]; then
  echo "not_attempted: with_arm_c=$WITH_ARM_C elapsed ${EL}s > cap ${CAP_C}s" > "$REC/skip-arm-c.txt"
  log "SKIP arm C (with_arm_c=$WITH_ARM_C, elapsed ${EL}s)"
else
  log "ARM C: prefill8192 deck swap (elapsed ${EL}s)"
  case "$PIN_P8192_DECK" in UNSET_FILL_ME) die "P8192_PINS_UNFILLED";; esac
  [ "$(sha_of "$STAGE/w27b-prefill8192-deck.json")" = "$PIN_P8192_DECK" ] || die "P8192_DECK_STAGED_SHA"
  sudo -n cp "$STAGE/w27b-prefill8192-deck.json" "$P8192_DECK" || die "P8192_DECK_COPY_FAILED"
  [ "$(sha_of "$P8192_DECK")" = "$PIN_P8192_DECK" ] || die "P8192_DECK_INSTALLED_SHA"
  if [ -f "$W/backup/10-variant.conf.prod" ]; then
    [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
  else
    sudo -n cp "$DROPIN" "$W/backup/10-variant.conf.prod" || die "DROPIN_BACKUP_COPY_FAILED"
    [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
    log "backup: production drop-in saved $PIN_DROPIN_PROD"
  fi
  SWAP_ACTIVE=1
  sudo -n cp "$STAGE/w27b-prefill8192-dropin.conf" "$DROPIN" || die "P8192_DROPIN_INSTALL_FAILED"
  [ "$(sha_of "$DROPIN")" = "$PIN_P8192_DROPIN" ] || die "P8192_DROPIN_INSTALLED_SHA"
  sudo -n systemctl daemon-reload || die "DAEMON_RELOAD_FAILED"
  sudo -n systemctl stop "$UNIT" || die "STOP_FAILED"
  sudo -n systemctl reset-failed "$UNIT" || true
  sudo -n systemctl start "$UNIT" || die "START_FAILED"
  if poll_reg "p8192-install"; then
    log "prefill8192 deck registered"
    verify_prod  # program files must be untouched by the deck swap
    # needle sanity on the 8192 deck (generation path works)
    timeout 180 curl -s -m 150 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H "Content-Type: application/json" \
      -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"What is 17 x 23? Answer with just the number."}],"max_tokens":256,"temperature":0}' \
      > "$LOG/p8192-needle.json" 2>&1
    grep -q "391" "$LOG/p8192-needle.json" || { log "P8192_NEEDLE_FAILED: $(head -c 300 "$LOG/p8192-needle.json") — restoring"; echo '{"status":"needle_failed"}' > "$REC/arm-c-refused.json"; restore_prod_dropin; }
    if [ "$RESTORED" = 0 ]; then
      echo "{\"prefill8192_deck_installed\": true}" > "$REC/arm-c-installed.json"
      log "ARM C1: 4x1025 concurrent on prefill8192 N=6 (1025 exactness verified at window start; per-round shape gate)"
      run_rounds c8192 "$W/scanC8192" 1025 6 w6a_workload.py 300
      log "ARM C1 COMPLETE (elapsed $(($(date +%s) - T0))s)"
      if cut_verify 2049 > "$LOG/cutverify-stdout-2049.log" 2>&1; then
        log "cut_verify 2049 exact"
        log "ARM C2: 4x2049 concurrent on prefill8192 N=4"
        run_rounds c8192 "$W/scanC8192" 2049 4 w6a_workload.py 300
      else
        log "cut_verify 2049 FAILED: $(tail -1 "$LOG/cutverify-stdout-2049.log")"
        echo "cut-exactness-failed: see records/cutverify-2049.json" > "$REC/skip-c-2049.txt"
        log "SKIP C2 (cut exactness 2049)"
      fi
      log "ARM C COMPLETE (elapsed $(($(date +%s) - T0))s)"
    fi
  else
    log "P8192 REGISTRATION_FAILED — deck rejected or service failed to register; restoring"
    tail -5 "$LOG/poll-p8192-install.log"
    echo '{"status":"registration_failed"}' > "$REC/arm-c-refused.json"
    restore_prod_dropin
  fi
fi

# ---------------------------------------------------------------- restore + end verify
restore_prod_dropin
[ "$SWAP_ACTIVE" = 0 ] || [ "$RESTORED" = 1 ] || die "RESTORE_NOT_RUN"
poll_reg "restore" || die "REGISTRATION_FAILED (restore)"
verify_prod
{ sha256sum "$PKG/program/llm.loom" "$PKG/program/prepare.loom" "$PKG/program/control.loom" \
          "$PKG/program/service.loom" "$PKG/program/storage.loom" "$PKG/model.json" \
          "$LIVE_DECK" "$DROPIN" "$DDIR/20-stop-timeout.conf"; } > "$REC/pins-after.txt"
cat "$REC/pins-after.txt"
sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "DDIR_CHANGED"
bash "$STAGE/w20d-restore-verify.sh" > "$REC/restore-verify.txt" 2>&1
rc=$?
cat "$REC/restore-verify.txt" | tee -a "$LOG/driver.log"
[ $rc -eq 0 ] || die "RESTORE_VERIFY_FAILED rc=$rc"
log "W27B WINDOW COMPLETE (elapsed $(($(date +%s) - T0))s)"