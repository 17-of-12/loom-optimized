#!/usr/bin/env python3
"""h2_bytes.py — byte-level follow-up to h2_diff.py: WHAT changed in the loop tensors.

h2_diff.py hashes whole tensors and stops at "588/588 common identical, 48/144 renamed pairs
identical". This answers the two questions that verdict leaves open, by reading only the ~114 MB of
loop-tensor bytes involved (not the 35 GB again):

  A. re-read the 144 renamed pairs directly (seek+read) and confirm the hash verdict byte by byte;
  B. for the 96 pairs that differ, decide HOW they differ:
       - same bf16 value upcast to f32?         (high 16 bits of the f32 words, and whether the low
                                                 16 bits are zero in both files => both are bf16 data)
       - same numbers, rows reordered?          (sha256 of every row, both sides, as multisets)
       - same numbers scaled?                   (per-row mean/std of both sides)
  C. the tensors that were not renamed but replaced:
       old  loop_res_query.weight [2304,24] + loop_kv_res_query.weight [2304,24]   (2 x 24 columns)
       new  blk.6..17.loop_msg_query.weight [2304,4] x 12                            (12 x 4 columns)
     Both sides hold 48 f32 columns of 9,216 B and the byte totals are equal (442,368 B).
     Hash every column on both sides and report which new columns are (if any) old columns.

usage (on casper): h2_bytes.py <old.gguf> <new.gguf> <out_dir>     # out_dir holds h2_diff's output
Read-only on both ggufs; writes <out_dir>/bytes_check.json and prints a summary.
"""
import collections
import hashlib
import json
import os
import sys

import numpy as np


class Reader:
    """Cached single handle; ranges are read with seek+read (the file is never scanned)."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")

    def read(self, offset, nbytes):
        self.f.seek(offset)
        b = self.f.read(nbytes)
        if len(b) != nbytes:
            raise SystemExit("%s: short read at %d (%d/%d bytes)" % (self.path, offset, len(b), nbytes))
        return b



def col_hashes(buf, elems_per_col=2304):
    """sha256 of every 2304-element f32 column (9,216 B) of a ggml [2304,N] tensor blob."""
    a = np.frombuffer(buf, dtype="<f4")
    if a.size % elems_per_col:
        return None
    n = a.size // elems_per_col
    return [hashlib.sha256(a[i * elems_per_col:(i + 1) * elems_per_col].tobytes()).hexdigest()
            for i in range(n)]


def f32_profile(buf):
    """Facts about an f32 blob: pure bf16 upcast? distinct values? row stats."""
    a = np.frombuffer(buf, dtype="<f4")
    u = a.view("<u4")
    return {
        "n_elements": int(a.size),
        "low16_all_zero": bool((u & 0xFFFF == 0).all()),          # true => the f32 came from bf16
        "n_distinct_f32": int(np.unique(u).size),
        "n_distinct_bf16_top16": int(np.unique(u >> 16).size),
        "min": float(a.min()), "max": float(a.max()),
        "mean": float(a.mean()), "std": float(a.std()),
    }


def main():
    old_path, new_path, outdir = sys.argv[1], sys.argv[2], sys.argv[3]
    diff = json.load(open(os.path.join(outdir, "diff.json")))
    spans = json.load(open(os.path.join(outdir, "spans.json")))
    old_abs = {t["name"]: (t["abs_start"], t["span"], t["dtype_name"]) for t in spans["old"]["tensors"]}
    new_abs = {t["name"]: (t["abs_start"], t["span"], t["dtype_name"]) for t in spans["new"]["tensors"]}
    RO, RN = Reader(old_path), Reader(new_path)

    out = {"note": "byte-level follow-up on the loop tensors only", "pairs": [], "replaced": {}}

    # ---------------- A + B: the 144 renamed pairs (byte_identity.pairs carries the hash verdict)
    pairs = diff["byte_identity"]["renamed"]["pairs"]
    n_read_match = n_read_differ = 0
    disagree = []
    for p in pairs:
        o_off, o_span, o_dt = old_abs[p["old"]]
        n_off, n_span, n_dt = new_abs[p["new"]]
        ob = RO.read(o_off, o_span)
        nb = RN.read(n_off, n_span)
        equal = ob == nb
        if equal:
            n_read_match += 1
        else:
            n_read_differ += 1
        if equal != p["identical"]:
            disagree.append({"old": p["old"], "new": p["new"], "read_equal": equal,
                             "hash_reported_identical": p["identical"]})
        rec = {"old": p["old"], "new": p["new"], "block": p["block"], "dims": p["dims"],
               "dtype": o_dt, "span": o_span, "bytes_equal": equal,
               "hash_agrees": equal == p["identical"]}
        if equal:
            rec["sha256_both"] = hashlib.sha256(ob).hexdigest()
        if o_dt == "f32" and o_span == n_span:
            oa = np.frombuffer(ob, dtype="<f4")
            na = np.frombuffer(nb, dtype="<f4")
            rec["f32_diff"] = {
                "n_elements": int(oa.size),
                "n_equal_elements": int((oa.view("<u4") == na.view("<u4")).sum()),
                "n_equal_top16": int((oa.view("<u4") >> 16 == na.view("<u4") >> 16).sum()),
                "old_is_bf16_upcast": bool((oa.view("<u4") & 0xFFFF == 0).all()),
                "new_is_bf16_upcast": bool((na.view("<u4") & 0xFFFF == 0).all()),
                "max_abs_diff": float(np.abs(oa - na).max()),
                "old_profile": f32_profile(ob),
                "new_profile": f32_profile(nb),
            }
            # rows of a [n0,n1] ggml tensor are contiguous n0-element blocks
            n0 = p["dims"][0]
            if p["dims"][1] > 1:
                rows_o = col_hashes(ob, n0)
                rows_n = col_hashes(nb, n0)
                inter = set(rows_o) & set(rows_n)
                rec["row_overlap"] = {"rows": len(rows_o), "common_rows": len(inter)}
        out["pairs"].append(rec)

    out["pairs_summary"] = {
        "pairs_checked": len(pairs),
        "read_equal": n_read_match,
        "read_differ": n_read_differ,
        "disagreeing_with_hash_pass": disagree,
        "identical_groups": {k: v for k, v in diff["byte_identity"]["renamed"]["identical_by_group"].items()},
        "identical_by_block": diff["byte_identity"]["renamed"]["identical_by_block"],
        "differing_groups": {k: v for k, v in sorted(
            collections.Counter(p["old"].split(".")[-2] for p in pairs if not p["identical"]).items())},
    }

    # ---------------- C: the two old res-query matrices vs the 12 new per-block message queries
    old_named = [("loop_kv_res_query.weight", "kv"), ("loop_res_query.weight", "res")]
    old_cols, new_cols = {}, {}
    for name, tag in old_named:
        off, span, dt = old_abs[name]
        old_cols[tag] = col_hashes(RO.read(off, span))
    for name in sorted(n for n in new_abs if "loop_msg_query" in n):
        off, span, dt = new_abs[name]
        new_cols[name] = col_hashes(RN.read(off, span))

    all_old = [(tag, i, h) for tag, hs in old_cols.items() for i, h in enumerate(hs)]
    all_new = [(n, i, h) for n, hs in new_cols.items() for i, h in enumerate(hs)]
    by_hash_old = {}
    for tag, i, h in all_old:
        by_hash_old.setdefault(h, []).append("%s[%d]" % (tag, i))
    matches = []
    unmatched = []
    for n, i, h in all_new:
        if h in by_hash_old:
            matches.append({"new": "%s[%d]" % (n, i), "old": sorted(by_hash_old[h])})
        else:
            unmatched.append("%s[%d]" % (n, i))
    # Does new blk.N.loop_msg_query = [res[2(N-6)], kv[2(N-6)], kv[2(N-6)+1], res[2(N-6)+1]]?
    # That is what the first blocks showed, so the rule is checked against every one of the 12.
    formula = []
    for n in sorted(new_cols):
        blk = int(n.split(".")[1])
        want = ["res[%d]" % (2 * (blk - 6)), "kv[%d]" % (2 * (blk - 6)),
                "kv[%d]" % (2 * (blk - 6) + 1), "res[%d]" % (2 * (blk - 6) + 1)]
        got = [[x for x in by_hash_old.get(h, [])] for h in new_cols[n]]
        formula.append({"new": n, "expected_old_columns": want,
                        "actual_old_columns": [sorted(g) for g in got],
                        "matches_formula": all(len(g) == 1 and g == [w] for g, w in zip(got, want))})
    out["replaced"] = {
        "old_tensor_bytes": {n: old_abs[n][1] for n, _ in old_named},
        "new_tensor_bytes": {n: new_abs[n][1] for n in sorted(new_abs) if "loop_msg_query" in n},
        "old_columns": len(all_old), "new_columns": len(all_new),
        "old_distinct_column_hashes": len(by_hash_old),
        "new_columns_found_among_old": len(matches),
        "matched_examples": matches[:12],
        "unmatched_examples": unmatched[:12],
        "column_map_formula": "new blk.N.loop_msg_query = [res[2(N-6)], kv[2(N-6)], "
                              "kv[2(N-6)+1], res[2(N-6)+1]]",
        "column_map_formula_holds_for": "%d of %d new tensors" % (
            sum(1 for f in formula if f["matches_formula"]), len(formula)),
        "column_map": formula,
    }
    json.dump(out, open(os.path.join(outdir, "bytes_check.json"), "w"), indent=1)

    print("== A/B renamed pairs (%d)" % out["pairs_summary"]["pairs_checked"])
    print("  read-equal=%d read-differ=%d  hash/pass disagreement=%d"
          % (out["pairs_summary"]["read_equal"], out["pairs_summary"]["read_differ"],
             len(disagree)))
    print("  f32 pairs whose stored values are bf16-exact (low 16 mantissa bits zero): "
          "%d of %d f32 pairs"
          % (sum(1 for r in out["pairs"]
                 if r.get("f32_diff", {}).get("old_is_bf16_upcast")
                 and r.get("f32_diff", {}).get("new_is_bf16_upcast")),
             sum(1 for r in out["pairs"] if r.get("f32_diff"))))
    print("  identical group(s): %s" % out["pairs_summary"]["identical_groups"])
    print("  differing group(s): %s" % out["pairs_summary"]["differing_groups"])
    for r in [x for x in out["pairs"] if not x["bytes_equal"]][:3]:
        print("  eg %s -> %s" % (r["old"], r["new"]))
        for k, v in sorted(r.get("f32_diff", {}).items()):
            print("      %-22s %s" % (k, v))
    print("== C replaced res-queries -> per-block message queries")
    for k, v in out["replaced"].items():
        if k not in ("matched_examples", "unmatched_examples", "column_map"):
            print("  %-32s %s" % (k, v))
    print("  matched examples: %s" % json.dumps(out["replaced"]["matched_examples"][:6]))
    print("  -> %s/bytes_check.json" % outdir)


if __name__ == "__main__":
    main()
