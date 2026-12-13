#!/bin/bash
# run_window.sh — stage driver for the s4 steady-state 4-stream window (strix-play).
#
#   run_window.sh --stage pre|serve|probe|measure|restore [--rounds N] [--tag r1]
#
# pre      snapshot the CURRENT /etc/systemd/unit files byte-for-byte into $CAM/pre-units (+ shas)
# serve    serve the measured deck through the canonical tools/serve_deck.sh
#          (the registered tool, sha 77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde;
#          its own registration poll runs through windowlib/registration_poll.py, the shared
#          fail-fast poller, and it runs its own 17x23 completion probe)
# probe    steady4.py --stage probe  (streaming-shape probe + template overhead + top_p check)
# measure  steady4.py --stage measure (the rounds; writes events-*.jsonl + summary-*.json)
# restore  put the pre-run unit bytes back EXACTLY, poll the restored model to ready, re-run the
#          completion probe, restart the guard, and print the before/after unit shas
#
# Every stage is a separate invocation so each ssh call stays under its own timeout; the
# recovery line for an interrupted session is in PLAN.md §8 and is the same as the restore stage.
set -uo pipefail

CAM=${CAM:-/home/austinsr/s4-steady-20261213}
STAGE=""
ROUNDS=1
TAG=r1
while [ $# -gt 0 ]; do
  case "$1" in
    --stage)   STAGE="$2"; shift 2 ;;
    --rounds)  ROUNDS="$2"; shift 2 ;;
    --tag)     TAG="$2"; shift 2 ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done
[ -n "$STAGE" ] || { echo "usage: run_window.sh --stage pre|serve|probe|measure|restore"; exit 2; }
[ "$(hostname)" = "strix-play" ] || { echo "ABORT: not strix-play ($(hostname))"; exit 2; }
URL=${URL:-http://127.0.0.1:8402}
MEASURE_DECK=${MEASURE_DECK:-/home/austinsr/loom-decks/inkling-apu-pool64.json}
MEASURE_MODEL=${MEASURE_MODEL:-inkling-apu-pool64}
MEM=${MEM:-64gib}
LABEL=${LABEL:-s4steady-20261213}
SERVE_TOOL=$CAM/serve_deck.sh
POLL=$CAM/windowlib/registration_poll.py
for f in "$SERVE_TOOL" "$POLL" "$CAM/steady4.py"; do
  [ -f "$f" ] || { echo "ABORT: missing staged file $f"; exit 2; }
done
mkdir -p "$CAM/logs" "$CAM/records"

case "$STAGE" in
pre)
  mkdir -p "$CAM/pre-units"
  for u in loom-serve-apu.service loom-pool-guard-apu.service; do
    sudo -n cat "/etc/systemd/system/$u" > "$CAM/pre-units/$u" || { echo "ABORT: read $u"; exit 1; }
  done
  ( cd "$CAM/pre-units" && sha256sum *.service > shas )
  cat "$CAM/pre-units/shas"
  ;;

serve)
  PROBE_TIMEOUT=${PROBE_TIMEOUT:-1200} bash "$SERVE_TOOL" "$MEASURE_DECK" "$MEASURE_MODEL" \
      "$MEM" "$LABEL" 2>&1 | tee -a "$CAM/logs/serve.log"
  exit "${PIPESTATUS[0]}"
  ;;

probe)
  timeout ${PROBE_TIMEOUT:-600} python3 "$CAM/steady4.py" --url "$URL" --model "$MEASURE_MODEL" \
      --outdir "$CAM/records" --stage probe 2>&1 | tee -a "$CAM/logs/probe.log"
  exit "${PIPESTATUS[0]}"
  ;;

measure)
  timeout ${MEASURE_TIMEOUT:-900} python3 "$CAM/steady4.py" --url "$URL" --model "$MEASURE_MODEL" \
      --outdir "$CAM/records" --stage measure --tag "$TAG" --rounds "$ROUNDS" \
      2>&1 | tee -a "$CAM/logs/measure-$TAG.log"
  exit "${PIPESTATUS[0]}"
  ;;

restore)
  PRE=$CAM/pre-units
  [ -s "$PRE/shas" ] || { echo "ABORT: no pre-run unit snapshot in $PRE (run --stage pre)"; exit 2; }
  for u in loom-serve-apu.service loom-pool-guard-apu.service; do
    sudo -n cp "$PRE/$u" "/etc/systemd/system/$u" || { echo "ABORT: restore $u"; exit 1; }
    sudo -n chmod 644 "/etc/systemd/system/$u"
  done
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart loom-serve-apu || { echo "ABORT: restart loom-serve-apu"; exit 1; }
  LIVE_SHA=$(sudo -n sha256sum /etc/systemd/system/loom-serve-apu.service | awk '{print $1}')
  PRE_SHA=$(grep 'loom-serve-apu.service$' "$PRE/shas" | awk '{print $1}')
  [ "$LIVE_SHA" = "$PRE_SHA" ] || { echo "ABORT: restored unit sha $LIVE_SHA != pre-run $PRE_SHA"; exit 1; }
  # The served model id is the restored DECK's name, not the measured deck's name (an early
  # version of this stage polled the measured id after restoring the d3 deck and timed out
  # with `registration=missing` while the service was actually serving fine). Derive it from
  # the live unit's own --model= deck so the poll can never ask for the wrong id.
  DECK=$(grep -oE '^ExecStart=.*--model=[^ ]+' /etc/systemd/system/loom-serve-apu.service \
         | sed -E 's/.*--model=([^ ]+).*/\1/')
  [ -f "$DECK" ] || { echo "ABORT: restored ExecStart references missing deck $DECK"; exit 1; }
  SRV_MODEL=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['name'])" "$DECK")
  echo "restore: deck=$DECK model=$SRV_MODEL"
  timeout ${RESTORE_TIMEOUT:-900} python3 "$POLL" --url "$URL" --model "$SRV_MODEL" \
      --timeout $(( ${RESTORE_TIMEOUT:-900} - 60 )) --interval 3 || {
        echo "ABORT: restored units did not reach registration ready"; exit 1; }
  ANS=$(python3 - "$SRV_MODEL" "$URL" <<'PY'
import json,sys,urllib.request
model,url=sys.argv[1],sys.argv[2]
body={"model":model,"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(url+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
print(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
PY
) || { echo "ABORT: restore completion probe errored"; exit 1; }
  case "$ANS" in
    *391*) ;;
    *) echo "ABORT: restore probe answered '$ANS' (expected 391)"; exit 1 ;;
  esac
  sudo -n systemctl restart loom-pool-guard-apu >/dev/null 2>&1
  echo "RESTORE-OK model=$SRV_MODEL answer='391' serve_unit_sha256=$LIVE_SHA (== pre-run)"
  ( cd "$CAM" && sha256sum pre-units/*.service && systemctl is-active loom-serve-apu \
      loom-pool-guard-apu )
  ;;
*) echo "unknown stage $STAGE"; exit 2 ;;
esac
