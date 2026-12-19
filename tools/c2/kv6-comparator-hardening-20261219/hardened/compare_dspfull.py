#!/usr/bin/env python3
"""Comparator: g_dsp_attn_split_full emulator outputs vs the f64 oracle.

HARDENED copy of kv6-reader-dspfull-20261219/compare_dspfull.py
(sha256 c2a9b25e73e777bbc07e6f26432cc9be3db7209d4a8d9c79e38a284c86d8f896)
for campaign kv6-comparator-hardening-20261219. Fixes audit finding F5
(kv6-l1-audit-20261219/records/audit.json): the original counted non-finite
values on the KERNEL side only; a NaN/Inf oracle expectation still scored
inside tolerance (the audit's live probe returned rc=0 PASS). The expected
side is now counted and gated too. Tolerances UNCHANGED, pre-registered.

Tolerances: the pre-registered set from the reader L1 lineage, carried over
UNCHANGED (provenance: kvint8-apu-port-20261217 R1, restated verbatim in
kv6-reader-l1-20261219/REPORT.md):
  pm : |delta| <= 1e-3 + 1e-4*|ref|
  pl : |delta| <= 1e-3 * max(1, |ref|)
  po : |delta| <= 1e-3 * max(1, |ref|) + 1e-5
(Note: the split campaign's compare_l1.py CODE evaluates pl as 1e-3+1e-3
absolute while its REPORT/docstring states 1e-3*max(1,|ref|); this comparator
implements the documented form. The discrepancy is filed as a finding.)

This kernel's sentinel model differs from the split reader's: empty splits and
dead token-groups are WRITTEN by the kernel (pm = f32(-3.40282347e+38),
pl = 0.0, po = 0.0), not left at the 0x5a5a5a5a init. Checks:
  1. non-finite guard : no NaN/Inf anywhere in pm/pl/po (else FAIL)
  2. poison           : no 0x5a5a5a5a word left (every cell must be written)
  3. sentinel cells   : EXACT bit match to the kernel's constants
  4. active cells     : the tolerance formulas above, per token group
Exit 0 iff all checks pass. --json writes the record fragment.
"""
import argparse
import json
import os
import sys

import numpy as np

SENT32 = np.uint32(0x5A5A5A5A)
GROUP_NAMES = {0: "wg0_span0", 1: "wg1_span1", 2: "wg2_dead", 3: "wg3_span1b"}


def load32(path):
    return np.fromfile(path, dtype="<u4")


def f32(a):
    return a.view(np.float32).astype(np.float64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    d = os.path.abspath(a.rundir)
    man = json.load(open(os.path.join(os.path.dirname(d), "manifest.json")))
    TOKENS = man["params"]["tokens"]
    res = {"rundir": d, "tokens": TOKENS,
           "comparator": "kv6-comparator-hardening-20261219/hardened/compare_dspfull.py",
           "hardens": ["F5"]}

    exp = np.load(os.path.join(d, "expected.npz"))
    epm, epl = exp["pm"], exp["pl"]                      # f64 (f32-rounded)
    epo = exp["po"].reshape(TOKENS, 24, 16, 128)         # elem e = lane*4+j
    is_sent = exp["is_sent"]                              # (T,24,16) bool
    sent_bits = int(exp["sent_pm_bits"])

    gpm_u, gpl_u, gpo_u = (load32(os.path.join(d, f + ".raw"))
                           for f in ("pm", "pl", "po"))
    gpm = gpm_u.reshape(TOKENS, 24, 16)
    gpl = gpl_u.reshape(TOKENS, 24, 16)
    gpo = gpo_u.reshape(TOKENS, 24, 16, 32, 4)
    kpm, kpl = f32(gpm), f32(gpl)
    kpo = f32(gpo).reshape(TOKENS, 24, 16, 128)

    # 1. non-finite guard (F5 hardened: kernel AND expected side)
    nonfinite_kernel = int((~np.isfinite(kpm)).sum() + (~np.isfinite(kpl)).sum()
                           + (~np.isfinite(kpo)).sum())
    nonfinite_expected = int((~np.isfinite(epm)).sum() + (~np.isfinite(epl)).sum()
                             + (~np.isfinite(epo)).sum())
    nonfinite = nonfinite_kernel + nonfinite_expected
    res["nonfinite_cells"] = nonfinite
    res["nonfinite_cells_kernel"] = nonfinite_kernel
    res["nonfinite_cells_expected"] = nonfinite_expected

    # 2. poison: unwritten cells
    poison = int((gpm_u == SENT32).sum() + (gpl_u == SENT32).sum()
                 + (gpo_u == SENT32).sum())
    res["poison_cells"] = poison

    # 3. sentinel cells: exact bit match
    sent = is_sent
    sent_pm_bad = int(np.sum(gpm[sent] != np.uint32(sent_bits)))
    sent_pl_bad = int(np.sum(gpl[sent] != 0))
    sent_po_bad = int(np.sum(gpo[sent] != 0))
    res["sentinel"] = {"n_cells": int(sent.sum()), "pm_bit_mismatch": sent_pm_bad,
                       "pl_nonzero": sent_pl_bad, "po_nonzero": sent_po_bad,
                       "sent_pm_bits": f"0x{sent_bits:08x}"}
    sent_ok = sent_pm_bad == 0 and sent_pl_bad == 0 and sent_po_bad == 0

    # 4. active cells: tolerances
    act = ~sent
    per_group, n_over_all, first_over = [], 0, []
    for g in range(TOKENS // 4):
        ts = slice(4 * g, 4 * g + 4)
        # pm
        dp = np.abs(kpm[ts] - epm[ts])
        bp = 1e-3 + 1e-4 * np.abs(epm[ts])
        # pl
        dl = np.abs(kpl[ts] - epl[ts])
        bl = 1e-3 * np.maximum(1.0, np.abs(epl[ts]))
        # po (broadcast ref over 128 elems)
        dpo = np.abs(kpo[ts] - epo[ts])
        bo = 1e-3 * np.maximum(1.0, np.abs(epo[ts])) + 1e-5
        amask = np.broadcast_to(act[ts][..., None], dpo.shape)
        # F5 hardened: a non-finite delta or reference is a violation, never
        # a silent pass (NaN > bound is False).
        nfp = ~np.isfinite(dp) | ~np.isfinite(epm[ts])
        nfl = ~np.isfinite(dl) | ~np.isfinite(epl[ts])
        nfo = ~np.isfinite(dpo) | ~np.isfinite(epo[ts])
        np_ = int((((dp > bp) | nfp) & act[ts]).sum())
        nl_ = int((((dl > bl) | nfl) & act[ts]).sum())
        no_ = int((((dpo > bo) | nfo) & amask).sum())
        n_over_all += np_ + nl_ + no_
        gres = {"group": GROUP_NAMES[g], "tokens": f"{4*g}..{4*g+3}",
                "pm": {"n_over": np_, "max_abs_delta": float(dp[act[ts]].max()) if act[ts].any() else 0.0},
                "pl": {"n_over": nl_, "max_abs_delta": float(dl[act[ts]].max()) if act[ts].any() else 0.0},
                "po": {"n_over": no_, "max_abs_delta": float(dpo[amask].max()) if amask.any() else 0.0}}
        per_group.append(gres)
        bad = np.argwhere((dpo > bo) & amask)
        for _tg, h, s, e in bad[:4].tolist():
            first_over.append({"group": GROUP_NAMES[g], "tok_off": int(4 * g),
                               "hd": int(h), "sp": int(s), "elem": int(e),
                               "got": float(kpo[4 * g, h, s, e]), "ref": float(epo[4 * g, h, s, e])})
    res["per_group"] = per_group
    res["n_over_total"] = n_over_all
    res["first_over"] = first_over[:12]

    ok = (nonfinite == 0 and poison == 0 and sent_ok and n_over_all == 0)
    res["oracle_verdict"] = "PASS" if ok else "FAIL"
    res["PASS"] = ok
    print(json.dumps(res, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
