#!/usr/bin/env python3
"""Step 3: capture-pair instrument identity (the kl_build.sh check, revised for a
format pair).

kl_build.sh compares byte-identical capture pairs from one package. Here the pair is
fp8 vs fp4, so the storage.loom KV-geometry constants legitimately differ; the
identity claim is scoped to the instrument:

  1. hunk counts equal across the pair and equal the expected 3/2/5/5/1;
  2. prepare.loom, control.loom, service.loom, model.json byte-identical;
  3. the instrument delta is identical in both arms: for each of the five
     files the full (inserted, removed) line lists (arm vs its source pkg)
     are identical between the two arms -- the same instrument text landed in
     both. (Not a pure insertion: the storage slot-0 allocation and the
     control span-record block are rewritten around an scf.if on
     llm.capture_logits, keeping the original lines in the else branch.)
  4. for each of the five files the arm-pair diff equals the source-pair diff
     (the fp8<->fp4 difference is untouched by the capture patch);
  5. (supplement) every capture:begin/capture:end block is byte-identical
     across the pair (storage 2, prepare 5, control 3; llm/service carry the
     instrument as the plain insertions of check 3).

A mismatch on any of the five is a failure (exit 1).
"""
import difflib
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
SRC8 = os.path.join(HERE, "pkg-fp8", "program")
SRC4 = os.path.join(HERE, "pkg-fp4", "program")
FILES = ["llm.loom", "storage.loom", "prepare.loom", "control.loom",
         "service.loom"]


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def read_lines(path):
    return open(path).read().splitlines()


def ops(a_lines, b_lines):
    sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    added, removed, kinds = [], [], set()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        kinds.add(tag)
        if tag in ("insert", "replace"):
            added.extend(b_lines[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(a_lines[i1:i2])
    return added, removed, kinds


def capture_blocks(text):
    blocks, i = [], 0
    while True:
        s = text.find("// capture:begin", i)
        if s < 0:
            return blocks
        e = text.find("// capture:end", s)
        assert e > s, "capture:begin without capture:end"
        blocks.append(text[s:e + len("// capture:end")])
        i = e + len("// capture:end")


def main():
    a8 = os.path.join(HERE, "arm-fp8")
    a4 = os.path.join(HERE, "arm-fp4")
    out = {"schema": "fp4l2-instrument-identity/1", "checks": {}}
    ok = True

    # 1. hunk counts (from the two patch runs)
    def hunks_of(log):
        d = {}
        for ln in open(log):
            m = re.match(r"  patched \S+/program/(\S+) \((\d+) hunks\)", ln)
            if m:
                d[m.group(1)] = int(m.group(2))
        return d
    h8 = hunks_of(os.path.join(HERE, "patch-arm-fp8.log"))
    h4 = hunks_of(os.path.join(HERE, "patch-arm-fp4.log"))
    want = {"llm.loom": 3, "storage.loom": 2, "prepare.loom": 5,
            "control.loom": 5, "service.loom": 1}
    ok1 = h8 == h4 == want
    out["checks"]["hunk_counts"] = {"arm-fp8": h8, "arm-fp4": h4,
                                    "equal": h8 == h4, "as_expected": ok1}
    ok = ok and ok1

    # 2. byte-identical files
    identical, shas = [], {}
    for f in FILES + ["model.json"]:
        if f in FILES:
            p8, p4 = os.path.join(a8, "program", f), os.path.join(a4, "program", f)
        else:
            p8, p4 = os.path.join(a8, f), os.path.join(a4, f)
        if f in ("llm.loom", "storage.loom"):
            continue  # legitimately differ (geometry); checked in 3/4
        s8, s4 = sha256(p8), sha256(p4)
        shas[f] = {"arm-fp8": s8, "arm-fp4": s4}
        if s8 == s4:
            identical.append(f)
    out["checks"]["byte_identical"] = {"files": identical, "shas": shas,
                                       "expected": ["prepare.loom",
                                                    "control.loom",
                                                    "service.loom",
                                                    "model.json"]}
    ok = ok and identical == ["prepare.loom", "control.loom", "service.loom",
                              "model.json"]

    # 3. identical instrument delta in both arms (full inserted+removed lists)
    ins = {}
    ok3 = True
    for f in FILES:
        ad8, rm8, k8 = ops(read_lines(os.path.join(SRC8, f)),
                           read_lines(os.path.join(a8, "program", f)))
        ad4, rm4, k4 = ops(read_lines(os.path.join(SRC4, f)),
                           read_lines(os.path.join(a4, "program", f)))
        same = ad8 == ad4 and rm8 == rm4
        ins[f] = {"inserted_lines": len(ad8), "removed_lines": len(rm8),
                  "rewritten": "replace" in k8,
                  "identical_between_arms": same,
                  "delta_sha256": hashlib.sha256(
                      ("\u0001".join(ad8) + "\u0002" + "\u0001".join(rm8)).encode()
                  ).hexdigest()[:16]}
        ok3 = ok3 and same
    out["checks"]["instrument_delta"] = ins
    ok = ok and ok3

    # 4. arm-pair diff == source-pair diff, per file
    def changed(p_a, p_b):
        la, lb = read_lines(p_a), read_lines(p_b)
        sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
        return [(t, lb[j1:j2], la[i1:i2])
                for t, i1, i2, j1, j2 in sm.get_opcodes() if t != "equal"]
    diffs = {}
    ok4 = True
    for f in FILES:
        src_diff = changed(os.path.join(SRC8, f), os.path.join(SRC4, f))
        arm_diff = changed(os.path.join(a8, "program", f),
                           os.path.join(a4, "program", f))
        eq = src_diff == arm_diff
        diffs[f] = {"source_pair_ops": len(src_diff),
                    "arm_pair_ops": len(arm_diff),
                    "equal": eq}
        ok4 = ok4 and eq
    out["checks"]["pair_diff_invariance"] = diffs
    ok = ok and ok4

    # 5. marked capture blocks identical (where markers exist)
    cb = {}
    ok5 = True
    for f in FILES:
        b8 = capture_blocks(open(os.path.join(a8, "program", f)).read())
        b4 = capture_blocks(open(os.path.join(a4, "program", f)).read())
        cb[f] = {"blocks": len(b8), "identical": b8 == b4,
                 "block_shas": [hashlib.sha256(b.encode()).hexdigest()[:16]
                                for b in b8]}
        ok5 = ok5 and (len(b8) == 0 or b8 == b4)
    out["checks"]["marked_capture_blocks"] = cb
    ok = ok and ok5

    out["verdict"] = "identical" if ok else "MISMATCH"
    dest = os.path.join(CAMPAIGN, "records", "instrument-identity.json")
    with open(dest, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(json.dumps(out, indent=1))
    print("\nverdict:", out["verdict"], "(record %s)" % dest)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
