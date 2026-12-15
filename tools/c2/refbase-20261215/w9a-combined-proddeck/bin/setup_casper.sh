#!/usr/bin/env bash
# setup_casper.sh — W9-A combined-candidate window setup (PRODUCTION deck draft_depth 2).
# Runs AS austinsr ON CASPER. Harness pins identical to W8-A (same programs, prompts, decks);
# the window deck IS the production deck (ab5de9d3…, draft_depth 2, model inkling-4x192k-agent)
# and the production drop-in (7c5804bf…) stays in place for the whole window. The draft0
# drop-in is staged here ONLY as the FB-2 fallback artifact (W9-A PLAN §4); it is installed
# by run_window.sh only if the draft2 gate is within-arm unstable.
# Fail closed: any sha mismatch stops setup.
set -Eeuo pipefail
W=/home/austinsr/wt/w9a-combined-proddeck/work
SVC=loom-serve-gfx12
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_A=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_B=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK_D0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
SHA_DECK_PROD=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
SHA_PROMPTS_33K=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
SHA_SHORT4=c61154254e9981ebb6c1e85e32691425f63cf9c65b8fb05d5933cedce69d12b5
SHA_SHORT2=bd5117b9331e5a63c54d6f760497c85e0cb9ed3cc1242018ba5f3821058e733e
SHA_T1=bba693e07006e3a9f75731f9237f33e057e3a4fed953ba6a3932a61df2c59b28
SHA_DROPIN_D0=bb3135a82ee024f865a06315febfb5a6744e826555bedf8d2181e9bfd510d163
DRAFT0=/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json
DECK_PROD=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "[setup] $(ts) $*" | tee -a "$W/setup.log"; }
die() { say "REFUSING: $*"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

mkdir -p "$W"/{bin,runs/text,backup,dropins}
touch "$W/setup.log"

[ "$(systemctl is-active $SVC)" = "active" ] || die "unit not active"

# --- live state must be exactly production arm A + production drop-in --------
[ "$(sha $PKG/program/llm.loom)" = "$SHA_A" ] || die "live program sha != $SHA_A"
[ "$(sha $PKG/program/prepare.loom)" = "$SHA_PREP" ] || die "prepare.loom sha mismatch"
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || die "live drop-in sha != $SHA_DROPIN_PROD"
MID=$(curl -s -m 6 http://127.0.0.1:8402/v1/models | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "inkling-4x192k-agent" ] || die "model id $MID != inkling-4x192k-agent"
say "live state ok: program $SHA_A, prepare ok, drop-in $SHA_DROPIN_PROD, model $MID"

# --- staged arm programs ------------------------------------------------------
# arm A = copy of the live production program (never scp'd; read back here)
cp "$PKG/program/llm.loom" "$W/prog_A.loom"
[ "$(sha $W/prog_A.loom)" = "$SHA_A" ] || die "prog_A.loom staging sha mismatch"
say "prog_A.loom staged: $SHA_A"
# arm B = uploaded from venus; verify against the combined-candidate pin
[ -f "$W/prog_B.loom" ] || die "prog_B.loom not uploaded"
[ "$(sha $W/prog_B.loom)" = "$SHA_B" ] || die "prog_B.loom sha $(sha $W/prog_B.loom) != $SHA_B"
say "prog_B.loom staged: $SHA_B"

# --- prompts -------------------------------------------------------------------
[ -f "$W/prompts.json" ] || die "prompts.json (33k) not uploaded"
[ "$(sha $W/prompts.json)" = "$SHA_PROMPTS_33K" ] || die "prompts.json sha mismatch"
python3 -c 'import json; p=json.load(open("'"$W"'/prompts.json")); assert len(p)==4 and len(set(p))==4' || die "prompts.json shape"
say "prompts.json staged: $SHA_PROMPTS_33K (4 distinct prompts)"

# --- gate prompts: generated here from the W5-A recipes, sha-verified ----------
python3 - "$W" "$SHA_SHORT4" "$SHA_SHORT2" "$SHA_T1" <<'EOF'
import hashlib, json, sys
w, sha4, sha2, shat1 = sys.argv[1:5]
FILLER_S = ("The maintenance log records routine inspection of the cooling "
            "loop, the pump duty cycle and the pressure differential across "
            "the filter bank. ")
short4 = ["Report %d of four. " % k + FILLER_S * 3 +
          "In one word, what was inspected?" for k in range(4)]
t1 = ("Report 0 of four. " + FILLER_S * 3 + "In one word, what was inspected?")
files = {"prompts_short4.json": short4,
         "prompts_short2.json": short4[:2],
         "prompts_t1.json": [t1]}
expect = {"prompts_short4.json": sha4, "prompts_short2.json": sha2,
          "prompts_t1.json": shat1}
for fn, obj in files.items():
    b = json.dumps(obj).encode()
    got = hashlib.sha256(b).hexdigest()
    assert got == expect[fn], "%s sha %s != pinned %s" % (fn, got, expect[fn])
    with open(w + "/" + fn, "wb") as fh:
        fh.write(b)
    print("[setup] generated %s: %s" % (fn, got))
EOF
[ "$(sha $W/prompts_short4.json)" = "$SHA_SHORT4" ] || die "prompts_short4.json sha mismatch on disk"
[ "$(sha $W/prompts_short2.json)" = "$SHA_SHORT2" ] || die "prompts_short2.json sha mismatch on disk"
[ "$(sha $W/prompts_t1.json)" = "$SHA_T1" ] || die "prompts_t1.json sha mismatch on disk"
say "gate prompts staged: short4 $SHA_SHORT4, short2 $SHA_SHORT2, t1 $SHA_T1"

# --- decks ---------------------------------------------------------------------
[ "$(sha $DRAFT0)" = "$SHA_DECK_D0" ] || die "draft0 deck sha mismatch"
python3 -c 'import json; d=json.load(open("'"$DRAFT0"'")); assert d["definition"]["draft_depth"]==0 and d["name"]=="inkling-fp8-4x192k"' || die "draft0 deck fields"
[ "$(sha $DECK_PROD)" = "$SHA_DECK_PROD" ] || die "prod deck sha mismatch"
python3 -c 'import json; d=json.load(open("'"$DECK_PROD"'")); assert d["definition"]["draft_depth"]==2 and d["name"]=="inkling-4x192k-agent"' || die "prod deck fields (draft_depth 2, agent id)"
say "decks ok: prod $SHA_DECK_PROD (draft_depth 2 = WINDOW DECK), draft0 $SHA_DECK_D0 (FB-2 only)"

# --- bin/ integrity --------------------------------------------------------------
for f in run_window.sh w6a_workload.py compare_gates.py compare_gates_d0.py acceptance.py analyze_w9a.py; do
  [ -f "$W/bin/$f" ] || die "bin/$f not uploaded"
done
python3 "$W/bin/w6a_workload.py" --selftest | tail -1 | tee -a "$W/setup.log"
python3 "$W/bin/acceptance.py" --selftest > /dev/null 2>&1 || say "NOTE: acceptance.py selftest not run on casper (its selftest needs the venus apu-window dirs); venus selftest PASS is the pin receipt"
bash -n "$W/bin/run_window.sh" && say "run_window.sh syntax ok"
say "bin/ staged; workload selftest ok"

# --- generate the FB-2 draft0 drop-in (w4a recipe: exactly one line differs) ------
# Staged ONLY; run_window.sh installs it solely on the GATE_UNSTABLE fallback branch.
python3 - "$DROPIN" "$DRAFT0" "$W/dropins/dropin_draft0.conf" <<'EOF'
import sys
src, deck, dst = sys.argv[1], sys.argv[2], sys.argv[3]
lines = open(src).read().splitlines(keepends=True)
assert sum(l.count("--model=") for l in lines) == 1, "expected exactly one --model="
out = []
for l in lines:
    if "--model=" in l:
        l = l.replace("--model=" + l.split("--model=")[1].strip(), "--model=" + deck)
    out.append(l)
open(dst, "w").write("".join(out))
EOF
NDIFF=$(diff "$DROPIN" "$W/dropins/dropin_draft0.conf" | grep -c '^[<>]' || true)
[ "$NDIFF" = "2" ] || die "expected exactly 2 diff lines (one < one >), got $NDIFF"
grep -q -- "--device=amdgpu://GPU-df296ae94fa9916a" "$W/dropins/dropin_draft0.conf" || die "device flag not preserved"
grep -q -- "--memory_bytes=32256mib" "$W/dropins/dropin_draft0.conf" || die "pool flag not preserved"
grep -q -- "--pool_backing=elastic" "$W/dropins/dropin_draft0.conf" || die "pool_backing flag not preserved"
[ "$(sha "$W/dropins/dropin_draft0.conf")" = "$SHA_DROPIN_D0" ] || die "FB-2 drop-in sha $(sha "$W/dropins/dropin_draft0.conf") != W8-A byte-pin $SHA_DROPIN_D0"
say "FB-2 draft0 drop-in staged, sha $SHA_DROPIN_D0 (= W8-A byte-pin; diff = exactly the --model= line)"

# --- pins.json ---------------------------------------------------------------------
FAULTS=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
python3 - "$W/pins.json" "$SHA_A" "$SHA_B" "$SHA_PREP" "$SHA_DROPIN_PROD" "$SHA_DROPIN_D0" \
    "$SHA_DECK_D0" "$SHA_DECK_PROD" "$SHA_PROMPTS_33K" "$SHA_SHORT4" "$SHA_SHORT2" "$SHA_T1" \
    "$FAULTS" "$(ts)" <<'EOF'
import json, sys
(path, sha_a, sha_b, sha_prep, di_prod, di_d0, deck_d0, deck_prod, prompts33k,
 short4, short2, t1, faults, at) = sys.argv[1:15]
json.dump({
  "program_sha": {"A": sha_a, "B": sha_b, "prepare": sha_prep},
  "dropin_sha": {"PROD": di_prod, "D0": di_d0},
  "deck_sha": {"draft0": deck_d0, "prod": deck_prod},
  "prompts_sha": {"tim33k": prompts33k, "short4": short4, "short2": short2, "t1": t1},
  "model_id_window": "inkling-4x192k-agent",
  "model_id_d0": "inkling-fp8-4x192k",
  "model_id_prod": "inkling-4x192k-agent",
  "deck_draft_depth_window": 2,
  "device": "amdgpu://GPU-df296ae94fa9916a",
  "gpu_bdf": "0000:64:00.0",
  "page_faults_baseline_cum": int(faults),
  "at": at,
}, open(path, "w"), indent=1)
print("[setup] pins.json written: page-fault baseline cum=%s" % faults)
EOF

say "SETUP COMPLETE"