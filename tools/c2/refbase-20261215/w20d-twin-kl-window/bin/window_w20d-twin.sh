#!/usr/bin/env bash
# window_w20d-twin.sh — W20-D card window driver (RUNS ON CASPER). fp8-twin KL window.
#
# Adapted from the W19-A as-run driver (w19a-kl-window/evidence/casper-work/
# window_w18d.sh.as-run, sha 3f284b65...) for the W18-C pre-registered twin window
# (../w18c-fp8-twin/PLAN.md, frozen 2026-12-17; verdict rule PLAN §4 — a POSITIVE KL is
# the expected signal, KL=0 + identical rows is SUSPICIOUS):
#   arm B = deployed fp8 program 534f6e73 + kl patch (W18-D pkg-kl-B, llm 9e5c760f,
#           storage 5ca4b9c6 fp8 geometry)
#   arm C = built f16 twin a9a9bd03 + kl patch (W18-C pkg-kl-C, llm 75ed0d64,
#           storage 798d36ca f16 geometry)
#   C1 floor: arm C captured twice, second after a cold restart (C1, C2) — the two rows
#   must be byte-identical or the instrument is void (w18c PLAN §3/§4.1).
#
# Phases, in order:
#   preflight  pins, stale-listener check, backups of the production package, staging verify
#   arm-b      install capture package B (fp8), serve, probe, capture B1
#   arm-c      install capture package C (f16 twin), serve, probe, capture C1, cold restart, C2
#   restore    restore every production file + drop-in dir, restart, verify production
#
# Venus-only dry check (no systemctl/sudo/curl; runs the same pin verification):
#   WORK=/path/to/mirror TS=drycheck bash window_w20d-twin.sh --stage-check
#
# Hard rules (loom-optimized/AGENTS.md §4 + lean-kernel/AGENTS.md §1):
# - one loom-serve per device (production stopped before any arm); GPU 0 / loom-serve-qwen35 /
#   casper-gpu-api never touched; device pinned to GPU-df296ae94fa9916a in every drop-in.
# - this window is the paired-measurement form: stop, serve scratch, measure, restore, verify.
# - fail closed on every pin (named error, stop). timeout on every poll and capture.
# - file swaps use the W10-A/W15-A pattern: cp to .new -> sha verify -> atomic mv (the package
#   files are hardlinked; a truncating cp would clobber every sibling inode).
# - systemctl + drop-in writes need root: sudo -n (passwordless sudo verified before the window).
set -u
PHASES="preflight arm-b arm-c restore"
STOP_AFTER=all
if [ "${1:-}" = "--stop-after" ]; then STOP_AFTER=${2:?}; shift 2; fi
STAGE_CHECK=0
if [ "${1:-}" = "--stage-check" ]; then STAGE_CHECK=1; shift; fi

TS=${TS:-$(date -u +%Y%m%dT%H%M%SZ)}
WORK=${WORK:-/home/austinsr/w20d-$TS}
PKG=/opt/loom/Inkling-2-Mini-fp8kv
UNIT=loom-serve-gfx12
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE="amdgpu://GPU-df296ae94fa9916a"
PORT=8402
MODEL_ID=w18d-kl-seq          # deck name inside 5a2d7b11 — unchanged from W18-D/W19-A (no new deck sha)
PROD_MODEL_ID=inkling-4x192k-agent
LOG=$WORK/log
RECORDS=$WORK/records
mkdir -p "$LOG" "$RECORDS" "$WORK/backup" "$WORK/kl" "$WORK/dd"

log() { echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG/driver.log"; }
die() { echo "FAIL-CLOSED: $*" | tee -a "$LOG/driver.log"; exit 1; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }

# ---- pins (w18c-fp8-twin/PLAN.md §2 + this lane RUN-SHEET §0). Every literal is
#      byte-level audited on venus by bin/w20d-audit-pins.py BEFORE staging, and
#      re-verified at preflight against the staged files (W19-A lesson: rendered tool
#      output mangles sha digits — the one-char service-pin defect there failed closed
#      with production already down; never transcribe a sha from rendered text).
# production package (live; the restore target)
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
# arm B capture package (534f6e73 + kl patch d2edf75; tmp/w18d-20261217/pkg-kl-B)
PIN_B_LLM=9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159
PIN_B_STORAGE=5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
# arm C capture package (f16 twin a9a9bd03 + kl patch d2edf75; tmp/w18c-fp8-twin/build/pkg-kl-C)
PIN_C_LLM=75ed0d64f74d75786434b7c7c0b06960fa70669d396f7f297dffa27dd8c1b357
PIN_C_STORAGE=798d36cab5ed1b23e1224d6575bb4df2ee1e438815031f648b4109a3543da0f3
# the FOUR support files shared by BOTH capture packages (W18-D identity pins; verified
# byte-identical in pkg-b and pkg-c at preflight). storage.loom is deliberately NOT here:
# it differs between arms and that difference IS the intervention (w18c PLAN §1/§2).
PIN_KL_SUPPORT="program/prepare.loom:aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946
program/control.loom:3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9
program/service.loom:b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7
model.json:ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5"
PIN_DECK=5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871
PIN_IDS=b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52
PIN_PROBE=6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4
PIN_CAPTURE=b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552
PIN_POLL=06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725
# cross-window expectation, NOT a gate: W19-A measured row 588ca82f... three times for
# arm B's exact package on this host. A different fresh B1 row means the environment
# moved — record and diagnose at scoring; never block the window on it.
EXPECT_B1_ROW=588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858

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
  cp "$src" "$dst.w20d-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w20d-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w20d-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w20d-new" "$dst" || die "mv failed $dst"
  g=$(sha_of "$dst")
  [ "$g" = "$want" ] || die "post-mv sha mismatch $dst: $g != $want"
}

install_arm() { # <pkg-dir-under-stage> <llm-pin> <storage-pin>
  local stage=$1 llmpin=$2 storagepin=$3 f g
  for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom \
           program/service.loom model.json; do
    g=$(sha_of "$WORK/stage/$stage/$f")
    case "$f" in
      program/llm.loom) [ "$g" = "$llmpin" ] || die "staged $stage llm.loom sha $g != $llmpin" ;;
      program/storage.loom) [ "$g" = "$storagepin" ] || die "staged $stage storage.loom sha $g != $storagepin" ;;
      *) echo "$PIN_KL_SUPPORT" | grep -q "^$f:" || die "no pin row for $f"
         [ "$g" = "$(echo "$PIN_KL_SUPPORT" | grep "^$f:" | cut -d: -f2)" ] \
           || die "staged $stage $f sha $g off the shared support pin" ;;
    esac
    install_file "$WORK/stage/$stage/$f" "$PKG/$f" "$g"
  done
}

# verify_stage() — pin verification of the staged tree ONLY. No systemctl/sudo/curl,
# so the same code path runs on venus under --stage-check (W19-A missing-tooling fix:
# a smoke test of the pin comparisons without serving).
verify_stage() {
  local f g stage v want
  [ -f "$WORK/stage/PINS" ] || die "stage PINS missing"
  ( cd "$WORK/stage" && sha256sum -c PINS --quiet ) || die "staged input pin failure"
  # per-arm pins (llm + storage, the two files that differ between arms)
  for f in "pkg-b/program/llm.loom:$PIN_B_LLM" "pkg-b/program/storage.loom:$PIN_B_STORAGE" \
           "pkg-c/program/llm.loom:$PIN_C_LLM" "pkg-c/program/storage.loom:$PIN_C_STORAGE"; do
    g=$(sha_of "$WORK/stage/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "stage pin mismatch ${f%%:*}: $g != ${f##*:}"
  done
  # shared support pins, checked in BOTH packages
  while IFS=: read -r f want; do
    for stage in pkg-b pkg-c; do
      g=$(sha_of "$WORK/stage/$stage/$f")
      [ "$g" = "$want" ] || die "stage pin mismatch $stage/$f: $g != $want"
    done
  done <<< "$PIN_KL_SUPPORT"
  # scripts + deck
  g=$(sha_of "$WORK/decks/deploy-w20d-kl.json");  [ "$g" = "$PIN_DECK" ]    || die "deck pin $g != $PIN_DECK"
  g=$(sha_of "$WORK/stage/l2-ids-103.json");      [ "$g" = "$PIN_IDS" ]     || die "ids pin $g != $PIN_IDS"
  g=$(sha_of "$WORK/stage/kl_probe.py");          [ "$g" = "$PIN_PROBE" ]   || die "probe pin $g != $PIN_PROBE"
  g=$(sha_of "$WORK/stage/kl_capture.py");        [ "$g" = "$PIN_CAPTURE" ] || die "capture pin $g != $PIN_CAPTURE"
  g=$(sha_of "$WORK/stage/registration_poll.py"); [ "$g" = "$PIN_POLL" ]    || die "poll pin $g != $PIN_POLL"
  # pairwise integrity: the intervention MUST exist between the staged packages —
  # catches the staging mistake of copying one package into both arm dirs
  cmp -s "$WORK/stage/pkg-b/program/llm.loom" "$WORK/stage/pkg-c/program/llm.loom" \
    && die "staged llm.loom identical between pkg-b and pkg-c — twin intervention missing"
  cmp -s "$WORK/stage/pkg-b/program/storage.loom" "$WORK/stage/pkg-c/program/storage.loom" \
    && die "staged storage.loom identical between pkg-b and pkg-c — twin intervention missing"
  while IFS=: read -r f _; do
    cmp -s "$WORK/stage/pkg-b/$f" "$WORK/stage/pkg-c/$f" \
      || die "shared support file $f differs between pkg-b and pkg-c"
  done <<< "$PIN_KL_SUPPORT"
  # hex-format audit of every pin literal (64 lowercase hex — a mangled literal fails
  # here, on venus, before the window instead of on the card with production down)
  for v in "$PIN_LLM" "$PIN_PREPARE" "$PIN_CONTROL" "$PIN_SERVICE" "$PIN_STORAGE" \
           "$PIN_MODELJSON" "$PIN_B_LLM" "$PIN_B_STORAGE" "$PIN_C_LLM" "$PIN_C_STORAGE" \
           "$PIN_DECK" "$PIN_IDS" "$PIN_PROBE" "$PIN_CAPTURE" "$PIN_POLL" "$EXPECT_B1_ROW"; do
    echo "$v" | grep -qE '^[0-9a-f]{64}$' || die "pin literal not 64 hex chars: $v"
  done
  while IFS=: read -r _ want; do
    echo "$want" | grep -qE '^[0-9a-f]{64}$' || die "support pin literal not 64 hex: $want"
  done <<< "$PIN_KL_SUPPORT"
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

start_arm() { # <logtag>
  cat > "$WORK/dd/30-w20d-kl.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT --model=$WORK/decks/deploy-w20d-kl.json
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$WORK/dd/30-w20d-kl.conf" "$DDIR/30-w20d-kl.conf" || die "drop-in install failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  log "starting kl arm (deck $MODEL_ID)"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "start failed"
  poll_ready 840 "$MODEL_ID" "start-$1"
}

poll_ready() { # <timeout_s> <model-id> <logtag>
  local tmo=${1:-840} mid=${2:-$MODEL_ID} tag=${3:-$TS}
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$mid" --timeout "$tmo" --interval 3 > "$LOG/poll-$tag-$TS.log" 2>&1 \
    || { tail -5 "$LOG/poll-$tag-$TS.log" | tee -a "$LOG/driver.log"; die "registration failed ($mid)"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$mid" \
    || die "model id not served ($mid)"
}

stop_arm() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sudo -n rm -f "$DDIR/30-w20d-kl.conf" || die "drop-in removal failed"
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
  if [ "$label" = B1 ] && ! grep -q "$EXPECT_B1_ROW" "$WORK/kl/B1.meta.json"; then
    log "WARN: B1 row differs from the W19-A cross-window row ($EXPECT_B1_ROW) — environment moved; diagnose at scoring, not a gate"
  fi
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
  # backups of every file any arm swaps (twin window swaps storage.loom too — it is in the list)
  local f
  for f in program/llm.loom program/control.loom program/prepare.loom program/service.loom \
           program/storage.loom model.json; do
    cp -p "$PKG/$f" "$WORK/backup/$(echo $f | tr / _)" || die "backup failed $f"
    g=$(sha_of "$WORK/backup/$(echo $f | tr / _)")
    [ "$g" = "$(sha_of "$PKG/$f")" ] || die "backup readback mismatch $f"
  done
  verify_stage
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

# ------------------------------------------------------------------ arm-b (fp8, deployed program + kl patch)
arm-b() {
  stop_prod
  install_arm pkg-b "$PIN_B_LLM" "$PIN_B_STORAGE"
  start_arm b
  probe_arm B
  capture_one B1
  stop_arm
}

# ------------------------------------------------------------------ arm-c (f16 twin + kl patch; C1 + cold-restart C2)
arm-c() {
  stop_prod
  install_arm pkg-c "$PIN_C_LLM" "$PIN_C_STORAGE"
  start_arm c
  probe_arm C
  capture_one C1
  restart_unit
  poll_ready 840 "$MODEL_ID" "c2-restart"
  capture_one C2
  stop_arm
}

# ------------------------------------------------------------------ restore
# Twin-specific obligation (w18c PLAN §5): the window mutated production storage.loom
# too, so restore must reinstall production storage 5133094f... AND program 534f6e73...
# — verify_prod_pins below checks all six production pins, which covers both plus the
# four shared support files.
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
if [ "$STAGE_CHECK" = 1 ]; then
  log "STAGE-CHECK mode (no systemctl/sudo/curl; pin verification only)"
  verify_stage
  log "STAGE-CHECK OK: all staged pins + pairwise integrity verified"
  exit 0
fi
for p in $PHASES; do
  case "$STOP_AFTER" in
    all) do_phase "$p" ;;
    "$p") do_phase "$p"; break ;;
    *) ;;
  esac
done
log "WINDOW COMPLETE (stop_after=$STOP_AFTER)"
