#!/bin/bash
# window.sh [PAIRS] — the Job B card window for tools/c2/apu-night-20261210.
#
# Measures the `loop_ctrl-par` program variant against the program of record on
# strix-play's gfx1151 card, exactly as pre-registered in preregistration.json:
# PAIRS adjacent (base, variant) pairs, the order inside a round alternated
# (odd rounds base-first, even rounds variant-first), one probe per arm, and a
# verification after EVERY program switch.
#
# One cycle(ARM):
#   1. refuse to touch the package unless the program currently installed is one of the
#      two registered programs (trap 2: never overwrite a file whose identity you have
#      not established);
#   2. stop loom-serve-apu, wait until no loom-serve process remains;
#   3. rm + cp the arm's staged program into the package (trap 38: never write through
#      a hardlink);
#   4. verify the sha read back from the package equals the arm's pre-registered sha;
#   5. start the unit, wait for /health, record the seconds it took;
#   6. confirm loom-pool-guard-apu is active (a wrong guard name reads `inactive`
#      silently, so the value is recorded verbatim, not just asserted);
#   7. run probe.py (4 concurrent rows x 32 tokens) and append its JSON line, tagged
#      with round/arm/program_sha/health_s/utc, to rounds.jsonl.
#
# The window is abort-safe: both programs live in $STAGE/prog, so any exit path can
# (and does, via the EXIT trap) put the base program back, restart the unit and verify
# before the script exits.
#
# LOAD REHEARSAL + FAIL-FAST (L4 contract, docs/50 row 116):
#   * before the measured pairs, ONE variant cycle runs as a probe (its record is diverted
#     to $W/probe-variant.jsonl, never to the measurement file): the treatment arm's
#     first-ever load must not happen inside a measured round.
#   * every cycle's unit start is watched by the SHARED poller
#     (tools/c2/windowlib/registration_poll.py, staged into $L/windowlib/) in the
#     background: a terminal registration rejection (failed/refused) ends the wait
#     immediately with the error block pasted, instead of burning the 180 s /health cap on
#     a state /health cannot describe (trap 50). The health loop and health_s are unchanged
#     on the success path.
set -u
# Default to the script's own directory: the worktree layout and the APU stage layout both
# hold preregistration.json + probe.py + probe-spec.json next to window.sh, so a plain
# `bash window.sh` works on either host (the first 20261210 launch died on the APU because the
# old default was the NFS worktree path, which does not exist there).
L=${LOCAL_DIR:-$(cd "$(dirname "$0")" && pwd)}
PRE=$L/preregistration.json
[ -f "$PRE" ] || { echo "window.sh: $PRE missing — run preregister.py first"; exit 2; }
[ -f "$L/probe.py" ] || { echo "window.sh: $L/probe.py missing"; exit 2; }
[ -f "$L/probe-spec.json" ] || { echo "window.sh: $L/probe-spec.json missing"; exit 2; }

PKG=/home/austinsr/models/Inkling-attnv2-pool64
PORT=8402
STAGE=${STAGE:-/home/austinsr/loom-night-20261210}   # overridable so a test run can keep its
                                                       # own artefacts (abort test used
                                                       # /home/austinsr/loom-night-20261210-abort)
W=$STAGE/jobB-window
PAIRS=${1:-$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["protocol"]["pairs_per_variant"])' "$PRE")}
BASE_SHA=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["baseline"]["program_sha"])' "$PRE")
VAR_SHA=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["variant"]["program_sha"])' "$PRE")
BENCH_ID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["baseline"]["served_model_id"])' "$PRE")
ROUNDS=$W/rounds.jsonl
say() { echo "[$(date -Is)] $*" | tee -a "$W/window.log"; }
mkdir -p "$W"; touch "$ROUNDS"

# The shared fail-fast poller (L4 contract): one implementation, staged next to this script.
REGISTRATION_POLL=${REGISTRATION_POLL:-$L/windowlib/registration_poll.py}
[ -f "$REGISTRATION_POLL" ] || { echo "window.sh: shared poller missing at $REGISTRATION_POLL — stage tools/c2/windowlib/registration_poll.py into $L/windowlib/ (L4 contract, docs/50 row 116)"; exit 2; }

sha_of() { timeout 30 sha256sum "$1" 2>/dev/null | cut -d" " -f1; }
restore_done=""
restore_base() {                        # the window's only exit path (EXIT/INT/TERM trap)
  [ -n "$restore_done" ] && return 0
  restore_done=1
  local want got i ok=1
  want=$(sha_of "$STAGE/prog/base.loom")
  [ "$want" = "$BASE_SHA" ] || { say "RESTORE: staged base $want != registered $BASE_SHA"; return 1; }
  sudo systemctl stop loom-serve-apu >/dev/null 2>&1
  for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
  rm -f "$PKG/program/llm.loom"; cp "$STAGE/prog/base.loom" "$PKG/program/llm.loom"
  got=$(sha_of "$PKG/program/llm.loom")
  if [ "$got" = "$BASE_SHA" ]; then say "RESTORE: package program sha $got == registered base"
  else say "RESTORE FAILED: sha $got != $BASE_SHA"; ok=0; fi
  sudo systemctl start loom-serve-apu >/dev/null 2>&1
  for i in $(seq 1 180); do curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 1; done
  if curl -fsS -m 5 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    say "RESTORE: unit healthy after ${i}s"
  else say "RESTORE: unit not healthy"; ok=0; fi
  say "RESTORE: guard=$(timeout 20 systemctl is-active loom-pool-guard-apu 2>/dev/null)"
  curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" > "$W/final-v1-models.json" 2>/dev/null
  grep -q "$BENCH_ID" "$W/final-v1-models.json" || { say "RESTORE: v1/models missing $BENCH_ID"; ok=0; }
  if timeout 120 curl -fsS -m 100 "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H 'Content-Type: application/json' \
      -d "{\"model\":\"$BENCH_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Say exactly: night jobB restored.\"}],\"max_tokens\":8,\"temperature\":0}" \
      > "$W/final-completion.json" 2> "$W/final-completion.err"; then
    say "RESTORE: one real completion on the production program rc=0: $(head -c 140 "$W/final-completion.json")"
  else say "RESTORE: final completion FAILED"; ok=0; fi
  timeout 30 journalctl -k --since "-40m" 2>/dev/null | grep -icE "amdgpu|kfd|gpu|hang|reset" \
    > "$W/final-journal-gpu-count.txt" 2>/dev/null
  say "RESTORE: gpu/amdgpu/kfd journal lines in the last 40m: $(cat "$W/final-journal-gpu-count.txt" 2>/dev/null)"
  return $ok
}
trap 'exit 143' INT TERM          # route every signal through the EXIT trap, so the restore
trap 'rc=$?; restore_base; say "window exit rc=$rc"; exit $rc' EXIT   # runs once and never twice

cycle() {   # cycle ARM ROUND  — one measurement of one arm
  local arm=$1 n=$2 src want got t0 health_s=-1
  case "$arm" in
    base)    src=$STAGE/prog/base.loom;    want=$BASE_SHA ;;
    variant) src=$STAGE/prog/ctrlpar.loom; want=$VAR_SHA ;;
    *) echo "cycle: bad arm $arm"; return 1 ;;
  esac
  [ -f "$src" ] || { say "cycle $arm#$n: missing staged $src"; return 1; }
  [ "$(sha_of "$src")" = "$want" ] || { say "cycle $arm#$n: staged sha != pre-registered"; return 1; }
  t0=$(date +%s%3N)
  cur=$(sha_of "$PKG/program/llm.loom")
  case " $BASE_SHA $VAR_SHA " in
    *" $cur "*) : ;;
    *) say "cycle $arm#$n: installed program $cur is not a registered program — refusing"; return 1 ;;
  esac
  sudo systemctl stop loom-serve-apu >/dev/null 2>&1
  for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
  pgrep -x loom-serve >/dev/null && { say "cycle $arm#$n: loom-serve survives unit stop"; return 1; }
  rm -f "$PKG/program/llm.loom"; cp "$src" "$PKG/program/llm.loom"
  got=$(sha_of "$PKG/program/llm.loom")
  [ "$got" = "$want" ] || { say "cycle $arm#$n: installed sha $got != $want"; return 1; }
  sudo systemctl start loom-serve-apu >/dev/null 2>&1
  # L4 fail-fast (docs/50 row 116): the shared poller runs in the background while we wait
  # for /health; a terminal registration rejection ends the wait immediately with the error
  # block pasted, instead of burning the 180 s health cap on a state /health cannot describe.
  local poll_out="$W/reg-poll-$arm-$n.out" poll_rc="$W/reg-poll-$arm-$n.rc" poll_pid=""
  rm -f "$poll_out" "$poll_rc"
  ( python3 "$REGISTRATION_POLL" --url "http://127.0.0.1:$PORT" --model "$BENCH_ID" \
      --timeout 600 --interval 3 > "$poll_out" 2>&1; echo $? > "$poll_rc" ) &
  poll_pid=$!
  for i in $(seq 1 180); do
    curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && { health_s=$i; break; }
    if [ -f "$poll_rc" ] && [ "$(cat "$poll_rc" 2>/dev/null)" != 0 ]; then break; fi
    sleep 1
  done
  # health passed -> the poller's verdict is redundant; do not let it block the cycle
  if [ "$health_s" -ge 0 ]; then kill "$poll_pid" 2>/dev/null; fi
  wait "$poll_pid" 2>/dev/null
  local prc; prc=$(cat "$poll_rc" 2>/dev/null || echo 1)
  if [ "$prc" = 10 ]; then
    say "cycle $arm#$n: registration TERMINALLY rejected (shared poller rc=10):"
    sed 's/^/    /' "$poll_out" | tee -a "$W/window.log" >/dev/null
    return 1
  fi
  [ "$health_s" -ge 0 ] || { say "cycle $arm#$n: never healthy"; return 1; }
  local guard; guard=$(timeout 20 systemctl is-active loom-pool-guard-apu 2>/dev/null)
  timeout 400 python3 "$STAGE/probe.py" "$STAGE/probe-spec.json" "http://127.0.0.1:$PORT" \
    > "$W/probe-$arm-$n.json" 2> "$W/probe-$arm-$n.err" || true
  local rc=$?
  python3 - "$W/probe-$arm-$n.json" "$W/probe-$arm-$n.err" "$arm" "$n" "$got" "$health_s" \
            "$guard" "$rc" "$(date -Is)" "$ROUNDS" <<'PY'
import json, sys
p, err, arm, n, sha, health, guard, rc, utc, rounds = sys.argv[1:11]
try:
    r = json.loads(open(p).read().strip().splitlines()[-1])
except Exception as exc:
    r = {"ok": False, "error": (open(err).read()[:200] or repr(exc))}
r.update({"arm": arm, "round": int(n), "program_sha": sha, "health_s": int(health),
          "guard": guard, "probe_rc": int(rc), "utc": utc})
with open(rounds, "a") as fh:
    fh.write(json.dumps(r, sort_keys=True) + "\n")
PY
  say "cycle $arm#$n done in $(( $(date +%s%3N) - t0 ))ms health=${health_s}s guard=$guard: $(head -c 150 "$W/probe-$arm-$n.json")"
}

say "window start pairs=$PAIRS base=$BASE_SHA variant=$VAR_SHA rule=$PRE"
# LOAD REHEARSAL (L4 contract, docs/50 row 116): one variant cycle before the measured
# pairs, record diverted to probe-variant.jsonl. A probe failure stops the window before
# any measured round is spent on an arm that cannot load.
say "probe: treatment-arm load rehearsal (one variant cycle, record -> $W/probe-variant.jsonl)"
ROUNDS="$W/probe-variant.jsonl"
cycle variant 1 || { say "window: variant probe FAILED - the treatment arm cannot load; window stops before the measured pairs"; exit 1; }
ROUNDS=$W/rounds.jsonl
say "probe: variant loaded, served one probe round, and is ready for the measured pairs"
for ((n = 1; n <= PAIRS; n++)); do
  if (( n % 2 == 1 )); then order="base variant"; else order="variant base"; fi
  for arm in $order; do cycle "$arm" "$n" || { say "window: $arm#$n failed, stopping"; exit 1; }; done
  cp "$ROUNDS" "$STAGE/rounds.snapshot.jsonl" 2>/dev/null
  sleep 2
done
say "window complete: $(wc -l < "$ROUNDS") measurements in $ROUNDS"
exit 0
