#!/usr/bin/env python3
"""Extract the emulator counters for `g_ink_attn_split_swa` from a bridge leg's
plugin-out dir, in the schema the parent lane uses
(`tools/c2/swa-lds-staging-20261211/records/emulator-{mix,ticks}.json`):

  mix   : dispatch_id, grid, workgroups, waves_per_workgroup, wave_instructions,
          families{scalar,vector,matrix,lds,global,control,other},
          global_load_mnemonics, global_store_mnemonics, lds_mnemonics
  ticks : tick_span{...} + throughput{...}

Plus the derived totals the report needs (loop load total, all-load total) so no
number in the report is hand-summed (AGENTS.md §1: a number is derived or it is
not written).

Usage:
  extract_emulator.py <plugin_log_dir> [kernel]      # prints one JSON object
"""
import json
import sys

KERNEL = "g_ink_attn_split_swa"

# The parent lane's tick_span schema (records/emulator-ticks.json): the fields it kept.
TICK_KEYS = ("dispatch_id", "grid", "workgroups", "waves_per_workgroup", "begin_tick",
             "end_tick", "simulated_ticks", "wg_span_min", "wg_span_max", "wg_span_mean",
             "waves_dispatched", "waves_cancelled", "complete")


def _last(path, kernel, pred=lambda r: True):
    out = None
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("kernel_name") == kernel and pred(rec):
                out = rec
    return out


def extract(logdir: str, kernel: str = KERNEL) -> dict:
    mix = _last(f"{logdir}/instruction-mix.log", kernel)
    thru = _last(f"{logdir}/throughput.log", kernel)
    span = _last(f"{logdir}/tick-span.log", kernel, lambda r: "wg_id" not in r)
    if mix is None or thru is None or span is None:
        raise SystemExit(f"error=missing_plugin_log dir={logdir} kernel={kernel} "
                         f"mix={mix is not None} thru={thru is not None} span={span is not None}")

    mn = mix.get("mnemonics", {})
    fam = {k: v.get("executions", 0) for k, v in mix["families"].items()}
    gload = {n: v["executions"] for n, v in sorted(mn.items())
             if v.get("family") == "global" and n.startswith("global_load")}
    gstore = {n: v["executions"] for n, v in sorted(mn.items())
              if v.get("family") == "global" and n.startswith("global_store")}
    lds = {n: v["executions"] for n, v in sorted(mn.items()) if v.get("family") == "lds"}

    return {
        "kernel": kernel,
        "mix": {
            "dispatch_id": mix["dispatch_id"],
            "grid": mix["grid"],
            "workgroups": mix["workgroups"],
            "waves_per_workgroup": mix["waves_per_workgroup"],
            "wave_instructions": mix["wave_instructions"],
            "families": fam,
            "global_load_mnemonics": gload,
            "global_store_mnemonics": gstore,
            "lds_mnemonics": lds,
            "derived": {
                "global_load_total": sum(gload.values()),
                "global_store_total": sum(gstore.values()),
                "global_family_total": fam.get("global", 0),
            },
        },
        "ticks": {
            "tick_span": {k: span[k] for k in TICK_KEYS if k in span},
            "throughput": {k: v for k, v in thru.items()
                           if k in ("dispatch_id", "wall_seconds", "wave_instructions", "mips")},
        },
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    print(json.dumps(extract(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else KERNEL), indent=2))
