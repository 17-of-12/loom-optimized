#!/usr/bin/env bash
# run_phase_p.sh — W17-A optional phase P (PLAN §4): profiling-vs-non-profiling
# check of the 45-67 ms drafted-step gap, on the CURRENT program 534f6e73,
# arm-A deck, profwin workload shape (4x33k, max_new 16). Runs AS austinsr ON
# CASPER. Self-contained: its own restore trap leaves production untouched
# (10-variant.conf never modified; 99-profile.conf added then removed).
# Conditions to run (checked by the lane, PLAN §4): timing phase complete, no
# falsifier, >= 60 min under cap, clean card — all held at 18:12Z.
set -Eeuo pipefail
W=/home/austinsr/wt/w17a-draft-ab/work
BIN=$W/bin
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
PROF_DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf
BUNDLE=$W/prof/step.irpf
SHA_PROG=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
MODEL=inkling-4x192k-agent
LOG=$W/phase_p.log
mkdir -p "$W/prof" "$W/runs/text"
touch "$LOG"
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
PROF_ACTIVE=0

wait_ready() {
  local i r st
  for i in $(seq 1 90); do
    st=$(systemctl is-active "$SVC" 2>/dev/null || echo unknown)
    if [ "$st" = "failed" ] || [ "$st" = "inactive" ]; then
      mark "state $st during wait"
      return 1
    fi
    r=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?")
    if [ "$r" = "ready" ]; then mark "ready after $((i * 10))s"; return 0; fi
    sleep 10
  done
  return 1
}

restore() {
  local rc=$?
  trap - EXIT
  mark "phase-P trap: rc=$rc"
  if [ "$PROF_ACTIVE" = "1" ]; then
    sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
    sleep 2
    sudo -n rm -f "$PROF_DROPIN"
    PROF_ACTIVE=0
    sudo -n systemctl daemon-reload
    sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
    sudo -n systemctl start "$SVC" || true
    wait_ready || mark "RESTORE WARN: not ready"
  fi
  # final production verification (independent of rc)
  mark "phase-P final state: unit=$(systemctl is-active $SVC) program=$(sha $PKG/program/llm.loom) dropin=$(sha $DROPIN) prof_dropin_exists=$([ -e "$PROF_DROPIN" ] && echo yes || echo no)"
  [ "$(sha $PKG/program/llm.loom)" = "$SHA_PROG" ] || mark "RESTORE FAIL: program sha"
  [ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || mark "RESTORE FAIL: drop-in sha"
  [ ! -e "$PROF_DROPIN" ] || mark "RESTORE FAIL: 99-profile.conf still present"
  exit "$rc"
}
trap restore EXIT

mark "PREFLIGHT"
[ "$(systemctl is-active $SVC)" = "active" ] || { mark "REFUSING: unit not active"; exit 1; }
[ "$(sha $PKG/program/llm.loom)" = "$SHA_PROG" ] || { mark "REFUSING: program sha"; exit 1; }
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || { mark "REFUSING: drop-in sha"; exit 1; }
[ ! -e "$PROF_DROPIN" ] || { mark "REFUSING: 99-profile.conf already present"; exit 1; }
[ "$(sha $W/prompts.json)" = "$SHA_PROMPTS" ] || { mark "REFUSING: prompts sha"; exit 1; }
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "$MODEL" ] || { mark "REFUSING: model id $MID"; exit 1; }
mark "preflight ok"

run_workload() # <label> <max_new>
{
  local label=$1 mn=$2 t0 t1
  t0=$(date +%s)
  timeout 900 python3 "$BIN/w6a_workload.py" "$label" --model "$MODEL" \
    --prompts "$W/prompts.json" --expect-sha "$SHA_PROMPTS" --nsess 4 \
    --max-new "$mn" --temperature 0.0 --seed 7 \
    --text-dir "$W/runs/text" --out "$W/runs/$label.summary.json" \
    > "$W/runs/$label.stdout" 2>&1 || { mark "workload $label FAILED rc=$?"; return 1; }
  t1=$(date +%s)
  mark "workload $label done wall=$((t1 - t0))s: $(python3 -c "import json; s=json.load(open('$W/runs/$label.summary.json')); print('wall_s', s['wall_s'], 'dsum', s['decode_time_sum'], 'agg', s['aggregate_tok_s'])")"
}

# ---- P1: profiled instance ----------------------------------------------------
mark "P1: installing 99-profile.conf (production ExecStart + profiling flags)"
PROD_LINE=$(grep -m1 '^ExecStart=/opt/loom' "$DROPIN")
cat > /tmp/w17a_99profile.conf <<CONF
[Service]
ExecStart=
ExecStart=${PROD_LINE#ExecStart=} --device_profiling_mode=dispatch-events --device_profiling_output=$BUNDLE --device_profiling_flush_interval_ms=100
CONF
sudo -n cp /tmp/w17a_99profile.conf "$PROF_DROPIN"
PROF_ACTIVE=1
sudo -n systemctl daemon-reload
sudo -n systemctl stop "$SVC" || true
sleep 2
sudo -n systemctl reset-failed "$SVC" || true
rm -f "$BUNDLE"
sudo -n systemctl start "$SVC"
wait_ready || { mark "REFUSING: profiled instance not ready"; exit 1; }
MIDP=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MIDP" = "$MODEL" ] || { mark "REFUSING: profiled model id $MIDP"; exit 1; }
mark "profiled instance ready"
run_workload p1_prof 16
mark "stopping profiled instance to flush bundle"
sudo -n systemctl stop "$SVC" || true
sleep 3
if [ -f "$BUNDLE" ]; then
  mark "bundle: $(ls -la $BUNDLE | awk '{print $5}') bytes sha $(sha $BUNDLE)"
  BUNDLE_SHA=$(sha $BUNDLE); BUNDLE_BYTES=$(stat -c %s "$BUNDLE")
else
  mark "NO BUNDLE"
  BUNDLE_SHA=""; BUNDLE_BYTES=0
fi
# remove the profiling drop-in, back to production instance
sudo -n rm -f "$PROF_DROPIN"
PROF_ACTIVE=0
sudo -n systemctl daemon-reload
sudo -n systemctl reset-failed "$SVC" || true
sudo -n systemctl start "$SVC"
wait_ready || { mark "REFUSING: plain instance not ready"; exit 1; }
MIDQ=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MIDQ" = "$MODEL" ] || { mark "REFUSING: plain model id $MIDQ"; exit 1; }
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || { mark "REFUSING: drop-in sha changed"; exit 1; }
mark "plain instance ready (production drop-in)"

# ---- P2: plain (non-profiled) instance, same workload -------------------------
run_workload p2_plain 16

python3 - "$W/runs/p1_prof.summary.json" "$W/runs/p2_plain.summary.json" \
    "$BUNDLE_SHA" "$BUNDLE_BYTES" "$W/phase_p_receipt.json" "$(ts)" <<'EOF'
import json, sys
p1p, p2p, bsha, bbytes, out, now = sys.argv[1:7]
s1 = json.load(open(p1p)); s2 = json.load(open(p2p))
r = {
  "at": now,
  "workload": "4x33k prompts (sha 9beebe04), max_new 16, T=0 seed 7, arm-A deck (draft_depth 2)",
  "p1_profiled": {"wall_s": s1["wall_s"], "decode_time_sum": s1["decode_time_sum"],
                  "aggregate_tok_s": s1["aggregate_tok_s"],
                  "per_session_ttft": [row["ttft"] for row in s1["rows"]],
                  "bundle_sha": bsha or None, "bundle_bytes": int(bbytes)},
  "p2_plain": {"wall_s": s2["wall_s"], "decode_time_sum": s2["decode_time_sum"],
               "aggregate_tok_s": s2["aggregate_tok_s"],
               "per_session_ttft": [row["ttft"] for row in s2["rows"]]},
  "wall_delta_p1_minus_p2_s": round(s1["wall_s"] - s2["wall_s"], 1),
}
json.dump(r, open(out, "w"), indent=1)
print("phase-P receipt written:", out)
print(json.dumps(r, indent=1))
EOF
mark "PHASE P COMPLETE"