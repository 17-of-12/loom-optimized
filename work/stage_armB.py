#!/usr/bin/env python3
"""stage_armB.py — s52-window-20261212, task step 1: stage the arm-B package on strix-play.

Runs ON the box. Assembles the arm-B package exactly the way the sibling lane's
tools/c2/s52-restore-20261212/l2/build_armB.sh did (copy the PRODUCTION package to the
sibling directory pinned in plan.json arms.B.box_package, swap program/llm.loom for the
registered patched program) and proves the geometry claim: EVERY file in the arm-B
package except program/llm.loom is byte-identical to production (sha256 of every file,
plus mode/size for symlinks and files). Fails closed on any mismatch, writes nothing.

It also renders the arm-B deck from the production d3-rebased deck with exactly two
changes (name, model.path) so the served geometry — rows 4, context 196608, prefill 4096,
max_tokens 16384, draft_depth 3, prefix_cache 16 — is arm A's geometry, and writes the
JSON staging record the window's records/ dir carries.

Usage (on strix-play):
  python3 stage_armB.py --patched $HOME/apu-s52q1-lds-20261212/patched.llm \
                        --out $HOME/s52-window-20261212/records/staging-armB-bad809057596.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys

HOME = os.path.expanduser("~")
PROD_PKG = os.path.join(HOME, "models/Inkling-attnv2-pool64")
ARM_PKG = os.path.join(HOME, "models/Inkling-attnv2-pool64-s52q1lds")
PROD_DECK = os.path.join(HOME, "loom-decks/inkling-apu-pool64-d3-rebased.json")
ARM_DECK = os.path.join(HOME, "loom-decks/inkling-apu-pool64-s52q1lds.json")
EXPECT_PROD = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
EXPECT_PROD_DECK_SHA = "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07"
ARM_MODEL = "inkling-apu-pool64-s52q1lds"


def die(msg):
    sys.stderr.write("STAGE-ARM-B FAIL: %s\n" % msg)
    sys.exit(1)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    """rel-path -> {kind, sha256|target, bytes, mode} for EVERY entry under root,
    including symlinked directories (os.walk lists those among dirnames, so plain
    `filenames` would silently skip them)."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in sorted(dirnames) + sorted(filenames):
            p = os.path.join(dirpath, name)
            rel = os.path.relpath(p, root)
            st = os.lstat(p)
            if os.path.islink(p):
                out[rel] = {"kind": "symlink", "target": os.readlink(p),
                            "mode": oct(st.st_mode & 0o777)}
            else:
                out[rel] = {"kind": "file", "sha256": sha256_file(p),
                            "bytes": st.st_size, "mode": oct(st.st_mode & 0o777)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--patched", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-sha", default="bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501")
    args = ap.parse_args()
    patched = os.path.abspath(args.patched.replace("$HOME", HOME))
    expect = args.expect_sha.lower()

    if os.path.exists(ARM_PKG):
        die("%s already exists — refusing to touch a pre-staged arm-B package "
            "(the window pins one program per package)" % ARM_PKG)
    if not os.path.isdir(PROD_PKG):
        die("production package %s missing" % PROD_PKG)
    if not os.path.isfile(patched):
        die("patched program %s missing" % patched)

    # (0) the inputs
    got_patched = sha256_file(patched)
    if got_patched != expect:
        die("patched program sha %s != registered %s" % (got_patched, expect))
    prod_prog = os.path.join(PROD_PKG, "program/llm.loom")
    got_prod = sha256_file(prod_prog)
    if got_prod != EXPECT_PROD:
        die("production program is %s, not arm A %s — refuse to build from an "
            "unexpected control" % (got_prod, EXPECT_PROD))
    prod_deck_sha = sha256_file(PROD_DECK)
    if prod_deck_sha != EXPECT_PROD_DECK_SHA:
        die("production deck sha %s != pinned %s" % (prod_deck_sha, EXPECT_PROD_DECK_SHA))

    # (1) fresh arm-B package = a full copy of production, then swap the program.
    # rm before writing so a hardlinked inode is never written through.
    r = subprocess.run(["cp", "-a", PROD_PKG, ARM_PKG], capture_output=True, text=True)
    if r.returncode != 0:
        die("cp -a %s %s failed: %s" % (PROD_PKG, ARM_PKG, r.stderr.strip()[:300]))
    arm_prog = os.path.join(ARM_PKG, "program/llm.loom")
    os.remove(arm_prog)
    subprocess.run(["cp", patched, arm_prog], check=True)
    subprocess.run(["chmod", "644", arm_prog], check=True)
    got_arm_prog = sha256_file(arm_prog)
    if got_arm_prog != expect:
        die("arm-B program after swap is %s != %s" % (got_arm_prog, expect))

    # (2) every OTHER file byte-identical to production
    prod_inv = inventory(PROD_PKG)
    arm_inv = inventory(ARM_PKG)
    keys = sorted(set(prod_inv) | set(arm_inv))
    diffs, checked = [], []
    for rel in keys:
        if rel == "program/llm.loom":
            continue
        a, b = prod_inv.get(rel), arm_inv.get(rel)
        if a is None or b is None:
            diffs.append("%s: present in only one package (%s)" % (rel, "prod" if b is None else "arm"))
        elif a != b:
            diffs.append("%s: %s != %s" % (rel, a, b))
        else:
            checked.append(rel)
    if diffs:
        die("arm-B package differs from production outside program/llm.loom:\n" +
            "\n".join(diffs))

    # (3) the arm-B deck: production deck with name + model.path swapped, nothing else
    if os.path.exists(ARM_DECK):
        die("%s already exists (a staged deck is never overwritten)" % ARM_DECK)
    text = open(PROD_DECK).read()
    new = text.replace('"name": "inkling-apu-pool64-d3-rebased"',
                       '"name": "%s"' % ARM_MODEL, 1)
    new = new.replace('"path": "%s/model.json"' % PROD_PKG,
                      '"path": "%s/model.json"' % ARM_PKG, 1)
    if new == text:
        die("deck render changed nothing")
    if json.loads(new)["definition"] != json.loads(text)["definition"]:
        die("rendered deck definition differs from the production deck definition")
    with open(ARM_DECK, "w") as fh:
        fh.write(new)
    arm_deck_sha = sha256_file(ARM_DECK)

    # (4) the record
    rec = {
        "record_type": "staging",
        "arm": "B",
        "window": "s52-window-20261212",
        "utc": subprocess.check_output(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"]).decode().strip(),
        "host": socket_hostname(),
        "production_package": PROD_PKG,
        "production_program_sha256": got_prod,
        "arm_b_package": ARM_PKG,
        "arm_b_program_sha256": got_arm_prog,
        "arm_b_program_bytes": os.path.getsize(arm_prog),
        "program_source": patched,
        "deck_arm_b": ARM_DECK,
        "deck_arm_b_sha256": arm_deck_sha,
        "deck_control": PROD_DECK,
        "deck_control_sha256": prod_deck_sha,
        "deck_render": "production deck with name + model.path swapped; definition byte-equal",
        "non_program_files_verified": len(checked),
        "non_program_diffs": diffs,
        "files": {rel: arm_inv[rel] for rel in sorted(arm_inv)},
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(rec, fh, indent=1)

    print("arm-B staged: %s" % ARM_PKG)
    print("  program  %s  (%d bytes)  [registered sha %s]" % (got_arm_prog, rec["arm_b_program_bytes"], expect))
    print("  control  %s program %s" % (PROD_PKG, got_prod))
    print("  deck     %s  sha256 %s" % (ARM_DECK, arm_deck_sha))
    print("  control  %s sha256 %s (definition byte-equal)" % (PROD_DECK, prod_deck_sha))
    print("  non-program files verified byte-identical: %d" % len(checked))
    print("STAGE-ARM-B OK")


def socket_hostname():
    return socket.gethostname()


if __name__ == "__main__":
    main()
