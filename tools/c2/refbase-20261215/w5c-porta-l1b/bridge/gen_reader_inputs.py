#!/usr/bin/env python3
"""Lane W5-C (halogen) — inputs + spec generator for the `inkling_attn_tile` READER L1 pair.

Implements the "recommended next-run" of ../w4c-porta-l1/bridge/attn_tile-spec.md: the
bit-identical differential. Two work dirs are built from ONE synthetic fixture set:

  r-fp8-global/   patched reader  (w2d-porta-impl/build/tmp_ref/inkling_attn_tile.hsaco)
                  %state = the fp8 KV page (the exact bytes the W4-C writer run put in
                  state.raw -- sha-verified against that run -- plus the local regenerated
                  expected.raw, which must hash equal)
  r-f16-global/   pristine reader (w2d-porta-impl/build/tmp_ref_ref/inkling_attn_tile.hsaco)
                  %state = the SAME cache re-laid out at the f16 page layout: f16 element i
                  == fp8 byte i (f16 sub-block 16384 B == fp8 sub-block 8192 B x 2), i.e.
                  exactly the 8192 B fp8 sub-block -> 16384 B f16 sub-block remap the spec
                  prescribes, built with fp8_e4m3_decode.

Everything else (spans, rows+page map, q, r, k_act, v_act, rel_bias, sink, gate) is
byte-identical in both dirs, so the ONLY delta is the KV element type / addressing the port
changed. Expected result: the two `out.raw` are bit-identical (the patched reader must see
exactly the f16 values the pristine reader sees -- extf of an e4m3 value is exact), and any
difference is a port bug, not numerics.

Fixture geometry (derived from the kernel sources, not guessed):
  cap_in=8, span_cap=1, span record {first=0, len=8, pos=8, row=0, slot=0}, mode=0 (prefill),
  global=1 (page-map path), split_blocks=1, max_splits=1, max_blocks=1, kv_origin=0.
  grid = [1, 24, 1] block = [128,1,1]:
    grid_x = tile count = ceil(8/16) = 1  (@inkling_attn_find_tile: tiles=(len+15)/16),
    grid_y = 24 query heads (%head = min(wg_y,23)), grid_z = 1 (mode 0 ignores splits:
    %sb0 = %b_lo, %sb1 = %b_end for every wg_z).
  pos0=8 with len=8 makes the visible key range 8..15 while kmin=0, so keys 0..7 are read
  from the CACHE and keys 8..15 from k_act/v_act -- both staging paths exercised, and the
  cache values actually feed the mma (with pos0=0 every visible key would come from the
  activations and out.raw would be blind to the KV bytes).
  out covering: 8 tokens x 24 heads x 128 dims x 4 B = 98304 B = the whole out buffer.

Buffer formats/element types are read off the sources:
  patched  w2d-porta-impl/tmp_ref/program/kernel/attn/attn_tile.loom  (launch sig :211)
  pristine w2d-porta-impl/tmp_ref_ref/program/kernel/attn/attn_tile.loom
  shared   w2d-porta-impl/tmp_ref/lib + program/lib/inkling/attn_common.loom (spans table,
           rows record field[4] = page-map byte offset), w4c-porta-l1/oracle/oracle.py
           (fp8_e4m3_encode_rne / fp8_e4m3_decode -- the measured device encoder pair).

Usage: python3 gen_reader_inputs.py            # build both work dirs under this directory
       python3 gen_reader_inputs.py --check     # also print the sha cross-check vs W4-C
"""
import hashlib
import importlib.util
import json
import os
import shutil
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REFBASE = os.path.abspath(os.path.join(HERE, "..", ".."))
W2D = os.path.join(REFBASE, "w2d-porta-impl")
W4C = os.path.join(REFBASE, "w4c-porta-l1")

CAP = 8                 # tokens in the span (== the W4-C writer fixture)
KVMLP = 8               # @inkling.kv_heads
QHEADS = 24             # @inkling.heads
DIM = 128               # @inkling.head_dim
SPAN_POS = 8            # position of the span's first token (see docstring)
SEED = 20261215         # same seed W4-C used for k_act/v_act
PAGE_FP8 = 131072       # patched page_bytes  (64 tok x 8 heads x 2 kinds x 1 B)
PAGE_F16 = 262144       # reference page_bytes (64 tok x 8 heads x 2 kinds x 2 B)

HSACO_PATCHED = os.environ.get("HSACO_PATCHED",
                               os.path.join(W2D, "build/tmp_ref/inkling_attn_tile.hsaco"))
HSACO_PRISTINE = os.environ.get("HSACO_PRISTINE",
                                os.path.join(W2D, "build/tmp_ref_ref/inkling_attn_tile.hsaco"))
W4C_STATE = os.path.join(W4C, "bridge/w-global/state.raw")   # device-written fp8 page


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def load_oracle():
    """fp8_e4m3_encode_rne / fp8_e4m3_decode / f16_to_f64 from the W4-C oracle module
    (which itself imports the measured apu-l1-harness-20261206 encoder pair)."""
    spec = importlib.util.spec_from_file_location("w4c_oracle",
                                                  os.path.join(W4C, "oracle/oracle.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def activations(o):
    """k_act/v_act exactly as W4-C generated them (same seed, same draw order):
    K rows norm-clipped at 22.627, V rows unit-RMS, 8 heads x 128 f16 per token."""
    rng = np.random.default_rng(SEED)
    k = np.empty((CAP, KVMLP * DIM), np.float16)
    v = np.empty((CAP, KVMLP * DIM), np.float16)
    for t in range(CAP):
        g = rng.standard_normal((KVMLP, DIM))
        k[t] = o.f16_to_f64(g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True) / 22.627,
                                           1.0)).reshape(-1).astype(np.float16)
        gv = rng.standard_normal((KVMLP, DIM))
        v[t] = o.f16_to_f64(gv / np.linalg.norm(gv, axis=-1, keepdims=True)) \
            .reshape(-1).astype(np.float16)
    return k, v


def fp8_page(o, k_act, v_act):
    """The patched writer's own store formula (attn_kv_append.loom):
       addr = page_base + within_token*128 + head*16384 + kind*8192   (+ 8-byte chunks),
    page_base 0 (page 0 of the ring/pool, both addressing paths agree at kv_origin=0).
    Bytes 0..8191 of every sub-block = the K/V codes for tokens 0..7; the rest stays 0xFF."""
    exp = np.full(PAGE_FP8, 0xFF, np.uint8)
    for t in range(CAP):
        for kind in range(2):
            arr = k_act[t] if kind == 0 else v_act[t]
            for h in range(KVMLP):
                vals = arr[h * DIM:(h + 1) * DIM].astype(np.float32).astype(np.float64)
                codes = o.fp8_e4m3_encode_rne(vals)
                addr = t * 128 + h * 16384 + kind * 8192
                exp[addr:addr + 128] = codes
    return exp


def f16_page(fp8_bytes, o):
    """Reference (f16) layout of the same cache: element index i of the f16 page holds
    decode(fp8 byte i) -- because the f16 sub-block (8192 elements = 16384 B) is the fp8
    sub-block (8192 bytes) scaled 1:1 by element size. This is the remap the spec names."""
    codes = np.asarray(fp8_bytes, np.uint8)
    vals = np.array([o.fp8_e4m3_decode(c) for c in range(256)], np.float64)[codes]
    return vals.astype(np.float16).tobytes(), vals


def other_inputs():
    """q / r / sink / gate / rel_bias -- identical bytes in both work dirs (seeded)."""
    rng = np.random.default_rng(SEED + 1)
    out = {}
    out["q.raw"] = rng.standard_normal((CAP, 3072)).astype(np.float32).tobytes()     # :316
    out["r.raw"] = rng.standard_normal((CAP, 384)).astype(np.float32).tobytes()      # :317
    out["sink.raw"] = rng.standard_normal((CAP, 24)).astype(np.float32).tobytes()    # :318
    out["gate.raw"] = rng.standard_normal((CAP, 3072)).astype(np.float32).tobytes()  # :319
    out["rel_bias.raw"] = (rng.standard_normal((1024, 16)) / 8.0) \
        .astype(np.float32).tobytes()                                                 # :109
    # spans table: 4-word header (count=1, live=8, -, -) + one 8-word record
    # record fields: first=0 len=8 - - wlo=0 whi=0 pos=8 row=0  (attn_common.loom:1-48)
    out["spans.raw"] = struct.pack("<12I", 1, CAP, 0, 0,
                                   0, CAP, 0, 0, 0, 0, SPAN_POS, 0)
    out["rows.raw"] = struct.pack("<5QI", 0, 0, 0, 0, 40, 0)  # 5 i64 + map[1] at byte 40
    return out


def spec(hsaco_local, state_bytes):
    """20 launch args in signature order (attn_tile.loom:211):
       7 x index, 1 x offset (i64 slot), 12 x buffer (10 in, 2 out)."""
    return {
        "hsaco": hsaco_local,
        "kernel": "inkling_attn_tile",
        "grid": [1, QHEADS, 1],
        "block": [128, 1, 1],
        "args": [
            {"type": "index", "value": CAP},            # %cap_in
            {"type": "index", "value": 1},              # %span_cap
            {"type": "index", "value": 0},              # %mode      0 = prefill
            {"type": "index", "value": 1},              # %global    1 = page-map addressing
            {"type": "index", "value": 1},              # %split_blocks
            {"type": "index", "value": 1},              # %max_splits
            {"type": "index", "value": 1},              # %max_blocks
            {"type": "index", "value": 0},              # %kv_origin (offset arg = i64 slot)
            {"type": "buffer", "role": "input", "file": "spans.raw"},
            {"type": "buffer", "role": "input", "file": "rows.raw"},
            {"type": "buffer", "role": "input", "file": "state.raw"},
            {"type": "buffer", "role": "input", "file": "q.raw"},
            {"type": "buffer", "role": "input", "file": "r.raw"},
            {"type": "buffer", "role": "input", "file": "k_act.raw"},
            {"type": "buffer", "role": "input", "file": "v_act.raw"},
            {"type": "buffer", "role": "input", "file": "rel_bias.raw"},
            {"type": "buffer", "role": "input", "file": "sink.raw"},
            {"type": "buffer", "role": "input", "file": "gate.raw"},
            {"type": "buffer", "role": "output", "file": "out.raw",
             "size_bytes": CAP * 3072 * 4, "init": 0xAA},
            {"type": "buffer", "role": "output", "file": "partial.raw",
             "size_bytes": int(1 * QHEADS * 1 * 136) * 4, "init": 0xAA},
        ],
        "_state_bytes": state_bytes,
    }


def main():
    check_only = "--check" in sys.argv[1:]
    o = load_oracle()
    k_act, v_act = activations(o)
    page_fp8 = fp8_page(o, k_act, v_act)
    f16_bytes, _ = f16_page(page_fp8, o)
    common = other_inputs()
    common["k_act.raw"] = k_act.tobytes()
    common["v_act.raw"] = v_act.tobytes()

    built = {}
    for name, state, hsaco in (("r-fp8-global", page_fp8.tobytes(), HSACO_PATCHED),
                               ("r-f16-global", f16_bytes, HSACO_PRISTINE)):
        wd = os.path.join(HERE, name)
        if check_only and not os.path.isdir(wd):
            print(f"MISSING {wd}")
            continue
        os.makedirs(wd, exist_ok=True)
        # stale copy-backs removed so a missing write is detectable
        for f in ("out.raw", "partial.raw"):
            p = os.path.join(wd, f)
            if os.path.exists(p):
                os.remove(p)
        sp = spec("inkling_attn_tile.hsaco", len(state))
        sb = sp.pop("_state_bytes")
        open(os.path.join(wd, "spec.json"), "w").write(json.dumps(sp, indent=1))
        if not check_only:
            open(os.path.join(wd, "state.raw"), "wb").write(state)
            for fn, blob in common.items():
                open(os.path.join(wd, fn), "wb").write(blob)
            shutil.copy(hsaco, os.path.join(wd, "inkling_attn_tile.hsaco"))
        built[name] = {
            "hsaco_src": hsaco,
            "hsaco_sha256": sha(os.path.join(wd, "inkling_attn_tile.hsaco")),
            "state_bytes": sb,
            "inputs": {fn: sha(os.path.join(wd, fn)) for fn in
                       sorted(["state.raw", "q.raw", "r.raw", "k_act.raw", "v_act.raw",
                               "rel_bias.raw", "sink.raw", "gate.raw", "spans.raw",
                               "rows.raw"])},
        }
    doc = {"generated_by": "gen_reader_inputs.py", "seed": SEED, "cap_in": CAP,
           "span": {"count": 1, "first": 0, "len": CAP, "pos": SPAN_POS, "row": 0,
                    "slot": 0},
           "grid": [1, QHEADS, 1], "block": [128, 1, 1],
           "hsacos": {"patched": sha(HSACO_PATCHED), "pristine": sha(HSACO_PRISTINE)},
           "w4c_writer_state_sha256": sha(W4C_STATE) if os.path.isfile(W4C_STATE) else None,
           "local_expected_fp8_page_sha256": hashlib.sha256(page_fp8.tobytes()).hexdigest(),
           "dirs": built}
    if not check_only:
        with open(os.path.join(HERE, "fixtures.json"), "w") as fh:
            json.dump(doc, fh, indent=1)
            fh.write("\n")
    print(json.dumps(doc, indent=1))


if __name__ == "__main__":
    main()
