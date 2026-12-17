#!/usr/bin/env bash
# window_w23b.sh — W23-B card window driver (RUNS ON CASPER). EXP-2 logit-hash ladder.
#
# Design pre-registered in ../w22b-logit-export/REPORT.md §4 (frozen design; verdict rules
# §4.5 are the scorer's, not this driver's). This driver stages, serves, captures and
# restores; it gates only on pins/protocol/refusals, never on a verdict quantity.
#
# Three arms, ONE installed package (pkg-kl-B: llm 9e5c760f + storage 5ca4b9c6 + the four
# shared support files; REPORT §1.5/§4.1) — a deck swap is a drop-in rewrite + restart:
#   arm A  deck 5a2d7b11 (w18d-kl-seq; rows4/8192/p512): per rep, two fresh single-session
#          captures — ids1-1025 (depth 1025) and ids1-1026 (depth 1026). On the p512 deck a
#          >prefill submission executes as multiple cohorts ("Longer prompts span multiple
#          submissions", model-documents.md:364; "Chunk boundaries follow actual execution
#          cohorts", http-profiles.md) → expected rows at 512/1024/1025 (s1) and
#          512/1024/1026 (s2) = the REPORT §4.1 six-row cell; rows at 512/1024 are the
#          intra-process control (identical prefixes, same serve process; rule §4.5.6).
#          NOTE: kl_capture.py CANNOT express this cell — its len(ids)-1 boundary (confirmed
#          by W20-D's as-run log: 103 ids -> max depth 102) drops the final id, so a 1025-id
#          file yields no row at 1025. The multi tool's single full-depth submission lets the
#          ENGINE chunk. Fallback if the engine refuses >prefill submissions instead of
#          chunking (named stop, rule 5): sequential kl_capture.py runs, recording the
#          boundary deviation (rows at 512/1024 from s1; 512/1024/1025 from s2; no 1026).
#   arm B  deck w22b-kl-rows4-p4096 (rows4/16384/p4096; capture_slots = min(4,4) = 4):
#          per rep, round 1 = four CONCURRENT fresh sessions (thread barrier) each
#          ids4-1024[k] (4 salted texts, one per session — W22-A's x4 geometry; the texts
#          differ at exactly token index 2, measured), then round 2 = the same four sessions
#          continued one token each (ids4-1025[k][1024]) behind the barrier. 8 rows/rep.
#   arm C  deck w22b-kl-rows1-p4096 (rows1/16384/p4096, max_sessions 1): per rep, four
#          FRESH single-session captures at depths 512/1024/1025/1026 (ids1-*), matching
#          W22-A's x1 fresh-round protocol (its EXP-1 arm; records/casper-scan/rows1/).
#
# Phases, in order:
#   preflight  prod pins + ddir state + backups + staged-pin verify (prod still UP)
#   install    stop prod, install pkg-kl-B (once; all arms share it)
#   arm-a      deck A drop-in, start, poll, probe, 4 reps (cold restart each), stop arm
#   arm-b      deck B drop-in, start, poll, probe, 4 reps (r1 + r2 each), stop arm
#   arm-c      deck C drop-in, start, poll, probe, 4 reps (4 captures each), stop arm
#   restore    reinstall all six prod files, drop-in dir back to prod state, start prod,
#              poll, completion, then the pinned w20d-restore-verify.sh (b8a4e2a2) by its
#              STAGED path (W22-A's rc=127 lesson: never rely on PATH for it)
#
# Venus-only dry check (no systemctl/sudo/curl; runs the same pin verification):
#   WORK=/path/to/mirror TS=drycheck bash window_w23b.sh --stage-check
#
# Hard rules (loom-optimized/AGENTS.md §4 + lean-kernel/AGENTS.md §1):
# - one loom-serve per device; GPU 0 / loom-serve-qwen35 / casper-gpu-api never touched;
#   device pinned to GPU-df296ae94fa9916a in every drop-in.
# - fail closed on every pin (named error, stop). timeout on every poll and capture.
# - file swaps use the hardlink-safe pattern: cp to .w23b-new -> sha verify -> atomic mv.
# - a capture returning zero rows is a stop (nothing to score; rule-5 spirit), not a pass.
# - epoch grouping (arm B) is RECORDED, never gated: arrival skew can split an epoch and a
#   split is a measurement (REPORT §4.4).
set -u
PHASES="preflight install arm-a arm-b arm-c restore"
STOP_AFTER=all
if [ "${1:-}" = "--stop-after" ]; then STOP_AFTER=${2:?}; shift 2; fi
STAGE_CHECK=0
if [ "${1:-}" = "--stage-check" ]; then STAGE_CHECK=1; shift; fi

# W24-C fix (defect D3): free-space gate, adopted from the W23-D fix for the W22-D `df -PK`
# blocker (w23d-w22d-audit D1: GNU coreutils rejects `df -PK`, the probe returned an empty
# string and the gate died with a bogus "insufficient disk"). W23-B's driver shipped no
# probe at all, so a window would stop production and only meet an out-of-root at
# install_file's sha compare, with the service down. `df -k` is accepted on both hosts and a
# non-numeric probe now names itself. Threshold = W22-D/W23-D's 4 GiB.
MIN_FREE_KB=${MIN_FREE_KB:-4194304}

TS=${TS:-$(date -u +%Y%m%dT%H%M%SZ)}
WORK=${WORK:-/home/austinsr/w23b-$TS}
PKG=/opt/loom/Inkling-2-Mini-fp8kv
UNIT=loom-serve-gfx12
DDIR=/etc/systemd/system/loom-serve-gfx12.service.d
DEVICE="amdgpu://GPU-df296ae94fa9916a"
PORT=8402
PROD_MODEL_ID=inkling-4x192k-agent
REPS=${REPS:-4}
LOG=$WORK/log
RECORDS=$WORK/records
mkdir -p "$LOG" "$RECORDS" "$WORK/backup" "$WORK/kl" "$WORK/dd"

log() { echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG/driver.log"; }
die() { echo "FAIL-CLOSED: $*" | tee -a "$LOG/driver.log"; exit 1; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -c1-64; }

# ---- pins. Every literal byte-level audited on venus by bin/w23b-stage-check.sh BEFORE
#      staging (source shas re-hashed there), and re-verified at preflight against the
#      staged files (W19-A lesson: never transcribe a sha from rendered text).
# production package (live; the restore target) — identical to W20-D §0
PIN_LLM=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
PIN_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
PIN_CONTROL=ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
PIN_SERVICE=a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b
PIN_STORAGE=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
PIN_MODELJSON=00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607
# capture package pkg-kl-B (534f6e73 + kl patch d2edf75; the ONE package all three arms run)
PIN_B_LLM=9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159
PIN_B_STORAGE=5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793
PIN_B_PREPARE=aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946
PIN_B_CONTROL=3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9
PIN_B_SERVICE=b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7
PIN_B_MODELJSON=ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5
# decks (content pins; staged filenames may differ — the pin is on content)
PIN_DECK_A=5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871   # w18d-kl-seq rows4/8192/p512
PIN_DECK_B=ff03baf4ae68154f5e85ebc26deefcff7f90822c48af063e5ea9fe9a1301ff9d   # w22b-kl-rows4-p4096
PIN_DECK_C=a39c458eb0e86c22bd0e761e07bb3adc710f997bef9d637a1230b28ddebfbbce   # w22b-kl-rows1-p4096
MODEL_A=w18d-kl-seq
MODEL_B=w22b-kl-rows4-p4096
MODEL_C=w22b-kl-rows1-p4096
# id files (w23b-build-ids.py receipt: records/w23b-ids-build-receipt.json; gates G-id-1
# 33375x4 and G-id-2 1010 PASS on tokenizers 0.21.0)
PIN_IDS1_512=57020d3107395bac6061ee9f95069e76910b50e19bc4fd18595d06dce0c3566b
PIN_IDS1_1024=9a9a4956ddf078d19e6824ff2780f7e4b2fa6d1fe4b0baf8af0ac703f47d9253
PIN_IDS1_1025=3fc0a9a8684750aaed84e9ac7102d3618c45def0eda110a336980ceb3c531883
PIN_IDS1_1026=47af825e803725e09688e918f04fef302293e744b96d814c69ac4ce66edf6cc8
PIN_IDS4_1024=8cf08441845be5ee7058fc156fd84aec3f141237a860cadb08fc831a4e692680
PIN_IDS4_1025=a17e6ee2f4cf95429ff8e84ba28e837e149c54f6304960bce35f5467cc7f4937
# tools
PIN_PROBE=6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4
PIN_CAPTURE=b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552
PIN_POLL=06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725
PIN_RESTORE_VERIFY=b8a4e2a2c0dc15bad626f78be6f715e6be697838d2891f123e655b7901384a25
PIN_MULTI=PLACEHOLDER_MULTI_SHA   # replaced by bin/w23b-stage-check.sh at staging time
                                   # (the tool is finalized before staging; the placeholder
                                   # fails the hex audit if it ever reaches a window)

verify_prod_pins() {
  local f g
  for f in "program/llm.loom:$PIN_LLM" "program/prepare.loom:$PIN_PREPARE" \
           "program/control.loom:$PIN_CONTROL" "program/service.loom:$PIN_SERVICE" \
           "program/storage.loom:$PIN_STORAGE" "model.json:$PIN_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "production pin mismatch $PKG/${f%%:*}: $g != ${f##*:}"
  done
}

verify_installed_pins() { # after install_pkg_b, the live package IS pkg-kl-B
  local f g
  for f in "program/llm.loom:$PIN_B_LLM" "program/storage.loom:$PIN_B_STORAGE" \
           "program/prepare.loom:$PIN_B_PREPARE" "program/control.loom:$PIN_B_CONTROL" \
           "program/service.loom:$PIN_B_SERVICE" "model.json:$PIN_B_MODELJSON"; do
    g=$(sha_of "$PKG/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "installed pin mismatch $PKG/${f%%:*}: $g != ${f##*:}"
  done
}

install_file() { # <src> <dst> <expected-sha>
  local src=$1 dst=$2 want=$3 g
  cp "$src" "$dst.w23b-new" || die "cp new failed $dst"
  g=$(sha_of "$dst.w23b-new")
  [ "$g" = "$want" ] || { rm -f "$dst.w23b-new"; die "staged sha $g != $want ($dst)"; }
  mv "$dst.w23b-new" "$dst" || die "mv failed $dst"
  g=$(sha_of "$dst")
  [ "$g" = "$want" ] || die "post-mv sha mismatch $dst: $g != $want"
}

install_pkg_b() {
  local f g
  for f in program/llm.loom program/storage.loom program/prepare.loom program/control.loom \
           program/service.loom model.json; do
    g=$(sha_of "$WORK/stage/pkg-b/$f")
    case "$f" in
      program/llm.loom)     [ "$g" = "$PIN_B_LLM" ]       || die "staged llm.loom sha $g != $PIN_B_LLM" ;;
      program/storage.loom) [ "$g" = "$PIN_B_STORAGE" ]   || die "staged storage.loom sha $g != $PIN_B_STORAGE" ;;
      program/prepare.loom) [ "$g" = "$PIN_B_PREPARE" ]   || die "staged prepare.loom sha $g != $PIN_B_PREPARE" ;;
      program/control.loom) [ "$g" = "$PIN_B_CONTROL" ]   || die "staged control.loom sha $g != $PIN_B_CONTROL" ;;
      program/service.loom) [ "$g" = "$PIN_B_SERVICE" ]   || die "staged service.loom sha $g != $PIN_B_SERVICE" ;;
      model.json)           [ "$g" = "$PIN_B_MODELJSON" ] || die "staged model.json sha $g != $PIN_B_MODELJSON" ;;
    esac
    install_file "$WORK/stage/pkg-b/$f" "$PKG/$f" "$g"
  done
}

# verify_stage() — pin verification of the staged tree ONLY. No systemctl/sudo/curl, so
# the same code path runs on venus under --stage-check (W19-A missing-tooling fix).
verify_stage() {
  local f g v
  [ -f "$WORK/stage/PINS" ] || die "stage PINS missing"
  ( cd "$WORK/stage" && sha256sum -c PINS --quiet ) || die "staged input pin failure"
  # package pins (exact, per file)
  for f in "pkg-b/program/llm.loom:$PIN_B_LLM" "pkg-b/program/storage.loom:$PIN_B_STORAGE" \
           "pkg-b/program/prepare.loom:$PIN_B_PREPARE" \
           "pkg-b/program/control.loom:$PIN_B_CONTROL" \
           "pkg-b/program/service.loom:$PIN_B_SERVICE" \
           "pkg-b/model.json:$PIN_B_MODELJSON"; do
    g=$(sha_of "$WORK/stage/${f%%:*}")
    [ "$g" = "${f##*:}" ] || die "stage pin mismatch ${f%%:*}: $g != ${f##*:}"
  done
  # decks + ids + tools
  g=$(sha_of "$WORK/decks/deploy-w18d-kl.json");        [ "$g" = "$PIN_DECK_A" ]    || die "deck A pin $g != $PIN_DECK_A"
  g=$(sha_of "$WORK/decks/deploy-w22b-kl-rows4-p4096.json"); [ "$g" = "$PIN_DECK_B" ] || die "deck B pin $g != $PIN_DECK_B"
  g=$(sha_of "$WORK/decks/deploy-w22b-kl-rows1-p4096.json"); [ "$g" = "$PIN_DECK_C" ] || die "deck C pin $g != $PIN_DECK_C"
  g=$(sha_of "$WORK/stage/ids1-512.json");   [ "$g" = "$PIN_IDS1_512" ]   || die "ids1-512 pin $g"
  g=$(sha_of "$WORK/stage/ids1-1024.json");  [ "$g" = "$PIN_IDS1_1024" ]  || die "ids1-1024 pin $g"
  g=$(sha_of "$WORK/stage/ids1-1025.json");  [ "$g" = "$PIN_IDS1_1025" ]  || die "ids1-1025 pin $g"
  g=$(sha_of "$WORK/stage/ids1-1026.json");  [ "$g" = "$PIN_IDS1_1026" ]  || die "ids1-1026 pin $g"
  g=$(sha_of "$WORK/stage/ids4-1024.json");  [ "$g" = "$PIN_IDS4_1024" ]  || die "ids4-1024 pin $g"
  g=$(sha_of "$WORK/stage/ids4-1025.json");  [ "$g" = "$PIN_IDS4_1025" ]  || die "ids4-1025 pin $g"
  g=$(sha_of "$WORK/stage/kl_probe.py");     [ "$g" = "$PIN_PROBE" ]      || die "probe pin $g != $PIN_PROBE"
  g=$(sha_of "$WORK/stage/kl_capture.py");   [ "$g" = "$PIN_CAPTURE" ]    || die "capture pin $g != $PIN_CAPTURE"
  g=$(sha_of "$WORK/stage/registration_poll.py"); [ "$g" = "$PIN_POLL" ]  || die "poll pin $g != $PIN_POLL"
  g=$(sha_of "$WORK/stage/w20d-restore-verify.sh"); [ "$g" = "$PIN_RESTORE_VERIFY" ] || die "restore-verify pin $g"
  # hex-format audit of every pin literal (a mangled literal fails here, on venus,
  # before the window instead of on the card with production down)
  for v in "$PIN_LLM" "$PIN_PREPARE" "$PIN_CONTROL" "$PIN_SERVICE" "$PIN_STORAGE" \
           "$PIN_MODELJSON" "$PIN_B_LLM" "$PIN_B_STORAGE" "$PIN_B_PREPARE" "$PIN_B_CONTROL" \
           "$PIN_B_SERVICE" "$PIN_B_MODELJSON" "$PIN_DECK_A" "$PIN_DECK_B" "$PIN_DECK_C" \
           "$PIN_IDS1_512" "$PIN_IDS1_1024" "$PIN_IDS1_1025" "$PIN_IDS1_1026" \
           "$PIN_IDS4_1024" "$PIN_IDS4_1025" "$PIN_PROBE" "$PIN_CAPTURE" "$PIN_POLL" \
           "$PIN_RESTORE_VERIFY"; do
    echo "$v" | grep -qE '^[0-9a-f]{64}$' || die "pin literal not 64 hex chars: $v"
  done
  echo "$PIN_MULTI" | grep -qE '^[0-9a-f]{64}$' || die "multi pin not 64 hex: $PIN_MULTI"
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

start_arm() { # <deck-file> <logtag>
  local deck=$1 tag=$2
  sha256sum "$WORK/decks/$deck" >> "$RECORDS/deck-shas.txt"
  cat > "$WORK/dd/30-w23b-kl.conf" <<EOF
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=$DEVICE --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:$PORT --model=$WORK/decks/$deck
Restart=on-failure
RestartSec=10
EOF
  sudo -n cp "$WORK/dd/30-w23b-kl.conf" "$DDIR/30-w23b-kl.conf" || die "drop-in install failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
  log "starting arm ($deck)"
  sudo -n systemctl reset-failed "$UNIT" 2>/dev/null || true
  sudo -n systemctl start "$UNIT" || die "start failed"
}

poll_ready() { # <timeout_s> <model-id> <logtag>
  local tmo=${1:-840} mid=${2:?} tag=${3:?}
  timeout 900 python3 "$WORK/stage/registration_poll.py" --url "http://127.0.0.1:$PORT" \
    --model "$mid" --timeout "$tmo" --interval 3 > "$LOG/poll-$tag-$TS.log" 2>&1 \
    || { tail -5 "$LOG/poll-$tag-$TS.log" | tee -a "$LOG/driver.log"; die "registration failed ($mid)"; }
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$mid" \
    || die "model id not served ($mid)"
}

stop_arm() {
  sudo -n systemctl stop "$UNIT" || die "stop failed"
  sudo -n rm -f "$DDIR/30-w23b-kl.conf" || die "drop-in removal failed"
  sudo -n systemctl daemon-reload || die "daemon-reload failed"
}

restart_unit() { sudo -n systemctl restart "$UNIT" || die "restart failed"; }

probe_arm() { # <model-id> <logtag>
  timeout 120 python3 "$WORK/stage/kl_probe.py" "http://127.0.0.1:$PORT" "$1" \
    > "$LOG/kl-probe-$2.log" 2>&1 || { tail -5 "$LOG/kl-probe-$2.log" | tee -a "$LOG/driver.log"; die "probe $2 failed"; }
  log "probe $2 ok: $(tail -1 "$LOG/kl-probe-$2.log")"
}

# multi_capture <label> <ids-file> <nsess> <depth> — fresh-mode w22b-kl-multi.py wrapper:
# timeout, log, sha record, meta validation (final_position == depth, >=1 row per session,
# zero-row stop), chunk structure recorded. Arm B's cont round is inline in arm_b (it needs
# round-1 handles) and does the same validation inline. (W24-C D1: this comment named
# arm_b; the function is arm-b, the name the PHASES table uses.)
multi_capture() { # <label> <ids-file> <nsess> <depth>
  local label=$1 ids=$2 nsess=$3 depth=$4
  timeout 600 python3 "$WORK/stage/w22b-kl-multi.py" fresh "http://127.0.0.1:$PORT" \
    "$MODEL_FOR_ARM" "$WORK/stage/$ids" "$WORK/kl/$label" "$nsess" "$depth" \
    > "$LOG/kl-$label.log" 2>&1 || { tail -5 "$LOG/kl-$label.log" | tee -a "$LOG/driver.log"; die "capture $label failed"; }
  sha256sum "$WORK/kl/$label".p*.bin "$WORK/kl/$label".p*.meta.json "$WORK/kl/$label.meta.json" \
    >> "$RECORDS/kl-rep-shas.txt"
  local k
  for k in $(seq 0 $((nsess - 1))); do
    cp "$WORK/kl/$label.p$k.meta.json" "$RECORDS/" || true
  done
  cp "$WORK/kl/$label.meta.json" "$RECORDS/$label.combined.json"
  python3 - "$WORK/kl/$label.meta.json" "$nsess" "$depth" <<'EOF' || die "meta validation failed for $label"
import json, sys
meta, nsess, depth = json.load(open(sys.argv[1])), int(sys.argv[2]), int(sys.argv[3])
errs = meta.get("errors", [])
if errs:
    sys.exit("REFUSED: %d session error(s): %s" % (len(errs), json.dumps(errs)[:300]))
if len(meta["sessions"]) != nsess:
    sys.exit("REFUSED: %d sessions, expected %d" % (len(meta["sessions"]), nsess))
for s in meta["sessions"]:
    if s["n_rows_total"] < 1:
        sys.exit("REFUSED: session %d returned 0 rows — nothing to score (stop)" % s["k"])
    if s["final_position"] != depth:
        sys.exit("REFUSED: session %d final_position %r != %d" % (s["k"], s["final_position"], depth))
# chunk structure recorded (engine cohort behavior), never gated
for s in meta["sessions"]:
    print("session %d: handle %s chunks %s rows %d" %
          (s["k"], s["handle"][:12], [(c["position"], c["next_position"], c["n_rows"])
                                      for c in s["chunks"]], s["n_rows_total"]))
EOF
  log "capture $label done"
}

phase() { [ "$STOP_AFTER" = all ] || [ "$STOP_AFTER" = "$1" ] || return 1; }
# W24-C fix (defect D1, blocker). W23-B's source declares
#   PHASES="preflight install arm-a arm-b arm-c restore"      (dashes)
# but defines the arm phases as arm_a / arm_b / arm_c (underscores), and do_phase invokes the
# phase NAME as the command. With `set -u` and no `set -e`, `arm-a` resolves to nothing: bash
# prints "bash: arm-a: command not found" (rc 127), do_phase then logs "PHASE arm-a DONE" and
# the arm is skipped in silence -- so every documented arm command
# (`bash window_w23b.sh --stop-after arm-a|arm-b|arm-c`) would be a no-op and the window would
# end "WINDOW COMPLETE" with zero captures. This is the W19-A / W22-D D1 class W23-B's report
# cites as learned from, and `--stage-check` cannot see it because that mode returns before the
# dispatcher. Fixed two ways so the class cannot recur: (a) the functions are named exactly as
# the phases -- the convention W20-D's executed driver and both W23-D fixed drivers use
# (`arm-b()`, `arm-c()`, `arm-ofp8()`) -- and (b) do_phase refuses any phase that names no
# function, and check_phases() validates the whole table from BOTH the --stage-check path and
# the dispatcher, so a name drift fails closed instead of being logged away.
check_phases() { local p; for p in $PHASES; do
  declare -F "$p" > /dev/null || die "PHASES lists '$p' but no function '$p' is defined"
done; }
do_phase() { local p=$1; if phase "$p" || [ "$STOP_AFTER" = all ]; then
  declare -F "$p" > /dev/null || die "PHASE $p names no function (PHASES/function-name mismatch)"
  log "PHASE $p START"; "$p"; log "PHASE $p DONE"; fi; }

# ------------------------------------------------------------------ preflight
preflight() {
  log "host $(hostname) user $(whoami)"
  sha256sum "$0" > "$RECORDS/driver-sha.txt"   # the staged (placeholder-substituted) driver
  systemctl is-active "$UNIT" | grep -q active || die "production not active at preflight"
  curl -s --max-time 10 "http://127.0.0.1:$PORT/v1/models" | grep -q "$PROD_MODEL_ID" \
    || die "production model not served at preflight"
  sudo -n systemctl is-active "$UNIT" > /dev/null || die "sudo -n systemctl unavailable"
  verify_prod_pins
  # W24-C fix (defect D3) -- see the MIN_FREE_KB declaration for the provenance
  local free_kb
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
       "ddir_before": open("$LOG/ddir-before.txt").read().split(),
       "backups": {f: sha("$WORK/backup/"+f) for f in os.listdir("$WORK/backup")},
       "stage_pins": open("$WORK/stage/PINS").read().split()}
json.dump(out, open(sys.argv[1], 'w'), indent=1)
EOF
}

# ------------------------------------------------------------------ install (once; all arms share pkg-kl-B)
install() {
  stop_prod
  install_pkg_b
  verify_installed_pins
  log "pkg-kl-B installed and verified"
}

# ------------------------------------------------------------------ arm A
arm-a() {
  MODEL_FOR_ARM=$MODEL_A
  start_arm deploy-w18d-kl.json a
  poll_ready 840 "$MODEL_A" "a-start"
  probe_arm "$MODEL_A" A
  for r in $(seq 1 "$REPS"); do
    restart_unit
    poll_ready 840 "$MODEL_A" "a-rep$r"
    multi_capture "a-r$r-s1" ids1-1025.json 1 1025
    multi_capture "a-r$r-s2" ids1-1026.json 1 1026
  done
  stop_arm
}

# ------------------------------------------------------------------ arm B
arm-b() {
  MODEL_FOR_ARM=$MODEL_B
  start_arm deploy-w22b-kl-rows4-p4096.json b
  poll_ready 840 "$MODEL_B" "b-start"
  probe_arm "$MODEL_B" B
  for r in $(seq 1 "$REPS"); do
    restart_unit
    poll_ready 840 "$MODEL_B" "b-rep$r"
    # round 1: four concurrent fresh sessions, one per salted text (ids4 per_session form)
    timeout 600 python3 "$WORK/stage/w22b-kl-multi.py" fresh "http://127.0.0.1:$PORT" \
      "$MODEL_FOR_ARM" "$WORK/stage/ids4-1024.json" "$WORK/kl/b-r$r-r1" 4 1024 \
      > "$LOG/kl-b-r$r-r1.log" 2>&1 || { tail -5 "$LOG/kl-b-r$r-r1.log" | tee -a "$LOG/driver.log"; die "capture b-r$r-r1 failed"; }
    sha256sum "$WORK/kl/b-r$r-r1".p*.bin "$WORK/kl/b-r$r-r1".p*.meta.json "$WORK/kl/b-r$r-r1.meta.json" >> "$RECORDS/kl-rep-shas.txt"
    for k in 0 1 2 3; do cp "$WORK/kl/b-r$r-r1.p$k.meta.json" "$RECORDS/" 2>/dev/null || true; done
    cp "$WORK/kl/b-r$r-r1.meta.json" "$RECORDS/b-r$r-r1.combined.json"
    # validate round 1 before continuing (handles + exact completed position)
    python3 - "$WORK/kl/b-r$r-r1.meta.json" <<'EOF' || die "arm B round-1 validation failed (b-r$r)"
import json, sys
meta = json.load(open(sys.argv[1]))
if meta.get("errors"): sys.exit("REFUSED: round-1 errors: %s" % json.dumps(meta["errors"])[:300])
if meta.get("ids_fmt") != "per_session": sys.exit("REFUSED: ids4 file not per_session")
for s in meta["sessions"]:
    if s["n_rows_total"] < 1: sys.exit("REFUSED: round-1 session %d returned 0 rows" % s["k"])
    if s["final_position"] != 1024: sys.exit("REFUSED: round-1 session %d final_position %r != 1024" % (s["k"], s["final_position"]))
print("round-1 ok: 4 sessions, final_position 1024, rows", [s["n_rows_total"] for s in meta["sessions"]])
EOF
    # round 2: same four sessions continued one token each (1-token-span path, rule 3)
    timeout 600 python3 "$WORK/stage/w22b-kl-multi.py" cont "http://127.0.0.1:$PORT" \
      "$MODEL_FOR_ARM" "$WORK/stage/ids4-1025.json" "$WORK/kl/b-r$r-r2" 4 1024 \
      --handles "$WORK/kl/b-r$r-r1.meta.json" --to-pos 1025 \
      > "$LOG/kl-b-r$r-r2.log" 2>&1 || { tail -5 "$LOG/kl-b-r$r-r2.log" | tee -a "$LOG/driver.log"; die "capture b-r$r-r2 failed"; }
    sha256sum "$WORK/kl/b-r$r-r2".p*.bin "$WORK/kl/b-r$r-r2".p*.meta.json "$WORK/kl/b-r$r-r2.meta.json" >> "$RECORDS/kl-rep-shas.txt"
    for k in 0 1 2 3; do cp "$WORK/kl/b-r$r-r2.p$k.meta.json" "$RECORDS/" 2>/dev/null || true; done
    cp "$WORK/kl/b-r$r-r2.meta.json" "$RECORDS/b-r$r-r2.combined.json"
    python3 - "$WORK/kl/b-r$r-r2.meta.json" <<'EOF' || die "arm B round-2 validation failed (b-r$r)"
import json, sys
meta = json.load(open(sys.argv[1]))
if meta.get("errors"): sys.exit("REFUSED: round-2 errors: %s" % json.dumps(meta["errors"])[:300])
for s in meta["sessions"]:
    if s["n_rows_total"] < 1: sys.exit("REFUSED: round-2 session %d returned 0 rows (1-token-span path produced nothing)" % s["k"])
    if s["final_position"] != 1025: sys.exit("REFUSED: round-2 session %d final_position %r != 1025" % (s["k"], s["final_position"]))
print("round-2 ok: 4 sessions, final_position 1025, rows", [s["n_rows_total"] for s in meta["sessions"]])
EOF
    log "arm B rep $r done"
  done
  stop_arm
}

# ------------------------------------------------------------------ arm C
arm-c() {
  MODEL_FOR_ARM=$MODEL_C
  start_arm deploy-w22b-kl-rows1-p4096.json c
  poll_ready 840 "$MODEL_C" "c-start"
  probe_arm "$MODEL_C" C
  for r in $(seq 1 "$REPS"); do
    restart_unit
    poll_ready 840 "$MODEL_C" "c-rep$r"
    multi_capture "c-r$r-d512"  ids1-512.json  1 512
    multi_capture "c-r$r-d1024" ids1-1024.json 1 1024
    multi_capture "c-r$r-d1025" ids1-1025.json 1 1025
    multi_capture "c-r$r-d1026" ids1-1026.json 1 1026
  done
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
  # independent verification by its STAGED path (W22-A rc=127 lesson)
  bash "$WORK/stage/w20d-restore-verify.sh" > "$RECORDS/restore-verify.txt" 2>&1
  local rc=$?
  tail -3 "$RECORDS/restore-verify.txt" | tee -a "$LOG/driver.log"
  [ "$rc" = 0 ] || die "w20d-restore-verify.sh rc=$rc (see records/restore-verify.txt)"
  sha256sum "$PKG"/program/*.loom "$PKG"/model.json > "$RECORDS/pins-after.txt"
  log "RESTORE VERIFIED: pins, drop-ins, registration, completion, restore-verify rc=0"
}

# ------------------------------------------------------------------ main
if [ "$STAGE_CHECK" = 1 ]; then
  log "STAGE-CHECK mode (no systemctl/sudo/curl; pin verification only)"
  check_phases                    # W24-C fix (D1): the dry check now covers the dispatch table
  verify_stage
  log "STAGE-CHECK OK: all staged pins verified"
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