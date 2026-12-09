#!/usr/bin/env python3
"""Extract per-kernel plugin counters from a bridge run's plugin logs.

Usage:
  python3 extract_counters.py <plugin_log_dir> <kernel_name>

Reads <dir>/throughput.log (rocjitsu.throughput.v2 JSONL), <dir>/logging.log
and <dir>/instruction-mix.log, finds the dispatch for <kernel_name>
(last matching record if several), and prints one JSON object on stdout with
the swa-counters.json fields:

  dispatch_id, kernel, workgroups, waves_per_workgroup, wave_instructions,
  wall_seconds_host_sim, families{scalar,vector,matrix,lds,global,control,other},
  unique_mnemonics, sgprs, vgprs

sgprs/vgprs come from the logging.log entry whose (grid, wg, wgs) match the
throughput record - the logging plugin's "Kernel #N" ordinal is offset from
dispatch_id by the number of runtime dispatches it does not log, so matching
by shape, not ordinal, is what is stable. wall_seconds is host simulation
time (see docs/19 section 4), recorded under that name.

Exit 0 on a match, 3 if the kernel name is not in throughput.log.
"""
import json
import re
import sys


def main() -> int:
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} <plugin_log_dir> <kernel_name>", file=sys.stderr)
        return 64
    logdir, kname = sys.argv[1], sys.argv[2]

    thru = [json.loads(l) for l in open(f"{logdir}/throughput.log") if l.strip()]
    recs = [r for r in thru if r.get("kernel_name") == kname]
    if not recs:
        print(f"error=kernel_not_found kernel={kname} "
              f"present={sorted({r.get('kernel_name') for r in thru})}", file=sys.stderr)
        return 3
    r = recs[-1]

    mix = [json.loads(l) for l in open(f"{logdir}/instruction-mix.log") if l.strip()]
    mrec = [m for m in mix if m.get("kernel_name") == kname]
    unique_mnemonics = mrec[-1]["unique_mnemonics"] if mrec else None

    sgprs = vgprs = None
    target = (r["grid"], r["workgroup"], r["workgroups"])
    for e in re.finditer(
        r"grid=\[([\d,]+)\]\s+wg=\[([\d,]+)\]\s+wgs=(\d+)\s+wfs/wg=\d+\s+"
        r"sgprs=(\d+)\s+vgprs=(\d+)",
        open(f"{logdir}/logging.log").read(),
    ):
        got = ([int(x) for x in e.group(1).split(",")],
               [int(x) for x in e.group(2).split(",")],
               int(e.group(3)))
        if got == target:
            sgprs, vgprs = int(e.group(4)), int(e.group(5))

    out = {
        "kernel": kname,
        "dispatch_id": r["dispatch_id"],
        "grid": r["grid"],
        "workgroups": r["workgroups"],
        "waves_per_workgroup": r["waves_per_workgroup"],
        "wave_instructions": r["wave_instructions"],
        "wall_seconds_host_sim": r["wall_seconds"],
        # 0.2.0 logs call the per-family count "instructions"; the 0.3.0
        # rocjitsu-venus build renamed it to "executions"
        "families": {f: fam.get("instructions", fam.get("executions"))
                     for f, fam in r["families"].items()},
        "unique_mnemonics": unique_mnemonics,
        "sgprs": sgprs,
        "vgprs": vgprs,
    }
    json.dump(out, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
