#!/usr/bin/env python3
"""w22d-row-identity.py — W22-D O1/O2 stack-drift row-identity check (venus, no card).

Position-aligns two corpus npz's (kl_npz.py / kl-depth2.py layout: d<pos> keys, each a
(200064,) f32 row) and reports whether the captured logit rows are byte-identical. This is the
decisive band-transfer check (PLAN §6.2 O1/O2):

  O1: rows(OF-corpus,  Dec instrument, program 3037bff8) vs rows(kl-a1.npz,  Nov instrument, 3037bff8)
  O2: rows(OF16-corpus, Dec instrument, program 6ed9429d) vs rows(kl-f16-fresh.npz, Nov, 6ed9429d)

Row layout (kl-patch-seq): cols 0..200057 softcapped logits; cols 200058..200063 = the
0x80644000 x6 pad sentinel (enforced by kl_capture.py; verified present in the November npz).
The verdict quantity is the VOCAB-ONLY identity (cols 0..200057), because that is what kl-stats
masks to and what the band KL is computed over; the pad is reported separately as a diagnostic
(a pad-only difference is an instrument artifact, not a logit difference).

Usage: w22d-row-identity.py <npz-a> <npz-b>
Exit:  0 = all vocab rows byte-identical;  1 = at least one vocab row differs (first divergent
position + max abs delta reported);  2 = position sets differ (fail closed, not comparable).
"""
import sys
import numpy as np

VOCAB = 200058          # cols 0..200057 inclusive are logits
PADDED = 200064
PAD_SENTINEL = (0x80644000,) * 6


def load(path):
    z = np.load(path)
    pos = {}
    for k in z.files:
        if not k.startswith("d") or not k[1:].isdigit():
            raise SystemExit(f"FAIL-CLOSED: unexpected key {k!r} in {path}")
        a = z[k]
        if a.shape != (PADDED,) or a.dtype != np.dtype("<f4"):
            raise SystemExit(f"FAIL-CLOSED: {path}:{k} shape/dtype {a.shape}/{a.dtype}")
        pos[int(k[1:])] = a
    if not pos:
        raise SystemExit(f"FAIL-CLOSED: no rows in {path}")
    return pos


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    A, B = load(sys.argv[1]), load(sys.argv[2])
    pa, pb = set(A), set(B)
    if pa != pb:
        only_a = sorted(pa - pb)[:5]
        only_b = sorted(pb - pa)[:5]
        print(f"FAIL-CLOSED: position sets differ ({len(pa)} vs {len(pb)}); "
              f"only-in-A {only_a} only-in-B {only_b}")
        return 2
    positions = sorted(pa)
    full_same = vocab_same = pad_same = 0
    first_div = None
    max_abs = 0.0
    max_abs_pos = None
    pad_mismatch_positions = []
    for p in positions:
        ra, rb = A[p], B[p]
        fa = ra.tobytes() == rb.tobytes()
        va = ra[:VOCAB].tobytes() == rb[:VOCAB].tobytes()
        # pad sentinel check on both sides
        import struct
        pda = struct.unpack("<6I", ra[VOCAB:].tobytes())
        pdb = struct.unpack("<6I", rb[VOCAB:].tobytes())
        pa_ok = pda == PAD_SENTINEL and pdb == PAD_SENTINEL
        full_same += int(fa)
        vocab_same += int(va)
        pad_same += int(pda == pdb)
        if not pa_ok:
            pad_mismatch_positions.append(p)
        if not va:
            if first_div is None:
                first_div = p
            d = float(np.max(np.abs(ra[:VOCAB].astype(np.float64) - rb[:VOCAB].astype(np.float64))))
            if d > max_abs:
                max_abs, max_abs_pos = d, p
    n = len(positions)
    print(f"rows compared:        {n}  (positions {positions[0]}..{positions[-1]})")
    print(f"full-row identical:   {full_same}/{n}")
    print(f"vocab-only identical: {vocab_same}/{n}   <-- verdict quantity (cols 0..{VOCAB-1})")
    print(f"pad identical:        {pad_same}/{n}   (sentinel 0x80644000 x6 on both sides)")
    if pad_mismatch_positions:
        print(f"pad non-sentinel/mismatch at: {pad_mismatch_positions[:10]}"
              f"{' ...' if len(pad_mismatch_positions) > 10 else ''}")
    if vocab_same == n:
        print("VERDICT: VOCAB-BYTE-IDENTICAL — instrument-generation stack drift is zero on these "
              "rows; the November band transfers across stacks.")
        return 0
    print(f"VERDICT: VOCAB DIVERGES at {n - vocab_same} position(s); "
          f"first divergent pos {first_div}; max |logit delta| {max_abs:.3e} at pos {max_abs_pos}.")
    print("Instrument-generation stack drift is NON-zero: only December-internal comparisons "
          "(O3/O4/O5, M1) are valid; re-derive the band under the Dec instrument.")
    return 1


if __name__ == "__main__":
    sys.exit(main())