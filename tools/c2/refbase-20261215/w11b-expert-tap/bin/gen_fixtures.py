#!/usr/bin/env python3
"""W11-B emulator fixtures for g_ink_moe_topk + g_ink_expert_tap.

Fixtures (spec.json + .raw inputs per the loom-bridge harness format):
  topk-tie        t=4, zero logits/bias, dn_scale=1, use_dn_scale=1.
                  All 128 scores equal (logistic(0)=0.5 + 0) -> every round's winner
                  is the smallest remaining expert id: ids = [0..7] per token.
                  This is the "weights zero -> deterministic ties" fixture: it proves
                  the topk tie semantics the tap relies on. It does NOT prove routing
                  under real weights.
  topk-distinct   t=4, bias boosts experts {3,7,11,15,19,23,27,31} to distinct scores;
                  ids = [3,7,11,15,19,23,27,31] per token, no ties anywhere.
  tap-synthetic   visit 0, t=4, ids[i] = 1000+i pattern: header + 32 ids at row[4..35].
  tap-v47         visit 47, t=4, same ids: no header (visit!=0), ids at row[1508..1539].
  tap-t1          visit 5, t=1: 8 ids at row[164..171]; rest of the slot stays init.
  tap-t5-gate     t=5 (> 4): kernel must write NOTHING (fail-closed gate).
  tap-chained     visit 12, t=4, ids = topk-distinct output: end-to-end topk->tap.

wts comparison is relative-tolerance 1e-5 (the f32 sum of 8 equal probs has rounding;
ids are exact integers). All other bytes must be bit-exact.
"""
import json
import os
import struct
import sys

WORK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11b-expert-tap"
HSACO_TOPK = f"{WORK}/build/hsaco/topk-patched.hsaco"
HSACO_TAP = f"{WORK}/build/hsaco/tap.hsaco"

CASES = {}


def f32(x):
    return struct.pack("<f", x)


def i32(x):
    return struct.pack("<i", x)


def w(path, data):
    with open(path, "wb") as fh:
        fh.write(data)


def build(case, d):
    os.makedirs(d, exist_ok=True)
    for name, data in case["files"].items():
        w(os.path.join(d, name), data)
    spec = {"hsaco": case["hsaco"], "kernel": case["kernel"],
            "grid": case["grid"], "block": case["block"], "args": case["args"]}
    with open(os.path.join(d, "spec.json"), "w") as fh:
        json.dump(spec, fh, indent=2)


def idx(v):
    return {"type": "index", "value": v}


def buf_in(name):
    return {"type": "buffer", "role": "input", "file": name}


def buf_out(name, size, init=0):
    return {"type": "buffer", "role": "output", "file": name, "size_bytes": size, "init": init}


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    out_root = f"{WORK}/work/emulator"
    os.makedirs(out_root, exist_ok=True)

    zero_logits_4 = f32(0.0) * (4 * 128)          # 4 tokens x 128 experts
    zero_bias = f32(0.0) * 128
    ones_dn = f32(1.0) * 128

    if phase in ("topk", "all"):
        # ---- topk-tie
        d = f"{out_root}/topk-tie"
        files = {"logits.raw": zero_logits_4, "bias.raw": zero_bias, "dn_scale.raw": ones_dn}
        args = [idx(4), idx(1), buf_in("logits.raw"), buf_in("bias.raw"), buf_in("dn_scale.raw"),
                buf_out("ids.raw", 128, 0x5A), buf_out("wts.raw", 128, 0x5A)]
        build({"hsaco": HSACO_TOPK, "kernel": "g_ink_moe_topk", "grid": [4, 1, 1],
               "block": [128, 1, 1], "args": args, "files": files}, d)

        # ---- topk-distinct
        d = f"{out_root}/topk-distinct"
        bias = [0.0] * 128
        for e, b in zip([3, 7, 11, 15, 19, 23, 27, 31], [10, 9, 8, 7, 6, 5, 4, 3]):
            bias[e] = float(b)
        files = {"logits.raw": zero_logits_4, "bias.raw": b"".join(f32(x) for x in bias),
                 "dn_scale.raw": f32(0.0) * 128}
        args = [idx(4), idx(0), buf_in("logits.raw"), buf_in("bias.raw"), buf_in("dn_scale.raw"),
                buf_out("ids.raw", 128, 0x5A), buf_out("wts.raw", 128, 0x5A)]
        build({"hsaco": HSACO_TOPK, "kernel": "g_ink_moe_topk", "grid": [4, 1, 1],
               "block": [128, 1, 1], "args": args, "files": files}, d)

    if phase in ("tap", "all"):
        # ---- synthetic ids for the tap fixtures: ids[i] = 1000 + i (t=4 -> 32 ids)
        syn_ids = b"".join(i32(1000 + i) for i in range(32))

        # ---- tap-synthetic (visit 0)
        d = f"{out_root}/tap-synthetic"
        args = [idx(4), idx(0), buf_in("ids.raw"), idx(0), buf_out("dump.raw", 8192, 0xAB)]
        build({"hsaco": HSACO_TAP, "kernel": "g_ink_expert_tap", "grid": [1, 1, 1],
               "block": [128, 1, 1], "args": args, "files": {"ids.raw": syn_ids}}, d)

        # ---- tap-v47
        d = f"{out_root}/tap-v47"
        args = [idx(4), idx(47), buf_in("ids.raw"), idx(0), buf_out("dump.raw", 8192, 0xAB)]
        build({"hsaco": HSACO_TAP, "kernel": "g_ink_expert_tap", "grid": [1, 1, 1],
               "block": [128, 1, 1], "args": args, "files": {"ids.raw": syn_ids}}, d)

        # ---- tap-t1 (visit 5, t=1)
        d = f"{out_root}/tap-t1"
        ids1 = b"".join(i32(2000 + i) for i in range(8))
        args = [idx(1), idx(5), buf_in("ids.raw"), idx(0), buf_out("dump.raw", 8192, 0xAB)]
        build({"hsaco": HSACO_TAP, "kernel": "g_ink_expert_tap", "grid": [1, 1, 1],
               "block": [128, 1, 1], "args": args, "files": {"ids.raw": ids1}}, d)

        # ---- tap-t5-gate (t=5 -> no writes)
        d = f"{out_root}/tap-t5-gate"
        ids5 = b"".join(i32(3000 + i) for i in range(40))
        args = [idx(5), idx(3), buf_in("ids.raw"), idx(0), buf_out("dump.raw", 8192, 0xAB)]
        build({"hsaco": HSACO_TAP, "kernel": "g_ink_expert_tap", "grid": [1, 1, 1],
               "block": [128, 1, 1], "args": args, "files": {"ids.raw": ids5}}, d)

        # ---- tap-chained (visit 12, ids = topk-distinct DEVICE output)
        d = f"{out_root}/tap-chained"
        src = f"{out_root}/topk-distinct/ids.raw"
        if not os.path.exists(src):
            raise SystemExit("FAIL-CLOSED [tap-chained]: run topk-distinct first (phase topk)")
        args = [idx(4), idx(12), buf_in("ids.raw"), idx(0), buf_out("dump.raw", 8192, 0xAB)]
        build({"hsaco": HSACO_TAP, "kernel": "g_ink_expert_tap", "grid": [1, 1, 1],
               "block": [128, 1, 1], "args": args, "files": {"ids.raw": open(src, "rb").read()}}, d)

    print(f"wrote fixture dirs (phase={phase}) under {out_root}")


if __name__ == "__main__":
    main()