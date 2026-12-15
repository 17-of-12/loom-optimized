#!/usr/bin/env python3
"""W4-C L1 bridge harness — inputs + spec generator for the patched
`inkling_attn_kv_append` (fp8 KV writer from w2d-porta-impl).

Builds two bridge work dirs next to this script:

  w-global/   launch with %global=1  -> the store address must follow the page-map:
              addr = kv_origin + page(%spans rows record[4] -> page 0) * 131072
                     + within*128 + head*16384 + kind*8192 + chunk*8   (fp8 layout)
  w-local/    launch with %global=0  -> the ring address:
              addr = slot(%spans) + kv_origin + (block%16)*131072 + within*128 + ...
              with slot=0, block=0 this addresses the same 131072 B region, so one
              oracle (expected.raw) serves both runs.

Fixture geometry (scaled from the full program, everything else byte-identical):
  cap_in=8 tokens in one span (grid x = 8 workgroups x 128 threads = every workitem's
  8-byte store exercised: 2 iters x 128 threads x 8 B = 2048 B/token = 8 heads x
  (K 128 + V 128) fp8); span_cap=1; max_blocks=1 (page map 1 entry, page 0);
  kv_origin=0; state = 131072 B output buffer, init 0xFF (sentinel).

Buffer formats are read off the patched sources (w2d-porta-impl/tmp_ref):
  program/kernel/attn/attn_kv_append.loom  launch signature + store addressing
  program/lib/inkling/attn_common.loom     spans table (4-word header + 8-word records)
                                           and rows record (5 x i64, field[4]=map origin)

k_act/v_act hold the f16 activations for the 8 tokens: K rows per head are
norm-clipped at 22.627, V rows unit-RMS (the model's measured distributions, same
generator as oracle/oracle.py).
"""
import json
import os
import shutil
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from oracle.oracle import fp8_e4m3_encode_rne          # noqa: E402
from oracle.oracle import f16_to_f64                    # noqa: E402

CAP = 8                      # tokens in the span == grid x
KINDS = 2
HEADS = 8
DIM = 128
PLANE_BYTES = 2048           # patched plane_token_bytes (fp8)
PAGE = 131072                # patched page_bytes
SEED = 20261215
HSACO = os.environ.get(
    "HSACO",
    "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w2d-porta-impl/"
    "build/tmp_ref/inkling_attn_kv_append.hsaco")


def build(workdir, global_flag):
    rng = np.random.default_rng(SEED)
    # --- activations: per token, per kind, 8 head-rows of 128 f16
    k = np.empty((CAP, HEADS * DIM), np.float16)
    v = np.empty((CAP, HEADS * DIM), np.float16)
    for t in range(CAP):
        g = rng.standard_normal((HEADS, DIM))
        k[t] = f16_to_f64(g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True) / 22.627,
                                         1.0)).reshape(-1).astype(np.float16)
        gv = rng.standard_normal((HEADS, DIM))
        v[t] = f16_to_f64(gv / np.linalg.norm(gv, axis=-1, keepdims=True)).reshape(-1).astype(np.float16)
    open(os.path.join(workdir, "k_act.raw"), "wb").write(k.tobytes())
    open(os.path.join(workdir, "v_act.raw"), "wb").write(v.tobytes())

    # --- spans table: 4-word header + 8-word record for span 0 (span_cap=1)
    words = [1, CAP, 0, 0] + [0, 8, 0, 0, 0, 0, 0, 0]   # count=1, live=8; record first=0 len=8
    open(os.path.join(workdir, "spans.raw"), "wb").write(struct.pack("<12I", *words))

    # --- rows buffer: row 0 record (5 x i64, field4 = page-map byte offset 40) + map
    # the page map lives INSIDE the same buffer at byte 40 (view<[%max_blocks]xi32>);
    # its single entry (block 0) holds page id 0.
    open(os.path.join(workdir, "rows.raw"), "wb").write(struct.pack("<5QI", 0, 0, 0, 0, 40, 0))
    data = open(os.path.join(workdir, "rows.raw"), "rb").read()
    assert data[32:40] == struct.pack("<Q", 40) and data[40:44] == b"\x00\x00\x00\x00"

    # --- expected state (131072 B, init 0xFF, written region from the oracle encoder)
    exp = np.full(PAGE, 0xFF, np.uint8)
    for t in range(CAP):
        for kind in range(KINDS):
            arr = k[t] if kind == 0 else v[t]
            for h in range(HEADS):
                chunk_vals = arr[h * DIM:(h + 1) * DIM]           # 128 f16 -> 16 x 8
                codes = fp8_e4m3_encode_rne(chunk_vals.astype(np.float32).astype(np.float64))
                # addr = within*128 + head*16384 + kind*8192 (the patched kernel's formula;
                # head stride = 2 kinds x 8192 B, kind stride 8192 B, 64 tok x 128 B/sub-block)
                addr = t * 128 + h * 16384 + kind * 8192
                exp[addr:addr + 128] = codes
    open(os.path.join(workdir, "expected.raw"), "wb").write(exp.tobytes())

    spec = {
        "hsaco": "inkling_attn_kv_append.hsaco",
        "kernel": "inkling_attn_kv_append",
        "grid": [CAP, 1, 1],
        "block": [128, 1, 1],
        "args": [
            {"type": "index", "value": CAP},                 # %cap_in
            {"type": "index", "value": 1},                   # %span_cap
            {"type": "index", "value": global_flag},         # %global
            {"type": "index", "value": 1},                   # %max_blocks
            {"type": "index", "value": 0},                   # %kv_origin (offset = i64 slot)
            {"type": "buffer", "role": "input", "file": "spans.raw"},
            {"type": "buffer", "role": "input", "file": "rows.raw"},
            {"type": "buffer", "role": "output", "file": "state.raw",
             "size_bytes": PAGE, "init": 0xFF},
            {"type": "buffer", "role": "input", "file": "k_act.raw"},
            {"type": "buffer", "role": "input", "file": "v_act.raw"},
        ],
    }
    with open(os.path.join(workdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=1)
    shutil.copy(HSACO, os.path.join(workdir, "inkling_attn_kv_append.hsaco"))
    # remove a stale copy-back from previous runs so a missing write is detectable
    stale = os.path.join(workdir, "state.raw")
    if os.path.exists(stale):
        os.remove(stale)


def main():
    for name, gflag in (("w-global", 1), ("w-local", 0)):
        wd = os.path.join(HERE, name)
        os.makedirs(wd, exist_ok=True)
        build(wd, gflag)
        print("built", wd, "global=" + str(gflag))


if __name__ == "__main__":
    main()
