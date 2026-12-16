#!/usr/bin/env python3
"""W15-B emulator fixtures for the new kernel g_ink_origins_tap (origins-tap package).

Harness format (the lean-kernel rocjitsu-qual loom-bridge one, same shape as W11-B's): a fixture
dir holds spec.json {hsaco, kernel, grid, block, args} plus the .raw input files it names; the
output .raw files are written back by the run and compared by bin/verify_fixtures.py.

Kernel signature under test (emitted by bin/patch_origins_tap.py into work/llm.origins-tap.loom):
    @g_ink_origins_tap(%spans: index)
      launch(spans: index, metadata: buffer, origins: buffer, tail: index, dump: buffer)

Fixtures — each one states the claim it pins (all byte-exact; no float, so no tolerance):
  o-1span        one live span (row 7, start 5, length 1). The dump row is exactly
                 magic|span|row|start|records[0..3]; every other byte of the tail is untouched.
  o-3spans       three live spans, different rows/starts/lengths (7/5/1, 3/5/4096, 9/17/1).
                 Rows land at tail+span*64 with no cross-talk between spans.
  o-gate-count   header counts 1 span but the launch says spans=2: work-item 1 is past the
                 header count, so its row must stay at the init pattern (the fail-closed gate).
  o-gate-empty   header counts 2 spans; span 0 has length 0 (not live), span 1 is live. A
                 counted-but-empty span writes nothing while the live one does — the deck's
                 zero-length (H-A / zero-fill) case.
  o-tail-128     tail=128 instead of 0. The byte range the kernel writes is exactly the range
                 @capture_epoch computes from the same recipe (tail + span*64) — the pairing
                 between the tail prepare.loom publishes and the bytes the kernel writes.
  o-row0-fresh   row 0, start 0, origins row 0 all zeros (fresh session, before any H-A
                 rotation): the row is still written, with zeros — receipt R1 — so the host never
                 has to guess whether a missing row means "empty" or "half-written".
  o-full-128     header counts 128 spans and the launch says spans=128 (origins 128 rows, dump
                 exactly 128*64 B): every work-item writes its own row; the widest registered
                 deck case (48 spans) is a strict subset of this.
"""
import json
import os
import struct
import sys

LANE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HSACO_TAP = f"{LANE}/build/hsaco/origins-tap.hsaco"
MAGIC = 1195987535                  # 'ORIG' little-endian, the word the kernel writes at [0]
DUMP_BYTES = 8192                   # 128 rows x 64 B — the whole tap tail the package reserves
INIT = 0xAB                         # output-buffer init pattern: an unwritten row keeps it
PACKET_FIELDS = 9                   # @g_gdn_span views the packets as [spans]x9xi32
MAX_SPANS = 128                     # the kernel's workgroup size and its span-count bound


def i32(x):
    return struct.pack("<i", x)


def i64(x):
    return struct.pack("<q", x)


def packet_bytes(length, start, row, first=0, flags=1, top_k=8):
    """One device packet as @g_gdn_span reads it (fields 0 length, 1 start, 3 row, 4 first)."""
    return b"".join(i32(v) for v in (length, start, 0, row, first, 0, flags, top_k, 0))


def metadata_raw(count, pkts, spans):
    """16 B header (field 0 = span count) + spans packets, always padded to 128 packets so the
    same file is valid for any spans <= 128 (the kernel views [spans]x9xi32 from offset 16)."""
    body = b"".join(packet_bytes(*p) for p in pkts)
    pad = b"\x00" * (PACKET_FIELDS * 4 * (MAX_SPANS - len(pkts)))
    return i32(count) + i32(0) + i32(0) + i32(0) + body + pad


def origins_raw(rows, min_rows=8):
    """40 B rows (4 words + 1 pad word), exactly the layout @g_gdn_slots views as view<5xi64>."""
    n = max([min_rows] + [r + 1 for r in rows])
    out = b""
    for r in range(n):
        out += b"".join(i64(v) for v in rows.get(r, (0, 0, 0, 0))) + i64(0)
    return out


# name -> case. pkts items are (length, start, row); rows maps row -> records[0..3].
CASES = {
    "o-1span": dict(spans=1, count=1, pkts=[(1, 5, 7)], rows={7: (5, 6, 7, 8)}, tail=0),
    "o-3spans": dict(spans=3, count=3, pkts=[(1, 5, 7), (4096, 5, 3), (1, 17, 9)],
                     rows={7: (5, 6, 7, 8), 3: (3, 4, 5, 6), 9: (9, 10, 11, 12)}, tail=0),
    "o-gate-count": dict(spans=2, count=1, pkts=[(1, 5, 7)], rows={7: (5, 6, 7, 8)}, tail=0),
    "o-gate-empty": dict(spans=2, count=2, pkts=[(0, 0, 0), (1, 4096, 3)],
                         rows={0: (1, 2, 3, 4), 3: (3, 4, 5, 6)}, tail=0),
    "o-tail-128": dict(spans=1, count=1, pkts=[(1, 5, 7)], rows={7: (5, 6, 7, 8)}, tail=128),
    "o-row0-fresh": dict(spans=1, count=1, pkts=[(1, 0, 0)], rows={0: (0, 0, 0, 0)}, tail=0),
    "o-full-128": dict(spans=128, count=128, pkts=[(1, 4096 * i, i) for i in range(128)],
                       rows={i: (i, i + 1, i + 2, i + 3) for i in range(128)}, tail=0),
}


def expected_dump(c):
    """The exact bytes dump.raw must hold after the kernel runs: written rows, init elsewhere."""
    rows = bytearray(b"\xAB" * DUMP_BYTES)
    for span in range(c["spans"]):
        # packets the fixture does not spell out are all-zero: length 0 => the kernel skips them
        length, start, row = c["pkts"][span] if span < len(c["pkts"]) else (0, 0, 0)
        if span >= c["count"] or length == 0:          # the kernel's fail-closed gate
            continue
        rec = c["rows"].get(row, (0, 0, 0, 0))
        body = b"".join(i64(v) for v in (MAGIC, span, row, start, *rec))
        off = c["tail"] + span * 64
        if off + 64 > DUMP_BYTES:
            raise SystemExit(f"FAIL-CLOSED [{c['name']}]: row {span} at {off}+64 exceeds the "
                             f"{DUMP_BYTES} B dump (fixture bug)")
        rows[off:off + 64] = body
    return bytes(rows)


def main():
    if not os.path.isfile(HSACO_TAP):
        raise SystemExit(f"FAIL-CLOSED: {HSACO_TAP} missing — run bin/compile_all.sh first")
    for name, c in sorted(CASES.items()):
        c["name"] = name
        if len(c["pkts"]) > c["spans"] or c["count"] > c["spans"]:
            raise SystemExit(f"FAIL-CLOSED [{name}]: {len(c['pkts'])} packets / count "
                             f"{c['count']} exceed spans {c['spans']}")
        # every live packet must name a row the fixture defines, or the expected dump would be
        # built from a row the origins buffer does not contain (the emulator zero-reads those).
        for p in c["pkts"]:
            if p[0] > 0 and p[2] not in c["rows"]:
                raise SystemExit(f"FAIL-CLOSED [{name}]: live packet {p} names row "
                                 f"{p[2]}, which rows does not define")
        d = os.path.join(LANE, "work", "emulator", name)
        os.makedirs(d, exist_ok=True)
        files = {"metadata.raw": metadata_raw(c["count"], c["pkts"], c["spans"]),
                 "origins.raw": origins_raw(c["rows"], min_rows=max(c["spans"], 8))}
        for fname, data in files.items():
            with open(os.path.join(d, fname), "wb") as fh:
                fh.write(data)
        exp = expected_path(name)                      # the reference the run's dump.raw must match
        os.makedirs(os.path.dirname(exp), exist_ok=True)
        with open(exp, "wb") as fh:
            fh.write(expected_dump(c))
        with open(os.path.join(d, "spec.json"), "w") as fh:
            json.dump({"hsaco": HSACO_TAP, "kernel": "g_ink_origins_tap",
                       "grid": [1, 1, 1], "block": [MAX_SPANS, 1, 1],
                       "args": [
                           {"type": "index", "value": c["spans"]},
                           {"type": "buffer", "role": "input", "file": "metadata.raw"},
                           {"type": "buffer", "role": "input", "file": "origins.raw"},
                           {"type": "index", "value": c["tail"]},
                           {"type": "buffer", "role": "output", "file": "dump.raw",
                            "size_bytes": DUMP_BYTES, "init": INIT}]}, fh, indent=2)
        print(f"wrote {d} (grid [1,1,1] block [{MAX_SPANS},1,1] spans={c['spans']} "
              f"count={c['count']} tail={c['tail']})")


def expected_path(name):
    """The reference output the run's dump.raw must match byte for byte. Kept outside the fixture
    dir so the bridge harness only ever sees spec.json + the .raw files it names."""
    return os.path.join(LANE, "work", "expected", f"{name}.dump.raw")


if __name__ == "__main__":
    main()
