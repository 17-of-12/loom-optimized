#!/usr/bin/env python3
"""chain3.py -- REPORT3: the writer in the chain, and geometry failures as refusals.

Extends REPORT2's reduced-shape L1 (far_zero -> far -> ts2) in two ways:

  1. The WRITER joins the chain: kv_prep_store -> far_zero -> far -> ts2. The writer
     (g_ink_kv_prep_store, arm_f_small.llm:23348, fp8 at 1,024 B/plane) takes k_in/v_in
     (tokens x 8 x 32 x 4 f32, pre-RMSNorm) and stores them through g_kv_offset8 into
     the arena; the readers then view exactly those bytes. The oracle scores the writer
     against oracle.writer_reference (the port of the kernel's RMSNorm-scale + e4m3
     store) and scores the readers against references built on the writer's ACTUAL
     writeback -- so "what the writer stored" and "what the readers view" are compared
     at both ends, not assumed equal.
  2. Geometry failures are expressed: before every run, bounds.py computes the maximum
     byte offset the kernel can reach from this fixture's constants and page map and
     compares it against the arena the spec hands the kernel; a reach >= the arena is
     REFUSED before running (trap 30/34 class). The f16 variant's readers (2,048 B/plane
     against an fp8-written arena) are the refusal case; the deployed fp8 pair is the
     pass case.

Modes:
  deployed  the fp8 program's own four kernels (compile1151_small), arena (2L+2) x
            pool x 1024. Must pass at every layer run.
  variant   the f16 window's kernels (apu-f16-arena-20261206/work/compile/f16.*):
            writer byte-identical to the deployed one (fp8), readers at 2,048 B/plane.
            --reader-arena fp8  -> the readers are handed the fp8-declared arena:
                                   bounds refusal, no run.
            --reader-arena f16  -> the readers are handed an arena at their own
                                   geometry (writer writeback + zero tail): in bounds,
                                   runs, and the oracle shows the split -- the readers'
                                   planes 2L/2L+1 windows sit entirely in bytes the
                                   writer never wrote, so their outputs match the
                                   zero-model reference and differ from the deployed
                                   chain's by the split magnitude.

Page maps: identity (REPORT2's fixture) or boundary (the run's referenced blocks
reversed -- the run's first tokens land on physical pool/16 - 1, so the max-slot term
sits on the arena's last byte; gen_inputs.page_map_of).

Usage:
  python3 chain3.py --mode deployed --layer 7 [--page-map identity|boundary]
  python3 chain3.py --mode variant  --layer 7 --reader-arena fp8|f16
  python3 chain3.py --mode deployed --layer 7 --control-perturb-kv
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi    # noqa: E402
import oracle as orcl      # noqa: E402
import bounds as bnd       # noqa: E402

PRESET_DEFAULT = "gfx1151"
VARIANT_WINDOW = "/home/user/projects/loom-optimized/tools/c2/apu-f16-arena-20261206/work"
VARIANT_PROGRAM = os.path.join(VARIANT_WINDOW, "ours_f16.llm")
VARIANT_SHA = "8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b"
VARIANT_COMPILE = os.path.join(VARIANT_WINDOW, "compile")


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def plane_windows(pool, layer, pb_writer, pb_reader):
    """The writer's and the reader's byte windows for the layer's two planes, and
    their overlap -- the direct 'what the writer stored vs what the reader views'
    geometry fact, independent of any run."""
    out = []
    for p in (2 * layer, 2 * layer + 1):
        w0, w1 = p * pool * pb_writer, (p + 1) * pool * pb_writer
        r0, r1 = p * pool * pb_reader, (p + 1) * pool * pb_reader
        out.append({"plane": p,
                    "writer_window": [w0, w1],
                    "reader_window": [r0, r1],
                    "overlap_bytes": max(0, min(w1, r1) - max(w0, r0))})
    return out


def score_float_file(path, expected):
    e = np.asarray(expected)
    raw = open(path, "rb").read()
    got = np.frombuffer(raw, dtype=e.dtype, count=e.size)
    row = orcl.compare(got, e)
    row["sha256"] = sha_bytes(raw)
    return row


def run_and_score(a, sh, kind, hsaco, out, arrays, suffix, bound=None,
                  stage_from=None, geom=None, layer=None):
    """One chain stage: spec -> bound check (refuse before running) -> run -> score.

    Returns the run record; a bounds refusal is recorded, never run."""
    d, spec = gi.write_run(sh, kind, a.preset, hsaco, out, arrays, suffix=suffix)
    rec = {"kind": kind, "hsaco": hsaco, "hsaco_sha256": gi.sha256_file(hsaco),
           "rundir": d, "suffix": suffix}
    if bound is not None:
        try:
            rec["bounds"] = bnd.check_spec(spec, bound)
        except bnd.BoundsRefusal as e:
            rec["bounds"] = e.as_dict()
            rec["bounds"]["refused_before_run"] = True
            return rec                      # fail closed: no run happens
    if stage_from:
        for name, src in stage_from.items():
            _patch_spec(d, name, src, kind)
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), a.preset, a.timeout,
                         log=os.path.join(d, "run.log"))
    rec["rc"] = rc
    rec["last"] = [l for l in txt.strip().split("\n") if l][-1] if txt else ""
    return rec


def _patch_spec(rundir, name, src, kind):
    """Stage a file from an earlier stage into rundir (role per the buffer's contract).
    Written buffers that are re-staged keep a role that copies them back only when the
    kernel writes them again; inputs are plain inputs."""
    roles = {"far": {"far_end": "rw"}, "ts2": {"out": "rw", "far_end": "input",
                                               "out_in": "input"}}
    p = os.path.join(rundir, "spec.json")
    spec = json.load(open(p))
    for arg in spec["args"]:
        if arg["type"] == "buffer" and arg["name"] == name:
            if kind == "far" and name == "far_end":
                arg["role"] = "rw"
                arg.pop("init", None)
            elif kind == "ts2" and name == "out":
                arg["role"] = "rw"
            else:
                arg["role"] = "input"
            break
    else:
        gi.die("chain3: no buffer arg %r in %s" % (name, rundir))
    with open(p, "w") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")
    shutil.copy2(src, os.path.join(rundir, "%s.raw" % name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--preset", default=PRESET_DEFAULT)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--mode", choices=["deployed", "variant"], default="deployed")
    ap.add_argument("--layer", type=int, default=7)
    ap.add_argument("--page-map", default="identity", choices=["identity", "boundary"])
    ap.add_argument("--reader-arena", default="f16", choices=["fp8", "f16"],
                    help="variant mode: the arena size the readers are handed")
    ap.add_argument("--control-perturb-kv", action="store_true",
                    help="rerun writer+ts2 with perturbed k_in/v_in: ts2's output must "
                         "move (the writer's data reaches the reader), far's must not")
    a = ap.parse_args()

    tag = "%s-L%d-%s%s" % (a.mode, a.layer, a.page_map,
                           "" if a.mode == "deployed" else "-r" + a.reader_arena)
    if a.control_perturb_kv:
        tag += "-pert"
    out = a.out or os.path.join(HERE, "runs", "chain3", tag)
    os.makedirs(out, exist_ok=True)

    layer, pmap = a.layer, a.page_map
    results = {"mode": a.mode, "layer": layer, "page_map": pmap, "stages": {}}

    # ------------------------------------------------------------- shape tables
    deployed_kernels = ("kv_prep_store", "far_zero", "far", "ts2")
    sh = gi.shape_table(gi.DEFAULT_PROGRAM, kernels=deployed_kernels, layer=layer,
                        page_map=pmap)
    arrays = gi.make_arrays(sh)
    results["shape"] = {k: v for k, v in sh.items() if k != "kernels"}
    results["program_sha256"] = sh["program_sha256"]

    # the writer's expected stores, host-side (the port of the kernel body)
    overlay = orcl.writer_reference(arrays["k_in"], arrays["v_in"], arrays["info"],
                                    arrays["origins"], sh)
    n_slots = len(overlay) // 2
    results["writer"] = {"overlay_slots": n_slots,
                         "planes": sorted({p for p, _ in overlay}),
                         "slots_min": min(s for _, s in overlay),
                         "slots_max": max(s for _, s in overlay)}

    # far's key domain, predicted host-side (needed for far's bound before any run)
    far_end_exp, covered = orcl.run_F_model(arrays["info"], arrays["tiles"], sh["tokens"])
    far_max_f = int(far_end_exp.max())

    # ------------------------------------------------------------- geometries
    geoms = {}
    for kind, sym in (("kv_prep_store", "g_ink_kv_prep_store"),
                      ("far", "g_ink_attention_flash2_far"),
                      ("ts2", "g_ink_attention_flash2_ts2")):
        geoms[kind] = bnd.kernel_geometry(sh["program"], sym)
    results["geometries"] = geoms
    pb_w = geoms["kv_prep_store"]["pos_bytes"]

    reader_sh, reader_geoms = sh, geoms
    if a.mode == "variant":
        # the readers' geometry comes from the variant program's own constants; its
        # launch signatures must be the reduced program's (the patch touched bodies)
        scopes_v = gi.parse_scopes(open(VARIANT_PROGRAM).read().split("\n"))
        scopes_r = gi.parse_scopes(open(gi.DEFAULT_PROGRAM).read().split("\n"))
        rsh = gi.shape_table(VARIANT_PROGRAM, kernels=("far", "ts2"), layer=layer,
                             expect_sha=VARIANT_SHA, page_map=pmap)
        for kind in ("far", "ts2"):
            if gi.launch_sig(gi.find_kernel(scopes_v, gi.KERNEL_SYM[kind]).body) != \
               gi.launch_sig(gi.find_kernel(scopes_r, gi.KERNEL_SYM[kind]).body):
                gi.die("variant %s launch signature differs from the reduced program" % kind)
            reader_geoms[kind] = bnd.kernel_geometry(VARIANT_PROGRAM, gi.KERNEL_SYM[kind])
        reader_sh = rsh
        results["variant_reader_geometry"] = reader_geoms
        results["variant_reader_plane_bytes"] = rsh["arena_plane_bytes"]

    # ------------------------------------------------------------- stage 1: writer
    hsaco_w = (os.path.join(VARIANT_COMPILE, "f16.g_ink_kv_prep_store.hsaco")
               if a.mode == "variant"
               else gi.find_hsaco(os.path.join(HERE, "compile1151_small"), "kv_prep_store"))
    bound_w = bnd.stage_bound("kv_prep_store", sh, arrays["origins"],
                              geoms["kv_prep_store"])
    rec_w = run_and_score(a, sh, "kv_prep_store", hsaco_w, out, arrays, "writer",
                          bound=bound_w)
    results["stages"]["writer"] = rec_w
    if "bounds" in rec_w and rec_w["bounds"].get("refused_before_run"):
        _finish(results, out)
        return 1
    if rec_w.get("rc") != 0:
        _finish(results, out)
        return 1

    # score the writer: writeback vs expected arena, byte-level and decoded
    arena_back = open(os.path.join(rec_w["rundir"], "arena.raw"), "rb").read()
    expected_arena = orcl.expected_arena(arrays["arena"], overlay, sh["pool"], pb_w)
    wscore = orcl.score_raw(arena_back, expected_arena)
    wscore["sha256_writeback"] = sha_bytes(arena_back)
    wscore["sha256_expected"] = sha_bytes(expected_arena.tobytes())
    # decoded agreement at the written slots (the e4m3 residual, if any)
    dec_got, dec_exp, n_slot_exact = [], [], 0
    for (plane, slot), row in overlay.items():
        off = (plane * sh["pool"] + slot) * pb_w
        g = np.frombuffer(arena_back[off:off + pb_w], np.uint8)
        e = np.asarray(row, np.uint8)
        n_slot_exact += int((g == e).all())
        dec_got.append(gi.fp8_e4m3_decode(g).astype(np.float64))
        dec_exp.append(gi.fp8_e4m3_decode(e).astype(np.float64))
    dg, de = np.concatenate(dec_got), np.concatenate(dec_exp)
    wscore["slots_exact"] = n_slot_exact
    wscore["slots_total"] = len(overlay)
    wscore["decoded_max_abs"] = float(np.abs(dg - de).max()) if dg.size else 0.0
    wscore["plane_windows_vs_reader_fp8"] = plane_windows(sh["pool"], layer, pb_w, pb_w)
    results["stages"]["writer"]["score"] = wscore

    arena_post = np.frombuffer(arena_back, np.uint8).copy()

    # ------------------------------------------------------------- stage 2: far_zero
    hsaco_fz = (os.path.join(VARIANT_COMPILE, "f16.g_ink_far_zero.hsaco")
                if a.mode == "variant"
                else gi.find_hsaco(os.path.join(HERE, "compile1151_small"), "far_zero"))
    rec_fz = run_and_score(a, sh, "far_zero", hsaco_fz, out, arrays, "far_zero")
    results["stages"]["far_zero"] = rec_fz
    if rec_fz.get("rc") != 0:
        _finish(results, out)
        return 1
    fe_zero = np.frombuffer(open(os.path.join(rec_fz["rundir"], "far_end.raw"), "rb").read(),
                            np.int32)
    results["stages"]["far_zero"]["score"] = {
        "n_exact": int((fe_zero == 0).sum()), "n": int(fe_zero.size),
        "sha256": sha_bytes(fe_zero.tobytes())}

    # ------------------------------------------------------------- stages 3/4: readers
    # the readers' arena: deployed -> the writer's writeback at fp8 geometry;
    # variant/f16 -> the writeback placed at fp8 offsets inside an arena at the
    # readers' own geometry, the tail zero (bytes the writer never wrote)
    pb_r = reader_geoms["far"]["pos_bytes"]
    reader_arena_size = (2 * layer + 2) * sh["pool"] * pb_r
    if a.mode == "variant" and a.reader_arena == "fp8":
        reader_arena_size = (2 * layer + 2) * sh["pool"] * pb_w   # the fp8-declared arena
    results["reader_arena"] = {"size_bytes": reader_arena_size,
                               "plane_bytes_reader": pb_r,
                               "writer_reachable_max": bound_w["max_offset"]}

    reader_arrays = dict(arrays)
    if reader_arena_size == arena_post.size:
        reader_arrays["arena"] = arena_post
    elif reader_arena_size > arena_post.size:
        full = np.zeros(reader_arena_size, np.uint8)
        full[:arena_post.size] = arena_post          # writer's fp8 data at fp8 offsets
        full[arena_post.size:] = 0                   # the tail: never written
        reader_arrays["arena"] = full
        results["reader_arena"]["zero_tail_bytes"] = reader_arena_size - arena_post.size
    else:
        gi.die("reader arena %d smaller than the writer's writeback %d"
               % (reader_arena_size, arena_post.size))

    rsh = reader_sh
    readers_run = not (a.mode == "variant" and a.reader_arena == "fp8")
    if not readers_run:
        # the refusal case: the variant readers are handed the fp8-declared arena.
        # Their specs must declare that size too (write_run validates the fixture
        # against the spec); the bound check then refuses before any run.
        for kind in ("far", "ts2"):
            for arg in rsh["kernels"][kind]["args"]:
                if arg["type"] == "buffer" and arg["name"] == "arena":
                    arg["size_bytes"] = reader_arena_size

    results["reader_view"] = {
        "plane_windows_vs_writer": plane_windows(sh["pool"], layer, pb_w, pb_r)}
    exp_r, r_arrays = None, None
    if readers_run:
        # k/v as each reader views them (its own geometry), from the arena it is handed
        k_view, v_view = orcl.reader_planes(reader_arrays["arena"], sh["pool"], layer,
                                            pb_r, reader_geoms["far"]["arena_elem"])
        results["reader_view"]["k_all_zero"] = bool(not k_view.any())
        results["reader_view"]["v_all_zero"] = bool(not v_view.any())
        # the reference is built on the bytes the readers' addressing names -- the
        # zero-model for the variant (its planes 2L/2L+1 sit in the unwritten tail),
        # the writer-overlay model for the deployed chain
        r_arrays = dict(arrays)
        r_arrays["k_plane"] = k_view
        r_arrays["v_plane"] = v_view
        exp_r = orcl.expectations(rsh, r_arrays, kinds=("far", "ts2"), chained=True)

    hsaco_r = {}
    for kind in ("far", "ts2"):
        hsaco_r[kind] = (os.path.join(VARIANT_COMPILE, "f16.g_ink_%s.hsaco"
                                      % ("attention_flash2_" + kind))
                         if a.mode == "variant"
                         else gi.find_hsaco(os.path.join(HERE, "compile1151_small"), kind))

    bound_r = {}
    for kind in ("far", "ts2"):
        bound_r[kind] = bnd.stage_bound(
            kind, rsh, reader_arrays["origins"], reader_geoms[kind],
            far_max_f=far_max_f)

    recs = {}
    for kind in ("far", "ts2"):
        # the arena write_run staged IS the reader's arena (deployed: the writer's
        # writeback; variant/f16: writeback + zero tail) -- re-staging the writer's
        # fp8-sized writeback here would truncate it (REPORT3 rev 1 bug: the harness
        # read 20 MB into the 40 MB buffer and the kernel read garbage past the file)
        stage_from = {}
        if kind == "ts2":
            for name in ("far_end", "out", "far_m", "far_l"):
                stage_from[name] = os.path.join(recs["far"]["rundir"], "%s.raw" % name)
        else:
            stage_from["far_end"] = os.path.join(rec_fz["rundir"], "far_end.raw")
        # the readers' spec comes from the readers' own shape table (variant geometry)
        rec = run_and_score(a, rsh, kind, hsaco_r[kind], out, reader_arrays, kind,
                            bound=bound_r[kind], stage_from=stage_from)
        recs[kind] = rec
        results["stages"][kind] = rec
        if rec.get("bounds", {}).get("refused_before_run") or rec.get("rc") != 0:
            continue
        # score against the model of the bytes the reader's addressing names
        rows = []
        for name in (("out", "far_m", "far_l", "far_end") if kind == "far" else ("out",)):
            key = (kind, name)
            if key not in exp_r:
                continue
            p = os.path.join(rec["rundir"], "%s.raw" % name)
            row = score_float_file(p, exp_r[key])
            row["buffer"] = name
            rows.append(row)
        rec["score"] = rows

    # ------------------------------------------------------------- control
    if a.control_perturb_kv:
        if a.mode != "deployed" or "far" not in recs or recs["far"].get("rc") != 0:
            gi.die("--control-perturb-kv needs a deployed chain whose far ran")
        rng_p = np.random.default_rng(0x5EED + gi.KV_IN_SEED_DELTA + 1)
        p_arrays = dict(arrays)
        p_arrays["k_in"] = rng_p.standard_normal((sh["tokens"], 8, 32, 4)).astype(np.float32)
        p_arrays["v_in"] = rng_p.standard_normal((sh["tokens"], 8, 32, 4)).astype(np.float32)
        overlay_p = orcl.writer_reference(p_arrays["k_in"], p_arrays["v_in"],
                                          p_arrays["info"], p_arrays["origins"], sh)
        rec_pw = run_and_score(a, sh, "kv_prep_store", hsaco_w, out, p_arrays,
                               "writer_pert", bound=bound_w)
        results["stages"]["writer_pert"] = rec_pw
        arena_p = open(os.path.join(rec_pw["rundir"], "arena.raw"), "rb").read()
        results["stages"]["writer_pert"]["score"] = orcl.score_raw(
            arena_p, orcl.expected_arena(p_arrays["arena"], overlay_p, sh["pool"], pb_w))
        rec_pt_arrays = dict(reader_arrays)
        rec_pt_arrays["arena"] = np.frombuffer(arena_p, np.uint8).copy()
        rec_pt = run_and_score(a, rsh, "ts2", hsaco_r["ts2"], out, rec_pt_arrays,
                               "ts2_pert", bound=bound_r["ts2"],
                               stage_from={"far_end": os.path.join(recs["far"]["rundir"], "far_end.raw"),
                                           "out": os.path.join(recs["far"]["rundir"], "out.raw"),
                                           "far_m": os.path.join(recs["far"]["rundir"], "far_m.raw"),
                                           "far_l": os.path.join(recs["far"]["rundir"], "far_l.raw")})
        results["stages"]["ts2_pert"] = rec_pt
        if rec_pt.get("rc") == 0:
            p_k, p_v = orcl.reader_planes(arena_p, sh["pool"], layer, pb_r,
                                          reader_geoms["far"]["arena_elem"])
            p_arrays2 = dict(r_arrays)
            p_arrays2["k_plane"], p_arrays2["v_plane"] = p_k, p_v
            exp_p = orcl.expectations(rsh, p_arrays2, kinds=("ts2",), chained=True)
            rec_pt["score"] = [dict(score_float_file(
                os.path.join(rec_pt["rundir"], "out.raw"), exp_p[("ts2", "out")]),
                buffer="out")]
            base_sha = results["stages"]["ts2"].get("score", [{}])[0].get("sha256")
            rec_pt["sha_differs_from_base"] = (rec_pt["score"][0]["sha256"] != base_sha)

    _finish(results, out)
    return 0


def _finish(results, out):
    with open(os.path.join(out, "chain3_results.json"), "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")
    print(json.dumps({"out": os.path.abspath(out),
                      "stages": {k: {kk: v.get(kk) for kk in ("rc", "last") if kk in v}
                                 for k, v in results["stages"].items()}}, indent=2))


if __name__ == "__main__":
    sys.exit(main())
