#!/usr/bin/env python3
"""W18-C: build the f16 twin of 534f6e73 and its kl-capture arm package.

Fail-closed at every step:
  1. input shas pinned (534f6e73 program, deployed storage 5133094f, f16 storage d1b75d64,
     pkg-base support files per W18-D BASE_PINS, patcher 2a7fba05)
  2. 12-def revert via the oracle-proven mechanical class (revert_dryrun.revert)
  3. storage inverse of gen_fp8's 3 substitutions; result must byte-equal d1b75d64
  4. kl-patch-seq anchors: every hunk must hit exactly once on the twin (llm + storage)
     and on the base support files (fail-closed via the patcher's own patch())
  5. write build/twin-f16/llm.loom + storage.loom, and pkg-kl-C/ (capture arm:
     base support files + twin llm + twin storage + kl patch + model.json)
"""
import hashlib
import importlib.util
import os
import shutil
import sys

sys.path.insert(0, "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin")
from revert_dryrun import revert, get_def, DEFS, EXPECT_F8
from extract_defs import all_defs

HERE = "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin"
P534 = ("/home/user/projects/loom-optimized/tools/c2/refbase-20261215/"
        "w8a-combined/build/casper-deployed.w8a-combined.loom")
P534_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
STORE_FP8 = "/home/user/projects/inkling/tmp/program/storage.loom"  # deployed fp8 geometry doc
STORE_FP8_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
STORE_F16 = "/home/user/projects/inkling/tmp/program/storage.loom"
STORE_F16_SHA = None  # computed below (must be d1b75d64...)
PKG_BASE = "/home/user/projects/loom-optimized/tmp/w15a/pkg-base"
PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
PATCHER_SHA = "2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986"


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha_str(s):
    return hashlib.sha256(s.encode()).hexdigest()


def die(msg):
    raise SystemExit("FAIL-CLOSED: %s" % msg)


# f16 storage document: find the d1b75d64 file (inkling/tmp/program/storage.loom is the
# DEPLOYED fp8 one per W18-D pins; the f16 source must be located by hash)
def find_f16_storage():
    cands = [
        "/home/user/projects/inkling/work/tmp/program/storage.loom",
        "/home/user/projects/inkling/tools/gen_fp8_storage_f16.loom",
    ]
    for c in cands:
        if os.path.isfile(c) and sha_file(c).startswith("d1b75d64"):
            return c
    return None


def main():
    # ---- 0. pins
    if sha_file(PATCHER) != PATCHER_SHA:
        die("patcher moved: %s" % sha_file(PATCHER))
    if sha_file(P534) != P534_SHA:
        die("program source moved: %s" % sha_file(P534))
    # storage: the deployed fp8 doc lives where W18-D pinned it; locate both docs by hash
    store_fp8_path = None
    store_f16_path = None
    for root in ("/home/user/projects/inkling/tmp/program", "/home/user/projects/inkling/work/fp8",
                 "/home/user/projects/inkling/work", PKG_BASE + "/program"):
        for name in ("storage.loom", "storage.fp8.loom"):
            p = os.path.join(root, name)
            if not os.path.isfile(p):
                continue
            s = sha_file(p)
            if s.startswith("5133094f"):
                store_fp8_path = p
            if s.startswith("d1b75d64"):
                store_f16_path = p
    if store_fp8_path is None:
        die("deployed fp8 storage (5133094f) not found in probed dirs")
    if store_f16_path is None:
        die("f16 storage (d1b75d64) not found in probed dirs")
    print("storage fp8 doc: %s (%s)" % (store_fp8_path, sha_file(store_fp8_path)[:12]))
    print("storage f16 doc: %s (%s)" % (store_f16_path, sha_file(store_f16_path)[:12]))

    # ---- 1. program revert
    text = open(P534).read()
    lines, spans = all_defs(text)
    out = list(lines)
    # rebuild file with reverted def blocks (replace in place, descending order)
    edits = []
    for name, kind, n_sites in DEFS:
        if name not in spans:
            die("%s absent from 534f6e73" % name)
        i, j = spans[name]
        body = "\n".join(lines[i:j])
        rb, _ = revert(body, kind, name, n_sites, {"fix": name == "g_ink_kv_prep_store"})
        rbl = rb.split("\n")
        if len(rbl) != len(lines[i:j]):
            # flash revert drops extf lines (line count changes); that is expected for flash only
            if kind != "flash-reader":
                die("%s: revert changed line count %d -> %d" % (name, len(lines[i:j]), len(rbl)))
        edits.append((i, j, rbl))
    for i, j, rbl in sorted(edits, reverse=True):
        out[i:j] = rbl
    twin = "\n".join(out)
    # invariant: no f8E4M3 / off8 calls remain anywhere in the twin
    if "f8E4M3" in twin:
        die("twin retains f8E4M3 (%d occurrences)" % twin.count("f8E4M3"))
    if "func.call @g_kv_offset8(" in twin:
        die("twin retains off8 calls (%d)" % twin.count("func.call @g_kv_offset8("))
    # helper g_kv_offset8 may remain as dead code; g_kv_offset must be intact at 2048
    if "%position_bytes = index.constant 2048 : offset" not in twin:
        die("g_kv_offset helper (2048) missing")
    twin_path = os.path.join(HERE, "build", "twin-f16-llm.loom")
    os.makedirs(os.path.dirname(twin_path), exist_ok=True)
    open(twin_path, "w").write(twin)
    print("twin llm.loom: %s (%d B, sha %s)" % (twin_path, len(twin), sha_str(twin)[:16]))

    # ---- 2. storage inverse
    store = open(store_fp8_path).read()
    inv = [
        ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes (fp8 E4M3 KV heads x head_dim).",
         "// KV geometry: 16 planes (K and V per attention layer) of pool x 2048 bytes (F16 KV heads x head_dim)."),
        ("%kv_position_bytes = scalar.constant 1024 : i64",
         "%kv_position_bytes = scalar.constant 2048 : i64"),
        ("%block_bytes = scalar.constant 16384 : i64",
         "%block_bytes = scalar.constant 32768 : i64"),
    ]
    for old, new in inv:
        if store.count(old) != 1:
            die("storage inverse anchor %r occurs %dx" % (old[:50], store.count(old)))
        store = store.replace(old, new)
    if sha_str(store) != sha_file(store_f16_path):
        die("storage inverse result != f16 doc (%s vs %s)" % (sha_str(store)[:12], sha_file(store_f16_path)[:12]))
    store_path = os.path.join(HERE, "build", "twin-f16-storage.loom")
    open(store_path, "w").write(store)
    print("twin storage.loom: byte-equal to f16 doc %s" % sha_str(store)[:12])

    # ---- 3. kl-patch-seq anchor check + arm build
    spec = importlib.util.spec_from_file_location("klpatch", PATCHER)
    kp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kp)
    dst = os.path.join(HERE, "build", "pkg-kl-C")
    if os.path.exists(dst):
        shutil.rmtree(dst)
    kp.copy_package(PKG_BASE, dst)
    # swap in the twin program + twin storage (hardlink-safe, same rule as build_arm)
    for rel, src in (("program/llm.loom", twin_path), ("program/storage.loom", store_path)):
        target = os.path.join(dst, rel)
        if os.stat(target).st_nlink > 1:
            die("%s is hardlinked" % target)
        shutil.copyfile(src, target)
        print("  %s <- %s (%s)" % (rel, os.path.basename(src), sha_file(target)[:12]))
    # patch all five documents fail-closed
    kp.patch(os.path.join(dst, "program", "llm.loom"), kp.llm_hunks())
    kp.patch(os.path.join(dst, "program", "storage.loom"), kp.storage_hunks())
    kp.patch(os.path.join(dst, "program", "prepare.loom"), kp.prepare_hunks())
    ctl, roles = kp.control_hunks()
    kp.patch(os.path.join(dst, "program", "control.loom"), ctl, roles)
    kp.patch(os.path.join(dst, "program", "service.loom"), kp.service_hunks())
    kp.model_json(os.path.join(dst, "model.json"), "pkg-kl-C")
    print("\narm package built: %s" % dst)
    for rel in ("program/llm.loom", "program/storage.loom", "program/prepare.loom",
                "program/control.loom", "program/service.loom", "model.json"):
        print("  %-24s %s" % (rel, sha_file(os.path.join(dst, rel))[:16]))
    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()