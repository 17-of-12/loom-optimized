#!/usr/bin/env python3
"""Run every W6-C L1.2 work dir through the rocjitsu bridge and record the results.

  python3 bridge/run_all.py [--only DIR[,DIR]] [--timeout 1200]

For each work dir listed in bridge/fixtures.json it removes any stale output buffers (so a
missing write is a real failure and not a leftover from the last lane), calls the pinned bridge
runner

  QUAL=/home/austinsr/rocjitsu-venus \
    lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh <workdir> <spec.json> <timeout>

captures rc / .run-stdout / .run-stderr, hashes the output buffers the harness wrote back,
snapshots the per-run plugin counters ($WORKDIR/plugin-out — run_bridge fills that while it
still holds the host-global run lock), and writes records/bridge-runs.json. It then runs
compare_pair.py so records/compare.json and records/mutation-control.json describe exactly the
run set that is recorded.

Partial runs (--only) merge into the existing records file, so a re-run of one arm does not
erase the other arms' evidence. run_bridge serialises on $GUEST/.run_bridge.lock, so these runs
are strictly one at a time.
"""
import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                     # w6c-porta-l12/
LEAN = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge"
RUNNER = os.path.join(LEAN, "run_bridge.sh")
EXTRACT = os.path.join(LEAN, "extract_counters.py")
QUAL = "/home/austinsr/rocjitsu-venus"
KERNEL = "inkling_attn_tile"


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def run_one(workdir, timeout):
    """One bridge invocation; return the record for that run."""
    for f in ("out.raw", "partial.raw"):
        p = os.path.join(workdir, f)
        if os.path.exists(p):
            os.remove(p)
    env = dict(os.environ, QUAL=QUAL)
    cmd = ["bash", RUNNER, workdir, os.path.join(workdir, "spec.json"), str(timeout)]
    started = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True,
                          timeout=timeout + 300, check=False)
    rec = {"workdir": os.path.relpath(workdir, ROOT), "kernel": KERNEL, "rc": proc.returncode,
           "run_utc": started,
           "cmd": f"QUAL={QUAL} {RUNNER} $PWD $PWD/spec.json {timeout}",
           "runner_stderr": proc.stderr.strip().splitlines()[:1]}
    for name in (".run-stdout", ".run-stderr"):
        p = os.path.join(workdir, name)
        rec[name] = open(p).read().strip() if os.path.exists(p) else None
    rec["outputs"] = {}
    for f, key in (("out.raw", "out"), ("partial.raw", "partial")):
        p = os.path.join(workdir, f)
        rec["outputs"][f] = sha(p) if os.path.exists(p) else "MISSING"
        if os.path.exists(p):
            rec["outputs"][f"{key}_bytes"] = os.path.getsize(p)
    hs = os.path.join(workdir, "inkling_attn_tile.hsaco")        # the thing under test
    rec["hsaco"] = sha(hs) if os.path.exists(hs) else "MISSING"
    rec["spec"] = json.load(open(os.path.join(workdir, "spec.json")))
    rec["spec_sha256"] = sha(os.path.join(workdir, "spec.json"))
    pout = os.path.join(workdir, "plugin-out")
    if os.path.isdir(pout):
        rec["plugin_logs"] = sorted(os.listdir(pout))
        try:
            rec["counters"] = json.loads(subprocess.run(
                [sys.executable, EXTRACT, pout, KERNEL], capture_output=True, text=True,
                check=True).stdout)
        except subprocess.CalledProcessError as exc:
            rec["counters_error"] = exc.stderr.strip()[:400]
    else:
        rec["plugin_logs"] = "MISSING"
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None, help="comma-separated dir names under bridge/")
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()
    fx = json.load(open(os.path.join(HERE, "fixtures.json")))
    all_names = list(fx["dirs"])
    names = (all_names if not args.only
             else [n for n in all_names if n in set(args.only.split(","))])
    missing = [n for n in names if not os.path.isdir(os.path.join(HERE, n))]
    if missing:
        raise SystemExit(f"missing work dirs: {missing}")
    doc_path = os.path.join(ROOT, "records/bridge-runs.json")
    runs = {}
    if os.path.exists(doc_path):
        runs = {r["workdir"]: r for r in json.load(open(doc_path)).get("runs", [])}
    for name in names:
        print(f"=== {name}", flush=True)
        runs[name] = dict(run_one(os.path.join(HERE, name), args.timeout),
                          config=fx["dirs"][name]["config"], arm=fx["dirs"][name]["arm"])
        print(f"    rc={runs[name]['rc']} out={runs[name]['outputs'].get('out.raw', '')[:16]} "
              f"partial={runs[name]['outputs'].get('partial.raw', '')[:16]}", flush=True)
    os.makedirs(os.path.join(ROOT, "records"), exist_ok=True)
    device = next((runs[n][".run-stderr"].splitlines()[0]
                   for n in names
                   if (runs[n].get(".run-stderr") or "").startswith("DEVICE")), None)
    ordered = [n for n in all_names if n in runs]
    doc = {"lane": "W6-C (halogen) Port A L1.2 — decode/split arm, non-zero kv_origin, "
                   "multi-tile",
           "date": datetime.date.today().isoformat(),
           "bridge": RUNNER, "device_line": device,
           "hsacos": fx["hsacos"], "hsaco_sources": fx["hsaco_sources"],
           "runs": [runs[n] for n in ordered],
           "gate": "records/compare.json",
           "controls": {"mutation": "records/mutation-control.json"},
           "counters": "records/plugin-counters.json"}
    with open(doc_path, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    counters = {r["workdir"]: r.get("counters", "unavailable")
                for r in doc["runs"] if r.get("rc") == 0}
    with open(os.path.join(ROOT, "records/plugin-counters.json"), "w") as fh:
        json.dump({"generated_by": "run_all.py", "extractor": EXTRACT, "runs": counters},
                  fh, indent=1)
        fh.write("\n")
    print(f"\nwrote records/bridge-runs.json ({len(ordered)}/{len(all_names)} dirs)")
    if all(os.path.exists(os.path.join(HERE, n, "out.raw")) for n in all_names):
        subprocess.run([sys.executable, os.path.join(HERE, "compare_pair.py")], check=True)
    else:
        print("compare_pair.py skipped: not every work dir has output buffers yet")


if __name__ == "__main__":
    main()
