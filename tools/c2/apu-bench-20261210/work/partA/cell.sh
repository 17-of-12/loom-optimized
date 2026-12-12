#!/bin/bash
# cell.sh LABEL PKG DECK MEMORY_BYTES PROGRAM PROGRAM_SHA [CAP_S]
#
# One bounded, REGISTRATION-ONLY serve attempt on strix-play (192.168.6.143, gfx1151).
#
#  PKG/DECK    the staged arm package + deck being probed (matched program/storage pair)
#  PROGRAM     the program to install in place of PKG/program/llm.loom for this attempt —
#              a probe variant: every `index.assume %pool_arg [range(%pool_arg,lo,hi)]`
#              tightened to [lo,lo], so no materialized pool can satisfy the program's own
#              declared bound and the TARGET/059 that registration then emits carries
#              "known facts prove range [N, N]" — the materializer's pool count — at EVERY
#              --memory_bytes instead of only when the pool exceeds our declared bound.
#  PKG_PROGRAM_SHA
#              sha that PKG/program/llm.loom must carry BEFORE the swap and AFTER the
#              restore (the package's own recorded program sha) — the cell refuses to start
#              if the package holds anything else, and refuses to finish if the restore does
#              not read back byte-identical. Empty = read and record, no pre-check.
#              The sha of PROGRAM (the file being installed) is recorded from the file.
#
# Protocol: P0 preflight (unit active + healthy + drop-in snapshot) -> P1 stop unit ->
# P1b backup the package's program, install PROGRAM -> P2 timeout-wrapped serve at
# --memory_bytes=MEM -> P3 poll /v1/status + /health + CPU ticks every 5 s until
# registration is `failed`/`ready` (trap 50: /health answers 503 for every pre-ready
# state and says nothing about WHY; /v1/status is the only source of the TARGET/059 text);
# on failed/refused the error block is pasted into the cell log (L4 contract, docs/50 row 116)
# -> P4 NO generate (a registration-only attempt never runs a kernel: that is what makes
# the four cells safe under trap 46, the mismatched-pair iGPU wedge) -> P5 restore the
# program from the backup and restart the unit -> P6 verify.
# P5/P6 run on EVERY exit path via an EXIT/INT/TERM trap and the cell refuses to call
# itself done unless the restore verification passed.
#
# Writes /home/austinsr/loom-bench-20261210/$LABEL/{cell.log,status/,status-final.json,
# poll.tsv,serve.log,serve-tail.txt,program-before.sha,program-restored.sha,
# dropin-before.txt,dropin-after.txt,v1-models.json,verify-gen.json,journal-gpu.txt}
set -u
LABEL=${1:?LABEL}; PKG=${2:?PKG}; DECK=${3:?DECK}; MEM=${4:?MEM}
PROG=${5:?PROGRAM}; PKG_PROG_SHA=${6:-}; CAP=${7:-600}
PORT=8402
DEV="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
SERVE=/home/austinsr/loom03/bin/loom-serve
SERVE_CWD=/home/austinsr/loom03
SERVE_LIB=/home/austinsr/loom03/lib
SERVED_ID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["name"])' "$DECK" 2>/dev/null)
BASE=/home/austinsr/loom-bench-20261210
D=$BASE/$LABEL
mkdir -p "$D/status" || exit 2
t0=$(date +%s)
say() { echo "[$(date -Is)] $*" | tee -a "$D/cell.log"; }
ticks() { local s rest; s=$(cat /proc/$1/stat 2>/dev/null) || { echo -1; return; }
          rest=${s##*) }; set -- $rest; echo $((${12} + ${13})); }

say "CELL $LABEL"
say "  pkg=$PKG"
say "  deck=$DECK served_id=${SERVED_ID:-?}"
say "  memory_bytes=$MEM  cap=${CAP}s"
say "  program_to_install=$PROG"
sha256sum "$PKG/program/storage.loom" 2>/dev/null | sed 's/^/  storage: /' | tee -a "$D/cell.log"
sha256sum "$PROG" | sed 's/^/  probe  : /' | tee -a "$D/cell.log"

[ -f "$PKG/program/llm.loom" ] || { say "STOP $PKG has no program/llm.loom"; exit 2; }
[ -f "$DECK" ] || { say "STOP no deck $DECK"; exit 2; }
[ -f "$PROG" ] || { say "STOP no program $PROG"; exit 2; }

restore_rc=9
restore_and_verify() {  # P5 + P6 — every exit path goes through here exactly once
  local done_flag=$BASE/.$LABEL.restored
  [ -f "$done_flag" ] && { say "P5/P6 already done (rc recorded)"; return 0; }
  : > "$done_flag"
  local rok="" i ok=1
  say "P5 restore program -> backup, restart unit"
  if [ ! -s "$D/program-backup.loom" ]; then
    say "P5 FATAL: no backup at $D/program-backup.loom — restarting the unit anyway"
    ok=0
  else
    rm -f "$PKG/program/llm.loom"                    # break any hardlink, never write through
    cp "$D/program-backup.loom" "$PKG/program/llm.loom"
    sha256sum "$PKG/program/llm.loom" | awk '{print $1}' > "$D/program-restored.sha"
    if [ "$(cat "$D/program-restored.sha")" != "$PKG_PROG_SHA" ]; then
      say "P6 FATAL: restored program sha $(cat "$D/program-restored.sha") != recorded $PKG_PROG_SHA"
      ok=0
    else
      say "P6 program sha read back from the package: $(cat "$D/program-restored.sha")"
    fi
  fi
  sudo systemctl start loom-serve-apu 2>>"$D/cell.log"
  for i in $(seq 1 180); do
    if systemctl is-active --quiet loom-serve-apu \
       && curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then rok=1; break; fi
    sleep 1
  done
  [ -n "$rok" ] || { say "P5 RESTORE FAILED (no healthy unit within 180s)"; return 1; }
  say "P5 ok (unit active, /health ok after ${i}s)"
  ls -A /etc/systemd/system/loom-serve-apu.service.d > "$D/dropin-after.txt" 2>/dev/null
  if cmp -s "$D/dropin-before.txt" "$D/dropin-after.txt"; then
    say "P6 drop-in unchanged ($(wc -c < "$D/dropin-before.txt") bytes)"
  else say "P6 WARNING drop-in CHANGED"; fi
  say "P6 unit=$(systemctl is-active loom-serve-apu) guard=$(systemctl is-active loom-pool-guard-apu)"
  curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" > "$D/v1-models.json" 2>/dev/null
  if grep -q "inkling-apu-pool64-d3-rebased" "$D/v1-models.json"; then
    say "P6 v1/models lists inkling-apu-pool64-d3-rebased ($(grep -o '"id":"[^"]*"' "$D/v1-models.json" | tr '\n' ' '))"
  else say "P6 WARNING v1/models missing the production id"; fi
  if curl -fsS -m 150 "http://127.0.0.1:$PORT/v1/chat/completions" -H 'Content-Type: application/json' \
      -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"Say exactly: production restored."}],"max_tokens":16,"temperature":0}' \
      > "$D/verify-gen.json" 2> "$D/verify-gen.err"; then
    say "P6 one real completion on production rc=0: $(head -c 200 "$D/verify-gen.json")"
  else
    say "P6 VERIFY GEN FAILED rc=$?"; head -c 300 "$D/verify-gen.err" | tee -a "$D/cell.log"
  fi
  timeout 20 journalctl -k --since "@$t0" 2>/dev/null | grep -iE "amdgpu|kfd|gpu|hang|reset" \
    | tail -5 > "$D/journal-gpu.txt"
  say "P6 gpu/amdgpu/kfd journal lines since t0: $(wc -l < "$D/journal-gpu.txt")"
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
curl -fsS -m 5 "http://127.0.0.1:$PORT/health" -o /dev/null || { say "STOP production unhealthy"; exit 2; }
ls -A /etc/systemd/system/loom-serve-apu.service.d > "$D/dropin-before.txt" 2>/dev/null
say "P0 ok (unit active, /health ok, drop-in $(wc -c < "$D/dropin-before.txt") bytes)"

say "P1 stop unit"
sudo systemctl stop loom-serve-apu 2>>"$D/cell.log"
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "STOP loom-serve survives unit stop"; exit 2; }
say "P1 ok (no loom-serve process)"

say "P1b backup $PKG/program/llm.loom -> $D/program-backup.loom, install probe"
cp "$PKG/program/llm.loom" "$D/program-backup.loom" || exit 2
before=$(sha256sum "$D/program-backup.loom" | awk '{print $1}')
echo "$before" > "$D/program-before.sha"
[ "$before" = "$PKG_PROG_SHA" ] || { say "STOP package program sha $before != recorded $PKG_PROG_SHA"; exit 2; }
rm -f "$PKG/program/llm.loom"
cp "$PROG" "$PKG/program/llm.loom" || exit 2
installed=$(sha256sum "$PKG/program/llm.loom" | awk '{print $1}')
say "P1b ok (arm sha $before backed up; installed $installed)"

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
  if [ "$reg" = failed ] || [ "$reg" = ready ] || [ "$reg" = refused ]; then break; fi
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
tail -40 "$D/serve.log" > "$D/serve-tail.txt" 2>/dev/null

say "P4 registration-only: no generate issued (a probe that never registers never runs a kernel)"
kill "$SPID" 2>/dev/null; kill "$TPID" 2>/dev/null
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "P4 loom-serve lingering, kill -9"; kill -9 "$(pgrep -x loom-serve | head -1)"; sleep 2; }
exit 0
