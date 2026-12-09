#!/usr/bin/env python3
"""chain-gate.py -- the L1 chain gate: score any arm, get a verdict that can fail.

Promoted from the /tmp/q4-l1 prototype (sha256 913fd366...) on 2026-12-07. The
prototype scored four fixed controls out of scratch; this is the same metric, the same
thresholds (chain_metric.THRESH), with a --program/--kernel-map interface so it can
score ANY arm the harness can run, and with the fail-closed provenance checks a
committed gate needs. The metric itself lives in chain_metric.py; the driver that
produces run records is chain3.py; this file turns a run record into a verdict.

Why this exists: the harness records `n_exact` (bit-equality against an f64 host
oracle) but never judges it. That number is a rounding fingerprint -- a correct arm
scores ~1% and the known-bad layout split scores 100% against its own zero model:
read as a match-rate the metric is INVERTED for the controls (REPORT3/REPORT4 carry
the historical numbers; see the addenda there). This gate compares each device buffer
against the chain-contract oracle (what the readers must output if they see the
writer's stored K/V) and returns ACCEPT / REFUSE / BOUNDS-REFUSED.

Verdicts
  ACCEPT          every buffer inside its rounding class:
                    ts2.out  max_abs <= 5.0e-3 and n_gt_1e-2 == 0
                    far.out  max_abs <= 5.0e-2; far_m <= 1.0e-3; far_l <= 1.0e-2
                    far_end  integral-exact; NaN pattern clean both ways
                    writer   byte-exact against the host model (n_exact == n)
  REFUSE          any buffer outside its class (the layout split: 616x-10,000x over).
  BOUNDS-REFUSED  bounds.py refused a stage before running (reach >= arena): the
                  metric is not computable and is NOT faked -- this is a verdict,
                  not an error (the variant readers vs the fp8 arena).

Negative zero -- three policies, and the writer's byte-exact check reads two.
  The writer check compares stored bytes against the host model
  gen_inputs.fp8_e4m3_encode_rne, and that oracle NORMALISES negative zero: its
  sign OR is gated on `a > 0` (gen_inputs.py:201), so -0.0 encodes to 0x00 (+0).
  Two deployed writers PRESERVE the sign byte instead:
    * sign transfer (keeps 0x80): the NVFP4 descriptor-table dequant
      @g_nvfp4_deq16_low (deployed APU program c8ab834b..., llm.loom:63944-63990,
      magnitude LUT + independent 0x80808080 sign OR -- proven numerically equal
      to the arithmetic map, differing only in the zero sign, by
      apu-kv-fp4-20261207 NOTES.md §6), and the e2m1->e4m3fn widening
      certificate (lean-kernel:tmp/lark/lean/Lark/NumericFormats.lean,
      `widen_neg_zero : widen 8 = 0x80`, verifier commit 865bb76) which pins
      sign transfer;
    * normalisation (lands +0): the deployed arithmetic codebook path
      (llm.loom:401 -- the codebook's ninth entry reuses %k0, the +0 constant,
      instead of carrying a -0 entry), and the oracle itself (gen_inputs.py:201).
  Every policy decodes to numerical zero (0x00 -> +0.0, 0x80 -> -0.0;
  fp8_e4m3_decode, gen_inputs.py:205), so the divergence is invisible to every
  max_abs check and visible ONLY to the byte-exact one.  Consequence for this
  gate: an arm whose fixture carries an exact -0.0 (or a widened -0 byte) can
  mismatch the oracle at the zero's sign bit -- 0x80 vs 0x00, numerically zero
  -- and the byte-exact writer verdict flips on it.  The oracle is NOT changed
  to absorb this (a change would silently move every existing L1 baseline);
  the fp4 fixture instead carries codes 0x0/0x8 so the policy is checked, not
  assumed (apu-kv-fp4-20261207 NOTES.md §5), and a 0x00/0x80 mismatch at an
  otherwise byte-exact position is a POLICY divergence, not a rounding failure.
  The device's own fptrunc behaviour on an exact -0.0 is untested on this chain:
  the oracle's normalising gate is the harness's model of it, matched
  byte-for-byte only on nonzero fixture rows (REPORT3's writer runs).
Exit codes: 0 ACCEPT, 1 REFUSE, 2 BOUNDS-REFUSED, 3 invocation/record error (every
one a named refusal: map unreadable, program sha moved, record disagrees with the
target, hsaco drifted, fixtures missing, ...).

The record must come from a run of THIS target:
  --run-dir DIR   score an existing chain3 run record (default when omitted: the
                  deterministic runs/chain3/<tag> location; missing => refusal)
  --fresh         run the chain now (chain3.py, emulator) into --out or the default
                  location; refused if a record already exists there (never
                  overwrite a committed record)

--controls runs the calibration battery (deployed known-good ACCEPT, rebase
arm-under-test, variant-rf16 known-bad REFUSE, variant-rfp8 known-bad
BOUNDS-REFUSED) and exits 0 only if the controls separate as recorded. A gate whose
controls do not separate is not a gate.

Usage:
  python3 chain-gate.py --mode deployed --layer 7
  python3 chain-gate.py --kernel-map FILE --layer 7 [--run-dir DIR | --fresh]
  python3 chain-gate.py --program P --expect-sha S --hsaco-dir D [--run-dir DIR | --fresh]
  python3 chain-gate.py --mode variant --reader-arena fp8|f16 --layer 7
  python3 chain-gate.py --controls [--json PATH]
Any single-arm call accepts --json PATH to emit the full scoring record.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chain3                      # noqa: E402  (target resolution, hsaco_for)
import chain_metric as cm          # noqa: E402  (the metric)
import gen_inputs as gi            # noqa: E402

GATE_VERSION = "chain-gate/1 (promoted from /tmp/q4-l1 913fd366, 2026-12-07)"

# The controls battery (prototype CONTROLS, with the promoted record resolution).
CONTROLS = [
    # (label, role, chain3 args, expected verdict)
    ("deployed-L7-identity", "known-good",
     {"mode": "deployed", "layer": 7}, "ACCEPT"),
    ("rebase-fp8-L7-identity", "arm-under-test",
     {"mode": "program",
      "kernel_map": os.path.normpath(os.path.join(
          HERE, "..", "..", "apu-rebase-20261206", "kernel-map.l1.unpatched.json")),
      "layer": 7}, "ACCEPT"),
    ("variant-L7-identity-rf16", "known-bad",
     {"mode": "variant", "reader_arena": "f16", "layer": 7}, "REFUSE"),
    ("variant-L7-identity-rfp8", "known-bad",
     {"mode": "variant", "reader_arena": "fp8", "layer": 7}, "BOUNDS-REFUSED"),
]


def die(code, msg):
    sys.stderr.write("chain-gate: REFUSE %s: %s\n" % (code, msg))
    sys.exit(3)


def sha_file(path):
    return gi.sha256_file(path)


def tag_for(t, mode, layer, page_map, reader_arena):
    """The default run-record location, exactly as chain3.py names it."""
    if mode == "program":
        return "%s-L%d-%s" % (t["name"], layer, page_map)
    if mode == "variant":
        return "%s-L%d-%s-r%s" % (mode, layer, page_map, reader_arena)
    return "%s-L%d-%s" % (mode, layer, page_map)


def build_target(args):
    """Resolve the target through chain3's own loader (same named refusals)."""
    ns = argparse.Namespace(mode=args.mode, kernel_map=args.kernel_map,
                            program=args.program, expect_sha=args.expect_sha,
                            hsaco_dir=args.hsaco_dir)
    return chain3.resolve_target(ns)


def check_record_vs_target(rec, t, args):
    """Fail-closed provenance: the record must be a run of THIS target."""
    if rec.get("mode") != args.mode:
        die("MODE_MISMATCH", "record mode %r, asked for --mode %s"
            % (rec.get("mode"), args.mode))
    if args.mode == "variant":
        # the record must be a run of the reader-arena flag asked for: chain3 records
        # the size it handed the readers; f16-geometry readers over an f16 arena are
        # (2L+2)*pool*2048, over the fp8-declared arena (2L+2)*pool*1024
        ra = rec.get("reader_arena") or {}
        shp = rec.get("shape") or {}
        layer, pool = rec.get("layer"), shp.get("pool")
        if ra.get("size_bytes") and layer is not None and pool:
            want = (2 * layer + 2) * pool * (2048 if args.reader_arena == "f16" else 1024)
            if ra["size_bytes"] != want:
                die("VARIANT_ARENA_MISMATCH",
                    "record handed the readers %d bytes; --reader-arena %s at layer %d "
                    "pool %d implies %d" % (ra["size_bytes"], args.reader_arena, layer,
                                            pool, want))
    if t["expect_sha"] and rec.get("program_sha256") != t["expect_sha"]:
        die("RUN_PROGRAM_DISAGREES",
            "record program_sha256 %s, target pins %s (the record is a run of a "
            "different program than --program/--kernel-map name)"
            % (rec.get("program_sha256"), t["expect_sha"]))
    shp = rec.get("shape") or {}
    for k, want in (("tokens", cm.T), ("context", cm.CTX), ("pool", cm.POOL)):
        if shp.get(k) != want:
            die("SHAPE_UNSUPPORTED",
                "the metric is calibrated for tokens/context/pool %d/%d/%d; the "
                "record has %r (chain_metric.py docstring)"
                % (cm.T, cm.CTX, cm.POOL, shp.get(k)))
    # every stage that ran must still have the hsaco it recorded (no drifted objects)
    for kind, st in (rec.get("stages") or {}).items():
        if not isinstance(st, dict) or "hsaco_sha256" not in st:
            continue
        if kind not in t["kernel_sym"]:
            continue
        cur = chain3.hsaco_for(t, kind)
        if not os.path.isfile(cur):
            die("HSACO_MISSING", "stage %s: %s no longer exists" % (kind, cur))
        if sha_file(cur) != st["hsaco_sha256"]:
            die("HSACO_DRIFT",
                "stage %s: record pins %s, %s is now %s (the objects moved since "
                "the run; the record does not describe these binaries)"
                % (kind, st["hsaco_sha256"][:16], cur, sha_file(cur)[:16]))


def bounds_refusals(rec):
    out = {}
    for stage, st in (rec.get("stages") or {}).items():
        if not isinstance(st, dict):
            continue
        b = st.get("bounds") or {}
        if b.get("refused_before_run"):
            d = b.get("detail") or {}
            out[stage] = (d.get("margin"), b.get("code"), b.get("message", ""))
    return out


def stage_failure(rec):
    """A stage that failed without a bounds refusal is an infrastructure failure,
    not an arm verdict."""
    for stage, st in (rec.get("stages") or {}).items():
        if isinstance(st, dict) and st.get("rc") not in (0, None) \
                and not (st.get("bounds") or {}).get("refused_before_run"):
            return (stage, st.get("rc"), st.get("last", ""))
    return None


def score_arm(args, rec_path, t):
    """Score one run record. Returns (verdict, detail_dict, printed_lines)."""
    rec = json.load(open(rec_path))
    check_record_vs_target(rec, t, args)
    layers = rec.get("layer")
    if layers is None:
        die("RECORD_SCHEMA", "%s has no layer" % rec_path)
    lines = []

    ref = bounds_refusals(rec)
    stages = rec.get("stages") or {}
    if "writer" not in stages:
        die("RECORD_SCHEMA", "%s has no writer stage" % rec_path)
    if ref:
        margins = "; ".join("%s %s margin %s" % (s, c, m) for s, (m, c, _) in ref.items())
        w = ((stages.get("writer") or {}).get("score") or {})
        # the writer may still have run (the rfp8 control): show its writeback sha
        arena_sha = matches_dep = None
        w_rundir = (stages.get("writer") or {}).get("rundir")
        if w_rundir and os.path.isfile(os.path.join(w_rundir, "arena.raw")):
            arena_sha = cm.sha(open(os.path.join(w_rundir, "arena.raw"), "rb").read())
            matches_dep = arena_sha == cm.DEPLOYED_WRITEBACK_SHA
        detail = {"program_sha256": rec.get("program_sha256"),
                  "oracle_arena_sha256": arena_sha,
                  "oracle_arena_matches_deployed_reference": matches_dep,
                  "deployed_reference_sha256": cm.DEPLOYED_WRITEBACK_SHA,
                  "refused_stages": {s: {"margin": m, "code": c, "message": msg}
                                     for s, (m, c, msg) in ref.items()},
                  "writer_byte_exact": w.get("n_exact") == w.get("n")}
        lines.append("readers refused before running (%s); writer byte-exact=%s"
                     % (margins, detail["writer_byte_exact"]))
        return "BOUNDS-REFUSED", detail, lines
    fail = stage_failure(rec)
    if fail:
        die("STAGE_FAILED", "stage %s rc=%s: %s" % fail)
    for kind in ("far", "ts2"):
        if kind not in stages or not stages[kind].get("rundir"):
            die("RECORD_SCHEMA", "%s: no ran %s stage (not a bounds refusal)" % (rec_path, kind))

    # ---- the chain-contract oracle: this arm's own writer writeback -------------
    w_rundir = stages["writer"]["rundir"]
    arena_p = os.path.join(w_rundir, "arena.raw")
    if not os.path.isfile(arena_p):
        die("RUN_FIXTURES_MISSING", "writer writeback %s is absent (gitignored raw "
            "fixtures -- re-run with --fresh)" % arena_p)
    arena_wb = open(arena_p, "rb").read()
    arena_sha = cm.sha(arena_wb)
    w_rec = ((stages["writer"]).get("score") or {})
    if w_rec.get("sha256_writeback") and w_rec["sha256_writeback"] != arena_sha:
        die("RECORD_ARENA_INCONSISTENT",
            "writer rundir arena.raw is %s, the record says %s"
            % (arena_sha[:16], w_rec["sha256_writeback"][:16]))
    matches_dep = arena_sha == cm.DEPLOYED_WRITEBACK_SHA

    # ---- recompute the expectations and the error distributions -----------------
    ts2_rundir = stages["ts2"]["rundir"]
    far_rundir = stages["far"]["rundir"]
    for rd_dir in (ts2_rundir, far_rundir):
        for name in ("q", "info", "tiles", "origins"):
            if not os.path.isfile(os.path.join(rd_dir, name + ".raw")):
                die("RUN_FIXTURES_MISSING", "%s/%s.raw absent" % (rd_dir, name))
    inp_far = cm.load_inputs(far_rundir)
    inp = cm.load_inputs(ts2_rundir, full=True)
    for k in ("q", "info", "tiles", "origins"):
        if not np.array_equal(inp_far[k], inp[k]):
            die("FIXTURE_INCONSISTENT", "far and ts2 stages carry different %s" % k)
    if not os.path.isfile(os.path.join(ts2_rundir, "r.raw")):
        die("RUN_FIXTURES_MISSING", "ts2 stage lacks the full fixture (r/rel_bias/"
            "sinks/gate) -- cannot rebuild the chain expectation")
    exp = cm.chain_expectations(arena_wb, inp, layer=layers)

    oks, rows_out = [], {}
    # the effective reader geometry: the variant arm's readers come from another
    # program (chain3 records variant_reader_geometry); the numeric fidelity check
    # below applies only when that geometry IS the chain's (1024 B/plane fp8) --
    # for any other geometry the recorded score rows are a different expectation
    # (the zero model) by construction, and comparing them to the chain contract
    # would be comparing the inverted metric to the corrected one.
    eff_geom = rec.get("variant_reader_geometry") or rec.get("geometries") or {}
    chain_geom = (eff_geom.get("far", {}).get("pos_bytes") == cm.PB_FP8 and
                  eff_geom.get("ts2", {}).get("pos_bytes") == cm.PB_FP8)
    for stage, names in (("far", ("out", "far_m", "far_l", "far_end")),
                         ("ts2", ("out",))):
        rundir = ts2_rundir if stage == "ts2" else far_rundir
        rec_rows = {r["buffer"]: r for r in (stages[stage].get("score") or [])
                    if isinstance(r, dict) and "buffer" in r}
        stage_rows = {}
        for name in names:
            got, raw = cm.rd(rundir, name, np.int32 if name == "far_end" else np.float32)
            row = cm.dist_rows(got, exp[stage][name])
            row["sha256"] = cm.sha(raw)
            v = cm.verdict_one(stage, name, row)
            oks.append(v == "ACCEPT")
            lines.append("    %-4s %-8s %-8s exact=%6d/%-6d <=1e-3=%6d >1e-2=%6d "
                         "max_abs=%9.4g med_rel=%.1e" %
                         (stage, name, v.split(":")[0], row["n_exact"], row["n"],
                          row["n_le_1e-3"], row["n_gt_1e-2"], row["max_abs"],
                          row["med_rel"]))
            if v != "ACCEPT":
                lines[-1] += "   (%s)" % v.split(": ", 1)[1]
            stage_rows[name] = row
            # record consistency, part 1 (buffer identity, unconditional): the recorded
            # score row's sha must be the sha of the .raw buffer on disk now
            rr = rec_rows.get(name)
            if rr is None:
                die("RECORD_SCHEMA", "%s: recorded %s has no score row for %s"
                    % (rec_path, stage, name))
            if rr.get("sha256") and rr["sha256"] != row["sha256"]:
                die("RECORD_BUFFER_MOVED",
                    "%s.%s: recorded sha %s, the buffer on disk is %s (the run record "
                    "does not describe these bytes)"
                    % (stage, name, rr["sha256"][:16], row["sha256"][:16]))
            # record consistency, part 2 (numeric fidelity): only meaningful when the
            # recorded expectation was the chain contract itself
            if chain_geom:
                fid = cm.fidelity([rr], {name: row})
                if fid:
                    die("RECORD_FIDELITY", "recomputed %s.%s disagrees with the record: %s"
                        % (stage, name, "; ".join(fid)))
        rows_out[stage] = stage_rows
    if not chain_geom:
        self_scores = ["%s.%s %s/%s" % (st, r.get("buffer"), r.get("n_exact"), r.get("n"))
                       for st in ("far", "ts2")
                       for r in (stages[st].get("score") or [])
                       if isinstance(r, dict) and r.get("n")]
        lines.append("    NOTE recorded self-model scores for this arm (a different "
                     "expectation -- the zero model; INVERTED if read as match-rate): "
                     + ", ".join(self_scores))

    # writer leg, from the record (byte-level against the host model)
    wv = "ACCEPT" if w_rec.get("n_exact") == w_rec.get("n") else "REFUSE"
    oks.append(wv == "ACCEPT")
    lines.append("    writer byte-exact  %-8s %s/%s (slots %s/%s, decoded_max_abs %s)"
                 % (wv, w_rec.get("n_exact"), w_rec.get("n"),
                    w_rec.get("slots_exact"), w_rec.get("slots_total"),
                    w_rec.get("decoded_max_abs")))

    verdict = "ACCEPT" if all(oks) else "REFUSE"
    detail = {
        "program_sha256": rec.get("program_sha256"),
        "oracle_arena_sha256": arena_sha,
        "oracle_arena_matches_deployed_reference": matches_dep,
        "deployed_reference_sha256": cm.DEPLOYED_WRITEBACK_SHA,
        "rows": rows_out,
        "writer": {"n_exact": w_rec.get("n_exact"), "n": w_rec.get("n"),
                   "slots_exact": w_rec.get("slots_exact"),
                   "slots_total": w_rec.get("slots_total"),
                   "decoded_max_abs": w_rec.get("decoded_max_abs"),
                   "sha256_writeback": w_rec.get("sha256_writeback")},
        "far_zero": {"n_exact": ((stages.get("far_zero") or {}).get("score") or {}).get("n_exact"),
                     "n": ((stages.get("far_zero") or {}).get("score") or {}).get("n")},
    }
    return verdict, detail, lines


def fresh_run(args, t, out_dir):
    """Run the chain through chain3.py (the emulator), then return the record path."""
    rec_p = os.path.join(out_dir, "chain3_results.json")
    if os.path.exists(rec_p):
        die("RUN_EXISTS", "%s already holds a chain3 record -- the gate never "
            "overwrites a committed record; use --run-dir or --out" % out_dir)
    cmd = [sys.executable, os.path.join(HERE, "chain3.py"),
           "--mode", args.mode, "--layer", str(args.layer),
           "--page-map", args.page_map, "--timeout", str(args.timeout)]
    if args.mode == "variant":
        cmd += ["--reader-arena", args.reader_arena]
    if args.kernel_map:
        cmd += ["--kernel-map", args.kernel_map]
    if args.program:
        cmd += ["--program", args.program]
        if args.expect_sha:
            cmd += ["--expect-sha", args.expect_sha]
        if args.hsaco_dir:
            cmd += ["--hsaco-dir", args.hsaco_dir]
    if out_dir:
        cmd += ["--out", out_dir]
    sys.stderr.write("chain-gate: running chain3: %s\n" % " ".join(cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    sys.stderr.write(p.stdout)
    sys.stderr.write(p.stderr)
    if not os.path.isfile(rec_p):
        die("CHAIN_RUN_FAILED", "chain3.py rc=%s wrote no record at %s" % (p.returncode, rec_p))
    return rec_p


def emit_json(path, args, t, rec_path, verdict, detail, lines):
    rec = {"gate": GATE_VERSION,
           "gate_sha256": sha_file(os.path.abspath(__file__)),
           "metric": "chain_metric.THRESH (promoted prototype 913fd366)",
           "thresholds": {"%s.%s" % k: v for k, v in cm.THRESH.items()},
           "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "invocation": {k: v for k, v in vars(args).items()},
           "target": {"name": t["name"], "program": t["program"],
                      "program_sha256": t["expect_sha"], "kernel_map": t["map"],
                      "hsaco_dir": t["hsaco_dir"]},
           "record": {"path": os.path.abspath(rec_path), "sha256": sha_file(rec_path)},
           "verdict": verdict, "detail": detail, "lines": lines}
    with open(path, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    sys.stderr.write("chain-gate: wrote %s\n" % path)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["deployed", "variant", "program"], default=None,
                    help="default: program if --kernel-map/--program/--hsaco-dir is "
                         "given, else deployed")
    ap.add_argument("--kernel-map", default=None)
    ap.add_argument("--program", default=None)
    ap.add_argument("--expect-sha", default=None)
    ap.add_argument("--hsaco-dir", default=None)
    ap.add_argument("--layer", type=int, default=7)
    ap.add_argument("--page-map", default="identity", choices=["identity", "boundary"])
    ap.add_argument("--reader-arena", default="f16", choices=["fp8", "f16"])
    ap.add_argument("--run-dir", default=None,
                    help="score an existing chain3 run record (default: the "
                         "deterministic runs/chain3/<tag> location)")
    ap.add_argument("--fresh", action="store_true",
                    help="run the chain now (chain3.py, emulator); refused if a "
                         "record already exists at the target location")
    ap.add_argument("--out", default=None, help="--fresh: where to write the run")
    ap.add_argument("--timeout", type=int, default=600, help="--fresh: per-stage timeout")
    ap.add_argument("--json", default=None, help="write the full scoring record here")
    ap.add_argument("--controls", action="store_true",
                    help="run the calibration battery instead of scoring one arm")
    args = ap.parse_args()
    if args.mode is None:
        args.mode = "program" if (args.kernel_map or args.program or args.hsaco_dir) \
            else "deployed"

    if args.controls:
        return battery(args)

    t = build_target(args)
    if args.run_dir and args.fresh:
        die("MODE_CONFLICT", "--run-dir and --fresh are exclusive")
    if args.run_dir:
        rec_path = os.path.join(args.run_dir, "chain3_results.json")
        if not os.path.isfile(rec_path):
            die("RECORD_MISSING", "%s has no chain3_results.json" % args.run_dir)
    else:
        default_dir = os.path.join(HERE, "runs", "chain3",
                                   tag_for(t, args.mode, args.layer, args.page_map,
                                           args.reader_arena))
        if args.fresh:
            rec_path = fresh_run(args, t, args.out or default_dir)
        else:
            rec_path = os.path.join(default_dir, "chain3_results.json")
            if not os.path.isfile(rec_path):
                die("CHAIN_RUN_MISSING",
                    "no chain3 record at %s -- run with --fresh (emulator) or point "
                    "--run-dir at an existing record" % default_dir)

    verdict, detail, lines = score_arm(args, rec_path, t)
    print("chain-gate: %s" % GATE_VERSION)
    print("target:    %s  program %s" % (t["name"], (detail.get("program_sha256") or "?")[:16]))
    print("record:    %s" % os.path.abspath(rec_path))
    print("oracle:    arm writer writeback sha256 %s%s"
          % ((detail.get("oracle_arena_sha256") or "?")[:16],
             " == deployed reference" if detail.get("oracle_arena_matches_deployed_reference")
             else " != deployed reference (FINDING: the writer's arena moved)"
             if detail.get("oracle_arena_sha256") else " (not computed)"))
    print("thresholds: %s" % json.dumps({f"{s}.{b}": v for (s, b), v in cm.THRESH.items()}))
    print("VERDICT: %s" % verdict)
    print("\n".join(lines))
    if args.json:
        emit_json(args.json, args, t, rec_path, verdict, detail, lines)
    return {"ACCEPT": 0, "REFUSE": 1, "BOUNDS-REFUSED": 2}[verdict]


def battery(args):
    """The calibration battery: the controls must separate as recorded."""
    results, all_ok = [], True
    for label, role, cargs, expected in CONTROLS:
        cargs = dict(cargs, page_map="identity", reader_arena=cargs.get("reader_arena", "f16"),
                     kernel_map=cargs.get("kernel_map"), program=None, expect_sha=None,
                     hsaco_dir=None, run_dir=None, fresh=False, out=None, timeout=600)
        try:
            t = build_target(argparse.Namespace(**cargs))
        except SystemExit:
            results.append((label, role, "ERROR", expected))
            all_ok = False
            continue
        rec_path = os.path.join(HERE, "runs", "chain3",
                                tag_for(t, cargs["mode"], cargs["layer"],
                                        cargs["page_map"], cargs["reader_arena"]),
                                "chain3_results.json")
        if not os.path.isfile(rec_path):
            sys.stderr.write("chain-gate: control %s: no record at %s\n" % (label, rec_path))
            results.append((label, role, "NO-RECORD", expected))
            all_ok = False
            continue
        try:
            verdict, _detail, _lines = score_arm(argparse.Namespace(**cargs), rec_path, t)
        except SystemExit:
            verdict = "ERROR"
        if role == "arm-under-test":
            ok = True          # printed for the record, not gated (as in the prototype)
        else:
            ok = (verdict == expected)
        results.append((label, role, verdict, expected))
        all_ok &= ok
        print("%-26s %-14s %-14s (expected %s)%s"
              % (label, role, verdict, expected, "" if ok else "  <-- CONTROL FAILED"))
    print()
    print("CONTROLS: %s" % ("PASS -- the gate accepts the known-good and refuses the "
                            "known-bad" if all_ok else
                            "FAIL -- the gate does not separate the controls"))
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"gate": GATE_VERSION,
                       "gate_sha256": sha_file(os.path.abspath(__file__)),
                       "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                       "controls": [{"label": l, "role": r, "verdict": v, "expected": e}
                                    for l, r, v, e in results],
                       "pass": all_ok}, f, indent=1)
            f.write("\n")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
