#!/usr/bin/env python3
"""Build q2 (length=2) and q4 (length=4) fixtures for the q1-family attention kernels.

Adopted into this lane 2026-12-18 from work/verify-scaleout/gen_q2q4_fixtures.py
(investigation 7fdd3cb1-497f-4e11-905b-db80aeb83ab2; lane commit 7b9de5d4). See
Q2Q4-PROVENANCE.md for the full derivation and sha list.

Why these fixtures exist
  This lane originally only ever built q1 fixtures (runs/q1/int8 + variants, via
  gen_fixture_q1.py, whose constants are POOL, BLOCKS, TOKENS, SPANS, LAYER =
  1056, 66, 1, 1, 0 and LENGTH, START, ROW, FIRST = 1, 1040, 0, 0). The q2/q4
  kernels have compiled hsacos (work/opt2/compile/base__g_ink_attn_split_span_q{2,4}
  .hsaco, shas pinned in work/opt2/compile/compile-table.json results["base:q2"]/
  ["base:q4"]) but had no fixture anywhere in the campaign.

What the source says a valid q2/q4 fixture is
  (out/llm.int8.loom 5ade575f; bodies extracted in work/opt2/q{1,2,4}_body.txt)

    q1 L45640  %len_ok = index.cmp eq,  %length, %c1    1 query row
    q2 L46453  %len_ok = index.cmp eq,  %length, %c2    2 query rows
    q4 L47663  %len_ok = index.cmp uge, %length, %c3    4 query rows (cb step 4)

  All three share `kernel.launch.config workgroups(%spans, 8, 64)
  workgroup_size(96, 1, 1)` and the identical launch signature, and all read KV
  through the same arena recipe. With start=1040 the query rows sit at pool
  positions 1040..1043, so n_pages = pos_last//16 + 1 = 66 for every row — the
  same 66 pages the q1 arena holds, and the q1 int8 arena (sha 9a057f7c...) is
  reused byte-for-byte.

  Row 0's q_in/r_in are copied from the reference q1 fixture so row 0 can be
  checked against the q1 f64 oracle (row 0 of a q2/q4 run is byte-identical to
  the q1 base run — verified, see COMPARE-q2q4.txt). Rows 1..3 are separate
  seeded draws (same seeds the verify-scaleout lane used, so regeneration is
  byte-for-byte reproducible).

Safety: generation happens in a temp dir; if an existing adopted fixture dir
has a manifest, every regenerated file's sha must match the recorded sha before
anything is copied (fail-closed; never silently replaces payload bytes).

Usage: gen_fixture_q2q4.py
"""
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile

import numpy as np

LANE = os.path.dirname(os.path.abspath(__file__))
REF_Q1 = os.path.join(LANE, "runs", "q1", "int8")
OPT2_COMPILE = os.path.join(LANE, "..", "opt2", "compile")
POOL, BLOCKS, LAYER, START = 1056, 66, 0, 1040
MEMBER_INTS = 13                       # metadata.raw = 4 header ints + 9 span ints (52 B)
KERNELS = (("q2", 2), ("q4", 4))


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def row_q(ref, row):
    """Row 0 = reference q1 fixture row; rows 1..3 = seeded draws (lane seeds)."""
    if row < ref.shape[0]:
        return ref[row]
    return np.random.default_rng(20261217 + 1000 * row).uniform(
        -1.0, 1.0, size=(24, 16, 8)).astype(np.float32)


def row_r(ref, row):
    if row < ref.shape[0]:
        return ref[row]
    return np.random.default_rng(20261217 + 1000 * row + 7).uniform(
        -1.0, 1.0, size=(24, 16)).astype(np.float32)


def build(kern, tokens, tmp):
    d = os.path.join(tmp, kern)
    os.makedirs(d, exist_ok=True)
    ref_meta = open(os.path.join(REF_Q1, "metadata.raw"), "rb").read()
    assert len(ref_meta) == MEMBER_INTS * 4, len(ref_meta)
    ints = list(struct.unpack("<13i", ref_meta))
    assert ints[0] == 1 and ints[5] == START and ints[7] == 0 and ints[8] == 0, ints
    meta = struct.pack("<13i", *(ints[:4] + [tokens] + ints[5:]))
    origins = open(os.path.join(REF_Q1, "origins.raw"), "rb").read()
    assert len(origins) == 40 + 4 * BLOCKS, len(origins)   # rec[0].map_off = 40
    ref_q = np.frombuffer(open(os.path.join(REF_Q1, "q_in.raw"), "rb").read(),
                          dtype="<f4").reshape(1, 24, 16, 8)
    ref_r = np.frombuffer(open(os.path.join(REF_Q1, "r_in.raw"), "rb").read(),
                          dtype="<f4").reshape(1, 24, 16)
    q = np.stack([row_q(ref_q, t) for t in range(tokens)])
    r = np.stack([row_r(ref_r, t) for t in range(tokens)])
    assert np.array_equal(q[0], ref_q[0]) and np.array_equal(r[0], ref_r[0])

    hsaco_src = os.path.abspath(os.path.join(OPT2_COMPILE,
                                             "base__g_ink_attn_split_span_%s.hsaco" % kern))
    table = json.load(open(os.path.join(OPT2_COMPILE, "compile-table.json")))
    want = table["results"]["base:" + kern]["hsaco_sha256"]
    got = sha(hsaco_src)
    assert got == want, f"{hsaco_src}: {got} != compile-table pin {want}"

    with open(os.path.join(d, "arena.raw"), "wb") as fh:
        fh.write(open(os.path.join(REF_Q1, "arena.raw"), "rb").read())
    with open(os.path.join(d, "metadata.raw"), "wb") as fh:
        fh.write(meta)
    with open(os.path.join(d, "origins.raw"), "wb") as fh:
        fh.write(origins)
    with open(os.path.join(d, "q_in.raw"), "wb") as fh:
        fh.write(q.tobytes())
    with open(os.path.join(d, "r_in.raw"), "wb") as fh:
        fh.write(r.tobytes())
    with open(os.path.join(d, "rel_bias.raw"), "wb") as fh:
        fh.write(open(os.path.join(REF_Q1, "rel_bias.raw"), "rb").read())
    shutil.copyfile(hsaco_src, os.path.join(d, "kernel.hsaco"))
    args = ([{"type": "index", "value": tokens}, {"type": "index", "value": 1},
             {"type": "index", "value": BLOCKS}, {"type": "index", "value": POOL},
             {"type": "index", "value": LAYER}] +
            [{"type": "buffer", "role": "input", "file": f,
              "size_bytes": os.path.getsize(os.path.join(d, f))}
             for f in ("metadata.raw", "origins.raw", "q_in.raw", "r_in.raw",
                       "rel_bias.raw", "arena.raw")] +
            [{"type": "buffer", "role": "output", "file": f, "size_bytes": n, "init": 90}
             for f, n in (("pm.raw", tokens * 24 * 64 * 4),
                          ("pl.raw", tokens * 24 * 64 * 4),
                          ("po.raw", tokens * 24 * 64 * 16 * 8 * 4))])
    spec = {"hsaco": "kernel.hsaco", "kernel": "g_ink_attn_split_span_" + kern,
            "grid": [1, 8, 64], "block": [96, 1, 1], "args": args,
            "_meta": {"variant": "int8-base", "arena_format": "int8+f16scales",
                      "program": "out/llm.int8.loom 5ade575f (via opt2 compile table)",
                      "tokens": tokens, "spans": 1, "length": tokens, "start": START,
                      "row": 0, "first": 0, "sens": None,
                      "built_by": "work/l1-reader/gen_fixture_q2q4.py (adopted from "
                                  "work/verify-scaleout/gen_q2q4_fixtures.py)"}}
    with open(os.path.join(d, "spec.json"), "w") as fh:
        json.dump(spec, fh, indent=1)
    return d


def main():
    files_shown = {}
    with tempfile.TemporaryDirectory(prefix="genq2q4-") as tmp:
        built = {kern: build(kern, tokens, tmp) for kern, tokens in KERNELS}
        for kern, d in built.items():
            target = os.path.join(LANE, "runs", kern, "int8")
            manifest_path = os.path.join(os.path.dirname(target), "manifest.json")
            files = {f: sha(os.path.join(d, f)) for f in
                     ("arena.raw", "metadata.raw", "origins.raw", "q_in.raw",
                      "r_in.raw", "rel_bias.raw", "kernel.hsaco")}
            if os.path.exists(manifest_path):
                rec = json.load(open(manifest_path)).get("variants", {}).get("int8", {}) \
                    .get("files", {})
                for f, s in files.items():
                    if f in rec and rec[f] != s:
                        raise SystemExit(f"REPRODUCIBILITY FAILURE {kern}/{f}: "
                                         f"regenerated {s} != manifest {rec[f]}")
            if os.path.exists(target):
                for f in os.listdir(target):
                    if f in files and files[f] != sha(os.path.join(target, f)):
                        raise SystemExit(f"REPRODUCIBILITY FAILURE {kern}/{f}: "
                                         f"regenerated {files[f]} != on-disk "
                                         f"{sha(os.path.join(target, f))}")
            os.makedirs(target, exist_ok=True)
            for f in files:
                shutil.copyfile(os.path.join(d, f), os.path.join(target, f))
            with open(os.path.join(target, "spec.json"), "wb") as fh:
                fh.write(open(os.path.join(d, "spec.json"), "rb").read())
            stale = os.path.join(target, "manifest.json")   # lane-format arm manifest
            if os.path.exists(stale):
                os.remove(stale)
            os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
            man = {"kernel_family": f"{kern} ({2 if kern == 'q2' else 4} query rows, "
                                    "length eq 2 / uge 3)",
                   "params": {"pool": POOL, "blocks": BLOCKS, "tokens": 2 if kern == "q2" else 4,
                              "spans": 1, "layer": LAYER,
                              "length": 2 if kern == "q2" else 4,
                              "start": START, "row": 0, "first": 0},
                   "hsaco_source": os.path.abspath(os.path.join(OPT2_COMPILE,
                                        "base__g_ink_attn_split_span_%s.hsaco" % kern)),
                   "variants": {"int8": {"files": files, "spec": "spec.json"}}}
            with open(manifest_path, "w") as fh:
                json.dump(man, fh, indent=1, sort_keys=True)
            files_shown[kern] = files
            print(f"{kern} -> {target} (hsaco pinned to compile-table base:{kern})")
            for f in sorted(files):
                print(f"  %-14s {files[f]}" % f)
    print("OK: all fixtures regenerated byte-identically (or freshly built).")


if __name__ == "__main__":
    main()
