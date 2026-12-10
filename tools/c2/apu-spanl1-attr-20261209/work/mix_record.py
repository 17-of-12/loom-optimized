#!/usr/bin/env python3
"""mix_record.py — pull one kernel's rocjitsu.instruction_mix.v1 dispatch record
out of a run's instruction-mix.log (JSONL) and write it as a single JSON object.

The ggu-instr lane stored exactly this object as work/base-instr-mix.json, and
tools/isa-decode.py --mix takes a single JSON object (not the JSONL log), so the
extraction step is part of the method.

Usage: mix_record.py <instruction-mix.log> <kernel_name> <out.json>
"""
import json
import sys


def main() -> int:
    log, kname, out = sys.argv[1], sys.argv[2], sys.argv[3]
    recs = [json.loads(l) for l in open(log) if l.strip()]
    hit = [r for r in recs if r.get("kernel_name") == kname]
    if not hit:
        print(f"error=kernel_not_found kernel={kname} "
              f"present={sorted({r.get('kernel_name') for r in recs})}", file=sys.stderr)
        return 3
    with open(out, "w") as f:
        json.dump(hit[-1], f, indent=1, sort_keys=False)
    print(out, "dispatch_id", hit[-1]["dispatch_id"],
          "wave_instructions", hit[-1]["wave_instructions"],
          "unique_mnemonics", hit[-1]["unique_mnemonics"], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
