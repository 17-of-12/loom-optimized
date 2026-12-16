#!/usr/bin/env python3
"""Verify W11-B emulator fixture outputs. Bit-exact for integers/bytes; relative
1e-5 for the wts f32 (the 8-term equal-prob sum carries f32 rounding)."""
import struct
import sys

WORK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11b-expert-tap"
EMU = f"{WORK}/work/emulator"
MAGIC = 1414551621

fails = []


def rd(path):
    with open(path, "rb") as f:
        return f.read()


def i32s(data):
    return list(struct.unpack(f"<{len(data)//4}i", data))


def f32s(data):
    return list(struct.unpack(f"<{len(data)//4}f", data))


def check(name, cond, detail=""):
    if cond:
        print(f"OK   {name}")
    else:
        fails.append(f"{name}: {detail}")
        print(f"FAIL {name}: {detail}")


def expect_ids(case, per_tok):
    got = i32s(rd(f"{EMU}/{case}/ids.raw"))
    want = per_tok * 4
    check(f"{case}/ids", got == want, f"got {got[:16]}... want {want[:16]}...")


def expect_wts_ones(case):
    got = f32s(rd(f"{EMU}/{case}/wts.raw"))
    bad = [(i, v) for i, v in enumerate(got) if not (abs(v - 1.0) <= 1e-5)]
    check(f"{case}/wts≈1.0", not bad, f"{len(bad)} bad of {len(got)}, e.g. {bad[:3]}")


def dump_i32(case):
    return i32s(rd(f"{EMU}/{case}/dump.raw"))


def expect_tap(case, visit, t, ids, header=True):
    d = dump_i32(case)
    check(f"{case}/size", len(d) == 2048, f"{len(d)} i32")
    if header:
        check(f"{case}/magic", d[0] == MAGIC, f"{d[0]} != {MAGIC}")
        check(f"{case}/t", d[1] == t, f"{d[1]} != {t}")
        check(f"{case}/visits", d[2] == 48, f"{d[2]} != 48")
        check(f"{case}/reserved", d[3] == 0, f"{d[3]} != 0")
    else:
        check(f"{case}/no-header", rd(f"{EMU}/{case}/dump.raw")[:16] == b"\xAB" * 16,
              "header bytes written for visit != 0")
    off = 4 + visit * 32
    n = t * 8
    check(f"{case}/ids@{off}", d[off:off + n] == ids, f"got {d[off:off+n][:8]}... want {ids[:8]}...")
    raw = rd(f"{EMU}/{case}/dump.raw")
    tail_start = (4 + 48 * 32) * 4
    untouched = raw[tail_start:] == b"\xAB" * (len(raw) - tail_start)
    check(f"{case}/tail-untouched", untouched, "bytes past visit 47 slot changed")


def main():
    tie = list(range(8))
    distinct = [3, 7, 11, 15, 19, 23, 27, 31]
    expect_ids("topk-tie", tie)
    expect_wts_ones("topk-tie")
    expect_ids("topk-distinct", distinct)
    expect_wts_ones("topk-distinct")

    syn = [1000 + i for i in range(32)]
    expect_tap("tap-synthetic", 0, 4, syn, header=True)
    expect_tap("tap-v47", 47, 4, syn, header=False)
    expect_tap("tap-t1", 5, 1, [2000 + i for i in range(8)], header=False)
    expect_tap("tap-t5-gate", 3, 0, [], header=False)  # t=0 sentinel: nothing written
    d5 = rd(f"{EMU}/tap-t5-gate/dump.raw")
    check("tap-t5-gate/all-init", d5 == b"\xAB" * 8192,
          f"{sum(1 for b in d5 if b != 0xAB)} bytes differ from init")
    chained = distinct * 4
    expect_tap("tap-chained", 12, 4, chained, header=False)

    if fails:
        print(f"\n{len(fails)} FAILURES")
        sys.exit(1)
    print("\nall fixture checks PASS")


if __name__ == "__main__":
    main()