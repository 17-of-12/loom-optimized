#!/usr/bin/env python3
"""gen_w14c_l1.py — W14-C L1 differential: deterministic inputs + bridge specs.

Generates, under build/l1/:
  inputs/x{0,1,2}.raw   8 tokens x 576 x 4 f32 per plane (splitmix64 stream,
                        crafted edge rows, per-plane distinct seeds)
  inputs/w{0,1,2}.raw   576 x 4 f32 gains (per-plane distinct)
  inputs/ws.raw         576 x 4 f32 shared gain (c3 scenario)
  inputs/mix.raw        x0||x1||x2 plane-major (p3 packed input)
  runs/<arm>/spec.json  one bridge spec per arm (9 arms)

Arms:
  baseA_p0/p1/p2  deployed g_ink_rms_norm_q8 (assume-fixed), planes=1, idx=P,
                  shared weight ws      -> scenario A ground truth
  baseB_p0/p1/p2  same kernel, weight wP -> scenario B ground truth
  fused_c3        g_ink_rms_norm_q8_c3   (shared weight, 3 buffers in)
  fused_c3w       g_ink_rms_norm_q8_c3w  (3 weights, 3 buffers in)
  fused_p3        g_ink_rms_norm_q8_p3   (3 weights, packed mix in)

Edge rows (all planes, same shape, different values):
  token 0: all +0.0        -> amax==0, d==0, NaN path, q forced 0 (nz select)
  token 1: 1e-6 stream     -> tiny amax, f16-subnormal d rounding edge
  token 2: stream with elem 0 = 4096.0 (single-element amax)
  token 3: negated stream  (negative amax side)
  tokens 4-7: stream in [-2, 2)

Deterministic: same seed per (shape, plane) -> same bytes always.
"""
import json
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
L1 = os.path.join(HERE, "build", "l1")
TOKENS = 8
H4 = 576
W = H4 * 4              # 2304 f32 per token row
GROUPS = W // 32        # 72 quant groups per token
X_BYTES = TOKENS * W * 4          # 73728
Q_BYTES = TOKENS * GROUPS * 8 * 4 + TOKENS * GROUPS * 2 * 4  # 23040
WW_BYTES = W * 4                  # 9216

MASK64 = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15


def splitmix64(seed):
    while True:
        seed = (seed + GOLDEN) & MASK64
        z = seed
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        yield (z ^ (z >> 31)) & MASK64


def stream_f32(seed, n, lo, hi):
    out = []
    for z in splitmix64(seed):
        u = (z >> 11) / float(1 << 53)      # [0, 1)
        out.append(struct.unpack("<f", struct.pack("<f", lo + u * (hi - lo)))[0])
        if len(out) == n:
            break
    return out


def plane_rows(seed):
    """TOKENS x W f32 with crafted edge rows."""
    rows = []
    rows.append([0.0] * W)                                    # token 0: all zero
    rows.append(stream_f32(seed ^ 0x1111, W, -1e-6, 1e-6))    # token 1: tiny
    t2 = stream_f32(seed ^ 0x2222, W, -2.0, 2.0)
    t2[0] = 4096.0                                            # token 2: single amax
    rows.append(t2)
    rows.append([-v for v in stream_f32(seed ^ 0x3333, W, 0.05, 2.0)])  # token 3: negative
    for t in range(4, TOKENS):                                # tokens 4-7: stream
        rows.append(stream_f32(seed ^ (0x4444 * (t + 1)), W, -2.0, 2.0))
    return rows


def pack(rows):
    return b"".join(struct.pack("<%df" % W, *r) for r in rows)


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def main():
    inp = os.path.join(L1, "inputs")
    os.makedirs(inp, exist_ok=True)

    planes = {}
    for p in range(3):
        seed = 0x0A15E0 ^ (p * 0x9E37)
        planes[p] = plane_rows(seed)
        write(os.path.join(inp, f"x{p}.raw"), pack(planes[p]))
        wrows = stream_f32(seed ^ 0x7777, W, -1.0, 1.0)
        write(os.path.join(inp, f"w{p}.raw"),
              struct.pack("<%df" % W, *wrows))
    wsrows = stream_f32(0x5EED51, W, -1.0, 1.0)
    write(os.path.join(inp, "ws.raw"), struct.pack("<%df" % W, *wsrows))
    write(os.path.join(inp, "mix.raw"),
          b"".join(pack(planes[p]) for p in range(3)))

    HSACO_BASE = os.path.abspath(os.path.join(L1, "base_q8_assume.hsaco"))
    HSACO = {
        "c3": os.path.abspath(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_c3.hsaco")),
        "c3w": os.path.abspath(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_c3w.hsaco")),
        "p3": os.path.abspath(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_p3.hsaco")),
    }

    def buf(role, name, size=None, init=None):
        d = {"type": "buffer", "role": role, "file": name}
        if size is not None:
            d["size_bytes"] = size
        if init is not None:
            d["init"] = init
        return d

    outs = lambda p: [buf("output", f"out{p}.raw", X_BYTES, 0xA5),
                      buf("output", f"q{p}.raw", Q_BYTES, 0xA5)]
    # fused arg order per launch signature: o0, o1, o2, q0, q1, q2
    outs3 = ([buf("output", f"out{p}.raw", X_BYTES, 0xA5) for p in range(3)]
             + [buf("output", f"q{p}.raw", Q_BYTES, 0xA5) for p in range(3)])

    arms = {}
    # base kernel multi-plane mode == the deployed @llm_advance pattern:
    # (t, planes=3, idx=P, mix_out packed, w, out_P, q_P); grid stays [t,1,1]
    # (planes is a launch arg, not a grid dim). (t, 1, P>0) would violate
    # the kernel's own lt(idx, planes) assume contract — do not emit it.
    # scenario A: shared weight ws, base per plane (idx=P, planes=3)
    for p in range(3):
        arms[f"baseA_p{p}"] = {
            "hsaco": HSACO_BASE, "kernel": "g_ink_rms_norm_q8",
            "grid": [TOKENS, 1, 1], "block": [256, 1, 1],
            "args": [{"type": "index", "value": TOKENS},
                     {"type": "index", "value": 3},
                     {"type": "index", "value": p},
                     buf("input", "mix.raw"), buf("input", "ws.raw"),
                     *outs(p)],
            "copy": {"mix.raw": "mix.raw", "ws.raw": "ws.raw"},
        }
    # scenario B: per-plane weight wP
    for p in range(3):
        arms[f"baseB_p{p}"] = {
            "hsaco": HSACO_BASE, "kernel": "g_ink_rms_norm_q8",
            "grid": [TOKENS, 1, 1], "block": [256, 1, 1],
            "args": [{"type": "index", "value": TOKENS},
                     {"type": "index", "value": 3},
                     {"type": "index", "value": p},
                     buf("input", "mix.raw"), buf("input", "w.raw"),
                     *outs(p)],
            "copy": {"mix.raw": "mix.raw", f"w{p}.raw": "w.raw"},
        }
    # deployed single-plane mode (the 208 verify-band sites): (t, 1, 0, x0, ws, out0, q0)
    arms["base1_p0"] = {
        "hsaco": HSACO_BASE, "kernel": "g_ink_rms_norm_q8",
        "grid": [TOKENS, 1, 1], "block": [256, 1, 1],
        "args": [{"type": "index", "value": TOKENS},
                 {"type": "index", "value": 1},
                 {"type": "index", "value": 0},
                 buf("input", "x0.raw"), buf("input", "ws.raw"),
                 *outs(0)],
        "copy": {"x0.raw": "x0.raw", "ws.raw": "ws.raw"},
    }
    # fused c3: shared weight
    arms["fused_c3"] = {
        "hsaco": HSACO["c3"], "kernel": "g_ink_rms_norm_q8_c3",
        "grid": [TOKENS, 3, 1], "block": [256, 1, 1],
        "args": [{"type": "index", "value": TOKENS},
                 {"type": "index", "value": 3},
                 buf("input", "x0.raw"), buf("input", "x1.raw"), buf("input", "x2.raw"),
                 buf("input", "ws.raw"),
                 *outs3],
        "copy": {f"x{p}.raw": f"x{p}.raw" for p in range(3)} | {"ws.raw": "ws.raw"},
    }
    # fused c3w: 3 weights
    arms["fused_c3w"] = {
        "hsaco": HSACO["c3w"], "kernel": "g_ink_rms_norm_q8_c3w",
        "grid": [TOKENS, 3, 1], "block": [256, 1, 1],
        "args": [{"type": "index", "value": TOKENS},
                 {"type": "index", "value": 3},
                 buf("input", "x0.raw"), buf("input", "x1.raw"), buf("input", "x2.raw"),
                 buf("input", "w0.raw"), buf("input", "w1.raw"), buf("input", "w2.raw"),
                 *outs3],
        "copy": {f"x{p}.raw": f"x{p}.raw" for p in range(3)}
                | {f"w{p}.raw": f"w{p}.raw" for p in range(3)},
    }
    # fused p3: packed input + 3 weights
    arms["fused_p3"] = {
        "hsaco": HSACO["p3"], "kernel": "g_ink_rms_norm_q8_p3",
        "grid": [TOKENS, 3, 1], "block": [256, 1, 1],
        "args": [{"type": "index", "value": TOKENS},
                 {"type": "index", "value": 3},
                 buf("input", "mix.raw"),
                 buf("input", "w0.raw"), buf("input", "w1.raw"), buf("input", "w2.raw"),
                 *outs3],
        "copy": {"mix.raw": "mix.raw"} | {f"w{p}.raw": f"w{p}.raw" for p in range(3)},
    }

    for name, arm in arms.items():
        copy = arm.pop("copy")
        rdir = os.path.join(L1, "runs", name)
        os.makedirs(rdir, exist_ok=True)
        for src, dst in copy.items():
            if src != dst:
                import shutil
                shutil.copyfile(os.path.join(inp, src), os.path.join(rdir, dst))
            else:
                link = os.path.join(rdir, dst)
                if not os.path.exists(link):
                    os.symlink(os.path.join(inp, src), link)
        spec = {"hsaco": arm["hsaco"], "kernel": arm["kernel"],
                "grid": arm["grid"], "block": arm["block"], "args": arm["args"]}
        with open(os.path.join(rdir, "spec.json"), "w") as f:
            json.dump(spec, f, indent=2)
            f.write("\n")
        print(f"arm {name}: grid={arm['grid']} args={len(arm['args'])}")
    print(f"inputs written under {inp}")


if __name__ == "__main__":
    main()