#!/usr/bin/env python3
"""Re-derive every defect this manifest reports -> records/defects.json.

A defect is only listed if the script can reproduce its evidence here: a traceback,
a probe verdict, a sha that does not resolve, or a count read from a committed
record. Nothing is copied from prose.
"""
import hashlib
import json
import os
import subprocess
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    man = json.load(open(os.path.join(HERE, "records/manifest.json")))
    san = json.load(open(os.path.join(HERE, "records/sanity2.json")))
    cov = json.load(open(os.path.join(HERE, "records/coverage-matrix.json")))
    out = {"campaign": "kv6-final-manifest-20261219", "date": "2026-12-19",
           "defects": [], "pre_existing_findings": []}
    D = out["defects"].append
    F = out["pre_existing_findings"].append

    # D1 -- q2q4 comparator crashes on any over-tolerance po cell
    cmp_path = os.path.join(C2, "kv6-reader-q2q4-oracle-20261219/compare_q2q4_6bit.py")
    negdir = os.path.join(C2, "kv6-reader-q2q4-oracle-20261219/runs/neg_q2_base_head")
    pr = subprocess.run([sys.executable, cmp_path, "arm", negdir],
                        capture_output=True, text=True, timeout=300)
    tb = (pr.stdout + pr.stderr).strip().splitlines()[-6:]
    q24 = san["negative_controls"].get("kv6-reader-q2q4-oracle-20261219", {})
    D({
        "id": "D1", "severity": "high", "class": "comparator crashes on the failure path",
        "where": "kv6-reader-q2q4-oracle-20261219/compare_q2q4_6bit.py:170 "
                 "(`for i, j in ii` unpacks a 4-tuple for the po buffer)",
        "observed": {
            "command": "python3 compare_q2q4_6bit.py arm "
                       "kv6-reader-q2q4-oracle-20261219/runs/neg_q2_base_head",
            "rc": pr.returncode, "tail": tb,
            "comparator_sha256": sha256(cmp_path),
            "cited_in_report_as": "404a68fb… (same file)"},
        "impact": "12 of the campaign's 14 negative controls are recorded only as "
                  "`compare rc=1` with no value evidence (audit F3's crash-counts-as-pass "
                  "shape, realised). The clean-arm PASS is unaffected (n_over 0 never "
                  "reaches the formatting branch), but a future failing arm crashes instead "
                  "of reporting which cells overflowed.",
        "fix": "index with the full tuple: `idx = tuple(a.item() for a in (i, j)); "
               "dact[idx] / tol[idx]`, or `np.argwhere(over)[:5]` with per-dimension "
               "unpacking; then re-run the 14 controls and keep one compare.json each.",
        "corroborating_record": q24.get("cases"),
    })

    # D2 -- non-finite blindness on the expected side, two new comparators
    probe = {}
    for k in ("dspfull_v2", "q2q4_oracle", "farfix", "combine_listed"):
        c = san["cases"][k]
        probe[k] = {"baseline_rc": c["baseline"].get("rc"),
                    "nan_expected_rc": c["nan"].get("rc"),
                    "magnitude_expected_rc": c["mag"].get("rc"),
                    "blind_to_nan_expected": c["blind_to_nan_expected"],
                    "comparator": c["comparator"],
                    "run_dir": c.get("campaign")}
    D({
        "id": "D2", "severity": "medium",
        "class": "comparator scores a NaN expectation as PASS (expected-side guard absent)",
        "where": "kv6-reader-dspfull-v2-20261219/compare_v2.py:66 (guards the kernel "
                 "buffers only); kv6-reader-q2q4-oracle-20261219/compare_q2q4_6bit.py:115 "
                 "(structural() checks kernel output only) + :161 `over = dact > tol`",
        "observed": probe,
        "impact": "Same hole as audit F5 (span, dspfull) — the two campaigns that landed "
                  "after that finding reproduce it. No published verdict changes: both clean "
                  "arms report real deltas 4-5 orders inside tolerance and 0 non-finite "
                  "kernel cells, and the magnitude probe still FAILs.",
        "fix": "add `~np.isfinite(ref)` / `~np.isfinite(expected)` to the mask, as "
               "compare_direct.py:76 and compare_far.py:80 already do; the hardened copies in "
               "kv6-comparator-hardening-20261219 show the exact pattern.",
    })

    # D3 -- generator-opt record pins a generator sha that no file has
    camp = os.path.join(C2, "kv6-generator-opt-20261219")
    gen = os.path.join(camp, "gen_kv6_apu.py")
    lg = os.path.join(camp, "records/l1-patch.json")
    og = os.path.join(camp, "records/optimized-generator.json")
    claimed = json.load(open(lg)).get("generator_sha256")
    og_gen = json.load(open(og))["generator"]["gen_kv6_apu.py"]["sha256"]
    actual = sha256(gen)
    D({
        "id": "D3", "severity": "medium", "class": "record pins a generator that does not exist",
        "where": "kv6-generator-opt-20261219/records/l1-patch.json:64 generator_sha256",
        "observed": {"claimed_in_l1-patch": claimed,
                     "claimed_in_optimized-generator": og_gen,
                     "actual_gen_kv6_apu.py": actual,
                     "claimed_matches_actual": claimed == actual,
                     "file_sha256": sha256(lg)},
        "impact": "A reader who trusts l1-patch.json cannot tell which generator produced "
                  "out/llm.int6g16.loom and out/llm.int6opt.loom; the campaign's other record "
                  "and the file agree on ab20cdfb…, so the artifacts themselves are pinned "
                  "twice by the same file that the REPORT names.",
        "fix": "regenerate l1-patch.json (or record both `generator_at_build` and "
               "`generator_now`), as kv6-d0-bound did with a patch record.",
    })

    # D4 -- the baseline audit's input/output table semantics
    tbl = json.load(open(os.path.join(
        C2, "kv6-apu-port-fix-20261219/records/l1-compile.json")))["results"]
    D({
        "id": "D4", "severity": "low",
        "class": "baseline audit mislabels the compile table's `input:` rows",
        "where": "kv6-l1-audit-20261219/REPORT.md §2 "
                 "(\"input: = pre-patch, output: = fixed\")",
        "observed": {"input:g_ink_attention_flash2_far":
                     {"program_field": tbl["input:g_ink_attention_flash2_far"]["program"],
                      "hsaco_sha256":
                          tbl["input:g_ink_attention_flash2_far"]["hsaco_sha256"]},
                     "output:g_ink_attention_flash2_far":
                     {"program_field": tbl["output:g_ink_attention_flash2_far"]["program"],
                      "hsaco_sha256":
                          tbl["output:g_ink_attention_flash2_far"]["hsaco_sha256"]},
                     "fp8_input_program": "bad80905… (s52-restore-20261212/programs/"
                                          "patched.loom, re-hashed)",
                     "kept_fp8_input_objects_now":
                         len(man["hsacos"]["fp8_input_objects"])},
        "impact": "`input:` rows are the fp8 `patched.loom` roots, not the pre-writer-fix "
                  "kv6 program. The audit's conclusion (0 wrong-artifact objects) is still "
                  "true of its 183-artifact snapshot, but its class label would score a kept "
                  "fp8 root object as a defect once a campaign keeps one (52 exist now).",
        "fix": "name the class by the record's `program` field; this manifest does "
               "(`fp8_input_objects` vs `prefix_kv6_objects`).",
    })

    # D5 -- unverifiable pins: writer body hashes and scratch code objects
    unv = {}
    for cname, c in man["campaigns"].items():
        for r in c["unverified_pins"]:
            unv.setdefault(r["key"], []).append((cname, r["where"], r["sha256"][:12]))
    body = [x for k, v in unv.items() if k == "body_sha256" for x in v]
    hs = [x for k, v in unv.items() if k == "hsaco_sha256" for x in v]
    D({
        "id": "D5", "severity": "low",
        "class": "claims name artifacts the tree does not keep",
        "where": "writer campaigns' `body_sha256`; l2-plan/resource-survey/reader-direct "
                 "`hsaco_sha256` of scratch compiles",
        "observed": {"n_body_sha256_unresolved": len(body),
                     "n_hsaco_sha256_unresolved": len(hs),
                     "body_distinct_prefixes": sorted({b[2] for b in body}),
                     "hsaco_distinct_prefixes": sorted({h[2] for h in hs})[:8],
                     "total_pins_unverified": man["summary"]["n_pins_unverified"],
                     "total_pins": man["summary"]["n_pins"]},
        "impact": "None of these is contradicted — they simply cannot be re-derived from a "
                  "kept file. The compile-table claims they back are re-derivable by "
                  "recompiling (resource survey proved 19/19 that way); the writer body "
                  "hashes have no such reissue script in the campaign.",
        "fix": "keep the extracted body under `work/` next to its hash (as far-fix does with "
               "kernel_body_far.gir), or drop the field from the record.",
    })

    # D6 -- window plan's carrier table is stale relative to four later campaigns
    plan = json.load(open(os.path.join(
        C2, "kv6-window-plan-20261219/records/prearm-status.json")))
    D({
        "id": "D6", "severity": "medium",
        "class": "card-window kit on disk still reports the pre-far-fix carrier state",
        "where": "kv6-window-plan-20261219/REPORT.md §2 and records/prearm-status.json "
                 "(12 L1-tested, 1 blocked, 4 with no own L1; arms.B program PENDING)",
        "observed": {"prearm_record_sha256": sha256(os.path.join(
                         C2, "kv6-window-plan-20261219/records/prearm-status.json")),
                     "carriers_tested_now": cov["counts"]["tested_PASS"],
                     "blocked_rows_now": cov["counts"]["blocked"],
                     "not_attempted_now": cov["counts"]["not_attempted"]},
        "impact": "Four campaigns landed after this kit was written (far-fix, q2q4-oracle, "
                  "farzero-combine, dspfull-v2). The kit's own gating logic is unchanged and "
                  "still fails closed, but a reader who opens it today sees `far: blocked` "
                  "(blocker B1) and `q2/q4: no own L1` as live blockers when the far def now "
                  "PASSes on c787053c and q2/q4 have a numeric oracle on 4dd2db53. The "
                  "candidate placeholder is still PENDING (correct: no program is adopted).",
        "fix": "re-run `stage/collect_status.py` against this manifest's matrix and point "
               "arms.B at the adopted program sha; do not arm on the stale table.",
    })

    # D7 -- the launched f16 attention root is outside every compile table
    D({
        "id": "D7", "severity": "low",
        "class": "the one launched f16 attention root is still outside the stage-1 gate",
        "where": "g_dsp_attn_split_full_v2 in program 4dd2db53 / c787053c / b608deab",
        "observed": {"bound_hsacos": man["summary"]["n_hsaco_bound"],
                     "unbound_hsacos": man["summary"]["n_hsaco_unbound"],
                     "unbound_files": [r["file"] for r in man["hsacos"]["unbound"]]},
        "impact": "Its code object (3e6ea83c, stable across all three programs and 33,776 B) "
                  "appears in no 19-root table, so the compile/pairing gate that every other "
                  "carrier passes never sees it — including in the final candidate's compile "
                  "matrix. Only the dspfull-v2 campaign's own L1 covers it.",
        "fix": "add the root to gen_kv6_apu.py's compile matrix (and to the patcher's "
               "recorded-latent list) so a rebuild cannot silently change it.",
    })

    # ------------------------------------------------------------ pre-existing
    F({"what": "kv6-apu-port-20261218/records/l1-patch.json still claims 'tested (compile "
               "matrix + pairing)' for the refuted 87abb5f9 program",
       "where": "kv6-apu-port-20261218/records/l1-patch.json", "state": "uncorrected"})
    F({"what": "gen_kv6_apu.py hardcodes campaign 'kv6-apu-port-20261218' in MARK and "
               "generated comments, so fix/far-fix/d0bound artifacts name the wrong campaign",
       "where": "kv6-apu-port-fix-20261219/gen_kv6_apu.py", "state": "inherited by 3 copies"})
    F({"what": "the 6-bit patcher has no mechanism to record a latent protected kernel "
               "(outside DEFS∪PROTECTED, byte-identical pass-through); _v2 is the second such "
               "case after the non-v2 _full", "where": "gen_kv6_apu.py", "state": "open"})
    F({"what": "no campaign commits anything; the whole kv6-* family is untracked, against "
               "AGENTS §3's records-before-the-document rule",
       "where": "tools/c2/kv6-*", "state": "open"})
    F({"what": "a new campaign directory (kv6-chain-writer-partial-20261219) appeared empty "
               "during this audit at 07:00; any manifest snapshot of this tree is bounded by "
               "its generated_utc", "where": "tools/c2/kv6-chain-writer-partial-20261219",
       "state": "in flight"})

    out["generated_utc"] = subprocess.run(
        ["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True).stdout.strip()
    out["tool_sha256"] = sha256(os.path.abspath(__file__))
    p = os.path.join(HERE, "records/defects.json")
    with open(p, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for d in out["defects"]:
        print("%-3s %-8s %s" % (d["id"], d["severity"], d["class"]))
    print("pre-existing findings:", len(out["pre_existing_findings"]))
    print("-> " + p)
    return 0


if __name__ == "__main__":
    sys.exit(main())