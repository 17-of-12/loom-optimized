#!/usr/bin/env bash
# w21a-depth-driver.sh — W21-A window-2 T=0 determinism depth bisect (RUNS ON CASPER).
# Pre-registered in ../w21a-depth-bisect/PLAN.md (frozen before any round).
#
# Production config AS-IS: no drop-in, no file swap, no deck change (task rule).
# Every round = cold restart of the production unit + registration poll + 4 concurrent
# sessions x 256 tok at T=0 seed 7 (w6a_workload.py, W15-A/W20-A pattern).
# Depths: 1024 1025 2048 4096 8192 (mandatory, boundary + gradient),
#         512 (control, skip if elapsed > 900 s at block start),
#         33390 (positive control on the pinned prompts file, N=6, skip if elapsed > 1320 s).
#
# Hard rules: never GPU 0 / loom-serve-qwen35 / casper-gpu-api; timeout on every
# restart/poll/workload; fail closed on pins (named error); records under $REC.
set -u
W=${W:-/home/austinsr/w21a-$(date -u +%Y%m%dT%H%M%SZ)}
STAGE=$W/stage; LOG=$W/log; REC=$W/records
UNIT=loom-serve-gfx12
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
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
PIN_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
mkdir -p "$LOG" "$REC" "$STAGE"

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

poll_reg() { # <tag>
  timeout 900 python3 "$STAGE/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1 \
    || { tail -5 "$LOG/poll-$1.log"; die "REGISTRATION_FAILED ($1)"; }
}

# probe_search <target> <outdir> — W20-A w20a-scan.sh pattern with three recorded
# deviations: (1) seed range +/-12% of the linear guess, <= 18 probes (incl. the
# full-prompt probe), accept |prompt_tokens - target| <= 2; (2) the probe request
# streams with stream_options.include_usage — measured 2026-12-16: this service's
# NON-streaming /v1/chat/completions response is a single JSON object with no
# `data:` lines, so the never-executed w20a-scan.sh parser sees no usage there
# (PROBE_ERROR on full prompt 0, first attempt of this window); streaming +
# include_usage is the w6a_workload.py-proven shape. Logs every probe.
probe_search() {
  local target=$1 outdir=$2
  mkdir -p "$outdir"
  timeout 3600 python3 - "$target" "$STAGE/prompts_base.json" "$outdir" "$PORT" "$MODEL_ID" \
      "$LOG/scan-probe-$target.log" <<'PY'
import json, sys, urllib.request
target, prompts_path, outdir, port, model, probe_log = int(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], sys.argv[6]
prompts = json.load(open(prompts_path))
def probe(text):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": text}],
                       "max_tokens": 1, "temperature": 0,
                       "stream": True, "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port,
                                 data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        pt = None
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except Exception:
                continue
            if ev.get("usage"):
                pt = ev["usage"].get("prompt_tokens")
    return pt
offsets, report = [], []
for i, p in enumerate(prompts):
    probes = 0
    full_pt = probe(p); probes += 1
    if full_pt is None:
        raise SystemExit("PROBE_ERROR: no usage.prompt_tokens on full prompt %d" % i)
    report.append({"prompt": i, "probe": probes, "full": True, "offset": len(p), "prompt_tokens": full_pt})
    open(probe_log, "a").write("prompt[%d] full off=%d pt=%s target=%d\n" % (i, len(p), full_pt, target))
    guess = int(target * len(p) / full_pt)
    lo = max(64, int(guess * 0.88)); hi = min(len(p) - 64, int(guess * 1.12))
    best = None
    while probes < 18:
        off = min(max(guess, lo), hi)
        pt = probe(p[:off]); probes += 1
        report.append({"prompt": i, "probe": probes, "offset": off, "prompt_tokens": pt})
        open(probe_log, "a").write("prompt[%d] probe[%d] off=%d pt=%s target=%d\n" % (i, probes, off, pt, target))
        if pt is None:
            raise SystemExit("PROBE_ERROR: no usage on prompt %d probe %d" % (i, probes))
        if abs(pt - target) <= 2:
            best = off
            break
        if pt < target:
            lo = off
        else:
            hi = off
        guess = (lo + hi) // 2
    if best is None:
        best = min(max(guess, lo), hi)
        report.append({"prompt": i, "bracketing_only": True, "offset": best,
                       "note": "achieved depth recorded; +-2 unreachable in 18 probes"})
        open(probe_log, "a").write("prompt %d BRACKETING-ONLY offset=%d\n" % (i, best))
    offsets.append({"prompt": i, "offset": best})
trunc = [p[:o["offset"]] for p, o in zip(prompts, offsets)]
assert len(set(trunc)) == 4, "PROMPTS_BAD: truncated prompts not distinct"
json.dump(trunc, open(outdir + "/prompts.json", "w"))
json.dump({"target": target, "offsets": offsets, "probes": report},
          open(outdir + "/offsets.json", "w"), indent=1)
print("probe_search done target=%d" % target)
PY
  [ $? -eq 0 ] || die "PROBE_SEARCH_FAILED target=$target"
}

run_block() { # <depth> <N> <prompts-file> <expect-sha-or-empty>
  local depth=$1 n=$2 pfile=$3 psha=$4 r scan_sha rc
  mkdir -p "$W/scan/$depth"
  scan_sha=$(sha_of "$pfile")
  if [ -n "$psha" ] && [ "$scan_sha" != "$psha" ]; then
    die "PROMPTS_PIN_MISMATCH $pfile: $scan_sha != $psha"
  fi
  echo "$scan_sha  $pfile (depth $depth)" >> "$REC/scan-prompt-shas.txt"
  for r in $(seq 1 "$n"); do
    local label="bd_${depth}_$r"
    rc=0
    timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
    [ $rc -eq 0 ] || log "round $label REFUSED rc=21 (restart)"
    if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
    if [ $rc -eq 0 ]; then
      timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
        --prompts "$pfile" --expect-sha "$scan_sha" \
        --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
        --pmin $((depth-8)) --pmax $((depth+8)) \
        --out "$W/scan/$depth/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
      [ $rc -eq 0 ] || log "round $label REFUSED rc=23: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
    fi
    [ $rc -eq 0 ] && log "round $label ok"
  done
  timeout 60 python3 "$STAGE/scan_score.py" --rounds "$W/scan/$depth" \
    --pmin $((depth-8)) --pmax $((depth+8)) --label "$depth" \
    --json "$REC/scan-$depth.json" > "$REC/scan-$depth.txt" 2>&1
  log "scan_score $depth exit $?"; cat "$REC/scan-$depth.txt" | tee -a "$LOG/driver.log"
}

# ---------------------------------------------------------------- preflight
log "host $(hostname) user $(whoami); W=$W"
systemctl is-active "$UNIT" | grep -q active || die PRODUCTION_NOT_ACTIVE
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die MODEL_NOT_SERVED
sudo -n systemctl is-active "$UNIT" > /dev/null || die SUDO_N_UNAVAILABLE
verify_prod
sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
[ "$(tr '\n' ' ' < "$LOG/ddir-before.txt")" = "10-variant.conf 20-stop-timeout.conf " ] || die "DDIR_UNEXPECTED: $(tr '\n' ' ' < "$LOG/ddir-before.txt")"
( cd "$STAGE" && sha256sum -c PINS --quiet ) || die STAGED_PIN_MISMATCH
python3 "$STAGE/w6a_workload.py" --selftest > "$LOG/selftest-workload.txt" 2>&1 || die WORKLOAD_SELFTEST
python3 "$STAGE/scan_score.py" --selftest > "$LOG/selftest-scan-score.txt" 2>&1 || die SCAN_SCORE_SELFTEST
tail -1 "$LOG/selftest-workload.txt"; tail -1 "$LOG/selftest-scan-score.txt"
python3 - "$REC/preflight.json" "$W" <<EOF
import json, sys, hashlib, os
def sha(p): return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": sys.argv[2], "unit_active": True, "prod_pins_ok": True,
       "ddir_before": open(sys.argv[2]+"/log/ddir-before.txt").read().split(),
       "staged_pins": open(sys.argv[2]+"/stage/PINS").read().split(),
       "live_deck": sha("/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json")}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
log "preflight ok"

# ---------------------------------------------------------------- blocks
T0=$(date +%s)
MANDATORY="1024 1025 2048 4096 8192"
for depth in $MANDATORY; do
  log "BLOCK depth $depth: probe search"
  probe_search "$depth" "$W/scan/pin-$depth"
  run_block "$depth" 4 "$W/scan/pin-$depth/prompts.json" ""
done

# 512 control (droppable, PLAN §6)
elapsed=$(( $(date +%s) - T0 ))
if [ "$elapsed" -gt 900 ]; then
  echo "not_attempted: elapsed ${elapsed}s > 900s guard at block start" > "$REC/skip-512.txt"
  log "SKIP 512 (elapsed ${elapsed}s > 900s guard)"
else
  log "BLOCK depth 512: probe search (elapsed ${elapsed}s)"
  probe_search 512 "$W/scan/pin-512"
  run_block 512 4 "$W/scan/pin-512/prompts.json" ""
fi

# 33,390 positive control (droppable, PLAN §6); pin re-check first (PLAN §8)
verify_prod
elapsed=$(( $(date +%s) - T0 ))
if [ "$elapsed" -gt 1320 ]; then
  echo "not_attempted: elapsed ${elapsed}s > 1320s guard at block start" > "$REC/skip-33390.txt"
  log "SKIP 33390 (elapsed ${elapsed}s > 1320s guard)"
else
  log "BLOCK depth 33390: pinned prompts file, N=6 (elapsed ${elapsed}s)"
  run_block 33390 6 "$STAGE/prompts_base.json" "$PIN_PROMPTS"
  timeout 60 python3 "$STAGE/fingerprint_gate.py" "$W/scan/33390" > "$REC/fp-gate-33390.txt" 2>&1
  log "fingerprint_gate 33390 exit $? (1=FAIL expected, 2=INCONCLUSIVE=under-powered):"; cat "$REC/fp-gate-33390.txt" | tee -a "$LOG/driver.log"
fi

# ---------------------------------------------------------------- end verify
log "WINDOW ROUNDS COMPLETE; end verification"
{ sha256sum "$PKG/program/llm.loom" "$PKG/program/prepare.loom" "$PKG/program/control.loom" \
          "$PKG/program/service.loom" "$PKG/program/storage.loom" "$PKG/model.json" \
          "$LIVE_DECK"; } > "$REC/pins-after.txt"
cat "$REC/pins-after.txt"
sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "DDIR_CHANGED"
bash "$W/w20d-restore-verify.sh" > "$REC/restore-verify.txt" 2>&1
rc=$?
cat "$REC/restore-verify.txt" | tee -a "$LOG/driver.log"
[ $rc -eq 0 ] || die "RESTORE_VERIFY_FAILED rc=$rc"
log "W21A DEPTH BISECT WINDOW COMPLETE (elapsed $(( $(date +%s) - T0 ))s)"