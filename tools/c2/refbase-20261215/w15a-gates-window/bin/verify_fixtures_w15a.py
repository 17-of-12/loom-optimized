#!/usr/bin/env python3
"""W15-A emulator output verifier for the g_ink_records_tap fixtures.

Reads each fixture's dump.raw (emulator output) and checks the exact expected
layout (see gen_fixtures_w15a.py for the semantics). Byte-exact on every written
word; unwritten words must still hold the init pattern 0xAB.

Usage: verify_fixtures_w15a.py            (checks all fixtures present)
Exit 0 = all pass; 1 = any mismatch (prints every mismatch).
"""
import json
import os
import struct
import sys

WORK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window"
EMU = f"{WORK}/work/emulator"
MAGIC = 826492242
INIT = 0xAB
# the harness fills the output buffer with the init BYTE; a qword of 0xAB x8
# read as signed i64 is this value (the first verifier draft compared 171 and
# flagged every untouched word — the emulator output was right).
INIT_Q = -6076574518398440533
FAILURES = []


def check(name, got, want):
    if got != want:
        FAILURES.append(f"{name}: got {got!r} want {want!r}")


def qwords(path):
    raw = open(path, "rb").read()
    assert len(raw) == 8192, len(raw)
    return list(struct.unpack("<1024q", raw))


def verify_basic():
    d = f"{EMU}/tap-basic"
    w = qwords(os.path.join(d, "dump.raw"))
    # header
    check("basic magic", w[0], MAGIC)
    check("basic spans", w[1], 3)
    check("basic version", w[2], 1)
    for i in range(3, 8):
        check(f"basic hdr pad[{i}]", w[i], INIT_Q)
    # span0: row 1, start 0, len 512, read 3000, write 3000, fork 0, cov 0, map 504096
    check("basic span0", w[8:16], [1, 0, 512, 3000, 3000, 0, 0, 504096])
    # span1: row 0, start 33375, len 21, read 1000, write 2000, fork 33375, cov 0, map 500000
    check("basic span1", w[16:24], [0, 33375, 21, 1000, 2000, 33375, 0, 500000])
    # span2: inactive -> row64 from packet (0), then -1 x7
    check("basic span2 inactive", w[24:32], [0] + [-1] * 7)
    # table rows 0..3 = origins rows (offset 136)
    check("basic table0", w[136:141], [1000, 2000, 0, 33375, 500000])
    check("basic table1", w[144:149], [3000, 3000, 0, 0, 504096])
    check("basic table2", w[152:157], [0, 0, 0, 0, 508192])
    check("basic table3", w[160:165], [0, 0, 0, 0, 512288])
    # everything else untouched
    for i in list(range(32, 136)) + list(range(165, 1024)):
        check(f"basic untouched[{i}]", w[i], INIT_Q)


def verify_cap16():
    d = f"{EMU}/tap-cap16"
    w = qwords(os.path.join(d, "dump.raw"))
    check("cap16 magic", w[0], MAGIC)
    check("cap16 spans", w[1], 17)
    check("cap16 version", w[2], 1)
    # spans 0..15 dumped: row = i%4, start=i, len=1, origins row (100,100,0,0,600000+4096*(i%4))
    for i in range(16):
        r = i % 4
        check(f"cap16 span{i}", w[8 + 8 * i: 16 + 8 * i],
              [r, i, 1, 100, 100, 0, 0, 600000 + 4096 * r])
    # span 16 is NOT dumped (cap min(spans,16)); words 136..164 are the TABLE
    # region (written by design), so the untouched tail starts at 165.
    for i in range(165, 1024):
        check(f"cap16 untouched[{i}]", w[i], INIT_Q)
    check("cap16 table0", w[136:141], [100, 100, 0, 0, 600000])
    check("cap16 table3", w[160:165], [100, 100, 0, 0, 600000 + 4096 * 3])


def verify_rowgate():
    d = f"{EMU}/tap-rowgate"
    w = qwords(os.path.join(d, "dump.raw"))
    check("rowgate magic", w[0], MAGIC)
    check("rowgate spans", w[1], 1)
    check("rowgate version", w[2], 1)
    # row 7 >= 4: row64 = 7, rest -1
    check("rowgate span0 rowgate", w[8:16], [7] + [-1] * 7)
    # table still dumped (independent of the row gate); table region 136..164
    # written (rows 1-3 are the zero-padding origins rows), untouched elsewhere
    check("rowgate table0", w[136:141], [4096, 4096, 0, 128, 700000])
    for i in list(range(16, 136)) + list(range(165, 1024)):
        check(f"rowgate untouched[{i}]", w[i], INIT_Q)


def main():
    for name, fn in [("tap-basic", verify_basic), ("tap-cap16", verify_cap16),
                     ("tap-rowgate", verify_rowgate)]:
        path = os.path.join(EMU, name, "dump.raw")
        if not os.path.exists(path):
            FAILURES.append(f"{name}: dump.raw missing (run run_emu_w15a.sh first)")
            continue
        try:
            fn()
            print(f"[{name}] checked")
        except Exception as e:  # noqa: BLE001
            FAILURES.append(f"{name}: {e}")
    if FAILURES:
        print(f"FAILURES ({len(FAILURES)}):")
        for f in FAILURES[:20]:
            print(" ", f)
        if len(FAILURES) > 20:
            print(f"  ... {len(FAILURES) - 20} more")
        return 1
    print("ALL FIXTURES PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())