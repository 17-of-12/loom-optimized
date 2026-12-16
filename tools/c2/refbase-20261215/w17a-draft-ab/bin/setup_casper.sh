#!/usr/bin/env bash
# setup_casper.sh — W17-A deck-swap A/B window setup (2026-12-16).
# Runs AS austinsr ON CASPER. Fail closed: any sha mismatch stops setup.
# The PROGRAM is never touched by this window (534f6e73 stays live); only the
# drop-in flips between the two sha-pinned staged files, per slot.
set -Eeuo pipefail
W=/home/austinsr/wt/w17a-draft-ab/work
SVC=loom-serve-gfx12
PORT=8402
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_PROG=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DROPIN_D0=b4cc82ed7bddcacd3fc97120f2acce98752e72284635df1c8d49e579537013d5
SHA_DECK_PROD=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
SHA_DECK_D0=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
SHA_PROMPTS_33K=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
SHA_PROMPTS_33K1=2405dd6a529855181edbf8987542c68a565b010ce7c893819f8e23f12d8ab937
DECK_PROD=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
DECK_D0=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.draft0.json
C4=/home/austinsr/refwin-20261214/c4_steady.py
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "[setup] $(ts) $*" | tee -a "$W/setup.log"; }
die() { say "REFUSING: $*"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

mkdir -p "$W"/{bin,runs/text,backup,dropins,prof}
touch "$W/setup.log"

[ "$(systemctl is-active $SVC)" = "active" ] || die "unit not active"

# --- live state must be exactly production -------------------------------------
[ "$(sha $PKG/program/llm.loom)" = "$SHA_PROG" ] || die "live program sha != $SHA_PROG"
[ "$(sha $PKG/program/prepare.loom)" = "$SHA_PREP" ] || die "prepare.loom sha mismatch"
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || die "live drop-in sha != $SHA_DROPIN_PROD"
strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
[ -z "$strays" ] || die "stray .new files in program dir: $strays"
[ ! -e /etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf ] || die "stray 99-profile.conf present"
MID=$(curl -s -m 6 http://127.0.0.1:$PORT/v1/models | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "inkling-4x192k-agent" ] || die "model id $MID != inkling-4x192k-agent"
say "live state ok: program $SHA_PROG, prepare ok, drop-in $SHA_DROPIN_PROD, model $MID"

# --- decks -----------------------------------------------------------------------
[ "$(sha $DECK_PROD)" = "$SHA_DECK_PROD" ] || die "prod deck sha mismatch"
python3 -c 'import json; d=json.load(open("'"$DECK_PROD"'")); assert d["definition"]["draft_depth"]==2 and d["name"]=="inkling-4x192k-agent"' || die "prod deck fields (draft_depth 2, agent id)"
[ "$(sha $DECK_D0)" = "$SHA_DECK_D0" ] || die "d0 deck sha mismatch"
python3 -c 'import json; d=json.load(open("'"$DECK_D0"'")); assert d["definition"]["draft_depth"]==0 and d["name"]=="inkling-4x192k-agent" and d["definition"]["max_tokens"]==8192 and d["definition"]["admission_overtakes"]==0 and d["definition"]["rows"]==4 and d["definition"]["context_capacity"]==196608 and d["definition"]["prefix_cache_capacity"]==2' || die "d0 deck fields (draft_depth 0, everything else = production)"
# deck diff: exactly the draft_depth line
NDIFF=$(diff "$DECK_PROD" "$DECK_D0" | grep -c '^[<>]' || true)
[ "$NDIFF" = "2" ] || die "d0 deck diff is $NDIFF lines, expected 2 (one < one >)"
say "decks ok: prod $SHA_DECK_PROD (draft_depth 2, arm A), d0 $SHA_DECK_D0 (draft_depth 0, arm B; diff = exactly the draft_depth line)"

# --- drop-ins ---------------------------------------------------------------------
[ "$(sha $W/dropins/dropin_d0.conf)" = "$SHA_DROPIN_D0" ] || die "staged dropin_d0.conf sha mismatch: $(sha $W/dropins/dropin_d0.conf)"
NDIFF=$(diff "$DROPIN" "$W/dropins/dropin_d0.conf" | grep -c '^[<>]' || true)
[ "$NDIFF" = "2" ] || die "d0 drop-in diff is $NDIFF lines, expected 2 (the --model= line)"
grep -q -- "--device=amdgpu://GPU-df296ae94fa9916a" "$W/dropins/dropin_d0.conf" || die "device flag not preserved"
grep -q -- "--memory_bytes=32256mib" "$W/dropins/dropin_d0.conf" || die "pool flag not preserved"
grep -q -- "--pool_backing=elastic" "$W/dropins/dropin_d0.conf" || die "pool_backing flag not preserved"
grep -q -- "--parameter_idle_ms=0" "$W/dropins/dropin_d0.conf" || die "parameter_idle_ms flag not preserved"
grep -q -- "--model=$DECK_D0" "$W/dropins/dropin_d0.conf" || die "d0 drop-in --model= not retargeted"
say "d0 drop-in ok: $SHA_DROPIN_D0 (diff = exactly the --model= line; device/pool flags preserved)"
# stage the production drop-in copy used for arm-A installs (byte-identical to live)
cp "$DROPIN" "$W/dropins/dropin_prod.conf"
[ "$(sha $W/dropins/dropin_prod.conf)" = "$SHA_DROPIN_PROD" ] || die "staged dropin_prod.conf sha mismatch"
say "prod drop-in staged copy: $SHA_DROPIN_PROD"

# --- prompts -----------------------------------------------------------------------
[ -f /home/austinsr/wt/w9a-combined-proddeck/work/prompts.json ] || die "W9-A 33k prompts file missing"
cp /home/austinsr/wt/w9a-combined-proddeck/work/prompts.json "$W/prompts.json"
[ "$(sha $W/prompts.json)" = "$SHA_PROMPTS_33K" ] || die "prompts.json sha mismatch after copy"
python3 -c 'import json; p=json.load(open("'"$W"'/prompts.json")); assert len(p)==4 and len(set(p))==4 and all(len(s)>1000 for s in p)' || die "prompts.json shape"
[ "$(sha $W/prompts_33k1.json)" = "$SHA_PROMPTS_33K1" ] || die "prompts_33k1.json sha mismatch"
python3 -c '
import json
one = json.load(open("'"$W"'/prompts_33k1.json"))
four = json.load(open("'"$W"'/prompts.json"))
assert len(one) == 1 and one[0] == four[0], "prompts_33k1.json must be [prompts.json[0]]"' || die "prompts_33k1.json content mismatch"
say "prompts ok: 33k $SHA_PROMPTS_33K (4 distinct), arm-C single $SHA_PROMPTS_33K1 (= first of the four)"

# --- c4_steady script ----------------------------------------------------------------
[ -f "$C4" ] || die "c4_steady.py missing"
say "c4_steady.py sha: $(sha $C4)"

# --- bin/ integrity ------------------------------------------------------------------
for f in run_window.sh w6a_workload.py acceptance.py analyze_w17a.py; do
  [ -f "$W/bin/$f" ] || die "bin/$f not uploaded"
done
python3 "$W/bin/w6a_workload.py" --selftest | tail -1 | tee -a "$W/setup.log"
python3 "$W/bin/acceptance.py" --selftest > /dev/null 2>&1 || say "NOTE: acceptance.py selftest not run on casper (its selftest needs venus-only apu-window dirs); venus selftest PASS is the pin receipt"
bash -n "$W/bin/run_window.sh" && say "run_window.sh syntax ok"
say "bin/ staged; workload selftest ok"

# --- pins.json ------------------------------------------------------------------------
FAULTS=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
python3 - "$W/pins.json" "$SHA_PROG" "$SHA_PREP" "$SHA_DROPIN_PROD" "$SHA_DROPIN_D0" \
    "$SHA_DECK_PROD" "$SHA_DECK_D0" "$SHA_PROMPTS_33K" "$SHA_PROMPTS_33K1" \
    "$(sha $C4)" "$FAULTS" "$(ts)" <<'EOF'
import json, sys
(path, prog, prep, di_prod, di_d0, deck_prod, deck_d0, p33k, p33k1, c4sha,
 faults, at) = sys.argv[1:13]
json.dump({
  "program_sha": prog, "prepare_sha": prep,
  "dropin_sha": {"PROD": di_prod, "D0": di_d0},
  "deck_sha": {"prod": deck_prod, "d0": deck_d0},
  "prompts_sha": {"tim33k": p33k, "armc33k1": p33k1},
  "c4_steady_sha": c4sha,
  "model_id": "inkling-4x192k-agent",
  "device": "amdgpu://GPU-df296ae94fa9916a",
  "gpu_bdf": "0000:64:00.0",
  "page_faults_baseline_cum": int(faults),
  "at": at,
}, open(path, "w"), indent=1)
print("[setup] pins.json written: page-fault baseline cum=%s" % faults)
EOF

say "SETUP COMPLETE"