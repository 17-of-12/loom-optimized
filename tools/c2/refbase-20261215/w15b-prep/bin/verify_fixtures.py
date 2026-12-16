#!/usr/bin/env python3
"""Verify the W15-B emulator outputs against the references bin/gen_fixtures.py derived.

Byte-exact: this kernel moves integers, so there is no tolerance anywhere. A mismatch prints the
first differing 64 B row decoded (magic/span/row/start/records), which is what the W15-B records
receipts are made of, so a failure is readable without a hexdump."""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_fixtures as G                                  # noqa: E402  (CASES + paths)

fails = []


def check(name, cond, detail=""):
    print(f"OK   {name}" if cond else f"FAIL {name}: {detail}")
    if not cond:
        fails.append(f"{name}: {detail}")


def decode(row_bytes):
    if len(row_bytes) != 64:
        return f"<short row {len(row_bytes)} B>"
    v = struct.unpack("<8q", row_bytes)
    return ("magic" if v[0] == G.MAGIC else f"magic={v[0]:#x}") + \
           f" span={v[1]} row={v[2]} start={v[3]} records={v[4:8]}"


def main():
    for name in sorted(G.CASES):
        got_path = os.path.join(G.LANE, "work", "emulator", name, "dump.raw")
        exp_path = G.expected_path(name)
        if not os.path.isfile(got_path):
            check(name, False, "no dump.raw — run bin/run_emu.sh")
            continue
        with open(got_path, "rb") as fh:
            got = fh.read()
        with open(exp_path, "rb") as fh:
            exp = fh.read()
        check(f"{name}/bytes", got == exp and len(got) == G.DUMP_BYTES,
              f"{len(got)} B vs {len(exp)} B expected")
        if got != exp:
            for off in range(0, min(len(got), len(exp)), 64):
                if got[off:off + 64] != exp[off:off + 64]:
                    print(f"     first diff @ {off}: got  {decode(got[off:off + 64])}")
                    print(f"     {'':>21} want {decode(exp[off:off + 64])}")
                    break
    if fails:
        print(f"\n{len(fails)} FAILURES")
        sys.exit(1)
    print(f"\nall {len(G.CASES)} fixture checks PASS (byte-exact)")


if __name__ == "__main__":
    main()
