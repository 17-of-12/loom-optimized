#!/usr/bin/env python3
"""Independent byte-exact oracle for g_ink_sconv1_dyn_kv_prep_store (W1, int8
KV) on the CURRENT contract of out/llm.int8.loom (sha adf6f0d0..., kernel body
L42404-42664). Ported from inkling/work/kvint8v2/dispatch-check/check_dispatch_result.py
(old program: K int8 + V e4m3); adapted to: int8 K AND V with per-32-value f16
sidecar scales at (plane*pool+slot) (k_plane=2*kv_slot, v_plane=k_plane+1),
post-normalizer quantization of %kout/%vout, and the [-127,127] clamp before
fptosi.

Method (same family as the proven old check, made stronger):
  * K is band-free: weights/dyn zero -> kres = kx3 exactly; kf0 >= 2.0 for
    every head (asserted on staged data) -> kf = 1.0 exactly, so kout = kconv
    and no dotf/reassoc or subgroup.reduce re-association can move any byte.
  * V carries the rsqrtf<afn> normalizer. The oracle bands the per-head vm by
    +-8 ulp (dotf|reassoc + subgroup.reduce re-association) and the rsqrt
    result by a further +-16 ulp (device rsqrt error + f64-vs-f32 rounding)
    and REQUIRES every (head, block) codes AND scale bytes to be invariant
    across the whole 9x13-candidate band. A block that is not invariant fails
    the check here, before any comparison.
  * Margins asserted on the actually staged data: every quotient >= 1e-3 from
    a .5 rounding boundary except clamp-block elements (|q| >= 127.5+1e-3,
    clamp required); every f16 scale >= 0.1 steps (K) / >= 0.005 steps (V
    tripwire) from the nearest f16 midpoint.
  * Tiny-scale clamp block (kh7,kblk1 at t=2): K kconv = +-2^-17 exactly,
    dd = f32(2^-17)/127 = 1.00787*2^-24 -> f16 subnormal k=1 -> scale = 2^-24,
    q = +-128.0 exactly -> roundf -> +-128 -> clamp -> +-127 (0x7F/0x81).
    WITHOUT the clamp, fptosi(+-128) wraps to 0x80 - the clamp is observable.
    The K/V scale byte 0x0001 assumes IEEE f16 subnormal PRESERVATION (the
    oracle's np.float16 semantics). If the device flushes f16 subnormal
    outputs the scale byte reads 0x0000 and comparison reports that site as
    the first difference; the CODES are +-127 under either policy (flush ->
    scale 0 -> q = +-inf -> clamp -> +-127), so the KV payload is
    policy-independent. Reported, not hidden.

Negative control: --corrupt k_scale_bit|v_plane_shift perturbs the EXPECTED
arena (not the device output) and the comparison must FAIL.
"""
import json
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")

SC4 = np.float32(0.3333333333333333)
QK_THR = np.float32(22.627416610717773)
EPS = np.float32(9.999999974752427e-07)
INV_D = np.float32(0.0078125)

VM_BAND = (0, 1, -1, 2, -2, 4, -4, 8, -8)             # ulp band on vm
RSQ_BAND = (0, 1, -1, 2, -2, 4, -4, 8, -8, 16, -16)   # further ulp band on rsqrt


def ring_pattern(seed):
    """seed 0 = READ-ring pattern, seed 1 = WRITE-ring pattern (different, so
    the at_fork vs in-place reader selection is observable in the arena)."""
    base = np.float32(-0.5) if seed == 0 else np.float32(0.25)
    return (np.arange(3 * 8 * 32 * 4, dtype=np.float32) * np.float32(0.001)
            + base)


def f16_midpoint_dist_steps(dd):
    """Distance in f16 steps from f32 value dd to the nearest f16 midpoint."""
    d16 = float(np.float16(dd))
    hi = float(np.nextafter(np.float16(d16), np.float16(np.inf)))
    lo = float(np.nextafter(np.float16(d16), np.float16(-np.inf)))
    step = hi - lo
    return min(abs(dd - (d16 + hi) / 2.0), abs(dd - (d16 + lo) / 2.0)) / step


def quant_blocks(vals32x4, specials, kh):
    """One head's (32,4) post-normalizer f32 values -> 4 blocks of
    (codes i8[32], scale f16, min_half, min_midpoint_steps, clamp_required).
    Mirrors the kernel block path: 8-lane xor-reduce amax over 32 values;
    guard amax>0; scale = f16(amax/127); q = round(v/extf(scale));
    select(guard); min(.,127); max(.,-127); fptosi."""
    out = []
    for kblk in range(4):
        blk = vals32x4[kblk * 8:(kblk + 1) * 8].reshape(-1).astype(np.float32)
        amax = float(np.max(np.abs(blk)))
        clamp_req = bool(specials) and kh == 7 and kblk == 1
        if amax == 0.0:
            out.append((np.zeros(32, dtype=np.int8), np.float16(0.0),
                        1.0, 1.0, False))
            continue
        dd = np.float32(amax) / np.float32(127.0)
        d16 = np.float16(dd)
        q = blk / np.float32(d16)
        qr = np.round(q.astype(np.float64))
        if clamp_req:
            worst = float(np.min(np.abs(q)))
            assert worst >= 127.5 + 1e-3, f"clamp |q| too small: {worst}"
            mh = 1.0
        else:
            nz = q[np.abs(q) > 0]
            mh = float(np.min(np.abs(nz - np.floor(nz) - 0.5))) \
                if nz.size else 1.0
            assert mh >= 1e-3, f"quotient within 1e-3 of .5: {mh}"
        qc = np.minimum(np.maximum(qr, -127.0), 127.0)
        out.append((qc.astype(np.int8), d16, mh,
                    f16_midpoint_dist_steps(float(dd)), clamp_req))
    return out


def pack_blocks(blks):
    codes = b"".join(c.tobytes() for c, _d, _a, _b, _e in blks)
    scales = b"".join(struct.pack("<e", float(d)) for _c, d, _a, _b, _e in blks)
    return codes, scales


def check_run(name, corrupt="none"):
    d = os.path.join(FIX, name)
    cfg = json.load(open(os.path.join(d, "run-config.json")))
    meta = np.fromfile(os.path.join(d, "metadata.raw"), dtype=np.int32)
    info = np.fromfile(os.path.join(d, "info.raw"), dtype=np.int32)
    origins = np.fromfile(os.path.join(d, "origins.raw"), dtype=np.uint8)
    kraw = np.fromfile(os.path.join(d, "k_raw.raw"),
                       dtype=np.float32).reshape(8, 32, 4)
    vraw = np.fromfile(os.path.join(d, "v_raw.raw"),
                       dtype=np.float32).reshape(8, 32, 4)
    arena_in = np.fromfile(os.path.join(d, "arena_in.raw"), dtype=np.uint8)
    arena_got = np.fromfile(os.path.join(d, "arena_out.raw"), dtype=np.uint8)
    A = cfg["arena_bytes"]
    assert len(arena_in) == A and len(arena_got) == A, "arena sizes"

    pos = int(info[1])
    start32 = int(meta[5])
    read64, write64, _z, fork64, map64 = struct.unpack("<5q", bytes(origins[:40]))
    n_pages = pos // 16 + 1
    assert len(origins) >= 40 + 4 * n_pages, "ORIGINS_TOO_SHORT"
    pages = struct.unpack(f"<{n_pages}i", origins[40:40 + 4 * n_pages])
    assert list(pages) == cfg["pages"], f"map {pages} vs {cfg['pages']}"
    page = pages[pos // 16]
    assert int(meta[0]) == 1 and int(meta[4]) == 1, "metadata count/length"

    pool, layer, kv_slot = cfg["pool"], cfg["layer"], cfg["kv_slot"]
    at_fork = (start32 == fork64)
    fresh = (start32 == 0)
    reader_base = read64 if at_fork else write64
    writer_base = write64
    layer_bytes = layer * cfg["layer_stride"]
    slot = page * 16 + (pos % 16)
    k_plane = kv_slot * 2
    v_plane = k_plane + 1
    k_off = (k_plane * pool + slot) * 1024
    v_off = (v_plane * pool + slot) * 1024
    so_k = pool * 16384 + (k_plane * pool + slot) * 64
    so_v = pool * 16384 + (v_plane * pool + slot) * 64
    krd = read64 + layer_bytes + cfg["off_k"]
    kwr = write64 + layer_bytes + cfg["off_k"]
    vrd = read64 + layer_bytes + cfg["off_v"]
    vwr = write64 + layer_bytes + cfg["off_v"]
    for lo, ln in ((k_off, 1024), (v_off, 1024), (so_k, 64), (so_v, 64),
                   (kwr, 12288), (vwr, 12288), (krd, 12288), (vrd, 12288)):
        assert 0 <= lo and lo + ln <= A, f"region out of arena: {lo}+{ln}"

    failures = []
    margins = {}

    # ---- K plane (band-free: kf = 1.0 exactly, asserted below) ---------------
    kconv = (kraw * SC4).astype(np.float32)
    head_sums = [float(np.sum(kconv[kh].astype(np.float64) ** 2))
                 for kh in range(8)]
    kf0 = float(QK_THR) / (float(np.float32(np.sqrt(max(head_sums))))
                           + float(EPS))
    margins["kf0_worst_head"] = round(kf0, 4)
    if kf0 < 2.0:
        failures.append(f"kf0={kf0} < 2.0: kf clamp not exact")
    k_mh, k_mm, k_clamp = 1.0, 1.0, False
    k_codes = bytearray()
    k_scales = bytearray()
    for kh in range(8):
        blks = quant_blocks(kconv[kh], cfg["specials"], kh)
        for _c, _d, mh, mm, cl in blks:
            k_mh, k_mm = min(k_mh, mh), min(k_mm, mm)
            k_clamp = k_clamp or cl
        c, s = pack_blocks(blks)
        k_codes += c
        k_scales += s
    margins["k_min_half"] = round(k_mh, 6)
    margins["k_min_f16_midpoint_steps"] = round(k_mm, 4)
    margins["k_clamp_exercised"] = k_clamp
    if k_mh < 1e-3:
        failures.append(f"K quotient near .5: {k_mh}")
    if k_mm < 0.1:
        failures.append(f"K f16 scale near midpoint: {k_mm}")
    if cfg["specials"] and not k_clamp:
        failures.append("K: clamp block not exercised")
    assert len(k_codes) == 1024 and len(k_scales) == 64

    # ---- V plane (banded: vm +-8 ulp, rsqrt further +-16 ulp; must be
    #      invariant across the whole band or this check fails here) ----------
    vconv = (vraw * SC4).astype(np.float32)
    v_codes = bytearray()
    v_scales = bytearray()
    v_mh, v_mm, v_clamp = 1.0, 1.0, False
    n_cand = len(VM_BAND) * len(RSQ_BAND)
    for kh in range(8):
        vtot = float(np.sum(vconv[kh].astype(np.float64) ** 2))
        vm = np.float32(np.float32(vtot) * INV_D + EPS)
        seen = {}
        last_key = None
        for j in VM_BAND:
            vm_j = np.float32(vm * np.float32(1.0 + j * 2.0 ** -23))
            r = np.float32(1.0 / np.sqrt(float(vm_j)))
            for k in RSQ_BAND:
                vrs = np.float32(r * np.float32(1.0 + k * 2.0 ** -23))
                vout = (vconv[kh] * vrs).astype(np.float32)
                blks = quant_blocks(vout, cfg["specials"], kh)
                last_key = (pack_blocks(blks))
                if last_key not in seen:
                    seen[last_key] = blks
        if len(seen) != 1:
            raise SystemExit(
                f"V HEAD {kh}: band NOT invariant - {len(seen)} distinct "
                f"(codes,scale) outcomes across {n_cand} candidates; fixture "
                f"does not pin the rsqrt regime")
        blks = seen[last_key]
        for _c, _d, mh, mm, cl in blks:
            v_mh, v_mm = min(v_mh, mh), min(v_mm, mm)
            v_clamp = v_clamp or cl
        c, s = pack_blocks(blks)
        v_codes += c
        v_scales += s
    margins["v_min_half"] = round(v_mh, 6)
    margins["v_min_f16_midpoint_steps"] = round(v_mm, 4)
    margins["v_band_candidates_per_head"] = n_cand
    margins["v_band_invariant"] = True
    margins["v_clamp_exercised"] = v_clamp
    if v_mh < 1e-3:
        failures.append(f"V quotient near .5: {v_mh}")
    if v_mm < 0.005:
        failures.append(f"V f16 scale near midpoint: {v_mm}")
    assert len(v_codes) == 1024 and len(v_scales) == 64

    # ---- expected arena -------------------------------------------------------
    # Ring geometry per g_gdn_slots: reader = at_fork ? read64 : write64,
    # writer = write64; both + layer_bytes (+ off_k/off_v). Slots are
    # 3 x 4096 B (view<3x8x32x4xf32>). knew = [kold[1], kold[2], kx3], or
    # [0, 0, kx3] when fresh. The generator stages patA at the read64-based
    # regions and patB at the write64-based ones; the read64-based regions
    # are never written (the kernel only reads them when at_fork).
    arena_exp = np.full(A, cfg["poison"], dtype=np.uint8)
    pat_a, pat_b = ring_pattern(0), ring_pattern(1)
    rd_k = read64 + layer_bytes + cfg["off_k"]
    rd_v = read64 + layer_bytes + cfg["off_v"]
    wr_k = write64 + layer_bytes + cfg["off_k"]
    wr_v = write64 + layer_bytes + cfg["off_v"]
    for base in (rd_k, rd_v):
        arena_exp[base:base + 12288] = np.frombuffer(
            pat_a.tobytes(), dtype=np.uint8)
    for base in (wr_k, wr_v):
        arena_exp[base:base + 12288] = np.frombuffer(
            pat_b.tobytes(), dtype=np.uint8)
    old_src = pat_a if at_fork else pat_b
    old1 = old_src[1 * 1024:2 * 1024]   # float32 elems 1024..2048 = bytes
    old2 = old_src[2 * 1024:3 * 1024]   # 4096..8192 (slot 1) / 8192..12288 (slot 2)
    z = np.zeros(1024, dtype=np.float32)
    for base, cur in ((wr_k, kraw), (wr_v, vraw)):
        s0 = z if fresh else old1
        s1 = z if fresh else old2
        arena_exp[base:base + 4096] = np.frombuffer(s0.tobytes(), dtype=np.uint8)
        arena_exp[base + 4096:base + 8192] = np.frombuffer(
            s1.tobytes(), dtype=np.uint8)
        arena_exp[base + 8192:base + 12288] = np.frombuffer(
            cur.tobytes(), dtype=np.uint8)
    arena_exp[k_off:k_off + 1024] = np.frombuffer(bytes(k_codes), dtype=np.uint8)
    arena_exp[v_off:v_off + 1024] = np.frombuffer(bytes(v_codes), dtype=np.uint8)
    arena_exp[so_k:so_k + 64] = np.frombuffer(bytes(k_scales), dtype=np.uint8)
    arena_exp[so_v:so_v + 64] = np.frombuffer(bytes(v_scales), dtype=np.uint8)

    # ---- negative control: corrupt the EXPECTED arena -------------------------
    control = None
    if corrupt == "k_scale_bit":
        off = so_k + 0 * 8 + 0 * 2
        arena_exp[off] ^= 0x01
        control = {"type": corrupt, "site": hex(off),
                   "intent": "flip one expected K-scale bit (head0 blk0)"}
    elif corrupt == "v_plane_shift":
        # wrong-slot control: expected V codes moved to the NEXT slot; the
        # real slot must then read poison against real codes -> FAIL.
        vc = np.frombuffer(bytes(v_codes), dtype=np.uint8).copy()
        arena_exp[v_off:v_off + 1024] = cfg["poison"]  # poison the true slot
        arena_exp[v_off + 1024:v_off + 2048] = vc      # codes in wrong slot
        control = {"type": corrupt, "site": hex(v_off),
                   "intent": "expected V codes placed in the wrong slot"}
    elif corrupt != "none":
        raise SystemExit(f"unknown corrupt {corrupt}")

    # ---- compare ---------------------------------------------------------------
    diff = np.nonzero(arena_exp != arena_got)[0]
    first = [f"arena[0x{int(i):x}] exp=0x{arena_exp[i]:02x} "
             f"got=0x{arena_got[i]:02x}" for i in diff[:12]]
    if len(diff):
        failures.extend(first)
        failures.append(f"differing bytes: {len(diff)} of {A}")

    def region_stats(lo, hi, label):
        return {"region": label, "bytes": hi - lo,
                "mismatching": int(np.count_nonzero(
                    arena_exp[lo:hi] != arena_got[lo:hi]))}

    regions = [
        region_stats(k_off, k_off + 1024, "k_codes"),
        region_stats(v_off, v_off + 1024, "v_codes"),
        region_stats(so_k, so_k + 64, "k_scales"),
        region_stats(so_v, so_v + 64, "v_scales"),
        region_stats(kwr, kwr + 12288, "k_ring_written"),
        region_stats(vwr, vwr + 12288, "v_ring_written"),
        region_stats(krd, krd + 12288, "read_ring_k_untouched"),
        region_stats(vrd, vrd + 12288, "read_ring_v_untouched"),
    ]
    # poison integrity everywhere outside the staged-ring + written regions
    protected = np.zeros(A, dtype=bool)
    for lo, hi in ((k_off, k_off + 1024), (v_off, v_off + 1024),
                   (so_k, so_k + 64), (so_v, so_v + 64),
                   (kwr, kwr + 12288), (vwr, vwr + 12288),
                   (krd, krd + 12288), (vrd, vrd + 12288)):
        protected[lo:hi] = True
    unexpected = int(np.count_nonzero((arena_got != cfg["poison"]) & ~protected))

    verdict = "PASS" if not failures else "FAIL"
    return {
        "run": name, "pos": pos, "start32": start32, "fresh": fresh,
        "at_fork": at_fork, "pool": pool, "blocks": cfg["blocks"],
        "slot": slot, "k_plane": k_plane, "v_plane": v_plane,
        "k_off": hex(k_off), "v_off": hex(v_off),
        "so_k": hex(so_k), "so_v": hex(so_v),
        "margins": margins, "regions": regions,
        "arena_bytes_compared": A,
        "differing_bytes": int(len(diff)),
        "unexpected_non_poison_bytes": unexpected,
        "corrupt_control": control,
        "verdict": verdict,
        "failures": failures[:24],
    }


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--corrupt", default="none",
                    choices=["none", "k_scale_bit", "v_plane_shift"])
    ap.add_argument("--runs", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    runs = a.runs.split(",") if a.runs else [
        "run0_fresh_t0", "run1_fresh_t2", "run2_inplace_t3",
        "run3_atfork_t1", "run4_crosspage_t2"]
    recs = [check_run(r, a.corrupt) for r in runs]
    verdict = "PASS" if all(r["verdict"] == "PASS" for r in recs) else "FAIL"
    rec = {"kernel": "g_ink_sconv1_dyn_kv_prep_store", "corrupt": a.corrupt,
           "runs": recs, "verdict": verdict}
    if a.out:
        with open(a.out, "w") as f:
            json.dump(rec, f, indent=1)
    print(json.dumps(rec, indent=1))
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
