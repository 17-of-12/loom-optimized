#!/bin/bash
# arm_cell.sh LABEL PKG DECK MEM PROGRAM PROGRAM_SHA BENCH_PKG BENCH_SHA [CAP_S] [GEN] [BENCH_DECK]
#
# One bounded serve attempt of an ARM package on strix-play (gfx1151), written for
# tools/c2/apu-night-20261210 Job A (fp4 pool_arg fix) and reusing the shape proven by
# tools/c2/apu-bench-20261210/work/partA/cell.sh:
#
#   P0 preflight      unit active + /health ok + drop-in snapshot + BENCH_PKG program sha
#                     must equal BENCH_SHA (refuses to touch a card whose bench program is
#                     not the registered one)
#   P1                stop loom-serve-apu, wait for the process to be gone
#   P1b               back up PKG/program/llm.loom, install PROGRAM (rm + cp, never write
#                     through a hardlink), verify the installed sha == PROGRAM_SHA
#   P2                timeout-wrapped loom-serve with the arm's own deck and the unit's flags
#   P3                poll /v1/status + /health + the serve pid's CPU ticks every 5 s until
#                     registration is ready/failed (trap 50: /health says only 503 pre-ready;
#                     /v1/status carries the reason, and the flat CPU counter distinguishes
#                     "compiling" from "hung at zero CPU"); on failed/refused the error block
#                     is pasted into the cell log (L4 contract, docs/50 row 116)
#   P4                ONE short generation on the arm (max_tokens 16, temperature 0) — the
#                     task requires the arm to prove it SERVES, not only that it registers
#   P5/P6             restore the bench (put PKG's own program back from the backup, restart
#                     the unit, wait healthy, re-verify BENCH_PKG sha, guard unit, v1/models,
#                     one real production completion, gpu journal lines since t0)
#                     — on EVERY exit path via an EXIT/INT/TERM trap; the cell refuses to
#                     report success unless the restore verification passed.
#
# All artefacts are written under $BASE/$LABEL on the APU host and copied back to the
# worktree; nothing lives only on the GPU host.
set -u
LABEL=${1:?LABEL}; PKG=${2:?PKG}; DECK=${3:?DECK}; MEM=${4:?MEM}
PROG=${5:?PROGRAM}; PROG_SHA=${6:?PROG_SHA}
BENCH_PKG=${7:?BENCH_PKG}; BENCH_SHA=${8:?BENCH_SHA}
CAP=${9:-600}; GEN=${10:-1}
PORT=8402
DEV="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
SERVE=/home/austinsr/loom03/bin/loom-serve
SERVE_CWD=/home/austinsr/loom03
SERVE_LIB=/home/austinsr/loom03/lib
BASE=/home/austinsr/loom-night-20261210
D=$BASE/$LABEL
ARM_ID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["name"])' "$DECK" 2>/dev/null)
BENCH_DECK=${11:-/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json}
BENCH_ID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["name"])' \
  "$BENCH_DECK" 2>/dev/null || echo inkling-apu-pool64-d3-rebased)
mkdir -p "$D/status" || exit 2
t0=$(date +%s)
say() { echo "[$(date -Is)] $*" | tee -a "$D/cell.log"; }
ticks() { local s rest; s=$(cat /proc/$1/stat 2>/dev/null) || { echo -1; return; }
          rest=${s##*) }; set -- $rest; echo $((${12} + ${13})); }

say "CELL $LABEL  (arm cell, apu-night-20261210 Job A)"
say "  pkg=$PKG  deck=$DECK arm_id=${ARM_ID:-?}  memory_bytes=$MEM  cap=${CAP}s gen=$GEN"
say "  program_to_install=$PROG (expected $PROG_SHA)"
sha256sum "$PKG/program/storage.loom" 2>/dev/null | sed 's/^/  arm storage: /' | tee -a "$D/cell.log"
sha256sum "$PROG" 2>/dev/null | sed 's/^/  program    : /' | tee -a "$D/cell.log"

[ -f "$PKG/program/llm.loom" ] || { say "STOP $PKG has no program/llm.loom"; exit 2; }
[ -f "$DECK" ] || { say "STOP no deck $DECK"; exit 2; }
[ -f "$PROG" ] || { say "STOP no program $PROG"; exit 2; }

restore_done=""
restore_and_verify() {           # P5 + P6 — every exit path goes through here exactly once
  local done_flag=$BASE/.$LABEL.restored
  [ -n "$restore_done" ] && return 0
  [ -f "$done_flag" ] && { say "P5/P6 already done"; return 0; }
  : > "$done_flag"; restore_done=1
  local ok=1 i rok=""
  if [ -s "$D/program-backup.loom" ]; then
    rm -f "$PKG/program/llm.loom"
    cp "$D/program-backup.loom" "$PKG/program/llm.loom" || { say "P5 FATAL restore cp failed"; ok=0; }
    sha256sum "$PKG/program/llm.loom" 2>/dev/null | awk '{print $1}' > "$D/program-restored.sha"
    local got; got=$(cat "$D/program-restored.sha" 2>/dev/null)
    if [ "$got" = "$PROG_SHA" ]; then
      say "P6 arm program sha read back from the package: $got (== installed)"
    else
      say "P6 FATAL: arm program sha $got != $PROG_SHA"; ok=0
    fi
  else
    say "P5 FATAL: no backup at $D/program-backup.loom — restarting the unit anyway"; ok=0
  fi
  sudo systemctl start loom-serve-apu 2>>"$D/cell.log"
  for i in $(seq 1 180); do
    if systemctl is-active --quiet loom-serve-apu \
       && curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then rok=1; break; fi
    sleep 1
  done
  [ -n "$rok" ] || { say "P5 RESTORE FAILED (no healthy unit within 180s)"; return 1; }
  say "P5 ok (unit active and /health ok after ${i}s)"
  ls -A /etc/systemd/system/loom-serve-apu.service.d > "$D/dropin-after.txt" 2>/dev/null
  if cmp -s "$D/dropin-before.txt" "$D/dropin-after.txt"; then
    say "P6 drop-in unchanged ($(wc -c < "$D/dropin-before.txt") bytes)"
  else say "P6 WARNING drop-in CHANGED"; ok=0; fi
  say "P6 unit=$(systemctl is-active loom-serve-apu) guard=$(systemctl is-active loom-pool-guard-apu)"
  local bsha; bsha=$(timeout 30 sha256sum "$BENCH_PKG/program/llm.loom" 2>/dev/null | awk '{print $1}')
  if [ "$bsha" = "$BENCH_SHA" ]; then
    say "P6 bench program sha read back from $BENCH_PKG: $bsha (== registered $BENCH_SHA)"
  else
    say "P6 FATAL: bench program sha $bsha != registered $BENCH_SHA"; ok=0
  fi
  curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" > "$D/v1-models.json" 2>/dev/null
  if grep -q "$BENCH_ID" "$D/v1-models.json"; then
    say "P6 v1/models lists $BENCH_ID ($(grep -o '"id":"[^"]*"' "$D/v1-models.json" | tr '\n' ' '))"
  else say "P6 WARNING v1/models missing $BENCH_ID"; ok=0; fi
  if timeout 200 curl -fsS -m 180 "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H 'Content-Type: application/json' \
      -d "{\"model\":\"$BENCH_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Say exactly: night bench restored.\"}],\"max_tokens\":16,\"temperature\":0}" \
      > "$D/verify-bench-gen.json" 2> "$D/verify-bench-gen.err"; then
    say "P6 one real completion on the bench rc=0: $(head -c 200 "$D/verify-bench-gen.json")"
  else
    say "P6 VERIFY GEN FAILED rc=$?"; head -c 300 "$D/verify-bench-gen.err" | tee -a "$D/cell.log"; ok=0
  fi
  timeout 30 journalctl -k --since "@$t0" 2>/dev/null | grep -iE "amdgpu|kfd|gpu|hang|reset" \
    | tail -5 > "$D/journal-gpu.txt"
  say "P6 gpu/amdgpu/kfd journal lines since t0: $(wc -l < "$D/journal-gpu.txt")"
  [ "$ok" = 1 ] || return 1
  return 0
}
on_exit() {
  local rc=$?
  restore_and_verify || rc=1
  say "CELL $LABEL DONE total $(( $(date +%s) - t0 ))s exit=$rc"
  rm -f "$BASE/.$LABEL.restored" 2>/dev/null
  exit $rc
}
trap on_exit EXIT INT TERM

say "P0 preflight"
st=$(systemctl is-active loom-serve-apu)
[ "$st" = active ] || { say "STOP unit not active ($st)"; exit 2; }
curl -fsS -m 5 "http://127.0.0.1:$PORT/health" -o /dev/null || { say "STOP bench unhealthy"; exit 2; }
ls -A /etc/systemd/system/loom-serve-apu.service.d > "$D/dropin-before.txt" 2>/dev/null
bsha=$(timeout 30 sha256sum "$BENCH_PKG/program/llm.loom" | awk '{print $1}')
[ "$bsha" = "$BENCH_SHA" ] || { say "STOP bench program sha $bsha != registered $BENCH_SHA"; exit 2; }
say "P0 ok (unit active, /health ok, drop-in $(wc -c < "$D/dropin-before.txt") bytes, bench sha $bsha)"

say "P1 stop unit"
sudo systemctl stop loom-serve-apu 2>>"$D/cell.log"
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "STOP loom-serve survives unit stop"; exit 2; }
say "P1 ok (no loom-serve process)"

say "P1b backup $PKG/program/llm.loom -> $D/program-backup.loom, install $PROG"
cp "$PKG/program/llm.loom" "$D/program-backup.loom" || exit 2
before=$(sha256sum "$D/program-backup.loom" | awk '{print $1}')
echo "$before" > "$D/program-before.sha"
rm -f "$PKG/program/llm.loom"
cp "$PROG" "$PKG/program/llm.loom" || exit 2
installed=$(sha256sum "$PKG/program/llm.loom" | awk '{print $1}')
[ "$installed" = "$PROG_SHA" ] || { say "STOP installed sha $installed != $PROG_SHA"; exit 2; }
say "P1b ok (previous arm program $before backed up; installed $installed)"

say "P2 serve --model=$DECK --memory_bytes=$MEM (timeout ${CAP}s)"
cd "$SERVE_CWD" || exit 2
LD_LIBRARY_PATH=$SERVE_LIB nohup timeout $CAP "$SERVE" --device=$DEV --model="$DECK" \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=$MEM --listen=0.0.0.0:$PORT \
  > "$D/serve.log" 2>&1 &
TPID=$!
SPID=""
for i in $(seq 1 25); do SPID=$(pgrep -x loom-serve | head -1); [ -n "$SPID" ] && break; sleep 1; done
[ -n "$SPID" ] || { say "STOP no loom-serve process after launch"; exit 3; }
echo "$TPID $SPID" > "$D/spid"
say "P2 pid $SPID (timeout wrapper $TPID)"

reg="" i=0
while :; do
  i=$((i + 1)); t=$(( $(date +%s) - t0 ))
  [ $t -ge $CAP ] && { say "P3 cap ${CAP}s reached"; break; }
  scode=$(curl -s -m 5 -o "$D/status/s$i.json" -w '%{http_code}' "http://127.0.0.1:$PORT/v1/status" 2>/dev/null || echo 000)
  hcode=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" 2>/dev/null || echo 000)
  echo "$t $scode $hcode $(ticks "$SPID")" >> "$D/poll.tsv"
  reg=$(python3 "$BASE/status_read.py" "$D/status/s$i.json" 2>/dev/null || echo "")
  case "$reg" in failed|ready|refused) break;; esac
  kill -0 "$SPID" 2>/dev/null || { reg=process-exited; break; }
  sleep 5
done
say "P3 registration=$reg at t=$(( $(date +%s) - t0 ))s polls=$i"
[ -f "$D/status/s$i.json" ] && cp "$D/status/s$i.json" "$D/status-final.json"
case "$reg" in failed|refused)
  # L4 contract (docs/50 row 116): the terminal state's error block is pasted into the
  # cell log, not left in a status file nobody reads. This cell already breaks on
  # failed|ready|refused; the paste is the missing half of the fail-fast contract.
  python3 - "$D/status-final.json" <<'PY' || true
import json, sys
try:
    doc = json.load(open(sys.argv[1]))
except Exception as exc:
    print("error-block paste failed: %s" % exc); raise SystemExit
for m in doc.get("data", []) or []:
    loom = m.get("loom") or {}
    if (loom.get("registration") or "") in ("failed", "refused"):
        print("--- registration error block (verbatim from /v1/status) ---")
        print(json.dumps({k: loom[k] for k in ("registration", "error", "registration_error",
                      "compilation", "parameters") if k in loom}, indent=1))
        break
PY
  ;; esac
tail -60 "$D/serve.log" > "$D/serve-tail.txt" 2>/dev/null

if [ "$GEN" = 1 ] && [ "$reg" = ready ]; then
  say "P4 one short generation on the ARM (first execution of the fp4 KV kernels)"
  if timeout 240 curl -fsS -m 220 "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H 'Content-Type: application/json' \
      -d "{\"model\":\"$ARM_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with exactly: fp4 arm alive.\"}],\"max_tokens\":16,\"temperature\":0}" \
      > "$D/arm-gen.json" 2> "$D/arm-gen.err"; then
    say "P4 arm completion rc=0: $(head -c 300 "$D/arm-gen.json")"
  else
    rc=$?; say "P4 ARM GEN FAILED rc=$rc"; head -c 400 "$D/arm-gen.err" | tee -a "$D/cell.log"
    cp "$D/serve-tail.txt" "$D/serve-tail-after-gen.txt" 2>/dev/null
    tail -60 "$D/serve.log" > "$D/serve-tail.txt" 2>/dev/null
  fi
else
  say "P4 skipped generate (reg=$reg, GEN=$GEN)"
fi

kill "$SPID" 2>/dev/null; kill "$TPID" 2>/dev/null
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "P4 loom-serve lingering, kill -9"; kill -9 "$(pgrep -x loom-serve | head -1)"; sleep 2; }
exit 0
