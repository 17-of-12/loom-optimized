#!/usr/bin/env bash
# setup_casper.sh — build the window environment on CASPER (as austinsr).
# No service changes: verifies pinned shas, builds scratch packages B/C
# (hardlink copies of the production package with only program/llm.loom
# swapped — AGENTS §1), writes the arm deploy docs from the undrafted deck,
# saves the CURRENT production drop-in (the stale Nov-25 serve-variant backup
# is NOT used), generates the four pinned drop-ins, and writes pins.json.
# Any mismatch REFUSES with a named error.
set -Eeuo pipefail

W=/home/austinsr/wt/attnwin/work
CAND=$W/candidates
LIVE_PKG=/opt/loom/Inkling-2-Mini-fp8kv
DRAFT0=/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SV=/home/austinsr/c2/serve-variant.sh

SHA_STOCK=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_V1=eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5
SHA_V2=9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343
SHA_PREPARE=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DRAFT0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
SHA_PROD_DROPIN=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302

mkdir -p "$W" "$W/candidates" "$W/dropins" "$W/backup" "$W/docs" "$W/bin"
LOG=$W/setup.log
say() { echo "[setup] $*" | tee -a "$LOG"; }
die() { echo "[setup] REFUSING: $*" | tee -a "$LOG" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
check() { [ "$2" = "$3" ] || die "$1 — expected $2, got $3"; say "ok: $1 = $3"; }

say "=== setup start: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="

# --- pinned inputs ------------------------------------------------------------
check "candidates dir populated" "3" "$(ls "$CAND" | wc -l)"
check "stock.loom sha" "$SHA_STOCK" "$(sha $CAND/stock.loom)"
check "v1.loom sha" "$SHA_V1" "$(sha $CAND/v1.loom)"
check "v2.loom sha" "$SHA_V2" "$(sha $CAND/v2.loom)"
check "live program sha" "$SHA_STOCK" "$(sha $LIVE_PKG/program/llm.loom)"
check "live program size" "5849037" "$(stat -c %s $LIVE_PKG/program/llm.loom)"
check "prepare.loom sha" "$SHA_PREPARE" "$(sha $LIVE_PKG/program/prepare.loom)"
check "draft0 deck sha" "$SHA_DRAFT0" "$(sha $DRAFT0)"
check "draft0 deck name" "inkling-fp8-4x192k" \
  "$(python3 -c 'import json; print(json.load(open("'"$DRAFT0"'"))["name"])')"
check "draft0 deck draft_depth" "0" \
  "$(python3 -c 'import json; print(json.load(open("'"$DRAFT0"'"))["definition"]["draft_depth"])')"
check "current production drop-in sha" "$SHA_PROD_DROPIN" "$(sha $DROPIN)"
check "unit active" "active" "$(systemctl is-active loom-serve-gfx12)"

# --- scratch packages B/C (hardlink copy, program swapped) --------------------
if [ -e "$W/pkgs" ]; then
  die "PKGS_EXISTS — $W/pkgs already present; rebuild manually (provenance, never overwritten)"
fi
say "building pkgs/B (hardlinks + v1.loom)"
cp -al "$LIVE_PKG" "$W/pkgs_B_tmp"
mkdir -p "$W/pkgs"
mv "$W/pkgs_B_tmp" "$W/pkgs/B"
rm "$W/pkgs/B/program/llm.loom"
cp "$CAND/v1.loom" "$W/pkgs/B/program/llm.loom"
check "pkgs/B program sha (v1)" "$SHA_V1" "$(sha $W/pkgs/B/program/llm.loom)"
say "building pkgs/C (hardlinks + v2.loom)"
cp -al "$LIVE_PKG" "$W/pkgs_C_tmp"
mv "$W/pkgs_C_tmp" "$W/pkgs/C"
rm "$W/pkgs/C/program/llm.loom"
cp "$CAND/v2.loom" "$W/pkgs/C/program/llm.loom"
check "pkgs/C program sha (v2)" "$SHA_V2" "$(sha $W/pkgs/C/program/llm.loom)"
check "pkgs/B model.json identical to live" "$(sha $LIVE_PKG/model.json)" "$(sha $W/pkgs/B/model.json)"
check "pkgs/C model.json identical to live" "$(sha $LIVE_PKG/model.json)" "$(sha $W/pkgs/C/model.json)"

# --- arm deploy docs: draft0 deck with only model.path re-targeted ------------
python3 - "$DRAFT0" "$W/docs/B-deploy.json" "$W/pkgs/B/model.json" <<'EOF'
import json, sys
src, dst, path = sys.argv[1], sys.argv[2], sys.argv[3]
d = json.load(open(src))
assert d["name"] == "inkling-fp8-4x192k"
assert d["definition"]["draft_depth"] == 0
d["model"]["path"] = path
with open(dst, "w") as fh:
    json.dump(d, fh, indent=1)
    fh.write("\n")
EOF
python3 - "$DRAFT0" "$W/docs/C-deploy.json" "$W/pkgs/C/model.json" <<'EOF'
import json, sys
src, dst, path = sys.argv[1], sys.argv[2], sys.argv[3]
d = json.load(open(src))
assert d["name"] == "inkling-fp8-4x192k"
assert d["definition"]["draft_depth"] == 0
d["model"]["path"] = path
with open(dst, "w") as fh:
    json.dump(d, fh, indent=1)
    fh.write("\n")
EOF
check "B doc model.path" "$W/pkgs/B/model.json" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/B-deploy.json"'"))["model"]["path"])')"
check "C doc model.path" "$W/pkgs/C/model.json" \
  "$(python3 -c 'import json; print(json.load(open("'"$W/docs/C-deploy.json"'"))["model"]["path"])')"

# --- save the CURRENT production drop-in (fresh backup dir) --------------------
if [ -f "$W/backup/10-variant.conf" ]; then
  die "BACKUP_EXISTS — $W/backup/10-variant.conf already present; provenance, never overwritten"
fi
bash "$SV" backup "$W/backup" 2>&1 | tee -a "$LOG"
check "saved production backup sha" "$SHA_PROD_DROPIN" "$(sha $W/backup/10-variant.conf)"
check "backup sidecar sha" "$SHA_PROD_DROPIN" "$(head -1 $W/backup/10-variant.conf.sha256 | awk '{print $1}')"

# --- the four pinned drop-ins ---------------------------------------------------
# Each arm drop-in is the current production drop-in with exactly one --model=
# re-targeted. Generated byte-deterministically; shas go into pins.json.
python3 - "$DROPIN" <<'EOF'
import sys
src = open(sys.argv[1]).read()
lines = src.splitlines(keepends=True)
assert sum(l.count("--model=") for l in lines) == 1, "expected exactly one --model="

def retarget(doc):
    out, done = [], False
    for l in lines:
        if "--model=" in l and not done:
            l = l.replace("--model=" + l.split("--model=")[1].strip(), "--model=" + doc)
            done = True
        out.append(l)
    assert done
    return "".join(out)

open("/home/austinsr/wt/attnwin/work/dropins/dropin_PROD.conf", "w").write(src)
open("/home/austinsr/wt/attnwin/work/dropins/dropin_A.conf", "w").write(
    retarget("/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json"))
open("/home/austinsr/wt/attnwin/work/dropins/dropin_B.conf", "w").write(
    retarget("/home/austinsr/wt/attnwin/work/docs/B-deploy.json"))
open("/home/austinsr/wt/attnwin/work/dropins/dropin_C.conf", "w").write(
    retarget("/home/austinsr/wt/attnwin/work/docs/C-deploy.json"))
EOF
for a in PROD A B C; do
  ( cd "$W/dropins" && sha256sum "dropin_$a.conf" > "dropin_$a.conf.sha" )
done
check "dropin A model arg" "--model=$DRAFT0" \
  "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_A.conf)"
check "dropin B model arg" "--model=$W/docs/B-deploy.json" \
  "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_B.conf)"
check "dropin C model arg" "--model=$W/docs/C-deploy.json" \
  "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_C.conf)"
check "dropin PROD model arg (unchanged)" \
  "$(grep -oE -- '--model=[^ ]+' $DROPIN)" \
  "$(grep -oE -- '--model=[^ ]+' $W/dropins/dropin_PROD.conf)"
# every drop-in must preserve the device + pool flags of production
for a in A B C PROD; do
  check "dropin $a device flag" \
    "$(grep -oE -- '--device=[^ ]+' $DROPIN)" \
    "$(grep -oE -- '--device=[^ ]+' $W/dropins/dropin_$a.conf)"
  check "dropin $a pool flag" \
    "$(grep -oE -- '--memory_bytes=[^ ]+' $DROPIN)" \
    "$(grep -oE -- '--memory_bytes=[^ ]+' $W/dropins/dropin_$a.conf)"
done

# --- pins.json -------------------------------------------------------------------
python3 - "$W" <<'EOF'
import hashlib, json, os, sys
w = sys.argv[1]
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()
pins = {
    "program_sha": {
        "A": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
        "B": "eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5",
        "C": "9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343",
        "PROD": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
        "prepare": "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
    },
    "dropin_sha": {a: sha(os.path.join(w, "dropins", "dropin_%s.conf" % a))
                   for a in ("PROD", "A", "B", "C")},
    "deck_sha": {
        "draft0": "50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516",
        "B": sha(os.path.join(w, "docs", "B-deploy.json")),
        "C": sha(os.path.join(w, "docs", "C-deploy.json")),
    },
    "backup_dropin_sha": sha(os.path.join(w, "backup", "10-variant.conf")),
    "bin_sha": {
        "workload": sha(os.path.join(w, "bin", "workload.py")),
        "driver": sha(os.path.join(w, "bin", "run_window.sh")),
        "preflight": sha(os.path.join(w, "bin", "preflight.sh")),
        "calibrate": sha(os.path.join(w, "bin", "calibrate.py")),
        "analyze": sha(os.path.join(w, "bin", "analyze.py")),
    },
    "model_id_window": "inkling-fp8-4x192k",
    "model_id_prod": "inkling-4x192k-agent",
}
with open(os.path.join(w, "pins.json"), "w") as fh:
    json.dump(pins, fh, indent=1)
print(json.dumps(pins, indent=1))
EOF
say "=== setup PASS: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
