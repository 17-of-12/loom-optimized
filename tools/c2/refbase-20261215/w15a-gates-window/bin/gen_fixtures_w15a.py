#!/usr/bin/env python3
"""W15-A emulator fixtures for g_ink_records_tap (loom-bridge, gfx1201_r9700 preset).

Same harness format as w11b-expert-tap/bin/gen_fixtures.py (spec.json + .raw inputs;
run via lean-kernel scripts/rocjitsu-qual/loom-bridge/run_bridge.sh).

Kernel semantics under test (pkg-t llm.loom, records-tap region):
  metadata: header view<4xi32> @0 ([0]=count32 = active span count);
            packets view<[%spans]x9xi32> @16 ([0]=length, [1]=start, [3]=row, [4]=first).
            live = (span < count) and (length > 0).
  origins:  view<5xi64> per row @ row*40 = [read, write, cov, fork, map].
  dump:     view<1024xi64> @ tail: [0]=magic 826492242, [1]=spans, [2]=1;
            per span s < min(spans,16): row[8+8s..15+8s] = [row64, start, length,
            read, write, fork, cov, map], or [row64, -1 x7] when !live or row >= 4;
            table (wg0): row[136+8r..140+8r] = origins[r][0..4] for r < 4.

Fixtures:
  tap-basic    spans=3, count=2: one published continuation span (row 1, start 0,
               len 512, read==write), one fork span (row 0, start==fork==33375,
               len 21, read!=write -> the legacy triple), one inactive span.
  tap-cap16    spans=17, count=17: the per-span dump cap (min(spans,16)) — span 16
               must NOT be dumped (stays init).
  tap-rowgate  spans=1, row=7 (>= 4): per-span row gate — [7, -1 x7]; table still
               dumped (the table loop is independent of the row gate).
"""
import json
import os
import struct
import sys

WORK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window"
HSACO = f"{WORK}/build/hsaco/tap.hsaco"
OUT_ROOT = f"{WORK}/work/emulator"


def i32(x):
    return struct.pack("<i", x)


def i64(x):
    return struct.pack("<q", x)


def idx(v):
    return {"type": "index", "value": v}


def buf_in(name):
    return {"type": "buffer", "role": "input", "file": name}


def buf_out(name, size, init=0):
    return {"type": "buffer", "role": "output", "file": name, "size_bytes": size, "init": init}


def metadata_buf(spans, count, packets):
    """packets: list of (length, start, row) or None for inactive; 9 i32 each."""
    out = i32(count) + i32(0) * 3
    for p in packets:
        row = [0] * 9
        if p is not None:
            row[0], row[1], row[3] = p
        out += b"".join(i32(v) for v in row)
    assert len(out) == 16 + spans * 36
    return out


def origins_buf(rows):
    """rows: list of (read, write, cov, fork, map); padded to 4 rows."""
    out = b""
    rows = list(rows) + [(0, 0, 0, 0, 0)] * (4 - len(rows))
    for r in rows[:4]:
        out += b"".join(i64(v) for v in r)
    return out


def build(case, d):
    os.makedirs(d, exist_ok=True)
    for name, data in case["files"].items():
        with open(os.path.join(d, name), "wb") as fh:
            fh.write(data)
    spec = {"hsaco": case["hsaco"], "kernel": case["kernel"],
            "grid": case["grid"], "block": case["block"], "args": case["args"]}
    with open(os.path.join(d, "spec.json"), "w") as fh:
        json.dump(spec, fh, indent=2)


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    DUMP_SIZE = 8192

    # ---- tap-basic
    packets = [(512, 0, 1), (21, 33375, 0), None]
    files = {"metadata.raw": metadata_buf(3, 2, packets),
             "origins.raw": origins_buf([(1000, 2000, 0, 33375, 500000),
                                         (3000, 3000, 0, 0, 504096),
                                         (0, 0, 0, 0, 508192),
                                         (0, 0, 0, 0, 512288)])}
    args = [idx(3), buf_in("metadata.raw"), buf_in("origins.raw"), idx(0),
            buf_out("dump.raw", DUMP_SIZE, 0xAB)]
    build({"hsaco": HSACO, "kernel": "g_ink_records_tap", "grid": [3, 1, 1],
           "block": [128, 1, 1], "args": args, "files": files}, f"{OUT_ROOT}/tap-basic")

    # ---- tap-cap16 (17 spans; only the first 16 dumped)
    packets = [(1, i, i % 4) for i in range(17)]
    files = {"metadata.raw": metadata_buf(17, 17, packets),
             "origins.raw": origins_buf([(100, 100, 0, 0, 600000 + 4096 * (i % 4)) for i in range(4)])}
    args = [idx(17), buf_in("metadata.raw"), buf_in("origins.raw"), idx(0),
            buf_out("dump.raw", DUMP_SIZE, 0xAB)]
    build({"hsaco": HSACO, "kernel": "g_ink_records_tap", "grid": [17, 1, 1],
           "block": [128, 1, 1], "args": args, "files": files}, f"{OUT_ROOT}/tap-cap16")

    # ---- tap-rowgate (row 7 >= 4: per-span gate, table unaffected)
    packets = [(64, 128, 7)]
    files = {"metadata.raw": metadata_buf(1, 1, packets),
             "origins.raw": origins_buf([(4096, 4096, 0, 128, 700000)])}
    args = [idx(1), buf_in("metadata.raw"), buf_in("origins.raw"), idx(0),
            buf_out("dump.raw", DUMP_SIZE, 0xAB)]
    build({"hsaco": HSACO, "kernel": "g_ink_records_tap", "grid": [1, 1, 1],
           "block": [128, 1, 1], "args": args, "files": files}, f"{OUT_ROOT}/tap-rowgate")

    print(f"wrote 3 fixtures under {OUT_ROOT}")


if __name__ == "__main__":
    main()