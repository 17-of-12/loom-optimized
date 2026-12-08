#!/usr/bin/env bash
# stage.sh — stage the arm-B deck for apu-d7-width-20261208 (PREREGISTRATION.md §7, stage 2).
#
# What it does, in order, and nothing else:
#   1. re-render the deck text from the committed generator (mkdeck.py render) — never from a buffer;
#   2. verify the rendered bytes against the registered sha256/md5 (analyze.py's registration), i.e. the
#      file on disk is the file the registration promises;
#   3. verify the same bytes in `deploy/` (the repo's staging area for served decks);
#   4. hash the object on strix-play and refuse if the remote differs, or if `deploy/` already holds a
#      different file (never silently overwrite another window's staging);
#   5. re-hash after any copy and require the two hashes to be equal (trap 38: `cp -a` on this mount
#      exits nonzero while the copy is complete, so the hash — not the exit code — is the evidence).
#
# It does not restart the service and does not touch the program: the window's whole point is that arm A
# and arm B load the identical program (PREREGISTRATION.md §3).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"      # tools/c2/<win> -> repo root
WIN="$(basename "$HERE")"
HOST="austinsr@192.168.6.143"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"

DECK_B="$HERE/deck-inkling-apu-pool64-d7-rebased.json"
DEPLOY_DECK="$REPO/deploy/deck-inkling-apu-pool64-d7-rebased.json"
REMOTE_DECK="/home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json"

fail() { echo "stage.sh: FAIL: $*" >&2; exit 1; }
info() { echo "stage.sh: $*"; }

command -v sha256sum >/dev/null || fail "sha256sum not available"
[[ -f "$HERE/analyze.py" ]] || fail "analyze.py missing in $HERE"
[[ -f "$HERE/mkdeck.py" ]] || fail "mkdeck.py missing in $HERE"

# 1+2. the registered identity of the workspace deck, read out of the code that owns it.
registered_sha="$(cd "$HERE" && python3 -c 'import sys;sys.path.insert(0,".");import analyze;print(analyze.reg()["workspace_decks.B.sha256"])')" \
    || fail "registration does not carry workspace_decks.B.sha256"
[[ ${#registered_sha} -eq 64 ]] || fail "registered sha256 is not 64 hex: $registered_sha"

# 1+2. the generator's own gates, in the order the ancestor used them:
#        selftest — re-renders the d7 text from the committed d3 text and asserts the committed arm-B
#                   file matches it (this is the check that catches a stale artifact vs its generator);
#        verify   — the committed file's hash against the hash analyze.py registers.
# `render` writes the file and prints its hash; it does not print the text, so the hash comes from
# `verify`, not from capturing stdout.
python3 "$HERE/mkdeck.py" selftest >/dev/null 2>&1 \
    || fail "mkdeck.py selftest failed — the committed arm-B deck is not what the generator renders"
python3 "$HERE/mkdeck.py" verify "$DECK_B" "$registered_sha" >/dev/null \
    || fail "$(basename "$DECK_B") does not hash to the registered workspace_decks.B.sha256"
disk_sha="$(sha256sum "$DECK_B" | cut -d" " -f1)"
[[ "$disk_sha" == "$registered_sha" ]] \
    || fail "sha256sum disagrees with mkdeck.py: $disk_sha vs $registered_sha"
info "workspace deck verified: $DECK_B $disk_sha (== registration, == generator output)"

# 3. deploy/ staging. Existing file must be byte-identical, or absent (then we create it).
if [[ -d "$REPO/deploy" || -L "$REPO/deploy" ]]; then
    if [[ -f "$DEPLOY_DECK" ]]; then
        dep_sha="$(sha256sum "$DEPLOY_DECK" | cut -d" " -f1)"
        [[ "$dep_sha" == "$disk_sha" ]] \
            || fail "deploy/deck-inkling-apu-pool64-d7-rebased.json is $dep_sha, not $disk_sha"
        info "deploy deck verified: $DEPLOY_DECK $dep_sha"
    else
        cp "$DECK_B" "$DEPLOY_DECK" || true                     # trap 38: cp -a exits 1 on this mount
        [[ -f "$DEPLOY_DECK" ]] || fail "could not write $DEPLOY_DECK"
        dep_sha="$(sha256sum "$DEPLOY_DECK" | cut -d" " -f1)"
        [[ "$dep_sha" == "$disk_sha" ]] || fail "post-copy hash $dep_sha != $disk_sha"
        info "staged $DEPLOY_DECK ($dep_sha)"
    fi
else
    info "no deploy/ directory in $REPO — skipping the repo-side staging copy"
fi

# 4. the object on the box.
if "$SSH" "$HOST" "test -f $REMOTE_DECK" >/dev/null 2>&1; then
    remote_sha="$("$SSH" "$HOST" "sha256sum $REMOTE_DECK" | cut -d" " -f1)" \
        || fail "could not hash $REMOTE_DECK on $HOST"
    [[ "$remote_sha" == "$disk_sha" ]] \
        || fail "$HOST:$REMOTE_DECK is $remote_sha, not $disk_sha (refusing to overwrite another window's object)"
    info "remote deck verified: $HOST:$REMOTE_DECK $remote_sha"
else
    info "$HOST:$REMOTE_DECK does not exist yet — window.py will stage it on first serve"
fi

info "stage: OK"
