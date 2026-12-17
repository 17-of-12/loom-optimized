#!/usr/bin/env bash
# w25a-driver-a4.sh — W25-A Window 1 extension A4 (RUNS ON CASPER). PLAN §5 (appended
# 2026-12-17T01:57Z, after A1-A3b, before this run). As-is deck only; no swap.
# A4: rows=4 live deck AS-IS, D=1028 (t=4112, c=16, mod16=0), nsess=4, N=6.
# Predictions: geometry rule G -> nondet; C1-A -> det; H-cont (overflow+alignment) -> det.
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
PIN_LIVE_DECK=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
PIN_DROPIN_STOP=4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e
mkdir -p "$LOG" "$REC"

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG/driver.log"; }
die() { log "DIE: $*"; echo "$*" > "$W/STOP_REASON"; exit 1; }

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
poll_reg() {
  timeout 900 python3 "$STAGE/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1 \
    || { tail -5 "$LOG/poll-$1.log"; die "REGISTRATION_FAILED ($1)"; }
}

log "host $(hostname); W=$W (A4 extension)"
systemctl is-active "$UNIT" | grep -q active || die PRODUCTION_NOT_ACTIVE
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die MODEL_NOT_SERVED
sudo -n systemctl is-active "$UNIT" > /dev/null || die SUDO_N_UNAVAILABLE
verify_prod
[ "$(sha_of "$DROPIN")" = "$PIN_DROPIN_PROD" ] || die "DROPIN_PROD_UNEXPECTED $(sha_of "$DROPIN")"
[ "$(sha_of "$DDIR/20-stop-timeout.conf")" = "$PIN_DROPIN_STOP" ] || die "DROPIN_STOP_UNEXPECTED"
( cd "$STAGE" && sha256sum -c PINS --quiet ) || die STAGED_PIN_MISMATCH

# cut_verify 1028 (same method as the main window)
timeout 600 python3 - 1028 "$PORT" "$MODEL_ID" "$REC/cutverify-1028.json" "$LOG/cutverify-1028.log" \
  "$STAGE/scan/pin-1028/prompts.json" <<'PY'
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
    open(out_log, "a").write("text[%d] /tokenize=%d want=%d\n" % (i, n_tok, k))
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
python3 -c "import json,sys; s=json.load(open('$REC/cutverify-1028.json'))['status']; sys.exit(0 if s=='exact' else 1)" || die "A4: cut exactness failed"
log "cut_verify 1028 exact"

# run_block (identical to w25a-driver.sh)
pfile="$STAGE/scan/pin-1028/prompts.json"; psha=$(sha_of "$pfile")
grep -q "^$psha " "$STAGE/cut-shas.txt" || die "CUT_SHA_NOT_PINNED $pfile"
outdir="$W/scan/1028-nsess4"; mkdir -p "$outdir"
for r in $(seq 1 6); do
  label="x4_1028_$r"; rc=0
  timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
  [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
  if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
  if [ $rc -eq 0 ]; then
    timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
      --prompts "$pfile" --expect-sha "$psha" \
      --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
      --pmin 1028 --pmax 1028 \
      --out "$outdir/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
    [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
  fi
  [ $rc -eq 0 ] && log "round $label ok"
done
log "A4 COMPLETE"

# end verify
{ sha256sum "$PKG/program/llm.loom" "$PKG/program/prepare.loom" "$PKG/program/control.loom" \
          "$PKG/program/service.loom" "$PKG/program/storage.loom" "$PKG/model.json" \
          "$LIVE_DECK" "$DROPIN" "$DDIR/20-stop-timeout.conf"; } > "$REC/pins-after.txt"
bash "$STAGE/w20d-restore-verify.sh" > "$REC/restore-verify.txt" 2>&1
rc=$?
tail -3 "$REC/restore-verify.txt" | tee -a "$LOG/driver.log"
[ $rc -eq 0 ] || die "RESTORE_VERIFY_FAILED rc=$rc"
log "W25A A4 COMPLETE"