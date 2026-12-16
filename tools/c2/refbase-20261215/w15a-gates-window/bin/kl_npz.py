#!/usr/bin/env python3
"""kl_npz.py — build a kl-stats.py-compatible npz from kl_capture.py output (venus).

Usage: kl_npz.py <prefix> <out.npz>   (reads <prefix>.bin + <prefix>.meta.json)
Keys are d<position>, exactly what kl-depth2.py writes, so the pinned
inkling/tools/kl-stats.py consumes it unmodified.
"""
import json
import sys

import numpy as np

PADDED = 200064


def main():
    prefix, out = sys.argv[1], sys.argv[2]
    meta = json.load(open(prefix + ".meta.json"))
    raw = open(prefix + ".bin", "rb").read()
    positions = meta["positions"]
    assert len(raw) == len(positions) * PADDED * 4, "bin/meta length mismatch"
    arr = np.frombuffer(raw, dtype="<f4").reshape(len(positions), PADDED)
    np.savez_compressed(out, **{f"d{p}": arr[i].copy() for i, p in enumerate(positions)})
    print(f"wrote {out}: {len(positions)} positions {min(positions)}..{max(positions)}")


if __name__ == "__main__":
    main()