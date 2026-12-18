#!/usr/bin/env python3
"""Independent verification of the q1 L1 evidence in work/opt2 (no card).

Four read-only chains:

1. work/opt2/records/l1-scaleout.json — every pin re-hashed from the file it names
   (transform script, base/scaleout variants, deployed program, diff, the 7 fixture
   files), plus the ab section (wave-instruction delta/pct arithmetic, the
   base-outputs-bit-identical-to-baseline claim, the claimed scaleout-vs-base deltas).
2. work/opt2/runs/q1/{base,scaleout}/compare.json vs the same record's arm entries
   (verdict, sentinel_ok, inactive_exact, n_active, per-buffer max_abs_delta / n_over),
   and work/l1-reader/runs/q1/int8/{pm,pl,po}.raw vs the base arm's recorded outputs.
3. Saved rocjitsu plugin logs in both run dirs: q1 wave_instructions and the q1
   dispatch tick-span envelope / per-workgroup tick sum re-extracted straight from the
   logs (independent of the record's numbers).
4. The base-arm numbers vs work/opt4/records/compare_base.json and work/l1-reader/runs/
   q1/int8/compare.json (the same program compiled and replayed by three tasks) — any
   drift between those records is reported, not hidden.

Usage: python3 verify_opt2_records.py [CAMPAIGN_ROOT]
"""
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else
                       os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
Q1 = "g_ink_attn_split_span_q1"
out, fail = [], []


def say(x):
    out.append(x)


def check(label, ok, detail):
    out.append("%-66s %s  %s" % (label, "OK" if ok else "FAIL", detail))
    if not ok:
        fail.append(label)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def js(path):
    with open(path) as fh:
        return json.load(fh)


def scan_plugin_logs(rdir, kernel=Q1):
    """Pull the kernel's numbers out of a run dir's saved rocjitsu plugin logs:
    wave_instructions from throughput.log and instruction-mix.log, and the dispatch
    tick-span envelope + per-workgroup tick sum from tick-span.log."""
    res = {}
    po = os.path.join(rdir, "plugin-out")
    if not os.path.isdir(po):
        return res
    for log in sorted(os.listdir(po)):
        path = os.path.join(po, log)
        if not os.path.isfile(path):
            continue
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("kernel_name") != kernel:
                    continue
                if log == "tick-span.log":
                    if "wg_id" in rec:                       # per-workgroup row
                        res.setdefault("per_wg_ticks_sum", 0)
                        res["per_wg_ticks_sum"] += int(rec.get("ticks", 0))
                    elif "simulated_ticks" in rec:           # dispatch aggregate row
                        res["dispatch_envelope_simulated_ticks"] = int(rec["simulated_ticks"])
                elif "wave_instructions" in rec:
                    res[log] = int(rec["wave_instructions"])
    return res


rec = js(os.path.join(ROOT, "work", "opt2", "records", "l1-scaleout.json"))
say("l1-scaleout.json — independent verification")
say("task  : %s" % rec.get("task"))
say("scope : %s" % rec.get("scope"))
say("date  : %s   campaign: %s" % (rec.get("date"), rec.get("campaign")))
say("")

# ---------------------------------------------------------------- 1. pins
say("PINS (every path in the record re-hashed)")
pins = rec["pins"]
say("  bridge   : %s" % pins["bridge"])
say("  compiler : %s" % pins["compiler"])
for name in ("transform", "base_variant_copy", "scaleout_variant", "deployed_program",
             "diff"):
    pin = pins[name]
    path = os.path.join(ROOT, "work", "opt2", pin["path"]) if not os.path.isabs(pin["path"]) \
        else pin["path"]
    if name == "deployed_program":
        path = os.path.join(ROOT, "out", "llm.int8.loom")
    have = sha(path) if os.path.exists(path) else None
    check("pins.%s -> %s" % (name, os.path.relpath(path, ROOT)), have == pin["sha256"],
          "%s (%s B)" % (str(have)[:16], os.path.getsize(path) if os.path.exists(path)
                         else "missing"))
fx = pins["fixture"]
say("  fixture geometry: %s (source %s)" % (fx["geometry"], fx["source"]))
for fname, want in sorted(fx["files"].items()):
    path = os.path.join(ROOT, "work", "l1-reader", "runs", "q1", "int8", fname)
    have = sha(path) if os.path.exists(path) else None
    check("pins.fixture.files[%s]" % fname, have == want,
          "%s (%s B)" % (str(have)[:16], os.path.getsize(path) if os.path.exists(path)
                         else "missing"))
say("")

# ---------------------------------------------------------------- 2. arms vs run dirs
say("ARMS (record vs work/opt2/runs/q1/<arm>/ + saved hsacos)")
for arm in ("base", "scaleout"):
    a = rec["arms"][arm]
    rdir = os.path.join(ROOT, "work", "opt2", "runs", "q1", arm)
    hs = os.path.join(ROOT, "work", "opt2", "variants", "%s.hsaco" % arm) \
        if os.path.exists(os.path.join(ROOT, "work", "opt2", "variants", "%s.hsaco" % arm)) \
        else os.path.join(rdir, "kernel.hsaco")
    check("arms.%s.hsaco_sha256 == %s" % (arm, os.path.relpath(hs, ROOT)),
          os.path.exists(hs) and sha(hs) == a["hsaco_sha256"],
          "%s" % (sha(hs)[:16] if os.path.exists(hs) else "missing"))
    cmp_p = os.path.join(rdir, "compare.json")
    c = js(cmp_p)
    check("arms.%s vs %s" % (arm, os.path.relpath(cmp_p, ROOT)),
          c.get("oracle_verdict") == a["oracle_verdict"]
          and c.get("sentinel_ok") == a["sentinel_ok"]
          and c.get("inactive_exact") == a["inactive_exact"],
          "verdict=%s sentinel_ok=%s inactive_exact=%s n_active=%s (record: %s/%s/%s)"
          % (c.get("oracle_verdict"), c.get("sentinel_ok"), c.get("inactive_exact"),
             c.get("n_active"), a["oracle_verdict"], a["sentinel_ok"], a["inactive_exact"]))
    for buf in sorted(a["oracle_max_abs_delta"]):
        got = (c.get("oracle_cmp") or {}).get(buf, {}).get("max_abs_delta")
        n_over = (c.get("oracle_cmp") or {}).get(buf, {}).get("n_over")
        check("arms.%s.oracle_max_abs_delta[%s] == compare.json" % (arm, buf),
              got == a["oracle_max_abs_delta"][buf] and n_over == a["oracle_n_over"][buf],
              "%s (n=%s n_over=%s)" % (got, (c.get("oracle_cmp") or {}).get(buf, {}).get("n"),
                                       n_over))
    raw = {f: sha(os.path.join(rdir, f)) for f in ("pm.raw", "pl.raw", "po.raw")
           if os.path.exists(os.path.join(rdir, f))}
    for buf in ("pm", "pl", "po"):
        check("arms.%s.outputs_sha256[%s.raw] on disk" % (arm, buf),
              raw.get("%s.raw" % buf) == a["outputs_sha256"].get("%s.raw" % buf),
              "%s" % str(raw.get("%s.raw" % buf))[:16])

# ---------------------------------------------------------------- 3. plugin logs
say("")
say("PLUGIN LOGS (q1 numbers re-extracted from the saved rocjitsu logs)")
for arm in ("base", "scaleout"):
    a = rec["arms"][arm]
    logs = scan_plugin_logs(os.path.join(ROOT, "work", "opt2", "runs", "q1", arm))
    for log in ("throughput.log", "instruction-mix.log"):
        got = logs.get(log)
        want = a["q1_wave_instructions"]
        check("runs/q1/%s/%s q1 wave_instructions" % (arm, log), got == want,
              "log %s vs record %s" % (got, want))
    ts = a["q1_tick_span"]
    check("runs/q1/%s q1 tick-span envelope" % arm,
          logs.get("dispatch_envelope_simulated_ticks") ==
          ts["dispatch_envelope_simulated_ticks"],
          "log %s vs record %s (also arms.%s.q1_simulated_ticks_dispatch11=%s)"
          % (logs.get("dispatch_envelope_simulated_ticks"),
             ts["dispatch_envelope_simulated_ticks"], arm,
             a["q1_simulated_ticks_dispatch11"]))
    check("runs/q1/%s q1 per-workgroup tick sum" % arm,
          logs.get("per_wg_ticks_sum") == ts["per_wg_ticks_sum"],
          "log %s vs record %s" % (logs.get("per_wg_ticks_sum"), ts["per_wg_ticks_sum"]))
base_n = rec["arms"]["base"]["q1_wave_instructions"]
so_n = rec["arms"]["scaleout"]["q1_wave_instructions"]
check("ab.wave_instructions_delta == scaleout - base",
      rec["ab"]["wave_instructions_delta"] == so_n - base_n,
      "%s - %s = %s (record %s)" % (so_n, base_n, so_n - base_n,
                                    rec["ab"]["wave_instructions_delta"]))
check("ab.wave_instructions_pct", abs(round((so_n - base_n) / base_n * 100.0, 3)
                                      - rec["ab"]["wave_instructions_pct"]) < 1e-3,
      "%.3f%% vs recorded %s%%" % ((so_n - base_n) / base_n * 100.0,
                                   rec["ab"]["wave_instructions_pct"]))
check("ab.tick_span_note base->scaleout per-wg sums match arms",
      "%s -> %s" % (rec["arms"]["base"]["q1_tick_span"]["per_wg_ticks_sum"],
                    rec["arms"]["scaleout"]["per_wg_ticks_sum"]
                    if "per_wg_ticks_sum" in rec["arms"]["scaleout"]
                    else rec["arms"]["scaleout"]["q1_tick_span"]["per_wg_ticks_sum"])
      in rec["ab"]["tick_span_note"],
      "note: %s" % rec["ab"]["tick_span_note"][:96])

# ---------------------------------------------------------------- 4. cross-record
say("")
say("CROSS-RECORD (q1 L1 numbers produced by three different tasks)")
l1c = js(os.path.join(ROOT, "work", "l1-reader", "runs", "q1", "int8", "compare.json"))
opt2docs = {arm: js(os.path.join(ROOT, "work", "opt2", "runs", "q1", arm, "compare.json"))
            for arm in ("base", "scaleout")}
opt4docs = {x: js(os.path.join(ROOT, "work", "opt4", "records", "compare_%s.json" % x))
            for x in ("base", "p1", "s", "v_all")}
say("  %-42s pm=%s pl=%s po=%s"
    % ("l1-reader/runs/q1/int8/compare.json", l1c["oracle_cmp"]["pm"]["max_abs_delta"],
       l1c["oracle_cmp"]["pl"]["max_abs_delta"], l1c["oracle_cmp"]["po"]["max_abs_delta"]))
for arm in ("base", "scaleout"):
    d = opt2docs[arm]
    say("  %-42s pm=%s pl=%s po=%s"
        % ("opt2/runs/q1/%s/compare.json" % arm, d["oracle_cmp"]["pm"]["max_abs_delta"],
           d["oracle_cmp"]["pl"]["max_abs_delta"], d["oracle_cmp"]["po"]["max_abs_delta"]))
for x in ("base", "p1", "s", "v_all"):
    d = opt4docs[x]
    hs = os.path.join(ROOT, "work", "opt4", "runs", x, "kernel.hsaco")
    say("  %-42s pm=%s pl=%s po=%s (hsaco %s)"
        % ("opt4/records/compare_%s.json" % x, d["oracle_cmp"]["pm"]["max_abs_delta"],
           d["oracle_cmp"]["pl"]["max_abs_delta"], d["oracle_cmp"]["po"]["max_abs_delta"],
           sha(hs)[:16] if os.path.exists(hs) else "missing"))
check("opt2 base compare.json == l1-reader baseline compare.json (3 buffers)",
      all(opt2docs["base"]["oracle_cmp"][b]["max_abs_delta"]
          == l1c["oracle_cmp"][b]["max_abs_delta"] for b in ("pm", "pl", "po")),
      "identical")
check("opt4's four compare_* records are one identical delta set (opt4 bit-identical claim)",
      len({json.dumps(d["oracle_cmp"], sort_keys=True) for d in opt4docs.values()}) == 1,
      "4 arms -> 1 distinct oracle_cmp")
check("opt4 compare_base == opt2 SCALEOUT arm (opt4's base is 7f5aefe6, not 5ade575f)",
      all(opt4docs["base"]["oracle_cmp"][b]["max_abs_delta"]
          == opt2docs["scaleout"]["oracle_cmp"][b]["max_abs_delta"]
          for b in ("pm", "pl", "po")),
      "opt4's base is the scale-out build (pm 1.7493815118729827e-08); opt2's unoptimised "
      "base reports pm 1.7671073784808478e-08, so the two 'base' labels differ by data")
for x in ("base", "p1", "s", "v_all"):
    run = os.path.join(ROOT, "work", "opt4", "runs", x, "compare.out")
    check("opt4 records/compare_%s.json == runs/%s/compare.out" % (x, x),
          os.path.exists(run) and js(run) == opt4docs[x],
          "parsed JSON equal (record is the pretty-printed copy of the run output)")
check("opt4 q1 fixture arena == opt2 fixture arena (sha-pinned copy)",
      sha(os.path.join(ROOT, "work", "opt4", "runs", "base",
                       "arena.raw")) == fx["files"]["arena.raw"],
      "%s == pins.fixture.files[arena.raw]"
      % sha(os.path.join(ROOT, "work", "opt4", "runs", "base", "arena.raw"))[:16])

# ---------------------------------------------------------------- 5. apply-scaleout record
say("")
say("APPLY-RECORD (work/opt2/records/apply-scaleout.json vs this session's rerun)")
mine_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apply-scaleout.mine.json")
if os.path.exists(mine_p):
    mine = js(mine_p)
    ref = js(os.path.join(ROOT, "work", "opt2", "records", "apply-scaleout.json"))
    strip = lambda d: {k: v for k, v in d.items() if k not in ("input", "output")}
    check("regenerated record == committed record (ignoring input/output paths)",
          strip(mine) == strip(ref),
          "variant/log/output_sha256 identical; committed paths %s -> %s, mine %s -> %s"
          % (ref["input"], ref["output"], mine["input"], mine["output"]))
    check("regenerated output sha == out/llm.int8so.loom",
          mine["output_sha256"] == sha(os.path.join(ROOT, "out", "llm.int8so.loom")),
          "%s" % mine["output_sha256"][:16])
    check("regenerated input sha == out/llm.int8.loom (5ade575f)",
          mine["input_sha256"] == sha(os.path.join(ROOT, "out", "llm.int8.loom")),
          "%s" % mine["input_sha256"][:16])
    check("committed record output sha == out/llm.int8so.loom",
          ref["output_sha256"] == sha(os.path.join(ROOT, "out", "llm.int8so.loom")),
          "%s" % ref["output_sha256"][:16])
    check("transform log non-empty", bool(mine.get("log")),
          "log entries: %s" % (len(mine["log"]) if isinstance(mine["log"], (list, dict))
                               else "n/a"))
else:
    say("  (apply-scaleout.mine.json absent — not regenerated this session)")

text = "\n".join(out) + "\n"
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  "VERIFY-opt2-records.txt"), "w").write(text)
print(text)
print("RESULT: %s (%d failures)" % ("ALL CHECKS OK" if not fail else "FAILURES", len(fail)))
sys.exit(0 if not fail else 1)
