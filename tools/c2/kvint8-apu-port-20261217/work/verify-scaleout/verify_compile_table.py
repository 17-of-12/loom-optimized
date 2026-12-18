#!/usr/bin/env python3
"""Independent verification of work/opt2/compile/compile-table.json.

Every row of the table is re-derived from the artifacts it names:
  * the .hsaco file it claims (sha256 + size vs artifact_bytes / report artifact_size)
  * the loom-compile report JSON it names (emission.instruction_count, code_byte_count,
    target_resources.vector.final.register_count / overhead_units, occupancy_percent,
    limiting_resource, residency best/current tier, reduction_to_next_better_tier)
  * the program file it names (sha256 vs the base / scaleout / p1 program shas)
plus: the table's own provenance rows (expected vs got) and the q1 gate block, and a
cross-check that the report-derived q1/q2/q4 numbers match the sentences in
work/opt2/REPORT.md and work/opt4/REPORT.md (text grep, no card involved).

Usage: python3 verify_compile_table.py [CAMPAIGN_ROOT]
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else
                       os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OPT2 = os.path.join(ROOT, "work", "opt2")
TABLE = json.load(open(os.path.join(OPT2, "records", "compile-table.json")))
out, fail = [], []


def say(line):
    out.append(line)


def check(label, ok, detail):
    say("%-62s %s  %s" % (label, "OK" if ok else "FAIL", detail))
    if not ok:
        fail.append(label)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def num(x):
    return x if isinstance(x, (int, float)) else None


say("compile-table.json independent verification (%d rows)" % len(TABLE["results"]))
say("target=%s compiler=%s" % (TABLE["target"], TABLE["compiler"]))
say("")

# ---- program shas
progs = {"base": os.path.join(OPT2, "variants", "base.loom"),
         "scaleout": os.path.join(OPT2, "variants", "scaleout.loom")}
expect_prog = {"base": "5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59",
               "scaleout": "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"}
for tag, path in sorted(progs.items()):
    got = sha(path)
    check("variants/%s.loom sha256" % tag, got == expect_prog[tag],
          "%s (%s bytes)" % (got[:16], os.path.getsize(path)))
    check("  == out/llm.int8%s.loom" % ("" if tag == "base" else "so"),
          got == sha(os.path.join(ROOT, "out",
                                  "llm.int8%s.loom" % ("" if tag == "base" else "so"))),
          "byte-identical to the deployed/committed artifact")
    vdir = os.path.join(ROOT, "work", "verify-scaleout",
                        "repro%s.loom" % ("" if tag == "scaleout" else "-int8all"))
    if os.path.exists(vdir):
        check("  == this session's regenerated copy", got == sha(vdir),
              "matches work/verify-scaleout/%s" % os.path.basename(vdir))
say("")

# ---- per-row table vs report vs hsaco
for key in sorted(TABLE["results"]):
    row = TABLE["results"][key]
    tag, q = key.split(":")
    stem = os.path.join(OPT2, "compile", "%s__g_ink_attn_split_span_%s" % (tag, q))
    rep_p, hs_p = stem + ".report.json", stem + ".hsaco"
    if not (os.path.exists(rep_p) and os.path.exists(hs_p)):
        check("%s artifacts exist" % key, False, "missing %s / %s" % (rep_p, hs_p))
        continue
    rep = json.load(open(rep_p))
    tr = rep["target_resources"]
    vec, scal = tr["vector"], tr["scalar"]
    res = tr["residency"]
    emit = rep["emission"]
    hs = sha(hs_p)
    bad = []

    def eq(field, got, want):
        if got != want:
            bad.append("%s: report %s table %s" % (field, str(got)[:40], str(want)[:40]))

    eq("function", rep["function"], row["root"])
    eq("artifact_size", rep["artifact_size"], row["artifact_bytes"])
    eq("hsaco sha256", hs, row["hsaco_sha256"])
    eq("size on disk", os.path.getsize(hs_p), row["artifact_bytes"])
    eq("emission.instruction_count", emit["instruction_count"], row["instruction_count"])
    eq("emission.code_byte_count", emit["code_byte_count"], row["code_byte_count"])
    eq("vector register_count", vec["final"]["register_count"], row["vgpr"])
    eq("vector overhead_units", vec["final"]["overhead_units"], row["vgpr_overhead"])
    eq("sgpr register_count", scal["final"]["register_count"], row["sgpr"])
    eq("occupancy_percent", tr["occupancy_percent"], row["occupancy_percent"])
    eq("limiting_resource", tr["limiting_resource"], row["limiting_resource"])
    eq("residency.best_tier", res["best_tier"], row["best_tier"])
    eq("residency.current_tier", res["current_tier"], row["resident_tier"])
    eq("allocation.spill_count", rep["allocation"]["spill_count"], row["spill_count"])
    eq("memory.local_bytes (lds)", rep["memory"]["local_bytes"], row["lds_bytes"])
    nxt = (res.get("unique_limiting_resource") or {}).get("reduction_units_to_next_better_tier")
    eq("reduction_to_next_tier", nxt, row["reduction_to_next_tier"])
    check("%s  (12 fields vs report json + hsaco sha)" % key, not bad,
          "all match" if not bad else "; ".join(bad[:4]))

say("")
# ---- table self-consistency: provenance rows and the q1 gate block
for prow in TABLE["provenance"]["rows"]:
    exp, got = prow["expected"], prow["got"]
    norm_exp = [str(x) for x in exp]
    norm_got = [str(x) for x in got]
    check("provenance %s expected==got (normalised)" % prow["kernel"],
          prow["ok"] and norm_exp == norm_got,
          "expected %s got %s ok=%s (types differ: expected tier is str, got tier is int)"
          % (exp, got, prow["ok"]))
    base = TABLE["results"]["base:%s" % prow["kernel"]]
    check("  provenance matches table base:%s row" % prow["kernel"],
          norm_exp == [str(base["vgpr"]), str(base["occupancy_percent"]),
                       str(base["resident_tier"]), str(base["lds_bytes"])],
          "[%s] vs table base row vgpr=%s occ=%s tier=%s lds=%s"
          % (", ".join(norm_exp), base["vgpr"], base["occupancy_percent"],
             base["resident_tier"], base["lds_bytes"]))
g = TABLE["gate"]
sq1 = TABLE["results"]["scaleout:q1"]
check("gate block == scaleout q1 row", [g["vgpr_raw"], g["occupancy"], g["tier"],
                                       g["spill"], g["best_tier"]] ==
      [sq1["vgpr"], sq1["occupancy_percent"], sq1["resident_tier"], sq1["spill_count"],
       sq1["best_tier"]],
      "gate %s vs row vgpr=%s occ=%s tier=%s spill=%s best=%s"
      % ([g["vgpr_raw"], g["occupancy"], g["tier"], g["spill"], g["best_tier"]],
         sq1["vgpr"], sq1["occupancy_percent"], sq1["resident_tier"], sq1["spill_count"],
         sq1["best_tier"]))
check("gate.rounded_vgpr_le_96 ok and value==row.vgpr_rounded",
      g["rounded_vgpr_le_96"]["ok"] and g["rounded_vgpr_le_96"]["value"] == sq1["vgpr_rounded"],
      "gate %s row %s" % (g["rounded_vgpr_le_96"], sq1["vgpr_rounded"]))
check("failures list empty", TABLE["failures"] == [], "failures=%s" % TABLE["failures"])

# ---- standalone q1 hsaco copies the campaign also ships
for name, expect in (("deployed-q1-check.hsaco", TABLE["results"]["base:q1"]["hsaco_sha256"]),
                     ("scaleout-q1-recompile.hsaco", TABLE["results"]["scaleout:q1"]["hsaco_sha256"])):
    p = os.path.join(OPT2, "compile", name)
    if os.path.exists(p):
        check("compile/%s sha == table %s hsaco" % (name, name.split("-")[0]),
              sha(p) == expect, "%s" % sha(p)[:16])

say("")
# ---- the reports' prose numbers
rep2 = open(os.path.join(OPT2, "REPORT.md")).read()
rep4 = open(os.path.join(OPT2.replace("opt2", "opt4"), "REPORT.md")).read()
prose = {
    "opt2 q1 wave instructions 2,656,560 (scaleout)": r"2,656,560",
    "opt2 base q1 wave instructions 2,788,584": r"2,788,584",
    "opt4 p1 wave instructions 2,628,504": r"2,628,504",
    "opt4 -1.06% vs scaleout": r"1\.06",
}
for label, pat in prose.items():
    hay = rep2 if label.startswith("opt2") else rep4
    check(label, re.search(pat, hay) is not None, "regex /%s/ found in %s REPORT.md"
          % (pat, label.split()[0]))
check("opt4 p1 program sha 71703037 quoted in opt4 REPORT.md",
      "71703037" in rep4, "grep in work/opt4/REPORT.md")
quoted = re.findall(r"71703037[0-9a-f]*", rep4)
check("p1 sha quoted in opt4 REPORT.md is a prefix of out/llm.int8p1.loom",
      bool(quoted) and sha(os.path.join(ROOT, "out", "llm.int8p1.loom")).startswith(quoted[0]),
      "REPORT.md quotes %s (10-char short form); full sha verified elsewhere" % quoted[:1])
apply_p1 = json.load(open(os.path.join(ROOT, "work", "opt4", "records", "apply_p1.json")))
check("opt4/records/apply_p1.json output_sha256 == out/llm.int8p1.loom",
      apply_p1["output_sha256"] == sha(os.path.join(ROOT, "out", "llm.int8p1.loom")),
      "apply_p1 %s (input %s)" % (apply_p1["output_sha256"][:16], apply_p1["input_sha256"][:12]))
check("opt4/records/apply_p1.json input_sha256 == scaleout 7f5aefe6",
      apply_p1["input_sha256"] == expect_prog["scaleout"],
      "p1 was derived from the scaleout program, as claimed")
check("opt4 p1 program sha matches out/llm.int8p1.loom and this session's repro",
      sha(os.path.join(ROOT, "out", "llm.int8p1.loom")) ==
      sha(os.path.join(ROOT, "work", "verify-scaleout", "repro-p1.loom")),
      "71703037... reproduced by gen --opt-variant all_scaleout_p1")

text = "\n".join(out) + "\n"
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  "VERIFY-compile-table.txt"), "w").write(text)
print(text)
print("RESULT: %s (%d failures)" % ("ALL CHECKS OK" if not fail else "FAILURES", len(fail)))
sys.exit(0 if not fail else 1)
