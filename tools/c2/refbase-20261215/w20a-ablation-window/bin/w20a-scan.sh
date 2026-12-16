#!/bin/bash
# w20a-scan.sh — W20-A descriptive depth scan (RUN-SHEET W18-B §6, ADDENDUM D5/D6).
# Runs AFTER the main driver (or standalone): depths 8183 and 15990, arms A then B,
# 8 rounds/arm/depth, probe search inside each arm's window, scan_score.py descriptive.
# No verdict is computed from this phase (PLAN §5). Droppable per pre-registration.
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
DECKA=$DECKS/deckA-draft0-7581042b.json
DECKB=$DECKS/deckB-draft0-cap0.json
DEPTHS="8183 15990"

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG/driver.log"; }

die() { log "DIE-SCAN: $*"; echo "$*" > "$W/STOP_REASON_SCAN"; exit 1; }

restore_production() {
  sudo -n rm -f "$DDIR/30-w20a-armA.conf" "$DDIR/30-w20a-armB.conf" 2>/dev/null
  sudo -n systemctl daemon-reload 2>/dev/null
  b="$BACKUP/program_llm.loom"
  if [ -f "$b" ] && [ "$(sha_of "$PKG/program/llm.loom")" != "$(sha_of "$b")" ]; then
    cp "$b" "$PKG/program/llm.loom.w20a-new" && mv "$PKG/program/llm.loom.w20a-new" "$PKG/program/llm.loom"
  fi
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
  if ! systemctl is-active "$UNIT" 2>/dev/null | grep -q active; then sudo -n systemctl start "$UNIT" 2>/dev/null; fi
}

stop_unit() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sleep 2
  systemctl is-active "$UNIT" | grep -q inactive || die "unit still active after stop"
  if ss -ltn 2>/dev/null | grep -qE ':(8402|8405)\b'; then die "stale listener"; fi
}

install_dropin() { # <arm> <deck>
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
  sudo -n cp "$W/dd/30-w20a-$1.conf" "$DDIR/30-w20a-$1.conf" || die "drop-in install failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
}

poll_reg() {
  timeout 900 python3 "$STAGE/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-$1.log" 2>&1
}

start_arm() { # <arm> <deck>
  install_dropin "$1" "$2"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
  sudo -n systemctl start "$UNIT" || die "start failed ($1)"
  poll_reg "scan-$1" || { tail -5 "$LOG/poll-scan-$1.log"; die "registration failed (scan $1)"; }
}

# probe search: writes $2/prompts.json (4 truncated prompts) + $2/offsets.json,
# logs every probe to $LOG/scan-probe-$1.log. target=$1, outdir=$2.
probe_search() {
  local target=$1 outdir=$2
  mkdir -p "$outdir"
  timeout 3600 python3 - "$target" "$STAGE/prompts_base.json" "$outdir" "$PORT" "$MODEL_ID" "$LOG/scan-probe-$target.log" <<'PY'
import json, sys, time, urllib.request
target, prompts_path, outdir, port, model, probe_log = sys.argv[1:6]
target = int(target)
prompts = json.load(open(prompts_path))
def probe(text):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": text}],
                       "max_tokens": 1, "temperature": 0}).encode()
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
offsets = []
report = []
for i, p in enumerate(prompts):
    lo, hi = 0, len(p)
    best = None
    probes = 0
    # initial guess from full-prompt token rate
    full_pt = probe(p)
    probes += 1
    if full_pt is None:
        raise SystemExit("PROBE_ERROR: no usage.prompt_tokens on full prompt %d" % i)
    guess = int(target * len(p) / full_pt)
    lo, hi = 0, len(p)
    for k in range(11):  # bounded: full-prompt probe + <= 11 binary probes = <= 12 per (depth, prompt)
        off = min(max(guess, 64), len(p) - 64)
        pt = probe(p[:off])
        probes += 1
        report.append({"prompt": i, "probe": k, "offset": off, "prompt_tokens": pt})
        probe_log_write = "%s probe[%d/%d] off=%d pt=%s target=%d\n" % (i, k, probes, off, pt, target)
        open(probe_log, "a").write(probe_log_write)
        if pt is None:
            raise SystemExit("PROBE_ERROR: no usage on prompt %d probe %d" % (i, k))
        if abs(pt - target) <= 2:
            best = off
            break
        if pt < target:
            lo = off
        else:
            hi = off
        guess = (lo + hi) // 2
    if best is None:
        # within +-2 unreachable: record achieved depth, bracketing-only
        best = (lo + hi) // 2
        report.append({"prompt": i, "bracketing_only": True, "offset": best,
                       "note": "achieved depth recorded; +-2 unreachable in 12 probes"})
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

scan_arm() { # <arm> <deck> <outdir-letter>
  local arm=$1 deck=$2 letter=$3 depth r d
  start_arm "$arm" "$deck"
  for depth in $DEPTHS; do
    log "scan $arm depth $depth: probe search"
    probe_search "$depth" "$W/scan/pin-$depth-$letter"
    # sha-pin the scan prompt file before any scan round (PLAN §5 requirement)
    sha256sum "$W/scan/pin-$depth-$letter/prompts.json" >> "$REC/scan-prompt-shas.txt"
  done
  for depth in $DEPTHS; do
    mkdir -p "$W/scan/$depth/$letter"
    local scan_sha; scan_sha=$(sha_of "$W/scan/pin-$depth-$letter/prompts.json")
    for r in 1 2 3 4 5 6 7 8; do
      local label="sc_${depth}_${letter}_$r"
      local rc=0
      timeout 60 sudo -n systemctl restart "$UNIT" || rc=21
      if [ $rc -eq 0 ]; then poll_reg "$label" || rc=22; fi
      if [ $rc -eq 0 ]; then
        timeout 300 python3 "$STAGE/w6a_workload.py" "$label" --model "$MODEL_ID" \
          --prompts "$W/scan/pin-$depth-$letter/prompts.json" --expect-sha "$scan_sha" \
          --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
          --pmin $((depth-8)) --pmax $((depth+8)) \
          --out "$W/scan/$depth/$letter/$label.json" > "$LOG/$label.log" 2>&1 || rc=23
      fi
      if [ $rc -ne 0 ]; then
        log "scan round $label REFUSED rc=$rc: $(tail -2 "$LOG/$label.log" 2>/dev/null | tr '\n' '~')"
      else
        log "scan round $label ok"
      fi
    done
    timeout 60 python3 "$STAGE/scan_score.py" --rounds "$W/scan/$depth/$letter" \
      --pmin $((depth-8)) --pmax $((depth+8)) --label "$depth/$letter" \
      --json "$REC/scan-$depth-$letter.json" > "$REC/scan-$depth-$letter.txt" 2>&1
    log "scan_score $depth/$letter exit $?"; cat "$REC/scan-$depth-$letter.txt"
  done
  stop_unit
}

log "=== W20-A scan phase start (descriptive; no verdict) ==="
[ "$(sha_of "$PKG/program/llm.loom")" = "$PIN_LLM" ] || die "program not at production pin — main driver restore incomplete?"
[ "$(sha_of "$LIVE_DECK")" = "$PIN_LIVE_DECK" ] || die LIVE_DECK_UNEXPECTED
stop_unit
scan_arm armA "$DECKA" A
scan_arm armB "$DECKB" B
# restore
sudo -n rm -f "$DDIR/30-w20a-armA.conf" "$DDIR/30-w20a-armB.conf"
sudo -n systemctl daemon-reload
sudo -n systemctl reset-failed "$UNIT" 2>/dev/null
sudo -n systemctl start "$UNIT" || die "production start failed after scan"
poll_reg scan-restore || die "production registration failed after scan"
curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$MODEL_ID" || die "model not served after scan"
log "=== W20-A scan phase complete; production restored ==="