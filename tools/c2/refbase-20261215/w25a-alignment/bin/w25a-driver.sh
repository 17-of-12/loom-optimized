#!/usr/bin/env bash
# w25a-driver.sh — W25-A Window 1 alignment probes (RUNS ON CASPER).
# Pre-registered in ../w25a-alignment/PLAN.md (frozen before any round).
#
# Arms (task Lane W25-A Window 1):
#   A1  rows=4 live deck AS-IS, D=1023 (t=4092, mod16=12), nsess=4, N=6   [geometry:det / C1-A:nondet]
#   A2  rows=2 deck 18c0c02b via temp drop-in swap, D=2047 (t=4094, mod16=14), nsess=2, N=6
#   A3a rows=4 live deck AS-IS, D=1024 (t=4096, aligned control), nsess=4, N=6   [budget-optional]
#   A3b rows=4 live deck AS-IS, D=1023, nsess=2 (t=2046, mod16=14, t<2048), N=4  [budget-optional]
#
# Template: w23a-driver.sh 20b9fd69d28a0655bcf5ce72fca26e6917aea999b82d64779699a5490e4b3498
# Changes vs template: run_block generalized to nsess=4 (prompts.json); arm order A1 -> A2(swap)
# -> A3a -> A3b; cap 2100 s may skip ONLY A3 arms (PLAN §2).
# Hard rules: never GPU 0 / loom-serve-qwen35 / casper-gpu-api; timeout on every
# restart/poll/workload; fail closed on pins (named error); records under $REC.
set -u
W=${W:-/home/austinsr/w25a-$(date -u +%Y%m%dT%H%M%SZ)}
STAGE=$W/stage; LOG=$W/log; REC=$W/records
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DROPIN=$DDIR/10-variant.conf
PORT=8402
MODEL_ID=inkling-4x192k-agent
LIVE_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
ROWS2_DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w23a-rows2.json
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
PIN_DROPIN_STOP=4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e
PIN_ROWS2_DECK=18c0c02bc2f9b494ea828162fa2fd92be97fd0fccc2118349fa23a5c1c552d30
PIN_ROWS2_DROPIN=183974f5b0efe7116ae662b7517aec21d7565bfc878b74b254aaedc48b05bc02
mkdir -p "$LOG" "$REC" "$STAGE" "$W/scan" "$W/backup"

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
tail -1 "$LOG/selftest-workload.txt"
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
cut_verify() { # <depth> <prompt-file> [...]
  local D=$1; shift
  timeout 600 python3 - "$D" "$PORT" "$MODEL_ID" "$REC/cutverify-$D.json" "$LOG/cutverify-$D.log" "$@" <<'PY'
import json, sys, urllib.request
D, port, model, out_json, out_log = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
files = sys.argv[6:]
k = D - 15
def post(path, body, timeout_s):
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout_s)
texts = []
for f in files:
    for t in json.load(open(f)):
        if t not in texts:
            texts.append(t)
res = {"depth": D, "expected_local": k, "files": list(files), "prompts": []}
for i, text in enumerate(texts):
    with post("/tokenize", {"model": model, "content": text}, 60) as r:
        n_tok = len(json.load(r)["tokens"])
    line = "text[%d] /tokenize=%d want=%d" % (i, n_tok, k)
    open(out_log, "a").write(line + "\n")
    if n_tok != k:
        res["status"] = "TOKENIZE_MISMATCH"; res["achieved"] = n_tok
        json.dump(res, open(out_json, "w"), indent=1); sys.exit("CUT_VERIFY_FAILED depth=%d text=%d: /tokenize %d != %d" % (D, i, n_tok, k))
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
    open(out_log, "a").write("text[%d] usage.prompt_tokens=%s want=%d\n" % (i, pt, D))
    if pt != D:
        res["status"] = "USAGE_MISMATCH"; res["achieved"] = pt
        json.dump(res, open(out_json, "w"), indent=1)
        sys.exit("CUT_VERIFY_FAILED depth=%d text=%d: usage %s != %d (accept only ==)" % (D, i, pt, D))
    res["prompts"].append({"text": i, "tokenize": n_tok, "usage": pt})
res["status"] = "exact"
json.dump(res, open(out_json, "w"), indent=1)
print("cut_verify exact depth=%d texts=%d" % (D, len(texts)))
PY
}

run_block() { # <nsess> <depth> <N>
  local nsess=$1 depth=$2 n=$3 pfile psha label rc
  case "$nsess" in
    1) pfile="$STAGE/scan/pin-$depth/prompts1.json" ;;
    2) pfile="$STAGE/scan/pin-$depth/prompts2.json" ;;
    4) pfile="$STAGE/scan/pin-$depth/prompts.json" ;;
    *) die "run_block: nsess $nsess unsupported" ;;
  esac
  psha=$(sha_of "$pfile")
  grep -q "^$psha " "$STAGE/cut-shas.txt" || die "CUT_SHA_NOT_PINNED $pfile"
  local outdir="$W/scan/$depth-nsess$nsess"
  mkdir -p "$outdir"
  for r in $(seq 1 "$n"); do
    label="x${nsess}_${depth}_$r"
    rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
    if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
    if [ $rc -eq 0 ]; then
      timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
        --prompts "$pfile" --expect-sha "$psha" \
        --temperature 0.0 --seed 7 --nsess "$nsess" --max-new 256 \
        --pmin "$depth" --pmax "$depth" \
        --out "$outdir/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
      [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
    fi
    [ $rc -eq 0 ] && log "round $label ok"
  done
}

guard() { # <label> <elapsed> <limit> — returns 1 (skip) when over
  if [ "$2" -gt "$3" ]; then
    echo "not_attempted: elapsed ${2}s > ${3}s guard at block start" > "$REC/skip-$1.txt"
    log "SKIP $1 (elapsed ${2}s > ${3}s guard)"
    return 1
  fi
  return 0
}

# ---------------------------------------------------------------- run
echo "T0=$(date +%s)" > "$W/work-TS.txt"
T0=$(date +%s)
cp "$STAGE/cut-shas.txt" "$REC/cut-shas.txt"
for D in 1023 1024 2047; do
  if [ "$D" = 2047 ]; then
    cut_verify "$D" "$STAGE/scan/pin-$D/prompts2.json" > "$LOG/cutverify-stdout-$D.log" 2>&1 \
      && log "cut_verify $D exact" || log "cut_verify $D FAILED: $(tail -1 "$LOG/cutverify-stdout-$D.log")"
  else
    cut_verify "$D" "$STAGE/scan/pin-$D/prompts.json" "$STAGE/scan/pin-$D/prompts2.json" \
      > "$LOG/cutverify-stdout-$D.log" 2>&1 \
      && log "cut_verify $D exact" || log "cut_verify $D FAILED: $(tail -1 "$LOG/cutverify-stdout-$D.log")"
  fi
done

# ---- A1: rows=4 as-is, D=1023, nsess=4, N=6 (no swap)
elapsed=$(( $(date +%s) - T0 ))
python3 -c "import json,sys; s=json.load(open('$REC/cutverify-1023.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
  || die "A1 skipped: cut exactness failed (see records/cutverify-1023.json)"
log "BLOCK A1 depth 1023 N=6 nsess=4 rows=4 as-is (elapsed ${elapsed}s)"
run_block 4 1023 6

# ---- A2: rows=2 swap, D=2047, nsess=2, N=6
python3 -c "import json,sys; s=json.load(open('$REC/cutverify-2047.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
  || die "A2 skipped: cut exactness failed (see records/cutverify-2047.json)"
[ "$(sha_of "$STAGE/rows2-deck.json")" = "$PIN_ROWS2_DECK" ] || die "ROWS2_DECK_STAGED_SHA $(sha_of "$STAGE/rows2-deck.json")"
[ "$(sha_of "$STAGE/rows2-dropin.conf")" = "$PIN_ROWS2_DROPIN" ] || die "ROWS2_DROPIN_STAGED_SHA $(sha_of "$STAGE/rows2-dropin.conf")"
sudo -n cp "$STAGE/rows2-deck.json" "$ROWS2_DECK" || die "ROWS2_DECK_COPY_FAILED"
[ "$(sha_of "$ROWS2_DECK")" = "$PIN_ROWS2_DECK" ] || die "ROWS2_DECK_INSTALLED_SHA"
if [ -f "$W/backup/10-variant.conf.prod" ]; then
  [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
else
  sudo -n cp "$DROPIN" "$W/backup/10-variant.conf.prod" || die "DROPIN_BACKUP_COPY_FAILED"
  [ "$(sha_of "$W/backup/10-variant.conf.prod")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_BACKUP_SHA"
  log "backup: production drop-in saved $PIN_DROPIN_PROD"
fi
SWAP_ACTIVE=1
sudo -n cp "$STAGE/rows2-dropin.conf" "$DROPIN" || die "ROWS2_DROPIN_INSTALL_FAILED"
[ "$(sha_of "$DROPIN")" = "$PIN_ROWS2_DROPIN" ] || die "ROWS2_DROPIN_INSTALLED_SHA"
sudo -n systemctl daemon-reload || die "DAEMON_RELOAD_FAILED"
sudo -n systemctl stop "$UNIT" || die "STOP_FAILED"
sudo -n systemctl reset-failed "$UNIT" || true
sudo -n systemctl start "$UNIT" || die "START_FAILED"
poll_reg "rows2-install"
verify_prod  # program files must be untouched by the deck swap
timeout 180 curl -s -m 150 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"What is 17 x 23? Answer with just the number."}],"max_tokens":256,"temperature":0}' \
  > "$LOG/rows2-needle.json" 2>&1
grep -q "391" "$LOG/rows2-needle.json" || die "ROWS2_NEEDLE_FAILED: $(head -c 300 "$LOG/rows2-needle.json")"
log "rows=2 deck serving; needle ok"
echo "{\"rows2_deck\": \"$PIN_ROWS2_DECK\", \"rows2_dropin\": \"$PIN_ROWS2_DROPIN\", \"fields\": \"rows 4->2, max_sessions 4->2\"}" > "$REC/window1-deck.json"
log "BLOCK A2 depth 2047 N=6 nsess=2 rows=2 swap"
run_block 2 2047 6

# ---- restore after A2 (trap-guarded; explicit here so A3 arms run on the as-is deck)
restore_prod_dropin
[ "$RESTORED" = 1 ] || die "RESTORE_NOT_RUN"
poll_reg "restore-after-a2"
verify_prod
[ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_PROD_UNEXPECTED_AFTER_RESTORE"

# ---- A3a / A3b: as-is arms, budget-optional (cap may skip ONLY these; PLAN §2)
python3 -c "import json,sys; s=json.load(open('$REC/cutverify-1024.json'))['status']; sys.exit(0 if s=='exact' else 1)" \
  || echo "cut-exactness-failed: see records/cutverify-1024.json" > "$REC/skip-A3a.txt"
elapsed=$(( $(date +%s) - T0 ))
if guard "A3a" "$elapsed" 2100; then
  if [ -f "$REC/cutverify-1024.json" ] && python3 -c "import json,sys; s=json.load(open('$REC/cutverify-1024.json'))['status']; sys.exit(0 if s=='exact' else 1)"; then
    log "BLOCK A3a depth 1024 N=6 nsess=4 rows=4 as-is control (elapsed ${elapsed}s)"
    run_block 4 1024 6
  else
    log "SKIP A3a (cut exactness)"
  fi
fi
elapsed=$(( $(date +%s) - T0 ))
if guard "A3b" "$elapsed" 2100; then
  log "BLOCK A3b depth 1023 N=4 nsess=2 rows=4 as-is (elapsed ${elapsed}s)"
  run_block 2 1023 4
fi
log "WINDOW 1 COMPLETE (elapsed $(( $(date +%s) - T0 ))s)"

# ---------------------------------------------------------------- end verify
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
log "W25A WINDOW 1 COMPLETE (elapsed $(( $(date +%s) - T0 ))s)"