#!/usr/bin/env python3
"""kern192k.py <serve-log> <out-json> — kernel dispatch totals for one arm.

loom-serve with --device_profiling_mode=dispatch-events writes its IREE HAL table only when the
process exits ("IREE HAL device statistics:"), so this runs after the arm's server is stopped.
It records the four kernels the window spec names, plus every attention/KV-store/flash kernel the
package actually exposes (the int8v3 and attnv2 packages rename some of them, e.g.
g_ink_sconvt_* instead of g_ink_sconv1_*), plus the run totals.

Prints one summary line; writes the JSON.
"""
import json
import os
import re
import sys

REQUIRED = ["g_ink_attn_split", "g_ink_attn_split_swa",
            "g_ink_sconv1_dyn_kv_prep_store", "g_ink_attention_flash2_ts2"]
INTEREST = re.compile(r"attn|attention|kv_prep|flash|sconv", re.I)
UNIT_MS = {"ms": 1.0, "us": 1e-3, "ns": 1e-6, "s": 1000.0}
DISPATCH_RE = re.compile(r"dispatch\s+(\S+)\s+count=(\d+)\s+total=([\d.]+)\s*(ms|us|ns|s)")


def parse(path):
    table, agg = {}, {}
    with open(path, errors="replace") as fh:
        for line in fh:
            m = re.search(r"aggregate_rows=(\d+)", line)
            if m:
                agg["aggregate_rows"] = int(m.group(1))
            m = re.search(r"dispatch_function_total=([\d.]+)\s*(ms|us|ns|s)", line)
            if m:
                agg["dispatch_function_total_ms"] = round(float(m.group(1)) * UNIT_MS[m.group(2)], 4)
            m = DISPATCH_RE.search(line)
            if m:
                name, count, val, unit = m.groups()
                ms = float(val) * UNIT_MS[unit]
                cur = table.get(name, [0, 0.0])
                cur[0] += int(count)
                cur[1] += ms
                table[name] = cur
    return agg, table


def main():
    log, out = sys.argv[1], sys.argv[2]
    agg, table = parse(log)
    named = {k: {"count": table.get(k, [0, 0.0])[0], "total_ms": round(table.get(k, [0, 0.0])[1], 4)}
             for k in REQUIRED}
    similar = {k: {"count": v[0], "total_ms": round(v[1], 4)}
               for k, v in sorted(table.items(), key=lambda kv: -kv[1][1]) if INTEREST.search(k)}
    doc = {"log": os.path.basename(log), "totals": agg,
           "kernels_total": len(table), "required": named,
           "attention_and_kv_kernels": similar,
           "top_kernels": {k: {"count": v[0], "total_ms": round(v[1], 4)}
                           for k, v in sorted(table.items(), key=lambda kv: -kv[1][1])[:15]}}
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1)
    missing = [k for k in REQUIRED if named[k]["count"] == 0]
    print("KERN %s rows=%s dispatch_total_ms=%s kernels=%d required=%s missing=%s"
          % (os.path.basename(log), agg.get("aggregate_rows"), agg.get("dispatch_function_total_ms"),
             len(table),
             {k: (named[k]["count"], named[k]["total_ms"]) for k in REQUIRED}, missing))


if __name__ == "__main__":
    main()
