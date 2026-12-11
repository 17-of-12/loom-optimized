#!/usr/bin/env python3
"""status_read.py STATUS.json [--json] — pull the two fields a cell attempt is about.

trap 50: /health answers 503 for every pre-ready state and never says WHY. /v1/status is
the only endpoint carrying `data[].loom.registration`, the `code` (TARGET/059 etc.) and
the message text whose "known facts prove range [N, N]" IS the SDK's materialized pool
count for the launched config. Default output is the single registration word (the cell
loop's stop condition); --json emits the parsed summary the analysis step records.
"""
from __future__ import annotations

import json
import re
import sys

PROVEN = re.compile(r"predicate 'range' on '(\w+)' requires range \[(-?\d+), (-?\d+)\] "
                    r"but known facts prove range \[(-?\d+), (-?\d+)\]")


def main() -> int:
    path = sys.argv[1]
    as_json = "--json" in sys.argv[2:]
    try:
        doc = json.load(open(path))
    except Exception:
        if not as_json:
            print("")           # unparsed/empty body -> loop keeps polling
        else:
            print("{}")
        return 0
    out = {}
    for m in doc.get("data", []) or []:
        loom = m.get("loom") or {}
        reg = loom.get("registration") or ""
        diags = ((loom.get("compilation") or {}).get("diagnostics")) or []
        codes = {}
        proven = {}
        for d in diags:
            code = d.get("code") or "?"
            codes[code] = codes.get(code, 0) + 1
            for mt in PROVEN.finditer(d.get("message") or ""):
                proven.setdefault(mt.group(1), set()).add(
                    (int(mt.group(2)), int(mt.group(3)), int(mt.group(4)), int(mt.group(5))))
        entry = {
            "id": m.get("id") or m.get("model_id"),
            "registration": reg,
            "registration_error": loom.get("registration_error"),
            "compilation": {k: v for k, v in (loom.get("compilation") or {}).items()
                            if k in ("commands", "kernels", "reused_kernels", "entries",
                                     "errors", "warnings", "notes", "omitted_diagnostics")},
            "diagnostic_codes": codes,
            # {param: [(required_lo, required_hi, proven_lo, proven_hi), ...]}
            "proven_ranges": {k: sorted(v) for k, v in sorted(proven.items())},
        }
        out[m.get("id") or m.get("model_id") or "?"] = entry
    if as_json:
        print(json.dumps(out, indent=1, sort_keys=True))
    else:
        regs = [e["registration"] for e in out.values() if e["registration"]]
        print(regs[0] if regs else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
