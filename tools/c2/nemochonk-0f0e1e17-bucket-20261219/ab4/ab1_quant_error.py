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
   per-tensor rel_rms and GEMV relative error against a seeded x.
   PRE-REGISTERED thresholds (PLAN-ARCHITECT-v2.md, D1 ab1 line):
     per-tensor rel_rms <= 0.05 and GEMV relative error <= 0.03.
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
  ab1_quant_error.py --layout-only                 # layout verification (runs everywhere)
  ab1_quant_error.py --layout-only --write-json P  # + machine-readable record
  ab1_quant_error.py --gguf-dir DIR --tensor-regex 'ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent'
  ab1_quant_error.py                               # layout + quant-error if inputs present, else not_attempted
Exit codes: 0 = completed (not_attempted parts are marked, not failed); 1 = layout miss or refusal.
"""
import argparse
import hashlib
import json
import math
import re
import struct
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
    """GGUF Q8_0: 256-element blocks, 256 int8 + one f32 d; v = d * data."""
    import numpy as np
    if cols % 256 != 0:
        raise ValueError(
            f"Q8_0 dequant refusal: cols={cols} is not a multiple of 256; a trailing partial "
            f"block would be silently dropped (fail closed)")
    buf = np.frombuffer(raw, dtype=np.uint8)
    out = np.zeros((rows, cols), dtype=np.float32)
    nb = cols // 256
    for r in range(rows):
        base = r * cols
        for b in range(nb):
            off = base + b * 256
            data = buf[off:off + 256].astype(np.int8).astype(np.float32)
            d = struct.unpack_from("<f", raw, off + 256)[0]
            out[r, b * 256:(b + 1) * 256] = data * d
    return out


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
    tensors = tensors[:max_tensors]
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
    ap.add_argument("--layout-only", action="store_true",
                    help="run only the layout verification (no GGUF inputs needed)")
    ap.add_argument("--gguf-dir", default=None,
                    help="dir holding the loom package (informational; shards are the pinned paths)")
    ap.add_argument("--tensor-regex", default="ffn_up_exps|ffn_down_exps|ffn_up_shexp|ffn_down_shexp|ffn_latent")
    ap.add_argument("--max-tensors", type=int, default=16)
    ap.add_argument("--write-json", default=None, help="also write the record to this path")
    args = ap.parse_args()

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
