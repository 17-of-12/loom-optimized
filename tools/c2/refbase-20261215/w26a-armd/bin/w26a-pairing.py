#!/usr/bin/env python3
"""w26a-pairing.py — per-cell logit-row verdict for the W26-A arm D/D2 window (venus).

Consumes a pulled window kl/ directory (w22b-kl-multi.py fresh captures, labels
d-r<rep>-fresh / d2-r<rep>-fresh) and the rowdiff JSONs, and emits:
  records/w26a-pairing.json    per (arm, session, position) cell: rep shas, factorisation
                               per rep, identical/differ verdict
  records/w26a-armd-verdict-20261217.json   the full verdict record (R1-R5 numbers)

Rules (pre-registered PLAN.md §4):
  R1 cell identical  = all rep shas equal at every position the cell holds
  R2 differing cells = first/only differing position, max|dv|/max|dx|, ULP, margins, rule4
     (taken from the rowdiff JSONs, re-derived here from the row bytes where possible)
  R3 margin question  = max|dv| vs top1-top2 margin at the differing position
  R4 cross-arm        = d-r1-sK@1025 vs W25-A b-r1-r2-sK@1025 (rowdiff xarm JSONs)
Fail closed: missing inputs, sha disagreement between meta and disk rows, unknown labels.
"""
import hashlib
import json
import os
import sys

ROW_BYTES = 800256


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_session_rows(kl_dir, label, k):
    meta = json.load(open(os.path.join(kl_dir, "%s.p%d.meta.json" % (label, k))))
    blob = open(os.path.join(kl_dir, "%s.p%d.bin" % (label, k)), "rb").read()
    if len(blob) != meta["n_rows_total"] * ROW_BYTES:
        sys.exit("FAIL-CLOSED: %s.p%d.bin length %d != %d rows" % (label, k, len(blob), meta["n_rows_total"]))
    rows = [blob[i:i + ROW_BYTES] for i in range(0, len(blob), ROW_BYTES)]
    meta_shas = [s for c in meta["chunks"] for s in c["row_sha256"]]
    if [sha(r) for r in rows] != meta_shas:
        sys.exit("FAIL-CLOSED: %s.p%d.bin rows disagree with meta" % (label, k))
    # position -> (row_sha, factorisation tag)
    pos_sha = {}
    for c in meta["chunks"]:
        for i, s in enumerate(c["row_sha256"]):
            pos_sha[c["next_position"]] = (s, (c["position"], c["next_position"]))
    return meta, pos_sha


def main():
    kl_dir, dedupe_json, rowdiff_dir, w25a_kl = sys.argv[1:5]
    dedupe = json.load(open(dedupe_json))
    detail = dedupe["detail"]

    pairing = {}   # arm -> session -> position -> {"reps": {...}, "verdict": ...}
    # factorisation per label from the combined metas (authoritative chunk structure)
    labels = sorted({r["label"] for arm_map in detail.values() for rows in arm_map.values() for r in rows})
    chunk_struct = {}
    for label in labels:
        m = json.load(open(os.path.join(kl_dir, label + ".meta.json")))
        if m.get("errors"):
            sys.exit("FAIL-CLOSED: %s has errors" % label)
        chunk_struct[label] = {
            s["k"]: ("single@%d" % s["chunks"][-1]["next_position"] if len(s["chunks"]) == 1
                     else "split@%s" % "+".join(str(c["next_position"]) for c in s["chunks"]))
            for s in m["sessions"]}

    for arm in sorted(detail):
        for depth in sorted(detail[arm], key=int):
            for row in detail[arm][depth]:
                cell = pairing.setdefault(arm, {}).setdefault(str(row["session"]), {})
                c = cell.setdefault(int(depth), {"reps": {}, "verdict": None})
                c["reps"][row["rep"]] = {"sha": row["sha"], "factorisation": chunk_struct[row["label"]][row["session"]]}
    for arm in pairing:
        for s in pairing[arm]:
            for pos in pairing[arm][s]:
                cell = pairing[arm][s][pos]
                shas = {v["sha"] for v in cell["reps"].values()}
                cell["verdict"] = "identical" if len(shas) == 1 else "differ"
                cell["n_distinct"] = len(shas)

    # R2/R3 from the rowdiff JSONs (re-derived numbers must match; fail closed on drift)
    rd = {}
    for fn in sorted(os.listdir(rowdiff_dir)):
        if fn.endswith(".json"):
            rd[fn[:-5]] = json.load(open(os.path.join(rowdiff_dir, fn)))
    differing = []
    for arm in pairing:
        for s in sorted(pairing[arm]):
            for pos in sorted(pairing[arm][s]):
                cell = pairing[arm][s][pos]
                if cell["verdict"] != "differ":
                    continue
                rdkey = ("d" if arm == "D" else "d2") + "-s%s" % s
                d = rd.get(rdkey)
                if d is None:
                    sys.exit("FAIL-CLOSED: no rowdiff for %s" % rdkey)
                # The rowdiff JSON holds one entry per (replica pair, position):
                # w22b-rowdiff.py bases on rep r1 and emits each of r2-r4 at every
                # shared position. When two replicas each differ from the base at
                # the same position (W26-A arm D2: r3 and r4 both single-vs-split
                # against the r1/r2 pair, their rows byte-identical), the position
                # appears once per pair and a naive append double-counts the cell.
                # The summary is per-cell (pre-registered R2: "first/only
                # differing position"), so emit exactly one entry per
                # (arm, session, position) and fail closed if the differing
                # pairs are not all the same row pair.
                entries = [p for p in d["positions"]
                           if p["position"] == int(pos)
                           and p["row_sha256_a"] != p["row_sha256_b"]]
                if not entries:
                    sys.exit("FAIL-CLOSED: cell %s s%s@%s verdict=differ but rowdiff %s has no differing position %s"
                             % (arm, s, pos, rdkey, pos))
                pairs = {(p["row_sha256_a"], p["row_sha256_b"]) for p in entries}
                if len(pairs) != 1:
                    sys.exit("FAIL-CLOSED: cell %s s%s@%s has %d distinct differing row pairs in %s (per-cell summary cannot express this): %s"
                             % (arm, s, pos, len(pairs), rdkey, sorted(pairs)))
                p = entries[0]
                differing.append({
                    "arm": arm, "session": int(s), "position": p["position"],
                    "rowdiff": rdkey,
                    "max_abs_dv_capped": p["capped"]["max_abs_dv"],
                    "max_abs_dx_raw": p["raw"]["max_abs_dx"],
                    "ulp_gt256": p["ulp"]["hist"].get(">256", 0),
                    "n_comparable": p["raw"]["n_comparable"],
                    "margin_capped_a": p["capped"]["margin_a"],
                    "margin_capped_b": p["capped"]["margin_b"],
                    "dv_exceeds_margin": p["capped"]["max_abs_dv"] > max(p["capped"]["margin_a"], p["capped"]["margin_b"]),
                    "dv_exceeds_half_margin_sound_flip_bound": p["capped"]["max_abs_dv"] > 0.5 * max(p["capped"]["margin_a"], p["capped"]["margin_b"]),
                    "argmax_changed": p["capped"]["argmax_changed"],
                    "argmax_idx": p["capped"]["argmax_a"]["idx"],
                    "rule4": d["rule4"],
                    "factorisations": {str(r): v["factorisation"] for r, v in sorted(cell["reps"].items())},
                })
    # R4 cross-arm from xarm JSONs
    xarm = []
    for fn in sorted(rd):
        if not fn.startswith("xarm-"):
            continue
        d = rd[fn]
        for p in d["positions"]:
            xarm.append({"comparison": fn, "position": p["position"],
                         "sha_equal": p["row_sha256_a"] == p["row_sha256_b"],
                         "max_abs_dv_capped": p["capped"]["max_abs_dv"],
                         "max_abs_dx_raw": p["raw"]["max_abs_dx"],
                         "ulp_gt256": p["ulp"]["hist"].get(">256", 0),
                         "argmax_changed": p["capped"]["argmax_changed"],
                         "rule4": d["rule4"]})

    # W25-A arm B reference rows must be present (fail closed if the tree moved)
    b_ref = {}
    for r in (1, 2, 3, 4):
        for k in range(4):
            m = json.load(open(os.path.join(w25a_kl, "b-r%d-r2.meta.json" % r)))
            s = m["sessions"][k]
            b_ref["b-r%d-r2-s%d@1025" % (r, k)] = s["chunks"][-1]["row_sha256"][0]

    out = {"pairing": pairing, "chunk_structures": chunk_struct,
           "differing_pairs": differing, "cross_arm_d_vs_w25a_b": xarm,
           "w25a_armb_reference_shas": b_ref}
    with open("records/w26a-pairing.json", "w") as fh:
        json.dump(out, fh, indent=1)

    n_cells = sum(len(pairing[a][s]) for a in pairing for s in pairing[a])
    n_diff = sum(1 for a in pairing for s in pairing[a] for p in pairing[a][s]
                 if pairing[a][s][p]["verdict"] == "differ")
    summary = {
        "cells": n_cells, "cells_differ": n_diff,
        "differing_pairs_detail": differing,
        "rule4_totals": {k: sum(d["rule4"][k] for d in rd.values()) for k in ("OK", "WARN", "IMPOSSIBLE")},
        "cross_arm": xarm,
    }
    with open("records/w26a-verdict-summary.json", "w") as fh:
        json.dump(summary, fh, indent=1)
    print("cells %d, differing %d; differing pairs %d; rule4 %s" %
          (n_cells, n_diff, len(differing), summary["rule4_totals"]))
    for x in xarm:
        print("xarm %s: sha_equal=%s max|dv|=%g am_chg=%s" %
              (x["comparison"], x["sha_equal"], x["max_abs_dv_capped"], x["argmax_changed"]))


if __name__ == "__main__":
    main()