#!/usr/bin/env python3
"""Lane W15-C compile-parity driver.

Two questions:
  1. Device-kernel parity: do the 10 gfx1201 device roots that consume the arena
     (the six W2-D attn roots + the four mix/conv kernels the fixed hooks launch)
     produce byte-identical hsacos in the unpatched and fixed trees?  The W14-A
     fix touches command.def bodies only (host dispatch), which are outside
     device-root closures -- expected answer: zero hsaco delta, and the fixed
     tree's attn roots must still match W2-D's recorded build.json shas.
  2. Changed-root parity at link level: loom-link the command roots that contain
     the patched files (@inkling_model full dispatch graph, plus one root per
     patched file) --to=text in both trees and diff: expected delta is exactly
     the 5 conv-origin constant lines.

Usage: parity.py [--trees unpatched_tree tree] [--out build]
"""
import argparse
import difflib
import hashlib
import json
import os
import subprocess
import sys

LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LOOMLINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"

DEVICE_ROOTS = [
    "inkling_attn_tile", "inkling_attn_kv_append", "inkling_attn_post",
    "inkling_attn_prep", "inkling_attn_merge", "inkling_attn_conv_commit",
    "inkling_mix_states", "inkling_conv_res", "inkling_conv_commit",
    "inkling_conv_res_combine",
]
COMMAND_ROOTS = ["inkling_model", "inkling_hook_post_ffn", "inkling_hook_experts"]
# NOTE: the cross-check against W2-D's recorded hsacos reads
# w2d-porta-impl/build/tmp_ref/build.json directly (full shas, no transcription).


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run(cmd, timeout):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def module_order(tree):
    src = json.load(open(os.path.join(tree, "model.json")))["programs"]["source"]
    paths = []
    for item in src["inputs"]:
        if isinstance(item, dict):
            paths.append(item["path"])
            paths += [d for d in item.get("data", []) if d.endswith(".loom")]
        else:
            paths.append(item)
    paths += src["libraries"]
    return paths


def link_tree(tree, root, outpath):
    files = [os.path.join(tree, p) for p in module_order(tree)]
    return run([LOOMLINK] + files + [f"--root=@{root}", "--mode=link", "--to=text",
                                     f"--output={outpath}"], 600)


def compile_root(tree, root, outdir):
    link_loom = os.path.join(outdir, f"{root}.link.loom")
    hsaco = os.path.join(outdir, f"{root}.hsaco")
    report = os.path.join(outdir, f"{root}.report.json")
    row = {"root": root}
    rc, so, se = link_tree(tree, root, link_loom)
    if rc != 0:
        row.update(status="link_failed", link_rc=rc, error=(se or so).strip()[:2000])
        return row
    row["link_rc"] = 0
    row["linked_module_sha256"] = sha(link_loom)
    rc, so, se = run([LOOMC, link_loom, "--target=amdgpu:gfx1201", "--format=amdgpu-hsaco",
                      f"--output={hsaco}", "--compile-report=details",
                      f"--compile-report-output={report}"], 1800)
    row["compile_rc"] = rc
    if rc != 0:
        row.update(status="compile_failed", error=(se or so).strip()[:2000])
        return row
    rep = json.load(open(report))
    if rep.get("status", {}).get("code") != 0:
        row.update(status="compile_report_error", error=json.dumps(rep.get("status")))
        return row
    row.update(status="ok", hsaco_sha256=sha(hsaco), hsaco_bytes=os.path.getsize(hsaco),
               instruction_count=rep["emission"]["instruction_count"],
               occupancy_percent=rep["target_resources"].get("occupancy_percent"),
               spill_count=rep["allocation"]["spill_count"])
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trees", nargs=2, default=["unpatched_tree", "tree"])
    ap.add_argument("--out", default="build")
    args = ap.parse_args()
    unpatched, fixed = args.trees
    out = args.out
    result = {"record": "w15c-compile-parity", "date": "2026-12-16", "host": "venus",
              "toolchain": f"{LOOMC} / {LOOMLINK} (hrx_loom 0.3.0)",
              "target": "amdgpu:gfx1201", "trees": {"unpatched": unpatched, "fixed": fixed}}

    # ---- device roots ---------------------------------------------------------
    dev = {}
    for label, tree in (("unpatched", unpatched), ("fixed", fixed)):
        d = os.path.join(out, label)
        os.makedirs(d, exist_ok=True)
        for root in DEVICE_ROOTS:
            row = compile_root(tree, root, d)
            dev.setdefault(root, {})[label] = row
            st = row.get("status")
            extra = row.get("hsaco_sha256", "-")[:16] if st == "ok" else row.get("error", "")[:80]
            print(f"device {root:28s} {label:10s} {st} {extra}")
    result["device_roots"] = dev

    # ---- command roots (link only) --------------------------------------------
    cmd = {}
    for label, tree in (("unpatched", unpatched), ("fixed", fixed)):
        d = os.path.join(out, f"{label}_cmdlink")
        os.makedirs(d, exist_ok=True)
        for root in COMMAND_ROOTS:
            p = os.path.join(d, f"{root}.link.loom")
            rc, so, se = link_tree(tree, root, p)
            row = {"root": root, "link_rc": rc}
            if rc == 0:
                row["linked_module_sha256"] = sha(p)
                row["linked_module_bytes"] = os.path.getsize(p)
            else:
                row["error"] = (se or so).strip()[:2000]
            cmd.setdefault(root, {})[label] = row
            print(f"command {root:28s} {label:10s} rc={rc} "
                  f"{row.get('linked_module_sha256', row.get('error', ''))[:60]}")
    result["command_roots"] = cmd

    # ---- verdicts --------------------------------------------------------------
    hsaco_delta, same = [], []
    for root in DEVICE_ROOTS:
        u, f = dev[root].get("unpatched", {}), dev[root].get("fixed", {})
        if u.get("status") == "ok" and f.get("status") == "ok":
            (same if u["hsaco_sha256"] == f["hsaco_sha256"] else hsaco_delta).append(root)
        else:
            hsaco_delta.append(f"{root}(status u={u.get('status')} f={f.get('status')})")
    result["hsaco_byte_delta_set"] = hsaco_delta
    result["hsaco_identical_set"] = same

    # cross-check fixed attn roots against W2-D recorded build.json
    w2d_build = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/build/tmp_ref/build.json"
    xcheck = {}
    if os.path.isfile(w2d_build):
        rec = {r["root"]: r for r in json.load(open(w2d_build))["roots"]}
        for root in DEVICE_ROOTS:
            f = dev[root].get("fixed", {})
            if root in rec and f.get("status") == "ok" and rec[root].get("status") == "ok":
                xcheck[root] = {"w2d_recorded": rec[root]["hsaco_sha256"],
                                "w15c_fixed": f["hsaco_sha256"],
                                "identical": rec[root]["hsaco_sha256"] == f["hsaco_sha256"]}
    result["w2d_record_crosscheck"] = xcheck

    # command-root text diffs
    diffs = {}
    for root in COMMAND_ROOTS:
        u, f = cmd[root].get("unpatched", {}), cmd[root].get("fixed", {})
        if u.get("link_rc") == 0 and f.get("link_rc") == 0:
            a = open(os.path.join(out, "unpatched_cmdlink", f"{root}.link.loom")).read().splitlines()
            b = open(os.path.join(out, "fixed_cmdlink", f"{root}.link.loom")).read().splitlines()
            dl = [l for l in difflib.unified_diff(a, b, lineterm="", n=0)
                  if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
            diffs[root] = {"changed_lines": len(dl), "diff": dl}
        else:
            diffs[root] = {"error": "link failed on one side"}
    result["command_root_diffs"] = diffs

    with open(os.path.join(out, "parity.json"), "w") as fh:
        json.dump(result, fh, indent=1)
        fh.write("\n")
    print(f"\nhsaco byte-delta set: {hsaco_delta if hsaco_delta else 'EMPTY (all identical)'}")
    for root in COMMAND_ROOTS:
        d = diffs[root]
        print(f"command root {root}: {d.get('changed_lines', d.get('error'))} changed line(s)")
    print(f"wrote {out}/parity.json")


if __name__ == "__main__":
    main()