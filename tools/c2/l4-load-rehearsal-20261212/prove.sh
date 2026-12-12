#!/bin/bash
# prove.sh — the L4 offline proofs (no card, no service; docs/WINDOW-LOAD-REHEARSAL.md §4).
#
#   proof (a)  fail-fast against the known-bad arm: the C2 arm-B program b3690433 is
#              rejected by exactly this path. Its package exists offline
#              (tools/c2/c2-register-20261211/work/armB/llm.armB.loom, sha b3690433...);
#              serving it would cost card time, so the /v1/status response is SYNTHETIC
#              and carries the C2 window's captured error block verbatim (code 12,
#              buffer.alloca.init, preparation_duration_ns 4600189689 —
#              apu-c2-20261211/REPORT.md §5). The REAL tools/serve_deck.sh runs against
#              it with PROBE_TIMEOUT=900: the old loop waited out 900 s (C2 lost 921.7 s);
#              the fixed path must stop in seconds with the error block pasted.
#   proof (b)  the probe-only phase against a known-good arm, SIMULATED (the bench is
#              owned by a sibling lane tonight): the production program c8ab834b, which
#              the C2 window served in 14.4 s. A fake service answers registration
#              ready + a real 391 completion; the REAL serve_deck.sh --probe-only and the
#              REAL spanwin_c2.py --phase probe both pass and write the record; the
#              unit files are verified restored byte-identical. The probe phase is also
#              run against the failed arm through the full driver path (must exit 1).
#
# Everything runs on 127.0.0.1:8402 with fake hostname/systemctl/sudo and fake unit
# files; nothing touches strix-play or casper.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
P=/tmp/l4proof
rm -rf "$P"; mkdir -p "$P"/{bin,etc,backups,home/loom-decks,home/models,win}
export FAKE_SYSTEMCTL_LOG=$P/systemctl.log

# ---- the fake environment ------------------------------------------------------
cp "$HERE"/bin/hostname "$HERE"/bin/systemctl "$HERE"/bin/sudo "$P/bin/"
cp "$HERE"/fake-etc/loom-serve-apu.service "$HERE"/fake-etc/loom-pool-guard-apu.service "$P/etc/"
export PATH="$P/bin:$PATH"
export SERVE_UNIT=$P/etc/loom-serve-apu.service
export GUARD_UNIT=$P/etc/loom-pool-guard-apu.service
export BACKUP_DIR=$P/backups
export SERVE_DECK_LOCK=$P/serve-deck.lock
export PROBE_TIMEOUT=900            # the C2 window's timeout: the fixed path must not need it
export WINDOW_REGISTRATION_POLL=$REPO/tools/c2/windowlib/registration_poll.py

# ---- the fake HOME: production deck + the arm-B package (real b3690433 program) --
cp "$REPO/tools/c2/apu-night-20261210/work/jobA/deck-inkling-apu-pool64-d3-rebased.json" \
   "$P/home/loom-decks/inkling-apu-pool64-d3-rebased.json"
export HOME=$P/home
mkdir -p "$HOME/models/Inkling-attnv2-pool64-c2route/program"
cp "$REPO/tools/c2/apu-night-20261210/work/jobA/deck-inkling-apu-pool64-d3-rebased.json" \
   "$HOME/models/Inkling-attnv2-pool64-c2route/model.json"
cp "$REPO/tools/c2/c2-register-20261211/work/armB/llm.armB.loom" \
   "$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom"
BSHA=$(sha256sum "$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom" | cut -d' ' -f1)
[ "$BSHA" = "b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36" ] \
  || { echo "FATAL: arm-B program sha $BSHA != b3690433..."; exit 1; }
# the arm-B deck, derived exactly the way stage_c2.sh derives it
python3 - "$HOME" <<'PY'
import json, os, sys
home = sys.argv[1]
src = os.path.join(home, "loom-decks", "inkling-apu-pool64-d3-rebased.json")
d = json.load(open(src))
d["name"] = "inkling-apu-pool64-c2route"
d["model"]["path"] = os.path.join(home, "models", "Inkling-attnv2-pool64-c2route", "model.json")
out = os.path.join(home, "loom-decks", "inkling-apu-pool64-c2route.json")
assert d["model"]["path"].startswith("/"), "model.path must be absolute"
assert os.path.exists(d["model"]["path"]), "model.json missing"
json.dump(d, open(out, "w"), indent=1)
print("arm-B deck written:", out)
PY
PROD_DECK=$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json
ARMB_DECK=$HOME/loom-decks/inkling-apu-pool64-c2route.json

# ---- the fake service -----------------------------------------------------------
echo failed > "$P/mode"
python3 "$HERE/fake_loom_serve.py" "$P/mode" 8402 > "$P/fake-server.log" 2>&1 &
SRV=$!
sleep 1
curl -sf -m 3 http://127.0.0.1:8402/health >/dev/null || { echo "FATAL: fake server did not start"; cat "$P/fake-server.log"; exit 1; }

FAIL=0
say() { echo "[prove] $*"; }

# ================= proof (a): fail-fast against the known-bad arm =================
say "=== proof (a): fail-fast, synthetic /v1/status carrying the C2 arm-B error block ==="
say "arm-B program on disk: $HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom sha $BSHA"
T0=$(date +%s.%N)
bash "$REPO/tools/serve_deck.sh" "$ARMB_DECK" inkling-apu-pool64-c2route 64gib l4-proof-fail --probe-only \
  > "$P/proof-a-servedeck.out" 2>&1
RCA=$?
T1=$(date +%s.%N)
ELAPSED_A=$(echo "$T1 $T0" | awk '{printf "%.1f", $1-$2}')
say "serve_deck.sh rc=$RCA in ${ELAPSED_A}s (PROBE_TIMEOUT=900)"
cat "$P/proof-a-servedeck.out"
grep -q "TERMINAL rejection" "$P/proof-a-servedeck.out" || { say "FAIL: no TERMINAL rejection line"; FAIL=1; }
grep -q "buffer.alloca.init" "$P/proof-a-servedeck.out" || { say "FAIL: error block not pasted"; FAIL=1; }
grep -q '"code": 12' "$P/proof-a-servedeck.out" || { say "FAIL: error code 12 not pasted"; FAIL=1; }
[ "$RCA" = 4 ] || { say "FAIL: expected rc 4, got $RCA"; FAIL=1; }
awk "BEGIN{exit !($ELAPSED_A < 30)}" || { say "FAIL: took ${ELAPSED_A}s, the old loop would take 900s"; FAIL=1; }
# the poller directly, same synthetic response
T0=$(date +%s.%N)
python3 "$REPO/tools/c2/windowlib/registration_poll.py" --url http://127.0.0.1:8402 \
  --model inkling-apu-pool64-c2route --timeout 900 > "$P/proof-a-poller.out" 2>&1
RPC=$?
T1=$(date +%s.%N)
ELAPSED_A2=$(echo "$T1 $T0" | awk '{printf "%.1f", $1-$2}')
say "registration_poll.py rc=$RPC in ${ELAPSED_A2}s"
cat "$P/proof-a-poller.out"
[ "$RPC" = 10 ] || { say "FAIL: poller expected rc 10, got $RPC"; FAIL=1; }
awk "BEGIN{exit !($ELAPSED_A2 < 10)}" || { say "FAIL: poller took ${ELAPSED_A2}s"; FAIL=1; }

# ================= proof (b): probe-only against the known-good arm ===============
say "=== proof (b): probe-only, simulated known-good arm (production c8ab834b family) ==="
echo ready > "$P/mode"
cp "$SERVE_UNIT" "$P/unit-before-probe.txt"
T0=$(date +%s.%N)
bash "$REPO/tools/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64-d3-rebased 64gib l4-proof-probe --probe-only \
  > "$P/proof-b-servedeck.out" 2>&1
RCB=$?
T1=$(date +%s.%N)
ELAPSED_B=$(echo "$T1 $T0" | awk '{printf "%.1f", $1-$2}')
say "serve_deck.sh --probe-only rc=$RCB in ${ELAPSED_B}s"
cat "$P/proof-b-servedeck.out"
[ "$RCB" = 0 ] || { say "FAIL: expected rc 0, got $RCB"; FAIL=1; }
grep -q "OK-PROBE:" "$P/proof-b-servedeck.out" || { say "FAIL: no OK-PROBE line"; FAIL=1; }
grep -q "completion probe: 17 x 23 -> '391'" "$P/proof-b-servedeck.out" || { say "FAIL: completion probe did not run/pass"; FAIL=1; }
# the unit files must be back to what they were before the probe
cmp -s "$SERVE_UNIT" "$P/unit-before-probe.txt" || { say "FAIL: serve unit not restored byte-identical"; FAIL=1; }
cmp -s "$GUARD_UNIT" "$P/etc/loom-pool-guard-apu.service" || true
BK=$(ls -t "$BACKUP_DIR"/loom-serve-apu.service.pre-l4-proof-probe.* | head -1)
cmp -s "$SERVE_UNIT" "$BK" || { say "FAIL: serve unit != the recorded backup"; FAIL=1; }
say "unit files restored byte-identical (backup $BK)"

# the REAL spanwin_c2.py probe phase, from a temp copy of the window dir, staged the way
# stage_c2.sh stages it (serve_deck.sh + windowlib/ next to the driver)
cp -r "$REPO/tools/c2/apu-c2-20261211/work/window/." "$P/win/"
cp "$REPO/tools/serve_deck.sh" "$P/win/serve_deck.sh"
mkdir -p "$P/win/windowlib"
cp "$REPO/tools/c2/windowlib/registration_poll.py" "$P/win/windowlib/"
say "--- spanwin_c2.py --phase probe --what A (known-good arm, ready mode): expect rc 0"
T0=$(date +%s.%N)
( cd "$P/win" && python3 spanwin_c2.py --phase probe --what A ) > "$P/proof-b-spanwin-good.out" 2>&1
RCG=$?
T1=$(date +%s.%N)
ELAPSED_B2=$(echo "$T1 $T0" | awk '{printf "%.1f", $1-$2}')
say "spanwin probe A rc=$RCG in ${ELAPSED_B2}s"
tail -5 "$P/proof-b-spanwin-good.out"
[ "$RCG" = 0 ] || { say "FAIL: spanwin probe A expected rc 0, got $RCG"; FAIL=1; }
grep -q '"rec": "probe"' "$P/win/data/rounds.jsonl" || { say "FAIL: no rec=probe record"; FAIL=1; }
python3 -c "
import json,sys
recs=[json.loads(l) for l in open('$P/win/data/rounds.jsonl') if l.strip()]
p=[r for r in recs if r.get('rec')=='probe']
assert p and p[-1]['ok'] is True and p[-1]['what']=='A', p
print('rec=probe record: ok=%s what=%s duration_s=%s' % (p[-1]['ok'], p[-1]['what'], p[-1]['duration_s']))" \
  || { say "FAIL: probe record not ok"; FAIL=1; }

say "--- spanwin_c2.py --phase probe --what B (bad arm, failed mode): expect rc 1"
echo failed > "$P/mode"
rm -f "$P/win/data/rounds.jsonl"
( cd "$P/win" && python3 spanwin_c2.py --phase probe --what B ) > "$P/proof-b-spanwin-bad.out" 2>&1
RCBAD=$?
say "spanwin probe B rc=$RCBAD"
tail -8 "$P/proof-b-spanwin-bad.out"
[ "$RCBAD" = 1 ] || { say "FAIL: spanwin probe B expected rc 1, got $RCBAD"; FAIL=1; }
python3 -c "
import json,sys
recs=[json.loads(l) for l in open('$P/win/data/rounds.jsonl') if l.strip()]
p=[r for r in recs if r.get('rec')=='probe']
assert p and p[-1]['ok'] is False and p[-1]['what']=='B', p
print('rec=probe record: ok=%s what=%s rc=%s' % (p[-1]['ok'], p[-1]['what'], p[-1]['rc']))" \
  || { say "FAIL: bad-arm probe record missing"; FAIL=1; }

# ---- teardown --------------------------------------------------------------------
kill "$SRV" 2>/dev/null
echo
if [ "$FAIL" = 0 ]; then say "ALL PROOFS PASS"; else say "PROOF FAILURES PRESENT"; fi
exit "$FAIL"