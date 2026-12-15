#!/usr/bin/env bash
# setup_casper.sh — W5-A window setup. Runs AS austinsr ON CASPER.
# Stages programs, prompts and bin/ under $W, generates the draft0 drop-in
# from the sha-verified production drop-in (w4a recipe), writes pins.json.
# Fail closed: any sha mismatch stops the setup.
set -Eeuo pipefail
W=/home/austinsr/wt/w5a-gemvgroup/work
SVC=loom-serve-gfx12
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_A=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_B=3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK_D0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
SHA_DECK_PROD=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
SHA_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c
DRAFT0=/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json
DECK_PROD=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "[setup] $(ts) $*" | tee -a "$W/setup.log"; }
die() { say "REFUSING: $*"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

mkdir -p "$W"/{bin,runs/text,backup,dropins}
touch "$W/setup.log"

[ "$(systemctl is-active $SVC)" = "active" ] || die "unit not active"

# --- live state must be exactly production arm A -----------------------------
[ "$(sha $PKG/program/llm.loom)" = "$SHA_A" ] || die "live program sha != $SHA_A"
[ "$(sha $PKG/program/prepare.loom)" = "$SHA_PREP" ] || die "prepare.loom sha mismatch"
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || die "live drop-in sha != $SHA_DROPIN_PROD"
say "live state ok: program $SHA_A, prepare ok, drop-in $SHA_DROPIN_PROD"

# --- staged arm programs ------------------------------------------------------
# arm A = copy of the live production program (never scp'd; read back here)
cp "$PKG/program/llm.loom" "$W/prog_A.loom"
[ "$(sha $W/prog_A.loom)" = "$SHA_A" ] || die "prog_A.loom staging sha mismatch"
say "prog_A.loom staged: $SHA_A"
# arm B = uploaded from venus; verify against the W4-B artifact pin
[ -f "$W/prog_B.loom" ] || die "prog_B.loom not uploaded"
[ "$(sha $W/prog_B.loom)" = "$SHA_B" ] || die "prog_B.loom sha $(sha $W/prog_B.loom) != $SHA_B"
say "prog_B.loom staged: $SHA_B"

# --- prompts -------------------------------------------------------------------
[ -f "$W/prompts.json" ] || die "prompts.json not uploaded"
[ "$(sha $W/prompts.json)" = "$SHA_PROMPTS" ] || die "prompts.json sha mismatch"
python3 -c 'import json; p=json.load(open("'"$W"'/prompts.json")); assert len(p)==4 and len(set(p))==4' || die "prompts.json shape"
say "prompts.json staged: $SHA_PROMPTS (4 distinct prompts)"

# --- decks ---------------------------------------------------------------------
[ "$(sha $DRAFT0)" = "$SHA_DECK_D0" ] || die "draft0 deck sha mismatch"
python3 -c 'import json; d=json.load(open("'"$DRAFT0"'")); assert d["definition"]["draft_depth"]==0 and d["name"]=="inkling-fp8-4x192k"' || die "draft0 deck fields"
[ "$(sha $DECK_PROD)" = "$SHA_DECK_PROD" ] || die "prod deck sha mismatch"
say "decks ok: draft0 $SHA_DECK_D0 (draft_depth 0), prod $SHA_DECK_PROD"

# --- bin/ integrity --------------------------------------------------------------
for f in run_window.sh w5a_workload.py analyze_w5a.py compare_equiv.py compare_t1.py admission_probe.py; do
  [ -f "$W/bin/$f" ] || die "bin/$f not uploaded"
done
python3 "$W/bin/w5a_workload.py" --selftest | tee -a "$W/setup.log"
say "bin/ staged; workload selftest ok"

# --- generate the draft0 drop-in (w4a recipe: exactly one line differs) ----------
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
SHA_D0_DROPIN=$(sha "$W/dropins/dropin_draft0.conf")
say "draft0 drop-in generated, sha $SHA_D0_DROPIN (diff = exactly the --model= line)"

# --- pins.json ---------------------------------------------------------------------
FAULTS=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
python3 - "$W/pins.json" "$SHA_A" "$SHA_B" "$SHA_PREP" "$SHA_DROPIN_PROD" "$SHA_D0_DROPIN" \
    "$SHA_DECK_D0" "$SHA_DECK_PROD" "$SHA_PROMPTS" "$FAULTS" "$(ts)" <<'EOF'
import json, sys
(path, sha_a, sha_b, sha_prep, di_prod, di_d0, deck_d0, deck_prod, prompts, faults, at) = sys.argv[1:12]
json.dump({
  "program_sha": {"A": sha_a, "B": sha_b, "prepare": sha_prep},
  "dropin_sha": {"PROD": di_prod, "D0": di_d0},
  "deck_sha": {"draft0": deck_d0, "prod": deck_prod},
  "prompts_sha": prompts,
  "model_id_window": "inkling-fp8-4x192k",
  "model_id_prod": "inkling-4x192k-agent",
  "device": "amdgpu://GPU-df296ae94fa9916a",
  "gpu_bdf": "0000:64:00.0",
  "page_faults_baseline_cum": int(faults),
  "at": at,
}, open(path, "w"), indent=1)
print("[setup] pins.json written: page-fault baseline cum=%s" % faults)
EOF

say "SETUP COMPLETE"