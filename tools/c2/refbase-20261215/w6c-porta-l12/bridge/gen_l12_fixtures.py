#!/usr/bin/env python3
"""Lane W6-C (halogen) — Port A L1.2 fixture/spec generator for `inkling_attn_tile`.

W5-C ran the reader on ONE fixture: mode 0 (prefill), 1 span, 1 tile, 8 tokens, page 0,
kv_origin 0 (`../w5c-porta-l1b/bridge/`). Its READER-L1.md §6 lists what that left unrun: the
decode/split arm (mode 1), a non-zero kv_origin, and multi-tile grids. This generator builds the
work dirs that close those, in the same differential style W5-C used (patched fp8 reader vs
pristine f16 reader on one logical fixture, so any delta can only be the port — no new oracle
needed):

  d1-fp8 / d1-f16   mode 1 (decode), ONE span {first 0, len 1, pos 8}, 1 block, kv_origin 0,
                    grid [1,8,1] — the decode/split arm, minimal. Every input except spans.raw
                    is byte-copied from W5-C's r-fp8-global / r-f16-global (state.raw sha
                    3b418cce… / 615f5610…), so this arm differs from W5-C's PASSing prefill arm
                    only in `mode`, `spans.raw` and the grid.
  d2-fp8 / d2-f16   mode 1, ONE span {first 0, len 1, pos 64} — the context covers TWO 64-token
                    pages (blocks 0 and 1) → split_blocks 1, max_splits 2, grid [1,8,2]: wg_z=0
                    folds block 0, wg_z=1 folds block 1, each writing its own partial slot.
                    Also the non-zero-kv_origin arm: kv_origin 131072 (fp8) / 262144 (f16) with
                    page map {0,1}. Fresh self-consistent 64-token context (seed 20261216): the
                    fp8 page IS encode(k_act, v_act) and the f16 page IS decode(that fp8 page),
                    so every visible key holds the same value in both arms with no 0xFF/NaN rows.
                    The 131072 B before kv_origin are filled with e4m3 0x38 (+1.0): if the
                    patched arm dropped the `+ kv_origin` term it would read +1.0 and diverge.
  d2b-fp8 / d2b-f16 the d2 geometry launched the way @inkling_hook_attn would for a global
                    layer with context 128 (max_blocks 2 → max_splits = min((2+1)/1, 64) = 3):
                    grid [1,8,3]. nblocks is 2, so wg_z=2 has has_work == false and its partial
                    slot must stay at the 0xAA init in both arms.
  d3-fp8 / d3-f16   mode 1, TWO spans (span_cap 2 → grid [2,8,1]) — the multi-`x` decode grid.
                    rows.raw holds 2 row records + 2 page maps (both rows → page 0); the other
                    inputs are copied from W5-C.
  p2-fp8 / p2-f16   mode 0 (prefill) with 24 tokens → tiles = ceil(24/16) = 2 → grid [2,24,1]:
                    tile 1 has 8 valid query rows and 8 masked rows (the masked-tail path W5-C
                    listed as untested) AND a non-zero kv_origin on the prefill arm.
  *-fp8-mut         patched arm repeated with ONE fp8 code changed (the K byte of token 0, KV
                    head 0). Sensitivity control: a bit-identical pair can still be vacuous, so
                    the mutated run must differ, and only in the slots that byte can reach
                    (GQA 3:1 → query heads {0,1,2} of that KV head; on d2 only the partial slot
                    of the split that reads that page).

Layout facts the fixtures are built from (read off the sources, not guessed):
  patched  w2d-porta-impl/tmp_ref/program/kernel/attn/attn_tile.loom
    launch sig (:211)  7 x index, 1 x offset (kv_origin), 12 x buffer (10 in, 2 out)
    page 131072 B (:236), KV-head stride 16384 B (:233), K sub-block +0 / V sub-block +8192 B
    (:234), sub-block view 8192 x f8E4M3 (:43)
    global=1 addressing  addr = kv_origin + page*131072 + kvh*16384 + kind*8192 + row*128 + col
    rows table          5 x i64 per row, field[4] = byte offset of that row's page map, which is
                        `max_blocks` x i32 page indices (program/storage.loom:85-104)
    grid recipe         program/dispatch/hooks_attn.loom @inkling_hook_attn:
                        mode 0 → grid [ceil(cap/16) (+ span_cap), 24, 1]     grid_x = tile index
                        mode 1 → grid [span_cap, 8, max_splits]              grid_x = span index,
                                   grid_y = KV head, grid_z = split; the 3 query heads of that
                                   KV head are handled inside the workgroup (@inkling_attn_row:
                                   decode_head = min(kvh*3 + r, 23), valid only for r < 3)
    mode 1 requires the span record's len == 1 (`%dc_single`), reads keys < pos0 from the cache
    and keys >= pos0 from k_act/v_act, and writes `partial` (never `out`).
  pristine w2d-porta-impl/tmp_ref_ref/program/kernel/attn/attn_tile.loom — the whole diff vs the
    patched file is `view<8192xf16>` + `vector.load → vector<8xf16>` where the port has
    f8E4M3 + `vector.extf`, and the three size constants 32768/16384/262144 vs 16384/8192/131072
    — exactly the 2× per-element doubling. Hence the f16 arm's cache for the same logical KV is
    exactly "f16 element i == fp8_e4m3_decode(fp8 byte i)" and its kv_origin must be 2× the fp8
    arm's; that identity is what the non-zero-origin fixtures put under test.

Usage:
  python3 gen_l12_fixtures.py             # build every work dir + bridge/fixtures.json
  python3 gen_l12_fixtures.py --check     # re-hash existing dirs, print the cross-check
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
ROOT = os.path.dirname(HERE)                              # w6c-porta-l12/
REFBASE = os.path.dirname(ROOT)                           # refbase-20261215/
W2D = os.path.join(REFBASE, "w2d-porta-impl")
W4C = os.path.join(REFBASE, "w4c-porta-l1")
W5C = os.path.join(REFBASE, "w5c-porta-l1b")

KVMLP = 8                       # @inkling.kv_heads
QHEADS = 24                     # @inkling.heads
DIM = 128                       # @inkling.head_dim
PAGE_FP8 = 131072               # patched page_bytes  (64 tok x 8 heads x 2 kinds x 1 B)
PRE_ORIGIN_CODE = 0x38          # e4m3 +1.0 filler for the region before kv_origin
PARTIAL_PER_HEAD_SPLIT = 136    # attn_tile.loom %c136: [max, sum, 128 dims, 6 pad]
SHARE = 3                       # query heads per KV head (attn_tile.loom %c3, 24/8)

HSACO = {"fp8": os.path.join(W2D, "build/tmp_ref/inkling_attn_tile.hsaco"),
         "f16": os.path.join(W2D, "build/tmp_ref_ref/inkling_attn_tile.hsaco")}


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def load_oracle():
    """The measured e4m3 encode/decode pair from W4-C's oracle module."""
    spec = importlib.util.spec_from_file_location("w4c_oracle",
                                                  os.path.join(W4C, "oracle/oracle.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def token_set(n_tokens, seed, o):
    """n_tokens K/V rows (8 heads x 128 dims) with the model's preconditions — K rows
    norm-clipped at 22.627, V rows unit-RMS — the construction W4-C/W5-C used."""
    rng = np.random.default_rng(seed)
    k = np.empty((n_tokens, KVMLP * DIM), np.float16)
    v = np.empty((n_tokens, KVMLP * DIM), np.float16)
    for t in range(n_tokens):
        g = rng.standard_normal((KVMLP, DIM))
        k[t] = o.f16_to_f64(g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True) / 22.627,
                                           1.0)).reshape(-1).astype(np.float16)
        gv = rng.standard_normal((KVMLP, DIM))
        v[t] = o.f16_to_f64(gv / np.linalg.norm(gv, axis=-1, keepdims=True)) \
            .reshape(-1).astype(np.float16)
    return k, v


def fp8_page(k_act, v_act, o):
    """One patched-layout page holding len(k_act) tokens: the code block for
    (token t, kind, head h) starts at t*128 + h*16384 + kind*8192. Unused rows keep the 0xFF
    init the writer leaves behind (e4m3 NaN), which the kernel must mask rather than feed the
    mma — that is the "masked probabilities never meet stale data" path."""
    page = np.full(PAGE_FP8, 0xFF, np.uint8)
    for t in range(k_act.shape[0]):
        for kind in range(2):
            arr = k_act[t] if kind == 0 else v_act[t]
            codes = o.fp8_e4m3_encode_rne(arr.astype(np.float32).astype(np.float64))
            for h in range(KVMLP):
                at = t * 128 + h * 16384 + kind * 8192
                page[at:at + DIM] = codes[h * DIM:(h + 1) * DIM]
    return page


def f16_image(fp8_bytes, o):
    """Reference (f16) layout of the same cache: f16 element i == fp8_e4m3_decode(byte i)
    (the f16 sub-block is the fp8 sub-block scaled 1:1 by element size)."""
    codes = np.frombuffer(fp8_bytes, np.uint8) if isinstance(fp8_bytes, (bytes, bytearray)) \
        else np.asarray(fp8_bytes, np.uint8)
    lut = np.array([o.fp8_e4m3_decode(c) for c in range(256)], np.float64)
    return lut[codes].astype(np.float16).tobytes()


def query_buffers(k_act, v_act, seed):
    """q/r/sink/gate/rel_bias (+ k_act/v_act) for the fixture's query rows. Seeded, and
    byte-identical in both arms — the activation side is f16 in both binaries."""
    n = k_act.shape[0]
    rng = np.random.default_rng(seed)
    return {
        "q.raw": rng.standard_normal((n, 3072)).astype(np.float32).tobytes(),
        "r.raw": rng.standard_normal((n, 384)).astype(np.float32).tobytes(),
        "sink.raw": rng.standard_normal((n, QHEADS)).astype(np.float32).tobytes(),
        "gate.raw": rng.standard_normal((n, 3072)).astype(np.float32).tobytes(),
        "rel_bias.raw": (rng.standard_normal((1024, 16)) / 8.0).astype(np.float32).tobytes(),
        "k_act.raw": k_act.tobytes(),
        "v_act.raw": v_act.tobytes(),
    }


def spans_blob(records, live_tokens):
    """Spans table: 4 x i32 header {count, live_tokens, -, -} then one 8-word record per span
    {first, len, -, -, wlo, whi, pos, row} (lib/inkling/attn_common.loom:1-48).
    records = [(first, len, slot_lo, slot_hi, pos, row), ...]."""
    words = [len(records), live_tokens, 0, 0]
    for (first, length, wlo, whi, pos, row) in records:
        words += [first, length, 0, 0, wlo, whi, pos, row]
    return struct.pack(f"<{len(words)}I", *words)


def rows_blob(page_maps):
    """The `rows` buffer: 5 x i64 per row record with field[4] = the byte offset of that row's
    page map (program/storage.loom:85-104), then the per-row maps (max_blocks x i32 page
    indices). page_maps = [[page indices for row 0], [row 1], ...]."""
    records, maps = b"", b""
    off = len(page_maps) * 40                      # origin_bytes = row_count * 40
    for m in page_maps:
        records += struct.pack("<5Q", 0, 0, 0, 0, off)
        maps += struct.pack(f"<{len(m)}I", *m)
        off += 4 * len(m)
    return records + maps


def build_configs(o):
    """Every fixture this lane runs, as {name: config}."""
    w5c_fp8 = os.path.join(W5C, "bridge/r-fp8-global")
    w5c_f16 = os.path.join(W5C, "bridge/r-f16-global")
    w5c_inputs = {n: read(os.path.join(w5c_fp8, n))
                  for n in ("q.raw", "r.raw", "k_act.raw", "v_act.raw", "rel_bias.raw",
                            "gate.raw", "sink.raw")}
    w5c_state = {"fp8": read(f"{w5c_fp8}/state.raw"), "f16": read(f"{w5c_f16}/state.raw")}
    cfgs = {}

    # d1 — mode 1, one span {first 0, len 1, pos 8}, one block, kv_origin 0.
    cfgs["d1"] = dict(
        desc="mode 1 (decode/split), 1 span {first 0, len 1, pos 8}, 1 block, kv_origin 0, "
             "grid [1,8,1]. All inputs byte-copied from w5c r-fp8-global/r-f16-global except "
             "spans.raw (len 8 -> 1), so it differs from W5-C's PASSing prefill arm only in "
             "mode, spans and grid.",
        mode=1, cap=8, span_cap=1, grid=[1, KVMLP, 1], max_blocks=1, split_blocks=1,
        max_splits=1,
        spans=spans_blob([(0, 1, 0, 0, 8, 0)], live_tokens=8),
        rows=read(f"{w5c_fp8}/rows.raw"),
        kv_origin={"fp8": 0, "f16": 0},
        state=w5c_state,
        inputs=w5c_inputs,
        mutate_at=0,
        control={"expect_slots": [f"span0/head{h}/split0" for h in range(SHARE)],
                 "why": "the mutated byte is key 0's K for kv head 0; in mode 1 the three query "
                        "heads that share kv head 0 (attn_tile.loom %decode_head0 = kvh*3 + r) "
                        "are the only ones that read it"},
        provenance={"copied_from": [f"{W5C}/bridge/r-fp8-global", f"{W5C}/bridge/r-f16-global"],
                    "w5c_fixtures": f"{W5C}/bridge/fixtures.json",
                    "w5c_state_sha": {"fp8": sha(f"{w5c_fp8}/state.raw"),
                                      "f16": sha(f"{w5c_f16}/state.raw")}})

    # d2 — mode 1, span at pos 64 -> two pages -> two splits, non-zero kv_origin.
    k, v = token_set(64, 20261216, o)
    page0 = fp8_page(k, v, o).tobytes()                    # keys 0..63
    page1 = fp8_page(k[:1], v[:1], o).tobytes()            # key 64 (the span's own token)
    blob = bytes([PRE_ORIGIN_CODE]) * PAGE_FP8 + page0 + page1
    d2 = dict(
        desc="mode 1, span {first 0, len 1, pos 64}: the context sits on 2 pages -> nblocks 2 "
             "-> split_blocks 1 / max_splits 2 / grid [1,8,2] (each z-workgroup folds one block "
             "into its own partial slot). Non-zero kv_origin 131072 (fp8) / 262144 (f16) with "
             "page map {0,1}. Fresh self-consistent context (seed 20261216): the fp8 page IS "
             "encode(k_act,v_act) and the f16 page IS decode(that fp8 page), so the visible keys "
             "carry no 0xFF/NaN rows. The 131072 B before kv_origin hold e4m3 0x38 (+1.0): "
             "dropping the +kv_origin term would read +1.0 and break bit-identity.",
        mode=1, cap=64, span_cap=1, grid=[1, KVMLP, 2], max_blocks=2, split_blocks=1,
        max_splits=2,
        spans=spans_blob([(0, 1, 0, 0, 64, 0)], live_tokens=8),
        rows=rows_blob([[0, 1]]),
        kv_origin={"fp8": 131072, "f16": 262144},
        state={"fp8": blob, "f16": f16_image(blob, o)},
        inputs=query_buffers(k, v, 20261217),
        mutate_at=131072,
        control={"expect_slots": [f"span0/head{h}/split0" for h in range(SHARE)],
                 "why": "the byte sits in page 0, which only split 0 reads (split_blocks 1 -> "
                        "wg z=0 owns block 0), and only the 3 query heads of kv head 0 read "
                        "kv head 0's K"},
        provenance={"context_seed": 20261216, "acts_seed": 20261217,
                    "note": "cap 64: the fixture's query set IS the cached context set"})
    cfgs["d2"] = d2

    # d2b — the same fixture launched the way @inkling_hook_attn does (max_splits 3, one empty).
    cfgs["d2b"] = dict(d2,
                       desc="d2's fixture with the exact hook recipe for a global layer with "
                            "context 128 (max_blocks 2 -> max_splits = min((2+1)/1, 64) = 3): "
                            "grid [1,8,3]. nblocks is 2, so wg_z=2 has has_work == false and its "
                            "partial slot must stay at the 0xAA init in both arms.",
                       grid=[1, KVMLP, 3], max_splits=3,
                       provenance=dict(d2["provenance"],
                                       note="grid_z 3, of which 2 have work (nblocks 2)"))

    # d3 — mode 1, two spans (the multi-x decode grid).
    cfgs["d3"] = dict(
        desc="mode 1, 2 spans {first 0, len 1, pos 8, row 0} and {first 1, len 1, pos 8, row 1} "
             "-> grid [2,8,1] (the multi-span decode launch). rows.raw = 2 row records + 2 page "
             "maps, both rows -> page 0 (the shared 8-token cache); other inputs copied from "
             "W5-C. Span 1's own K comes from k_act row 1 (the cache row 8 byte is 0xFF and is "
             "superseded by the activation, as the kernel specifies for keys >= pos0).",
        mode=1, cap=8, span_cap=2, grid=[2, KVMLP, 1], max_blocks=1, split_blocks=1,
        max_splits=1,
        spans=spans_blob([(0, 1, 0, 0, 8, 0), (1, 1, 0, 0, 8, 1)], live_tokens=8),
        rows=rows_blob([[0], [0]]),
        kv_origin={"fp8": 0, "f16": 0},
        state=w5c_state,
        inputs=w5c_inputs,
        mutate_at=0,
        control={"expect_slots": [f"span{s_}/head{h}/split0"
                                  for s_ in range(2) for h in range(SHARE)],
                 "why": "key 0 is in both spans' contexts, so the byte reaches the 3 query "
                        "heads of kv head 0 in span 0 and in span 1 (6 slots of the 48)"},
        provenance={"copied_from": [f"{W5C}/bridge/r-fp8-global", f"{W5C}/bridge/r-f16-global"]})

    # p2 — mode 0 (prefill), 24 tokens -> 2 tiles (masked tail), non-zero kv_origin.
    p2_inputs, p2_page, p2_match = p2_acts(o)
    blob24 = bytes([PRE_ORIGIN_CODE]) * PAGE_FP8 + p2_page.tobytes()
    cfgs["p2"] = dict(
        desc="mode 0 (prefill), span {first 0, len 24, pos 8} -> tiles = ceil(24/16) = 2 -> "
             "grid [2,24,1]: tile 1 has 8 valid query rows + 8 masked rows (the masked-tail "
             "path W5-C listed as untested) and a non-zero kv_origin 131072 (fp8) / 262144 "
             "(f16) with page map {0}. Its first 8 query rows and the K/V of cached rows 0..7 "
             "are byte-copied from w5c r-fp8-global, so out rows 0..7 must reproduce W5-C's "
             "r-fp8-global out rows 0..7 (causality: the 16 extra tokens sit at positions "
             "9..24 and cannot affect the first 8 queries).",
        mode=0, cap=24, span_cap=1, grid=[2, QHEADS, 1], max_blocks=1, split_blocks=1,
        max_splits=1,
        spans=spans_blob([(0, 24, 0, 0, 8, 0)], live_tokens=24),
        rows=rows_blob([[0]]),
        kv_origin={"fp8": 131072, "f16": 262144},
        state={"fp8": blob24, "f16": f16_image(blob24, o)},
        inputs=p2_inputs,
        mutate_at=131072,
        control={"expect_heads": [h for h in range(QHEADS) if h // SHARE == 0],
                 "expect_rows": list(range(24)),
                 "why": "attn_tile.loom:270 %head_div = wg_y/3 -> the byte reaches only the 3 "
                        "query heads of kv head 0; and for a global layer attn_tile.loom:299 "
                        "%kmin = select(%is_global, 0, %lo_shift) = 0, so every workgroup's key "
                        "range starts at key 0 regardless of tile — hence all 24 rows, not the "
                        "16 rows of tile 0 (the first prediction said rows 0..15; the run and "
                        "the source agree on rows 0..23)"},
        provenance={"copied_from": f"{W5C}/bridge/r-fp8-global (q/r/sink/gate/rel_bias rows "
                                 "0..7, cache rows 0..7)",
                    "extra_rows_seed": 20261218,
                    "w5c_cache_row_bytes_match": p2_match})
    return cfgs


def p2_acts(o):
    """p2's activation set = W5-C's 8 token rows plus 16 new ones, so the fixture's first 8
    query rows are the *same* queries over the *same* 8 cached keys W5-C ran. Causality then
    makes out rows 0..7 of p2 a predicted copy of W5-C's r-fp8-global out rows 0..7 — a second,
    independent check that the 2-tile launch does not corrupt tile 0's rows. The cache page is
    rebuilt from these activations, so the fp8/f16 pair stays self-consistent."""
    w5c_fp8 = os.path.join(W5C, "bridge/r-fp8-global")
    k_w5c = np.frombuffer(read(f"{w5c_fp8}/k_act.raw"), np.float16).reshape(8, KVMLP * DIM)
    v_w5c = np.frombuffer(read(f"{w5c_fp8}/v_act.raw"), np.float16).reshape(8, KVMLP * DIM)
    k_new, v_new = token_set(16, 20261218, o)
    k24, v24 = np.vstack([k_w5c, k_new]), np.vstack([v_w5c, v_new])
    rng = np.random.default_rng(20261219)
    f32 = lambda rows, width: np.vstack([np.frombuffer(rows, np.float32).reshape(-1, width),
                                         rng.standard_normal((16, width)).astype(np.float32)])
    inputs = {
        "q.raw": f32(read(f"{w5c_fp8}/q.raw"), 3072).tobytes(),
        "r.raw": f32(read(f"{w5c_fp8}/r.raw"), 384).tobytes(),
        "sink.raw": f32(read(f"{w5c_fp8}/sink.raw"), QHEADS).tobytes(),
        "gate.raw": f32(read(f"{w5c_fp8}/gate.raw"), 3072).tobytes(),
        "rel_bias.raw": read(f"{w5c_fp8}/rel_bias.raw"),
        "k_act.raw": k24.tobytes(),
        "v_act.raw": v24.tobytes(),
    }
    page = fp8_page(k24, v24, o)
    # Cross-check against W5-C's page: the K/V bytes of rows 0..7 must be byte-identical.
    w5c_page = read(f"{w5c_fp8}/state.raw")
    match = all(bytes(page[t * 128 + h * 16384 + kind * 8192:
                            t * 128 + h * 16384 + kind * 8192 + 128])
                == w5c_page[t * 128 + h * 16384 + kind * 8192:
                            t * 128 + h * 16384 + kind * 8192 + 128]
                for t in range(8) for h in range(KVMLP) for kind in range(2))
    return inputs, page, match


def blobs(cfg):
    """Every input file of a work dir except state.raw, as {name: bytes}."""
    return {"spans.raw": cfg["spans"], "rows.raw": cfg["rows"], **cfg["inputs"]}


def materialise(name, arm, cfg, check_only):
    """Write one work dir for one arm ('fp8' | 'f16' | 'fp8-mut'); return its file sha map."""
    wd = os.path.join(HERE, name)
    kind = "fp8" if arm.startswith("fp8") else "f16"
    state = cfg["state"][kind]
    if arm.endswith("mut"):
        sb = bytearray(state)
        at = cfg["mutate_at"]
        sb[at] = 0x38 if sb[at] != 0x38 else 0x3E
        state = bytes(sb)
    if check_only:
        if not os.path.isdir(wd):
            return wd, {"MISSING": True}
    else:
        os.makedirs(wd, exist_ok=True)
        for f in ("out.raw", "partial.raw"):                 # stale copy-backs removed
            p = os.path.join(wd, f)
            if os.path.exists(p):
                os.remove(p)
        args = [{"type": "index", "value": int(v)} for v in
                (cfg["cap"], cfg["span_cap"], cfg["mode"], 1, cfg["split_blocks"],
                 cfg["max_splits"], cfg["max_blocks"], cfg["kv_origin"][kind])]
        args += [{"type": "buffer", "role": "input", "file": f}
                 for f in ("spans.raw", "rows.raw", "state.raw", "q.raw", "r.raw", "k_act.raw",
                           "v_act.raw", "rel_bias.raw", "sink.raw", "gate.raw")]
        args += [{"type": "buffer", "role": "output", "file": "out.raw",
                  "size_bytes": cfg["cap"] * 3072 * 4, "init": 0xAA},
                 {"type": "buffer", "role": "output", "file": "partial.raw",
                  "size_bytes": cfg["span_cap"] * QHEADS * cfg["max_splits"]
                  * PARTIAL_PER_HEAD_SPLIT * 4, "init": 0xAA}]
        sp = {"hsaco": "inkling_attn_tile.hsaco", "kernel": "inkling_attn_tile",
              "grid": list(cfg["grid"]), "block": [128, 1, 1], "args": args}
        open(os.path.join(wd, "spec.json"), "w").write(json.dumps(sp, indent=1) + "\n")
        open(os.path.join(wd, "state.raw"), "wb").write(state)
        for fn, blob in sorted(blobs(cfg).items()):
            open(os.path.join(wd, fn), "wb").write(blob)
        shutil.copy(HSACO[kind], os.path.join(wd, "inkling_attn_tile.hsaco"))
    files = ["spec.json", "inkling_attn_tile.hsaco", "state.raw"] + sorted(blobs(cfg))
    out = {f: sha(os.path.join(wd, f)) for f in files}
    out["_state_bytes"] = len(state)
    return wd, out


def main():
    check_only = "--check" in sys.argv[1:]
    cfgs = build_configs(load_oracle())
    dirs = {}
    for cfg_name, cfg in cfgs.items():
        arms = ["fp8", "f16"] + ([] if cfg_name == "d2b" else ["fp8-mut"])
        for arm in arms:
            name = f"{cfg_name}-{arm}" if arm != "f16" else f"{cfg_name}-f16"
            wd, info = materialise(name, arm, cfg, check_only)
            dirs[name] = dict(config=cfg_name, arm=arm, **info)
    doc = {"generated_by": "gen_l12_fixtures.py", "lane": "W6-C (halogen) Port A L1.2",
           "date": "2026-12-15",
           "hsacos": {k: (sha(v) if os.path.isfile(v) else "MISSING") for k, v in HSACO.items()},
           "hsaco_sources": HSACO,
           "w2d_build_records": {"tmp_ref": f"{W2D}/build/tmp_ref/build.json",
                                 "tmp_ref_ref": f"{W2D}/build/tmp_ref_ref/build.json"},
           "configs": {k: {kk: vv for kk, vv in v.items()
                           if kk not in ("state", "inputs", "spans", "rows")} |
                       {"spans_sha256": hashlib.sha256(v["spans"]).hexdigest(),
                        "rows_sha256": hashlib.sha256(v["rows"]).hexdigest(),
                        "inputs_sha256": {n: hashlib.sha256(b).hexdigest()
                                          for n, b in sorted(v["inputs"].items())}}
                       for k, v in cfgs.items()},
           "dirs": dirs}
    if not check_only:
        with open(os.path.join(HERE, "fixtures.json"), "w") as fh:
            json.dump(doc, fh, indent=1)
            fh.write("\n")
    print(json.dumps(doc, indent=1))


if __name__ == "__main__":
    main()
