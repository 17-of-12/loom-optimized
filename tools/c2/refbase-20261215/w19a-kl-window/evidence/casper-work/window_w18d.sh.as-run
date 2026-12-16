#!/usr/bin/env bash
# window_w18d.sh — W18-D card window driver (RUNS ON CASPER). Two-arm KL capture, L2 rung.
#
# Pre-registered in ../PLAN.md (frozen before any card mutation). Phases, in order:
#   preflight  pins, stale-listener check, backups of the production package, staging verification
#   arm-a      install capture package A (113c95b7 + kl patch), serve, probe, capture A1
#   arm-b      install capture package B (534f6e73 + kl patch), serve, probe, capture B1, B2 (cold)
#   restore    restore every production file + drop-in dir, restart, verify production
#
# Hard rules (loom-optimized/AGENTS.md §4 + lean-kernel/AGENTS.md):
# - one loom-serve per device (production stopped before any arm); GPU 0 / loom-serve-qwen35 /
#   casper-gpu-api never touched; device pinned to GPU-df296ae94fa9916a in every drop-in.
# - fail closed on every pin (named error, stop). timeout on every poll and capture.
# - file swaps use the W10-A/W15-A pattern: cp to .new -> sha verify -> atomic mv (the package
#   files are hardlinked; a truncating cp would clobber every sibling inode).
# - systemctl + drop-in writes need root: sudo -n (passwordless sudo verified before the window).
set -u
PHASES="preflight arm-a arm-b restore"
STOP_AFTER=all
[ "${1:-}" = "--stop-after" ] && { STOP_AFTER=${2:?}; shift 2; }

TS=${TS:-$(date -u +%Y%m%dT%H%M%SZ)}
WORK=/home/austinsr/w18d-$TS
PKG=/opt/loom/Inkling-2-Mini-fp8kv
UNIT=loom-serve-gfx12
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE="amdgpu://GPU-df296ae94fa9916a"
PORT=8402
MODEL_ID=w18d-kl-seq
PROD_MODEL_ID=inkling-4x192k-agent
LOG=$WORK/log
RECORDS=$WORK/records
mkdir -p "$LOG" "$RECORDS" "$WORK/backup" "$WORK/kl" "$WORK/dd"

log() { echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG/driver.log"; }
die() { echo "FAIL-CLOSED: $*" | tee -a "$LOG/driver.log"; exit 1; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }

# ---- pins (PLAN.md §2; every value re-verified at preflight, not typed from memory) ----
# production package (candidate B as deployed)
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
# capture package A (113c95b7 + kl patch d2edf75) — shas from evidence/build-arms-20261217.log
PIN_A_LLM=8a0dc174f5a2ef3c430755d4084e238b80f6d1887bbcfa13ed151436b08949ef
# capture package B (534f6e73 + kl patch d2edf75)
PIN_B_LLM=9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159
# support files of BOTH capture packages (identical; = W15-A served support files)
PIN_KL_SUPPORT="program/storage.loom:5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
program/prepare.loom:aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946
program/control.loom:3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9
program/service.loom:b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7
model.json:ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5"
PIN_DECK=5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871
PIN_IDS=b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52
PIN_PROBE=6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4
PIN_CAPTURE=b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552
PIN_POLL=06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725

verify_prod_pins() {
  local f g
  for f in "program/llm.loom:$PIN_LLM" "program/prepare.loom:$PIN_PREPARE" \
           "program/control.loom:$PIN_CONTROL" "program/service.loom:$PIN_SERVICE" \
           "program/storage.loom:$PIN_STORAGE" "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "production pin mismatch $PKG/${f%%:*}: $g != ${f##*:}"
  done
}

install_file() { # <src> <dst> <expected-sha>
  local src=$1 dst=$2 want=$3 g
  cp "$src" "$dst.w18d-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w18d-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w18d-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w18d-new" "$dst" || die "mv failed $dst"
  g=$(sha_of "$dst")
  [ "$g" = "$want" ] || die "post-mv sha mismatch $dst: $g != $want"
}

install_arm() { # <pkg-dir-under-stage> <llm-pin>
  local stage=$1 llmpin=$2 f g
  for f in program/llm.loom program/prepare.loom program/control.loom program/service.loom \
           program/storage.loom model.json; do
    g=$(sha_of "$WORK/stage/$stage/$f")
    case "$f" in
      program/llm.loom) [ "$g" = "$llmpin" ] || die "staged $stage llm.loom sha $g != $llmpin" ;;
      *) echo "$PIN_KL_SUPPORT" | grep -q "^$f:" || die "no pin row for $f"
         [ "$g" = "$(echo "$PIN_KL_SUPPORT" | grep "^$f:" | cut -d: -f2)" ] \
           || die "staged $stage $f sha $g off the shared support pin" ;;
    esac
    install_file "$WORK/stage/$stage/$f" "$PKG/$f" "$g"
  done
}

stop_prod() {
  log "stopping $UNIT"
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sleep 2
  systemctl is-active "$UNIT" | grep -q inactive || die "unit still active after stop"
  if ss -ltn 2>/dev/null | grep -qE ":(8402|8405)\b"; then
    ss -ltnp 2>/dev/null | grep -E ":(8402|8405)\b" | tee -a "$LOG/driver.log"
    die "stale listener on 8402/8405 after stop — serialize first"
  fi
}

start_arm() {
  cat > "$WORK/dd/30-w18d-kl.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT --model=$WORK/decks/deploy-w18d-kl.json
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$WORK/dd/30-w18d-kl.conf" "$DDIR/30-w18d-kl.conf" || die "drop-in install failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  log "starting kl arm (deck $MODEL_ID)"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "start failed"
  poll_ready 840
}

poll_ready() { # <timeout_s> <model-id>
  local tmo=${1:-840} mid=${2:-$MODEL_ID}
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$mid" --timeout "$tmo" --interval 3 > "$LOG/poll-$mid-$TS.log" 2>&1 \
    || { tail -5 "$LOG/poll-$mid-$TS.log" | tee -a "$LOG/driver.log"; die "registration failed ($mid)"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$mid" \
    || die "model id not served ($mid)"
}

stop_arm() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sudo -n rm -f "$DDIR/30-w18d-kl.conf" || die "drop-in removal failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
}

restart_unit() { sudo -n systemctl restart "$UNIT" || die "restart failed"; }

capture_one() { # <label>
  local label=$1
  timeout 600 python3 "$WORK/stage/kl_capture.py" "http://127.0.0.1:$PORT" "$MODEL_ID" \
    "$WORK/stage/l2-ids-103.json" "$WORK/kl/$label" 102 \
    > "$LOG/kl-$label.log" 2>&1 || { tail -5 "$LOG/kl-$label.log" | tee -a "$LOG/driver.log"; die "capture $label failed"; }
  sha256sum "$WORK/kl/$label.bin" "$WORK/kl/$label.meta.json" >> "$RECORDS/kl-rep-shas.txt"
  cp "$WORK/kl/$label.meta.json" "$RECORDS/" 2>/dev/null || true
  log "capture $label done"
}

probe_arm() {
  timeout 120 python3 "$WORK/stage/kl_probe.py" "http://127.0.0.1:$PORT" "$MODEL_ID" \
    > "$LOG/kl-probe-$1.log" 2>&1 || { tail -5 "$LOG/kl-probe-$1.log" | tee -a "$LOG/driver.log"; die "probe $1 failed"; }
  log "probe $1 ok: $(tail -1 "$LOG/kl-probe-$1.log")"
}

phase() { [ "$STOP_AFTER" = all ] || [ "$STOP_AFTER" = "$1" ] || return 1; }
do_phase() { local p=$1; if phase "$p" || [ "$STOP_AFTER" = all ]; then log "PHASE $p START"; "$p"; log "PHASE $p DONE"; fi; }

# ------------------------------------------------------------------ preflight
preflight() {
  log "host $(hostname) user $(whoami)"
  systemctl is-active "$UNIT" | grep -q active || die "production not active at preflight"
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$PROD_MODEL_ID" \
    || die "production model not served at preflight"
  sudo -n systemctl is-active "$UNIT" > /dev/null || die "sudo -n systemctl unavailable"
  verify_prod_pins
  sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
  grep -q '^10-variant.conf$' "$LOG/ddir-before.txt" || die "10-variant.conf missing from drop-in dir"
  # backups of every file any arm swaps
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    cp -p "$PKG/$f" "$WORK/backup/$(echo $f | tr / _)" || die "backup failed $f"
    g=$(sha_of "$WORK/backup/$(echo $f | tr / _)")
    [ "$g" = "$(sha_of "$PKG/$f")" ] || die "backup readback mismatch $f"
  done
  # staged inputs (shas recorded at staging time on venus)
  [ -f "$WORK/stage/PINS" ] || die "stage PINS missing"
  ( cd "$WORK/stage" && sha256sum -c PINS --quiet ) || die "staged input pin failure"
  g=$(sha_of "$WORK/decks/deploy-w18d-kl.json"); [ "$g" = "$PIN_DECK" ] || die "deck pin $g"
  g=$(sha_of "$WORK/stage/l2-ids-103.json");     [ "$g" = "$PIN_IDS" ]   || die "ids pin $g"
  g=$(sha_of "$WORK/stage/kl_probe.py");         [ "$g" = "$PIN_PROBE" ] || die "probe pin $g"
  g=$(sha_of "$WORK/stage/kl_capture.py");       [ "$g" = "$PIN_CAPTURE" ] || die "capture pin $g"
  g=$(sha_of "$WORK/stage/registration_poll.py"); [ "$g" = "$PIN_POLL" ] || die "poll pin $g"
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "python3 too old"
  log "preflight ok; backups + stage verified"
  python3 - "$RECORDS/preflight.json" <<EOF
import json, sys, hashlib, os
def sha(p): return hashlib.sha256(open(p,'rb').read()).hexdigest()
out = {"work": "$WORK", "unit_active": True, "pkg_pins_ok": True,
       "ddir_before": open("$LOG/ddir-before.txt").read().split(),
       "backups": {f: sha("$WORK/backup/"+f) for f in os.listdir("$WORK/backup")},
       "stage_pins": open("$WORK/stage/PINS").read().split()}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
}

# ------------------------------------------------------------------ arm-a (reference 113c95b7)
arm-a() {
  stop_prod
  install_arm pkg-a "$PIN_A_LLM"
  start_arm
  probe_arm A
  capture_one A1
  stop_arm
}

# ------------------------------------------------------------------ arm-b (candidate 534f6e73)
arm-b() {
  stop_prod
  install_arm pkg-b "$PIN_B_LLM"
  start_arm
  probe_arm B
  capture_one B1
  restart_unit
  poll_ready 840
  capture_one B2
  stop_arm
}

# ------------------------------------------------------------------ restore
restore() {
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    install_file "$WORK/backup/$(echo $f | tr / _)" "$PKG/$f" "$(sha_of "$WORK/backup/$(echo $f | tr / _)")"
  done
  verify_prod_pins
  sudo -n ls "$DDIR" > "$LOG/ddir-after.txt"
  diff "$LOG/ddir-before.txt" "$LOG/ddir-after.txt" || die "drop-in dir not restored"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "production start failed"
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$PROD_MODEL_ID" --timeout 840 --interval 3 > "$LOG/poll-restore.log" 2>&1 \
    || { tail -5 "$LOG/poll-restore.log" | tee -a "$LOG/driver.log"; die "production registration failed after restore"; }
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
print("restore completion ok:", d["usage"]["completion_tokens"], "tokens")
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
