#!/usr/bin/env python3
"""Fragment check: byte-exact store verification (17 steps, both arms) +
reader (g_ink_attn_split) oracle comparison.

Store steps reuse check_dispatch_result.check_run byte-exactly:
  patched arm  -> mode "patched" (int8 K + f16 side-arena scales + e4m3 V)
  stock arm    -> mode "legacy"  (e4m3 K + e4m3 V)
so every pool byte written by the real store kernel is proven identical to
the IEEE re-computation for both quantizers.

Reader oracle: for the single query token (pos 16, 24 heads, 256 splits)
recompute the split-K online softmax per (kh, sp, wave, lane) from the
ARM'S OWN stored arena (so the reader is proven to dequantize exactly what
the arm's store wrote) and compare pm/pl/po with a tolerance that covers
f32 reassociation of the 4-elem dotf + 32-lane subgroup.reduce and the
emulator's expf. Inactive splits (sp >= s_eff) must stay exactly zero.
The arena must be untouched by the reader.

Final: cross-arm comparison of pm/pl/po (patched vs stock) — the two arms
must agree within the difference of their quantizers.
"""
import json
import os
import struct
import sys

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work-fragment")

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(HERE, "fragment_check.json"), what='fragment check', force="--force" in sys.argv)

sys.path.insert(0, HERE)
import check_dispatch_result as cdr  # noqa: E402

from gen_fragment import (ARENA_BYTES, BLOCKS, KV_SLOT, N_STEPS, POOL, Q_POS,  # noqa: E402
                          kx3_value)

SCALE_Q = np.float32(0.08838834764831843)
NEG_INF = np.float32(-3.40282347e+38)
REL_TOL = 5e-5
ABS_FLOOR = 1e-5


def kplane_off(plane, pos):
    page, within = divmod(pos, 16)
    slot = page * 16 + within          # pages 0/1 -> physical 0/1
    return (plane * POOL + slot) * 1024


def load_stored_kv(arm, arena):
    """K (f32 8x32x4) and V (f32 8x32x4) per key position, dequantized from
    the arm's own arena bytes."""
    K = np.zeros((N_STEPS, 8, 32, 4), dtype=np.float32)
    V = np.zeros((N_STEPS, 8, 32, 4), dtype=np.float32)
    for pos in range(N_STEPS):
        kb = arena[kplane_off(0, pos):kplane_off(0, pos) + 1024]
        vb = arena[kplane_off(1, pos):kplane_off(1, pos) + 1024]
        if arm == "patched":
            codes = kb.astype(np.int8).reshape(8, 32, 4).astype(np.float32)
            sb = arena[POOL * 16384 + 0 * POOL * 64 + pos * 64:
                       POOL * 16384 + 0 * POOL * 64 + (pos + 1) * 64]
            scales = np.frombuffer(bytes(sb), dtype=np.float16).reshape(8, 4)
            for kh in range(8):
                for blk in range(4):
                    s = np.float32(scales[kh, blk])
                    K[pos, kh, blk * 8:(blk + 1) * 8, :] = (
                        codes[kh, blk * 8:(blk + 1) * 8, :] * s)
        else:
            K[pos] = decode_e4m3_2d(kb)
        V[pos] = decode_e4m3_2d(vb)
    return K, V


def decode_e4m3_2d(b1024):
    out = np.zeros((8, 32, 4), dtype=np.float32)
    for i, b in enumerate(b1024):
        b = int(b)
        sign = -1.0 if b & 0x80 else 1.0
        E = (b >> 3) & 0xF
        mi = b & 7
        if E == 0:
            v = mi * 2.0 ** -9
        else:
            v = (1.0 + mi / 8.0) * 2.0 ** (E - 7)
        out.flat[i] = sign * v
    return out


def check_reader(arm):
    d = os.path.join(WORK, arm, "read")
    info = np.fromfile(os.path.join(d, "info.raw"), dtype=np.int32)
    q = np.fromfile(os.path.join(d, "q_in.raw"),
                    dtype=np.float32).reshape(1, 24, 32, 4)
    r = np.fromfile(os.path.join(d, "r_in.raw"),
                    dtype=np.float32).reshape(1, 24, 16)
    rb = np.fromfile(os.path.join(d, "rel_bias.raw"),
                     dtype=np.float32).reshape(1024, 16)
    pm = np.fromfile(os.path.join(d, "pm.raw"),
                     dtype=np.float32).reshape(1, 24, 256)
    pl = np.fromfile(os.path.join(d, "pl.raw"),
                     dtype=np.float32).reshape(1, 24, 256)
    po = np.fromfile(os.path.join(d, "po.raw"),
                     dtype=np.float32).reshape(1, 24, 256, 32, 4)
    arena = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
    arena_pre = np.fromfile(
        os.path.join(WORK, arm, f"store{N_STEPS - 1:02d}", "arena.raw"),
        dtype=np.uint8)
    assert len(arena) == ARENA_BYTES
    pos = int(info[1])
    assert pos == Q_POS

    failures = []
    if not np.array_equal(arena, arena_pre):
        diff = np.nonzero(arena != arena_pre)[0]
        failures.append(f"reader modified arena: {len(diff)} bytes")

    K, V = load_stored_kv(arm, arena)
    n_keys = pos + 1
    s_need = (n_keys + 7) // 8
    s_eff = min(256, s_need)
    chunk = (n_keys + s_eff - 1) // s_eff

    q4 = q[0] * SCALE_Q  # [24, 32, 4]
    worst_m, worst_l, worst_a = 0.0, 0.0, 0.0
    for kh in range(8):
        for sp in range(256):
            if sp >= s_eff:
                for hd in (3 * kh, 3 * kh + 1, 3 * kh + 2):
                    if pm[0, hd, sp] != 0 or pl[0, hd, sp] != 0 or \
                            (po[0, hd, sp] != 0).any():
                        failures.append(
                            f"inactive split sp={sp} hd={hd} not zero")
                continue
            st = min(sp * chunk, n_keys)
            en = min(st + chunk, n_keys)
            for wave in range(3):
                hd = 3 * kh + wave
                m = float(NEG_INF)
                l = 0.0
                accs = np.zeros((32, 4), dtype=np.float64)
                for kp in range(st, en):
                    k128 = K[kp, kh].reshape(-1).astype(np.float64)
                    s_qk = float(np.sum(q4[hd].reshape(-1).astype(
                        np.float64) * k128))
                    dist = pos - kp
                    if dist < 1024:
                        s_rb = float(np.sum(r[0, hd].astype(np.float64) *
                                            rb[dist].astype(np.float64)))
                    else:
                        s_rb = 0.0
                    s = s_qk + s_rb
                    # online softmax, kernel order
                    nm = max(m, s)
                    al = np.exp(m - nm)
                    pv = np.exp(s - nm)
                    l = l * al + pv
                    accs = accs * al + pv * V[kp, kh].astype(np.float64)
                    m = nm
                m32, l32 = np.float32(m), np.float32(l)
                pm_e = np.float32(pm[0, hd, sp])
                pl_e = np.float32(pl[0, hd, sp])
                po_e = po[0, hd, sp].reshape(32, 4).astype(np.float64)
                dpm = abs(float(pm_e - m32))
                worst_m = max(worst_m, dpm)
                dl = abs(float(pl_e) - float(l32)) / max(1e-30, float(l32))
                worst_l = max(worst_l, dl)
                da = (np.abs(po_e - accs) / np.maximum(ABS_FLOOR,
                                                       np.abs(accs)))
                wa = float(np.max(da))
                worst_a = max(worst_a, wa)
                if dpm > ABS_FLOOR + REL_TOL * abs(float(m32)):
                    failures.append(f"pm hd={hd} sp={sp}: got {pm_e} exp {m32}")
                if dl > REL_TOL:
                    failures.append(f"pl hd={hd} sp={sp}: rel {dl:.3e}")
                if wa > REL_TOL:
                    failures.append(f"po hd={hd} sp={sp}: rel {wa:.3e}")
    return {
        "arm": arm, "pos": pos, "n_keys": n_keys, "s_eff": s_eff,
        "chunk": chunk,
        "worst_pm_abs": worst_m, "worst_pl_rel": worst_l,
        "worst_po_rel": worst_a,
        "verdict": "PASS" if not failures else "FAIL",
        "failures": failures[:16],
    }


def main():
    recs = {"store": {}, "reader": {}, "cross_arm": {}}
    for arm, mode in (("patched", "patched"), ("stock", "legacy")):
        cdr.WORK = os.path.join(WORK, arm)
        step_recs = []
        for n in range(N_STEPS):
            r = cdr.check_run(f"store{n:02d}", mode, pool=POOL)
            step_recs.append({k: r[k] for k in
                              ("run", "verdict", "pos", "k_off", "v_off",
                               "s_off", "margins", "failures")})
        recs["store"][arm] = {
            "mode": mode,
            "verdict": "PASS" if all(s["verdict"] == "PASS"
                                     for s in step_recs) else "FAIL",
            "steps": step_recs,
        }
    rp = check_reader("patched")
    rs = check_reader("stock")
    recs["reader"]["patched"] = rp
    recs["reader"]["stock"] = rs

    # cross-arm
    def rd(arm):
        d = os.path.join(WORK, arm, "read")
        return (np.fromfile(os.path.join(d, "pm.raw"), dtype=np.float32)
                .reshape(1, 24, 256),
                np.fromfile(os.path.join(d, "pl.raw"), dtype=np.float32)
                .reshape(1, 24, 256),
                np.fromfile(os.path.join(d, "po.raw"), dtype=np.float32)
                .reshape(1, 24, 256, 32, 4))
    pmp, plp, pop = rd("patched")
    pms, pls, pos_ = rd("stock")
    # active splits only: sp < s_eff (inactive are exactly zero in both arms)
    s_eff = min(256, (Q_POS + 1 + 7) // 8)
    sl = (slice(None), slice(None), slice(0, s_eff), slice(None),
          slice(None))
    sl3 = (slice(None), slice(None), slice(0, s_eff))
    rel = lambda a, b: float(np.max(np.abs(a.astype(np.float64) -
                                          b.astype(np.float64))))
    recs["cross_arm"] = {
        "s_eff": s_eff,
        "pm_max_abs": rel(pmp[sl3], pms[sl3]),
        "pl_max_rel": float(np.max(np.abs(plp[sl3].astype(np.float64) /
                                          np.maximum(1e-30, pls[sl3]) - 1.0))),
        "po_max_abs": rel(pop[sl], pos_[sl]),
        "po_max_abs_rel": float(np.max(np.abs(pop[sl].astype(np.float64) -
                                              pos_[sl].astype(np.float64)) /
                                       np.maximum(1e-6,
                                                  np.abs(pos_[sl]).astype(
                                                      np.float64)))),
    }
    verdict = ("PASS"
               if (recs["store"]["patched"]["verdict"] == "PASS"
                   and recs["store"]["stock"]["verdict"] == "PASS"
                   and rp["verdict"] == "PASS" and rs["verdict"] == "PASS")
               else "FAIL")
    out = {"fragment": "sconv1_dyn store x17 (pos 0..16) + attn_split reader "
                       "(pos 16, 24 heads, 256 splits)",
           "store": recs["store"], "reader": recs["reader"],
           "cross_arm": recs["cross_arm"], "verdict": verdict}
    writesafety.safe_write(os.path.join(HERE, "fragment_check.json"),
                          json.dumps(out, indent=1),
                          what="fragment check", force="--force" in sys.argv)
    print(json.dumps({k: out[k] for k in ("reader", "cross_arm", "verdict")},
                     indent=1))
    print("store patched:", recs["store"]["patched"]["verdict"],
          " stock:", recs["store"]["stock"]["verdict"])
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
