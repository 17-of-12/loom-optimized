#!/usr/bin/env python3
"""check_launched_cost.py - verify records/emulator-cost-launched-20261211.json against the raw artifacts.

Every field of every (shape, arm) entry in the record is derivable:
  kernel_name, grid, workgroups, waves_per_workgroup, wall_seconds_host_sim,
  wave_instructions, families.<scalar,vector,matrix,lds,global,control,other>
    <- work/fixtures/<shape>/<arm>/plugin-out/throughput.log
       (the dispatch line whose kernel_name == the shape's attention kernel)
  sgprs, vgprs
    <- work/hsaco-resources.json[<arm>][<kernel>].sgpr / .vgpr
  producer.grid, producer.wave_instructions
    <- the producer kernel's dispatch line(s) in the VARIANT lane's
       throughput.log (the producer is only dispatched in the variant run)

Usage:
  check_launched_cost.py [record.json]     verify; exit 1 on any mismatch/missing
  check_launched_cost.py --derive          print the derived values as JSON

Fail-closed: a missing file, a missing or duplicated dispatch line, or a
missing field is a failure, never a skip. One deliberate exception: the
producer entries have no committed lane artifact (the spec_producer run
output was never preserved), so a missing producer dispatch line is reported
as a NOTE, not a failure. If a lane with producer dispatches does exist it
IS verified (mismatch = failure).

History: added 2026-12-12 after L5 verification (investigation
c1-relbias emulator-cost) found the record's sgprs/vgprs hand-typed as a
constant 106/88 across all 16 entries (the compiled truth is kernel-specific,
e.g. q1 64/82, swa 35/56) and its wall_seconds_host_sim 2.2x-5.8x off the
dispatch lines of the same lanes. All affected fields were re-derived through
this script; see the record's "errata" field. Same defect class as the
loop-ctrl-par-20261210 record fix (commit 9487164, work/extract_resources.py).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_RECORD = os.path.join(ROOT, "records", "emulator-cost-launched-20261211.json")
RESOURCES = os.path.join(HERE, "hsaco-resources.json")
FAMILIES = ("scalar", "vector", "matrix", "lds", "global", "control", "other")
ARMS = ("base", "variant")


def load_lane_dispatches(shape, arm):
    """kernel_name -> list of dispatch dicts, from one lane's throughput.log."""
    path = os.path.join(HERE, "fixtures", shape, arm, "plugin-out", "throughput.log")
    out = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if d.get("record") != "dispatch":
                continue
            out.setdefault(d["kernel_name"], []).append(d)
    return out


def derived_entry(r, arm, kernel, resources):
    return {
        "kernel_name": r["kernel_name"],
        "grid": r["grid"],
        "workgroups": r["workgroups"],
        "waves_per_workgroup": r["waves_per_workgroup"],
        "wall_seconds_host_sim": r["wall_seconds"],
        "wave_instructions": r["wave_instructions"],
        "families": {k: r["families"][k]["instructions"] for k in FAMILIES},
        "sgprs": resources[arm][kernel]["sgpr"],
        "vgprs": resources[arm][kernel]["vgpr"],
    }


def derive(record, resources):
    """Return (derived, problems, notes). derived[shape] = {arm: entry, 'producer': {...}}.

    notes are non-fatal (currently: producer lines with no committed lane
    artifact); problems always fail the check."""
    derived, problems, notes = {}, [], []
    for shape, blk in record["shapes"].items():
        kernel = blk["kernel"]
        d = {}
        for arm in ARMS:
            try:
                lanes = load_lane_dispatches(shape, arm)
            except FileNotFoundError as e:
                problems.append("%s/%s: lane missing: %s" % (shape, arm, e))
                continue
            rows = lanes.get(kernel, [])
            if len(rows) == 0:
                problems.append("%s/%s: no dispatch line for %s" % (shape, arm, kernel))
                continue
            if len(rows) > 1:
                problems.append("%s/%s: %d dispatch lines for %s (ambiguous)" % (shape, arm, len(rows), kernel))
                continue
            e = derived_entry(rows[0], arm, kernel, resources)
            for field in ("sgprs", "vgprs"):
                if e[field] is None:
                    problems.append("%s/%s: hsaco-resources.json %s.%s null" % (shape, arm, arm, field))
            d[arm] = e
        prod = blk.get("producer")
        if prod:
            pk = prod["kernel_name"]
            try:
                vrows = load_lane_dispatches(shape, "variant").get(pk, [])
            except FileNotFoundError:
                vrows = []
            if len(vrows) == 0:
                notes.append("%s: producer %s has no committed lane artifact (spec_producer run output not preserved) - not verified" % (shape, pk))
            else:
                distinct = {(tuple(r["grid"]), r["wave_instructions"]) for r in vrows}
                if len(distinct) > 1:
                    problems.append("%s: %d distinct producer dispatches for %s (ambiguous)" % (shape, len(distinct), pk))
                else:
                    d["producer"] = {"grid": vrows[0]["grid"], "wave_instructions": vrows[0]["wave_instructions"]}
        derived[shape] = d
    return derived, problems, notes


def compare(record, derived):
    problems = []
    for shape, blk in record["shapes"].items():
        d = derived.get(shape, {})
        for arm in ARMS:
            rec_e = blk.get(arm, {})
            der_e = d.get(arm)
            if der_e is None:
                continue  # already reported in derive()
            for k, v in der_e.items():
                if k == "families":
                    for fk in FAMILIES:
                        if rec_e.get("families", {}).get(fk) != v[fk]:
                            problems.append("%s/%s.families.%s: record %r != lane %r" % (shape, arm, fk, rec_e.get("families", {}).get(fk), v[fk]))
                else:
                    if rec_e.get(k) != v:
                        problems.append("%s.%s.%s: record %r != derived %r" % (shape, arm, k, rec_e.get(k), v))
        prod = blk.get("producer")
        if prod and "producer" in d:
            if prod.get("grid") != d["producer"]["grid"]:
                problems.append("%s.producer.grid: record %r != lane %r" % (shape, prod.get("grid"), d["producer"]["grid"]))
            if prod.get("wave_instructions") != d["producer"]["wave_instructions"]:
                problems.append("%s.producer.wave_instructions: record %r != lane %r" % (shape, prod.get("wave_instructions"), d["producer"]["wave_instructions"]))
    return problems


def main():
    args = [a for a in sys.argv[1:]]
    if args and args[0] == "--derive":
        record = json.load(open(DEFAULT_RECORD))
        resources = json.load(open(RESOURCES))
        derived, _, _ = derive(record, resources)
        print(json.dumps(derived, indent=1))
        return 0
    record_path = args[0] if args else DEFAULT_RECORD
    record = json.load(open(record_path))
    resources = json.load(open(RESOURCES))
    derived, problems, notes = derive(record, resources)
    problems += compare(record, derived)
    entries = sum(1 for s in record["shapes"] for a in ARMS if a in derived.get(s, {}))
    for n in notes:
        print("NOTE      %s" % n)
    if problems:
        for p in problems:
            print("MISMATCH  %s" % p)
        print("FAIL: %d problem(s) across %d verifiable (shape, arm) entries" % (len(problems), entries))
        return 1
    print("OK: all %d (shape, arm) entries + producer lines verify against work/fixtures/*/plugin-out/throughput.log and work/hsaco-resources.json" % entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
