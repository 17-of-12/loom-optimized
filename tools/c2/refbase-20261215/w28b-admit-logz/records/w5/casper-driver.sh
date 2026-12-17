#!/usr/bin/env bash
# w28b-driver.sh — W28-B /logz ADMIT mapping + admission_overtakes variants (RUNS ON CASPER).
# Pre-registered in ../PLAN.md (w28b-admit-logz/PLAN.md), frozen before any round.
#
# Arms (all 4x1025-exact-cut texts, W22-A pin f76e7bf6, temperature 0, seed 7, max_new 256,
# fresh restart per round, empty-prefix-cache receipt cached_tokens==0, EVERY round under a
# live SSE capture of the /logz model stream with X-Loom-Model header + clock receipts):
#   A   live deck 7581042b: 4 concurrent, N=6       [control + ADMIT capture]
#   C   live deck 7581042b: stagger 250 ms, N=4     [link validation; expect s3 truncated 4/4]
#   B   key-omitted deck (admission_overtakes deleted; trap-guarded drop-in swap, live deck
#       never written): B1 concurrent N=4, B2 stagger 250 ms N=4
# Template: w27b-driver.sh (window pattern + trap-guarded swap).
# Hard rules: never GPU 0 / loom-serve-qwen35 / casper-gpu-api; timeout on every
# restart/poll/workload; fail closed on pins (named error); records under $REC.
set -u
W=${W:-/home/austinsr/w28b-$(date -u +%Y%m%dT%H%M%SZ)}
STAGE=$W/stage; LOG=$W/log; REC=$W/records
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DROPIN=$DDIR/10-variant.conf
PORT=8402
MODEL_ID=inkling-4x192k-agent
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
NOOT_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w28b-noovertake.json
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
PIN_DROPIN_STOP=4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e
PIN_NOOT_DECK=${PIN_NOOT_DECK:-UNSET_FILL_ME}
PIN_NOOT_DROPIN=${PIN_NOOT_DROPIN:-UNSET_FILL_ME}
mkdir -p "$LOG" "$REC" "$STAGE" "$W/backup" "$REC/logz"

WITH_ARM_B=${WITH_ARM_B:-1}
CAP_B=560      # elapsed guard (s from T0): skip arm B entirely above
CAP_B2=640     # elapsed guard (s from T0): skip B2 above (B1 already running or done)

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

# ---- logz capture (read-only; model stream via X-Loom-Model header).
# AMENDMENT A1: GET /logz is snapshot-then-hold; a pre-started capture on /logz
# received only the ring replay (window ...T054000Z, killed).
# AMENDMENT A2: post-round one-shot on /logz also loses ADMIT: periodic telemetry
# runs ~10 records/s so the 128-record ring retains ~13 s < round length
# (window ...T054800Z arm A: 6/6 rounds gap-evicted the prepared records; the
# ring tail did carry span/epoch records). Fix: PRIMARY = live SSE capture on
# /logz/stream (verified live push 2026-12-17T05:48Z: 885 lines/20 s incl.
# request_end/span/epoch), connected after registration and before the first
# request; SECONDARY = post-round one-shot ring tail (.jsonl, span/epoch bonus).
# AMENDMENT A3: window ...T055300Z wrote all captures to one flat $REC/logz with
# arm-shared basenames (x4_1025_<r>) — later arms overwrote earlier arms'
# captures (only A5/A6 + B2x4 survived, by byte/identity match against the
# driver log). Fix: per-arm capture dirs $outdir/logz/ (created by run_rounds).
CAPID=""
cap_start() { # <dir> <basename>
  python3 -c 'import time;print(time.monotonic_ns())' > "$1/clock-$2-pre.txt"
  timeout 240 curl -sN --max-time 230 -H "X-Loom-Model: $MODEL_ID" \
    -H "Accept: text/event-stream" \
    "http://127.0.0.1:$PORT/logz/stream" > "$1/$2.stream" 2>/dev/null &
  CAPID=$!
}
cap_stop() { # <dir> <basename>
  if [ -n "$CAPID" ]; then
    kill "$CAPID" 2>/dev/null || true
    wait "$CAPID" 2>/dev/null || true
    CAPID=""
  fi
  python3 -c 'import time;print(time.monotonic_ns())' > "$1/clock-$2-post.txt"
  timeout 10 curl -sS -m 8 -H "X-Loom-Model: $MODEL_ID" \
    "http://127.0.0.1:$PORT/logz" > "$1/$2.jsonl" 2>/dev/null &
  local cp=$!
  sleep 2
  kill $cp 2>/dev/null || true
  wait $cp 2>/dev/null || true
}

# ---------------------------------------------------------------- preflight
log "host $(hostname) user $(whoami); W=$W; WITH_ARM_B=$WITH_ARM_B"
systemctl is-active "$UNIT" | grep -q active || die PRODUCTION_NOT_ACTIVE
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die MODEL_NOT_SERVED
sudo -n systemctl is-active "$UNIT" > /dev/null || die SUDO_N_UNAVAILABLE
verify_prod
sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
[ "$(tr '\n' ' ' < "$LOG/ddir-before.txt")" = "10-variant.conf 20-stop-timeout.conf " ] || die "DDIR_UNEXPECTED: $(tr '\n' ' ' < "$LOG/ddir-before.txt")"
[ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_PROD_UNEXPECTED $(sha_of "$DROPIN")"
[ "$(sha_of "$DDIR/20-stop-timeout.conf")" = "$PIN_DROPIN_STOP" ] || die "DROPIN_STOP_UNEXPECTED"
( cd "$STAGE" && sha256sum -c PINS --quiet ) || die STAGED_PIN_MISMATCH
python3 "$STAGE/w28b_conc.py" --selftest > "$LOG/selftest-conc.txt" 2>&1 || die CONC_SELFTEST
python3 "$STAGE/w28b_stag.py" --selftest > "$LOG/selftest-stag.txt" 2>&1 || die STAG_SELFTEST
tail -1 "$LOG/selftest-conc.txt"; tail -1 "$LOG/selftest-stag.txt"
python3 - "$REC/preflight.json" "$W" <<EOF
import json, sys, hashlib
def sha(p): return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": sys.argv[2], "unit_active": True, "prod_pins_ok": True,
       "ddir_before": open(sys.argv[2]+"/log/ddir-before.txt").read().split(),
       "staged_pins": open(sys.argv[2]+"/stage/PINS").read().split(),
       "live_deck": sha("/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json"),
       "with_arm_b": "$WITH_ARM_B"}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
log "preflight ok"

# ---------------------------------------------------------------- cut exactness verification (1025)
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
# every round: restart -> poll -> SSE capture start -> workload -> capture stop
run_rounds() {
  local tag=$1 outdir=$2 depth=$3 n=$4 script=$5 wlto=$6; shift 6
  local pfile="$STAGE/scan/pin-$depth/prompts.json"
  local psha; psha=$(sha_of "$pfile")
  grep -q "^$psha " "$STAGE/cut-shas.txt" || die "CUT_SHA_NOT_PINNED $pfile"
  mkdir -p "$outdir/logz"
  for r in $(seq 1 "$n"); do
    label="${tag}_${depth}_$r"
    base="x4_${depth}_$r"
    rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
    if [ $rc -eq 0 ]; then
      poll_reg "$label" || { log "round $label REGISTRATION_FAILED"; tail -3 "$LOG/poll-$label.log"; rc=22; }
    fi
    if [ $rc -eq 0 ]; then
      cap_start "$outdir/logz" "$base"
      timeout "$wlto" python3 "$STAGE/$script" "$label" --model "$MODEL_ID" \
        --prompts "$pfile" --expect-sha "$psha" \
        --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
        --pmin "$depth" --pmax "$depth" "$@" \
        --out "$outdir/$base.json" > "$LOG/$label.log" 2>&1 || rc=23
      cap_stop "$outdir/logz" "$base"
      [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
      local nprep nspan nepoch nsz; nprep=$(grep -c '"event":"prepared"' "$outdir/logz/$base.stream" 2>/dev/null || true)
      nspan=$(grep -c '"event":"span"' "$outdir/logz/$base.stream" 2>/dev/null || true)
      nepoch=$(grep -c '"event":"epoch"' "$outdir/logz/$base.stream" 2>/dev/null || true)
      nsz=$(wc -c < "$outdir/logz/$base.stream" 2>/dev/null || echo 0)
      log "round $label ok (stream bytes: ${nsz}, prepared: ${nprep:-0}, span: ${nspan:-0}, epoch: ${nepoch:-0})"
      [ "${nprep:-0}" -ge 4 ] || log "round $label WARN: only ${nprep:-0} prepared records in stream capture"
    fi
  done
}

echo "T0=$(date +%s)" > "$W/work-TS.txt"
T0=$(date +%s)
cp "$STAGE/cut-shas.txt" "$REC/cut-shas.txt"

if cut_verify 1025 > "$LOG/cutverify-stdout-1025.log" 2>&1; then
  log "cut_verify 1025 exact"
else
  die "cut_verify 1025 FAILED: $(tail -1 "$LOG/cutverify-stdout-1025.log") — mandatory arm input unproven"
fi

# ---- arm A: concurrent control on the live deck ----
log "ARM A: 4x1025 concurrent N=6 live deck (elapsed $(($(date +%s) - T0))s)"
run_rounds a1025 "$W/scanA" 1025 6 w28b_conc.py 300
log "ARM A COMPLETE (elapsed $(($(date +%s) - T0))s)"

# ---- arm C: stagger 250 ms on the live deck ----
log "ARM C: 4x1025 stagger-250ms N=4 live deck (elapsed $(($(date +%s) - T0))s)"
run_rounds c1025 "$W/scanC" 1025 4 w28b_stag.py 300 --stagger-ms 250
log "ARM C COMPLETE (elapsed $(($(date +%s) - T0))s)"

# ---- arm B (optional): key-omitted deck swap ----
EL=$(($(date +%s) - T0))
if [ "$WITH_ARM_B" != 1 ] || [ "$EL" -gt "$CAP_B" ]; then
  echo "not_attempted: with_arm_b=$WITH_ARM_B elapsed ${EL}s > cap ${CAP_B}s" > "$REC/skip-arm-b.txt"
  log "SKIP arm B (with_arm_b=$WITH_ARM_B, elapsed ${EL}s)"
else
  log "ARM B: noovertake deck swap (elapsed ${EL}s)"
  case "$PIN_NOOT_DECK" in UNSET_FILL_ME) die "NOOT_PINS_UNFILLED";; esac
  [ "$(sha_of "$STAGE/w28b-noovertake-deck.json")" = "$PIN_NOOT_DECK" ] || die "NOOT_DECK_STAGED_SHA"
  sudo -n cp "$STAGE/w28b-noovertake-deck.json" "$NOOT_DECK" || die "NOOT_DECK_COPY_FAILED"
  [ "$(sha_of "$NOOT_DECK")" = "$PIN_NOOT_DECK" ] || die "NOOT_DECK_INSTALLED_SHA"
  if [ -f "$W/backup/10-variant.conf.prod" ]; then
    [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
  else
    sudo -n cp "$DROPIN" "$W/backup/10-variant.conf.prod" || die "DROPIN_BACKUP_COPY_FAILED"
    [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
    log "backup: production drop-in saved $PIN_DROPIN_PROD"
  fi
  SWAP_ACTIVE=1
  sudo -n cp "$STAGE/w28b-noovertake-dropin.conf" "$DROPIN" || die "NOOT_DROPIN_INSTALL_FAILED"
  [ "$(sha_of "$DROPIN")" = "$PIN_NOOT_DROPIN" ] || die "NOOT_DROPIN_INSTALLED_SHA"
  sudo -n systemctl daemon-reload || die "DAEMON_RELOAD_FAILED"
  sudo -n systemctl stop "$UNIT" || die "STOP_FAILED"
  sudo -n systemctl reset-failed "$UNIT" || true
  sudo -n systemctl start "$UNIT" || die "START_FAILED"
  if poll_reg "noot-install"; then
    log "noovertake deck registered"
    verify_prod  # program files must be untouched by the deck swap
    timeout 180 curl -s -m 150 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H "Content-Type: application/json" \
      -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"What is 17 x 23? Answer with just the number."}],"max_tokens":256,"temperature":0}' \
      > "$LOG/noot-needle.json" 2>&1
    grep -q "391" "$LOG/noot-needle.json" || { log "NOOT_NEEDLE_FAILED: $(head -c 300 "$LOG/noot-needle.json") — restoring"; echo '{"status":"needle_failed"}' > "$REC/arm-b-refused.json"; restore_prod_dropin; }
    if [ "$RESTORED" = 0 ]; then
      echo '{"noovertake_deck_installed": true}' > "$REC/arm-b-installed.json"
      log "ARM B1: 4x1025 concurrent on noovertake deck N=4"
      run_rounds b1_1025 "$W/scanB1" 1025 4 w28b_conc.py 300
      log "ARM B1 COMPLETE (elapsed $(($(date +%s) - T0))s)"
      EL2=$(($(date +%s) - T0))
      if [ "$EL2" -gt "$CAP_B2" ]; then
        echo "not_attempted: elapsed ${EL2}s > ${CAP_B2}s guard" > "$REC/skip-b2.txt"
        log "SKIP B2 (elapsed ${EL2}s > ${CAP_B2}s)"
      else
        log "ARM B2: 4x1025 stagger-250ms on noovertake deck N=4"
        run_rounds b2_1025 "$W/scanB2" 1025 4 w28b_stag.py 300 --stagger-ms 250
        log "ARM B2 COMPLETE (elapsed $(($(date +%s) - T0))s)"
      fi
    fi
  else
    log "NOOT REGISTRATION_FAILED — deck rejected or service failed to register; restoring"
    tail -5 "$LOG/poll-noot-install.log"
    echo '{"status":"registration_failed"}' > "$REC/arm-b-refused.json"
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
log "W28B WINDOW COMPLETE (elapsed $(($(date +%s) - T0))s)"