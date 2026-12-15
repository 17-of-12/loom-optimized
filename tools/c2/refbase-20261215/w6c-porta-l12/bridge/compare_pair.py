#!/usr/bin/env python3
"""Compare the W6-C L1.2 fixture arms and write records/compare.json (+ mutation-control.json).

For every fixture the lane runs, this checks the three things that make a differential
"pass" meaningful, using the layout recorded in bridge/fixtures.json rather than trusting the
run log:

  mode 0 (prefill):  out.raw is [cap, 3072] f32 (one row per query head); partial.raw must be
                     untouched (all 0xAA).
  mode 1 (decode):   partial.raw is [span_cap, 24, max_splits, 136] f32 — per (query head,
                     split) a [m, l, 128 dims, 6 pad] record (attn_tile.loom %c136); out.raw
                     must be untouched. The 3 query heads of each KV head share one reader
                     (attn_tile.loom @inkling_attn_row %decode_head0 = kvh*3 + r), so a decode
                     launch with span_cap=1 writes only heads 0..2 of the span's KV head and
                     every other head's slot must stay at the 0xAA init. Checking *which* slots
                     got written is what separates a real pass from "both buffers were garbage
                     in the same way".

Then the mutation control: rerun the patched arm with one fp8 code changed and record exactly
which output slots moved, versus the heads that byte can reach (GQA 3:1).
"""
import glob
import hashlib
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                  # w6c-porta-l12/
REFBASE = os.path.dirname(ROOT)
W5C = os.path.join(REFBASE, "w5c-porta-l1b")
QHEADS = 24
DIM = 128
SHARE = 3
PARTIAL_REC = 136                                             # %c136: [m, l, 128 dims, 6 pad]
INIT = 0xAA


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def f32(path):
    return np.fromfile(path, dtype="<f4")


def slot_state(raw_bytes, off, nbytes):
    """'init' when every byte is the 0xAA spec init, else 'written'."""
    chunk = raw_bytes[off:off + nbytes]
    return "init" if chunk == bytes([INIT]) * nbytes else "written"


def analyse_decode(cfg, raw_bytes):
    """Per (query head, split) classification of a mode-1 partial buffer."""
    span_cap, max_splits = cfg["span_cap"], cfg["max_splits"]
    out = {}
    for s in range(span_cap):
        for h in range(QHEADS):
            for z in range(max_splits):
                off = ((s * QHEADS + h) * max_splits + z) * PARTIAL_REC * 4
                st = slot_state(raw_bytes, off, PARTIAL_REC * 4)
                if st == "written":
                    m, l = np.frombuffer(raw_bytes[off:off + 8], dtype="<f4")
                    finite = bool(np.isfinite(
                        np.frombuffer(raw_bytes[off:off + PARTIAL_REC * 4], dtype="<f4"))
                        .all())
                    out[f"span{s}/head{h}/split{z}"] = {"state": "written",
                                                         "m": float(m), "l_sum": float(l),
                                                         "all_finite": finite}
                else:
                    out[f"span{s}/head{h}/split{z}"] = {"state": "init"}
    return out


def written_heads(slots):
    """Sorted query-head indices with at least one written slot, from an analyse_decode map."""
    return sorted({int(re.search(r"head(\d+)", k).group(1))
                   for k, v in slots.items() if v["state"] == "written"})


def _slot(raw_bytes, key, cfg):
    """Raw bytes of one partial slot named 'spanS/headH/splitZ'."""
    s, h, z = (int(x) for x in re.match(r"span(\d+)/head(\d+)/split(\d+)", key).groups())
    off = ((s * QHEADS + h) * cfg["max_splits"] + z) * PARTIAL_REC * 4
    return raw_bytes[off:off + PARTIAL_REC * 4]


def compare_numeric(a_path, b_path):
    """Bit-exactness plus, when it fails, the size and location of the difference."""
    a, b = f32(a_path), f32(b_path)
    res = {"elements": int(a.size), "bit_identical": bool(np.array_equal(a, b))}
    if not res["bit_identical"]:
        d = np.abs(a - b)
        idx = int(np.argmax(d))
        res.update({
            "n_differing": int((a != b).sum()),
            "max_abs_diff": float(d.max()),
            "max_abs_diff_index": idx,
            "rel_l2": float(np.linalg.norm(a - b) / max(np.linalg.norm(b), 1e-30)),
            "both_finite": bool(np.isfinite(a).all() and np.isfinite(b).all()),
            "nan_in_a": int(np.isnan(a).sum()), "nan_in_b": int(np.isnan(b).sum()),
        })
    return res


def compare_cfg(name, cfg, dirs):
    """One fixture: patched vs pristine, plus the patched-arm mutation control."""
    out = {"desc": cfg["desc"], "mode": cfg["mode"], "grid": cfg["grid"],
           "cap": cfg["cap"], "span_cap": cfg["span_cap"], "max_splits": cfg["max_splits"],
           "kv_origin": cfg["kv_origin"], "arms": {}}
    fp8_dir = os.path.join(HERE, dirs[name]["fp8"])
    f16_dir = os.path.join(HERE, dirs[name]["f16"])
    for role, d in (("fp8", fp8_dir), ("f16", f16_dir)):
        out["arms"][role] = {"dir": os.path.relpath(d, ROOT),
                             "out_sha256": sha(os.path.join(d, "out.raw")),
                             "partial_sha256": sha(os.path.join(d, "partial.raw")),
                             "out_bytes": os.path.getsize(os.path.join(d, "out.raw")),
                             "partial_bytes": os.path.getsize(os.path.join(d, "partial.raw"))}
    # 1. the buffer the launch must NOT write
    if cfg["mode"] == 1:
        for role in ("fp8", "f16"):
            p = os.path.join(HERE, dirs[name][role], "out.raw")
            out["arms"][role]["out_is_init"] = \
                open(p, "rb").read() == bytes([INIT]) * os.path.getsize(p)
        # 2. per-slot write map (the GQA unicast / split-slot check)
        for role in ("fp8", "f16"):
            raw = open(os.path.join(HERE, dirs[name][role], "partial.raw"), "rb").read()
            slots = analyse_decode(cfg, raw)
            out["arms"][role]["slots"] = slots
            out["arms"][role]["written_heads"] = written_heads(slots)
        out["write_maps_match"] = (out["arms"]["fp8"]["slots"] == out["arms"]["f16"]["slots"]
                                   or out["arms"]["fp8"]["written_heads"]
                                   == out["arms"]["f16"]["written_heads"])
        # 3. numeric differential over the whole partial buffer
        out["partial_diff"] = compare_numeric(os.path.join(HERE, dirs[name]["fp8"],
                                                           "partial.raw"),
                                              os.path.join(HERE, dirs[name]["f16"],
                                                           "partial.raw"))
    else:
        for role in ("fp8", "f16"):
            p = os.path.join(HERE, dirs[name][role], "partial.raw")
            out["arms"][role]["partial_is_init"] = \
                open(p, "rb").read() == bytes([INIT]) * os.path.getsize(p)
        out["out_diff"] = compare_numeric(os.path.join(HERE, dirs[name]["fp8"], "out.raw"),
                                          os.path.join(HERE, dirs[name]["f16"], "out.raw"))
        # per-head rows that differ (GQA 3:1 tells us which heads a cache byte can reach)
        a = f32(os.path.join(HERE, dirs[name]["fp8"], "out.raw")).reshape(cfg["cap"], QHEADS,
                                                                          DIM)
        b = f32(os.path.join(HERE, dirs[name]["f16"], "out.raw")).reshape(cfg["cap"], QHEADS,
                                                                          DIM)
        heads = [int(h) for h in range(QHEADS) if not np.array_equal(a[:, h, :], b[:, h, :])]
        rows = [int(r) for r in range(cfg["cap"])
                if not np.array_equal(a[r, :, :], b[r, :, :])]
        out["differing_heads"] = heads
        out["differing_rows"] = rows
    # 4. mutation control (patched arm, one fp8 code changed)
    if "fp8-mut" in dirs[name]:
        mut, base = (os.path.join(HERE, dirs[name]["fp8-mut"]),
                     os.path.join(HERE, dirs[name]["fp8"]))
        ctl = cfg["control"]
        rec = {"dir": os.path.relpath(mut, ROOT), "expect": ctl, "why": ctl["why"]}
        if cfg["mode"] == 1:
            raw_m = open(os.path.join(mut, "partial.raw"), "rb").read()
            raw_b = open(os.path.join(base, "partial.raw"), "rb").read()
            changed = sorted(k for k in analyse_decode(cfg, raw_b)
                             if _slot(raw_b, k, cfg) != _slot(raw_m, k, cfg))
            rec["changed_slots"] = changed
            rec["matches_expectation"] = sorted(ctl["expect_slots"]) == changed
        else:
            rec.update(compare_numeric(os.path.join(mut, "out.raw"),
                                       os.path.join(base, "out.raw")))
            a = f32(os.path.join(mut, "out.raw")).reshape(cfg["cap"], QHEADS, DIM)
            b = f32(os.path.join(base, "out.raw")).reshape(cfg["cap"], QHEADS, DIM)
            rec["changed_heads"] = sorted(
                int(h) for h in range(QHEADS) if not np.array_equal(a[:, h, :], b[:, h, :]))
            rec["changed_rows"] = sorted(
                int(r) for r in range(cfg["cap"]) if not np.array_equal(a[r, :, :], b[r, :, :]))
            rec["matches_expectation"] = (rec["changed_heads"] == sorted(ctl["expect_heads"])
                                          and rec["changed_rows"] == sorted(ctl["expect_rows"]))
        rec["mutated_out_sha256"] = sha(os.path.join(mut, "out.raw"))
        rec["base_out_sha256"] = sha(os.path.join(base, "out.raw"))
        rec["mutated_partial_sha256"] = sha(os.path.join(mut, "partial.raw"))
        rec["base_partial_sha256"] = sha(os.path.join(base, "partial.raw"))
        rec["mutated_state_sha256"] = sha(os.path.join(mut, "state.raw"))
        rec["base_state_sha256"] = sha(os.path.join(base, "state.raw"))
        rec["differs"] = (rec["mutated_out_sha256"] != rec["base_out_sha256"]
                          or rec["mutated_partial_sha256"] != rec["base_partial_sha256"])
        out["mutation_control"] = rec
    # 5. fixtures that are supposed to reproduce an earlier lane's numbers
    if name == "p2":
        w5c_out = os.path.join(W5C, "bridge/r-fp8-global/out.raw")
        mine = f32(os.path.join(HERE, dirs[name]["fp8"], "out.raw"))[:8 * QHEADS * DIM]
        theirs = f32(w5c_out)[:8 * QHEADS * DIM]
        out["w5c_prefill_tie"] = {
            "note": "p2's first 8 query rows ride on w5c's own q/r/sink/gate rows and cache "
                    "rows 0..7, so causality says out rows 0..7 must equal w5c r-fp8-global's; "
                    "that separates 'the 2-tile launch kept tile 0 correct' from 'it wrote 24 "
                    "rows that happen to look plausible'.",
            "w5c_out_sha256": sha(w5c_out),
            "rows0_7_sha256": hashlib.sha256(mine.tobytes()).hexdigest(),
            "w5c_rows0_7_sha256": hashlib.sha256(theirs.tobytes()).hexdigest(),
            "match": bool(np.array_equal(mine, theirs)),
            "max_abs_diff": float(np.abs(mine - theirs).max()),
        }
    return out


def main():
    fx = json.load(open(os.path.join(HERE, "fixtures.json")))
    dirs = {}
    for name, meta in fx["dirs"].items():
        dirs.setdefault(meta["config"], {})[meta["arm"]] = name
    res = {k: compare_cfg(k, fx["configs"][k], dirs) for k in sorted(fx["configs"])}
    os.makedirs(os.path.join(ROOT, "records"), exist_ok=True)
    with open(os.path.join(ROOT, "records/compare.json"), "w") as fh:
        json.dump({"generated_by": "compare_pair.py", "fixtures": "bridge/fixtures.json",
                   "configs": res}, fh, indent=1)
        fh.write("\n")
    mut = {k: v["mutation_control"] for k, v in res.items() if "mutation_control" in v}
    with open(os.path.join(ROOT, "records/mutation-control.json"), "w") as fh:
        json.dump({"generated_by": "compare_pair.py", "controls": mut}, fh, indent=1)
        fh.write("\n")
    for k, v in res.items():
        if v["mode"] == 1:
            print(f"{k}: mode1 grid={v['grid']} bit_identical="
                  f"{v['partial_diff']['bit_identical']} "
                  f"n_differing={v['partial_diff'].get('n_differing', 0)} "
                  f"written_fp8={len(v['arms']['fp8']['written_heads'])} "
                  f"written_f16={len(v['arms']['f16']['written_heads'])} "
                  f"maps_match={v['write_maps_match']} "
                  f"out_init={v['arms']['fp8']['out_is_init']}/"
                  f"{v['arms']['f16']['out_is_init']}"
                  + (f" mut_ok={v['mutation_control']['matches_expectation']}"
                     f"({len(v['mutation_control']['changed_slots'])} slots)"
                     if "mutation_control" in v else ""))
        else:
            d = v["out_diff"]
            extra = (f" w5c_tie={v['w5c_prefill_tie']['match']}"
                     if "w5c_prefill_tie" in v else "")
            print(f"{k}: mode0 grid={v['grid']} bit_identical={d['bit_identical']} "
                  f"n_differing={d.get('n_differing')} "
                  f"max_abs={d.get('max_abs_diff', float('nan')):.3e} "
                  f"rel_l2={d.get('rel_l2', float('nan')):.3e} partial_init="
                  f"{v['arms']['fp8']['partial_is_init']}/{v['arms']['f16']['partial_is_init']}"
                  f" differing_heads={len(v['differing_heads'])}{extra}"
                  + (f" mut_ok={v['mutation_control']['matches_expectation']}"
                     if "mutation_control" in v else ""))


if __name__ == "__main__":
    main()
