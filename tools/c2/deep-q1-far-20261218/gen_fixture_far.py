#!/usr/bin/env python3
"""FAR-dominated shape-correct fixture for g_ink_attn_split_span_q1 (deep-context census F1).

Campaign deep-q1-far-20261218. Derived from, and layout-identical to,
kvint8-apu-port-20261217/work/l1-reader/gen_fixture_q1.py (R8 fixture) and the
deployed program out/llm.int8so.loom sha 7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
(scale-out variant; q1 body snapshot work/opt2/q1_body.txt lines 95-265 is the
BASE arm -- the scale-out arm differs only in dequant arithmetic, not addressing).

Geometry (verified against the kernel body, q1_body.txt):
  tokens=1, spans=1, layer=0, length=1, start=8191, row=0, first=0
  pool=8192, blocks=512  -> positions 0..8191, max slot 8191 < pool.
  pos_0 = start + cb = 8191 (cb=0, length=1)
  nk_min = 8192, nk7 = 8199, s_need = 1024 -> s_eff = min(1024,64) = 64
  n_pages = 8191//16 + 1 = 512
  pg_num  = 512 + 64 - 1 = 575, pg_chunk = 575//64 = 8
  pg0 = 8*sp, pg1 = 8*sp + 8  (sp 0..63; all active: sp < s_eff and pg0 < pg1)
  has_far: 8191 >= 1024 -> p0_m_ext = 7167, p0_p1 = 7168, far_pg_end = 448
    sp 0..55: far_hi = pg1 -> FAR [8sp, 8sp+8), NEAR empty   (56 splits x 8 = 448 FAR pages)
    sp 56..63: far_hi = pg0 -> FAR empty, NEAR [8sp, 8sp+8)  (8 splits x 8 = 64 NEAR pages)
  => 448/512 = 87.5% of page-visits are the FAR loop (R8 fixture: 1/66 = 1.5%).
  NEAR pages 448..511 = positions 7168..8191 = exactly the rel_bias window
  (dist = 8191 - pos < 1024), so NEAR exercises mask+bias, FAR exercises neither.

Arena layout (layer 0, identity page map; same addressers as the reader lane):
  K codes: page p at p*16384;  V codes at pool*1024 + p*16384
    (== codes (plane*pool + pos)*1024, 1024 B/position, 16 positions/page)
    page view <8x2x8x16x8xi8>[si,hf,kh,c,e], pos = 2*si+hf, dim = c*8+e
  scale side arena at SCB2 = pool*16384:
    K scales page p at SCB2 + p*1024;  V scales at SCB2 + pool*64 + p*1024
    (== scales pool*16384 + plane*pool*64 + pos*64, 64 B/position/page)
    page view <16x8x4xf16>[pos,kh,blk], blk = dim//32
  arena bytes = SCB2 + 2*pool*64 = 135,266,304 (129.0 MiB; codes end at 16 MiB,
  scales start at 128 MiB -> no alias; only physical pages 0..511 are addressed).

Bounded-score design (inherited from R8, keeps the oracle assert and the
no-re-trigger FAR path deterministic):
  codes ~ integers [-2,2];  scale_int(p,t,kh,b) = 8 + ((kh*4+b) + 33*t + 17*p) % 24
  => scale = k/512, k in [8,31];  code*scale = (code*k)/512 with |code*k| <= 62:
  an exact f16 value (<= 6 significant bits, power-of-two denominator), so the
  f16-multiply (base arm) and post-dot f32 (scale-out arm) decodes are both
  EXACT here and one f64 oracle serves both.
  |k| <= 2*31/512 = 0.1211; |q8| <= 0.12752; |dot| <= 128*0.12752*0.1211 = 1.98;
  |bias| <= 16*1.4427*0.005 = 0.116  =>  |score| <= ~2.1, FAR tau=8.0 trigger
  margin >= 8 - 2*2.1 = 3.8 after block 0 (never re-triggers; oracle asserts).

Deterministic: numpy default_rng(20261218), fixed call order.
Usage: python3 gen_fixture_far.py <rundir> <hsaco_abspath>
"""
import hashlib
import json
import os
import struct
import sys

import numpy as np

TOKENS, SPANS, LAYER = 1, 1, 0
LENGTH, START, ROW, FIRST = 1, 8191, 0, 0
POOL, BLOCKS = 8192, 512
SEED = 20261218

SCB2 = POOL * 16384                       # 134,217,728
VPLANE_OFF = POOL * 1024                  # 8,388,608
VSCALE_OFF = POOL * 64                    # 524,288
NPAGES = BLOCKS                           # 512, identity map
CODE_PAGE = lambda p, plane: (VPLANE_OFF if plane else 0) + p * 16384
SCALE_PAGE = lambda p, plane: SCB2 + (VSCALE_OFF if plane else 0) + p * 1024
ARENA_INT8_BYTES = SCALE_PAGE(NPAGES - 1, 1) + 1024        # 135,266,304
QSCALE = np.float32(0.12751743082459868)


def scale_int(p, t, kh, b):
    return 8 + ((kh * 4 + b) + 33 * t + 17 * p) % 24


def geometry():
    """Fail-closed re-derivation of the FAR/NEAR split from the kernel formulas."""
    nk_min = START + 1
    nk7 = nk_min + 7
    s_eff = min(64, nk7 // 8)
    n_pages = START // 16 + 1
    pg_num = n_pages + s_eff - 1
    pg_chunk = pg_num // s_eff
    far_pg_end = (START - 1024 + 1) // 16 if START >= 1024 else 0
    far_pages = near_pages = 0
    far_splits = 0
    for sp in range(64):
        pg0 = min(sp * pg_chunk, n_pages)
        pg1 = min(pg0 + pg_chunk, n_pages)
        active = sp < s_eff and pg0 < pg1
        assert active, f"sp {sp} unexpectedly inactive"
        far_hi = max(pg0, min(pg1, far_pg_end))
        far_pages += far_hi - pg0
        near_pages += pg1 - far_hi
        far_splits += 1 if far_hi > pg0 else 0
    return dict(s_eff=s_eff, n_pages=n_pages, pg_chunk=pg_chunk,
                far_pg_end=far_pg_end, far_pages=far_pages,
                near_pages=near_pages, far_splits=far_splits,
                all_active=True)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return sha(path)


def main():
    rundir, hsaco = sys.argv[1], sys.argv[2]
    assert os.path.isabs(rundir) and os.path.isabs(hsaco)
    os.makedirs(rundir, exist_ok=True)
    g = geometry()
    assert (g["n_pages"], g["s_eff"], g["pg_chunk"]) == (512, 64, 8)
    assert g["far_pages"] == 448 and g["near_pages"] == 64 and g["far_splits"] == 56
    assert SCALE_PAGE(NPAGES - 1, 1) + 1024 == ARENA_INT8_BYTES
    assert SCB2 >= 2 * POOL * 1024, "code region aliases scale side arena"
    assert ARENA_INT8_BYTES == 135_266_304
    print("geometry:", json.dumps(g))

    rng = np.random.default_rng(SEED)
    # ---- shared inputs (identical shapes to the reader lane) -----------
    q = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 16, 8)).astype(np.float32)
    r = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 16)).astype(np.float32)
    rb = rng.uniform(-0.005, 0.005, size=(1024, 16)).astype(np.float32)
    metadata = struct.pack("<4i", 1, 0, 0, 0) + struct.pack(
        "<9i", LENGTH, START, 0, ROW, FIRST, 0, 0, 0, 0)
    assert len(metadata) == 52
    origins = struct.pack("<5q", 0, 0, 0, 0, 40) + struct.pack("<512i", *range(512))
    assert len(origins) == 40 + 512 * 4 == 2088

    # ---- int8 arena ----------------------------------------------------
    codes = rng.integers(-2, 3, size=(2, NPAGES, 16, 8, 128),
                         dtype=np.int16).astype(np.int8)
    arena = np.zeros(ARENA_INT8_BYTES, dtype=np.uint8)
    for p in range(2):
        for t in range(NPAGES):
            base = CODE_PAGE(t, p)
            pg = arena[base:base + 16384].view(np.int8).reshape(8, 2, 8, 16, 8)
            pg[...] = codes[p, t].reshape(8, 2, 8, 16, 8)
            assert np.array_equal(pg, codes[p, t].reshape(8, 2, 8, 16, 8))
    # scales: vectorized scale_int over (page, kh, blk), broadcast over 16 pos
    t_idx = np.arange(NPAGES)[:, None, None]
    khb = (np.arange(8)[:, None] * 4 + np.arange(4)[None, :])[None, :, :]
    for p in range(2):
        vals = (8 + ((khb + 33 * t_idx + 17 * p) % 24)).astype(np.float16) / np.float16(512.0)
        page = np.broadcast_to(vals[:, None, :, :], (NPAGES, 16, 8, 4))
        for t in range(NPAGES):
            sbase = SCALE_PAGE(t, p)
            arena[sbase:sbase + 1024] = np.frombuffer(
                page[t].reshape(-1).tobytes(), dtype=np.uint8)
            got = np.frombuffer(arena[sbase:sbase + 1024].tobytes(), dtype="<f2")
            assert np.array_equal(got, page[t].reshape(-1)), (p, t)
    # exactness receipt: every code*scale cell is an exact f16 value
    sc = (np.arange(-2, 3)[:, None] * np.arange(8, 32)[None, :]).astype(np.float16) / np.float16(512.0)
    assert np.all(sc * 512.0 == np.round(sc * 512.0)), "code*scale not f16-exact"
    arena = arena.tobytes()
    print(f"arena bytes {len(arena)} (codes [0,{2*POOL*1024}), scales [{SCB2},{ARENA_INT8_BYTES}))")

    # ---- files + spec (absolute paths) ---------------------------------
    files = {}
    files["arena.raw"] = write(os.path.join(rundir, "arena.raw"), arena)
    files["metadata.raw"] = write(os.path.join(rundir, "metadata.raw"), metadata)
    files["origins.raw"] = write(os.path.join(rundir, "origins.raw"), origins)
    files["q_in.raw"] = write(os.path.join(rundir, "q_in.raw"), q.tobytes())
    files["r_in.raw"] = write(os.path.join(rundir, "r_in.raw"), r.tobytes())
    files["rel_bias.raw"] = write(os.path.join(rundir, "rel_bias.raw"), rb.tobytes())
    args = [
        {"type": "index", "value": TOKENS},
        {"type": "index", "value": SPANS},
        {"type": "index", "value": BLOCKS},
        {"type": "index", "value": POOL},
        {"type": "index", "value": LAYER},
    ]
    for name in ("metadata", "origins", "q_in", "r_in", "rel_bias", "arena"):
        args.append({"type": "buffer", "role": "input",
                     "file": os.path.join(rundir, name + ".raw"),
                     "size_bytes": os.path.getsize(os.path.join(rundir, name + ".raw"))})
    for name, nbytes in (("pm", TOKENS * 24 * 64 * 4), ("pl", TOKENS * 24 * 64 * 4),
                         ("po", TOKENS * 24 * 64 * 16 * 8 * 4)):
        args.append({"type": "buffer", "role": "output",
                     "file": os.path.join(rundir, name + ".raw"),
                     "size_bytes": nbytes, "init": 90})
    spec = {"hsaco": hsaco, "kernel": "g_ink_attn_split_span_q1",
            "grid": [SPANS, 8, 64], "block": [96, 1, 1], "args": args,
            "_meta": {"campaign": "deep-q1-far-20261218", "variant": "far512",
                      "arena_format": "int8+f16scales", "seed": SEED,
                      "geometry": g,
                      "pool": POOL, "blocks": BLOCKS, "tokens": TOKENS,
                      "spans": SPANS, "layer": LAYER, "length": LENGTH,
                      "start": START, "row": ROW, "first": FIRST,
                      "arena_bytes": ARENA_INT8_BYTES}}
    spec_path = os.path.join(rundir, "spec.json")
    with open(spec_path, "w") as f:
        json.dump(spec, f, indent=1)
    print("wrote", rundir)
    for k, v in files.items():
        print(f"  {k:16s} {v}")
    print(f"  spec.json        {sha(spec_path)}")


if __name__ == "__main__":
    main()