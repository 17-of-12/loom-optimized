#!/usr/bin/env python3
"""Deterministic input fixtures for the C1 rel-bias-hoist L1 pairs.

Generates, per shape:
  <root>/<shape>/base/      - inputs + spec.json (base kernel, unchanged ABI)
  <root>/<shape>/variant/   - same inputs + spec.json (variant kernel, SAME ABI)
                              + spec_producer.json (the slab producer)
  <root>/<shape>/golden/    - slab_golden.raw: host-computed slab (the golden
                              for the producer pair)

Buffer layout (the zero-ABI design):
  rel_bias buffer = [0, 65536):        1024x16 f32 rope table (constant)
                      [65536, 65536+t*24*1024*4): slab [t][24][1024] f32
    base/rel_bias.raw   = table only (65536 B); the base kernel reads [0..65536)
    variant/rel_bias.raw= table + zero slab; the producer (spec_producer.json,
                          rel_bias as output-role) fills the slab region in
                          place, then the variant attention spec reads it.
    producer args: (tokens, info, r_in, table, rel_bias-out)
      table  = input  65536 B
      rel_bias = output 65536 + t*24*1024*4 B (init fill 0x5A; the table
                 region is untouched by the producer and is irrelevant to the
                 variant kernel, which reads only the slab)

Golden slab (V1 g_ink_attn_rel_slab):        slab[t,h,d] = dot(r16[t,h], table[d])
Golden slab (V2 g_ink_attn_rel_slab_log2):   slab[t,h,d] = log2e * dot(r16[t,h], table[d])
for live tokens, d in 0..min(pos+1,1024); d = key distance from the token.

Value generation mirrors the E1 bridge generators (gen_split_inputs.py /
gen_swa_inputs.py): deterministic splitmix64 streams, seeds fixed per
(shape, buffer) so base and variant arms get byte-identical inputs.

Families:
  swa       g_ink_attn_split_swa / _swa_span   (f16 ring arena, 2 planes)
  dense     g_ink_attn_split                   (fp8 paged arena)
  span4     g_ink_attn_split_span              (fp8 paged arena, 4-tok span)
  q         g_ink_attn_split_span_q1/q2/q4     (fp8 paged arena, spans)
  g16       g16_ink_attn_split_listed{,_swa}   (fp8/f16 arena, list)
"""
import argparse
import hashlib
import json
import math
import os
import struct
import sys
import zlib

MASK64 = (1 << 64) - 1
SEED_BASE = 0xC1A5
BLOCK = 1 << 20
_pack_u16 = struct.Struct("<H").pack

SLAB_BASE = 65536          # 1024*16*4, the rope-table region
EXT = 1024
LOG2E = 1.4426950408889634
PRODUCER_V1 = "g_ink_attn_rel_slab"
PRODUCER_V2 = "g_ink_attn_rel_slab_log2"


def splitmix64(state):
    state = (state + 0x9E3779B97F4A7C15) & MASK64
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return state, (z ^ (z >> 31))


def _f32_block(seed, lo, hi):
    state = seed & MASK64
    out = bytearray(BLOCK)
    i = 0
    while i < BLOCK:
        state, z = splitmix64(state)
        v = lo + (hi - lo) * ((z >> 40) & 0xFFFFFF) / 16777216.0
        struct.pack_into("<f", out, i, v)
        i += 4
    return bytes(out)


def _f16_block(seed):
    state = seed & MASK64
    out = bytearray(BLOCK)
    i = 0
    while i < BLOCK:
        state, z = splitmix64(state)
        out[i:i + 2] = _pack_u16(0x3C00 | ((z >> 48) & 0x3FF))
        i += 2
    return bytes(out)


def _e4m3_block(seed):
    state = seed & MASK64
    out = bytearray(BLOCK)
    i = 0
    while i < BLOCK:
        state, z = splitmix64(state)
        hi = z % 125
        sign = (z >> 61) & 1
        out[i] = hi | (sign << 7)
        i += 1
    return bytes(out)


def make_buffer(shape, name, n_bytes, kind, lo=0.0, hi=1.0):
    seed = (SEED_BASE + zlib.crc32(("%s:%s" % (shape, name)).encode())) & MASK64
    block = {"f32": _f32_block(seed, lo, hi),
             "f16": _f16_block(seed),
             "e4m3": _e4m3_block(seed)}[kind]
    return (block * (n_bytes // BLOCK + 1))[:n_bytes]


def write(workdir, name, data):
    with open(os.path.join(workdir, name), "wb") as f:
        f.write(data)
    return {"file": name, "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def info_row(row, pos, live=1, span=0):
    return struct.pack("<4i", row, pos, live, span)


def info_block(t, pos_of, live=True):
    out = b""
    for t_i in range(t):
        out += info_row(0, pos_of(t_i), 1 if live else 0)
    return out


def metadata(spans_spec):
    count = len(spans_spec)
    out = struct.pack("<4i", count, 0, 0, 0)
    for (length, start, row, first) in spans_spec:
        out += struct.pack("<9i", length, start, 0, row, first, 0, 0, 0, 0)
    return out


def origins_paged(blocks):
    record = struct.pack("<5q", 0, 0, 0, 0, 40)
    return record + struct.pack("<%di" % blocks, *list(range(blocks)))


def origins_ring(rows=1):
    return struct.pack("<5q", 0, 0, 0, 0, 0) * rows


def idx(v):
    return {"type": "index", "value": v}


def buf(role, name, size=None, init=None):
    a = {"type": "buffer", "role": role, "file": name + ".raw"}
    if size is not None:
        a["size_bytes"] = size
    if init is not None:
        a["init"] = init
    return a


def slab_size(t):
    return t * 24 * EXT * 4


def prod_spec_args(t):
    """Producer spec args: tokens, info, r_in, table, rel_bias(out)."""
    return [idx(t),
            buf("input", "info"),
            buf("input", "r_in"),
            buf("input", "table"),
            buf("output", "rel_bias", SLAB_BASE + slab_size(t), 0x5A)]


SHAPES = {
    # ---------------- SWA family (ring arena, f16) ----------------
    "swa-long": {
        "family": "swa", "kernel": "g_ink_attn_split_swa", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 1023, "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    "swa-short": {
        "family": "swa", "kernel": "g_ink_attn_split_swa", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 255, "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    "swa-span-long": {
        "family": "swa", "kernel": "g_ink_attn_split_swa_span", "producer": PRODUCER_V1,
        "tokens": 256, "spans_spec": [(256, 0, 0, 0)], "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    "swa-span-short": {
        "family": "swa", "kernel": "g_ink_attn_split_swa_span", "producer": PRODUCER_V1,
        "tokens": 4, "spans_spec": [(4, 0, 0, 0)], "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    # ---------------- dense paged (fp8 arena) ----------------
    "dense-p128": {
        "family": "dense", "kernel": "g_ink_attn_split", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 127, "blocks": 8, "pool": 128, "sliding": 0,
        "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    "dense-p2048": {
        "family": "dense", "kernel": "g_ink_attn_split", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 2047, "blocks": 128, "pool": 2048, "sliding": 0,
        "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    # ---------------- 4-token span (E1 shapes) ----------------
    "span-4tok": {
        "family": "span4", "kernel": "g_ink_attn_split_span", "producer": PRODUCER_V1,
        "tokens": 4, "spans_spec": [(4, 0, 0, 0)], "blocks": 16, "pool": 128,
        "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    "span-far": {
        "family": "span4", "kernel": "g_ink_attn_split_span", "producer": PRODUCER_V1,
        "tokens": 4, "spans_spec": [(4, 2000, 0, 0)], "blocks": 128, "pool": 2048,
        "grid": [1, 8, 256], "block": [96, 1, 1],
    },
    # ---------------- q family (spans, fp8 paged) ----------------
    "q1-long": {
        "family": "q", "kernel": "g_ink_attn_split_span_q1", "producer": PRODUCER_V2,
        "tokens": 1, "spans_spec": [(1, 2000, 0, 0)], "blocks": 128, "pool": 2048,
        "grid": [1, 8, 64], "block": [96, 1, 1],
    },
    "q1-short": {
        "family": "q", "kernel": "g_ink_attn_split_span_q1", "producer": PRODUCER_V2,
        "tokens": 1, "spans_spec": [(1, 10, 0, 0)], "blocks": 1, "pool": 128,
        "grid": [1, 8, 64], "block": [96, 1, 1],
    },
    "q2-long": {
        "family": "q", "kernel": "g_ink_attn_split_span_q2", "producer": PRODUCER_V2,
        "tokens": 2, "spans_spec": [(2, 2000, 0, 0)], "blocks": 128, "pool": 2048,
        "grid": [1, 8, 64], "block": [96, 1, 1],
    },
    "q4-long": {
        "family": "q", "kernel": "g_ink_attn_split_span_q4", "producer": PRODUCER_V2,
        "tokens": 4, "spans_spec": [(4, 2000, 0, 0)], "blocks": 128, "pool": 2048,
        "grid": [1, 8, 64], "block": [96, 1, 1],
    },
    # ---------------- g16 listed (count/list) ----------------
    "g16-listed": {
        "family": "g16", "kernel": "g16_ink_attn_split_listed", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 2047, "context": 2048, "pool": 2048, "sliding": 0,
        "grid": [1, 8, 2], "block": [96, 1, 1],
    },
    "g16-listed-swa": {
        "family": "g16", "kernel": "g16_ink_attn_split_listed_swa", "producer": PRODUCER_V1,
        "tokens": 1, "pos": 2047, "pool": 2048, "sliding": 1,
        "spans_spec": [(1, 2000, 0, 0)], "grid": [1, 8, 2], "block": [96, 1, 1],
    },
}


def golden_slab(name, producer, pos_of, r16, table):
    """Host-computed slab for live tokens; zeros elsewhere.

    r16:  t x 24 x 16  floats (rows of the r_in buffer)
    table: 1024 x 16    floats (rows of the rope table)
    """
    t = len(pos_of)
    scale = LOG2E if producer == PRODUCER_V2 else 1.0
    out = bytearray(slab_size(t))
    for t_i, pos in enumerate(pos_of):
        d2 = min(pos + 1, EXT)
        for h in range(24):
            row = r16[t_i * 24 + h]
            for d in range(d2):
                tab = table[d]
                s = 0.0
                for c in range(16):
                    s += row[c] * tab[c]
                v = struct.pack("<f", scale * s)
                off = ((t_i * 24 + h) * EXT + d) * 4
                out[off:off + 4] = v
    return bytes(out)


def gen_shape(root, name):
    sh = SHAPES[name]
    fam = sh["family"]
    t = sh["tokens"]
    base_dir = os.path.join(root, name, "base")
    var_dir = os.path.join(root, name, "variant")
    gold_dir = os.path.join(root, name, "golden")
    for d in (base_dir, var_dir, gold_dir):
        os.makedirs(d, exist_ok=True)

    files = {}
    manifest = {"shape": name, "family": fam, "kernel": sh["kernel"],
                "producer": sh["producer"],
                "launch": {"grid": sh["grid"], "block": sh["block"]},
                "files": []}

    # token positions (for the golden slab): the producer reads pos from the
    # info buffer; for span shapes the synthesized info pos = span start + cb.
    if fam == "g16" and "spans_spec" in sh:
        pos_of = [sh["pos"]]                      # g16-listed-swa: info pos
    elif "spans_spec" in sh:
        pos_of = [start + cb for (length, start, row, first) in sh["spans_spec"]
                  for cb in range(length)]
    else:
        pos0 = sh.get("pos", sh.get("context", 0) - 1)
        pos_of = [pos0] * t

    # ---- crafted small buffers
    if fam == "swa":
        if "spans_spec" in sh:
            files["metadata"] = metadata(sh["spans_spec"])
        else:
            files["metadata"] = metadata([(1, 0, 0, 0)])
        files["info"] = info_block(t, lambda i: sh["pos"] if t == 1 else i)
        files["origins"] = origins_ring(1)
        # 2 planes of 1040x8x32x4xf16 (kv ring + vv ring)
        arena_bytes = 2 * 1040 * 8 * 32 * 4 * 2
        arena_kind = "f16"
    elif fam == "dense":
        files["info"] = info_block(t, lambda i: sh["pos"] if t == 1 else 0)
        files["origins"] = origins_paged(sh["blocks"])
        arena_bytes = 2 * sh["pool"] * 1024
        arena_kind = "e4m3"
    elif fam == "span4":
        files["metadata"] = metadata(sh["spans_spec"])
        files["origins"] = origins_paged(sh["blocks"])
        # synthesized info for the producer only (the span kernel itself
        # derives pos from the metadata): token first+cb at pos start+cb
        files["info"] = b"".join(info_row(row, start + cb)
                                 for (length, start, row, first) in sh["spans_spec"]
                                 for cb in range(length))
        arena_bytes = 2 * sh["pool"] * 1024
        arena_kind = "e4m3"
    elif fam == "q":
        files["metadata"] = metadata(sh["spans_spec"])
        files["origins"] = origins_paged(sh["blocks"])
        # synthesized info for the producer: token first+cb at pos start+cb
        files["info"] = b"".join(info_row(row, start + cb)
                                 for (length, start, row, first) in sh["spans_spec"]
                                 for cb in range(length))
        arena_bytes = 2 * sh["pool"] * 1024
        arena_kind = "e4m3"
    elif fam == "g16":
        pos0 = sh.get("pos", sh.get("context", 0) - 1)
        files["info"] = info_block(t, lambda i: pos0 if t == 1 else 0)
        files["list"] = struct.pack("<%di" % t, *list(range(t)))
        files["count"] = struct.pack("<i", t)
        if sh["kernel"] == "g16_ink_attn_split_listed":
            files["origins"] = origins_paged((sh["context"] + 15) // 16)
            arena_bytes = 2 * sh["pool"] * 1024
            arena_kind = "e4m3"
        else:
            files["metadata"] = metadata(sh["spans_spec"])
            files["origins"] = origins_ring(1)
            arena_bytes = 2 * 1040 * 8 * 32 * 4 * 2
            arena_kind = "f16"
            files["swa_cur"] = b"\x00" * 4096

    # ---- big random buffers
    table = make_buffer(name, "table", SLAB_BASE, "f32", -2.0, 2.0)
    big = {
        "q_in": (t * 24 * 128 * 4, "f32", -0.9, 0.9),
        "r_in": (t * 24 * 16 * 4, "f32", -0.9, 0.9),
        "table": table,
        "arena": (arena_bytes, arena_kind, 0.0, 1.0),
    }

    # rel_bias: base = table only; variant = table + zero slab (producer fills it)
    zero_slab = b"\x00" * slab_size(t)
    for n, data in files.items():
        manifest["files"].append(write(base_dir, n + ".raw", data))
        manifest["files"].append(write(var_dir, n + ".raw", data))
    for n, spec in big.items():
        data = spec if isinstance(spec, (bytes, bytearray)) else \
            make_buffer(name, n, spec[0], spec[1], spec[2], spec[3])
        manifest["files"].append(write(base_dir, n + ".raw", data))
        manifest["files"].append(write(var_dir, n + ".raw", data))
    manifest["files"].append(write(base_dir, "rel_bias.raw", table))
    manifest["files"].append(write(var_dir, "rel_bias.raw", bytes(table) + zero_slab))

    # ---- golden slab (producer pair)
    r16_flat = list(struct.unpack("<%df" % (t * 24 * 16),
                                  big["r_in"] if isinstance(big["r_in"], (bytes, bytearray))
                                  else make_buffer(name, "r_in", t * 24 * 16 * 4, "f32", -0.9, 0.9)))
    tab_flat = list(struct.unpack("<16384f", table))
    r16 = [r16_flat[i * 16:(i + 1) * 16] for i in range(t * 24)]
    tab = [tab_flat[d * 16:(d + 1) * 16] for d in range(EXT)]
    golden = golden_slab(name, sh["producer"], pos_of, r16, tab)
    manifest["files"].append(write(gold_dir, "slab_golden.raw", golden))
    manifest["positions"] = pos_of

    # ---- specs
    out_names = {
        "swa": ["pm", "pl", "po"], "dense": ["pm", "pl", "po"],
        "span4": ["pm", "pl", "po"], "q": ["pm", "pl", "po"],
        "g16": ["part_acc", "part_ml"],
    }[fam]
    out_sizes = {
        "pm": t * 24 * (256 if fam != "q" else 64) * 4,
        "pl": t * 24 * (256 if fam != "q" else 64) * 4,
        "po": t * 24 * (256 if fam != "q" else 64) * 128 * 4,
        "part_acc": t * 24 * 2 * 32 * 4 * 4,
        "part_ml": t * 24 * 2 * 2 * 4,
    }

    def out_specs():
        return [buf("output", n, out_sizes[n], 0x5A) for n in out_names]

    if fam == "swa":
        # split_swa: metadata, info, origins ; swa_span: metadata, origins
        lead = [idx(t), idx(1), idx(0)]
        rest = (["metadata", "info", "origins"] if sh["kernel"] == "g_ink_attn_split_swa"
                else ["metadata", "origins"])
    elif fam == "dense":
        lead = [idx(t), idx(sh["blocks"]), idx(sh["pool"]), idx(0), idx(sh["sliding"])]
        rest = ["info", "origins"]
    elif fam in ("span4", "q"):
        lead = [idx(t), idx(len(sh["spans_spec"])), idx(sh["blocks"]), idx(sh["pool"]), idx(0)]
        rest = ["metadata", "origins"]
    elif fam == "g16":
        if sh["kernel"] == "g16_ink_attn_split_listed":
            lead = [idx(t), idx(0), idx(sh["sliding"]), idx(sh["context"]), idx(sh["pool"])]
            rest = ["list", "q_in", "r_in", "rel_bias", "info", "origins", "arena"]
        else:
            lead = [idx(t), idx(len(sh["spans_spec"])), idx(0)]
            rest = ["list", "metadata", "q_in", "r_in", "rel_bias", "info",
                    "origins", "arena", "swa_cur"]
    else:
        sys.exit("unknown family %s" % fam)

    # NOTE: q_in/r_in/rel_bias/arena are in `rest` for g16, but in the shared
    # tail for the other families - build uniformly:
    if fam in ("swa", "dense", "span4", "q"):
        base_args = lead + [buf("input", b) for b in rest] + \
            [buf("input", "q_in"), buf("input", "r_in"), buf("input", "rel_bias"),
             buf("input", "arena")] + out_specs()
    else:
        base_args = lead + [buf("input", b) for b in rest] + out_specs()

    base_spec = {"hsaco": "kernel.hsaco", "kernel": sh["kernel"],
                 "grid": sh["grid"], "block": sh["block"], "args": base_args}
    var_spec = {"hsaco": "kernel.hsaco", "kernel": sh["kernel"],
                "grid": sh["grid"], "block": sh["block"],
                "args": [dict(a) for a in base_args]}   # same ABI: identical args
    prod_spec = {"hsaco": "producer.hsaco", "kernel": sh["producer"],
                 "grid": [t, 24, 1], "block": [32, 1, 1],
                 "args": prod_spec_args(t)}

    with open(os.path.join(base_dir, "spec.json"), "w") as f:
        json.dump(base_spec, f, indent=2)
    with open(os.path.join(var_dir, "spec.json"), "w") as f:
        json.dump(var_spec, f, indent=2)
    with open(os.path.join(var_dir, "spec_producer.json"), "w") as f:
        json.dump(prod_spec, f, indent=2)
    manifest["spec"] = "spec.json"
    manifest["producer_spec"] = "spec_producer.json"

    with open(os.path.join(base_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    with open(os.path.join(var_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    print("%s: %s producer=%s tokens=%d grid=%s slab=%dB" %
          (name, sh["kernel"], sh["producer"], t, sh["grid"], slab_size(t)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("shapes", nargs="*", default=sorted(SHAPES))
    args = ap.parse_args()
    for s in args.shapes:
        gen_shape(args.root, s)


if __name__ == "__main__":
    main()
