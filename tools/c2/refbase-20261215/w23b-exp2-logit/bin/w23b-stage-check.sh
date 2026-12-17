#!/usr/bin/env bash
# w23b-stage-check.sh — venus-side dry check of the W23-B staging layout (NO card, NO service).
#
# Mirrors the RUN-SHEET §2 staging into a local tree (work/stage-mirror), writes
# stage/PINS exactly as the RUN-SHEET does on casper, generates the staged driver with the
# PIN_MULTI placeholder replaced by the real w22b-kl-multi.py sha, then runs the window
# driver's --stage-check mode: the same pin verification the preflight phase runs, minus
# systemctl/sudo/curl. Also runs both capture-tool selftests (w22b-rowdiff, w22b-kl-multi)
# so one command proves tools + pins before any card window exists.
#
# Fail closed: set -e; any missing source, sha mismatch, or placeholder that survives the
# substitution aborts with a named error. Usage:
#   bash w23b-stage-check.sh            # mirror under $LANE/work/stage-mirror
set -eu
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w23b-exp2-logit
MIRROR=${MIRROR:-$LANE/work/stage-mirror}
PKG_B=/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B
W15A_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
POLL=/home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py
W20D_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window/bin
DECK_A_SRC=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json
IDS_DIR=$LANE/work/ids

# ---- source pins, checked BEFORE copying (fail here, not after a partial mirror)
check_sha() { # <file> <want-sha> <label>
  local g
  g=$(sha256sum "$1" 2>/dev/null | cut -c1-64)
  [ -n "$g" ] || { echo "STAGE-CHECK FAIL: missing source $3 ($1)"; exit 1; }
  [ "$g" = "$2" ] || { echo "STAGE-CHECK FAIL: $3 sha $g != $2"; exit 1; }
}
check_sha "$PKG_B/program/llm.loom"     9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159 pkg-kl-B/llm.loom
check_sha "$PKG_B/program/storage.loom" 5ca4b9c6e294b13fb2c9e7d8819ca3b1a7e1a813a62dd23254808a6ad25cf793 pkg-kl-B/storage.loom
check_sha "$PKG_B/program/prepare.loom" aa8d5185fca6a0e05e67c29f482282ab16f4b9ac0881daf97fbc1ad2ec34b946 pkg-kl-B/prepare.loom
check_sha "$PKG_B/program/control.loom" 3d9ac16a7ddc308f792a976df86b7ae89d38fd1353b1bf7f696d43525aca3af9 pkg-kl-B/control.loom
check_sha "$PKG_B/program/service.loom" b1c75c8e73e247da31266c75129bcfdb54f79f34e1766527727fd501185815f7 pkg-kl-B/service.loom
check_sha "$PKG_B/model.json"           ea19784b8eef95dc51fec8863ebc96aaa962bb6eb9de4093447e63ec203458d5 pkg-kl-B/model.json
check_sha "$DECK_A_SRC" 5a2d7b11b4a063a13e246daadfde59e778103ed7a0c38b891575cf5ec8c0b871 deck-A-w18d
check_sha "$LANE/bin/deploy-w22b-kl-rows4-p4096.json" ff03baf4ae68154f5e85ebc26deefcff7f90822c48af063e5ea9fe9a1301ff9d deck-B
check_sha "$LANE/bin/deploy-w22b-kl-rows1-p4096.json" a39c458eb0e86c22bd0e761e07bb3adc710f997bef9d637a1230b28ddebfbbce deck-C
check_sha "$IDS_DIR/ids1-512.json"  57020d3107395bac6061ee9f95069e76910b50e19bc4fd18595d06dce0c3566b ids1-512
check_sha "$IDS_DIR/ids1-1024.json" 9a9a4956ddf078d19e6824ff2780f7e4b2fa6d1fe4b0baf8af0ac703f47d9253 ids1-1024
check_sha "$IDS_DIR/ids1-1025.json" 3fc0a9a8684750aaed84e9ac7102d3618c45def0eda110a336980ceb3c531883 ids1-1025
check_sha "$IDS_DIR/ids1-1026.json" 47af825e803725e09688e918f04fef302293e744b96d814c69ac4ce66edf6cc8 ids1-1026
check_sha "$IDS_DIR/ids4-1024.json" 8cf08441845be5ee7058fc156fd84aec3f141237a860cadb08fc831a4e692680 ids4-1024
check_sha "$IDS_DIR/ids4-1025.json" a17e6ee2f4cf95429ff8e84ba28e837e149c54f6304960bce35f5467cc7f4937 ids4-1025
check_sha "$W15A_BIN/kl_probe.py"    6a743635334b55e3ff99030bdec948fa763fd8ed52e2de453c3a30061438f9b4 kl_probe.py
check_sha "$W15A_BIN/kl_capture.py"  b4a003df5dc51eb0b6e2aef1d011ed9e9c921ed5511045e5c9ed8bd3dfb5b552 kl_capture.py
check_sha "$POLL"                    06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725 registration_poll.py
check_sha "$W20D_BIN/w20d-restore-verify.sh" b8a4e2a2c0dc15bad626f78be6f715e6be697838d2891f123e655b7901384a25 w20d-restore-verify.sh
check_sha "$LANE/bin/w22b-kl-multi.py"  acf67b346fbb450349b88322706aac828ef84efc27e72d30068e53a044e45adb w22b-kl-multi.py
# venus-only inputs (audited here, not staged)
check_sha /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w10a-deploy/evidence/casper-work/prompts_base.json 9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c prompts_base.json
check_sha /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w13a-p1-sequence/tokenizer.json a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1 tokenizer.json
check_sha "$W15A_BIN/kl_npz.py" ab3196907cee7161cbad96d8fcca929ec91f57972259efeec5bf68522dbd614d kl_npz.py
check_sha /home/user/projects/inkling/tools/kl-stats.py 60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83 kl-stats.py
check_sha "$LANE/bin/w22b-rowdiff.py" c7e2762d8dafa4ba750c2c1a3fee8c36cdd345f2268dfcf6cef03e2a9273ae65 w22b-rowdiff.py
check_sha "$LANE/bin/w23b-dedupe.py" 67ac4d5b07d9e3794df6fab922f7871eb4d9651f35a94191a5588a0be1339789 w23b-dedupe.py
check_sha "$LANE/bin/w23b-meta-convert.py" 564a38a5ee57ae28266f8a022742d5cb7423e32b0b7698ffa880953afcbd4526 w23b-meta-convert.py

# ---- build the mirror exactly as RUN-SHEET §2 stages on casper
rm -rf "$MIRROR"
mkdir -p "$MIRROR"/stage/pkg-b/program "$MIRROR"/decks "$MIRROR"/backup \
         "$MIRROR"/kl "$MIRROR"/records "$MIRROR"/log "$MIRROR"/dd
cp "$PKG_B"/program/llm.loom "$PKG_B"/program/storage.loom "$PKG_B"/program/prepare.loom \
   "$PKG_B"/program/control.loom "$PKG_B"/program/service.loom "$MIRROR/stage/pkg-b/program/"
cp "$PKG_B"/model.json "$MIRROR/stage/pkg-b/"
cp "$IDS_DIR"/ids1-512.json "$IDS_DIR"/ids1-1024.json "$IDS_DIR"/ids1-1025.json \
   "$IDS_DIR"/ids1-1026.json "$IDS_DIR"/ids4-1024.json "$IDS_DIR"/ids4-1025.json "$MIRROR/stage/"
cp "$W15A_BIN/kl_probe.py" "$W15A_BIN/kl_capture.py" "$POLL" \
   "$W20D_BIN/w20d-restore-verify.sh" "$LANE/bin/w22b-kl-multi.py" "$MIRROR/stage/"
# deck A: content byte-identical to 5a2d7b11 (name line w18d-kl-seq unchanged); staged under
# the W23-B filename — the pin is on content, not name
cp "$DECK_A_SRC" "$MIRROR/decks/deploy-w18d-kl.json"
cp "$LANE/bin/deploy-w22b-kl-rows4-p4096.json" "$MIRROR/decks/"
cp "$LANE/bin/deploy-w22b-kl-rows1-p4096.json" "$MIRROR/decks/"
# PINS exactly as RUN-SHEET §2 writes it on casper
( cd "$MIRROR/stage" && sha256sum pkg-b/program/*.loom pkg-b/model.json \
    ids1-512.json ids1-1024.json ids1-1025.json ids1-1026.json ids4-1024.json ids4-1025.json \
    kl_probe.py kl_capture.py registration_poll.py w20d-restore-verify.sh w22b-kl-multi.py > PINS )
echo "--- stage/PINS (casper would write this same file) ---"
cat "$MIRROR/stage/PINS"

# ---- staged driver: replace the PIN_MULTI placeholder, verify the substitution
MULTI_SHA=$(sha256sum "$LANE/bin/w22b-kl-multi.py" | cut -c1-64)
sed "s/PLACEHOLDER_MULTI_SHA/$MULTI_SHA/" "$LANE/bin/window_w23b.sh" > "$MIRROR/window_w23b.sh"
grep -q "PLACEHOLDER_MULTI_SHA" "$MIRROR/window_w23b.sh" && { echo "STAGE-CHECK FAIL: placeholder survived sed"; exit 1; }
grep -q "PIN_MULTI=$MULTI_SHA" "$MIRROR/window_w23b.sh" || { echo "STAGE-CHECK FAIL: PIN_MULTI not substituted"; exit 1; }
chmod +x "$MIRROR/window_w23b.sh"

# ---- driver --stage-check (the preflight pin verification, no serving)
echo "--- driver --stage-check ---"
WORK="$MIRROR" TS=drycheck bash "$MIRROR/window_w23b.sh" --stage-check

# ---- tool selftests (capture tools are part of the staging surface)
echo "--- w22b-rowdiff selftest ---"
python3 "$LANE/bin/w22b-rowdiff.py" --selftest | tail -1
echo "--- w22b-kl-multi selftest ---"
python3 "$LANE/bin/w22b-kl-multi.py" --selftest | tail -1

# ---- receipt
python3 - "$MIRROR" <<'EOF'
import json, sys, hashlib, os, datetime
mirror = sys.argv[1]
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()
out = {"verdict": "STAGE-CHECK PASS", "utc": datetime.datetime.utcnow().isoformat() + "Z",
       "mirror": mirror,
       "staged_driver_sha256": sha(os.path.join(mirror, "window_w23b.sh")),
       "source_driver_sha256": sha(os.path.join(mirror, "..", "..", "bin", "window_w23b.sh")),
       "pins": dict(l.split(None, 1)[::-1] for l in
                    open(os.path.join(mirror, "stage", "PINS")).read().splitlines())}
path = os.path.join(mirror, "..", "..", "records", "w23b-stage-check-%s.json"
                    % datetime.datetime.utcnow().strftime("%Y%m%d"))
json.dump(out, open(path, "w"), indent=1)
print("receipt:", path)
EOF
echo "STAGE-CHECK PASS: mirror at $MIRROR"