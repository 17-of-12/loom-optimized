#!/usr/bin/env bash
# make_package.sh — build the kv6 treatment package on strix-play (card-free: nothing here serves).
#
#   bash make_package.sh                       # DRY RUN: print the plan, touch nothing
#   bash make_package.sh --apply               # create the package (strix-play only)
#   bash make_package.sh --apply --arm-b-sha <sha256>
#
# What it does (modelled on the proven package layout of every int8/precedent package):
#   1. refuse unless hostname == strix-play, sudo -n works, and the production package is intact
#   2. resolve arm B's program sha from --arm-b-sha | $KV6_ARM_B_SHA | records/plan.json |
#      the publishing lane's records/candidate-sha.txt — a placeholder is a named refusal
#   3. verify every staged input's sha BEFORE copying (fail closed on a hash that does not match)
#   4. create $HOME/models/Inkling-attnv2-pool64-kv6opt as a COPY of the production package
#   5. replace ONLY program/llm.loom and program/storage.loom, via .new + mv (atomic)
#   6. assert model.json, tokenizer.json, program/prepare.loom, program/control.loom are
#      sha-identical to arm A (they are the files G0/G1 require to be identical)
#   7. write .loom-package-sha256.json (the manifest the window driver reads) and print the read-back
#
# It never touches the production package, never restarts a unit, never swaps a deck.
# Exit codes: 0 ok/dry-run, 1 refusal (host, pin, hash, layout), 2 usage.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
C2="$(dirname "$ROOT")"
APPLY=0
ARM_B_SHA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --arm-b-sha) ARM_B_SHA="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "usage: make_package.sh [--apply] [--arm-b-sha <sha256>]"; exit 2 ;;
  esac
done

PROD_PKG="${PROD_PKG:-$HOME/models/Inkling-attnv2-pool64}"
CAND_PKG="${CAND_PKG:-$HOME/models/Inkling-attnv2-pool64-kv6opt}"
PROD_LLM_SHA=7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
PROD_STOR_SHA=8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce
KV6_STOR_SHA=3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb
# staged inputs: the artefacts this campaign may copy, with their pins (local repo copies)
STAGED_LLM="${STAGED_LLM:-$C2/kv6-optimized-combine-20261219/out/llm.int6opt.loom}"
STAGED_STOR="${STAGED_STOR:-$C2/kv6-apu-port-fix-20261219/out/storage.int6g16.loom}"
IDENTICAL_FILES=(model.json tokenizer.json program/prepare.loom program/control.loom)
log(){ echo "[$(date -u +%FT%TZ)] $*"; }
die(){ log "REFUSE: $*"; exit 1; }
sha(){ sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# ---- 1. host ---------------------------------------------------------------
if [ "$(hostname)" != "strix-play" ]; then
  [ "$APPLY" -eq 1 ] && die "not strix-play ($(hostname)); --apply is strix-play only"
  log "DRY RUN off-host ($(hostname)): nothing will be created"
fi
if [ "$APPLY" -eq 1 ]; then
  sudo -n true 2>/dev/null || die "no passwordless sudo (needed only for the unit backup, not here)"
  [ -d "$PROD_PKG" ] || die "production package $PROD_PKG is missing"
  [ "$(sha "$PROD_PKG/program/llm.loom")" = "$PROD_LLM_SHA" ] || die "production llm.loom is not $PROD_LLM_SHA"
  [ "$(sha "$PROD_PKG/program/storage.loom")" = "$PROD_STOR_SHA" ] || die "production storage.loom is not $PROD_STOR_SHA"
  if pgrep -f "loom-serve" >/dev/null 2>&1; then
    log "note: a loom-serve is running; this script does not stop it (the window driver does)"
  fi
fi

# ---- 2. resolve arm B's sha ------------------------------------------------
if [ -z "$ARM_B_SHA" ] && [ -n "${KV6_ARM_B_SHA:-}" ]; then ARM_B_SHA="$KV6_ARM_B_SHA"; fi
if [ -z "$ARM_B_SHA" ]; then
  ARM_B_SHA=$(python3 - "$ROOT/records/plan.json" <<'EOF'
import json,sys
try:
    d=json.load(open(sys.argv[1]))
    s=str(d["arms"]["B"].get("program_sha256",""))
    print(s if s.lower()!="pending" else "")
except Exception:
    print("")
EOF
)
fi
LANE_SHA_FILE="$C2/kv6-optimized-combine-20261219/records/candidate-sha.txt"
if [ -z "$ARM_B_SHA" ] && [ -f "$LANE_SHA_FILE" ]; then ARM_B_SHA=$(cut -d' ' -f1 "$LANE_SHA_FILE"); fi
case "$ARM_B_SHA" in
  [0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) [ "${#ARM_B_SHA}" -eq 64 ] || die "arm B sha is not 64 hex chars: '$ARM_B_SHA'" ;;
  *) die "arm B program sha is a placeholder (PENDING). Fill records/plan.json arms.B.program_sha256, or pass --arm-b-sha, or publish $LANE_SHA_FILE (blocker B4)." ;;
esac
log "arm B program sha: $ARM_B_SHA"

# ---- 3. verify the staged inputs ------------------------------------------
[ -f "$STAGED_LLM" ] || die "staged program $STAGED_LLM missing"
[ -f "$STAGED_STOR" ] || die "staged storage $STAGED_STOR missing"
GOT_LLM=$(sha "$STAGED_LLM"); GOT_STOR=$(sha "$STAGED_STOR")
[ "$GOT_LLM" = "$ARM_B_SHA" ] || die "staged program hashes to $GOT_LLM, not the resolved $ARM_B_SHA"
[ "$GOT_STOR" = "$KV6_STOR_SHA" ] || die "staged storage hashes to $GOT_STOR, not $KV6_STOR_SHA"
if [ -f "$ROOT/records/prearm-static.json" ]; then
  python3 - "$ROOT/records/prearm-static.json" "$ARM_B_SHA" <<'EOF' || die "records/prearm-static.json does not carry PASS for $ARM_B_SHA (run stage/check_static.sh --candidate first)"
import json,sys
d=json.load(open(sys.argv[1]))
ok = str(d.get("candidate_sha256","")).lower()==sys.argv[2].lower()
ok = ok and all(v.get("status")=="PASS" for v in (d.get("checks") or {}).values())
sys.exit(0 if ok else 1)
EOF
else
  log "note: records/prearm-static.json absent — the window driver will refuse arm B until it exists (blocker B7)"
fi

log "plan:"
log "  package      $CAND_PKG   (copy of $PROD_PKG)"
log "  replace      program/llm.loom     -> $ARM_B_SHA"
log "  replace      program/storage.loom -> $KV6_STOR_SHA"
log "  identical    ${IDENTICAL_FILES[*]}"
log "  manifest     $CAND_PKG/.loom-package-sha256.json"

# ---- 4. dry run stops here -------------------------------------------------
if [ "$APPLY" -eq 0 ]; then
  log "DRY RUN complete: nothing created. Re-run with --apply on strix-play."
  exit 0
fi

# ---- 5. build (production untouched; the candidate dir is new) --------------
[ -e "$CAND_PKG" ] && die "$CAND_PKG already exists — remove it deliberately or pick another name (never overwrite a package in place)"
mkdir -p "$(dirname "$CAND_PKG")"
cp -r "$PROD_PKG" "$CAND_PKG" || die "package copy failed"
for f in "${IDENTICAL_FILES[@]}"; do
  [ -f "$PROD_PKG/$f" ] && [ -f "$CAND_PKG/$f" ] || die "layout: $f missing on one side"
  [ "$(sha "$PROD_PKG/$f")" = "$(sha "$CAND_PKG/$f")" ] || die "layout: $f differs after the copy"
done
cp -p "$STAGED_LLM"  "$CAND_PKG/program/llm.loom.new"     || die "stage llm.loom"
cp -p "$STAGED_STOR" "$CAND_PKG/program/storage.loom.new" || die "stage storage.loom"
mv "$CAND_PKG/program/llm.loom.new"     "$CAND_PKG/program/llm.loom"     || die "mv llm.loom"
mv "$CAND_PKG/program/storage.loom.new" "$CAND_PKG/program/storage.loom" || die "mv storage.loom"
[ "$(sha "$CAND_PKG/program/llm.loom")" = "$ARM_B_SHA" ] || die "post-swap llm.loom sha mismatch"
[ "$(sha "$CAND_PKG/program/storage.loom")" = "$KV6_STOR_SHA" ] || die "post-swap storage.loom sha mismatch"

# ---- 6. manifest ----------------------------------------------------------
python3 - "$CAND_PKG" "$ARM_B_SHA" "$PROD_LLM_SHA" "$PROD_STOR_SHA" <<'EOF' || die "manifest write failed"
import hashlib, json, os, sys
pkg, sha_b, sha_a_llm, sha_a_stor = sys.argv[1:5]
files = ["model.json", "tokenizer.json", "program/llm.loom", "program/storage.loom",
         "program/prepare.loom", "program/control.loom"]
out = {"package": pkg, "arm": "B", "window": "kv6-window-20261219",
       "arm_a": {"program_llm": sha_a_llm, "program_storage": sha_a_stor},
       "files": {}}
for rel in files:
    p = os.path.join(pkg, rel)
    out["files"][rel] = hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None
json.dump(out, open(os.path.join(pkg, ".loom-package-sha256.json"), "w"), indent=1)
print(json.dumps(out, indent=1))
EOF
log "MANIFEST OK"
log "read-back:"
( cd "$CAND_PKG" && sha256sum model.json tokenizer.json program/llm.loom program/storage.loom \
    program/prepare.loom program/control.loom 2>&1 )
log "next: stage the deck (stage/deck-arm-B-kv6.json -> $HOME/loom-decks/), then blocker B6 (probe-only serve)"