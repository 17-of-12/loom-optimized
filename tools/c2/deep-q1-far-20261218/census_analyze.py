#!/usr/bin/env python3
"""Census analyzer for the deep-q1-far FAR fixture run.

Parses <rundir>/plugin-out/*.log + .run-stderr and emits the run record:
rc, harness line, q1 dispatch wave_instructions + per-mnemonic mix + family
split, tick span, warnings, output sizes; plus the comparison basis against
the R8 66-page NEAR-dominated census recorded at
kvint8-apu-port-20261217/records/l1-scaleout.json (same hsaco 5a417466...).

Usage: census_analyze.py <rundir> [--json out.json]
"""
import argparse
import glob
import hashlib
import json
import os
import re

Q1 = "g_ink_attn_split_span_q1"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    d = a.rundir
    out = {"rundir": d}

    err = open(os.path.join(d, ".run-stderr"), errors="replace").read()
    out["bridge_stderr"] = err.strip().splitlines()
    m = re.search(r"harness: ok kernel=(\S+) grid=(\[[^\]]+\]) block=(\[[^\]]+\]) args=(\d+)", err)
    out["harness_ok"] = bool(m)
    if m:
        out["harness"] = dict(kernel=m.group(1), grid=m.group(2),
                              block=m.group(3), args=int(m.group(4)))
    out["warnings"] = [l for l in err.splitlines()
                       if re.search(r"warn|error|fail", l, re.I) and "harness: ok" not in l]

    # instruction mix
    q1rec = None
    all_dispatches = []
    for line in open(os.path.join(d, "plugin-out", "instruction-mix.log")):
        j = json.loads(line)
        all_dispatches.append(dict(id=j["dispatch_id"], kernel=j["kernel_name"],
                                   wave_instructions=j["wave_instructions"]))
        if j["kernel_name"] == Q1:
            q1rec = j
    assert q1rec is not None, "no q1 dispatch in instruction-mix.log"
    out["dispatches"] = all_dispatches
    waves = q1rec["workgroups"] * q1rec["waves_per_workgroup"]
    out["q1"] = dict(
        dispatch_id=q1rec["dispatch_id"], grid=q1rec["grid"],
        workgroup=q1rec["workgroup"], workgroups=q1rec["workgroups"],
        waves_per_workgroup=q1rec["waves_per_workgroup"], waves=waves,
        wave_instructions=q1rec["wave_instructions"],
        unique_mnemonics=q1rec["unique_mnemonics"],
        families=q1rec["families"],
        mnemonics={k: v["executions"] for k, v in q1rec["mnemonics"].items()},
    )
    # throughput wall time for the q1 dispatch
    for line in open(os.path.join(d, "plugin-out", "throughput.log")):
        j = json.loads(line)
        if j["kernel_name"] == Q1:
            out["q1"]["wall_seconds_host"] = j["wall_seconds"]
            out["q1"]["mips"] = j["mips"]
    # tick span
    env = None
    wg_sum = 0
    for line in open(os.path.join(d, "plugin-out", "tick-span.log")):
        j = json.loads(line)
        if j["dispatch_id"] != q1rec["dispatch_id"]:
            continue
        if j["schema"].endswith(".wg"):
            wg_sum += j["ticks"]
        else:
            env = j
    if env:
        out["q1"]["tick_span"] = dict(
            dispatch_envelope_simulated_ticks=env["simulated_ticks"],
            per_wg_ticks_sum=wg_sum,
            first_wg_begin_tick=env["first_wg_begin_tick"],
            last_wg_end_tick=env["last_wg_end_tick"],
            waves_dispatched=env["waves_dispatched"],
            waves_halted=env["waves_halted"],
            note="simulated ticks are NOT cycles (emulator has no cycle model)")

    # outputs
    out["outputs"] = {}
    for name in ("pm.raw", "pl.raw", "po.raw"):
        p = os.path.join(d, name)
        out["outputs"][name] = dict(bytes=os.path.getsize(p), sha256=sha(p))
    out["inputs"] = {}
    for name in ("arena.raw", "metadata.raw", "origins.raw", "q_in.raw",
                 "r_in.raw", "rel_bias.raw"):
        p = os.path.join(d, name)
        out["inputs"][name] = dict(bytes=os.path.getsize(p), sha256=sha(p))
    out["spec_sha256"] = sha(os.path.join(d, "spec.json"))
    hsaco = json.load(open(os.path.join(d, "spec.json")))["hsaco"]
    out["hsaco"] = dict(path=hsaco, sha256=sha(hsaco))

    print(json.dumps(out, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")


if __name__ == "__main__":
    main()