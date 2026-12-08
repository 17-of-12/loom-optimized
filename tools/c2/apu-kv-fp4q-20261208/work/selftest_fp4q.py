#!/usr/bin/env python3
"""selftest_fp4q.py -- the FP4 KV lane-A selftest, with negative controls.

    selftest_fp4q.py FIXTURES_DIR --program PROGRAM

Every positive assertion has a negative control that MUST fail; a control
that passes (i.e. the defect it simulates is NOT caught) is itself a FAIL.
Negative controls run on scratch copies under a temp dir -- the committed
fixtures are never mutated.

Positive controls:
  P1  round-trip: all 16 codes x representative scale bytes re-encode exactly
      (the oracle's own table).
  P2  zero policy: codes 0x0/0x8 decode to zero under every scale byte in
      [0x00, 0xFE]; 0xFF (NaN) is refused. The certificate's
      zero_bytes_decode_to_zero, on both sides of the policy.
  P3  scale derivation: every fixture group's e8m0 byte == scale_byte_for_amax
      of that group's exact amax, recomputed here independently of the
      generator (K: 256 groups; V: 2048 channel-tiles; fallback groups 0x00).
  P4  numpy path == exact scalar path on every fixture element (quantise and
      dequantise).
  P5  the contract reader decodes all three sets to exactly the expectations
      (read_fp4_fixtures.check_set, which also runs STRIDE/PAGE_MAP/BOUNDS/
      POISON/FALLBACK/ZERO_CODES).

Negative controls (each simulates a defect; each must be CAUGHT):
  N1  nibble order swapped (high nibble first) on the K payload -> the decode
      differs from expectations. "A nibble order swapped must fail."
  N2  V payload decoded with K's per-(token, head) scale table -> differs at
      the coordinates a wrong-axis read shifts. "A scale applied to the wrong
      axis must fail."
  N3  PROGRAM.sha256 stamp vs a different program -> reader refuses.
  N4  plane truncated -> reader refuses STRIDE.
  N5  v_wrongaxis presented as a serving geometry (no --expect-refusal) ->
      the reader exits non-zero; with --expect-refusal it exits 0.
  N6  fallback inconsistency: a non-zero payload byte under the 0x00 scale of
      the all-zero K group -> reader refuses FALLBACK.
  N7  poison lifted: an unwritten slot's 0xFF scale byte replaced by 0x7F ->
      reader refuses POISON.
"""

import json
import os
import shutil
import sys
import tempfile
from fractions import Fraction

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fp4_quant as q
import read_fp4_fixtures as rf

FAILURES = []


def report(ok, label, detail=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", label,
                          ("  -- " + detail) if detail else ""))
    if not ok:
        FAILURES.append(label)


def load_fixtures(fdir):
    shape = json.load(open(os.path.join(fdir, "shape.json")))
    inputs = np.load(os.path.join(fdir, "inputs", "kv_inputs.npz"))
    return shape, inputs


def p1_roundtrip():
    t = json.loads(q.tables_json())
    bad = [r for r in t["rows"] if not r["exact"]]
    report(not bad, "P1 round-trip 16 codes x %d scale bytes exact"
           % len(t["representative_scale_bytes"]),
           "" if not bad else "inexact: %s" % bad[:3])


def p2_zero_policy():
    # codes 0x0/0x8 under every non-NaN scale byte -> zero
    bad = []
    for code in (0x0, 0x8):
        for b in range(0x00, 0xFF):
            vals = q.dequant_codes([code], b)
            if vals[0] != 0:
                bad.append((code, b, vals[0]))
    refused = False
    try:
        q.dequant_codes([0x0], 0xFF)
    except ValueError:
        refused = True
    report(not bad and refused,
           "P2 zero codes decode to zero under all 255 scale bytes; 0xFF refused",
           "" if not bad else "non-zero: %s" % bad[:3])


def p3_scale_derivation(fdir, inputs):
    values = inputs["values"].astype(np.float64)
    # K: every (position, head) group
    exp_k = np.load(os.path.join(fdir, "k_per_token", "expectations.npz"))
    k_scales = exp_k["scale_table"]
    bad = []
    for t in range(values.shape[0]):
        for h in range(q.KV_HEADS):
            amax = float(np.max(np.abs(values[t, h, :])))
            want = q.scale_byte_for_amax(Fraction(amax))
            if t == 0 and h == 1:
                want = 0x00                       # the forced fallback group
            if int(k_scales[t, h]) != want:
                bad.append((t, h, int(k_scales[t, h]), want))
    report(not bad, "P3a K scale bytes == scale_byte_for_amax(amax), all 256 "
           "groups (fallback group 0x00)", "" if not bad else str(bad[:3]))
    # V: every channel of every tile
    exp_v = np.load(os.path.join(fdir, "v_channel", "expectations.npz"))
    tables = exp_v["scale_tables"]
    bad = []
    n_tiles = values.shape[0] // q.V_TILE_POSITIONS
    for tile in range(n_tiles):
        lo = tile * q.V_TILE_POSITIONS
        for c in range(q.V_TABLE_BYTES):
            h, d = divmod(c, q.DIMS_PER_HEAD)
            amax = float(np.max(np.abs(values[lo:lo + q.V_TILE_POSITIONS, h, d])))
            want = q.scale_byte_for_amax(Fraction(amax))
            if int(tables[tile][c]) != want:
                bad.append((tile, c, int(tables[tile][c]), want))
    report(not bad, "P3b V scale bytes == scale_byte_for_amax(amax), all %d "
           "channel-tiles" % (n_tiles * q.V_TABLE_BYTES),
           "" if not bad else str(bad[:3]))


def p4_numpy_vs_scalar(fdir, inputs):
    values = inputs["values"].astype(np.float32)
    bad_q = bad_d = 0
    # K groups: scalar quantise vs numpy, then scalar dequant vs expectations
    exp_k = np.load(os.path.join(fdir, "k_per_token", "expectations.npz"))
    k_scales = exp_k["scale_table"]
    k_deq = exp_k["dequantized"].astype(np.float64)
    for t in range(values.shape[0]):
        for h in range(q.KV_HEADS):
            grp = values[t, h, :]
            b = int(k_scales[t, h])
            codes_np = q.quantize_group_np(grp, b)
            codes_sc = q.quantize_with_scale([float(x) for x in grp], b)
            bad_q += sum(1 for a, b_ in zip(codes_sc, codes_np) if a != b_)
            deq_sc = [float(x) for x in q.dequant_codes(codes_sc, b)]
            bad_d += int((np.array(deq_sc) != k_deq[t, h * q.DIMS_PER_HEAD:
                                               (h + 1) * q.DIMS_PER_HEAD]).sum())
    # V channel-tiles
    exp_v = np.load(os.path.join(fdir, "v_channel", "expectations.npz"))
    tables = exp_v["scale_tables"]
    v_deq = exp_v["dequantized"].astype(np.float64)
    n_tiles = values.shape[0] // q.V_TILE_POSITIONS
    for tile in range(n_tiles):
        lo = tile * q.V_TILE_POSITIONS
        for c in range(q.V_TABLE_BYTES):
            h, d = divmod(c, q.DIMS_PER_HEAD)
            grp = values[lo:lo + q.V_TILE_POSITIONS, h, d]
            b = int(tables[tile][c])
            codes_np = q.quantize_group_np(grp, b)
            codes_sc = q.quantize_with_scale([float(x) for x in grp], b)
            bad_q += sum(1 for a, b_ in zip(codes_sc, codes_np) if a != b_)
            deq_sc = np.array([float(x) for x in q.dequant_codes(codes_sc, b)])
            bad_d += int((deq_sc != v_deq[lo:lo + q.V_TILE_POSITIONS, c]).sum())
    report(bad_q == 0 and bad_d == 0,
           "P4 numpy path == exact scalar path on every fixture element "
           "(quantise + dequantise)",
           "" if bad_q == 0 and bad_d == 0
           else "quantise mismatches %d, dequantise mismatches %d" % (bad_q, bad_d))


def p5_reader(fdir, program, sha):
    ok_all = True
    detail = []
    for s in ("k_per_token", "v_channel", "v_wrongaxis"):
        try:
            rep = rf.check_set(fdir, s, sha)
            detail.append("%s:%d" % (s, rep["decode_exact"]))
        except rf.FixtureRefusal as e:
            ok_all = False
            detail.append("%s:REFUSE %s" % (s, e.name))
    report(ok_all, "P5 contract reader decodes all three sets exactly",
           " ".join(detail))


# ------------------------------------------------------------ negative controls

def n1_nibble_swap(fdir, sha):
    """Decode the K payload with the nibble order swapped: must differ."""
    plane = np.frombuffer(open(os.path.join(fdir, "k_per_token", "k_plane.raw"),
                               "rb").read(), np.uint8)
    shape = json.load(open(os.path.join(fdir, "shape.json")))
    pool = shape["pool"]
    plane = plane.reshape(pool, q.K_ROW_PADDED)
    pm = np.frombuffer(open(os.path.join(fdir, "k_per_token", "origins.raw"),
                            "rb").read(), np.int32)[10:10 + shape["blocks"]]
    pos = shape["context"] - shape["tokens"] + np.arange(shape["tokens"])
    slots = [int(pm[p // 16]) * 16 + p % 16 for p in pos]
    exp = np.load(os.path.join(fdir, "k_per_token", "expectations.npz"))
    deq = exp["dequantized"].astype(np.float64)

    def decode(swapped):
        got = np.zeros((len(slots), q.ELEM_PER_POS), np.float64)
        for i, s in enumerate(slots):
            row = plane[s]
            b = np.frombuffer(row[:q.PAYLOAD_BYTES].tobytes(), np.uint8)
            codes = np.empty(b.size * 2, np.int64)
            if not swapped:
                codes[0::2], codes[1::2] = b & 0x0F, b >> 4
            else:
                codes[0::2], codes[1::2] = b >> 4, b & 0x0F
            for h in range(q.KV_HEADS):
                scale = int(row[q.PAYLOAD_BYTES + h])
                got[i, h * q.DIMS_PER_HEAD:(h + 1) * q.DIMS_PER_HEAD] = \
                    rf.dequant_codes_vec(codes[h * q.DIMS_PER_HEAD:
                                             (h + 1) * q.DIMS_PER_HEAD],
                                         float(scale))
        return got

    good = decode(False)
    swapped = decode(True)
    n_diff_good = int((good != deq).sum())
    n_diff_swapped = int((swapped != deq).sum())
    report(n_diff_good == 0 and n_diff_swapped > 0,
           "N1 nibble order swapped MUST fail (swapped decode differs: %d "
           "elements; correct decode differs: %d)" % (n_diff_swapped, n_diff_good))


def n2_wrong_axis_scale(fdir, inputs):
    """Decode the V payload with K's per-(token, head) scale table: must
    differ at the coordinates a wrong-axis read shifts."""
    values = inputs["values"].astype(np.float64)
    exp_v = np.load(os.path.join(fdir, "v_channel", "expectations.npz"))
    v_deq = exp_v["dequantized"].astype(np.float64)
    exp_k = np.load(os.path.join(fdir, "k_per_token", "expectations.npz"))
    k_scales = exp_k["scale_table"]
    shape = json.load(open(os.path.join(fdir, "shape.json")))
    # reconstruct the V payload codes from the expectations' codes array
    codes = exp_v["codes"]                       # (tiles, channels, positions)
    n_diff = 0
    n_checked = 0
    for tile in range(codes.shape[0]):
        lo = tile * q.V_TILE_POSITIONS
        for c in range(q.V_TABLE_BYTES):
            h = c // q.DIMS_PER_HEAD
            for i in range(q.V_TILE_POSITIONS):
                t = lo + i
                b_wrong = int(k_scales[t, h])    # K's scale for (token, head)
                got = rf.dequant_codes_vec([int(codes[tile, c, i])],
                                           float(b_wrong))[0]
                want = v_deq[t, c]
                n_checked += 1
                if got != want:
                    n_diff += 1
    report(n_diff > 0,
           "N2 V decoded with K's wrong-axis scale table MUST fail (%d of %d "
           "elements differ)" % (n_diff, n_checked))


def n3_program_sha(fdir):
    wrong = "/home/user/projects/loom-optimized/tools/c2/" \
            "apu-l1-harness-20261206/work/arm_f_small.llm"
    try:
        rf.check_program(fdir, wrong)
        report(False, "N3 mismatched program stamp MUST be refused")
    except rf.FixtureRefusal as e:
        report(e.name == "PROGRAM_SHA", "N3 mismatched program stamp refused "
               "(%s)" % e.name)


def scratch(fdir, sets):
    d = tempfile.mkdtemp(prefix="fp4q-selftest-", dir="/home/austinsr")
    for s in sets:
        shutil.copytree(os.path.join(fdir, s), os.path.join(d, s))
    shutil.copy2(os.path.join(fdir, "PROGRAM.sha256"),
                 os.path.join(d, "PROGRAM.sha256"))
    return d


def n4_stride(fdir, sha):
    d = scratch(fdir, ["k_per_token"])
    try:
        p = os.path.join(d, "k_per_token", "k_plane.raw")
        with open(p, "r+b") as f:
            f.truncate(os.path.getsize(p) - q.K_ROW_PADDED)
        try:
            rf.check_set(d, "k_per_token", sha)
            report(False, "N4 truncated plane MUST be refused")
        except rf.FixtureRefusal as e:
            report(e.name == "STRIDE", "N4 truncated plane refused (%s)" % e.name)
    finally:
        shutil.rmtree(d)


def n5_wrongaxis_verdict(fdir, program, sha):
    argv_no = ["selftest", fdir, "--program", program]
    argv_yes = argv_no + ["--expect-refusal"]
    rc_no = rf.main(argv_no)
    rc_yes = rf.main(argv_yes)
    report(rc_no == 1 and rc_yes == 0,
           "N5 v_wrongaxis as serving geometry MUST exit non-zero (no flag: "
           "rc=%d; with --expect-refusal: rc=%d)" % (rc_no, rc_yes))


def n6_fallback(fdir, sha):
    """Flip one payload byte of the all-zero K group (position 0, head 1:
    scale 0x00) to non-zero: the reader must refuse FALLBACK."""
    d = scratch(fdir, ["k_per_token"])
    try:
        shape = json.load(open(os.path.join(fdir, "shape.json")))
        pm = np.frombuffer(open(os.path.join(d, "k_per_token", "origins.raw"),
                                "rb").read(), np.int32)[10:10 + shape["blocks"]]
        pos0 = shape["context"] - shape["tokens"]       # first token's position
        slot = int(pm[pos0 // 16]) * 16 + pos0 % 16
        p = os.path.join(d, "k_per_token", "k_plane.raw")
        # head 1 group = payload elements 128..255 = payload bytes 64..127
        # (payload starts at row offset 0; the scale block starts at 512)
        off = slot * q.K_ROW_PADDED + q.DIMS_PER_HEAD // 2
        # its scale byte (index 1) must be the 0x00 fallback for this to be
        # the control
        scale_off = slot * q.K_ROW_PADDED + q.PAYLOAD_BYTES + 1
        with open(p, "r+b") as f:
            f.seek(scale_off)
            if f.read(1) != b"\x00":
                report(False, "N6 setup: the fallback group's scale byte is "
                       "not 0x00 -- control invalid")
                return
            f.seek(off)
            pre = f.read(1)
            if pre != b"\x00":
                report(False, "N6 setup: the fallback group's payload byte is "
                       "not the zero code (0x%02x) -- control invalid"
                       % pre[0])
                return
            f.seek(off)
            f.write(b"\x01")
        try:
            rf.check_set(d, "k_per_token", sha)
            report(False, "N6 non-zero payload under a 0x00 fallback scale "
                   "MUST be refused")
        except rf.FixtureRefusal as e:
            report(e.name == "FALLBACK",
                   "N6 fallback inconsistency refused (%s)" % e.name)
    finally:
        shutil.rmtree(d)


def n7_poison(fdir, sha):
    """Lift the poison on one unwritten slot's scale byte: the reader must
    refuse POISON."""
    d = scratch(fdir, ["k_per_token"])
    try:
        p = os.path.join(d, "k_per_token", "k_plane.raw")
        # slot 0 is unwritten (the run's slots are 480..511 under the boundary
        # map); lift its first scale byte 0xFF -> 0x7F
        off = q.PAYLOAD_BYTES
        with open(p, "r+b") as f:
            f.seek(off)
            if f.read(1) != b"\xff":
                report(False, "N7 setup: slot 0's scale byte is not the 0xFF "
                       "poison -- control invalid")
                return
            f.seek(off)
            f.write(b"\x7f")
        try:
            rf.check_set(d, "k_per_token", sha)
            report(False, "N7 lifted poison MUST be refused")
        except rf.FixtureRefusal as e:
            report(e.name == "POISON", "N7 lifted poison refused (%s)" % e.name)
    finally:
        shutil.rmtree(d)


def main(argv):
    fdir, program = argv[1], argv[3]
    print("P  positive controls")
    p1_roundtrip()
    p2_zero_policy()
    shape, inputs = load_fixtures(fdir)
    p3_scale_derivation(fdir, inputs)
    p4_numpy_vs_scalar(fdir, inputs)
    sha = rf.check_program(fdir, program)
    p5_reader(fdir, program, sha)
    print("N  negative controls (each must be caught)")
    n1_nibble_swap(fdir, sha)
    n2_wrong_axis_scale(fdir, inputs)
    n3_program_sha(fdir)
    n4_stride(fdir, sha)
    n5_wrongaxis_verdict(fdir, program, sha)
    n6_fallback(fdir, sha)
    n7_poison(fdir, sha)
    print()
    if FAILURES:
        print("FAIL (%d): %s" % (len(FAILURES), "; ".join(FAILURES)))
        return 1
    print("PASS -- all positive controls hold and all negative controls are "
          "caught")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))