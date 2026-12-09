#!/usr/bin/env python3
"""Host-side regression tests for the two 2026-12-09 fp4q2 fixes. No device needed.

  1. gen_inputs.fp8_e4m3_decode returns NaN for the two e4m3fn NaN patterns
     (0x7F / 0xFF) and is otherwise byte-identical to the old table (the old
     table scored 0x7F as +480, which let a fixture NaN byte score as a number).
  2. gen_inputs.fp4_random_record never leaves a 0x7F / 0xFF byte in a record's
     scale/pad regions (the 120..135 e8m0 draw includes 127 = 0x7F, an e4m3fn
     NaN; the carrier view reads those bytes as e4m3 and the device decodes
     them faithfully -> the 49,152 far/ts2 NaNs of runs/chain3/fp4q2-L7-identity).
  3. oracle.race_aware_score accepts every legal resolution of the K/V store
     race (the two 1,024 B carriers overlap inside the 1,104 B pair record and
     the kernel has no K/V barrier, so the committed run's n_diff 46,821 is a
     scheduling outcome, not corruption) and fails only on a byte that is
     neither plane's value.

Usage:  python3 test_l1_fixes.py
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_inputs as gi
import oracle as orcl

HERE = os.path.dirname(os.path.abspath(__file__))


def _kernel_map():
    for name in ("kernel-map.fp4q2-main.json", "kernel-map.fp4q2-own.json"):
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            m = json.load(open(p))
            for key in ("program", "hsaco_dir"):
                if os.path.exists(m[key]):
                    return m
            # paths from the other checkout: rebase to this one if the lane
            # tree is byte-identical there
            base = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
            m2 = dict(m)
            m2["program"] = os.path.join(base, "tools", "c2", "apu-kv-fp4q-20261209",
                                         "work", "out", "llm.fp4f-final.loom")
            m2["hsaco_dir"] = os.path.join(base, "tools", "c2", "apu-kv-fp4q-20261209",
                                           "work", "compile1151")
            if os.path.exists(m2["program"]):
                return m2
    raise SystemExit("test_l1_fixes: no kernel map with a resolvable program")


def test_decode_nan_patterns():
    b = np.arange(256, dtype=np.uint8)
    d = gi.fp8_e4m3_decode(b)
    assert np.isnan(d[0x7F]) and np.isnan(d[0xFF]), (d[0x7F], d[0xFF])
    assert float(d[0x7E]) == 448.0 and float(d[0xFE]) == -448.0
    assert float(d[0x7C]) == 384.0 and float(d[0x78]) == 256.0
    assert float(d[0x00]) == 0.0 and np.signbit(d[0x80]) and float(d[0x80]) == 0.0
    # old-table identity on every finite code (0x7F/0xFF excluded)
    old = gi.fp8_e4m3_decode(np.where((b & 0x7F) == 0x7F, 0x7E, b))
    new_finite = d[(b & 0x7F) != 0x7F]
    old_finite = old[(b & 0x7F) != 0x7F]
    assert np.array_equal(new_finite, old_finite)
    print("decode: 0x7F/0xFF -> NaN, finite table unchanged: OK")


def _fixture_records(sh):
    a = gi.make_arrays(sh)
    flat = np.asarray(a["arena"], np.uint8).reshape(-1)
    n_rec = flat.size // 1104
    return flat[: n_rec * 1104].reshape(n_rec, 1104)


def test_fixture_scale_regions():
    km = _kernel_map()
    sh = gi.shape_table(km["program"], kernels=list(km["kernels"].keys()), layer=7,
                        page_map="identity", kernel_sym=km["kernels"],
                        expect_sha=km["program_sha256"], layout_scope=km["layout_scope"])
    rec = _fixture_records(sh)
    k_scale = rec[:, 512:520]   # 8 B  K e8m0 scale  (carrier row kv4, dims 0..7)
    k_pad = rec[:, 520:528]     # 8 B  K pad         (carrier row kv4, dims 8..15)
    v_scale = rec[:, 1040:1104]  # 64 B V e8m0 scale (carrier row kv4, dims 0..63)
    for name, block in (("k_scale", k_scale), ("k_pad", k_pad), ("v_scale", v_scale)):
        bad = np.isin(block, [0x7F, 0xFF])
        assert not bad.any(), "%s still carries e4m3 NaN bytes: %d" % (name, int(bad.sum()))
    # whole-record check: no NaN-pattern byte anywhere in the 10,240 record bytes
    assert not np.isin(rec, [0x7F, 0xFF]).any()
    # e8m0 finiteness preserved: every scale byte still decodes as a finite e8m0
    for name, block in (("k_scale", k_scale), ("v_scale", v_scale)):
        b = np.asarray(block, np.uint8).reshape(-1)
        assert (b != 0xFF).all()  # 0x00 is valid e8m0 (2^-127); only 0xFF is the NaN
        f = 2.0 ** (b.astype(np.int32) - 127)
        assert np.isfinite(f).all()
    print("fixture: scale/pad regions NaN-free, e8m0-finite: OK")
    return sh


def _synthetic(sh):
    ad = sh["addressing"]
    NS = 4
    rng = np.random.default_rng(1)
    overlay = {}
    for plane in (2 * 7, 2 * 7 + 1):
        for slot in range(NS):
            overlay[(plane, slot)] = rng.integers(0, 256, 1024, dtype=np.uint8)
    base = np.zeros(gi.arena_bytes(sh), np.uint8)
    return ad, overlay, base


def test_race_score_synthetic(sh):
    ad, overlay, base = _synthetic(sh)
    size = base.size
    max_contested = 496 * 4 + 448 * 3  # region B same-record + region A prev-V spill

    def apply(order):
        out = np.array(base, np.uint8)
        for (pl, sl) in order:
            off = orcl.plane_addr(ad, pl, sl)
            row = np.asarray(overlay[(pl, sl)], np.uint8)
            out[off:off + row.size] = row
        return out

    k_first = sorted(overlay, key=lambda ps: (ps[1], ps[0]))    # K(t) then V(t)
    v_first = sorted(overlay, key=lambda ps: (ps[1], -ps[0]))   # V(t) then K(t)
    sim_k = apply(k_first)
    sim_v = apply(v_first)
    # the two per-token orders differ exactly where the kernel's K/V subgroups
    # race (region B of each record); that difference is what the committed
    # run's n_diff 46,821 is
    assert (sim_k != sim_v).any()

    sk = orcl.race_aware_score(sim_k, base, overlay, sh["pool"], ad)
    assert sk["pass"] and sk["n_illegal"] == 0
    contested = sk["n_contested"]
    assert max_contested - 80 < contested <= max_contested

    # a resolution where every contended byte takes the OTHER plane's value
    # build the two pure extremes explicitly: every contested byte K's value, or V's
    def pure(k_wins):
        rows_k = sorted((k for k in overlay if k[0] == 2 * 7),
                        key=lambda ps: orcl.plane_addr(ad, ps[0], ps[1]))
        rows_v = sorted((k for k in overlay if k[0] == 2 * 7 + 1),
                        key=lambda ps: orcl.plane_addr(ad, ps[0], ps[1]))
        out = np.array(base, np.uint8)
        for rows in ((rows_v, rows_k) if k_wins else (rows_k, rows_v)):
            for (pl, sl) in rows:
                off = orcl.plane_addr(ad, pl, sl)
                row = np.asarray(overlay[(pl, sl)], np.uint8)
                out[off:off + row.size] = row
        return out
    exp_kwin = pure(True)
    exp_vwin = pure(False)
    cmask = exp_kwin != exp_vwin
    flipped = sim_k.copy()
    flipped[cmask] = exp_vwin[cmask]
    sf = orcl.race_aware_score(flipped, base, overlay, sh["pool"], ad)
    assert sf["pass"] and sf["n_illegal"] == 0
    assert sf["race"]["k_won"] + sf["race"]["v_won"] == int(cmask.sum())

    # one corrupted contended byte (a third value) must fail
    idx = np.where(cmask)[0]
    kb, vb = int(exp_kwin[idx[0]]), int(exp_vwin[idx[0]])
    third = (kb + 1) % 256
    while third in (kb, vb):
        third = (third + 1) % 256
    bad = flipped.copy()
    bad[idx[0]] = np.uint8(third)
    sb = orcl.race_aware_score(bad, base, overlay, sh["pool"], ad)
    assert not sb["pass"] and sb["n_illegal"] == 1

    # one corrupted uncontended byte must fail too
    bad2 = flipped.copy()
    idx2 = np.where(~cmask)[0]
    third2 = (int(flipped[idx2[0]]) + 1) % 256
    bad2[idx2[0]] = np.uint8(third2)
    sb2 = orcl.race_aware_score(bad2, base, overlay, sh["pool"], ad)
    assert not sb2["pass"] and sb2["n_illegal"] == 1
    print("race score: legal resolutions pass, corruption fails: OK")


def test_race_score_real_writer(sh):
    """The real writer_reference overlay: every resolution passes, and the
    decoded rows are finite (the writer can never emit 0x7F/0xFF)."""
    a = gi.make_arrays(sh)
    ad = sh["addressing"]
    overlay = orcl.writer_reference(a["k_in"], a["v_in"], a["info"], a["origins"], sh,
                                    pos_bytes=1104, addressing=ad)
    base = np.asarray(a["arena"], np.uint8).reshape(-1)
    exp = orcl.expected_arena(base, overlay, sh["pool"], 1104, addressing=ad)
    assert not np.isin(exp, [0x7F, 0xFF]).any()
    decoded = gi.fp8_e4m3_decode(np.concatenate(
        [np.asarray(row, np.uint8) for row in overlay.values()]))
    assert not np.isnan(decoded).any()

    def apply(order):
        out = np.array(base, np.uint8)
        for (pl, sl) in order:
            off = orcl.plane_addr(ad, pl, sl)
            row = np.asarray(overlay[(pl, sl)], np.uint8)
            out[off:off + row.size] = row
        return out

    for name, order in (("k-first", sorted(overlay, key=lambda ps: (ps[1], ps[0]))),
                        ("v-first", sorted(overlay, key=lambda ps: (ps[1], -ps[0])))):
        sim = apply(order)
        r = orcl.race_aware_score(sim, base, overlay, sh["pool"], ad)
        assert r["pass"] and r["n_illegal"] == 0, name
        print("race score (%s real writer writeback): pass, k_won=%d v_won=%d"
              % (name, r["race"]["k_won"], r["race"]["v_won"]))


def main():
    test_decode_nan_patterns()
    sh = test_fixture_scale_regions()
    test_race_score_synthetic(sh)
    test_race_score_real_writer(sh)
    print("ALL TESTS PASS")


if __name__ == "__main__":
    main()
