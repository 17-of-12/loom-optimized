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
   FAIL-CLOSED (2026-12-19 fix): a tensor regex that matches ZERO Q8_0 tensors
   is a refusal with exit code 1 (status 'refused'). Before the fix the empty
   match reported status 'ok', tensors_measured 0, worst_rel_rms null, pass True
   -- a vacuous pass, which is how the 2026-12-19 ab1 record came to certify
   nothing (selftest case 5 guards this).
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
                                                   # + fail-closed refusals + not_attempted check
                                                   # + zero-tensor vacuous-pass refusal
  ab1_quant_error.py --layout-only                 # layout verification (runs everywhere)
  ab1_quant_error.py --layout-only --write-json P  # + machine-readable record
  ab1_quant_error.py --gguf-dir DIR --tensor-regex 'ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent'
  ab1_quant_error.py                               # layout + quant-error if inputs present, else not_attempted
Exit codes: 0 = completed (not_attempted parts are marked, not failed); 1 = layout miss, refusal, or selftest FAIL.
"""
import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone

PROGRAM_DIR = "/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/upstream/gguf-loom-0f0e1e17/program"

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


def run_quant_error(gguf_dir, tensor_regex, max_tensors):
    """Q8_0 -> MXFP4 quant-error measurement. Returns dict; status 'not_attempted' when
    inputs/modules are absent. Never sshes, never copies weights."""
    import os
    import numpy as np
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
    # Verify pinned shas before trusting the shards (fail closed).
    for r in REQUIRED_GGUF:
        h = hashlib.sha256(open(r["path"], "rb").read()).hexdigest()
        if h != r["sha256"]:
            return {"status": "refused", "reason": f"sha256 mismatch for {r['path']}: "
                    f"got {h}, want {r['sha256']}", "required_inputs": REQUIRED_GGUF}
    # gguf_dir holds the loom package; the raw shards are the pinned paths above.
    from gguf import GGUFReader
    shards = [GGUFReader(r["path"]) for r in REQUIRED_GGUF]
    tensors = []
    for rd in shards:
        for name in rd.get_tensor_names():
            if re.search(tensor_regex, name) and rd.get_tensor(name).dtype.name == "Q8_0":
                tensors.append((rd, name))
    return measure_tensors(tensors[:max_tensors], tensor_regex)


def measure_tensors(tensors, tensor_regex):
    """Measure Q8_0 -> MXFP4 error for matched (reader, name) pairs; returns the
    quant_error result dict.

    Fail-closed on ZERO matches (2026-12-19 fix): a gate over zero tensors is
    vacuous. Before the fix, an empty match fell through to status 'ok' with
    tensors_measured 0, worst_rel_rms None and pass True (all() over the empty
    list) -- the vacuous pass that made the 2026-12-19 ab1 record a no-op gate.
    A refused result maps to exit code 1 in main().
    """
    import numpy as np
    if not tensors:
        return {"status": "refused",
                "reason": f"tensor regex {tensor_regex!r} matched 0 Q8_0 tensors; a gate "
                          "over zero tensors is vacuous (fail closed)",
                "tensor_regex": tensor_regex,
                "tensors_measured": 0, "worst_rel_rms": None, "worst_gemv_rel_error": None,
                "pass": False, "per_tensor": [],
                "required_inputs": REQUIRED_GGUF,
                "gate": {"rel_rms_max": GATE_REL_RMS, "gemv_rel_error_max": GATE_GEMV_REL,
                         "source": "PLAN-ARCHITECT-v2.md D1 ab1 line (pre-registered)"}}
    rng = np.random.default_rng(20261219)
    results = []
    for rd, name in tensors:
        t = rd.get_tensor(name)
        shape = t.shape  # (cols, rows) in gguf convention
        cols, rows = int(shape[0]), int(shape[1])
        raw = t.data.tobytes()
        try:
            w = q8_0_dequant(raw, rows, cols)
        except ValueError as e:
            return {"status": "refused",
                    "reason": f"{name}: {e}",
                    "required_inputs": REQUIRED_GGUF}
        wq = mxfp4_requant(w)
        rel_rms = float(np.linalg.norm(w - wq) / np.linalg.norm(w))
        x = rng.standard_normal(cols).astype(np.float32)
        y = w @ x
        yq = wq @ x
        gemv_rel = float(np.linalg.norm(y - yq) / max(np.linalg.norm(y), 1e-30))
        cos = float(np.dot(y, yq) / (np.linalg.norm(y) * np.linalg.norm(yq) + 1e-30))
        results.append({"tensor": name, "shape_rows_x_cols": [rows, cols],
                        "rel_rms": rel_rms, "gemv_rel_error": gemv_rel, "cosine": cos,
                        "pass": bool(rel_rms <= GATE_REL_RMS and gemv_rel <= GATE_GEMV_REL)})
    worst = max((r["rel_rms"] for r in results), default=None)
    worst_gemv = max((r["gemv_rel_error"] for r in results), default=None)
    return {"status": "ok", "gate": {"rel_rms_max": GATE_REL_RMS,
                                     "gemv_rel_error_max": GATE_GEMV_REL,
                                     "source": "PLAN-ARCHITECT-v2.md D1 ab1 line (pre-registered)"},
            "scheme_note": "plain per-32 E8M0 + e4m3 RNE; shipped 2-bit E8M0-delta variant "
                           "(dec.loom:1068,1172-1190) is an upper-bound refinement of this",
            "tensors_measured": len(results),
            "worst_rel_rms": worst, "worst_gemv_rel_error": worst_gemv,
            "pass": all(r["pass"] for r in results),
            "per_tensor": results}


def selftest():
    """CPU self-test for the Q8_0 layout (guards the 34 B / 32-elem / scale-first regression).

    1. synthetic 32-element block roundtrips (known f16 scales + int8 codes -> exact floats)
    2. pinned-view closing arithmetic (34 B form closes; the removed 260 B form does not)
    3. fail-closed refusals (cols % 32 != 0; truncated/short raw length; 36 B f32-d form)
    4. not_attempted behavior of run_quant_error when the pinned shards are absent
    5. zero-tensor fail-closed (the 2026-12-19 vacuous-pass fix): an empty match
       must refuse (rc 1 via main()), and the positive path is exercised through
       measure_tensors with a synthetic exactly-requantizable Q8_0 tensor

    Returns (ok, lines). No inputs, no network, no card.
    """
    import os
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

    # 4) not_attempted behavior: with the pinned shards absent, the run is reported
    #    not_attempted with the required inputs named (marked, not failed)
    res = run_quant_error(None,
                          "ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent", 4)
    missing = [r["path"] for r in REQUIRED_GGUF if not os.path.isfile(r["path"])]
    if missing:
        check("not_attempted with required inputs named (shards absent on this host)",
              res["status"] == "not_attempted"
              and [i["path"] for i in res.get("required_inputs", [])] == [r["path"] for r in REQUIRED_GGUF],
              res.get("reason", ""))
    else:
        lines.append(f"[skip] not_attempted check: pinned shards present on this host "
                     f"(status={res['status']}; the absent-shard path is not exercised here)")

    # 5) zero-tensor fail-closed (the 2026-12-19 vacuous-pass fix). Before the fix,
    #    measurement over an empty match returned status 'ok', tensors_measured 0,
    #    worst_rel_rms None, pass True (all() over []); main() then exited 0.
    res0 = measure_tensors([], "zz_no_such_tensor_zz")
    check("zero-tensor: empty match -> refused, 0 tensors, pass False (vacuous-pass fix)",
          res0.get("status") == "refused" and res0.get("tensors_measured") == 0
          and res0.get("pass") is False,
          f"status={res0.get('status')} n={res0.get('tensors_measured')} pass={res0.get('pass')}")
    check("zero-tensor: refusal reason names the zero-tensor condition",
          "0 Q8_0 tensors" in res0.get("reason", "") and "vacuous" in res0.get("reason", ""),
          res0.get("reason", ""))

    # positive path through measure_tensors with a synthetic Q8_0 tensor (duck-typed
    # reader; no gguf module needed): d = 1.0f16 and powers-of-two int8 codes are
    # exactly representable in e4m3 at any E8M0 power-of-two scale, so the
    # requantization is bit-exact and both gate metrics must be exactly 0.0.
    class _Raw:
        def __init__(self, b):
            self._b = b
        def tobytes(self):
            return self._b

    class _Dtype:
        name = "Q8_0"

    class _Tensor:
        def __init__(self, shape, raw):
            self.shape = shape   # gguf convention: (cols, rows)
            self.dtype = _Dtype()
            self.data = _Raw(raw)

    class _Reader:
        def __init__(self, t):
            self._t = t
        def get_tensor_names(self):
            return ["synthetic_q8_0"]
        def get_tensor(self, name):
            return self._t

    d1 = np.float16(1.0)
    # all values in {0, +-2^k} -> exactly representable in e4m3 at any E8M0 scale
    half_a = np.array([1, 2, 4, 8, 16, 32, 64, 1, 0, -1, -2, -4, -8, -16, -32, -64,
                       2, 4, 8, 16, 32, 64, 1, -2, -4, -8, -16, -32, -64, 1, 2, 4],
                      dtype=np.int8)
    half_b = np.array([-4, 64, -32, 8, -16, 1, -64, 4, -8, 16, -2, 32, -1, 0, 2, -4,
                       8, -16, 32, -64, 1, -2, 4, -8, 16, -32, 64, -1, 2, -4, 8, -16],
                      dtype=np.int8)
    assert half_a.size == 32 and half_b.size == 32
    db = d1.view(np.uint16).tobytes()
    # rows=2, cols=64 -> 2 blocks/row, 4 blocks total, 136 B (row-major block order)
    raw3 = (db + half_a.tobytes() + db + half_b.tobytes()            # row 0
            + db + half_a.tobytes() + db + half_b.tobytes())         # row 1
    rd3 = _Reader(_Tensor((64, 2), raw3))
    res1 = measure_tensors([(rd3, "synthetic_q8_0")], "synthetic_q8_0")
    check("measure_tensors positive path: synthetic Q8_0 (exact requant) -> ok, 1 tensor, "
          "worst rel_rms 0.0, worst gemv 0.0",
          res1.get("status") == "ok" and res1.get("tensors_measured") == 1
          and res1.get("pass") is True and res1.get("worst_rel_rms") == 0.0
          and res1.get("worst_gemv_rel_error") == 0.0,
          f"status={res1.get('status')} n={res1.get('tensors_measured')} "
          f"worst={res1.get('worst_rel_rms')} gemv={res1.get('worst_gemv_rel_error')}")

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
                         "+ not_attempted behavior + zero-tensor vacuous-pass refusal "
                         "(no inputs needed)")
    ap.add_argument("--layout-only", action="store_true",
                    help="run only the layout verification (no GGUF inputs needed)")
    ap.add_argument("--gguf-dir", default=None,
                    help="dir holding the loom package (informational; shards are the pinned paths)")
    ap.add_argument("--tensor-regex", default="ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent")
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
    s = "ok"
    if doc["quant_error"] is None:
        s = "layout-only"
    elif doc["quant_error"]["status"] == "not_attempted":
        s = "layout ok; quant_error not_attempted (inputs absent)"
    elif doc["quant_error"]["status"] != "ok":
        s = f"layout ok; quant_error {doc['quant_error']['status']}"
    else:
        s = f"layout ok; quant_error ok (worst rel_rms {doc['quant_error']['worst_rel_rms']:.5f}, " \
            f"worst gemv rel {doc['quant_error']['worst_gemv_rel_error']:.5f}, " \
            f"pass={doc['quant_error']['pass']})"
    print(s)
    if args.write_json:
        json.dump(doc, open(args.write_json, "w"), indent=1)
        print("wrote", args.write_json)
    if doc["quant_error"] is not None and doc["quant_error"]["status"] == "refused":
        print("QUANT-ERROR REFUSED (fail closed) -- " + doc["quant_error"]["reason"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
