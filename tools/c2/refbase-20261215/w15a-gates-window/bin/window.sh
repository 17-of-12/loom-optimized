#!/usr/bin/env bash
# window.sh — W15-A card window driver (RUNS ON CASPER).
#
# Phases (run in order; each writes a JSON record; --stop-after PHASE halts):
#   preflight  pins, stale-listener check, backups, staging verification
#   arm-tap    serve package T on :8402, probe, H-A workload, receipts
#   arm-kl     serve package K on :8402, L2.1 depth-102 A-vs-A floor (3 fresh-restart reps)
#   arm-prod   restore production program, draft0 deck: fingerprint positive control (32
#              rounds, expect FAIL) + S1-A short-context rounds
#   arm-w11a   swap in the W11-A artifact: S1-B short-context rounds
#   restore    restore every production file + drop-in dir, restart, verify production
#
# Hard rules honored:
# - one loom-serve per device (production stopped before any arm); never GPU 0
#   (device pinned to GPU-df296ae94fa9916a in every drop-in); timeout on every poll.
# - fail closed on every pin (named error, stop).
# - file swaps use the W10-A pattern: cp to .new -> sha verify -> atomic mv. The
#   package files are hardlinked (link counts 20-22); a truncating cp would clobber
#   every sibling inode (loom-fetch cache + other packages). mv unlinks the old
#   inode, leaving siblings untouched.
# - systemctl unit ops + /etc/systemd drop-in writes need root: sudo -n (W10-A/W13-A
#   pattern; passwordless sudo verified on this host before the window).
set -u
PHASES="preflight arm-tap arm-kl arm-prod arm-w11a restore"
STOP_AFTER=all
[ "${1:-}" = "--stop-after" ] && { STOP_AFTER=${2:?}; shift 2; }

TS=${TS:-$(date -u +%Y%m%dT%H%M%SZ)}
WORK=/home/austinsr/w15a-$TS
PKG=/opt/loom/Inkling-2-Mini-fp8kv
UNIT=loom-serve-gfx12
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE="amdgpu://GPU-df296ae94fa9916a"
PORT=8402
LOG=$WORK/log
RECORDS=$WORK/records
mkdir -p "$LOG" "$RECORDS" "$WORK/backup" "$WORK/stage" "$WORK/dd"

log() { echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG/driver.log"; }
die() { echo "FAIL-CLOSED: $*" | tee -a "$LOG/driver.log"; exit 1; }

sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }

# ---- pins (every value read back from the live host before the window; do not
# retype from memory — two wrong tails were caught by preflight on 2026-12-16) ----
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
PIN_DECK_AGENT=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
PIN_DECK_D0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
PIN_W11A=ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b
PROD_MODEL_ID=inkling-4x192k-agent
D0_MODEL_ID=inkling-fp8-4x192k

verify_pkg_pins() { # all production package files at their production pins
  local f g
  for f in "program/llm.loom:$PIN_LLM" "program/prepare.loom:$PIN_PREPARE" \
           "program/control.loom:$PIN_CONTROL" "program/service.loom:$PIN_SERVICE" \
           "program/storage.loom:$PIN_STORAGE" "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "pin mismatch $PKG/${f%%:*}: $g != ${f##*:}"
  done
}

# W10-A swap pattern: cp .new -> verify -> atomic mv (hardlink-safe)
install_file() { # <src> <dst> <expected-sha>
  local src=$1 dst=$2 want=$3 g
  cp "$src" "$dst.w15a-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w15a-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w15a-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w15a-new" "$dst" || die "mv failed $dst"
  g=$(sha_of "$dst")
  [ "$g" = "$want" ] || die "post-mv sha mismatch $dst: $g != $want"
}

stop_prod() {
  log "stopping $UNIT"
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sleep 2
  systemctl is-active "$UNIT" | grep -q inactive || die "unit still active after stop"
  # stale listeners (W13-A/W14-A): nothing may hold :8402/:8405 now
  if ss -ltn 2>/dev/null | grep -qE ":(8402|8405)\b"; then
    ss -ltnp 2>/dev/null | grep -E ":(8402|8405)\b" | tee -a "$LOG/driver.log"
    die "stale listener on 8402/8405 after stop — serialize first"
  fi
}

start_arm() { # <dropin-name> <deck-path> <expected-model-id>
  local name=$1 deck=$2 model_id=$3
  cat > "$WORK/dd/30-w15a-$name.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT --model=$deck
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$WORK/dd/30-w15a-$name.conf" "$DDIR/30-w15a-$name.conf" || die "drop-in install failed (arm $name)"
  sudo -n systemctl daemon-reload || die "daemon-reload failed (arm $name)"
  log "starting arm $name (deck $deck, model $model_id)"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "start failed (arm $name)"
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$model_id" --timeout 840 --interval 3 > "$LOG/poll-$name.log" 2>&1 \
    || { tail -5 "$LOG/poll-$name.log" | tee -a "$LOG/driver.log"; die "registration failed (arm $name)"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$model_id" \
    || die "model id not served (arm $name)"
  log "arm $name ready"
}

stop_arm() { # <dropin-name>
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sudo -n rm -f "$DDIR/30-w15a-$1.conf" || die "drop-in removal failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
}

restart_unit() { sudo -n systemctl restart "$UNIT" || die "restart failed"; }

phase() { [ "$STOP_AFTER" = all ] || [ "$STOP_AFTER" = "$1" ] || return 1; }
do_phase() { local p=$1; if phase "$p" || [ "$STOP_AFTER" = all ]; then log "PHASE $p START"; "$p"; log "PHASE $p DONE"; fi; }

# ------------------------------------------------------------------ preflight
preflight() {
  log "host $(hostname) user $(whoami)"
  systemctl is-active "$UNIT" | grep -q active || die "production not active at preflight"
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$PROD_MODEL_ID" \
    || die "production model not served at preflight"
  sudo -n systemctl is-active "$UNIT" > /dev/null || die "sudo -n systemctl unavailable"
  verify_pkg_pins
  g=$(sha_of /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json)
  [ "$g" = "$PIN_DECK_AGENT" ] || die "agent deck pin $g"
  g=$(sha_of /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json)
  [ "$g" = "$PIN_DECK_D0" ] || die "draft0 deck pin $g"
  # drop-in dir state (must be exactly the two production files)
  sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
  grep -q '^10-variant.conf$' "$LOG/ddir-before.txt" || die "unexpected drop-in dir"
  # backups of every file any arm swaps
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    cp -p "$PKG/$f" "$WORK/backup/$(echo $f | tr / _)" || die "backup failed $f"
    g=$(sha_of "$WORK/backup/$(echo $f | tr / _)")
    [ "$g" = "$(sha_of "$PKG/$f")" ] || die "backup readback mismatch $f"
  done
  # staged inputs verification (shas recorded at staging time on venus)
  [ -f "$WORK/stage/PINS" ] || die "stage PINS missing"
  ( cd "$WORK/stage" && sha256sum -c PINS --quiet ) || die "staged input pin failure"
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "python3 too old"
  python3 "$WORK/stage/w6a_workload.py" --selftest > "$LOG/w6a-selftest.log" 2>&1 \
    || { tail -3 "$LOG/w6a-selftest.log"; die "w6a_workload selftest failed"; }
  log "preflight ok; backups + stage verified"
  python3 - "$RECORDS/preflight.json" <<EOF
import json, sys, hashlib, os
def sha(p):
    return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": "$WORK", "unit_active": True,
       "pkg_pins_ok": True, "ddir_before": open("$LOG/ddir-before.txt").read().split(),
       "backups": {f: sha("$WORK/backup/"+f) for f in os.listdir("$WORK/backup")},
       "stage_pins": open("$WORK/stage/PINS").read().split()}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
}

# ------------------------------------------------------------------ arm-tap
arm-tap() {
  stop_prod
  # install package T (W10-A swap pattern; expected shas from the staged files)
  local f
  for f in llm.loom control.loom prepare.loom service.loom storage.loom; do
    install_file "$WORK/stage/pkg-t/program/$f" "$PKG/program/$f" "$(sha_of "$WORK/stage/pkg-t/program/$f")"
  done
  install_file "$WORK/stage/pkg-t/model.json" "$PKG/model.json" "$(sha_of "$WORK/stage/pkg-t/model.json")"
  start_arm tap "$WORK/decks/deploy-w15a-tap.json" w15a-tap-seq
  # probe: one-token append must stream a decodable REC1 row. w15a_seq.py's
  # decode_row is fail-closed on magic/shape/version, so a printed decoded row
  # IS the magic proof (the raw magic never appears in the probe's output).
  local ok=0 attempt
  for attempt in 1 2; do
    if timeout 120 python3 "$WORK/stage/w15a_seq.py" probe "http://127.0.0.1:$PORT" w15a-tap-seq 17 \
        > "$LOG/tap-probe-$attempt.log" 2>&1; then
      if grep -q '"spans"' "$LOG/tap-probe-$attempt.log"; then
        ok=1; break
      fi
    fi
    log "tap probe attempt $attempt failed:"; tail -2 "$LOG/tap-probe-$attempt.log"
  done
  [ $ok = 1 ] || die "tap probe failed twice — sequence capture channel unusable on this host; T arm stopped (record written)"
  # H-A workload (D probe + A + B + C)
  timeout 3600 python3 "$WORK/stage/w15a_ha.py" run "http://127.0.0.1:$PORT" w15a-tap-seq \
    "$WORK/stage/ha-ids.json" "$WORK/ha" --timeout 300 > "$LOG/ha-run.log" 2>&1 \
    || { tail -10 "$LOG/ha-run.log"; die "H-A workload failed (partial jsonl kept)"; }
  python3 "$WORK/stage/w15a_receipts.py" "$WORK/ha" "$RECORDS/w15a-receipts.json" > "$LOG/receipts.log" 2>&1 \
    || { tail -5 "$LOG/receipts.log"; die "receipts analysis failed"; }
  cp "$LOG/ha-run.log" "$RECORDS/" 2>/dev/null || true
  cp "$WORK/ha/"*.jsonl "$RECORDS/" 2>/dev/null || true
  stop_arm tap
}

# ------------------------------------------------------------------ arm-kl
arm-kl() {
  stop_prod
  local f
  for f in llm.loom control.loom prepare.loom service.loom storage.loom; do
    install_file "$WORK/stage/pkg-kl/program/$f" "$PKG/program/$f" "$(sha_of "$WORK/stage/pkg-kl/program/$f")"
  done
  install_file "$WORK/stage/pkg-kl/model.json" "$PKG/model.json" "$(sha_of "$WORK/stage/pkg-kl/model.json")"
  start_arm kl "$WORK/decks/deploy-w15a-kl.json" w15a-kl-seq
  # probe: 800256 B logits rows with the kl-patch-seq layout (bounded, before any capture)
  timeout 120 python3 "$WORK/stage/kl_probe.py" "http://127.0.0.1:$PORT" w15a-kl-seq \
    > "$LOG/kl-probe.log" 2>&1 || { tail -5 "$LOG/kl-probe.log"; die "K probe failed"; }
  # 3 independent reps, fresh restart each (cold), same 103-token text, chunk 102.
  # Capture writes raw rows (no numpy on casper); npz build + kl-stats.py scoring
  # run on venus after the window (kl_npz.py + the pinned inkling/tools/kl-stats.py).
  mkdir -p "$WORK/kl"
  local r
  for r in 1 2 3; do
    restart_unit
    timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
      --model w15a-kl-seq --timeout 840 --interval 3 > "$LOG/poll-kl-r$r.log" 2>&1 \
      || { tail -3 "$LOG/poll-kl-r$r.log"; die "registration failed (rep $r)"; }
    timeout 600 python3 "$WORK/stage/kl_capture.py" "http://127.0.0.1:$PORT" w15a-kl-seq \
      "$WORK/stage/l2-ids-103.json" "$WORK/kl/rep$r" 102 \
      > "$LOG/kl-rep$r.log" 2>&1 || { tail -5 "$LOG/kl-rep$r.log"; die "KL capture rep $r failed"; }
    sha256sum "$WORK/kl/rep$r.bin" "$WORK/kl/rep$r.meta.json" >> "$RECORDS/kl-rep-shas.txt"
  done
  cp "$LOG/kl-rep"*.log "$RECORDS/" 2>/dev/null || true
  cp "$WORK/kl/"rep*.meta.json "$RECORDS/" 2>/dev/null || true
  log "KL captures done; npz build + kl-stats scoring run on venus (post-window)"
  stop_arm kl
}

# ------------------------------------------------------------------ arm-prod
arm-prod() {
  # restore production program files first (fingerprint control = unmodified program)
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    install_file "$WORK/backup/$(echo $f | tr / _)" "$PKG/$f" "$(sha_of "$WORK/backup/$(echo $f | tr / _)")"
  done
  verify_pkg_pins
  stop_prod
  start_arm prod-d0 /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json "$D0_MODEL_ID"
  # fingerprint positive control: 32 fresh-restart rounds, expect FAIL (>=2 fingerprints)
  local r
  for r in $(seq -w 1 32); do
    restart_unit
    timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
      --model "$D0_MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-fp-$r.log" 2>&1 \
      || { tail -3 "$LOG/poll-fp-$r.log"; die "registration failed (round $r)"; }
    timeout 300 python3 "$WORK/stage/w6a_workload.py" "fp_$r" --model "$D0_MODEL_ID" \
      --prompts "$WORK/stage/prompts_base.json" \
      --expect-sha 9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c \
      --temperature 0.0 --seed 7 --nsess 4 --max-new 256 \
      --out "$WORK/fp/fp_$r.json" > "$LOG/fp-$r.log" 2>&1 \
      || { tail -3 "$LOG/fp-$r.log"; log "round $r workload failed (kept partial)"; }
  done
  mkdir -p "$RECORDS/fingerprint-rounds"
  cp "$WORK/fp/"fp_*.json "$RECORDS/fingerprint-rounds/" 2>/dev/null || true
  python3 "$WORK/stage/fingerprint_gate.py" "$RECORDS/fingerprint-rounds/" \
    > "$RECORDS/fingerprint-verdict.txt" 2>&1
  log "fingerprint gate exit=$? (expect 1 = FAIL = defect persists)"
  tail -8 "$RECORDS/fingerprint-verdict.txt" | tee -a "$LOG/driver.log"
  # S1-A: short-context rounds (3, fresh restart each) on the production program
  for r in 1 2 3; do
    restart_unit
    timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
      --model "$D0_MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-s1a-$r.log" 2>&1 \
      || die "registration failed (S1-A $r)"
    timeout 300 python3 "$WORK/stage/w6a_workload.py" "s1a_$r" --model "$D0_MODEL_ID" \
      --prompts "$WORK/stage/s1-prompts.json" \
      --expect-sha "$(sha_of "$WORK/stage/s1-prompts.json")" \
      --temperature 0.0 --seed 7 --nsess 4 --max-new 64 --pmin 1 --pmax 1024 \
      --out "$WORK/s1/s1a_$r.json" > "$LOG/s1a-$r.log" 2>&1 \
      || { tail -3 "$LOG/s1a-$r.log"; die "S1-A round $r failed"; }
  done
  mkdir -p "$RECORDS/s1-rounds"
  cp "$WORK/s1/"s1a_*.json "$RECORDS/s1-rounds/"
  stop_arm prod-d0
}

# ------------------------------------------------------------------ arm-w11a
arm-w11a() {
  stop_prod
  install_file "$WORK/stage/w11a/casper-deployed.w11a-det.loom" "$PKG/program/llm.loom" "$PIN_W11A"
  start_arm w11a /home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json "$D0_MODEL_ID"
  local r
  for r in 1 2 3; do
    restart_unit
    timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
      --model "$D0_MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-s1b-$r.log" 2>&1 \
      || die "registration failed (S1-B $r)"
    timeout 300 python3 "$WORK/stage/w6a_workload.py" "s1b_$r" --model "$D0_MODEL_ID" \
      --prompts "$WORK/stage/s1-prompts.json" \
      --expect-sha "$(sha_of "$WORK/stage/s1-prompts.json")" \
      --temperature 0.0 --seed 7 --nsess 4 --max-new 64 --pmin 1 --pmax 1024 \
      --out "$WORK/s1/s1b_$r.json" > "$LOG/s1b-$r.log" 2>&1 \
      || { tail -3 "$LOG/s1b-$r.log"; die "S1-B round $r failed"; }
  done
  cp "$WORK/s1/"s1b_*.json "$RECORDS/s1-rounds/"
  stop_arm w11a
}

# ------------------------------------------------------------------ restore
restore() {
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    install_file "$WORK/backup/$(echo $f | tr / _)" "$PKG/$f" "$(sha_of "$WORK/backup/$(echo $f | tr / _)")"
  done
  verify_pkg_pins
  # drop-in dir must be back to the two production files
  sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
  diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "drop-in dir not restored"
  log "10-variant.conf sha $(sha_of "$DDIR/10-variant.conf" 2>/dev/null || echo UNREADABLE)"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "production start failed"
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$PROD_MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-restore.log" 2>&1 \
    || { tail -5 "$LOG/poll-restore.log"; die "production registration failed after restore"; }
  # real completion check (W13-A restore pattern)
  curl -s --max-time 60 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H "Content-Type: application/json" \
    -d '{"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"Say"}],"max_tokens":8,"temperature":0}' \
    > "$RECORDS/restore-completion.json" 2>&1
  python3 - "$RECORDS/restore-completion.json" <<'EOF' || die "restore completion check failed"
import json, sys
d = json.load(open(sys.argv[1]))
c = d["choices"][0]
assert c["finish_reason"] in ("length", "stop"), c["finish_reason"]
assert d["usage"]["completion_tokens"] == 8, d["usage"]
print("restore completion ok:", d["usage"]["completion_tokens"], "tokens; head:",
      repr((c["message"].get("content") or c["message"].get("reasoning") or "")[:40]))
EOF
  log "RESTORE VERIFIED: pins, drop-ins, registration, completion"
}

# ------------------------------------------------------------------ main
for p in $PHASES; do
  case "$STOP_AFTER" in
    all) do_phase "$p" ;;
    "$p") do_phase "$p"; break ;;
    *) ;;
  esac
done
log "WINDOW COMPLETE (stop_after=$STOP_AFTER)"