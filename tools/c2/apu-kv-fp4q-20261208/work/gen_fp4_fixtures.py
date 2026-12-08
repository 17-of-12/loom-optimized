#!/usr/bin/env python3
"""gen_fp4_fixtures.py -- FP4 KV quantizer fixtures for the L1 chain (lane A).

Emits, under fixtures/:
  PROGRAM.sha256          the pinned program the fixtures are stamped against
  shape.json              shape + geometry table + page map + slot map
  inputs/kv_inputs.npz    the shared pre-quantization KV tensor (f32)
  k_per_token/            K under the favourable per_token geometry (528-B rows)
  v_channel/              V under the favourable channel geometry (576-B rows)
  v_wrongaxis/            V under the WRONG axis (tile 1, 1536-B rows) -- a
                          REFUSED serving geometry, emitted so its cost is a
                          number and its refusal is exercised, not asserted
each set carries spec.json (L1-harness shape: args with role/file/size/dtype,
_meta with program_sha256), <plane>.raw, origins.raw (40-B record + boundary
page map), info.raw, tiles.raw, expectations.npz.

WHY THESE FIXTURES LOOK LIKE THIS (apu-kv-fp4-20261207/NOTES.md section 5 --
the kernel-constraint paragraph):
  * per-position-varying amaxes. The writer's scales MUST vary per position:
    synthetic zero/uniform fixtures cannot tell the axes apart (AGENTS trap
    35). amax(t) = 3.0 * 2^h(t), h ~ U(-1.5, 1.5): 32 distinct amaxes, spread
    5.66x -- the post-normalisation regime (the deployed writer clips K by
    qk_thr and rsqrt-normalises V per head), every e8m0 byte inside the
    f16-materialisation-exact range [113, 142] (NOTES.md section 3's
    (B-127+15)<<10 idiom).
  * a boundary page map. The run's referenced blocks are REVERSED within their
    contiguous range (gen_inputs.page_map_of "boundary"), so the run's first
    tokens land on physical page pool/16 - 1 and the max-slot term (last
    plane, slot pool-1) sits exactly on the arena's last byte.
  * codes 0x0 and 0x8 are IN the payload (head 0, dims 1-2 of every position:
    +0 and -0), so the zero policy (sign transfer vs normalisation) is
    checked, not assumed; one whole K group (position 0, head 1) and eight V
    channels (tile 0, channels 900..907) are all-zero, so the e8m0 0x00
    zero-scale fallback (SDK default zero_scale_fallback=true) is exercised on
    the write path too.
  * a spike at exactly amax per (position, head), so every group's emitted
    e8m0 byte is independently checkable: B == 127 + ceil(log2(amax/6)).

Fail closed: the pinned program sha is verified against the file before
anything is written; every scale byte the generator emits for the FAVOURABLE
geometries must be f16-materialisation-exact ([113, 142]); arena sizes are
recomputed from the geometry constants, never typed.
"""

import hashlib
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fp4_quant as q

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # .../apu-kv-fp4q-20261208

# ---- pinned inputs (verify, do not trust) ------------------------------------
PROGRAM = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
PROGRAM_SHA256 = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"

# ---- shape (reduced, self-contained) -----------------------------------------
TOKENS = 32
CONTEXT = 512
POOL = 512
LAYER = 0
BLOCKS = CONTEXT // 16                            # 32
SEED = 0x465034                                   # "FP4"



def die(msg):
    raise SystemExit("gen_fp4_fixtures: REFUSE: %s" % msg)


def poison_plane(row_bytes, scale_off, scale_len):
    """A full POOL-row plane whose every slot is unwritten: payload 0x00,
    scale block 0xFF (e8m0 NaN -- the reader refuses it, so an unwritten region
    cannot pass as data). Written rows overwrite it wholesale."""
    p = np.zeros((POOL, row_bytes), np.uint8)
    p[:, scale_off:scale_off + scale_len] = 0xFF
    return p


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_program_pin():
    """Fail closed if the pinned program is missing or its sha moved."""
    if not os.path.exists(PROGRAM):
        die("pinned program %s does not exist" % PROGRAM)
    sha = sha256_file(PROGRAM)
    if sha != PROGRAM_SHA256:
        die("program sha256 %s != pinned %s" % (sha, PROGRAM_SHA256))
    return sha


# ---- input tensor -------------------------------------------------------------

def build_inputs():
    """(values f32 (TOKENS, KV_HEADS, 128), meta dict).

    amax model. The deployed writer normalises per head (K: qk_thr clip,
    V: rsqrt(mean v^2) -- oracle.writer_reference), so real per-position
    amaxes are bounded and comparable; a 2^29 spread (what 28+ distinct
    power-of-two levels inside the f16-exact scale range would force) is a
    stress fixture, not the operating regime, and it destroys the favourable
    V geometry element-wise for the wrong reason (measured, then rejected).
    So: amax(t) = 3.0 * 2^h(t), h ~ U(-1.5, 1.5), 32 distinct values, spread
    5.66x -- post-normalisation-like, every amax distinct per position (the
    axis-distinguishing property, NOTES.md section 5), and every e8m0 byte
    inside the f16-materialisation-exact range [113, 142].

    Spike at dim 0 of every head = +-amax(t) exactly (sign alternates), so
    each (position, head) group's amax is exactly amax(t) and its e8m0 byte
    is exactly scale_byte_for_amax(amax(t)) -- checked, not assumed.
    Zeros: (t, head 0, dims 1,2) = +0, -0 at every position -- K exercises
    both codes in a NON-ZERO group (the head carries the dim-0 spike); the
    same two V channels are zero across all tokens, so they become fallback
    channels (code 0x0 under the 0x00 scale). One single-token -0.0 at
    (7, head 4, dim 9) puts a 0x8 code in a NON-ZERO V channel, so both
    geometries carry both zero codes; head 1 of position 0 is all-zero (the
    K fallback group); tile 0 channels 900..907 (head 7, dims 4..11) are zero
    across all 16 tokens (the V fallback channels).
    """
    rng = np.random.default_rng(SEED)
    h = rng.uniform(-1.5, 1.5, size=TOKENS)
    amax_pos = np.float32(3.0 * 2.0 ** h.astype(np.float64))
    if len(set(float(x) for x in amax_pos)) != TOKENS:
        die("amax levels collide after float32 rounding -- reseed")
    u = rng.uniform(-1.0, 1.0, size=(TOKENS, q.KV_HEADS, q.DIMS_PER_HEAD))
    values = (u * amax_pos[:, None, None]).astype(np.float32)
    # spikes: exactly +-amax(t) at dim 0 of every head
    sgn = np.where(((np.arange(TOKENS)[:, None] + np.arange(q.KV_HEADS)[None, :]) % 2)
                   == 0, 1.0, -1.0)
    values[:, :, 0] = (sgn * amax_pos[:, None]).astype(np.float32)
    # zero codes +0/-0 in head 0 (dims 1,2) of every position
    values[:, 0, 1] = np.float32(0.0)
    values[:, 0, 2] = -np.float32(0.0)
    # a single -0.0 in a channel that is non-zero at the other 15 tokens, so
    # the V payload carries a 0x8 code from a NON-ZERO group too (channels 1,2
    # above are all-zero across tokens -> fallback -> code 0x0 only)
    values[7, 4, 9] = -np.float32(0.0)
    # all-zero K group: position 0, head 1
    values[0, 1, :] = np.float32(0.0)
    # all-zero V fallback channels: tile 0 (positions 0..15), channels 900..907
    values[0:16, 7, 4:12] = np.float32(0.0)
    # range assertions (fail closed)
    for t in range(TOKENS):
        b = q.scale_byte_for_amax(q.Fraction(float(amax_pos[t])))
        if not q.e8m0_f16_formula_exact(b):
            die("position %d amax %f needs e8m0 byte %d outside the f16-exact "
                "range [113, 142]" % (t, float(amax_pos[t]), b))
    meta = {"amax_pos": amax_pos, "h_levels": [float(x) for x in h],
            "distinct_amax_levels": TOKENS}
    return values, meta


# ---- origins / page map / slots ------------------------------------------------

def context_positions():
    """Absolute position of each token: the last TOKENS of the context
    (gen_inputs.context_pos)."""
    return CONTEXT - TOKENS + np.arange(TOKENS)


def page_map_boundary():
    """Boundary map: the run's referenced blocks reversed within their
    contiguous range (gen_inputs.page_map_of 'boundary'). Referenced blocks of
    positions 480..511 are {30, 31}: map[30]=31, map[31]=30. The run's first
    tokens land on physical page 31 = POOL/16 - 1, slots 496..511, and the
    max-slot term (POOL-1) sits on the arena's last byte of the last plane."""
    pm = np.arange(BLOCKS, dtype=np.int32)
    pos = context_positions()
    referenced = sorted({int(p) // 16 for p in pos})
    lo, hi = referenced[0], referenced[-1]
    if hi - lo + 1 != len(referenced):
        die("boundary page map: referenced blocks %s..%s not contiguous" % (lo, hi))
    pm[lo:hi + 1] = np.arange(hi, lo - 1, -1, dtype=np.int32)
    return pm, referenced


def slot_of(pos, pm):
    return int(pm[pos // 16]) * 16 + pos % 16


def build_origins(pm):
    """40-byte record 0 (word 8 = the page-map origin, in bytes: 40) + the
    page map at word 10 -- the layout gen_inputs.make_arrays writes and
    oracle._map_origin reads."""
    arr = np.zeros(10 + BLOCKS, np.int32)
    arr[8] = 40
    arr[10:10 + BLOCKS] = pm
    return arr.tobytes()


def build_info():
    """(TOKENS, 4) i32: [row, absolute position, valid, reserved]."""
    arr = np.zeros((TOKENS, 4), np.int32)
    arr[:, 1] = context_positions()
    arr[:, 2] = 1
    return arr.tobytes()


def build_tiles():
    """Prefill-form tile list: count, then each tile's first token (2 tiles of
    16)."""
    arr = np.zeros(TOKENS, np.int32)
    n_full = TOKENS // 16
    arr[0] = n_full
    arr[1:1 + n_full] = 16 * np.arange(n_full)
    return arr.tobytes()


# ---- quantization under each geometry -----------------------------------------

def poison_row(payload_bytes, scale_bytes, pad_bytes):
    """An unwritten slot: payload 0x00, scale 0xFF (e8m0 NaN -- the reader
    refuses it, so an unwritten region cannot pass as data), pad 0x00."""
    return bytes(payload_bytes) + bytes(scale_bytes) + bytes(pad_bytes)


def quantize_k_per_token(values):
    """K under the favourable geometry: one e8m0 per (token, head), group = the
    head's 128 dims. Returns (rows (TOKENS, K_ROW_PADDED) uint8, per-position
    scale bytes (TOKENS, 8), codes (TOKENS, 8, 128), group amaxes)."""
    rows, scales, codes, amaxes = [], [], [], []
    for t in range(TOKENS):
        row_payload, row_scales, row_codes = [], [], []
        for h in range(q.KV_HEADS):
            grp = values[t, h, :].astype(np.float64).tolist()
            gcodes, gb = q.quantize_from_amax(grp)
            amax = max(abs(q.Fraction(x)) for x in grp)
            row_payload.append(q.pack_little_endian_nibbles(gcodes))
            row_scales.append(gb)
            row_codes.append(gcodes)
            amaxes.append(amax)
        payload = b"".join(row_payload)
        assert len(payload) == q.PAYLOAD_BYTES
        row = payload + bytes(row_scales) + bytes(q.K_ROW_PADDED
                                                  - q.K_ROW_BYTES)
        rows.append(row)
        scales.append(row_scales)
        codes.append(row_codes)
    return (np.frombuffer(b"".join(rows), np.uint8).reshape(TOKENS, q.K_ROW_PADDED),
            np.array(scales, np.uint8), np.array(codes, np.uint8), amaxes)


def quantize_v_channel(values):
    """V under the favourable geometry: one e8m0 per channel per 16-position
    tile (the page). Returns (rows (TOKENS, V_ROW_BYTES), per-tile tables
    (2, 1024) uint8, codes (2, 1024, 16), per-channel amaxes (2, 1024))."""
    rows, tables, codes, amaxes = [], [], [], []
    for tile in range(TOKENS // q.V_TILE_POSITIONS):
        lo = tile * q.V_TILE_POSITIONS
        table = bytearray(q.V_TABLE_BYTES)
        tile_codes = np.zeros((q.V_TABLE_BYTES, q.V_TILE_POSITIONS), np.uint8)
        tile_amaxes = []
        for c in range(q.V_TABLE_BYTES):
            h, d = divmod(c, q.DIMS_PER_HEAD)
            grp = [float(values[lo + i, h, d]) for i in range(q.V_TILE_POSITIONS)]
            gcodes, gb = q.quantize_from_amax(grp)
            amax = max(abs(q.Fraction(x)) for x in grp)
            if gb != 0 and not q.e8m0_f16_formula_exact(gb):
                die("tile %d channel %d: scale byte %d outside the f16-exact "
                    "range [113, 142] (amax %s)" % (tile, c, gb, amax))
            table[c] = gb
            tile_codes[c] = gcodes
            tile_amaxes.append(amax)
        # rows: position i of the tile carries table[64i : 64i+64]
        for i in range(q.V_TILE_POSITIONS):
            payload = q.pack_little_endian_nibbles(
                [int(tile_codes[c, i]) for c in range(q.V_TABLE_BYTES)])
            assert len(payload) == q.PAYLOAD_BYTES
            slice_ = bytes(table[i * q.V_SCALE_BYTES_PER_POS:
                               (i + 1) * q.V_SCALE_BYTES_PER_POS])
            rows.append(payload + slice_)
        tables.append(bytes(table))
        codes.append(tile_codes)
        amaxes.append(tile_amaxes)
    return (np.frombuffer(b"".join(rows), np.uint8).reshape(TOKENS, q.V_ROW_BYTES),
            np.frombuffer(b"".join(tables), np.uint8).reshape(
                TOKENS // q.V_TILE_POSITIONS, q.V_TABLE_BYTES),
            codes, amaxes)


def quantize_v_wrongaxis(values):
    """V under the WRONG axis: tile 1, one e8m0 per (position, channel) --
    every element quantised against its own scale. Returns (rows (TOKENS,
    V_WRONG_ROW_BYTES), scales (TOKENS, 1024), codes (TOKENS, 1024))."""
    rows, scales, codes = [], [], []
    for t in range(TOKENS):
        t_scales, t_codes = [], []
        for c in range(q.V_TABLE_BYTES):
            h, d = divmod(c, q.DIMS_PER_HEAD)
            v = float(values[t, h, d])
            b = q.scale_byte_for_amax(abs(q.Fraction(v)))
            gc = q.quantize_with_scale([v], b) if b != 0 else [0]
            t_scales.append(b)
            t_codes.append(gc[0])
        payload = q.pack_little_endian_nibbles(t_codes)
        assert len(payload) == q.PAYLOAD_BYTES
        rows.append(payload + bytes(t_scales))
        scales.append(t_scales)
        codes.append(t_codes)
    return (np.frombuffer(b"".join(rows), np.uint8)
            .reshape(TOKENS, q.V_WRONG_ROW_BYTES),
            np.array(scales, np.uint8), np.array(codes, np.uint8))


# ---- error metrics -------------------------------------------------------------

def rel_error_stats(values, deq):
    """element-wise relative error, harness denominator convention
    (oracle.compare: max(|v|, 1e-6)). values/deq: float64 arrays."""
    values = np.asarray(values, np.float64)
    deq = np.asarray(deq, np.float64)
    err = np.abs(deq - values) / np.maximum(np.abs(values), 1e-6)
    return {"n": int(err.size),
            "n_exact": int((deq == values).sum()),
            "max_rel": float(err.max()),
            "mean_rel": float(err.mean()),
            "p95_rel": float(np.percentile(err, 95)),
            "n_over_0.5": int((err > 0.5).sum())}


def channel_l1_errors(values, deq, per="tile"):
    """per-channel L1 relative error: sum_t |deq-v| / max(sum_t |v|, 1e-6).
    values/deq shaped (positions, channels) within one tile."""
    values = np.asarray(values, np.float64)
    deq = np.asarray(deq, np.float64)
    num = np.abs(deq - values).sum(axis=0)
    den = np.maximum(np.abs(values).sum(axis=0), 1e-6)
    return num / den


def summarize_channel_errors(ch_err):
    return {"n_channels": int(ch_err.size),
            "median": float(np.median(ch_err)),
            "p95": float(np.percentile(ch_err, 95)),
            "max": float(ch_err.max()),
            "n_over_0.5": int((ch_err > 0.5).sum()),
            "n_over_0.1": int((ch_err > 0.1).sum())}


def deq_from_codes_np(codes, scale_byte):
    """codes (uint8 array) -> float64 values under one e8m0 scale (the numpy
    dequant; the selftest cross-checks it against the exact scalar path)."""
    codes = np.asarray(codes, np.uint8)
    if scale_byte == 0xFF:
        die("dequant against e8m0 0xFF (NaN)")
    mag = (codes & 7).astype(np.int64)
    sgn = (codes >> 3).astype(bool)
    if scale_byte == 0x00:
        return np.zeros(codes.shape, np.float64)
    vals = q._GRID[mag] * float(2.0 ** (scale_byte - 127))
    return np.where(sgn, -vals, vals)


def write_set(outdir, plane_name, plane, origins, info, tiles,
              kind, geometry, extra_expect, program_sha, verdict=None):
    """One fixture set: plane .raw (full POOL rows, unwritten slots poisoned),
    origins/info/tiles .raw, spec.json (L1-harness shape), expectations.npz."""
    os.makedirs(outdir, exist_ok=True)
    plane = np.asarray(plane, np.uint8)
    assert plane.shape[0] == POOL
    plane_path = os.path.join(outdir, "%s.raw" % plane_name)
    plane.tofile(plane_path)
    open(os.path.join(outdir, "origins.raw"), "wb").write(origins)
    open(os.path.join(outdir, "info.raw"), "wb").write(info)
    open(os.path.join(outdir, "tiles.raw"), "wb").write(tiles)
    spec = {
        "hsaco": None,
        "kernel": None,
        "grid": None,
        "block": None,
        "args": [
            {"type": "buffer", "name": plane_name, "role": "input",
             "file": "%s.raw" % plane_name, "size_bytes": int(plane.nbytes),
             "dtype": "u4packed+labeled_scales",
             "note": "2 payload elements per byte, little-endian nibbles; "
                     "scale block per row per the geometry table"},
            {"type": "buffer", "name": "origins", "role": "input",
             "file": "origins.raw", "size_bytes": 4 * (10 + BLOCKS),
             "dtype": "i32"},
            {"type": "buffer", "name": "info", "role": "input",
             "file": "info.raw", "size_bytes": int(np.prod(info_shape())),
             "dtype": "i32"},
            {"type": "buffer", "name": "tiles", "role": "input",
             "file": "tiles.raw", "size_bytes": 4 * TOKENS, "dtype": "i32"},
        ],
        "_meta": {
            "preset": "gfx1151",
            "kind": kind,
            "hsaco_sha256": None,
            "program": PROGRAM,
            "program_sha256": program_sha,
            "program_sha_note": "the base program this fp4 variant derives from; "
                                "restamp PROGRAM.sha256 and _meta when the fp4 "
                                "program lands -- read_fp4_fixtures.py refuses a "
                                "mismatch (AGENTS trap-19-style stamping; there "
                                "is no trap 19 in the tree -- see NOTES.md)",
            "geometry": geometry,
            "shape": {"tokens": TOKENS, "context": CONTEXT, "pool": POOL,
                      "layer": LAYER, "blocks": BLOCKS, "seed": SEED,
                      "page_map": "boundary"},
        },
    }
    if verdict:
        spec["_meta"]["contract_verdict"] = verdict
    with open(os.path.join(outdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=1)
        f.write("\n")
    np.savez_compressed(os.path.join(outdir, "expectations.npz"), **extra_expect)


def info_shape():
    return (TOKENS, 4)


def main():
    program_sha = check_program_pin()
    values, meta = build_inputs()
    pos = context_positions()
    pm, referenced = page_map_boundary()
    slots = [slot_of(int(p), pm) for p in pos]
    if len(set(slots)) != TOKENS:
        die("page map collides slots: %d distinct over %d tokens"
            % (len(set(slots)), TOKENS))
    if max(slots) != POOL - 1:
        die("boundary map must reach slot POOL-1=%d, reaches %d"
            % (POOL - 1, max(slots)))
    origins = build_origins(pm)
    info = build_info()
    tiles = build_tiles()

    fdir = os.path.join(ROOT, "fixtures")
    rdir = os.path.join(ROOT, "records")
    os.makedirs(fdir, exist_ok=True)
    os.makedirs(rdir, exist_ok=True)
    os.makedirs(os.path.join(fdir, "inputs"), exist_ok=True)

    # ---- shared inputs + program stamp + shape -------------------------------
    np.savez_compressed(os.path.join(fdir, "inputs", "kv_inputs.npz"),
                        values=values.astype(np.float32),
                        amax_pos=meta["amax_pos"],
                        h_levels=np.array(meta["h_levels"], np.float64))
    with open(os.path.join(fdir, "PROGRAM.sha256"), "w") as f:
        f.write(program_sha + "\n")
        f.write("# base program the fp4 variant derives from (deployed APU "
                "llm.loom). Restamp when the fp4 program lands; the reader "
                "refuses a mismatch.\n")

    # ---- K set ----------------------------------------------------------------
    k_rows, k_scales, k_codes, k_amaxes = quantize_k_per_token(values)
    # spike verification: B == scale_byte_for_amax(amax(t)) except the forced
    # fallback group (0, 1)
    for t in range(TOKENS):
        want = q.scale_byte_for_amax(q.Fraction(float(meta["amax_pos"][t])))
        for h in range(q.KV_HEADS):
            if t == 0 and h == 1:
                if k_scales[t, h] != 0x00:
                    die("K (0,%d): all-zero group must take the 0x00 fallback, "
                        "got %d" % (h, k_scales[t, h]))
            elif k_scales[t, h] != want:
                die("K (%d,%d): scale byte %d != spike-derived %d"
                    % (t, h, k_scales[t, h], want))
    # zero codes present
    if not np.all(k_codes[:, 0, 1] == 0x0) or not np.all(k_codes[:, 0, 2] == 0x8):
        die("K: the +0/-0 zero codes are not in the payload")
    k_plane = poison_plane(q.K_ROW_PADDED, q.PAYLOAD_BYTES, q.K_SCALE_BYTES)
    for i, s in enumerate(slots):
        k_plane[s] = k_rows[i]
    k_deq = np.zeros((TOKENS, q.ELEM_PER_POS), np.float64)
    for t in range(TOKENS):
        for h in range(q.KV_HEADS):
            k_deq[t, h * q.DIMS_PER_HEAD:(h + 1) * q.DIMS_PER_HEAD] = \
                deq_from_codes_np(k_codes[t, h], int(k_scales[t, h]))
    k_stats = rel_error_stats(values.reshape(TOKENS, -1).astype(np.float64), k_deq)
    k_per_pos = [rel_error_stats(values[t].reshape(-1).astype(np.float64), k_deq[t])
                 for t in range(TOKENS)]
    k_scale_bytes = sorted(set(int(b) for b in k_scales.ravel() if b != 0))
    geometry_k = {
        "name": "k_per_token",
        "schema": q.K_SCHEMA,
        "scale_group_elements": 128, "scale_topology": "per_token",
        "groups_per_position": q.K_GROUPS_PER_POS,
        "row_bytes": q.K_ROW_BYTES, "row_padded": q.K_ROW_PADDED,
        "layout": "[512 B payload: head-major, little-endian nibbles]"
                  "[8 B scale: one per head][8 B pad 0x00]",
        "plane_rows": POOL, "plane_bytes": POOL * q.K_ROW_PADDED,
        "written_slots": slots,
        "poison": "unwritten slots: payload 0x00, scale 0xFF (e8m0 NaN, refused)",
    }
    write_set(os.path.join(fdir, "k_per_token"), "k_plane", k_plane,
              origins, info, tiles, "fp4q_k_per_token", geometry_k,
              {"dequantized": k_deq.astype(np.float32),
               "codes": k_codes,
               "scale_table": k_scales,
               "group_amaxes": np.array([float(a) for a in k_amaxes], np.float64)},
              program_sha)

    # ---- V set ----------------------------------------------------------------
    v_rows, v_tables, v_codes, v_amaxes = quantize_v_channel(values)
    # fallback channels: tile 0 channels 900..907 all-zero -> 0x00; tile 1 non-zero
    if not np.all(v_tables[0, 900:908] == 0):
        die("V tile 0: the forced all-zero channels did not take 0x00")
    if np.all(v_tables[1, 900:908] == 0):
        die("V tile 1: channels 900..907 are zero there too -- the per-tile "
            "tables are not independent")
    v_deq = np.zeros((TOKENS, q.ELEM_PER_POS), np.float64)
    v_ch_err = []
    for tile in range(TOKENS // q.V_TILE_POSITIONS):
        lo = tile * q.V_TILE_POSITIONS
        tile_vals = values[lo:lo + q.V_TILE_POSITIONS].reshape(
            q.V_TILE_POSITIONS, q.ELEM_PER_POS).astype(np.float64)
        tile_deq = np.zeros_like(tile_vals)
        for c in range(q.V_TABLE_BYTES):
            tile_deq[:, c] = deq_from_codes_np(v_codes[tile][c],
                                               int(v_tables[tile][c]))
        v_deq[lo:lo + q.V_TILE_POSITIONS] = tile_deq
        v_ch_err.append(channel_l1_errors(tile_vals, tile_deq))
    v_stats = rel_error_stats(values.reshape(TOKENS, -1).astype(np.float64), v_deq)
    v_ch_summary = [summarize_channel_errors(e) for e in v_ch_err]
    v_scale_bytes = sorted(set(int(b) for b in v_tables.ravel() if b != 0))
    geometry_v = {
        "name": "v_channel",
        "schema_target": q.V_SCHEMA_TARGET,
        "schema_compiled_probe2": q.V_SCHEMA_PROBE2,
        "schema_note": "the brief's group value (32) is the schema the instance "
                       "carries; probe2.loom compiled the channel topology with "
                       "group 1. The settled 576-B row pins the EFFECTIVE "
                       "coverage: 1024 scales per 16-position tile = 64 per "
                       "position = 16 elements (16 tokens x 1 channel) each. "
                       "See NOTES.md 'schema-parameter tension'.",
        "scale_group_elements": 32, "scale_topology": "channel",
        "tile_positions": q.V_TILE_POSITIONS,
        "scales_per_tile": q.V_TABLE_BYTES, "scales_per_position": q.V_SCALE_BYTES_PER_POS,
        "row_bytes": q.V_ROW_BYTES,
        "layout": "[512 B payload: little-endian nibbles, channel order]"
                  "[64 B scale slice: row t carries table[64t:64t+64]; the "
                  "page's 1024-B table is assembled from its 16 rows]",
        "plane_rows": POOL, "plane_bytes": POOL * q.V_ROW_BYTES,
        "written_slots": slots,
        "poison": "unwritten slots: payload 0x00, scale 0xFF (e8m0 NaN, refused)",
    }
    write_set(os.path.join(fdir, "v_channel"), "v_plane",
              v_rows_full(v_rows, slots, q.V_ROW_BYTES, q.V_SCALE_BYTES_PER_POS),
              origins, info, tiles, "fp4q_v_channel", geometry_v,
              {"dequantized": v_deq.astype(np.float32),
               "codes": v_codes,
               "scale_tables": v_tables,
               "channel_amaxes": np.array([[float(a) for a in row]
                                           for row in v_amaxes], np.float64)},
              program_sha)

    # ---- wrong-axis V set (REFUSED as a serving geometry) ---------------------
    wa_rows, wa_scales, wa_codes = quantize_v_wrongaxis(values)
    wa_deq = np.zeros((TOKENS, q.ELEM_PER_POS), np.float64)
    for t in range(TOKENS):
        for c in range(q.V_TABLE_BYTES):
            wa_deq[t, c] = deq_from_codes_np([int(wa_codes[t, c])],
                                             int(wa_scales[t, c]))[0]
    wa_stats = rel_error_stats(values.reshape(TOKENS, -1).astype(np.float64), wa_deq)
    wa_scale_bytes = sorted(set(int(b) for b in wa_scales.ravel() if b != 0))
    wa_out_f16 = sum(1 for b in wa_scales.ravel() if b != 0
                     and not q.e8m0_f16_representable(int(b)))
    # shared-scale collapse: the PV MMA can apply ONE scale per channel per
    # tile; S_c = max_t s[t,c] is the only choice that never saturates the
    # stored payload. This is the Dovetail "scale shared across the reduction"
    # case (NOTES.md section 5) measured on this fixture.
    wa_shared_ch = []
    for tile in range(TOKENS // q.V_TILE_POSITIONS):
        lo = tile * q.V_TILE_POSITIONS
        tile_vals = values[lo:lo + q.V_TILE_POSITIONS].reshape(
            q.V_TILE_POSITIONS, q.ELEM_PER_POS).astype(np.float64)
        tile_deq = np.zeros_like(tile_vals)
        for c in range(q.V_TABLE_BYTES):
            s_max = max(int(wa_scales[t, c]) for t in range(lo, lo + q.V_TILE_POSITIONS))
            tile_deq[:, c] = deq_from_codes_np(wa_codes[lo:lo + q.V_TILE_POSITIONS, c],
                                               s_max)
        wa_shared_ch.append(channel_l1_errors(tile_vals, tile_deq))
    wa_shared_summary = [summarize_channel_errors(e) for e in wa_shared_ch]
    # secondary: K's geometry applied to V (per (token, head) scales), read
    # with one scale per channel: S_c = max_t k_scales[t, head(c)]
    wa_kgeom_ch = []
    for tile in range(TOKENS // q.V_TILE_POSITIONS):
        lo = tile * q.V_TILE_POSITIONS
        tile_vals = values[lo:lo + q.V_TILE_POSITIONS].reshape(
            q.V_TILE_POSITIONS, q.ELEM_PER_POS).astype(np.float64)
        tile_deq = np.zeros_like(tile_vals)
        for c in range(q.V_TABLE_BYTES):
            h = c // q.DIMS_PER_HEAD
            s_max = max(int(k_scales[t, h]) for t in range(lo, lo + q.V_TILE_POSITIONS))
            tile_deq[:, c] = deq_from_codes_np(k_codes[lo:lo + q.V_TILE_POSITIONS,
                                                       c // q.DIMS_PER_HEAD,
                                                       c % q.DIMS_PER_HEAD], s_max)
        wa_kgeom_ch.append(channel_l1_errors(tile_vals, tile_deq))
    wa_kgeom_summary = [summarize_channel_errors(e) for e in wa_kgeom_ch]

    geometry_wa = {
        "name": "v_wrongaxis",
        "scale_topology": "channel, tile 1 (WRONG AXIS)",
        "scales_per_position": q.V_WRONG_SCALES_PER_POS,
        "row_bytes": q.V_WRONG_ROW_BYTES,
        "layout": "[512 B payload][1024 B scale, element-major: byte j is the "
                  "scale of element j]",
        "plane_rows": POOL, "plane_bytes": POOL * q.V_WRONG_ROW_BYTES,
        "written_slots": slots,
        "verdict": "REFUSED as a serving geometry: 1,536 B/plane = 1.5x the "
                   "fp8 plane; the per-(position, channel) scales vary across "
                   "the PV reduction, so a post-MMA rescale must share one "
                   "scale per channel (measured below)",
    }
    write_set(os.path.join(fdir, "v_wrongaxis"), "v_plane",
              v_rows_full(wa_rows, slots, q.V_WRONG_ROW_BYTES,
                          q.V_WRONG_SCALES_PER_POS),
              origins, info, tiles,
              "fp4q_v_wrongaxis", geometry_wa,
              {"dequantized_own_scale": wa_deq.astype(np.float32),
               "codes": wa_codes,
               "scale_table": wa_scales},
              program_sha,
              verdict="REFUSED_WRONG_AXIS")

    # ---- records ---------------------------------------------------------------
    fav_pair = q.KV_HEADS * q.K_ROW_BYTES + q.KV_HEADS * q.V_ROW_BYTES
    fav_pair_pad = q.KV_HEADS * q.K_ROW_PADDED + q.KV_HEADS * q.V_ROW_BYTES
    wa_pair = q.KV_HEADS * q.K_ROW_BYTES + q.KV_HEADS * q.V_WRONG_ROW_BYTES
    fp8_token = 16 * q.FP8_ROW_BYTES
    byte_costs = {
        "per_plane_position": {
            "fp8_e4m3": q.FP8_ROW_BYTES,
            "k_favourable": q.K_ROW_BYTES,
            "k_favourable_padded": q.K_ROW_PADDED,
            "v_favourable": q.V_ROW_BYTES,
            "v_wrongaxis_tile1": q.V_WRONG_ROW_BYTES,
        },
        "per_token_16plane_arena": {
            "fp8": fp8_token,
            "favourable_pair_8K_8V": fav_pair,
            "favourable_pair_k_padded": fav_pair_pad,
            "wrongaxis_pair_8K_8V": wa_pair,
            "arithmetic": "8*520 + 8*576 = %d; 8*528 + 8*576 = %d; "
                          "8*520 + 8*1536 = %d; 16*1024 = %d"
                          % (fav_pair, fav_pair_pad, wa_pair, fp8_token),
            "wrongaxis_vs_fp8_plane": q.V_WRONG_ROW_BYTES / q.FP8_ROW_BYTES,
            "wrongaxis_pair_minus_fp8_bytes_per_token": wa_pair - fp8_token,
        },
    }
    with open(os.path.join(rdir, "roundtrip-table.json"), "w") as f:
        rt = json.loads(q.tables_json())
        rt["policy_rows"] = {
            "zero_scale_fallback_0x00": "group decodes to zero under any payload "
                                        "(SDK default zero_scale_fallback=true, "
                                        "expressions.py:66); quantising a "
                                        "non-zero value against it is refused",
            "nan_scale_0xFF": "refused (fail closed)",
            "zero_codes": "0x0/0x8 decode to zero under every scale byte in "
                          "[0x00, 0xFE] (selftest asserts all 255)",
        }
        json.dump(rt, f, indent=1)
        f.write("\n")
    with open(os.path.join(rdir, "error-k-per-token.json"), "w") as f:
        json.dump({"geometry": geometry_k["name"], "elements": k_stats,
                   "per_position": k_per_pos,
                   "scale_bytes_nonzero": {"min": k_scale_bytes[0],
                                           "max": k_scale_bytes[-1],
                                           "distinct": len(k_scale_bytes)},
                   "distinct_amax_levels": meta["distinct_amax_levels"],
                   "spike_check": "every (position, head) group's byte == "
                                  "scale_byte_for_amax(amax(t)) except the "
                                  "forced 0x00 fallback group (0, 1); "
                                  "verified at generation",
                   "fallback_group": {"position": 0, "head": 1,
                                      "scale_byte": 0}}, f, indent=1)
        f.write("\n")
    with open(os.path.join(rdir, "error-v-channel.json"), "w") as f:
        json.dump({"geometry": geometry_v["name"], "elements": v_stats,
                   "per_channel_l1": v_ch_summary,
                   "scale_bytes_nonzero": {"min": v_scale_bytes[0],
                                           "max": v_scale_bytes[-1],
                                           "distinct": len(v_scale_bytes)},
                   "fallback_channels": {"tile": 0, "range": [900, 907]}},
                  f, indent=1)
        f.write("\n")
    with open(os.path.join(rdir, "error-v-wrongaxis.json"), "w") as f:
        json.dump({"geometry": geometry_wa["name"],
                   "byte_costs": byte_costs,
                   "elements_own_scale": wa_stats,
                   "scale_bytes": {"min": wa_scale_bytes[0],
                                   "max": wa_scale_bytes[-1],
                                   "distinct": len(wa_scale_bytes),
                                   "nonzero_outside_f16_range": wa_out_f16},
                   "shared_scale_collapse_primary_tile1": wa_shared_summary,
                   "shared_scale_collapse_model":
                       "S_c = max_t s[t,c] over the tile (the only choice that "
                       "never saturates the stored payload); the stored payload "
                       "was quantised per (position, channel), so reading it "
                       "with one per-channel scale distorts each token by "
                       "S_c/s[t,c]",
                   "k_geometry_applied_to_v_secondary": wa_kgeom_summary,
                   "dovetail_reference": "NOTES.md section 5 quotes Dovetail's "
                                         "~11% (K) / 34% median-channel (V) "
                                         "for wrong-axis scales; these numbers "
                                         "are this fixture's synthetic-data "
                                         "measurement of the same mechanism "
                                         "(AGENTS trap 35: they characterise "
                                         "the quantiser, not the model)"},
                  f, indent=1)
        f.write("\n")

    shape = {
        "tokens": TOKENS, "context": CONTEXT, "pool": POOL, "layer": LAYER,
        "blocks": BLOCKS, "seed": SEED, "page_map": "boundary",
        "referenced_blocks": referenced,
        "page_map": {str(i): int(pm[i]) for i in range(BLOCKS)
                     if pm[i] != i},
        "slots": {"first_token_pos": int(pos[0]), "first_slot": slots[0],
                  "max_slot": max(slots), "pool_minus_1": POOL - 1},
        "program": {"path": PROGRAM, "sha256": program_sha},
        "geometry": {"k": geometry_k, "v": geometry_v, "v_wrongaxis": geometry_wa},
        "amax_levels": [float(x) for x in meta["amax_pos"]],
        "distinct_amax_levels": meta["distinct_amax_levels"],
    }
    with open(os.path.join(fdir, "shape.json"), "w") as f:
        json.dump(shape, f, indent=1)
        f.write("\n")

    summary = {
        "program_sha256": program_sha,
        "fixtures": {
            "k_per_token": {"plane_bytes": POOL * q.K_ROW_PADDED,
                            "scale_bytes": [hex(b) for b in k_scale_bytes]},
            "v_channel": {"plane_bytes": POOL * q.V_ROW_BYTES,
                          "scale_bytes": [hex(b) for b in v_scale_bytes]},
            "v_wrongaxis": {"plane_bytes": POOL * q.V_WRONG_ROW_BYTES,
                            "scale_bytes_min_max": [wa_scale_bytes[0],
                                                    wa_scale_bytes[-1]]},
        },
        "k_elements": k_stats,
        "v_elements": v_stats,
        "v_per_channel_l1": v_ch_summary,
        "wa_elements_own_scale": wa_stats,
        "wa_shared_collapse": wa_shared_summary,
        "wa_kgeom_secondary": wa_kgeom_summary,
        "byte_costs": byte_costs,
    }
    print(json.dumps(summary, indent=1))
    return 0


def v_rows_full(token_rows, slots, row_bytes, scale_len):
    """Scatter the TOKENS written rows into a full POOL-row plane; unwritten
    slots carry the poison (payload 0x00, scale 0xFF)."""
    plane = poison_plane(row_bytes, q.PAYLOAD_BYTES, scale_len)
    for i, s in enumerate(slots):
        plane[s] = token_rows[i]
    return plane


if __name__ == "__main__":
    sys.exit(main())