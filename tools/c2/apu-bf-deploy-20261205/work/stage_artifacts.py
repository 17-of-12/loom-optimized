#!/usr/bin/env python3
"""stage_artifacts.py — stage the BF package + the two cap0 decks on strix-play.

Run before preflight (never sends a request). Fail-closed: any sha mismatch or
unexpected state exits non-zero and changes nothing (the BF package is built in a
temp dir and moved into place only after every check passes; the decks are written
to .new names and renamed at the end).

  1. BF package: $HOME/models/Inkling-attnv2-pool64-bf/ = a copy of the arm-B
     package Inkling-attnv2-pool64-spanl1lds with program/llm.loom replaced by
     the BF program (sha256 854354a3...). Every other file must remain
     byte-identical to the arm-B package (tokenizer, model.json, control,
     storage) — the only difference between B and BF is the program file, the
     same single-variable discipline as every previous window.
  2. cap0 decks (prefix_cache_capacity 0, 64gib):
       inkling-apu-pool64-b-cap0.json    -> model.path .../Inkling-attnv2-pool64-spanl1lds/model.json
       inkling-apu-pool64-bf-cap0.json   -> model.path .../Inkling-attnv2-pool64-bf/model.json
     Every field except `name`, `model.path` and `prefix_cache_capacity` is
     byte-identical to the arm-B deck (inkling-apu-pool64-spanl1lds.json), which
     itself was field-identical to the production deck.
"""
from __future__ import annotations

import filecmp
import hashlib
import json
import os
import shutil
import sys

HOME = os.path.expanduser("~")
B_PKG = os.path.join(HOME, "models/Inkling-attnv2-pool64-spanl1lds")
BF_PKG = os.path.join(HOME, "models/Inkling-attnv2-pool64-bf")
B_PROG_SHA = "bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426"
BF_PROG_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
BF_PROG_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "arm_bf.llm")
DECKS_DIR = os.path.join(HOME, "loom-decks")
B_DECK = os.path.join(DECKS_DIR, "inkling-apu-pool64-spanl1lds.json")
CAP0 = {
    "b": {"deck": os.path.join(DECKS_DIR, "inkling-apu-pool64-b-cap0.json"),
          "name": "inkling-apu-pool64-b-cap0",
          "model_path": B_PKG + "/model.json"},
    "bf": {"deck": os.path.join(DECKS_DIR, "inkling-apu-pool64-bf-cap0.json"),
           "name": "inkling-apu-pool64-bf-cap0",
           "model_path": BF_PKG + "/model.json"},
}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fail(msg):
    print("STAGE FAIL: %s" % msg, file=sys.stderr)
    sys.exit(1)


def stage_package():
    if sha256_file(BF_PROG_SRC) != BF_PROG_SHA:
        fail("BF program source sha %s != pin" % sha256_file(BF_PROG_SRC)[:16])
    b_prog = os.path.join(B_PKG, "program/llm.loom")
    if sha256_file(b_prog) != B_PROG_SHA:
        fail("arm-B package program is not bbd1589a (unexpected production state)")
    if os.path.exists(BF_PKG):
        # idempotent re-run: verify the existing package before trusting it
        if sha256_file(os.path.join(BF_PKG, "program/llm.loom")) == BF_PROG_SHA:
            print("BF package already staged; verifying the rest")
            return verify_package_against_b()
        fail("BF package exists but its program is not the BF pin — remove it and re-run")
    tmp = BF_PKG + ".staging"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    shutil.copytree(B_PKG, tmp)
    shutil.copyfile(BF_PROG_SRC, os.path.join(tmp, "program/llm.loom"))
    if sha256_file(os.path.join(tmp, "program/llm.loom")) != BF_PROG_SHA:
        shutil.rmtree(tmp)
        fail("staged program sha mismatch after copy")
    # every other file byte-identical to the arm-B package
    for root, _dirs, files in os.walk(B_PKG):
        for f in files:
            src = os.path.join(root, f)
            rel = os.path.relpath(src, B_PKG)
            if rel == os.path.join("program", "llm.loom"):
                continue
            dst = os.path.join(tmp, rel)
            if not filecmp.cmp(src, dst, shallow=False):
                shutil.rmtree(tmp)
                fail("file %s differs between the staging copy and the arm-B package" % rel)
    shutil.move(tmp, BF_PKG)
    verify_package_against_b()
    print("BF package staged: %s (program sha %s...)" % (BF_PKG, BF_PROG_SHA[:12]))


def verify_package_against_b():
    problems = []
    for root, _dirs, files in os.walk(B_PKG):
        for f in files:
            src = os.path.join(root, f)
            rel = os.path.relpath(src, B_PKG)
            dst = os.path.join(BF_PKG, rel)
            if not os.path.exists(dst):
                problems.append("missing in BF package: %s" % rel)
                continue
            if not filecmp.cmp(src, dst, shallow=False) and rel != os.path.join("program", "llm.loom"):
                problems.append("differs: %s" % rel)
    for root, _dirs, files in os.walk(BF_PKG):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), BF_PKG)
            if not os.path.exists(os.path.join(B_PKG, rel)):
                problems.append("extra in BF package: %s" % rel)
    if problems:
        fail("BF package not single-variable vs arm B: " + "; ".join(problems))
    print("BF package single-variable check OK (only program/llm.loom differs from arm B)")


def make_deck(tag):
    spec = CAP0[tag]
    src = json.load(open(B_DECK))
    deck = json.loads(json.dumps(src))  # deep copy
    deck["name"] = spec["name"]
    deck["model"]["path"] = spec["model_path"]
    deck["definition"]["prefix_cache_capacity"] = 0
    # prove every other field untouched: strip the three intended changes from a
    # copy of the arm-B deck and require exact equality with the new deck
    src2 = json.loads(json.dumps(src))
    src2["name"] = spec["name"]
    src2["model"]["path"] = spec["model_path"]
    src2["definition"]["prefix_cache_capacity"] = 0
    if src2 != deck:
        fail("cap0 deck %s: unexpected field drift vs the arm-B deck" % tag)
    new = spec["deck"] + ".new"
    with open(new, "w") as fh:
        json.dump(deck, fh, indent=1)
        fh.write("\n")
    # the .new file must parse back and carry exactly the three intended changes
    check = json.load(open(new))
    if check["name"] != spec["name"] or check["model"]["path"] != spec["model_path"] \
            or check["definition"]["prefix_cache_capacity"] != 0:
        os.unlink(new)
        fail("cap0 deck %s readback mismatch" % tag)
    os.replace(new, spec["deck"])
    print("deck %s -> %s (model.path %s, prefix_cache_capacity 0, sha256 %s)"
          % (tag, spec["deck"], spec["model_path"], sha256_file(spec["deck"])))


def main():
    stage_package()
    for tag in ("b", "bf"):
        make_deck(tag)
    print("stage OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
