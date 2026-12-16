#!/usr/bin/env python3
"""build_arms.py — W18-D two-arm KL capture packages for 534f6e73 (B) vs 113c95b7 (A).

Builds BOTH capture packages with ONE patcher run (instrument-identity rule, docs/23 §Correction:
"both arms must carry an identical capture patch, and the patch text must be verified identical
between arms"), then asserts the identity rule fail-closed:

  1. every input sha verified before anything is written (named error on any mismatch);
  2. support files (storage/prepare/control/service/model.json) byte-identical between arms;
  3. the llm.loom diff between the capture pair is the same SIZE as the diff between the source
     pair (kl_build.sh rule, inkling:tools/c2/spangard-20261130/card/scripts/kl_build.sh);
  4. arm B's patched files compared against the package W15-A actually served (tmp/w15a/pkg-kl,
     built with patcher 123f69e): any delta must be the d2edf75 comment-only change, reported.

Usage: build_arms.py <work-dir>   (fresh dir; refuses if it already contains pkg-kl-A/pkg-kl-B)
Writes <work-dir>/pkg-kl-A, <work-dir>/pkg-kl-B and prints a sha table; the lane records its
stdout in evidence/.
"""
import difflib
import hashlib
import json
import os
import sys

sys.path.insert(0, "/home/user/projects/inkling/bin")
import importlib.util

PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
PATCHER_SHA = "2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986"  # commit d2edf75

PKG_BASE = "/home/user/projects/loom-optimized/tmp/w15a/pkg-base"
BASE_PINS = {  # production package pins (W15-A window.sh; read back 2026-12-16)
    "program/llm.loom": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
    "program/prepare.loom": "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
    "program/control.loom": "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633",
    "program/service.loom": "a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b",
    "program/storage.loom": "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f",
    "model.json": "00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607",
}
ARM_A_SRC = ("/home/user/projects/loom-optimized/tools/c2/refbase-20261215/"
             "w8a-combined/build/step0-pristine.loom")
ARM_A_SRC_SHA = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
ARM_A_CORROB = "/home/user/projects/inkling/tmp/reproduce/live/llm.loom"  # sha-checked campaign input; READ ONLY
W15A_KL = "/home/user/projects/loom-optimized/tmp/w15a/pkg-kl"  # served package K (patcher 123f69e)
SUPPORT = ["program/storage.loom", "program/prepare.loom", "program/control.loom",
           "program/service.loom", "model.json"]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def die(msg):
    raise SystemExit(f"FAIL-CLOSED: {msg}")


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    work = sys.argv[1]
    for d in ("pkg-kl-A", "pkg-kl-B"):
        if os.path.exists(os.path.join(work, d)):
            die(f"{work}/{d} exists; refusing to rebuild over it")

    # 1. input pins
    if sha(PATCHER) != PATCHER_SHA:
        die(f"patcher moved: {sha(PATCHER)} != {PATCHER_SHA}")
    for rel, want in BASE_PINS.items():
        got = sha(os.path.join(PKG_BASE, rel))
        if got != want:
            die(f"base package {rel}: {got} != {want}")
    if sha(ARM_A_SRC) != ARM_A_SRC_SHA:
        die(f"arm A source {ARM_A_SRC}: {sha(ARM_A_SRC)} != {ARM_A_SRC_SHA}")
    if sha(ARM_A_CORROB) != ARM_A_SRC_SHA:
        die(f"arm A corroborating copy {ARM_A_CORROB} moved — re-pin or drop it")

    # import the pinned patcher
    spec = importlib.util.spec_from_file_location("klpatch", PATCHER)
    klpatch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(klpatch)

    # 2. build both arms (one patcher version; build_arm is fail-closed on every anchor)
    os.makedirs(work, exist_ok=True)
    dstB = os.path.join(work, "pkg-kl-B")
    dstA = os.path.join(work, "pkg-kl-A")
    print("=== arm B (candidate 534f6e73) ===")
    klpatch.build_arm(PKG_BASE, dstB)
    print("=== arm A (reference 113c95b7, llm.loom override) ===")
    klpatch.build_arm(PKG_BASE, dstA, llm_override=ARM_A_SRC)

    # 3. identity rule
    print("=== identity checks ===")
    for rel in SUPPORT:
        a, b = sha(os.path.join(dstA, rel)), sha(os.path.join(dstB, rel))
        if a != b:
            die(f"support file differs between arms: {rel} A={a} B={b}")
        print(f"  support identical: {rel} {a[:16]}…")

    def nlines_diff(p, q):
        with open(p) as f1, open(q) as f2:
            d = list(difflib.unified_diff(f1.readlines(), f2.readlines(), n=0))
        return sum(1 for x in d if x.startswith(("+", "-")) and not x.startswith(("+++", "---")))

    src_diff = nlines_diff(ARM_A_SRC, os.path.join(PKG_BASE, "program/llm.loom"))
    cap_diff = nlines_diff(os.path.join(dstA, "program/llm.loom"),
                           os.path.join(dstB, "program/llm.loom"))
    print(f"  llm.loom diff source pair: {src_diff} +/- lines; capture pair: {cap_diff} +/- lines")
    if src_diff != cap_diff:
        die("capture-pair diff size != source-pair diff size (instrument identity broken)")

    # 4. comparison against the package W15-A served (patcher text drift must be comment-only)
    print("=== arm B vs W15-A served package (patcher 123f69e -> d2edf75) ===")
    for rel in ["program/llm.loom", "program/storage.loom", "program/prepare.loom",
                "program/control.loom", "program/service.loom", "model.json"]:
        new, old = os.path.join(dstB, rel), os.path.join(W15A_KL, rel)
        if not os.path.exists(old):
            print(f"  {rel}: no W15-A counterpart")
            continue
        if sha(new) == sha(old):
            print(f"  {rel}: IDENTICAL to W15-A served package")
        else:
            n = nlines_diff(old, new)
            print(f"  {rel}: DIFFERS from W15-A served package ({n} +/- lines) — inspect")

    # 5. sha table
    print("=== output shas ===")
    out = {}
    for arm in ("pkg-kl-A", "pkg-kl-B"):
        for rel in sorted(os.listdir(os.path.join(work, arm))):
            p = os.path.join(work, arm, rel)
            if os.path.isfile(p) and not os.path.islink(p):
                out[f"{arm}/{rel}"] = sha(p)
        prog = os.path.join(work, arm, "program")
        for rel in sorted(os.listdir(prog)):
            out[f"{arm}/program/{rel}"] = sha(os.path.join(prog, rel))
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
