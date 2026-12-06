#!/usr/bin/env python3
"""chain3_wconv.py -- run the CONVERTED variant (f16 writers + f16 readers, one
geometry end to end) through the L1 chain.

Driver only. It imports chain3/gen_inputs/oracle/bounds from the harness window
(apu-l1-harness-20261206/work); the only harness change it relies on is the
elem-aware fixture decode added to gen_inputs.make_arrays/shape_table (recorded in
REPORT.md -- fp8 behaviour is byte-identical: the reduced fixture's expected-arena
sha256 still equals the recorded deployed run's f9bc4af6...).

What the converted variant needs that chain3.py's two modes do not provide:

  * the WRITER at f16 geometry. chain3's variant mode scores the writer with
    orcl.writer_reference (the e4m3 store model, 1024 B rows); the converted writer
    (patch_f16_writers.py) stores fptrunc'd f16 at 2,048 B/plane, so this runner
    ports the store: the same RMSNorm-scale math, f16 (RNE) instead of e4m3 --
    writer_reference_f16 below.
  * ONE geometry end to end. Writer and readers agree at 2,048 B/plane, so the
    reader's arena IS the writer's writeback (no zero tail), the oracle's reference
    is built on the writer's ACTUAL writeback, and the zero-model failure signature
    (k_all_zero -- the quarantined variant's '100% match' that meant reading
    unwritten bytes) must be ABSENT: the readers must match the writeback-built
    reference and differ from a zero model.

Stages: writer -> far_zero -> far -> ts2, each bounds-checked before running
(bounds.py refuses before the emulator sees a kernel that reaches past its arena).
Plus a perturbation control (the writer's data must reach ts2: perturbed k_in/v_in
-> ts2's output sha must move) and a bounds-refusal demo (the converted kernels
handed the fp8-sized arena are refused before running).

Usage: python3 chain3_wconv.py [--layer 7] [--page-map identity|boundary]
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np

HARNESS = "/home/user/projects/loom-optimized/tools/c2/apu-l1-harness-20261206/work"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HARNESS)
import gen_inputs as gi    # noqa: E402
import oracle as orcl      # noqa: E402
import bounds as bnd       # noqa: E402
import chain3              # noqa: E402  (run_and_score, _patch_spec, score_float_file)

PROGRAM = os.path.join(HERE, "ours_f16_wconv.llm")
SHA = "38113dada3a55cfa9c5b48a3c0c243078fd519f5fa1bfcaf59d2fed689c7caf4"
COMPILE = os.path.join(HERE, "compile")
PB = 2048            # the converted geometry: every kernel, writer and reader alike
ELEM = "f16"
KINDS = ("kv_prep_store", "far_zero", "far", "ts2")
SYMS = {"kv_prep_store": "g_ink_kv_prep_store", "far_zero": "g_ink_far_zero",
        "far": "g_ink_attention_flash2_far", "ts2": "g_ink_attention_flash2_ts2"}


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def writer_reference_f16(k_in, v_in, info, origins, sh):
    """What the CONVERTED g_ink_kv_prep_store must have stored: {(plane, slot): row}.

    The port of the converted kernel body (ours_f16_wconv.llm, the writer def):
      live   = info[tok, 2] != 0
      slot   = physical*16 + pos%16,  physical = page_map[pos//16]   (g_kv_offset)
      k_row  = f16( k0 * min(qk_thr/(sqrt(sum k0^2) + eps), 1) )    per kv head
      v_row  = f16( v0 * rsqrt(sum v0^2 / 128 + eps) )
    stored at plane 2*layer (K) and 2*layer+1 (V), 2048 B rows (8 heads x 128 dims
    x 2 bytes). Identical scale math to orcl.writer_reference; the store is the
    kernel's vector.fptrunc f32->f16 (RNE) instead of the e4m3 encode. The device
    reduce order is not reproducible on the host; the f32 residual (~1e-7 relative)
    sits far below one f16 ULP (~1e-3 relative), so byte counts are reported, not
    assumed exact."""
    t = sh["tokens"]
    pool, layer = sh["pool"], sh["layer"]
    page_map = np.asarray(origins)[10:10 + sh["blocks"]]
    overlay = {}
    for tok in range(t):
        if int(info[tok, 2]) == 0:
            continue
        row, pos = int(info[tok, 0]), int(info[tok, 1])
        physical = int(page_map[pos // 16])
        slot = physical * 16 + pos % 16
        if slot >= pool:
            raise SystemExit("oracle: REFUSE page map slot %d >= pool %d" % (slot, pool))
        k0 = np.asarray(k_in[tok], np.float32).reshape(orcl.KVH, orcl.D)
        v0 = np.asarray(v_in[tok], np.float32).reshape(orcl.KVH, orcl.D)
        ktot = np.sum(k0 * k0, dtype=np.float32, axis=1)
        kn = np.sqrt(ktot.astype(np.float32), dtype=np.float32) + orcl.W_EPS
        kf = np.minimum(orcl.W_QK_THR / kn.astype(np.float32), np.float32(1.0))
        k16 = (k0 * kf[:, None]).astype(np.float32).astype(np.float16)
        vtot = np.sum(v0 * v0, dtype=np.float32, axis=1)
        vvr = (vtot.astype(np.float32) * orcl.W_INV_D) + orcl.W_EPS
        vir = np.float32(1.0) / np.sqrt(vvr.astype(np.float32), dtype=np.float32)
        v16 = (v0 * vir[:, None]).astype(np.float32).astype(np.float16)
        overlay[(2 * layer, slot)] = np.frombuffer(k16.reshape(-1).tobytes(), np.uint8)
        overlay[(2 * layer + 1, slot)] = np.frombuffer(v16.reshape(-1).tobytes(), np.uint8)
    return overlay


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--preset", default="gfx1151")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--layer", type=int, default=7)
    ap.add_argument("--page-map", default="identity", choices=["identity", "boundary"])
    a = ap.parse_args()

    tag = "wconv-L%d-%s" % (a.layer, a.page_map)
    out = a.out or os.path.join(HERE, "runs", tag)
    os.makedirs(out, exist_ok=True)

    layer, pmap = a.layer, a.page_map
    results = {"mode": "converted", "layer": layer, "page_map": pmap, "stages": {}}

    # ------------------------------------------------------------ shape + geometry
    sh = gi.shape_table(PROGRAM, tokens=128, context=1280, pool=1280, layer=layer,
                        page_map=pmap, kernels=KINDS, expect_sha=SHA)
    if sh["arena_plane_bytes"] != PB or sh["arena_elem"] != ELEM:
        gi.die("converted program derives plane %r elem %r, expected %d/%r"
               % (sh["arena_plane_bytes"], sh["arena_elem"], PB, ELEM))
    arrays = gi.make_arrays(sh)
    results["shape"] = {k: v for k, v in sh.items() if k != "kernels"}
    results["program_sha256"] = sh["program_sha256"]

    geoms = {k: bnd.kernel_geometry(PROGRAM, SYMS[k]) for k in ("kv_prep_store", "far", "ts2")}
    for k, g in geoms.items():
        if g["pos_bytes"] != PB or g["arena_elem"] != ELEM:
            gi.die("%s geometry %r/%r != converted %d/%r"
                   % (k, g["pos_bytes"], g["arena_elem"], PB, ELEM))
    results["geometries"] = geoms

    overlay = writer_reference_f16(arrays["k_in"], arrays["v_in"], arrays["info"],
                                   arrays["origins"], sh)
    n_slots = len(overlay) // 2
    results["writer"] = {"overlay_slots": n_slots,
                         "planes": sorted({p for p, _ in overlay}),
                         "slots_min": min(s for _, s in overlay),
                         "slots_max": max(s for _, s in overlay)}
    far_end_exp, _covered = orcl.run_F_model(arrays["info"], arrays["tiles"], sh["tokens"])
    far_max_f = int(far_end_exp.max())

    hsaco = {k: os.path.join(COMPILE, "wconv.%s.hsaco" % SYMS[k]) for k in KINDS}
    for k, h in hsaco.items():
        if not os.path.isfile(h):
            gi.die("missing compiled kernel %s (compile wconv.%s first)" % (h, SYMS[k]))
    results["hsaco_sha256"] = {k: gi.sha256_file(h) for k, h in hsaco.items()}

    # ------------------------------------------------------------ stage 1: writer
    bound_w = bnd.stage_bound("kv_prep_store", sh, arrays["origins"], geoms["kv_prep_store"])
    rec_w = chain3.run_and_score(a, sh, "kv_prep_store", hsaco["kv_prep_store"], out,
                                 arrays, "writer", bound=bound_w)
    results["stages"]["writer"] = rec_w
    if rec_w.get("bounds", {}).get("refused_before_run") or rec_w.get("rc") != 0:
        return _finish(results, out)
    arena_back = open(os.path.join(rec_w["rundir"], "arena.raw"), "rb").read()
    expected_arena = orcl.expected_arena(arrays["arena"], overlay, sh["pool"], PB)
    wscore = orcl.score_raw(arena_back, expected_arena)
    wscore["sha256_writeback"] = sha_bytes(arena_back)
    wscore["sha256_expected"] = sha_bytes(expected_arena.tobytes())
    dec_got, dec_exp, n_slot_exact = [], [], 0
    for (plane, slot), row in overlay.items():
        off = (plane * sh["pool"] + slot) * PB
        g = np.frombuffer(arena_back[off:off + PB], np.uint8)
        e = np.asarray(row, np.uint8)
        n_slot_exact += int((g == e).all())
        dec_got.append(np.frombuffer(g.tobytes(), np.float16).astype(np.float64))
        dec_exp.append(np.frombuffer(e.tobytes(), np.float16).astype(np.float64))
    dg, de = np.concatenate(dec_got), np.concatenate(dec_exp)
    wscore["slots_exact"] = n_slot_exact
    wscore["slots_total"] = len(overlay)
    wscore["decoded_max_abs"] = float(np.abs(dg - de).max()) if dg.size else 0.0
    wscore["plane_windows_vs_reader"] = chain3.plane_windows(sh["pool"], layer, PB, PB)
    results["stages"]["writer"]["score"] = wscore
    arena_post = np.frombuffer(arena_back, np.uint8).copy()

    # ------------------------------------------------------------ stage 2: far_zero
    rec_fz = chain3.run_and_score(a, sh, "far_zero", hsaco["far_zero"], out, arrays,
                                  "far_zero")
    results["stages"]["far_zero"] = rec_fz
    if rec_fz.get("rc") != 0:
        return _finish(results, out)
    fe_zero = np.frombuffer(open(os.path.join(rec_fz["rundir"], "far_end.raw"), "rb").read(),
                            np.int32)
    results["stages"]["far_zero"]["score"] = {
        "n_exact": int((fe_zero == 0).sum()), "n": int(fe_zero.size),
        "sha256": sha_bytes(fe_zero.tobytes())}

    # ------------------------------------------------------------ stages 3/4: readers
    # one geometry end to end: the reader's arena IS the writer's writeback
    need = (2 * layer + 2) * sh["pool"] * PB
    if arena_post.size != need:
        gi.die("writer writeback %d bytes != the readers' arena %d" % (arena_post.size, need))
    results["reader_arena"] = {"size_bytes": need, "plane_bytes_reader": PB,
                               "zero_tail_bytes": 0,
                               "writer_reachable_max": bound_w["max_offset"]}
    reader_arrays = dict(arrays)
    reader_arrays["arena"] = arena_post
    k_view, v_view = orcl.reader_planes(arena_post, sh["pool"], layer, PB, ELEM)
    results["reader_view"] = {
        "plane_windows_vs_writer": chain3.plane_windows(sh["pool"], layer, PB, PB),
        "k_all_zero": bool(not k_view.any()),
        "v_all_zero": bool(not v_view.any())}
    r_arrays = dict(arrays)
    r_arrays["k_plane"] = k_view
    r_arrays["v_plane"] = v_view
    exp_r = orcl.expectations(sh, r_arrays, kinds=("far", "ts2"), chained=True)

    bound_r = {k: bnd.stage_bound(k, sh, reader_arrays["origins"], geoms[k],
                                  far_max_f=far_max_f) for k in ("far", "ts2")}
    recs = {}
    for kind in ("far", "ts2"):
        stage_from = {}
        if kind == "ts2":
            for name in ("far_end", "out", "far_m", "far_l"):
                stage_from[name] = os.path.join(recs["far"]["rundir"], "%s.raw" % name)
        else:
            stage_from["far_end"] = os.path.join(rec_fz["rundir"], "far_end.raw")
        rec = chain3.run_and_score(a, sh, kind, hsaco[kind], out, reader_arrays, kind,
                                   bound=bound_r[kind], stage_from=stage_from)
        recs[kind] = rec
        results["stages"][kind] = rec
        if rec.get("bounds", {}).get("refused_before_run") or rec.get("rc") != 0:
            continue
        rows = []
        for name in (("out", "far_m", "far_l", "far_end") if kind == "far" else ("out",)):
            key = (kind, name)
            if key not in exp_r:
                continue
            row = chain3.score_float_file(os.path.join(rec["rundir"], "%s.raw" % name),
                                          exp_r[key])
            row["buffer"] = name
            rows.append(row)
        rec["score"] = rows

    # ------------------------------------------------------------ perturbation control
    rng_p = np.random.default_rng(0x5EED + gi.KV_IN_SEED_DELTA + 1)
    p_arrays = dict(arrays)
    p_arrays["k_in"] = rng_p.standard_normal((sh["tokens"], 8, 32, 4)).astype(np.float32)
    p_arrays["v_in"] = rng_p.standard_normal((sh["tokens"], 8, 32, 4)).astype(np.float32)
    overlay_p = writer_reference_f16(p_arrays["k_in"], p_arrays["v_in"],
                                     p_arrays["info"], p_arrays["origins"], sh)
    rec_pw = chain3.run_and_score(a, sh, "kv_prep_store", hsaco["kv_prep_store"], out,
                                  p_arrays, "writer_pert", bound=bound_w)
    results["stages"]["writer_pert"] = rec_pw
    arena_p = open(os.path.join(rec_pw["rundir"], "arena.raw"), "rb").read()
    results["stages"]["writer_pert"]["score"] = orcl.score_raw(
        arena_p, orcl.expected_arena(p_arrays["arena"], overlay_p, sh["pool"], PB))
    rec_pt_arrays = dict(reader_arrays)
    rec_pt_arrays["arena"] = np.frombuffer(arena_p, np.uint8).copy()
    rec_pt = chain3.run_and_score(a, sh, "ts2", hsaco["ts2"], out, rec_pt_arrays,
                                  "ts2_pert", bound=bound_r["ts2"],
                                  stage_from={"far_end": os.path.join(recs["far"]["rundir"], "far_end.raw"),
                                              "out": os.path.join(recs["far"]["rundir"], "out.raw"),
                                              "far_m": os.path.join(recs["far"]["rundir"], "far_m.raw"),
                                              "far_l": os.path.join(recs["far"]["rundir"], "far_l.raw")})
    results["stages"]["ts2_pert"] = rec_pt
    if rec_pt.get("rc") == 0:
        p_k, p_v = orcl.reader_planes(arena_p, sh["pool"], layer, PB, ELEM)
        p_r = dict(r_arrays)
        p_r["k_plane"], p_r["v_plane"] = p_k, p_v
        exp_p = orcl.expectations(sh, p_r, kinds=("ts2",), chained=True)
        rec_pt["score"] = [dict(chain3.score_float_file(
            os.path.join(rec_pt["rundir"], "out.raw"), exp_p[("ts2", "out")]), buffer="out")]
        base_sha = results["stages"]["ts2"].get("score", [{}])[0].get("sha256")
        rec_pt["sha_differs_from_base"] = (rec_pt["score"][0]["sha256"] != base_sha)

    # ------------------------------------------------------------ bounds-refusal demo
    # the converted kernels handed the fp8-sized arena: refused before running
    # (run_and_score stages the spec, bounds.py refuses, the emulator never sees it)
    sh8 = gi.shape_table(PROGRAM, tokens=128, context=1280, pool=1280, layer=layer,
                         page_map=pmap, kernels=KINDS, expect_sha=SHA,
                         arena_bytes=(2 * layer + 2) * sh["pool"] * 1024)
    arr8 = gi.make_arrays(sh8)
    rec_r8 = chain3.run_and_score(a, sh8, "kv_prep_store", hsaco["kv_prep_store"], out,
                                  arr8, "writer_fp8arena",
                                  bound=bnd.stage_bound("kv_prep_store", sh8,
                                                        arr8["origins"],
                                                        geoms["kv_prep_store"]))
    results["refusal_demo_fp8_arena"] = rec_r8
    return _finish(results, out)


def _finish(results, out):
    with open(os.path.join(out, "chain3_wconv_results.json"), "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")
    print(json.dumps({"out": os.path.abspath(out),
                      "stages": {k: {kk: v.get(kk) for kk in ("rc", "last") if kk in v}
                                 for k, v in results["stages"].items()}}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())