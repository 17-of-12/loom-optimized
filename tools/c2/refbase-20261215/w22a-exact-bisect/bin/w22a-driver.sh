#!/usr/bin/env bash
# w22a-driver.sh — W22-A exact-depth determinism bisect + EXP-1 rows=1 (RUNS ON CASPER).
# Pre-registered in ../PLAN.md (w22a-exact-bisect/PLAN.md), frozen before any round.
#
# Window 1: rows=4 exact-depth scan, production config AS-IS (no drop-in, no file swap).
# Window 2: rows=1 arms via temp drop-in swap (rows1 deck is a NEW file; live deck untouched;
#           program files never touched). Restore is trap-guarded: any exit path during
#           window 2 restores the production drop-in byte-identical before dying.
#
# Hard rules: never GPU 0 / loom-serve-qwen35 / casper-gpu-api; timeout on every
# restart/poll/workload; fail closed on pins (named error); records under $REC.
set -u
W=${W:-/home/austinsr/w22a-$(date -u +%Y%m%dT%H%M%SZ)}
STAGE=$W/stage; LOG=$W/log; REC=$W/records
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DROPIN=$DDIR/10-variant.conf
PORT=8402
MODEL_ID=inkling-4x192k-agent
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
ROWS1_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w22a-rows1.json
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
PIN_DROPIN_STOP=4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e
PIN_ROWS1_DECK=41ee65fe4fc4f19c0250ce56fbf22cf2dc7294692080720df3274ef79085936c
PIN_ROWS1_DROPIN=01a1dba6bfd397198ebf28fe0241d9100e3be8b2d0f81f4c7247dfb108d0bdf0
mkdir -p "$LOG" "$REC" "$STAGE" "$W/scan4" "$W/scan1" "$W/backup"

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG/driver.log"; }
die() { log "DIE: $*"; echo "$*" > "$W/STOP_REASON"; exit 1; }

W2_ACTIVE=0; RESTORED=0
restore_prod_dropin() {
  [ "$W2_ACTIVE" = 1 ] && [ "$RESTORED" = 0 ] || return 0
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
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1 \
    || { tail -5 "$LOG/poll-$1.log"; die "REGISTRATION_FAILED ($1)"; }
}

# ---------------------------------------------------------------- preflight
log "host $(hostname) user $(whoami); W=$W"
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
python3 "$STAGE/scan_score.py" --selftest > "$LOG/selftest-scan-score.txt" 2>&1 || die SCAN_SCORE_SELFTEST
tail -1 "$LOG/selftest-workload.txt"; tail -1 "$LOG/selftest-scan-score.txt"
python3 - "$REC/preflight.json" "$W" <<EOF
import json, sys, hashlib
def sha(p): return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": sys.argv[2], "unit_active": True, "prod_pins_ok": True,
       "ddir_before": open(sys.argv[2]+"/log/ddir-before.txt").read().split(),
       "staged_pins": open(sys.argv[2]+"/stage/PINS").read().split(),
       "live_deck": sha("/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json")}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
log "preflight ok"

# ---------------------------------------------------------------- cut exactness verification
# Per depth: /tokenize(cut) == D-15 per prompt (service tokenizer), then one max_tokens=1
# chat probe per prompt with usage.prompt_tokens == D (accept ONLY ==). PLAN §2.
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
prompts1 = json.load(open(stage + "/scan/pin-%d/prompts1.json" % D))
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

run_block() { # <window:4|1> <depth> <N>
  local win=$1 depth=$2 n=$3 pfile psha label rc
  if [ "$win" = 4 ]; then pfile="$STAGE/scan/pin-$depth/prompts.json"; else pfile="$STAGE/scan/pin-$depth/prompts1.json"; fi
  psha=$(sha_of "$pfile")
  grep -q "^$psha " "$STAGE/cut-shas.txt" || die "CUT_SHA_NOT_PINNED $pfile"
  local outdir; if [ "$win" = 4 ]; then outdir="$W/scan4/$depth"; else outdir="$W/scan1/$depth"; fi
  mkdir -p "$outdir"
  for r in $(seq 1 "$n"); do
    label="x${win}_${depth}_$r"
    rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
    if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
    if [ $rc -eq 0 ]; then
      timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
        --prompts "$pfile" --expect-sha "$psha" \
        --temperature 0.0 --seed 7 --nsess "$win" --max-new 256 \
        --pmin "$depth" --pmax "$depth" \
        --out "$outdir/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
      [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
    fi
    [ $rc -eq 0 ] && log "round $label ok"
  done
  if [ "$win" = 4 ]; then
    timeout 60 python3 "$STAGE/scan_score.py" --rounds "$outdir" \
      --pmin "$depth" --pmax "$depth" --label "$depth" \
      --json "$REC/scan-$depth.json" > "$REC/scan-$depth.txt" 2>&1
    log "scan_score $depth exit $?"; cat "$REC/scan-$depth.txt" | tee -a "$LOG/driver.log"
  fi
}

guard() { # <label> <elapsed> <limit> — returns 1 (skip) when over
  if [ "$2" -gt "$3" ]; then
    echo "not_attempted: elapsed ${2}s > ${3}s guard at block start" > "$REC/skip-$1.txt"
    log "SKIP $1 (elapsed ${2}s > ${3}s guard)"
    return 1
  fi
  return 0
}

# ---------------------------------------------------------------- window 1: rows=4 exact-depth scan
echo "T0=$(date +%s)" > "$W/work-TS.txt"
T0=$(date +%s)
GLOBAL_STOP=0
cp "$STAGE/cut-shas.txt" "$REC/cut-shas.txt"
for D in 1024 1025 512 640 768 896 1020 1026 4097; do
  if cut_verify "$D" > "$LOG/cutverify-stdout-$D.log" 2>&1; then
    log "cut_verify $D exact"
  else
    log "cut_verify $D FAILED: $(tail -1 "$LOG/cutverify-stdout-$D.log")"
  fi
done
for D in 1024 1025 512; do
  python3 -c "import json,sys; s=json.load(open('$REC/cutverify-$D.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
    || { echo "cut-exactness-failed: see records/cutverify-$D.json" > "$REC/skip-$D.txt"; log "SKIP $D (cut exactness)"; continue; }
  run_block 4 "$D" 6
done
for spec in "640 1500 4" "768 1680 4" "896 1860 4" "1020 2040 4" "1026 2220 4"; do
  set -- $spec; D=$1; LIM=$2; N=$3
  elapsed=$(( $(date +%s) - T0 ))
  if [ "$elapsed" -gt 3300 ]; then
    GLOBAL_STOP=1
    echo "cap_stop: elapsed ${elapsed}s > 3300s at block $D start" > "$REC/cap_stop.json"
    log "GLOBAL CAP: skipping remaining blocks (elapsed ${elapsed}s)"
    break
  fi
  guard "w1-$D" "$elapsed" "$LIM" || continue
  python3 -c "import json,sys; s=json.load(open('$REC/cutverify-$D.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
    || { log "SKIP $D (cut exactness)"; continue; }
  log "BLOCK w1 depth $D N=$N (elapsed ${elapsed}s)"
  run_block 4 "$D" "$N"
done
log "WINDOW 1 COMPLETE (elapsed $(( $(date +%s) - T0 ))s)"

# mid-window pin re-check before window 2 (PLAN §8)
verify_prod
[ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_PROD_CHANGED_MIDWINDOW"

# ---------------------------------------------------------------- window 2: rows=1 EXP-1 arms
if [ "$GLOBAL_STOP" = 1 ]; then
  log "WINDOW 2 SKIPPED (global cap fired in window 1)"
else
[ "$(sha_of "$STAGE/rows1-deck.json")" = "$PIN_ROWS1_DECK" ] || die "ROWS1_DECK_STAGED_SHA $(sha_of "$STAGE/rows1-deck.json")"
[ "$(sha_of "$STAGE/rows1-dropin.conf")" = "$PIN_ROWS1_DROPIN" ] || die "ROWS1_DROPIN_STAGED_SHA $(sha_of "$STAGE/rows1-dropin.conf")"
sudo -n cp "$STAGE/rows1-deck.json" "$ROWS1_DECK" || die "ROWS1_DECK_COPY_FAILED"
[ "$(sha_of "$ROWS1_DECK")" = "$PIN_ROWS1_DECK" ] || die "ROWS1_DECK_INSTALLED_SHA"
if [ -f "$W/backup/10-variant.conf.prod" ]; then
  [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
else
  sudo -n cp "$DROPIN" "$W/backup/10-variant.conf.prod" || die "DROPIN_BACKUP_COPY_FAILED"
  [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
  log "backup: production drop-in saved $PIN_DROPIN_PROD"
fi
W2_ACTIVE=1
sudo -n cp "$STAGE/rows1-dropin.conf" "$DROPIN" || die "ROWS1_DROPIN_INSTALL_FAILED"
[ "$(sha_of "$DROPIN")" = "$PIN_ROWS1_DROPIN" ] || die "ROWS1_DROPIN_INSTALLED_SHA"
sudo -n systemctl daemon-reload || die "DAEMON_RELOAD_FAILED"
sudo -n systemctl stop "$UNIT" || die "STOP_FAILED"
sudo -n systemctl reset-failed "$UNIT" || true
sudo -n systemctl start "$UNIT" || die "START_FAILED"
poll_reg "rows1-install"
verify_prod  # program files must be untouched by the deck swap
# needle sanity on the rows=1 deck (generation path works)
timeout 180 curl -s -m 150 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"What is 17 x 23? Answer with just the number."}],"max_tokens":256,"temperature":0}' \
  > "$LOG/rows1-needle.json" 2>&1
grep -q "391" "$LOG/rows1-needle.json" || die "ROWS1_NEEDLE_FAILED: $(head -c 300 "$LOG/rows1-needle.json")"
log "rows=1 deck serving; needle ok"
echo "{\"rows1_deck\": \"$PIN_ROWS1_DECK\", \"rows1_dropin\": \"$PIN_ROWS1_DROPIN\", \"model_line\": \"--model=$ROWS1_DECK\"}" > "$REC/window2-deck.json"

T2=$(date +%s)
for spec in "1025 6 99999" "4097 4 900" "1024 4 1080"; do
  set -- $spec; D=$1; N=$2; LIM=$3
  elapsed=$(( $(date +%s) - T2 ))
  guard "w2-$D" "$elapsed" "$LIM" || continue
  python3 -c "import json,sys; s=json.load(open('$REC/cutverify-$D.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
    || { log "SKIP $D (cut exactness)"; continue; }
  log "BLOCK w2 depth $D N=$N rows=1 (T2 elapsed ${elapsed}s)"
  run_block 1 "$D" "$N"
done
fi  # GLOBAL_STOP

# ---------------------------------------------------------------- restore + end verify
restore_prod_dropin
[ "$RESTORED" = 1 ] || die "RESTORE_NOT_RUN"
poll_reg "restore"
verify_prod
{ sha256sum "$PKG/program/llm.loom" "$PKG/program/prepare.loom" "$PKG/program/control.loom" \
          "$PKG/program/service.loom" "$PKG/program/storage.loom" "$PKG/model.json" \
          "$LIVE_DECK" "$DROPIN" "$DDIR/20-stop-timeout.conf"; } > "$REC/pins-after.txt"
cat "$REC/pins-after.txt"
sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "DDIR_CHANGED"
bash "$W/w20d-restore-verify.sh" > "$REC/restore-verify.txt" 2>&1
rc=$?
cat "$REC/restore-verify.txt" | tee -a "$LOG/driver.log"
[ $rc -eq 0 ] || die "RESTORE_VERIFY_FAILED rc=$rc"
log "W22A WINDOW COMPLETE (w1 elapsed $(( $(date +%s) - T0 ))s)"