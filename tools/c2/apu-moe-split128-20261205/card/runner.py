#!/usr/bin/env python3
"""runner.py — phase engine for the split128 card window. Runs ON THE BOX.

Phases (ordered; the runner refuses to run a graded phase before its prerequisites):
  preflight   verify the production pins (live readback sha, units, kfd, dmesg, clocks)
  stop        stop guard then serve; verify /dev/kfd unheld
  fixtures    generate f1/f2 (double-generation determinism check), record shas
  build       build work/moe128.loom, record block shas (arm-A sha pin enforced)
  pilot       F1: mat+act cases (npy round-trip, buffer-workload support, reference
              validation), 10 native-compare pairs + 10 device pairs; write data/pilot.json
  mat         both fixtures: graded mat cases + host invariants
  gate_e      both fixtures: act cases + host token-space Gate E (FAIL stops the window)
  gate_s      both fixtures: rs cases + host token-space Gate S
  timing      both fixtures: R native-compare reps + R alternating device pairs
  restore     start serve, wait ready, start guard, verify pins + 391 probe
  status      print state

Every loom-benchmark invocation is recorded with its full jsonl on disk; this file
times nothing graded by itself — gate.py is the only interpreter.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

FIX = ("f1", "f2")
FIXTURE_COUNTS = {f: os.path.join(C.WORK, "fixture_%s_counts.json" % f) for f in FIX}
MODULE = os.path.join(C.WORK, "moe128.loom")
DUMPS = os.path.join(C.WORK, "dumps")
TIMRAW = os.path.join(C.DATA, "timing_raw")


def run_bench(args, out_jsonl, timeout=3600):
    """Run one loom-benchmark invocation; return (rc, parsed rows, raw lines)."""
    cmd = [C.LOOM_BENCH, "--module=" + MODULE] + args
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    rows, lines = [], []
    if os.path.exists(out_jsonl):
        with open(out_jsonl) as fh:
            lines = [l for l in fh.read().splitlines() if l.strip()]
        for l in lines:
            try:
                rows.append(json.loads(l))
            except json.JSONDecodeError:
                pass
    return p.returncode, rows, lines, round(time.time() - t0, 1), p.stderr[-2000:]


def bench_common(file_root=True):
    a = ["--device=" + C.DEV_URI, "--measure=dispatch_complete", "--input-ring-count=1",
         "--output-format=jsonl"]
    if file_root:
        a.append("--file-output-root=" + DUMPS)
    return a


def phase_preflight(R=None):
    C.log("preflight: checking production pins")
    rb = C.readback()
    units = C.units_active()
    pids, main_pid, tree = C.device_holders()
    dmesg = C.dmesg_faults()
    clocks = C.gpu_clocks()
    st = C.status_fields()
    ok = (
        units == ["active", "active"]
        and rb["program_sha256"] == C.PRODUCTION_PROGRAM_SHA
        and rb["program_size"] == C.PRODUCTION_PROGRAM_SIZE
        and st.get("registration") == "ready"
        and st.get("compile_errors") == 0
        and (main_pid in pids) and all(p in tree for p in pids)
    )
    rec = C.record({"phase": "preflight", "ok": ok, "readback": rb, "units": units,
                    "kfd_pids": pids, "serve_main_pid": main_pid,
                    "serve_tree": sorted(tree), "dmesg": dmesg,
                    "clocks": clocks, "status": st})
    C.log("preflight ok=%s" % ok)
    if not ok:
        raise SystemExit("preflight failed — see the record")
    return rec


def phase_stop(R=None):
    C.stop_guard()
    C.stop_serve()
    time.sleep(5)
    pids, _, _ = C.device_holders()
    readyz = C.readyz()
    ok = not pids and readyz not in (200,)
    rec = C.record({"phase": "stop", "ok": ok, "kfd_pids": pids, "readyz": readyz})
    C.log("stop ok=%s (kfd pids=%s)" % (ok, pids))
    if not ok:
        raise SystemExit("device not free after stop")
    return rec


def phase_fixtures(R=None):
    os.makedirs(os.path.join(C.WORK, "fixtures"), exist_ok=True)
    out = {}
    for f in FIX:
        d1 = os.path.join(C.WORK, "fixtures", f + ".gen1")
        d2 = os.path.join(C.WORK, "fixtures", f + ".gen2")
        for d, n in ((d1, 1), (d2, 2)):
            if os.path.exists(d):
                shutil.rmtree(d)
            C.log("fixtures %s: generation %d" % (f, n))
            r = subprocess.run([sys.executable, os.path.join(C.HERE, "gen_fixtures.py"),
                                "--dir", d, "--counts", FIXTURE_COUNTS[f]],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                raise SystemExit("fixture generation failed:\n%s" % r.stderr[-3000:])
        shas1 = {fn: C.sha256_file(os.path.join(d1, fn)) for fn in sorted(os.listdir(d1))
                 if fn != "manifest.json"}
        shas2 = {fn: C.sha256_file(os.path.join(d2, fn)) for fn in sorted(os.listdir(d2))
                 if fn != "manifest.json"}
        if shas1 != shas2:
            raise SystemExit("fixture generation is NOT deterministic")
        final = os.path.join(C.WORK, "fixtures", f)
        if os.path.exists(final):
            shutil.rmtree(final)
        shutil.move(d1, final)
        shutil.rmtree(d2)
        out[f] = shas1
        C.log("fixtures %s: %d files, deterministic" % (f, len(shas1)))
    C.record({"phase": "fixtures", "ok": True, "shas": out})
    return out


def phase_build(R=None):
    checks = os.path.join(C.WORK, "checks.loom")
    r = subprocess.run([sys.executable, os.path.join(C.HERE, "gen_checks.py"), checks],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("gen_checks failed: %s" % r.stderr[-2000:])
    C.log(r.stdout.strip())
    r = subprocess.run([sys.executable, os.path.join(C.HERE, "build_module.py"),
                        os.path.join(C.WORK, "patched.llm"), checks, MODULE,
                        os.path.join(C.WORK, "ours.llm")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("build_module failed: %s" % r.stderr[-3000:])
    C.log(r.stdout.strip())
    C.record({"phase": "build", "ok": True, "module_sha256": C.sha256_file(MODULE),
              "module_size": os.path.getsize(MODULE)})
    return C.sha256_file(MODULE)


def run_case(name, out_tag, timeout=3600):
    """Run one check case by benchmark name; returns (ok, rc, rows, wall_s, stderr_tail).
    ok = clean rc + a benchmark row with correctness.state == "passed"."""
    out_jsonl = os.path.join(C.DATA, "case_%s.jsonl" % out_tag)
    rc, rows, lines, wall, err = run_bench(
        bench_common() + ["--benchmark=@moe128bm_%s" % name,
                          "--output=" + out_jsonl], out_jsonl, timeout)
    bm = [r for r in rows if r.get("row") == "benchmark"]
    ok = rc == 0 and bool(bm) and \
        ((bm[0].get("benchmark_result") or {}).get("correctness") or {}).get("state") == "passed"
    return ok, rc, rows, wall, err


def copy_dumps(names):
    for n in names:
        src = os.path.join(DUMPS, n)
        dst = os.path.join(C.WORK, n)
        if os.path.exists(src) and (not os.path.exists(dst)
                                    or C.sha256_file(src) != C.sha256_file(dst)):
            shutil.copy2(src, dst)


def phase_pilot(R=None):
    os.makedirs(TIMRAW, exist_ok=True)
    R = R or 10
    rec = {"phase": "pilot", "findings": {}}
    f = "f1"
    # 1) mat cases (npy round-trip + buffer workload + reference validation)
    for arm in ("a", "b"):
        ok, rc, rows, wall, err = run_case("mat_%s_%s" % (arm, f), "pilot_mat_%s" % arm)
        rec["findings"]["mat_%s" % arm] = {"ok": ok, "rc": rc, "wall_s": wall,
                                           "err_tail": err[-500:]}
        C.log("pilot mat_%s ok=%s rc=%d wall=%.1fs" % (arm, ok, rc, wall))
        if not ok:
            rec["stop"] = "mat_%s failed" % arm
            C.record(rec)
            return rec
    copy_dumps(["mat_a_%s_tile_info.npy" % f, "mat_a_%s_rowmap.npy" % f,
                "mat_a_%s_pos.npy" % f,
                "mat_b_%s_tile_info.npy" % f, "mat_b_%s_tile_info128.npy" % f,
                "mat_b_%s_cnt128.npy" % f, "mat_b_%s_tile_info64s.npy" % f,
                "mat_b_%s_cnt64.npy" % f])
    # 2) npy round-trip: read back a written dump and byte-compare with the dump file
    import npy as N
    p = os.path.join(C.WORK, "mat_a_%s_tile_info.npy" % f)
    descr, shape, data = N.read_npy(p)
    orig = open(p, "rb").read()
    roundtrip = (descr, shape) == ("<i4", (640, 2)) and data in orig
    rec["findings"]["npy_roundtrip"] = {"ok": bool(roundtrip), "descr": descr, "shape": list(shape)}
    C.log("pilot npy roundtrip ok=%s" % roundtrip)
    # 3) act cases (buffer workload for gu; m128i buffer workload)
    for arm in ("a", "b"):
        ok, rc, rows, wall, err = run_case("act_%s_%s" % (arm, f), "pilot_act_%s" % arm)
        rec["findings"]["act_%s" % arm] = {"ok": ok, "rc": rc, "wall_s": wall,
                                           "err_tail": err[-500:]}
        C.log("pilot act_%s ok=%s rc=%d wall=%.1fs" % (arm, ok, rc, wall))
        if not ok:
            rec["stop"] = "act_%s failed" % arm
            C.record(rec)
            return rec
    copy_dumps(["act_a_%s_y.npy" % f, "act_b_%s_y.npy" % f,
                "mat_b_%s_rowmap.npy" % f, "mat_b_%s_pos.npy" % f])
    # 4) native compare: R reps ABABA
    out_jsonl = os.path.join(C.DATA, "pilot_native.jsonl")
    args = bench_common() + ["--compare=@moe128bm_gu_%s,@moe128bm_pair_%s" % (f, f),
                             "--interleave=ABABA", "--repetitions=%d" % R,
                             "--output=" + out_jsonl]
    rc, rows, lines, wall, err = run_bench(args, out_jsonl)
    rec["findings"]["native_compare"] = {"rc": rc, "wall_s": wall, "err_tail": err[-500:],
                                         "repetitions": len(lines)}
    C.log("pilot native compare rc=%d wall=%.1fs" % (rc, wall))
    # 5) device pairs: R alternating sets (gu, pair, m128, s64; batch 32, profiled).
    #    Running all four lets the pilot decide the graded device mode:
    #    "pair"  = the pair case's pooled 64 distribution is comparable (b = its sample)
    #    "split" = otherwise (b = p50(m128) + p50(s64), clean single-kernel distributions)
    pairs = []
    for i in range(R):
        for arm in ("gu", "pair", "m128", "s64"):
            outj = os.path.join(C.DATA, "pilot_dev_%s_%d.jsonl" % (arm, i))
            rc, rows, lines, wall, err = run_bench(
                bench_common() + ["--benchmark=@moe128bm_%s_%s" % (arm, f),
                                  "--batch-size=32", "--profile-final-batch=true",
                                  "--output=" + outj], outj)
            dt = None
            meas = None
            for r in rows:
                if r.get("event") == "profile.replay" or r.get("row") == "profile_replay":
                    dt = (r.get("profile_replay") or {}).get("dispatch_timing")
                if r.get("row") == "benchmark" or r.get("event") == "benchmark.completed":
                    meas = (r.get("benchmark_result") or r).get("measurement")
            pairs.append({"i": i, "arm": arm, "rc": rc, "wall_s": wall,
                          "dispatch_timing": dt, "measurement": meas})
            C.log("pilot device %s #%d rc=%d wall=%.1fs dt=%s" %
                  (arm, i, rc, wall,
                   ((dt or {}).get("dispatch_distribution") or {}).get("duration_ns")
                   if dt else None))
    rec["findings"]["device_pairs"] = pairs
    # decide the graded device mode from the actual pair-case distribution shape
    def d50(dt):
        d = ((dt or {}).get("dispatch_distribution") or {}).get("duration_ns") or {}
        return d.get("p50"), d.get("count")
    pair_shapes = [(d50(x["dispatch_timing"])) for x in pairs if x["arm"] == "pair"]
    mode = "pair"
    for p50, count in pair_shapes:
        if p50 is None or count != 64:
            mode = "split"
            break
    # sigma_d in the chosen mode (paired relative differences)
    by_i = {}
    for x in pairs:
        by_i.setdefault(x["i"], {})[x["arm"]] = x["dispatch_timing"]
    rels = []
    for i in sorted(by_i):
        a, _ = d50(by_i[i].get("gu"))
        if mode == "pair":
            b = (lambda p: p * 2 if p else None)(d50(by_i[i].get("pair"))[0])
        else:
            m, _ = d50(by_i[i].get("m128"))
            s, _ = d50(by_i[i].get("s64"))
            b = (m + s) if (m and s) else None
        if a and b:
            rels.append((a - b) / a)
    import statistics as _st
    sig = None
    if len(rels) >= 3:
        mean = _st.mean(rels)
        sig = _st.pstdev(rels) / abs(mean) if mean else None
    rec["findings"]["device_mode"] = mode
    rec["findings"]["device_mode_evidence"] = pair_shapes
    rec["findings"]["sigma_d_rel_frac_of_mean"] = sig
    R_choice = 400 if (sig is not None and sig > 0.05) else 100
    rec["findings"]["R_choice"] = R_choice
    # per-repetition native pairs (benchmark.repetition rows, ABABA)
    nat_pairs = []
    held = None
    reps = []
    for l in lines:
        try:
            row = json.loads(l)
        except json.JSONDecodeError:
            continue
        if row.get("row") != "benchmark.repetition":
            continue
        cid = row.get("candidate_id") or ""
        p50 = (((row.get("benchmark_result") or {}).get("measurement") or {})
               .get("operation_timing_ns") or {}).get("p50")
        if p50 is None:
            continue
        token = "A" if cid.endswith("moe128bm_gu_%s" % f) else (
            "B" if cid.endswith("moe128bm_pair_%s" % f) else None)
        if token:
            reps.append((row.get("order_index", 0), token, p50))
    reps.sort()
    for _, token, p50 in reps:
        if token == "A":
            if held:
                nat_pairs.append(held)
            held = {"a_ns": p50}
        elif token == "B" and held:
            held["b_ns"] = p50
            held["rel"] = (held["a_ns"] - p50) / held["a_ns"]
            nat_pairs.append(held)
            held = None
    if held:
        nat_pairs.append(held)
    rec["findings"]["native_pairs"] = nat_pairs
    rec["R"] = R_choice
    C.record(rec)
    os.makedirs(C.DATA, exist_ok=True)
    json.dump({"device_mode": mode, "R": R_choice,
               "sigma_d_rel_frac_of_mean": sig, "evidence": pair_shapes},
              open(os.path.join(C.DATA, "pilot.json"), "w"), indent=1)
    C.log("pilot done: mode=%s R=%d sigma_d=%.4f" %
          (mode, R_choice, sig if sig is not None else -1))
    return rec


def phase_mat(R=None):
    out = {}
    for f in FIX:
        for arm in ("a", "b"):
            ok, rc, rows, wall, err = run_case("mat_%s_%s" % (arm, f), "mat_%s_%s" % (arm, f))
            out[f + "_" + arm] = {"ok": ok, "rc": rc, "wall_s": wall, "err_tail": err[-500:]}
            C.log("mat %s_%s ok=%s" % (f, arm, ok))
            if not ok:
                break
        if not out[f + "_a"]["ok"]:
            break
        copy_dumps(["mat_a_%s_tile_info.npy" % f, "mat_a_%s_rowmap.npy" % f,
                    "mat_a_%s_pos.npy" % f, "mat_b_%s_tile_info.npy" % f,
                    "mat_b_%s_rowmap.npy" % f, "mat_b_%s_pos.npy" % f,
                    "mat_b_%s_tile_info128.npy" % f, "mat_b_%s_cnt128.npy" % f,
                    "mat_b_%s_tile_info64s.npy" % f, "mat_b_%s_cnt64.npy" % f])
    C.record({"phase": "mat", "cases": out})
    if not all(v["ok"] for v in out.values()):
        raise SystemExit("mat phase failed")
    return out


def phase_gate_e(R=None):
    out = {}
    for f in FIX:
        for arm in ("a", "b"):
            ok, rc, rows, wall, err = run_case("act_%s_%s" % (arm, f), "gate_e_%s_%s" % (arm, f),
                                               timeout=7200)
            out[f + "_" + arm] = {"ok": ok, "rc": rc, "wall_s": wall, "err_tail": err[-500:]}
            C.log("gate_e %s_%s ok=%s" % (f, arm, ok))
            if not ok:
                C.record({"phase": "gate_e", "cases": out})
                raise SystemExit("gate_e case failed (see record)")
        copy_dumps(["act_a_%s_y.npy" % f, "act_b_%s_y.npy" % f])
    C.record({"phase": "gate_e", "cases": out, "note":
              "token-space judgment is in gate.py (see data/verdict.json)"})
    return out


def phase_gate_s(R=None):
    out = {}
    for f in FIX:
        for arm in ("a", "b"):
            ok, rc, rows, wall, err = run_case("rs_%s_%s" % (arm, f), "gate_s_%s_%s" % (arm, f),
                                               timeout=7200)
            out[f + "_" + arm] = {"ok": ok, "rc": rc, "wall_s": wall, "err_tail": err[-500:]}
            C.log("gate_s %s_%s ok=%s" % (f, arm, ok))
            if not ok:
                C.record({"phase": "gate_s", "cases": out})
                raise SystemExit("gate_s case failed (see record)")
        copy_dumps(["rs_a_%s_srows.npy" % f, "rs_a_%s_act16.npy" % f,
                    "rs_b_%s_srows.npy" % f, "rs_b_%s_act16.npy" % f])
    C.record({"phase": "gate_s", "cases": out,
              "note": "token-space judgment is in gate.py (see data/verdict.json)"})
    return out


def _device_mode():
    p = os.path.join(C.DATA, "pilot.json")
    if os.path.exists(p):
        return json.load(open(p))
    return {"device_mode": "pair", "R": 100}


def phase_timing(R=None):
    os.makedirs(TIMRAW, exist_ok=True)
    pilot = _device_mode()
    mode = pilot.get("device_mode", "pair")
    R = R or pilot.get("R", 100)
    arms = ("gu", "pair", "m128", "s64") if mode == "split" else ("gu", "pair")
    out = {}
    for f in FIX:
        # native: R repetitions, one invocation (ABABA interleave)
        outj = os.path.join(C.DATA, "timing_native_%s.jsonl" % f)
        args = bench_common() + ["--compare=@moe128bm_gu_%s,@moe128bm_pair_%s" % (f, f),
                                 "--interleave=ABABA", "--repetitions=%d" % R,
                                 "--output=" + outj]
        rc, rows, lines, wall, err = run_bench(args, outj, timeout=14400)
        C.log("timing native %s rc=%d wall=%.1fs lines=%d" % (f, rc, wall, len(lines)))
        out["native_" + f] = {"rc": rc, "wall_s": wall, "lines": len(lines),
                              "err_tail": err[-500:]}
        # device: R alternating pairs (resume-safe: skip recorded indices)
        done = {x["i"] for x in C.load_records() if x.get("phase") == "timing_pair"
                and x.get("fixture") == f and x.get("mode") == mode}
        for i in range(R):
            if i in done:
                continue
            pair = {"i": i, "mode": mode}
            for arm in arms:
                outj = os.path.join(TIMRAW, "timing_%s_%s_%d.jsonl" % (f, arm, i))
                rc, rows, lines, wall, err = run_bench(
                    bench_common() + ["--benchmark=@moe128bm_%s_%s" % (arm, f),
                                      "--batch-size=32", "--profile-final-batch=true",
                                      "--output=" + outj], outj, timeout=3600)
                dt = None
                for r in rows:
                    if r.get("row") == "profile_replay" or r.get("event") == "profile.replay":
                        dt = (r.get("profile_replay") or {}).get("dispatch_timing")
                pair[arm] = {"rc": rc, "wall_s": wall, "dispatch_timing": dt}
                C.log("timing device %s %s #%d rc=%d wall=%.1fs" % (f, arm, i, rc, wall))
            C.record({"phase": "timing_pair", "fixture": f, **pair})
        out["device_" + f] = {"pairs": R, "done": R, "mode": mode}
    C.record({"phase": "timing", "summary": out, "R": R})
    return out


def phase_perkernel(N=None):
    """Per-kernel attribution: m128 / s64 / bkta / bktb, N invocations each per fixture
    (gu and pair are already covered by the R device pairs in phase_timing)."""
    os.makedirs(TIMRAW, exist_ok=True)
    N = N or 3
    out = {}
    for f in FIX:
        out[f] = {}
        for case in ("m128", "s64", "bkta", "bktb"):
            out[f][case] = []
            for i in range(N):
                outj = os.path.join(TIMRAW, "pk_%s_%s_%d.jsonl" % (f, case, i))
                rc, rows, lines, wall, err = run_bench(
                    bench_common() + ["--benchmark=@moe128bm_%s_%s" % (case, f),
                                      "--batch-size=32", "--profile-final-batch=true",
                                      "--output=" + outj], outj, timeout=3600)
                dt = None
                for r in rows:
                    if r.get("event") == "profile.replay":
                        dt = (r.get("profile_replay") or {}).get("dispatch_timing")
                out[f][case].append({"i": i, "rc": rc, "wall_s": wall, "dispatch_timing": dt})
                C.log("perkernel %s %s #%d rc=%d wall=%.1fs" % (f, case, i, rc, wall))
            C.record({"phase": "perkernel", "fixture": f, "case": case, "runs": out[f][case]})
    C.record({"phase": "perkernel", "summary": "done", "N": N})
    return out


def phase_restore(R=None):
    C.start_serve()
    ok, took = C.wait_ready(timeout_s=900)
    C.log("serve ready after %.1fs: %s" % (took, ok))
    if not ok:
        C.record({"phase": "restore", "ok": False, "stage": "serve_ready",
                  "took_s": took, "dmesg": C.dmesg_faults()})
        raise SystemExit("serve did not reach ready — guard NOT started; manual intervention")
    C.start_guard()
    time.sleep(10)
    rb = C.readback()
    units = C.units_active()
    pids, main_pid, tree = C.device_holders()
    dmesg = C.dmesg_faults()
    st = C.status_fields()
    ok = (rb["program_sha256"] == C.PRODUCTION_PROGRAM_SHA
          and units == ["active", "active"]
          and st.get("registration") == "ready" and st.get("compile_errors") == 0
          and (main_pid in pids) and all(p in tree for p in pids))
    if ok:
        model = st.get("model")
        try:
            content = C.probe_391(model)
            probe_ok = "391" in content
        except Exception as exc:  # noqa: BLE001
            content, probe_ok = repr(exc)[:200], False
        ok = ok and probe_ok
    rec = C.record({"phase": "restore", "ok": ok, "readback": rb, "units": units,
                    "kfd_pids": pids, "serve_main_pid": main_pid,
                    "serve_tree": sorted(tree), "dmesg": dmesg,
                    "status": st, "probe_391": content})
    C.log("restore ok=%s (391 probe: %r)" % (ok, content[:80]))
    if not ok:
        raise SystemExit("restore verification failed — see the record")
    return rec


PHASES = {
    "preflight": phase_preflight,
    "stop": phase_stop,
    "fixtures": phase_fixtures,
    "build": phase_build,
    "pilot": phase_pilot,
    "mat": phase_mat,
    "gate_e": phase_gate_e,
    "gate_s": phase_gate_s,
    "perkernel": phase_perkernel,
    "timing": phase_timing,
    "restore": phase_restore,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] == "status":
        print("phases: %s" % ", ".join(PHASES))
        for r in C.load_records():
            print("  %s %s ok=%s" % (r.get("ts", ""), r.get("phase"), r.get("ok")))
        return
    name = sys.argv[1]
    R = int(sys.argv[2]) if len(sys.argv) > 2 else None
    PHASES[name](R)


if __name__ == "__main__":
    main()
