#!/usr/bin/env python3
"""Static compile sweep: does the capture instrument break any KV-carrying kernel?

The capture patch adds one kernel (`g_logits_capture`), two config defs, a launch guard in
the advance body, a slot-0 allocation branch in storage, a capture epoch in control and a
forwarding root in service.  It does **not** edit a KV kernel body — that is the claim this
sweep measures: for each root below, the HSACO compiled from the *patched* program must be
byte-identical to the HSACO compiled from the *source* program, and the new root must
compile at all.

Card-free, ROCm-free: `loom-compile` 0.3.0 lower-only (the same binary and target the kv6
campaigns used).  Compiled one root at a time (`--root=`), which is the documented way to
compile a program of this size (AGENTS trap 10).

Writes records/compile-instrument.json; exit 0 iff every row is as expected.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
C2 = "/home/user/projects/loom-optimized/tools/c2"
ARMS = os.path.join(CAMPAIGN, "tmp", "arms")
COMPILE = os.path.join(CAMPAIGN, "tmp", "compile")
OUT = os.path.join(CAMPAIGN, "records", "compile-instrument.json")
LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
TARGET = "amdgpu:gfx1151"

# roots: the KV carriers the format change touches + the head the instrument clones
ROOTS = [
    "g_logits_export",
    "g_ink_kv_prep_store",
    "g_ink_attn_split_span_q1",
    "g_ink_attn_combine",
]
NEW_ROOT = "g_logits_capture"

SOURCES = {
    "A_int8so": f"{C2}/kvint8-apu-port-20261217/out/llm.int8so.loom",
    "B_int6g16": f"{C2}/kv6-apu-port-fix-20261219/out/llm.int6g16.loom",
    "B_int6opt": f"{C2}/kv6-optimized-combine-20261219/out/llm.int6opt.loom",
    # OPTIONAL, non-decisional anchor arm (fp8 KV, pre-int8 program)
    "C_fp8": f"{C2}/s52-restore-20261212/programs/base.loom",
}
PATCHED = {arm: f"{ARMS}/{arm}/program/llm.loom" for arm in SOURCES}


def compile_one(program, root, tag):
    hsaco = os.path.join(COMPILE, f"{tag}__{root}.hsaco")
    report = os.path.join(COMPILE, f"{tag}__{root}.report.json")
    cmd = [LOOM_COMPILE, program, f"--target={TARGET}", "--format=amdgpu-hsaco",
           f"--root=@{root}", f"--output={hsaco}", "--compile-report=details",
           f"--compile-report-output={report}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    row = {"program": program, "root": root, "rc": r.returncode,
           "stdout": r.stdout[-2000:], "stderr": r.stderr[-2000:]}
    if os.path.isfile(hsaco):
        import hashlib
        row["hsaco_sha256"] = hashlib.sha256(open(hsaco, "rb").read()).hexdigest()
        row["hsaco_bytes"] = os.path.getsize(hsaco)
    if os.path.isfile(report):
        rep = json.load(open(report))
        st = rep.get("status") or {}
        row["report_status"] = {"code": st.get("code"), "name": st.get("name")}
        tr = rep.get("target_resources") or {}
        row["resources"] = {
            "vgpr": (tr.get("vector") or {}).get("final", {}).get("register_count"),
            "sgpr": (tr.get("scalar") or {}).get("final", {}).get("register_count"),
            "occupancy_percent": tr.get("occupancy_percent"),
            "limiting_resource": tr.get("limiting_resource"),
        }
        # spill count, if the report names it
        for key in ("allocation", "memory"):
            blob = json.dumps(rep.get(key) or {})
            if "spill" in blob:
                row.setdefault("spill_key_found_in", key)
    return row


def main():
    os.makedirs(COMPILE, exist_ok=True)
    out = {"schema": "kv6l2-compile-instrument/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "compiler": LOOM_COMPILE, "target": TARGET,
           "claim": ("the capture patch does not touch a KV kernel body: patched-vs-source "
                     "HSACO is byte-identical for every pre-existing root, and the new root "
                     "compiles"),
           "rows": [], "checks": {}}
    ok = True

    # 1. pre-existing roots: patched vs source, same arm
    identical = {}
    for arm in SOURCES:
        for root in ROOTS:
            s = compile_one(SOURCES[arm], root, f"{arm}.src")
            p = compile_one(PATCHED[arm], root, f"{arm}.patched")
            s["state"] = "source"
            p["state"] = "patched"
            s["arm"], p["arm"] = arm, arm
            out["rows"] += [s, p]
            same = (s.get("rc") == 0 and p.get("rc") == 0
                    and s.get("hsaco_sha256") == p.get("hsaco_sha256"))
            identical[f"{arm}|{root}"] = {
                "source_rc": s.get("rc"), "patched_rc": p.get("rc"),
                "hsaco_identical": same,
                "hsaco_sha256": s.get("hsaco_sha256"),
                "resources": p.get("resources")}
            ok = ok and same
    out["checks"]["patched_equals_source"] = {
        "rows": identical, "status": "PASS" if ok else "FAIL"}

    # 2. the new root compiles, in every arm
    new_rows = {}
    ok2 = True
    for arm in PATCHED:
        r = compile_one(PATCHED[arm], NEW_ROOT, f"{arm}.patched")
        r["state"], r["arm"] = "patched", arm
        out["rows"].append(r)
        good = r.get("rc") == 0 and (r.get("report_status") or {}).get("code") == 0
        new_rows[arm] = {"rc": r.get("rc"), "report_status": r.get("report_status"),
                         "hsaco_sha256": r.get("hsaco_sha256"),
                         "hsaco_bytes": r.get("hsaco_bytes"),
                         "resources": r.get("resources"), "ok": good}
        ok2 = ok2 and good
    shas = {v["hsaco_sha256"] for v in new_rows.values()}
    new_rows["identical_across_arms"] = len(shas) == 1
    ok2 = ok2 and new_rows["identical_across_arms"]
    out["checks"]["new_root_g_logits_capture"] = {
        "rows": new_rows, "status": "PASS" if ok2 else "FAIL"}

    out["verdict"] = "PASS" if (ok and ok2) else "FAIL"
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for arm in SOURCES:
        for root in ROOTS:
            v = identical[f"{arm}|{root}"]
            print(f"{arm:10s} {root:26s} src_rc={v['source_rc']} pat_rc={v['patched_rc']} "
                  f"identical={v['hsaco_identical']} vgpr={v['resources']['vgpr']} "
                  f"occ={v['resources']['occupancy_percent']}")
    for arm, v in new_rows.items():
        if arm == "identical_across_arms":
            continue
        print(f"{arm:10s} {NEW_ROOT:26s} rc={v['rc']} bytes={v['hsaco_bytes']} "
              f"identical_across_arms={new_rows['identical_across_arms']}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())