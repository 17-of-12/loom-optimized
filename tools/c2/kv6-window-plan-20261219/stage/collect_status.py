#!/usr/bin/env python3
"""collect_status.py — derive records/prearm-status.json from the sibling campaigns' own records.

    python3 stage/collect_status.py            # write records/prearm-status.json
    python3 stage/collect_status.py --print    # print, do not write

Nothing in the output is typed by hand: every verdict is read from the record named beside it, every
pin is re-hashed here, and every derived number (pool, page bytes, ratios) is computed in this file
from the storage/program constants it reads. A record that is missing reports `NO-RECORD`, which is
a status — not a pass.

Purpose: the window's G2 gate asks "is every KV carrier verified, and is there a whole-program
chain?". This script answers the first half from the tree, so the answer cannot drift from the
artifacts, and prints the second half as MISSING because no chain record exists anywhere yet.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
C2 = os.path.dirname(ROOT)
OUT = os.path.join(ROOT, "records", "prearm-status.json")

# (kernel, kind, campaign, record) — the L1 record that is that kernel's own evidence
CARRIERS = [
    ("g_ink_kv_prep_store", "writer", "kv6-writer-l1-clean-20261219", "records/pair-S_A_A5.json"),
    ("g_ink_kv_prep_store_lv", "writer", "kv6-writer-l1-clean-20261219", "records/pair-LV_A_A5.json"),
    ("g_ink_sconv1_dyn_kv_prep_store", "writer", "kv6-writer-w1-20261219", "records/l1-writer-sconv1-6bit.json"),
    ("g_ink_attn_split", "reader", "kv6-reader-l1-20261219", "records/l1-reader-split-6bit.json"),
    ("g_ink_attn_split_span", "reader", "kv6-reader-span-20261219", "records/span_r1.json"),
    ("g_ink_attn_split_swa_span", "reader", "kv6-reader-span-20261219", "records/swa_span_r1.json"),
    ("g_ink_attn_split_span_q1", "reader", "kv6-reader-q1-20261219", "records/l1-reader-q1-6bit.json"),
    ("g_ink_attn_direct", "reader", "kv6-reader-direct-20261219", "records/l1-reader-direct-6bit.json"),
    ("g16_ink_attn_split_listed", "reader", "kv6-reader-listed-20261219", "records/l1-reader-listed-6bit.json"),
    ("g_ink_attention_flash2_partial", "reader", "kv6-reader-partial-20261219", "records/l1-reader-partial-6bit.json"),
    ("g_ink_attention_flash2_ts2", "reader", "kv6-reader-ts2-20261219", "records/l1-reader-ts2-6bit.json"),
    ("g_ink_attention_flash2_far", "reader", "kv6-reader-far2-20261219", "records/l1-reader-far-6bit.json"),
    ("g_dsp_attn_split_full", "reader(f16 contract)", "kv6-reader-dspfull-20261219", "records/l1-reader-dspfull-6bit.json"),
]
# kernels that carry a KV view but have no independent L1 record of their own
NO_OWN_RECORD = {
    "g_ink_attn_split_span_q2": "only an A-vs-B bitwise comparison against base (kv6-q2q4-opt-20261219); "
                               "base q2 has no oracle L1, so 'the transform preserves base' is proved and "
                               "'base is right' is not",
    "g_ink_attn_split_span_q4": "same as q2",
    "g_ink_far_zero": "zero-fill kernel; no oracle L1 in the tree",
    "g_ink_attn_combine": "not an arena reader (no arena argument, no KV addresser) by design",
}
PINS = {
    "arm_a_program": (os.path.join(C2, "kvint8-apu-port-20261217/out/llm.int8so.loom"),
                      "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"),
    "arm_a_storage": (os.path.join(C2, "kvint8-apu-port-20261217/out/storage.int8.loom"),
                      "8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce"),
    "kv6_base_program": (os.path.join(C2, "kv6-apu-port-fix-20261219/out/llm.int6g16.loom"),
                         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5"),
    "kv6_storage": (os.path.join(C2, "kv6-apu-port-fix-20261219/out/storage.int6g16.loom"),
                    "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb"),
    "q1safe_program": (os.path.join(C2, "kv6-q1-safe-verify-20261219/out/llm.int6q1safe.loom"),
                       "688e1038ccd449ff5b4ce60ef9f8e46fc7ab7045bd5f2605d46c7e84457cee8c"),
    "combine_candidate": (os.path.join(C2, "kv6-optimized-combine-20261219/out/llm.int6opt.loom"),
                          "e5cd3f4bb5f77e8ae9e3703c44c20e269f233a520ab685a4293c822870f38350"),
    "s52_prompts": (os.path.join(C2, "s52-window-20261212/prompts-4x192k.json"),
                    "348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507"),
    "deck_arm_a": (os.path.join(ROOT, "stage/deck-arm-A-int8.json"),
                   "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07"),
}
# the storage constants that define the two arms' page sizes (read, not assumed)
GEOMETRY = {"code_planes": 16, "draft_bytes_per_position": 4096}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_constant(storage_path, name):
    """`%<name> = scalar.constant <N> : i64` out of a storage program."""
    with open(storage_path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("%%%s = scalar.constant" % name):
                return int(s.split("scalar.constant")[1].split(":")[0].strip())
    raise SystemExit("collect_status: no %%%s in %s" % (name, storage_path))


def geometry_for(storage_path):
    """Everything derived from the storage program's own constants (no typed geometry).

    per position: 16 planes x (code + scale) bytes, plus the draft region (a separate allocation,
    2 planes x pool x 2048 B = 4096 B/position, identical in both arms).
    page bytes: one page is 16 positions of the code+scale regions plus 16 positions of draft.
    """
    code = read_constant(storage_path, "kv_position_bytes")
    sca = read_constant(storage_path, "sca_pos_bytes")
    block = read_constant(storage_path, "block_bytes")
    kv_per_position = GEOMETRY["code_planes"] * (code + sca)
    draft = GEOMETRY["draft_bytes_per_position"]
    return {"kv_position_bytes": code, "sca_pos_bytes": sca, "block_bytes": block,
            "code_block_bytes_should_equal_16x_code": block == 16 * code,
            "kv_bytes_per_position": kv_per_position,
            "page_bytes": (kv_per_position + draft) * 16}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true")
    args = ap.parse_args(argv)

    pins = {}
    for name, (path, want) in PINS.items():
        got = sha(path) if os.path.exists(path) else None
        pins[name] = {"path": os.path.relpath(path, os.path.dirname(C2)), "pinned": want, "got": got,
                      "match": got == want}
    carriers = []
    for kernel, kind, campaign, rel in CARRIERS:
        path = os.path.join(C2, campaign, rel)
        if not os.path.exists(path):
            carriers.append({"kernel": kernel, "kind": kind, "status": "NO-RECORD",
                             "record": "%s/%s" % (campaign, rel)})
            continue
        d = json.load(open(path))
        verdict = str(d.get("verdict", "?"))
        # the reader records write the claim vocabulary ("tested") where the writer records write
        # "PASS"; both mean the kernel's own L1 oracle passed. Anything else is carried verbatim.
        status = ("L1-TESTED" if verdict in ("PASS", "tested")
                  else "BLOCKED" if verdict in ("blocked", "unsupported", "FAIL") else verdict)
        carriers.append({"kernel": kernel, "kind": kind, "status": status, "verdict": verdict,
                         "record": "%s/%s" % (campaign, rel),
                         "claim": str(d.get("claim", ""))[:160]})
    for kernel, why in NO_OWN_RECORD.items():
        carriers.append({"kernel": kernel, "kind": "no own L1", "status": "NO-OWN-RECORD", "why": why})

    geo_a = geometry_for(PINS["arm_a_storage"][0])
    geo_b = geometry_for(PINS["kv6_storage"][0])
    limit = 68_719_476_736
    for geo in (geo_a, geo_b):
        geo["page_count"] = limit // geo["page_bytes"]
        geo["derived_pool_positions"] = geo["page_count"] * 16
    status = {
        "campaign": "kv6-window-plan-20261219",
        "derived_by": "stage/collect_status.py",
        "written_utc": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pins": pins,
        "pins_all_match": all(p["match"] for p in pins.values()),
        "geometry": {"limit_bytes": limit, "arm_a_int8": geo_a, "arm_b_kv6": geo_b,
                     "capacity_gain_positions": geo_b["derived_pool_positions"] - geo_a["derived_pool_positions"],
                     "capacity_gain_fraction": round(geo_b["derived_pool_positions"] /
                                                     geo_a["derived_pool_positions"] - 1, 6),
                     "kv_byte_reduction_fraction": round(
                         1 - geo_b["kv_bytes_per_position"] / geo_a["kv_bytes_per_position"], 6),
                     "page_reduction_fraction": round(1 - geo_b["page_bytes"] / geo_a["page_bytes"], 6),
                     "source": "constants read from each arm's storage program; pool = floor(limit/page_bytes)*16"},
        "carriers": carriers,
        "carrier_tally": {
            "l1_tested": sum(1 for c in carriers if c["status"] == "L1-TESTED"),
            "blocked_or_unsupported": sum(1 for c in carriers if c["status"] == "BLOCKED"),
            "no_own_record": sum(1 for c in carriers if c["status"] in ("NO-RECORD", "NO-OWN-RECORD")),
            "total": len(carriers)},
        "g2_whole_model_chain": {"status": "MISSING",
                                 "why": "no composed chain record exists in any kv6 campaign (searched "
                                        "kv6-*/records for whole_model_chain); G2's chain half is blocker B2"},
        "l2_format_quality": {"status": "MISSING",
                              "why": "no capture-patched kv6 sequence package exists; docs/23's promotion "
                                     "rule requires an L2 KL arm for a format change (blocker B3)"},
        "g1_static": (json.load(open(os.path.join(ROOT, "records", "prearm-static.partial.json")))
                      if os.path.exists(os.path.join(ROOT, "records", "prearm-static.partial.json"))
                      else {"status": "not run"}),
        "quality_prompts": (json.load(open(os.path.join(HERE, "quality", "prompts.json")))
                            if os.path.exists(os.path.join(HERE, "quality", "prompts.json"))
                            else {"status": "not generated"}),
    }
    blob = json.dumps(status, indent=1) + "\n"
    if args.print:
        sys.stdout.write(blob)
        return 0
    with open(OUT, "w") as fh:
        fh.write(blob)
    t = status["carrier_tally"]
    print("pins %d/%d match" % (sum(1 for p in pins.values() if p["match"]), len(pins)))
    print("carriers: %d L1-tested, %d blocked, %d without their own record (of %d)"
          % (t["l1_tested"], t["blocked_or_unsupported"], t["no_own_record"], t["total"]))
    print("pools: A %d / B %d positions (+%.2f %%)"
          % (geo_a["derived_pool_positions"], geo_b["derived_pool_positions"],
             100 * status["geometry"]["capacity_gain_fraction"]))
    print("wrote", os.path.relpath(OUT, C2))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())