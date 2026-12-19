#!/usr/bin/env python3
"""Two-file instrument identity for the kv6 L2 capture pair (card-free).

`kl_build.sh` (the docs/23 build gate) requires the capture instrument to be identical in
both arms — the *arms*, not the sources.  For a format-preserving variant that means
`storage.loom` byte-identical; docs/23 §"Three things the identity rule forces" amends this
for a **format change**: support files identical *except* `storage.loom`, whose diff must be
exactly the KV geometry constants, and the amendment must be checked, not assumed.

This script performs that check on the files that exist in the repo: `llm.loom` and
`storage.loom`.  It is the same test as `apu-kv-fp4-l2-20261210/work/check_identity.py`
(checks 1-5) restricted to two files, with the *format diff* additionally classified line
by line so the amendment claim ("4 constants, nothing else") is measured rather than
asserted.

`prepare.loom`, `control.loom`, `service.loom` and `model.json` are byte-identical between
the APU arms by construction (the format change touches only the KV-carrying kernels and the
four storage constants), but they are not in this repo — so this script reports
NOT_AVAILABLE_LOCALLY for them and the record says PARTIAL.

Exit: 0 all checks pass, 1 a check failed, 2 setup error.
"""
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
C2 = "/home/user/projects/loom-optimized/tools/c2"
PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
SCRATCH = os.path.join(CAMPAIGN, "tmp", "arms")
OUT = os.path.join(CAMPAIGN, "records", "instrument-identity-partial.json")

ARMS = {
    "A_int8so": {
        "llm.loom": f"{C2}/kvint8-apu-port-20261217/out/llm.int8so.loom",
        "storage.loom": f"{C2}/kvint8-apu-port-20261217/out/storage.int8.loom",
    },
    "B_int6g16": {
        "llm.loom": f"{C2}/kv6-apu-port-fix-20261219/out/llm.int6g16.loom",
        "storage.loom": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom",
    },
    "B_int6opt": {
        "llm.loom": f"{C2}/kv6-optimized-combine-20261219/out/llm.int6opt.loom",
        "storage.loom": f"{C2}/kv6-optimized-combine-20261219/out/storage.int6g16.loom",
    },
    # OPTIONAL, non-decisional: the pre-int8 fp8-KV APU program (s52-restore base c8ab834b +
    # storage.rebase-fp8 5133094f). Included so the anchor/compile/identity claims already
    # cover it if a lane buys the extra anchor arm.
    "C_fp8": {
        "llm.loom": f"{C2}/s52-restore-20261212/programs/base.loom",
        "storage.loom": f"{C2}/apu-rebase-20261206/out/storage.rebase-fp8.loom",
    },
}
HUNK_FUNC = {"llm.loom": "llm_hunks", "storage.loom": "storage_hunks"}
BLOCK_RE = re.compile(r"// capture:begin\n(.*?)// capture:end\n", re.S)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pairs(mod, filename):
    ret = getattr(mod, HUNK_FUNC[filename])()
    if isinstance(ret, tuple) and len(ret) == 2 and isinstance(ret[0], list):
        ret = ret[0]
    return [(x[0], x[1]) if isinstance(x, tuple) else x for x in ret]


def line_ops(a_lines, b_lines):
    sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    added, removed, kinds = [], [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        kinds.append(tag)
        if tag in ("insert", "replace"):
            added.extend(b_lines[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(a_lines[i1:i2])
    return {"ops": len(kinds), "kinds": sorted(set(kinds)),
            "added": len(added), "removed": len(removed),
            "added_lines": added, "removed_lines": removed,
            "added_sha": hashlib.sha256("\n".join(added).encode()).hexdigest()[:16],
            "removed_sha": hashlib.sha256("\n".join(removed).encode()).hexdigest()[:16]}


def blocks(path):
    text = open(path).read()
    return [hashlib.sha256(m.group(1).encode()).hexdigest()[:16] for m in BLOCK_RE.finditer(text)]


def main():
    if not os.path.isfile(PATCHER):
        sys.exit(f"patcher missing: {PATCHER}")
    spec = importlib.util.spec_from_file_location("kl_patch_seq", PATCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    if os.path.isdir(SCRATCH):
        shutil.rmtree(SCRATCH)
    out = {
        "schema": "kv6l2-instrument-identity-partial/1",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "patcher": {"path": PATCHER, "sha256": sha256(PATCHER)},
        "scope": "llm.loom + storage.loom only (the two files the format change touches and "
                 "the only two APU arm files present in this repo)",
        "not_available_locally": ["prepare.loom", "control.loom", "service.loom", "model.json"],
        "arms": {},
        "checks": {},
    }

    src_lines = {}
    for arm, files in ARMS.items():
        dst = os.path.join(SCRATCH, arm)
        os.makedirs(os.path.join(dst, "program"), exist_ok=True)
        entry = {"files": {}}
        for filename, src in files.items():
            if not os.path.isfile(src):
                sys.exit(f"missing source {src}")
            shutil.copyfile(src, os.path.join(dst, "program", filename))
            src_lines[(arm, filename)] = open(src).read().splitlines()
            entry["files"][filename] = {"source_path": src, "source_sha256": sha256(src)}
        # apply the instrument with the patcher's own fail-closed patch()
        for filename in files:
            target = os.path.join(dst, "program", filename)
            h = pairs(mod, filename)
            try:
                mod.patch(target, h)
            except SystemExit as exc:
                out["checks"]["apply"] = {"status": "FAIL", "error": str(exc)}
                with open(OUT, "w") as f:
                    json.dump(out, f, indent=1)
                print(f"APPLY FAILED {arm}/{filename}: {exc}")
                return 1
            entry["files"][filename]["arm_sha256"] = sha256(target)
            entry["files"][filename]["hunk_count"] = len(h)
            entry["files"][filename]["capture_blocks"] = blocks(target)
            entry["files"][filename]["instrument_delta"] = line_ops(
                src_lines[(arm, filename)], open(target).read().splitlines())
        out["arms"][arm] = entry

    # ---- check 1: hunk counts equal and as expected (llm 3, storage 2) ----
    counts = {arm: {fn: v["hunk_count"] for fn, v in e["files"].items()}
              for arm, e in out["arms"].items()}
    expected = {"llm.loom": 3, "storage.loom": 2}
    ok1 = all(all(c[fn] == expected[fn] for fn in expected) for c in counts.values()) \
        and all(counts[a] == counts["A_int8so"] for a in counts)
    out["checks"]["hunk_counts"] = {"per_arm": counts, "expected": expected, "status":
                                    "PASS" if ok1 else "FAIL"}

    # ---- check 2: instrument delta identical between arms, per file ----
    deltas = {}
    ok2 = True
    for fn in HUNK_FUNC:
        per = {arm: out["arms"][arm]["files"][fn]["instrument_delta"] for arm in ARMS}
        same = len({(per[a]["added_sha"], per[a]["removed_sha"], per[a]["added"],
                     per[a]["removed"]) for a in per}) == 1
        ok2 = ok2 and same
        deltas[fn] = {a: {k: per[a][k] for k in ("ops", "kinds", "added", "removed",
                                                 "added_sha", "removed_sha")} for a in per}
        deltas[fn]["identical_between_arms"] = same
    out["checks"]["instrument_delta_identical"] = {"per_file": deltas,
                                                  "status": "PASS" if ok2 else "FAIL"}

    # ---- check 3: arm-pair diff equals source-pair diff (the instrument is a pure
    # insertion w.r.t. the format diff: the pair's differing line count is untouched) ----
    pairsets = [("A_int8so", "B_int6g16"), ("A_int8so", "B_int6opt"),
                ("B_int6g16", "B_int6opt"), ("A_int8so", "C_fp8")]
    ok3 = True
    pair_rows = {}
    for a, b in pairsets:
        for fn in HUNK_FUNC:
            src_op = line_ops(src_lines[(a, fn)], src_lines[(b, fn)])
            arm_op = line_ops(open(os.path.join(SCRATCH, a, "program", fn)).read().splitlines(),
                              open(os.path.join(SCRATCH, b, "program", fn)).read().splitlines())
            same = src_op["ops"] == arm_op["ops"]
            ok3 = ok3 and same
            pair_rows[f"{a}|{b}|{fn}"] = {
                "source_pair_ops": src_op["ops"], "arm_pair_ops": arm_op["ops"],
                "equal": same,
                "source_pair_kinds": src_op["kinds"], "arm_pair_kinds": arm_op["kinds"]}
    out["checks"]["pair_diff_invariance"] = {"rows": pair_rows,
                                             "status": "PASS" if ok3 else "FAIL"}

    # ---- check 4: capture blocks identical across arms ----
    ok4 = True
    blk = {}
    for fn in HUNK_FUNC:
        per = {arm: out["arms"][arm]["files"][fn]["capture_blocks"] for arm in ARMS}
        same = len({tuple(v) for v in per.values()}) == 1
        ok4 = ok4 and same
        blk[fn] = {"per_arm": per, "identical": same}
    out["checks"]["capture_blocks_identical"] = {"per_file": blk,
                                                 "status": "PASS" if ok4 else "FAIL"}

    # ---- check 5 (the docs/23 amendment): the storage source diff is exactly the format
    # constants — every differing non-comment line, named ----
    store_pairs = {}
    ok5 = True
    for a, b in (("A_int8so", "B_int6g16"), ("A_int8so", "B_int6opt")):
        d = line_ops(src_lines[(a, "storage.loom")], src_lines[(b, "storage.loom")])
        code_removed = [l.strip() for l in d["removed_lines"] if not l.strip().startswith("//")]
        code_added = [l.strip() for l in d["added_lines"] if not l.strip().startswith("//")]
        named = []
        for ro, rn in zip(code_removed, code_added) if code_removed and len(code_removed) == len(code_added) else []:
            named.append({"from": ro, "to": rn})
        # the constant names involved (measured from the text, not assumed)
        names = sorted({re.match(r"(%\w+)\s*=", x).group(1) for x in code_added
                        if re.match(r"%\w+\s*=", x)})
        good = (len(code_removed) == 4 and len(code_added) == 4)
        ok5 = ok5 and good
        store_pairs[f"{a}|{b}"] = {
            "code_lines_removed": len(code_removed), "code_lines_added": len(code_added),
            "comment_lines_removed": d["removed"] - len(code_removed),
            "comment_lines_added": d["added"] - len(code_added),
            "constants": named, "constant_names": names, "four_constant_claim": good,
            "removed": code_removed, "added": code_added}
    out["checks"]["storage_format_diff_is_4_constants"] = {
        "pairs": store_pairs, "status": "PASS" if ok5 else "FAIL"}

    # ---- the capture tail's arithmetic must match storage's feedback region ----
    # prepare.loom/control.loom carry `hidden_row = 36864` and tail =
    # max(maximum*36864, span_capacity*4); storage.loom's %feedback_bytes must be the same
    # expression on the same %hidden_row for the tail to land where g_logits_capture writes.
    tail_checks = {}
    ok6 = True
    for arm, files in ARMS.items():
        txt = open(os.path.join(SCRATCH, arm, "program", "storage.loom")).read()
        hidden = re.search(r"%hidden_row = scalar\.constant (\d+) : i64", txt)
        resid = re.search(r"%residual_bytes = scalar\.muli %maximum, %hidden_row", txt)
        floor = re.search(r"%feedback_bytes = scalar\.maxui %residual_bytes, %span_floor", txt)
        got = {"hidden_row": int(hidden.group(1)) if hidden else None,
               "residual_expr": bool(resid), "feedback_maxui": bool(floor)}
        got["matches_prepare_constant_36864"] = got["hidden_row"] == 36864
        ok6 = ok6 and got["matches_prepare_constant_36864"] and got["residual_expr"] and got["feedback_maxui"]
        tail_checks[arm] = got
    out["checks"]["capture_tail_arithmetic"] = {"per_arm": tail_checks,
                                                "status": "PASS" if ok6 else "FAIL"}

    all_ok = all(v["status"] == "PASS" for v in out["checks"].values())
    out["verdict"] = "IDENTICAL_PARTIAL" if all_ok else "MISMATCH"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for name, v in out["checks"].items():
        print(f"CHECK {name:38s} {v['status']}")
    for fn, d in out["checks"]["instrument_delta_identical"]["per_file"].items():
        a = d["A_int8so"]
        print(f"  {fn:12s} delta ops={a['ops']} added={a['added']} removed={a['removed']} "
              f"added_sha={a['added_sha']} removed_sha={a['removed_sha']} "
              f"identical={d['identical_between_arms']}")
    for k, v in out["checks"]["storage_format_diff_is_4_constants"]["pairs"].items():
        print(f"  storage {k}: {v['code_lines_removed']} code lines -> {v['code_lines_added']}"
              f" constants={v['constant_names']} four_constant_claim={v['four_constant_claim']}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())