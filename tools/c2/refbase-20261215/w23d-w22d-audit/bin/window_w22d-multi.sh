#!/usr/bin/env bash
# window_w22d-multi.sh — W22-D window M driver (RUNS ON CASPER). Multi-position twin KL.
#
# Adapted from the W20-D driver (w20d-twin-kl-window/bin/window_w20d-twin.sh, sha 93bef40e)
# for the W22-D pre-registered window M (../PLAN.md §3). Adds:
#   - a third arm D (reader-only twin: 534f6e73 with ONLY the g_ink_attn_split_span_l1
#     def swapped to the twin's f16 form; sconvt stays fp8) — the M1/M2 span_l1-inertness
#     test (PLAN §5.2);
#   - corpus-scale capture (184,000 ids, chunk 512, 360 rows) on the new corpus deck
#     (dbddd637, w22d-kl-corpus, rows 1 / context 200704 / prefill 1024) alongside the
#     W20-D depth-102 deck (5a2d7b11, w18d-kl-seq) reproduction captures;
#   - corpus-scale C1/C2 floor (cold restart between the two corpus captures).
#
# Arms (all d2edf75 instrument; capture kernel hsaco 21fb8573... verified on venus for
# every arm; shared December support files aa8d5185/3d9ac16a/b1c75c8e/ea19784b in all):
#   arm-b = W18-D pkg-kl-B   (534f6e73 + kl patch; llm 9e5c760f; storage 5ca4b9c6 fp8)
#   arm-c = W18-C pkg-kl-C   (f16 twin a9a9bd03 + kl patch; llm 75ed0d64; storage 798d36ca f16)
#   arm-d = W22-D pkg-armD   (534f6e73 + twin span_l1 def; llm c5639f24; storage 5ca4b9c6 fp8)
#
# Captures per arm (label: deck / ids / chunk):
#   B1        deck-102 / l2-ids-103 / 102   (reproduction: row sha vs EXPECT_B1_ROW)
#   B-corpus  deck-corpus / corpus-ids-184k / 512
#   C1        deck-102 / l2-ids-103 / 102   (reproduction: row sha vs EXPECT_C1_ROW)
#   C2        deck-102 / l2-ids-103 / 102   (cold restart; floor@102)
#   C1-corpus deck-corpus / corpus-ids-184k / 512
#   C2-corpus deck-corpus / corpus-ids-184k / 512   (cold restart; floor@corpus)
#   D1        deck-102 / l2-ids-103 / 102
#   D2        deck-102 / l2-ids-103 / 102   (cold restart; M1/M2 floor)
#
# Hard rules (loom-optimized/AGENTS.md §4 + lean-kernel/AGENTS.md §1): identical to the
# W20-D driver — one loom-serve per device; production stopped before any arm; GPU 0 /
# loom-serve-qwen35 / casper-gpu-api never touched; fail closed on every pin; timeout on
# every poll and capture; .new + sha verify + atomic mv for every swap.
set -u
PHASES="preflight arm-b arm-c arm-d restore"
STOP_AFTER=all
if [ "${1:-}" = "--stop-after" ]; then STOP_AFTER=${2:?}; shift 2; fi
STAGE_CHECK=0
if [ "${1:-}" = "--stage-check" ]; then STAGE_CHECK=1; shift; fi

TS=${TS:-$(date -u +%Y%m%dT%H%M%SZ)}
WORK=${WORK:-/home/austinsr/w22d-m-$TS}
PKG=/opt/loom/Inkling-2-Mini-fp8kv
UNIT=loom-serve-gfx12
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE="amdgpu://GPU-df296ae94fa9916a"
PORT=8402
PROD_MODEL_ID=inkling-4x192k-agent
LOG=$WORK/log
RECORDS=$WORK/records
mkdir -p "$LOG" "$RECORDS" "$WORK/backup" "$WORK/kl" "$WORK/dd"

# decks: depth-102 (W20-D's, unchanged sha) and corpus (new, W22-D)
DECK_102=$WORK/decks/deploy-w20d-kl.json
DECK_CORPUS=$WORK/decks/deploy-w22d-kl-corpus.json
MODEL_102=w18d-kl-seq
MODEL_CORPUS=w22d-kl-corpus
IDS_102=$WORK/stage/l2-ids-103.json
IDS_CORPUS=$WORK/stage/corpus-ids-184k.json

log() { echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG/driver.log"; }
die() { echo "FAIL-CLOSED: $*" | tee -a "$LOG/driver.log"; exit 1; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }

# ---- pins (W22-D PLAN §2; byte-audited on venus by bin/w22d-audit-pins.py BEFORE
#      staging, re-verified at preflight — W19-A lesson: never transcribe a sha from
#      rendered text).
# production package (live; the restore target) — W20-D pins, unchanged
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
# arm packages: llm + storage per arm (the four support files are shared — below)
PIN_B_LLM=9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159
PIN_B_STORAGE=5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
PIN_C_LLM=75ed0d64f74d75786434b7c7c0b06960fa70669d396f7f297dffa27dd8c1b357
PIN_C_STORAGE=798d36cab5ed1b23e1224d6575bb4df2ee1e438815031f648b4109a3543da0f3
PIN_D_LLM=c5639f248050fe9d6ab71c607494682f9103b06ae153cc2c78a0eb9ce4566a7b
PIN_D_STORAGE=5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
PIN_KL_SUPPORT="program/prepare.loom:aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946
program/control.loom:3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9
program/service.loom:b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7
model.json:ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5"
PIN_DECK_102=5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871
PIN_DECK_CORPUS=dbddd6379f9ed1177d033ec63ff09ea067fda36b48b98a70a396e3750056962b
PIN_IDS_102=b43011dc4a8f1f28da340b65e2fdbefcd8cc9de3eb5f0329565abc925aaf3d52
PIN_IDS_CORPUS=21aa0ec738689e1ce2d302b8c9995a6fb7c739b53df189b5f443cfdaa8cc9d08
PIN_PROBE=6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4
PIN_CAPTURE=b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552
PIN_POLL=06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725
# cross-window expectations, NOT gates (W20-D pattern: record and diagnose at scoring)
EXPECT_B1_ROW=588ca82f5cd7a9e5a47bd71b07fe570f0d16b0301d72b6ad23e6f9fdb2eaa858
EXPECT_C1_ROW=7f81b1b96680495e9220789634d99bfdafc0b1f3ea211f0ae6393d3911ab223f
# (both read back from the W20-D records: work/casper-records/kl-rep-shas.txt and
#  work/C1.meta.json — position [102], single row — 2026-12-17, venus)

CAPTURE_TMO_102=600
CAPTURE_TMO_CORPUS=1800
MIN_FREE_KB=4194304   # 4 GiB: corpus captures are ~288 MB each; 6 of them + stage + margin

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
  cp "$src" "$dst.w22d-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w22d-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w22d-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w22d-new" "$dst" || die "mv failed $dst"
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

verify_stage() {
  local f g stage v want
  [ -f "$WORK/stage/PINS" ] || die "stage PINS missing"
  ( cd "$WORK/stage" && sha256sum -c PINS --quiet ) || die "staged input pin failure"
  for f in "pkg-b/program/llm.loom:$PIN_B_LLM" "pkg-b/program/storage.loom:$PIN_B_STORAGE" \
           "pkg-c/program/llm.loom:$PIN_C_LLM" "pkg-c/program/storage.loom:$PIN_C_STORAGE" \
           "pkg-d/program/llm.loom:$PIN_D_LLM" "pkg-d/program/storage.loom:$PIN_D_STORAGE"; do
    g=$(sha_of "$WORK/stage/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "stage pin mismatch ${f%%:*}: $g != ${f##*:}"
  done
  while IFS=: read -r f want; do
    for stage in pkg-b pkg-c pkg-d; do
      g=$(sha_of "$WORK/stage/$stage/$f")
      [ "$g" = "$want" ] || die "stage pin mismatch $stage/$f: $g != $want"
    done
  done <<< "$PIN_KL_SUPPORT"
  g=$(sha_of "$DECK_102");    [ "$g" = "$PIN_DECK_102" ]    || die "deck-102 pin $g != $PIN_DECK_102"
  g=$(sha_of "$DECK_CORPUS"); [ "$g" = "$PIN_DECK_CORPUS" ] || die "deck-corpus pin $g != $PIN_DECK_CORPUS"
  g=$(sha_of "$IDS_102");     [ "$g" = "$PIN_IDS_102" ]     || die "ids-102 pin $g != $PIN_IDS_102"
  g=$(sha_of "$IDS_CORPUS");  [ "$g" = "$PIN_IDS_CORPUS" ]  || die "ids-corpus pin $g != $PIN_IDS_CORPUS"
  g=$(sha_of "$WORK/stage/kl_probe.py");          [ "$g" = "$PIN_PROBE" ]   || die "probe pin $g != $PIN_PROBE"
  g=$(sha_of "$WORK/stage/kl_capture.py");        [ "$g" = "$PIN_CAPTURE" ] || die "capture pin $g != $PIN_CAPTURE"
  g=$(sha_of "$WORK/stage/registration_poll.py"); [ "$g" = "$PIN_POLL" ]    || die "poll pin $g != $PIN_POLL"
  # pairwise integrity: the interventions MUST exist between the staged packages
  cmp -s "$WORK/stage/pkg-b/program/llm.loom" "$WORK/stage/pkg-c/program/llm.loom" \
    && die "staged llm.loom identical between pkg-b and pkg-c — twin intervention missing"
  cmp -s "$WORK/stage/pkg-b/program/llm.loom" "$WORK/stage/pkg-d/program/llm.loom" \
    && die "staged llm.loom identical between pkg-b and pkg-d — span_l1 swap missing"
  cmp -s "$WORK/stage/pkg-b/program/storage.loom" "$WORK/stage/pkg-d/program/storage.loom" \
    || die "staged storage.loom differs between pkg-b and pkg-d — both must be fp8 5ca4b9c6"
  cmp -s "$WORK/stage/pkg-b/program/storage.loom" "$WORK/stage/pkg-c/program/storage.loom" \
    && die "staged storage.loom identical between pkg-b and pkg-c — twin intervention missing"
  while IFS=: read -r f _; do
    for pair in "pkg-b pkg-c" "pkg-b pkg-d"; do
      set -- $pair
      cmp -s "$WORK/stage/$1/$f" "$WORK/stage/$2/$f" \
        || die "shared support file $f differs between $1 and $2"
    done
  done <<< "$PIN_KL_SUPPORT"
  # hex-format audit of every pin literal
  for v in "$PIN_LLM" "$PIN_PREPARE" "$PIN_CONTROL" "$PIN_SERVICE" "$PIN_STORAGE" \
           "$PIN_MODELJSON" "$PIN_B_LLM" "$PIN_B_STORAGE" "$PIN_C_LLM" "$PIN_C_STORAGE" \
           "$PIN_D_LLM" "$PIN_D_STORAGE" "$PIN_DECK_102" "$PIN_DECK_CORPUS" \
           "$PIN_IDS_102" "$PIN_IDS_CORPUS" "$PIN_PROBE" "$PIN_CAPTURE" "$PIN_POLL" \
           "$EXPECT_B1_ROW" "$EXPECT_C1_ROW"; do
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

start_arm() { # <logtag> <deck-path> <model-id>
  local tag=$1 deck=$2 mid=$3
  cat > "$WORK/dd/30-w22d-kl.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT --model=$deck
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$WORK/dd/30-w22d-kl.conf" "$DDIR/30-w22d-kl.conf" || die "drop-in install failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  log "starting arm $tag (deck $mid: $deck)"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "start failed"
  poll_ready 840 "$mid" "start-$tag"
}

poll_ready() { # <timeout_s> <model-id> <logtag>
  local tmo=${1:-840} mid=${2:-$MODEL_102} tag=${3:-$TS}
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$mid" --timeout "$tmo" --interval 3 > "$LOG/poll-$tag-$TS.log" 2>&1 \
    || { tail -5 "$LOG/poll-$tag-$TS.log" | tee -a "$LOG/driver.log"; die "registration failed ($mid)"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$mid" \
    || die "model id not served ($mid)"
}

stop_arm() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sudo -n rm -f "$DDIR/30-w22d-kl.conf" || die "drop-in removal failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
}

restart_unit() { sudo -n systemctl restart "$UNIT" || die "restart failed"; }

capture_one() { # <label> <model-id> <ids-json> <chunk> <capture-timeout> [expect-row-sha]
  local label=$1 mid=$2 ids=$3 chunk=$4 tmo=$5 expect=${6:-}
  timeout "$tmo" python3 "$WORK/stage/kl_capture.py" "http://127.0.0.1:$PORT" "$mid" \
    "$ids" "$WORK/kl/$label" "$chunk" \
    > "$LOG/kl-$label.log" 2>&1 \
    || { tail -5 "$LOG/kl-$label.log" | tee -a "$LOG/driver.log"; die "capture $label failed"; }
  sha256sum "$WORK/kl/$label.bin" "$WORK/kl/$label.meta.json" >> "$RECORDS/kl-rep-shas.txt"
  cp "$WORK/kl/$label.meta.json" "$RECORDS/kl-$label.meta.json" 2>/dev/null || true
  if [ -n "$expect" ] && [ "$chunk" = 102 ]; then
    # depth-102 captures have exactly one row (position 102); corpus captures are
    # row-sha-map compared at scoring, not here.
    local row
    row=$(python3 -c "import json;m=json.load(open('$WORK/kl/$label.meta.json'));print(next(iter(m['row_sha256'].values())))")
    if [ "$row" = "$expect" ]; then log "capture $label row matches the cross-window expectation"
    else log "WARN: capture $label row $row != expectation $expect — environment moved; diagnose at scoring, not a gate"; fi
  fi
  log "capture $label done"
}

probe_arm() {
  timeout 120 python3 "$WORK/stage/kl_probe.py" "http://127.0.0.1:$PORT" "$MODEL_ID_CUR" \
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
  local free_kb
  # W23-D as-run fix (defect D1). W22-D shipped `df -PK`; neither host's df accepts -K
  # (casper and venus both run GNU coreutils: "df: invalid option -- 'K'"), so the probe
  # produced an empty string and `[ "" -ge 4194304 ]` died with a bogus "insufficient
  # disk" before any capture could run (W22-D never exercised it: the lane had no card and
  # --stage-check skips preflight; W20-D's driver had no disk probe at all). `df -k` is
  # accepted on both hosts. A non-numeric probe now fails with a named error.
  free_kb=$(df -k "$WORK" 2>/dev/null | awk 'NR==2 {print $4}')
  case "$free_kb" in ''|*[!0-9]*) die "disk probe failed: df -k $WORK -> '$free_kb'" ;; esac
  [ "$free_kb" -ge "$MIN_FREE_KB" ] || die "insufficient disk: $free_kb KB free < $MIN_FREE_KB"
  log "disk ok: $free_kb KB free"
  sudo -n ls "$DDIR" > "$LOG/ddir-before.txt"
  grep -q '^10-variant.conf$' "$LOG/ddir-before.txt" || die "10-variant.conf missing from drop-in dir"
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
       "disk_free_kb": $free_kb,
       "ddir_before": open("$LOG/ddir-before.txt").read().split(),
       "backups": {f: sha("$WORK/backup/"+f) for f in os.listdir("$WORK/backup")},
       "stage_pins": open("$WORK/stage/PINS").read().split()}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
}

# ------------------------------------------------------------------ arm-b (534f6e73 + kl patch; B1@102 + B-corpus)
arm-b() {
  MODEL_ID_CUR=$MODEL_102
  stop_prod
  install_arm pkg-b "$PIN_B_LLM" "$PIN_B_STORAGE"
  start_arm b "$DECK_102" "$MODEL_102"
  probe_arm B
  capture_one B1 "$MODEL_102" "$IDS_102" 102 "$CAPTURE_TMO_102" "$EXPECT_B1_ROW"
  stop_arm
  start_arm b-corpus "$DECK_CORPUS" "$MODEL_CORPUS"
  capture_one B-corpus "$MODEL_CORPUS" "$IDS_CORPUS" 512 "$CAPTURE_TMO_CORPUS"
  stop_arm
}

# ------------------------------------------------------------------ arm-c (f16 twin; C1/C2@102 floor + C1/C2-corpus floor)
arm-c() {
  MODEL_ID_CUR=$MODEL_102
  stop_prod
  install_arm pkg-c "$PIN_C_LLM" "$PIN_C_STORAGE"
  start_arm c "$DECK_102" "$MODEL_102"
  probe_arm C
  capture_one C1 "$MODEL_102" "$IDS_102" 102 "$CAPTURE_TMO_102" "$EXPECT_C1_ROW"
  restart_unit
  poll_ready 840 "$MODEL_102" "c2-restart"
  capture_one C2 "$MODEL_102" "$IDS_102" 102 "$CAPTURE_TMO_102"
  stop_arm
  start_arm c-corpus "$DECK_CORPUS" "$MODEL_CORPUS"
  capture_one C1-corpus "$MODEL_CORPUS" "$IDS_CORPUS" 512 "$CAPTURE_TMO_CORPUS"
  restart_unit
  poll_ready 840 "$MODEL_CORPUS" "c2-corpus-restart"
  capture_one C2-corpus "$MODEL_CORPUS" "$IDS_CORPUS" 512 "$CAPTURE_TMO_CORPUS"
  stop_arm
}

# ------------------------------------------------------------------ arm-d (reader-only twin; D1/D2@102 M1/M2 test)
arm-d() {
  MODEL_ID_CUR=$MODEL_102
  stop_prod
  install_arm pkg-d "$PIN_D_LLM" "$PIN_D_STORAGE"
  start_arm d "$DECK_102" "$MODEL_102"
  probe_arm D
  capture_one D1 "$MODEL_102" "$IDS_102" 102 "$CAPTURE_TMO_102"
  restart_unit
  poll_ready 840 "$MODEL_102" "d2-restart"
  capture_one D2 "$MODEL_102" "$IDS_102" 102 "$CAPTURE_TMO_102"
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
log "WINDOW M COMPLETE (stop_after=$STOP_AFTER)"