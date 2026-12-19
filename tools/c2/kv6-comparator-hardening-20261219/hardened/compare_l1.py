#!/usr/bin/env python3
"""HARDENED comparator: kv6 g_ink_attn_split emulator outputs vs the f64 oracle.

Hardened copy of kv6-reader-l1-20261219/compare_l1.py
(sha256 567ad7ce2ec0260701cc4fdbabd525489a59caeb0acc4c62e0f19776d7f4b7a8,
byte-identical to kv6-chain-writer-reader-20261219/work/compare_l1.py) for
campaign kv6-comparator-hardening-20261219. Fixes audit findings F1, F2, F12
(kv6-l1-audit-20261219/records/audit.json):

  F1  non-finite guard: `bad = delta > bound` scores a NaN/Inf delta or
      reference as within tolerance (NaN > bound is False). Now
      `bad = (delta > bound) | ~isfinite(delta) | ~isfinite(ref) |
      ~isfinite(got)` on kernel, oracle and delta, both sides, all classes
      (pattern: kv6-reader-direct-20261219/compare_direct.py nonfinite mask).
  F2  pl bound: the original code evaluated pl as flat 1e-3 + 1e-3 = 2e-3
      (tol(kpl, epl, 1e-3, 0.0, 1e-3)) while the docstring, the record and
      the pre-registration authority (kvint8-apu-port-20261217/work/l1-reader/
      compare_l1.py lines 91-93: bound_pl = 1e-3*max(1,|ref|)) state
      1e-3*max(1,|ref|). The documented form is now implemented. Thresholds
      are NOT relaxed: the change is looser than the old code only for
      |ref|>2 and tighter for |ref|<1; it is the form every record quotes.
  F12 explicit non-finite counter folded into the PASS predicate, so a
      written non-finite cell cannot pass as "written" (poison only counts
      unwritten 0x5a5a5a5a cells).

Pre-registered tolerances (identical to the int8 R1 reader differential,
kvint8-apu-port-20261217/work/l1-reader/compare_l1.py, set before any kernel
output was seen there and carried over unchanged):
  pm : |delta| <= 1e-3 + 1e-4*|ref|
  pl : |delta| <= 1e-3 * max(1, |ref|)
  po : |delta| <= 1e-3 * max(1, |ref|) + 1e-5
Rationale (int8 REPORT): f32 dot rounding over 128 elems (~1e-5 abs on scores
of |s|<~50), f32 8-term accumulation. The 6-bit values are smaller in magnitude
than the int8 arm (|q|<=32 vs 127 at the same scale class), so the same bound
is at least as generous as before. NOT relaxed.

Sentinel gate: splits sp >= s_eff(tok) must remain 0x5a5a5a5a in pm/pl/po.
Poison count: active-region cells still 0x5a5a5a5a (kernel did not write).

--expected format : the documented 6-bit g16 layout oracle (expected to FAIL if
                    the kernel deviates from the format)
--expected kernel : the kernel-addressing model oracle (expected to PASS if the
                    kernel is internally consistent with its own byte reads)
Exit 0 iff the oracle comparison PASSes for the chosen expectation.
"""
import argparse
import json
import os
import sys

import numpy as np

SENT32 = np.uint32(0x5A5A5A5A)


def load32(path):
    return np.fromfile(path, dtype="<u4")


def f32(a):
    return a.view(np.float32).astype(np.float64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--expected", choices=["format", "kernel"], required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    d = os.path.abspath(a.rundir)
    man = json.load(open(os.path.join(os.path.dirname(d), "manifest.json")))
    TOKENS = man["params"]["tokens"]
    res = {"rundir": d, "expected_mode": a.expected, "tokens": TOKENS,
           "comparator": "kv6-comparator-hardening-20261219/hardened/compare_l1.py",
           "hardens": ["F1", "F2", "F12"]}

    exp = np.load(os.path.join(d, f"expected_{a.expected}.npz"))
    s_eff = [int(exp[f"s_eff_{t}"]) for t in range(TOKENS)]
    epm, epl, epo = exp["pm"], exp["pl"], exp["po"]   # f32 [T,24,64], [T,24,64,32,4]

    gpm = load32(os.path.join(d, "pm.raw")).reshape(TOKENS, 24, 64)
    gpl = load32(os.path.join(d, "pl.raw")).reshape(TOKENS, 24, 64)
    gpo = load32(os.path.join(d, "po.raw")).reshape(TOKENS, 24, 64, 32, 4)

    # ---- sentinel gate + poison ------------------------------------------
    sent_ok, poison = True, 0
    for t in range(TOKENS):
        sent_ok &= bool(np.all(gpm[t][:, s_eff[t]:] == SENT32))
        sent_ok &= bool(np.all(gpl[t][:, s_eff[t]:] == SENT32))
        sent_ok &= bool(np.all(gpo[t][:, s_eff[t]:] == SENT32))
        poison += int(np.sum(gpm[t][:, :s_eff[t]] == SENT32))
        poison += int(np.sum(gpl[t][:, :s_eff[t]] == SENT32))
        poison += int(np.sum(gpo[t][:, :s_eff[t]] == SENT32))
    res["sentinel_ok"] = bool(sent_ok)
    res["poison_active_cells"] = poison

    # ---- tolerance comparison (active region, per token) ------------------
    # F1: a non-finite delta, reference or kernel value is a FAILURE, never a
    # silent pass (NaN > bound is False). F12: counted explicitly as well.
    def tol(got, ref, bound):
        delta = np.abs(got - ref)
        nonfinite = ~np.isfinite(delta) | ~np.isfinite(ref) | ~np.isfinite(got)
        bad = nonfinite | (delta > bound)
        fin = ~nonfinite
        return (int(bad.sum()),
                float(delta[fin].max()) if fin.any() else None,
                int(nonfinite.sum()))

    per_tok, n_over_all, n_nonfinite_all, first_over = [], 0, 0, []
    for t in range(TOKENS):
        kpm, kpl = f32(gpm[t]), f32(gpl[t])
        kpo = f32(gpo[t]).reshape(24, 64, 128)          # element e = lane*4+j
        epm_t, epl_t = epm[t][:, :s_eff[t]], epl[t][:, :s_eff[t]]
        epo_t = epo[t][:, :s_eff[t]].reshape(24, s_eff[t], 128)
        # F2: pl bound is the documented 1e-3*max(1,|ref|), not flat 2e-3
        n_pm, d_pm, nf_pm = tol(kpm[:, :s_eff[t]], epm_t,
                                1e-3 + 1e-4 * np.abs(epm_t))
        n_pl, d_pl, nf_pl = tol(kpl[:, :s_eff[t]], epl_t,
                                1e-3 * np.maximum(1.0, np.abs(epl_t)))
        n_po, d_po, nf_po = tol(kpo[:, :s_eff[t]], epo_t,
                                1e-3 * np.maximum(1.0, np.abs(epo_t)) + 1e-5)
        n_over_all += n_pm + n_pl + n_po
        n_nonfinite_all += nf_pm + nf_pl + nf_po
        per_tok.append({"tok": t, "s_eff": s_eff[t],
                        "pm": {"n_over": n_pm, "n_nonfinite": nf_pm, "max_abs_delta": d_pm},
                        "pl": {"n_over": n_pl, "n_nonfinite": nf_pl, "max_abs_delta": d_pl},
                        "po": {"n_over": n_po, "n_nonfinite": nf_po, "max_abs_delta": d_po}})
        bad_idx = np.argwhere((np.abs(kpo[:, :s_eff[t]] - epo_t)
                               > 1e-3 * np.maximum(1.0, np.abs(epo_t)) + 1e-5))
        for h, s, e in bad_idx[:6].tolist():
            first_over.append({"tok": t, "hd": int(h), "sp": int(s), "elem": int(e),
                               "lane": int(e // 4), "j": int(e % 4),
                               "got": float(kpo[h, s, e]), "ref": float(epo_t[h, s, e])})
        if bad_idx.size and len(first_over) < 12:
            first_over = first_over[:12]
    res["per_token"] = per_tok
    res["n_over_total"] = n_over_all
    res["nonfinite_cells"] = n_nonfinite_all
    res["first_over"] = first_over[:12]

    oracle_ok = bool(sent_ok) and poison == 0 and n_over_all == 0 and n_nonfinite_all == 0
    res["oracle_verdict"] = "PASS" if oracle_ok else "FAIL"
    res["PASS"] = oracle_ok
    print(json.dumps(res, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)
    sys.exit(0 if oracle_ok else 1)


if __name__ == "__main__":
    main()