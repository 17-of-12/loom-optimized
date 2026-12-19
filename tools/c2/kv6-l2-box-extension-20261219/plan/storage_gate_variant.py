#!/usr/bin/env python3
"""Build the pre-registered fallback storage instrument: slot-0 extension made unconditional.

Why this exists
---------------
`loom-optimized:docs/KL-CAPTURE-NOTES.md` §1 records a measured trap: `config.get
@llm.capture_logits` **inside `@llm_storage`** read false even when the serving card set it
true, the residual allocation was never extended, and the first append failed with
`invalid source capture range 0`.  The stock patcher's storage hunk still gates the
extension on that config read; its own docstring lists "make the slot-0 extension
unconditional" as the first way out.

This script produces that variant from the already-patched storage file by an **anchored,
exactly-once** transformation, so the fallback is buildable the moment a smoke shows the
gate failing — and so the arm that uses it is still byte-identical across arms (the same
text is written into every arm).

It does not decide which variant ships: `records/l2-plan.json` pre-registers the stock
(gated) instrument first and this variant as the only permitted fallback, with a named
trigger (the first append's error text).  Nothing here touches a card, a host or a deck.

Writes records/storage-gate-variant.json; exit 0 iff every arm produced its variant.
"""
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
ARMS = os.path.join(CAMPAIGN, "tmp", "arms")
OUT = os.path.join(CAMPAIGN, "records", "storage-gate-variant.json")

GATED_BLOCK = """  %capture_cfg = config.get @llm.capture_logits : i1
  scf.if %capture_cfg {
    %capture_row = scalar.constant 800256 : i64
    %capture_slots = scalar.minui %span_capacity, %bounded_rows : i64
    %capture_bytes = scalar.muli %capture_slots, %capture_row : i64
    %slot0_total = scalar.addi %feedback_bytes, %capture_bytes : i64
    func.call @allocation(%allocations, %c0, %slot0_total, %c0_i64) : (buffer, index, i64, i64)
  } else {
    func.call @allocation(%allocations, %c0, %feedback_bytes, %c0_i64) : (buffer, index, i64, i64)
  }
"""

UNCONDITIONAL_BLOCK = """  // FALLBACK (KL-CAPTURE-NOTES §1 way out (a)): the slot-0 extension is UNCONDITIONAL.
  // The storage-side config.get is not trusted; the extension costs
  // min(span_capacity, rows) x 800256 B on slot 0 whether or not capture runs, and
  // @capture_epoch still gates what is written there.
  %capture_row = scalar.constant 800256 : i64
  %capture_slots = scalar.minui %span_capacity, %bounded_rows : i64
  %capture_bytes = scalar.muli %capture_slots, %capture_row : i64
  %slot0_total = scalar.addi %feedback_bytes, %capture_bytes : i64
  func.call @allocation(%allocations, %c0, %slot0_total, %c0_i64) : (buffer, index, i64, i64)
"""


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    out = {"schema": "kv6l2-storage-gate-variant/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "source": "tmp/arms/<arm>/program/storage.loom (stock instrumented, gated)",
           "transform": "exact anchored replacement of the gated scf.if block by the "
                        "unconditional body; fails closed unless it occurs exactly once",
           "arms": {}, "verdict": "PASS"}
    for arm in sorted(os.listdir(ARMS)):
        src = os.path.join(ARMS, arm, "program", "storage.loom")
        if not os.path.isfile(src):
            continue
        dst_dir = os.path.join(ARMS, f"{arm}-uncond", "program")
        os.makedirs(dst_dir, exist_ok=True)
        text = open(src).read()
        n = text.count(GATED_BLOCK)
        if n != 1:
            out["arms"][arm] = {"status": "FAIL",
                                "error": f"gated block occurs {n}x (want 1)"}
            out["verdict"] = "FAIL"
            continue
        new = text.replace(GATED_BLOCK, UNCONDITIONAL_BLOCK)
        dst = os.path.join(dst_dir, "storage.loom")
        with open(dst, "w") as f:
            f.write(new)
        out["arms"][arm] = {
            "status": "PASS",
            "source_sha256": sha256(src),
            "variant_path": dst,
            "variant_sha256": sha256(dst),
            "removed_lines": len(GATED_BLOCK.splitlines()),
            "added_lines": len(UNCONDITIONAL_BLOCK.splitlines()),
            "stray_capture_cfg_refs": new.count("%capture_cfg"),
        }
        # the variant must not leave the config read behind as a dangling name
        if new.count("%capture_cfg") != 0:
            out["arms"][arm]["status"] = "FAIL"
            out["verdict"] = "FAIL"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for arm, v in out["arms"].items():
        print(f"{arm:10s} {v['status']:4s} variant_sha={v.get('variant_sha256','')[:12]} "
              f"-{v.get('removed_lines')}/+{v.get('added_lines')} "
              f"stray_cfg={v.get('stray_capture_cfg_refs')}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())