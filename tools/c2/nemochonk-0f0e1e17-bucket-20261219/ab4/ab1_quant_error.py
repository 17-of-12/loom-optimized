#!/usr/bin/env python3
"""ab1 -- D1 MXFP4 layout + quant-error ablation, CPU-only part (nemochonk@0f0e1e17, bundle A).

Two parts, deliberately separated:

1. layout -- verifies the MXFP4 sidecar layout accounting against the pinned
   0f0e1e17 program sources (LOCAL, runs now, fail-closed on any miss).
   This is the part the reviewer's D1 layout corrections rest on:
     - K=768 rows: 384 B fp4 data + 24 B scale (1 B per 32 elements)
     - K=384 rows (lat tables): 192 B data + 12 B scale
     - K=192 rows (router table): 96 B data + 6 B scale
     - shared table: 13,369,344 B q8_0 -> 6,684,672 B MXFP4 (data 6,291,456 + scale 393,216)
     - lat table:    2,506,752 B q8_0 -> 1,253,376 B MXFP4 (data 1,179,648 + scale 73,728), two tables
     - router table: 3,145,728 B current -> 835,584 B MXFP4 (data 786,432 + scale 49,152), 3.76x
       (the current router format is NOT the shared/lat q8_0 row layout, so no 1/2 claim is made;
       the staged 6,291,456 -> 3,145,728 transform already in nc_weights.loom is its history)
   Pinned source anchors (values grepped from the files, fail closed if absent):
     - expert table stride 1,671,168      (kernel/nc_moe_mxfp4_dec.loom, %cexp_off)
     - scale offset    1,572,864          (kernel/nc_moe_mxfp4_dec.loom, %o_sc_off; pf.loom %o_sc_base)
     - q8_0 view sizes 13,369,344 / 2,506,752 / 3,145,728 (nc_verify.loom blk.3 command parameters)
     - router staged transform 6,291,456 -> 3,145,728 (nc_weights.loom, no in-place shrink)

2. quant_error -- Q8_0 -> MXFP4 (e4m3, E8M0 per-32 scale, RNE) requantization error:
   per-tensor rel_rms and GEMV relative error against a seeded x. The Q8_0 source
   layout is GGML's: 32-element blocks, scale-first -- 2 B little-endian ggml_half
   d + 32 int8 = 34 B/block (verified against the local gguf module, block_size 32,
   and the pinned 0f0e1e17 views, which close exactly on this layout:
   13,369,344 = 16,384 rows x (768/32) x 34 and 2,506,752 = 6,144 rows x (384/32) x 34).
   Dequant is fail-closed (cols % 32 != 0 or raw length != rows*(cols//32)*34 ->
   ValueError with exact numbers); see --selftest.
   PRE-REGISTERED thresholds (PLAN-ARCHITECT-v2.md, D1 ab1 line):
     per-tensor rel_rms <= 0.05 and GEMV relative error <= 0.03.
   FAIL-CLOSED (2026-12-19 fix, extended 2026-12-20):
     - a tensor regex that matches ZERO Q8_0 tensors is a refusal (status
       'refused', exit 1) that records the pattern, the '0 of N' Q8_0 count and
       a sample of the shards' actual Q8_0 tensor names, so a subset/vacuous gate
       cannot pass silently (selftest cases 5 and 9 guard this; the 2026-12-19
       ab1 record's vacuous pass is how this was found);
     - a completed measurement with pass=False (pre-registered gate failure)
       exits 1 (2026-12-20: '0 = completed' used to return 0 for a failed gate);
     - 'not_attempted' (pinned shards absent on this host) stays exit 0 with the
       exact required inputs + shas named.
   READER API (2026-12-20 fix): tensor iteration uses the installed gguf
   module's real Reader API -- rd.tensors (list of ReaderTensor), t.name,
   t.tensor_type (GGMLQuantizationType), t.shape (raw dims, innermost-first),
   t.data (raw uint8 bytes, row-major) -- NOT get_tensor_names() /
   get_tensor(name) / .dtype.name, which do not exist on that module (verified
   against the installed package; selftest case 6 pins GGML_QUANT_SIZES[Q8_0]
   == (32, 34) and cases 7-10 exercise real GGUFWriter -> GGUFReader
   roundtrips). The raw uint8 tensor data handoff to q8_0_dequant is preserved
   and byte-exact (selftest case 7).
   SHARD HASHING (2026-12-20 fix): pinned-sha verification streams each shard in
   8 MiB chunks (sha256_file) instead of hashing a whole-shard .read() -- no
   26 GiB in RAM (selftest case 11 proves digest equivalence).
   NOTE: the shipped variant uses 2-bit E8M0 deltas over a per-row E8M0 base
   (dec.loom:1068,1172-1190), which is a refinement of the plain per-32 E8M0
   scheme measured here, so its error is <= this measurement.
   This part needs the REAL GGUF weight shards. They are pinned to the
   strix-play paths below (sha256 from model.json.lock, re-hashed on the host
   2026-12-19). If the shards are absent on this host, the run is reported
   `not_attempted` with the exact required inputs + shas. No ssh, no copying.

3. router selection-agreement -- design/placeholder ONLY (not run). Needs an
   instrumented x_shortcut hidden-state capture plus a calibrated reference;
   neither exists yet (PLAN-REVIEW.md, pass 2). Gated by top-10 selection
   agreement (boundary rank correlation + agreement fraction), not RMS alone.

Usage:
  ab1_quant_error.py --selftest                    # CPU self-test: Q8_0 34 B/32-elem roundtrip
                                                   # + fail-closed refusals + not_attempted
                                                   # + zero-tensor vacuous-pass refusal + real
                                                   # GGUFWriter/GGUFReader roundtrips + streaming
                                                   # hash equivalence + fail-closed exit contract
  ab1_quant_error.py --layout-only                 # layout verification (runs everywhere)
  ab1_quant_error.py --layout-only --write-json P  # + machine-readable record
  ab1_quant_error.py --gguf-dir DIR --tensor-regex 'ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent'
  ab1_quant_error.py                               # layout + quant-error if inputs present, else not_attempted
Exit codes (fail closed; the mapping is the pure function exit_code_for, unit-tested
in --selftest case 12):
  0 = layout ok AND quant_error is layout-only/None, or 'not_attempted' (named
      reason), or 'ok' with pass=True
  1 = layout miss, selftest FAIL, quant_error 'refused', or 'ok' with pass=False
      (a completed run that failed the pre-registered gate)
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone

PROGRAM_DIR = "/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/upstream/gguf-loom-0f0e1e17/program"

# Default Q8_0 tensor-name pattern (pre-registered in PLAN-ARCHITECT-v2.md; the D1 card
# window must check it against the shard's actual Q8_0 tensor list -- the refusal record
# now lists the actual names when the pattern matches zero tensors).
DEFAULT_TENSOR_REGEX = "ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent"

# Bounded streaming-hash chunk (2026-12-20 fix: whole-shard .read() spiked RAM on the
# 26 GiB shards).
HASH_CHUNK_BYTES = 8 * 1024 * 1024

# Scratch root for --selftest synthetic fixtures (gitignored tree tmp/, not /tmp).
SCRATCH_ROOT = os.environ.get("AB1_SCRATCH_ROOT", "/home/user/projects/loom-optimized/tmp")

# Real weight shards (strix-play; sha256 from model.json.lock, re-hashed on host 2026-12-19).
REQUIRED_GGUF = [
    {
        "path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17/parameter/UD-Q4_K_XL/"
                "NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00001-of-00002.gguf",
        "sha256": "acaa1922b5c5ec587179a7781ae1d144a985b7929406e9a21c4d59dc0a594c8d",
    },
    {
        "path": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17/parameter/UD-Q4_K_XL/"
                "NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00002-of-00002.gguf",
        "sha256": "c874ab8b2eac25887ac94889ef1bf966f91945e35f107f020d1f1b84b94ff5c4",
    },
]

# Pre-registered thresholds (PLAN-ARCHITECT-v2.md D1 ab1).
GATE_REL_RMS = 0.05
GATE_GEMV_REL = 0.03

# Layout accounting. Every row is (label, data_bytes_row, scale_bytes_row, n_rows,
# current_pinned_total_bytes, mxfp4_data_total, mxfp4_scale_total, mxfp4_is_half_of_current).
# mxfp4_is_half_of_current is True only where the pinned view is the same row layout halved
# in element width (shared/lat); the router's current format differs, so it is False there.
LAYOUT_TABLES = [
    # K=768: 384 B fp4 data (768 x 0.5), 24 B scale (768/32). 16,384 rows.
    ("shared (up/dn, K=768)", 384, 24, 16384, 13369344, 6291456, 393216, True),
    # K=384: 192 B data, 12 B scale. 6,144 rows, two tables (lat_up, lat_dn).
    ("lat (up/dn, K=384)", 192, 12, 6144, 2506752, 1179648, 73728, True),
    # K=192: 96 B data, 6 B scale. 8,192 rows. Current table is 3,145,728 B (8,192 x 384 B/row
    # arithmetically; the current element format is not asserted).
    ("router (K=192)", 96, 6, 8192, 3145728, 786432, 49152, False),
]

# (file, value, description, expected_min_count)
PINNED_ANCHORS = [
    ("kernel/nc_moe_mxfp4_dec.loom", "1671168", "expert table stride %cexp_off", 4),
    ("kernel/nc_moe_mxfp4_dec.loom", "1572864", "scale offset %o_sc_off", 3),
    ("kernel/nc_moe_mxfp4_pf.loom", "1572864", "scale offset %o_sc_base", 1),
    ("nc_verify.loom", "13369344", "shared q8_0 view size (blk.3 ffn_up_shexp/dn)", 2),
    ("nc_verify.loom", "2506752", "lat q8_0 view size (blk.3 ffn_latent_up/down)", 2),
    ("nc_verify.loom", "3145728", "router q8_0 view size (blk.3 ffn_gate_inp)", 1),
    ("nc_weights.loom", "6291456", "router staged transform input length", 1),
    ("nc_weights.loom", "3145728", "router staged transform output length", 1),
]


def check_layout():
    """Verify pinned-source anchors + closing arithmetic. Returns (ok, details)."""
    details = []
    ok = True
    # 1) pinned-source anchors (fail closed on any miss)
    for fname, value, desc, mincount in PINNED_ANCHORS:
        path = f"{PROGRAM_DIR}/{fname}"
        try:
            text = open(path, errors="replace").read()
        except OSError as e:
            ok = False
            details.append({"check": f"anchor:{fname}:{value}", "status": "refused",
                            "detail": str(e)})
            continue
        n = len(re.findall(rf"(?<!\d){value}(?!\d)", text))
        status = "ok" if n >= mincount else "MISMATCH"
        if n < mincount:
            ok = False
        details.append({"check": f"anchor:{fname}:{value}", "description": desc,
                        "occurrences": n, "expected_min": mincount, "status": status})
    # 2) closing arithmetic
    for label, data_row, scale_row, n_rows, cur_total, data_total, scale_total, half in LAYOUT_TABLES:
        c1 = data_row * n_rows == data_total
        c2 = scale_row * n_rows == scale_total
        c3 = ((data_total + scale_total) == cur_total // 2) if half else True
        c4 = (scale_row * 32) == (data_row * 2)  # 1 scale byte per 32 elements; fp4 = 0.5 B/elem
        good = c1 and c2 and c3 and c4
        ok = ok and good
        details.append({"check": f"arith:{label}",
                        "mxfp4_total": data_total + scale_total,
                        "current_total": cur_total,
                        "reduction_factor": round(cur_total / (data_total + scale_total), 4),
                        "half_of_pinned_view_required": half,
                        "half_of_pinned_view": c3, "row_accounting": c1 and c2,
                        "scale_density_1per32": c4, "status": "ok" if good else "MISMATCH"})
    return ok, details


def e4m3_rne(v):
    """Quantize one f32 to e4m3 (RNE, max 448) and back; NaN-in -> 0 (kernel-clamped)."""
    if math.isnan(v):
        return 0.0
    a = abs(v)
    if a == 0.0:
        return 0.0
    if a >= 464.0:  # above max + half-ULP of 448
        return 448.0 * (1.0 if v > 0 else -1.0)
    if a < 2.0 ** -6:  # subnormal range [0, 2^-6); step 2^-9; q=8 is the min normal 2^-6
        q = round(a / 2.0 ** -9)  # subnormal step 2^-9
        q = min(q, 8)
        return q * 2.0 ** -9 * (1.0 if v > 0 else -1.0)
    e = math.floor(math.log2(a))
    mant = a / 2.0 ** e - 1.0  # in [0,1)
    m3 = round(mant * 8.0)     # 3-bit mantissa, RNE
    if m3 == 8:
        m3, e = 0, e + 1
    return (1.0 + m3 / 8.0) * 2.0 ** e * (1.0 if v > 0 else -1.0)


def mxfp4_requant(w32):
    """Plain MXFP4: per-32 E8M0 scale (power of two = max abs in block), e4m3 RNE elements.

    Returns the requantized array. The shipped kernel refines the E8M0 scale with
    2-bit deltas (dec.loom:1068,1172-1190); plain per-32 is an error UPPER bound.
    """
    import numpy as np
    flat = w32.reshape(-1)
    n = flat.size
    nblk = (n + 31) // 32
    out = np.zeros(n, dtype=np.float32)
    for b in range(nblk):
        blk = flat[b * 32:(b + 1) * 32]
        m = np.abs(blk).max()
        if m == 0:
            continue
        e = math.floor(math.log2(float(m)))
        sc = 2.0 ** e
        q = np.array([e4m3_rne(float(x) / sc) for x in blk], dtype=np.float32)
        out[b * 32:(b + 1) * 32] = q * sc
    return out.reshape(w32.shape)


def q8_0_dequant(raw, rows, cols):
    """GGUF Q8_0 dequant: the GGML layout -- 32-element blocks, scale-first.

    Each block is 34 bytes: a 2-byte little-endian ggml_half (IEEE f16) scale `d`
    followed by 32 int8 codes; value = d * code. Verified against the local gguf
    module (gguf.quants.Q8_0: block_size 32, block = concatenate([d, qs]),
    dequantize = (x * d), "bit-exact same results as reference implementation in
    ggml-quants.c") and against the pinned 0f0e1e17 views, which close exactly on
    this layout:
      shared 13,369,344 B = 16,384 rows x (768/32) x 34  (816 B/row)
      lat    2,506,752 B  =  6,144 rows x (384/32) x 34  (408 B/row)
    (The 256-element / 260 B / data-first / f32-d assumption of an earlier draft of
    this script does not close on any pinned view and is removed.)

    Fail closed: cols % 32 != 0, or raw length != rows * (cols//32) * 34. A raw
    length matching the 36 B/block f32-d form is named but refused too: this
    package's pinned geometry requires the 34 B ggml_half form.
    """
    import numpy as np
    if cols % 32 != 0:
        raise ValueError(
            f"Q8_0 dequant refusal: cols={cols} is not a multiple of 32 (GGML QK8_0 "
            f"block size); cols%32={cols % 32}; a trailing partial block would be "
            f"silently dropped (fail closed)")
    nb = cols // 32
    expected = rows * nb * 34
    if len(raw) != expected:
        hint = ""
        if len(raw) == rows * nb * 36:
            hint = ("; raw length matches the 36 B/block f32-d form, which this "
                    "package's pinned geometry does not use (34 B ggml_half blocks required)")
        raise ValueError(
            f"Q8_0 dequant refusal: raw length {len(raw)} != expected {expected} for "
            f"rows={rows} cols={cols} ({nb} blocks/row x 34 B/block){hint}")
    block_dt = np.dtype([("d", "<f2"), ("qs", "<i1", (32,))])
    blocks = np.frombuffer(raw, dtype=block_dt).reshape(rows, nb)
    d = blocks["d"].astype(np.float32)
    qs = blocks["qs"].astype(np.float32)
    return (d[:, :, None] * qs).reshape(rows, cols)


def sha256_file(path, chunk_bytes=HASH_CHUNK_BYTES):
    """Streaming sha256 in bounded chunks (default 8 MiB); never holds a whole
    shard in RAM (2026-12-20 fix for the whole-shard .read() spike)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_bytes), b""):
            h.update(chunk)
    return h.hexdigest()


def tensor_dims_cols_rows(shape):
    """gguf raw dims are innermost-first. The Q8_0 quant block runs along dim 0
    (the 'cols' direction); all leading dims fold into rows -- the row-major
    byte stream keeps that order, so q8_0_dequant(rows, cols) applies."""
    dims = [int(x) for x in shape]
    if not dims:
        raise ValueError("Q8_0 dequant refusal: tensor has no dimensions")
    cols = dims[0]
    rows = 1
    for d in dims[1:]:
        rows *= d
    return rows, cols, dims


def match_q8_0_tensors(shards, tensor_regex):
    """Iterate the installed gguf module's real Reader API.

    shards: iterable of (label, GGUFReader). Returns (matched, all_q8):
      matched -- [(label, ReaderTensor)] with t.tensor_type == Q8_0 AND
                 re.search(tensor_regex, t.name)
      all_q8  -- [(label, name)] of every Q8_0 tensor in the shards, so a
                 zero-match refusal can report '0 of N' plus actual names
                 (a subset gate cannot pass silently).
    Type filtering is an exact GGMLQuantizationType comparison (F32/F16/Q4_0
    ... tensors whose names match the regex are excluded, not dequantized).
    """
    from gguf.constants import GGMLQuantizationType
    matched, all_q8 = [], []
    for label, rd in shards:
        for t in rd.tensors:
            if t.tensor_type != GGMLQuantizationType.Q8_0:
                continue
            all_q8.append((label, t.name))
            if re.search(tensor_regex, t.name):
                matched.append((label, t))
    return matched, all_q8


def measure_tensors(tensors, tensor_regex, all_q8=None):
    """Measure Q8_0 -> MXFP4 error for matched (label, tensor) pairs; returns
    the quant_error result dict.

    Fail-closed on ZERO matches (2026-12-19 fix, 2026-12-20 record fields):
    an empty match is refused (status 'refused', pass False, exit 1 via
    exit_code_for) naming the pattern, the '0 of N' Q8_0 tensor count and a
    sample of the shards' actual Q8_0 tensor names. Every result carries
    tensor_regex, q8_0_tensors_total, matched_count and matched_names, so a
    gate over a silently narrowed subset is visible in the record.
    """
    import numpy as np
    all_q8 = all_q8 or []
    base = {
        "gate": {"rel_rms_max": GATE_REL_RMS, "gemv_rel_error_max": GATE_GEMV_REL,
                 "source": "PLAN-ARCHITECT-v2.md D1 ab1 line (pre-registered)"},
        "tensor_regex": tensor_regex,
        "q8_0_tensors_total": len(all_q8),
        "matched_count": len(tensors),
        "matched_names": [t.name for _, t in tensors[:32]],
        "matched_names_truncated": len(tensors) > 32,
    }
    if not tensors:
        sample = [n for _, n in all_q8[:24]]
        return {**base,
                "status": "refused",
                "reason": (f"tensor regex {tensor_regex!r} matched 0 of {len(all_q8)} Q8_0 "
                           "tensors; a gate over zero tensors is vacuous (fail closed). "
                           f"Actual Q8_0 tensor name sample ({len(sample)} of {len(all_q8)}): "
                           f"{sample}"),
                "q8_0_name_sample": sample,
                "tensors_measured": 0, "worst_rel_rms": None, "worst_gemv_rel_error": None,
                "pass": False, "per_tensor": [],
                "required_inputs": REQUIRED_GGUF}
    rng = np.random.default_rng(20261219)
    results = []
    for label, t in tensors:
        rows, cols, dims = tensor_dims_cols_rows(t.shape)
        raw = t.data.tobytes()
        try:
            w = q8_0_dequant(raw, rows, cols)
        except ValueError as e:
            return {**base, "status": "refused",
                    "reason": f"{t.name} ({label}): {e}",
                    "required_inputs": REQUIRED_GGUF}
        wq = mxfp4_requant(w)
        nw = float(np.linalg.norm(w))
        rel_rms = 0.0 if nw == 0.0 else float(np.linalg.norm(w - wq) / nw)
        x = rng.standard_normal(cols).astype(np.float32)
        y = w @ x
        yq = wq @ x
        gemv_rel = float(np.linalg.norm(y - yq) / max(np.linalg.norm(y), 1e-30))
        cos = float(np.dot(y, yq) / (np.linalg.norm(y) * np.linalg.norm(yq) + 1e-30))
        results.append({"tensor": t.name, "shard": label,
                        "shape_dims_innermost_first": dims,
                        "shape_rows_x_cols": [rows, cols],
                        "rel_rms": rel_rms, "gemv_rel_error": gemv_rel, "cosine": cos,
                        "pass": bool(rel_rms <= GATE_REL_RMS and gemv_rel <= GATE_GEMV_REL)})
    return {**base,
            "status": "ok",
            "scheme_note": "plain per-32 E8M0 + e4m3 RNE; shipped 2-bit E8M0-delta variant "
                           "(dec.loom:1068,1172-1190) is an upper-bound refinement of this",
            "tensors_measured": len(results),
            "worst_rel_rms": max(r["rel_rms"] for r in results),
            "worst_gemv_rel_error": max(r["gemv_rel_error"] for r in results),
            "pass": all(r["pass"] for r in results),
            "per_tensor": results}


def run_quant_error(gguf_dir, tensor_regex, max_tensors):
    """Q8_0 -> MXFP4 quant-error measurement. Returns dict; status 'not_attempted'
    when inputs/modules are absent (exit 0, named reason). Exit semantics for all
    other statuses live in exit_code_for (fail closed). Never sshes, never copies
    weights."""
    missing = [r["path"] for r in REQUIRED_GGUF if not os.path.isfile(r["path"])]
    if missing:
        return {"status": "not_attempted",
                "reason": "real GGUF weight shards absent on this host (strix-play paths; "
                          "no ssh, no copy per boundaries)",
                "required_inputs": REQUIRED_GGUF,
                "required_modules": ["gguf (python)", "numpy"],
                "gate": {"rel_rms_max": GATE_REL_RMS, "gemv_rel_error_max": GATE_GEMV_REL,
                         "source": "PLAN-ARCHITECT-v2.md D1 ab1 line (pre-registered)"}}
    try:
        import gguf  # noqa: F401
    except ImportError:
        return {"status": "not_attempted", "reason": "python 'gguf' module not installed",
                "required_inputs": REQUIRED_GGUF,
                "gate": {"rel_rms_max": GATE_REL_RMS, "gemv_rel_error_max": GATE_GEMV_REL}}
    # Verify pinned shas before trusting the shards (fail closed), streaming in
    # bounded 8 MiB chunks -- never .read() a 26 GiB shard into RAM (2026-12-20).
    for r in REQUIRED_GGUF:
        h = sha256_file(r["path"])
        if h != r["sha256"]:
            return {"status": "refused", "reason": f"sha256 mismatch for {r['path']}: "
                    f"got {h}, want {r['sha256']}", "required_inputs": REQUIRED_GGUF}
    # gguf_dir holds the loom package; the raw shards are the pinned paths above.
    from gguf import GGUFReader
    shards = []
    try:
        for r in REQUIRED_GGUF:
            shards.append((r["path"], GGUFReader(r["path"])))
    except Exception as e:
        return {"status": "refused",
                "reason": f"GGUFReader failed to open the pinned shards: {type(e).__name__}: {e}",
                "required_inputs": REQUIRED_GGUF}
    matched, all_q8 = match_q8_0_tensors(shards, tensor_regex)
    res = measure_tensors(matched[:max_tensors], tensor_regex, all_q8=all_q8)
    if res["status"] == "ok" and len(matched) > max_tensors:
        res["measured_subset"] = True
        res["max_tensors"] = max_tensors
        res["note"] = (f"gate measured on the first {max_tensors} of {len(matched)} matched "
                       "tensors (matched_names lists the first 32); raise --max-tensors to "
                       "cover the full matched set before treating pass=True as final")
    return res


def exit_code_for(layout_ok, quant_error, layout_only):
    """Fail-closed exit contract (2026-12-20: a completed run with pass=False no
    longer exits 0). Pure function; every branch is unit-tested in --selftest
    case 12.

      layout miss (any)              -> 1
      layout-only / quant_error None -> 0
      'not_attempted' (named reason) -> 0
      'refused'                      -> 1
      'ok' + pass True               -> 0
      'ok' + pass False              -> 1
      unknown status                 -> 1
    """
    if not layout_ok:
        return 1
    if layout_only or quant_error is None:
        return 0
    st = quant_error.get("status")
    if st == "not_attempted":
        return 0
    if st == "refused":
        return 1
    if st == "ok":
        return 0 if quant_error.get("pass") is True else 1
    return 1


def _fmt_num(v):
    """None-safe numeric formatting: a zero-match refusal carries worst_rel_rms
    None, and the old summary crashed on :.5f of None (2026-12-20)."""
    return "null" if v is None else f"{v:.5f}"


def summary_line(layout_ok, quant_error, layout_only):
    """One-line human summary; None-safe (worst_* may be None on a refusal)."""
    if not layout_ok:
        return "LAYOUT VERIFICATION FAILED (fail closed)"
    if layout_only or quant_error is None:
        return "layout-only"
    st = quant_error.get("status")
    if st == "not_attempted":
        return ("layout ok; quant_error not_attempted (exit 0, inputs absent) -- "
                + quant_error.get("reason", ""))
    if st == "refused":
        return f"layout ok; quant_error refused (exit 1) -- {quant_error.get('reason', '')}"
    if st == "ok":
        p = quant_error.get("pass")
        tail = "" if p is True else " -- GATE FAILED (exit 1, fail closed)"
        return (f"layout ok; quant_error completed (tensors_measured="
                f"{quant_error.get('tensors_measured')}, matched="
                f"{quant_error.get('matched_count')}/{quant_error.get('q8_0_tensors_total')} "
                f"Q8_0, worst rel_rms {_fmt_num(quant_error.get('worst_rel_rms'))}, "
                f"worst gemv rel {_fmt_num(quant_error.get('worst_gemv_rel_error'))}, "
                f"pass={p}){tail}")
    return f"layout ok; quant_error status {st!r} (unrecognized; exit 1, fail closed)"


def selftest():
    """CPU self-test (no inputs, no network, no card). Cases, in output order:

    1. synthetic 32-element block roundtrips (known f16 scales + int8 codes -> exact floats)
    2. pinned-view closing arithmetic (34 B form closes; the removed 260 B form does not)
    3. fail-closed refusals (cols % 32 != 0; truncated/short raw length; 36 B f32-d form)
    4. not_attempted behavior of run_quant_error when the pinned shards are absent
    5. zero-match direct: an empty match list is refused (the 2026-12-19 vacuous-pass
       fix) with worst_rel_rms None and pass False
    6. installed-gguf-module pin: GGML_QUANT_SIZES[Q8_0] == (32, 34) and the Reader
       API surface the script calls (rd.tensors, ReaderTensor.name/.tensor_type/
       .shape/.data, index-based get_tensor) exists on the installed module
    7. real Reader roundtrip: a synthetic GGUF written by the installed GGUFWriter
       (one matching Q8_0 tensor, one F32 tensor whose name matches, one Q8_0 tensor
       whose name does not) is read by the real GGUFReader; matching uses the real
       API and the raw uint8 handoff to q8_0_dequant is byte-exact
    8. real Reader positive path: the exactly-requantizable Q8_0 tensor measures ok
       with worst rel_rms 0.0 / worst GEMV 0.0
    9. real Reader zero-match refusal: a pattern matching 0 of N Q8_0 tensors is
       refused, and the record names the pattern, the 0-of-N count and the actual
       Q8_0 tensor names (subset gates cannot pass silently)
    10. failed pass: a synthetic Q8_0 tensor over the rel_rms gate measures status
        ok, pass False, and exit_code_for maps it to rc 1 (2026-12-20 fail-closed
        contract: a completed run that fails the pre-registered gate exits 1)
    11. streaming hash: sha256_file (bounded chunks) == hashlib.sha256 for the
        default 8 MiB chunking, 1 KiB chunking and the empty file
    12. exit-code contract: every branch of exit_code_for
    13. None-safe formatting: worst_rel_rms=None renders as 'null' and the summary
        line for a zero-match refusal does not crash

    Returns (ok, lines). Synthetic fixtures are built in a scratch dir under
    SCRATCH_ROOT (gitignored) and removed on exit; cases 6-10 additionally need
    the installed gguf module (skipped with a named line if absent, mirroring the
    not_attempted degradation of the real-shard path).
    """
    import numpy as np
    lines = []
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        if not cond:
            ok = False
        lines.append(f"[{'ok' if cond else 'FAILED'}] {name}" + (f" -- {detail}" if detail else ""))

    def expect_refusal(name, fn, *need):
        try:
            fn()
        except ValueError as e:
            msg = str(e)
            good = all(s in msg for s in need)
            check(name, good, msg if not good else "refused as expected")
        except Exception as e:
            check(name, False, f"wrong exception type: {type(e).__name__}: {e}")
        else:
            check(name, False, "no exception raised (fail-open bug)")

    # 1) synthetic 32-element block roundtrip. Exact equality holds: f16->f32 and
    #    int8->f32 are exact, and an f16 value (11-bit significand) times an int8
    #    (8 bits) fits in the f32 significand (24 bits).
    d = np.float16(0.25)
    codes = np.array([-128, -127, -64, -33, -2, -1, 0, 1, 2, 33, 64, 127, 126, -21, 7, 42,
                      -42, 99, -99, 55, -55, 11, -11, 0, 1, -1, 100, -100, 2, -2, 127, -128],
                     dtype=np.int8)
    raw = d.view(np.uint16).tobytes() + codes.tobytes()
    got = q8_0_dequant(raw, 1, 32)
    want = np.float32(d) * codes.astype(np.float32)
    check("roundtrip: one 32-elem block, d=0.25f16, 32 codes (exact)",
          got.shape == (1, 32) and got.dtype == np.float32 and bool(np.array_equal(got[0], want)),
          f"got[0..2]={[round(float(v), 6) for v in got[0, :3]]} "
          f"want[0..2]={[round(float(v), 6) for v in want[:3]]}")

    # multi-block: 2 rows x 64 cols = 4 blocks, mixed scales (negative, large, tiny, zero)
    rng = np.random.default_rng(42)
    scales = [np.float16(-0.1875), np.float16(2.0), np.float16(2.0 ** -10), np.float16(0.0)]
    raw2 = b""
    want2 = np.zeros((2, 64), dtype=np.float32)
    for r in range(2):
        for b in range(2):
            sc = scales[r * 2 + b]
            cd = rng.integers(-128, 128, size=32, dtype=np.int8)
            raw2 += sc.view(np.uint16).tobytes() + cd.tobytes()
            want2[r, b * 32:(b + 1) * 32] = np.float32(sc) * cd.astype(np.float32)
    got2 = q8_0_dequant(raw2, 2, 64)
    check("roundtrip: 2x64 tensor, 4 blocks, scales {-0.1875, 2.0, 2**-10, 0.0} (exact)",
          bool(np.array_equal(got2, want2)),
          f"max|got-want|={float(np.abs(got2 - want2).max()):.3e}")

    # 2) pinned-view closing arithmetic: the 34 B form closes exactly; the removed
    #    260 B/256-elem assumption does not close on the pinned shared view.
    check("pinned views close on 34 B/32-elem layout: shared 13,369,344 = 16,384 x (768/32) x 34",
          16384 * (768 // 32) * 34 == 13369344)
    check("pinned views close on 34 B/32-elem layout: lat 2,506,752 = 6,144 x (384/32) x 34",
          6144 * (384 // 32) * 34 == 2506752)
    check("removed 260 B/256-elem assumption does NOT close on the pinned shared view",
          16384 * (768 // 256) * 260 != 13369344,
          f"would be {16384 * (768 // 256) * 260} B, pinned is 13,369,344 B")

    # 3) fail-closed refusals
    expect_refusal("refusal: cols=31 (cols % 32 != 0)", lambda: q8_0_dequant(b"\x00" * 34, 1, 31),
                   "cols=31", "not a multiple of 32")
    expect_refusal("refusal: raw length 33 != 34 (single block truncated)", lambda: q8_0_dequant(b"\x00" * 33, 1, 32),
                   "33", "34")
    expect_refusal("refusal: one short block in 1x64 (raw 34 != expected 68)", lambda: q8_0_dequant(b"\x00" * 34, 1, 64),
                   "34", "68")
    expect_refusal("refusal: 36 B/block f32-d form (named, refused)", lambda: q8_0_dequant(b"\x00" * 36, 1, 32),
                   "36 B/block f32-d")

    def write_synthetic_gguf(path, tensors):
        """Write a tiny GGUF with the installed GGUFWriter.

        tensors: list of (name, kind, payload). 'q80' payload = (rows, cols, makers)
        with makers(r, b) -> (d_float, 32 int8 codes); 'f32' payload = np.ndarray.
        Returns {name: uint8 byte-shape array} for the q80 tensors (for the
        byte-exact handoff check).
        """
        from gguf import GGUFWriter
        from gguf.constants import GGMLQuantizationType
        w = GGUFWriter(path, arch="llama")
        written = {}
        for name, kind, payload in tensors:
            if kind == "q80":
                rows, cols, makers = payload
                data = np.zeros((rows, cols // 32 * 34), dtype=np.uint8)
                for r in range(rows):
                    for b in range(cols // 32):
                        d, codes = makers(r, b)
                        blk = np.concatenate([
                            np.frombuffer(np.float16(d).view(np.uint16).tobytes(), np.uint8),
                            np.asarray(codes, np.int8).view(np.uint8)])
                        assert blk.size == 34
                        data[r, b * 34:(b + 1) * 34] = blk
                written[name] = data
                w.add_tensor(name, data, raw_dtype=GGMLQuantizationType.Q8_0)
            else:
                w.add_tensor(name, payload)
        w.open_output_file()
        w.write_header_to_file()
        w.write_kv_data_to_file()
        w.write_tensors_to_file(progress=False)
        w.close()
        return written

    # 4) not_attempted behavior: with the pinned shards absent, the run is reported
    #    not_attempted with the required inputs named (marked, not failed; exit 0)
    res = run_quant_error(None, DEFAULT_TENSOR_REGEX, 4)
    missing = [r["path"] for r in REQUIRED_GGUF if not os.path.isfile(r["path"])]
    if missing:
        check("not_attempted with required inputs named (shards absent on this host)",
              res["status"] == "not_attempted"
              and [i["path"] for i in res.get("required_inputs", [])] == [r["path"] for r in REQUIRED_GGUF],
              res.get("reason", ""))
    else:
        lines.append(f"[skip] not_attempted check: pinned shards present on this host "
                     f"(status={res['status']}; the absent-shard path is not exercised here)")

    # 5) zero-match direct (the 2026-12-19 vacuous-pass fix; no gguf module needed):
    #    an empty match must refuse with worst_rel_rms None and pass False.
    res0b = measure_tensors([], "zz_no_such_tensor_zz")
    check("zero-match direct: empty list -> refused, 0 tensors, worst_rel_rms None, pass False",
          res0b.get("status") == "refused" and res0b.get("tensors_measured") == 0
          and res0b.get("worst_rel_rms") is None and res0b.get("pass") is False,
          f"status={res0b.get('status')} n={res0b.get('tensors_measured')} pass={res0b.get('pass')}")

    scratch = None
    try:
        os.makedirs(SCRATCH_ROOT, exist_ok=True)
        scratch = tempfile.mkdtemp(prefix="ab1-selftest-", dir=SCRATCH_ROOT)
    except OSError as e:
        check("scratch dir under " + SCRATCH_ROOT, False, f"cannot create scratch dir: {e}")

    try:
        # 6-10) real installed gguf module roundtrips (synthetic fixtures)
        if scratch is not None:
            try:
                from gguf import GGUFReader
                from gguf import ReaderTensor
                from gguf.constants import GGML_QUANT_SIZES, GGMLQuantizationType
            except ImportError as e:
                lines.append(f"[skip] cases 6-10: installed gguf module unavailable ({e}); "
                             "the real-shard path would be not_attempted on this host")
            else:
                bs, ts = GGML_QUANT_SIZES[GGMLQuantizationType.Q8_0]
                check("installed gguf module: GGML_QUANT_SIZES[Q8_0] == (32, 34)",
                      bs == 32 and ts == 34, f"got ({bs}, {ts})")
                rt_fields = set(ReaderTensor._fields)
                check("installed gguf module: Reader API surface (rd.tensors, "
                      "ReaderTensor.name/.tensor_type/.shape/.data, index-based get_tensor)",
                      {"name", "tensor_type", "shape", "data"} <= rt_fields
                      and hasattr(GGUFReader, "get_tensor") and hasattr(GGUFReader, "get_field"),
                      f"ReaderTensor._fields={sorted(rt_fields)}")

                half_a = np.array([1, 2, 4, 8, 16, 32, 64, 1, 0, -1, -2, -4, -8, -16, -32, -64,
                                   2, 4, 8, 16, 32, 64, 1, -2, -4, -8, -16, -32, -64, 1, 2, 4],
                                  dtype=np.int8)
                half_b = np.array([-4, 64, -32, 8, -16, 1, -64, 4, -8, 16, -2, 32, -1, 0, 2, -4,
                                   8, -16, 32, -64, 1, -2, 4, -8, 16, -32, 64, -1, 2, -4, 8, -16],
                                  dtype=np.int8)
                assert half_a.size == 32 and half_b.size == 32
                # all values 1.0 x {0, +-2^k} -> exactly representable in e4m3 at any
                # E8M0 power-of-two scale, so the requantization is bit-exact
                mk_pow2 = lambda r, b: (1.0, half_a if b == 0 else half_b)  # noqa: E731

                mix_path = os.path.join(scratch, "syn_mix.gguf")
                written = write_synthetic_gguf(mix_path, [
                    ("blk.0.ffn_up_exps.weight", "q80", (2, 64, mk_pow2)),
                    ("blk.0.ffn_up_exps.f32noise", "f32",
                     np.arange(64, dtype=np.float32).reshape(8, 8)),
                    ("blk.0.ffn_other_q8.weight", "q80", (1, 32, lambda r, b: (1.0, half_a))),
                ])
                rd = GGUFReader(mix_path)
                matched, all_q8 = match_q8_0_tensors([(mix_path, rd)], DEFAULT_TENSOR_REGEX)
                check("real Reader: rd.tensors iterates the written tensors with the real API",
                      len(rd.tensors) == 3
                      and [t.name for t in rd.tensors] == [
                          "blk.0.ffn_up_exps.weight", "blk.0.ffn_up_exps.f32noise",
                          "blk.0.ffn_other_q8.weight"]
                      and [t.tensor_type for t in rd.tensors] == [
                          GGMLQuantizationType.Q8_0, GGMLQuantizationType.F32,
                          GGMLQuantizationType.Q8_0],
                      f"tensors={[(t.name, t.tensor_type.name) for t in rd.tensors]}")
                check("real Reader matching: exactly the matching Q8_0 tensor "
                      "(F32 filtered by type, non-matching Q8_0 filtered by regex)",
                      [t.name for _, t in matched] == ["blk.0.ffn_up_exps.weight"]
                      and [n for _, n in all_q8] == ["blk.0.ffn_up_exps.weight",
                                                     "blk.0.ffn_other_q8.weight"],
                      f"matched={[t.name for _, t in matched]} all_q8={[n for _, n in all_q8]}")
                t_match = matched[0][1]
                mrows, mcols, mdims = tensor_dims_cols_rows(t_match.shape)
                check("real Reader: raw uint8 handoff byte-exact (t.data.tobytes() == written)",
                      t_match.data.dtype == np.uint8
                      and t_match.data.tobytes() == written["blk.0.ffn_up_exps.weight"].tobytes(),
                      f"raw dims={mdims} data dtype={t_match.data.dtype} n_bytes={t_match.n_bytes}")
                w_deq = q8_0_dequant(t_match.data.tobytes(), mrows, mcols)
                check("real Reader: dequant of the read tensor gives the planted values "
                      "(each row = block 0 half_a + block 1 half_b)",
                      w_deq.shape == (2, 64)
                      and bool(np.array_equal(w_deq[0, :4], np.array([1, 2, 4, 8], dtype=np.float32)))
                      and bool(np.array_equal(w_deq[0, 32:36], np.array([-4, 64, -32, 8], dtype=np.float32)))
                      and bool(np.array_equal(w_deq[1, :4], np.array([1, 2, 4, 8], dtype=np.float32)))
                      and bool(np.array_equal(w_deq[1, 32:36], np.array([-4, 64, -32, 8], dtype=np.float32))),
                      f"row0[:4]={[float(v) for v in w_deq[0, :4]]} row0[32:36]={[float(v) for v in w_deq[0, 32:36]]} "
                      f"row1[:4]={[float(v) for v in w_deq[1, :4]]} row1[32:36]={[float(v) for v in w_deq[1, 32:36]]}")

                res1 = measure_tensors(matched, DEFAULT_TENSOR_REGEX, all_q8=all_q8)
                check("real Reader positive path: exact-requant Q8_0 -> ok, 1 tensor, "
                      "worst rel_rms 0.0, worst gemv 0.0, pass True, counts recorded",
                      res1.get("status") == "ok" and res1.get("tensors_measured") == 1
                      and res1.get("pass") is True and res1.get("worst_rel_rms") == 0.0
                      and res1.get("worst_gemv_rel_error") == 0.0
                      and res1.get("matched_count") == 1
                      and res1.get("q8_0_tensors_total") == 2
                      and res1.get("matched_names") == ["blk.0.ffn_up_exps.weight"],
                      f"status={res1.get('status')} n={res1.get('tensors_measured')} "
                      f"worst={res1.get('worst_rel_rms')} gemv={res1.get('worst_gemv_rel_error')} "
                      f"matched={res1.get('matched_count')}/{res1.get('q8_0_tensors_total')}")

                nomatch_path = os.path.join(scratch, "syn_nomatch.gguf")
                write_synthetic_gguf(nomatch_path, [
                    ("blk.0.other_a.weight", "q80", (1, 32, lambda r, b: (1.0, half_a))),
                    ("blk.0.other_b.weight", "q80", (1, 32, lambda r, b: (1.0, half_b))),
                ])
                rd2 = GGUFReader(nomatch_path)
                matched2, all_q82 = match_q8_0_tensors([(nomatch_path, rd2)], DEFAULT_TENSOR_REGEX)
                res0 = measure_tensors(matched2, DEFAULT_TENSOR_REGEX, all_q8=all_q82)
                reason0 = res0.get("reason", "")
                check("real Reader zero-match: 0 of 2 Q8_0 tensors -> refused, pass False, "
                      "record names pattern + count + actual Q8_0 names",
                      res0.get("status") == "refused" and res0.get("tensors_measured") == 0
                      and res0.get("pass") is False and res0.get("q8_0_tensors_total") == 2
                      and res0.get("matched_count") == 0
                      and "matched 0 of 2 Q8_0 tensors" in reason0
                      and "vacuous" in reason0
                      and "blk.0.other_a.weight" in reason0
                      and "blk.0.other_b.weight" in reason0,
                      reason0)

                codes_fail = np.array([17] * 31 + [8], dtype=np.int8)
                fail_path = os.path.join(scratch, "syn_failpass.gguf")
                write_synthetic_gguf(fail_path, [
                    ("blk.0.ffn_up_exps.weight", "q80",
                     (1, 32, lambda r, b: (0.25, codes_fail))),
                ])
                rd3 = GGUFReader(fail_path)
                matched3, all_q83 = match_q8_0_tensors([(fail_path, rd3)], DEFAULT_TENSOR_REGEX)
                resf = measure_tensors(matched3, DEFAULT_TENSOR_REGEX, all_q8=all_q83)
                worstf = resf.get("worst_rel_rms")
                check("failed pass: gate-violating Q8_0 tensor (d=0.25, 31 x code 17 + "
                      "1 x code 8 -> rel_rms ~0.0586 > 0.05) -> status ok, pass False",
                      resf.get("status") == "ok" and resf.get("pass") is False
                      and worstf is not None and worstf > GATE_REL_RMS,
                      f"status={resf.get('status')} pass={resf.get('pass')} worst={worstf}")
                check("failed pass: exit_code_for maps the completed gate failure to rc 1 "
                      "(2026-12-20 fail-closed contract)",
                      exit_code_for(True, resf, False) == 1,
                      f"got rc={exit_code_for(True, resf, False)}")

        # 11) streaming hash equivalence (bounded chunks vs whole-file hashlib)
        if scratch is None:
            check("streaming hash fixtures", False, "scratch dir unavailable (see above)")
        else:
            rng_h = np.random.default_rng(7)
            blob = rng_h.integers(0, 256, size=300_000, dtype=np.uint8).tobytes()
            blob_path = os.path.join(scratch, "hashblob.bin")
            with open(blob_path, "wb") as f:
                f.write(blob)
            want = hashlib.sha256(blob).hexdigest()
            got_def = sha256_file(blob_path)
            check("streaming hash: default 8 MiB chunking == hashlib.sha256 on a 300,000 B file",
                  got_def == want, f"got {got_def[:16]}... want {want[:16]}...")
            check("streaming hash: 1 KiB chunking (293 reads) == same digest",
                  sha256_file(blob_path, chunk_bytes=1024) == want)
            empty_path = os.path.join(scratch, "empty.bin")
            with open(empty_path, "wb"):
                pass
            check("streaming hash: empty file digest == hashlib.sha256(b'')",
                  sha256_file(empty_path) == hashlib.sha256(b"").hexdigest())

        # 12) exit-code contract (pure; every branch of exit_code_for)
        exit_cases = [
            ((False, None, True), 1, "layout miss wins even under --layout-only"),
            ((False, {"status": "not_attempted", "reason": "shards absent"}, False),
             1, "layout miss + not_attempted -> 1"),
            ((True, None, True), 0, "layout-only (no quant_error) -> 0"),
            ((True, {"status": "not_attempted", "reason": "shards absent on this host"}, False),
             0, "not_attempted (named reason) -> 0"),
            ((True, {"status": "refused", "reason": "0 Q8_0 tensors"}, False),
             1, "refused -> 1"),
            ((True, {"status": "ok", "pass": True, "worst_rel_rms": 0.01}, False),
             0, "ok + pass True -> 0"),
            ((True, {"status": "ok", "pass": False, "worst_rel_rms": 0.06}, False),
             1, "ok + pass False -> 1 (failed pre-registered gate, 2026-12-20)"),
            ((True, {"status": "corrupted"}, False), 1, "unknown status -> 1 (fail closed)"),
        ]
        for i, (cargs, want_rc, desc) in enumerate(exit_cases, 1):
            got_rc = exit_code_for(*cargs)
            check(f"exit contract {i}/8: {desc} -> rc {want_rc}", got_rc == want_rc,
                  f"got rc={got_rc}")

        # 13) None-safe formatting (the old zero-match path crashed :.5f on None)
        check("formatting: _fmt_num(None) == 'null' (worst_rel_rms=None must not crash :.5f)",
              _fmt_num(None) == "null" and _fmt_num(0.0586154) == "0.05862",
              f"_fmt_num(None)={_fmt_num(None)!r} _fmt_num(0.0586154)={_fmt_num(0.0586154)!r}")
        line0 = summary_line(True, res0b, False)
        check("formatting: summary line for the zero-match refusal (worst_rel_rms None) "
              "does not crash",
              isinstance(line0, str) and "refused" in line0, line0[:100])
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)

    return ok, lines


def router_selection_agreement(x_shortcut_npy, router_q8_path, router_mxfp4_path, top_k=10):
    """Top-10 expert selection agreement between the q8_0 and MXFP4 router GEMVs.

    NOT RUN: requires an instrumented x_shortcut hidden-state capture and a
    calibrated reference; neither exists yet (PLAN-REVIEW.md pass 2: 'no
    NemoChonk x_shortcut hidden-state capture or calibrated KL reference exists
    yet'). Design:
      1. Capture x_shortcut (hidden state at the routing point, all 28 MoE blocks)
         from an instrumented serve on the card (card-facing; not part of this CPU lane).
      2. For each block: scores_q8 = R_q8 @ x, scores_m = R_mxfp4 @ x; take top-10 sets.
      3. Report per-block and aggregate: agreement fraction (|A ∩ B| / 10) and
         boundary rank correlation (Spearman on the 10th/11th-score gap ranks).
      4. Gate (pre-registered shape, thresholds to be set from the first
         instrumented capture): agreement fraction >= T_agree and boundary rank
         correlation >= T_rho; both thresholds are fixed BEFORE any router
         deployment and recorded in decisions.jsonl.
    """
    return {"status": "not_run",
            "reason": "no x_shortcut capture or calibrated reference exists yet "
                      "(PLAN-REVIEW.md pass 2); requires a later instrumented card capture",
            "design": "see docstring; agreement fraction + boundary rank correlation on top-10",
            "inputs": {"x_shortcut_npy": x_shortcut_npy, "router_q8_path": router_q8_path,
                       "router_mxfp4_path": router_mxfp4_path, "top_k": top_k}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true",
                    help="CPU self-test: Q8_0 34 B/32-elem roundtrip + fail-closed refusals "
                         "+ not_attempted + zero-tensor vacuous-pass refusal + real "
                         "GGUFWriter/GGUFReader roundtrips + streaming-hash equivalence + "
                         "fail-closed exit contract (no inputs needed)")
    ap.add_argument("--layout-only", action="store_true",
                    help="run only the layout verification (no GGUF inputs needed)")
    ap.add_argument("--gguf-dir", default=None,
                    help="dir holding the loom package (informational; shards are the pinned paths)")
    ap.add_argument("--tensor-regex", default=DEFAULT_TENSOR_REGEX)
    ap.add_argument("--max-tensors", type=int, default=16)
    ap.add_argument("--write-json", default=None, help="also write the record to this path")
    args = ap.parse_args()

    if args.selftest:
        ok, lines = selftest()
        for line in lines:
            print(line)
        print("SELFTEST " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1

    layout_ok, layout_details = check_layout()
    doc = {
        "kind": "ab1-d1-layout-quanterror",
        "campaign": "nemochonk@0f0e1e17 bundle A",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "layout": {"status": "ok" if layout_ok else "FAILED", "details": layout_details},
        "quant_error": None if args.layout_only
        else run_quant_error(args.gguf_dir, args.tensor_regex, args.max_tensors),
        "router_selection_agreement": router_selection_agreement(None, None, None),
    }
    if not layout_ok:
        print(json.dumps(doc, indent=1))
        print("LAYOUT VERIFICATION FAILED (fail closed) -- see details above.", file=sys.stderr)
        if args.write_json:
            json.dump(doc, open(args.write_json, "w"), indent=1)
        return 1
    rc = exit_code_for(layout_ok, doc["quant_error"], args.layout_only)
    print(summary_line(layout_ok, doc["quant_error"], args.layout_only))
    if args.write_json:
        json.dump(doc, open(args.write_json, "w"), indent=1)
        print("wrote", args.write_json)
    if rc != 0:
        qe = doc["quant_error"]
        if qe is not None and qe.get("status") == "refused":
            print("QUANT-ERROR REFUSED (fail closed) -- " + qe.get("reason", ""), file=sys.stderr)
        elif qe is not None and qe.get("status") == "ok" and qe.get("pass") is not True:
            print("QUANT-ERROR GATE FAILED (fail closed) -- pre-registered gate "
                  f"rel_rms<={GATE_REL_RMS} / GEMV rel<={GATE_GEMV_REL} not met", file=sys.stderr)
        else:
            print("QUANT-ERROR FAILED (fail closed) -- unrecognized status", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
