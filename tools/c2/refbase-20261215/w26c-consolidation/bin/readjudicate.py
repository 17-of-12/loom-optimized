#!/usr/bin/env python3
"""W26-C: re-adjudicate the committed W24-A fp8-KV records under rule v2.

Reads the three committed W24-A records, verifies their sha256 against the values cited in
L2-RULE-V2-AMENDMENT.md (fail closed on any mismatch), evaluates the four v2 clauses on the
measured values (no re-measurement: values come from the committed distribution), and writes
records/w26c-readjudication-20261217.json.
"""
import hashlib
import json
import re
import sys
from datetime import datetime, timezone

ROOT = "../"
INPUTS = {
    "verdict": (ROOT + "w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json",
                "ba214457322fff8f57b232c5192ed535ca695a3e6feadbd7cf477f810a059961"),
    "distribution": (ROOT + "w24a-fp8-multipos/records/m1-distribution-full.txt",
                     "fcf4b96a7c738b422178f88414607cc1f467d97f52a2cdbf18e6094721e49504"),
    "band_rescore": (ROOT + "w24a-fp8-multipos/records/old-band-rescore.txt",
                     "0b6d5116d4d21e07bf1db590f77f223c4bc8eb1c822b2d9e09e126442ca7e068"),
}
MEAN_CAP_V1 = 0.0028036          # W22-D PLAN s1 stricter primary (v1)
CONTINUITY = 0.00304             # W22-D PLAN s1 continuity threshold (v2 C1)
BAND_MAX = 0.081331              # F2 band max (v2 C4 reference)
C4_FACTOR = 1.25                 # master-architect directive value
TOP1_MIN = 99.000                # v1/v2 unchanged
C4_CAP = round(C4_FACTOR * BAND_MAX, 8)


def die(msg):
    print(f"READJUDICATION FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "records/w26c-readjudication-20261217.json"
    hashes = {}
    for key, (path, expect) in INPUTS.items():
        got = hashlib.sha256(open(path, "rb").read()).hexdigest()
        hashes[key] = {"path": path, "sha256": got}
        if got != expect:
            die(f"input {key} sha {got} != cited {expect} (amendment cites a different input)")

    verdict = json.load(open(INPUTS["verdict"][0]))["M1_verdict"]
    mean, p50, p95, p99, mx = verdict["mean"], verdict["p50"], verdict["p95"], verdict["p99"], verdict["max"]
    m = re.match(r"(\d+)/(\d+) = ([0-9.]+)%", verdict["top1_agreement"])
    if not m or int(m.group(2)) != 360:
        die(f"top1_agreement unparseable or n != 360: {verdict['top1_agreement']}")
    top1 = float(m.group(3))
    nf = verdict["non_finite_logits"]
    nonfinite = nf["B-corpus"] + nf["C1-corpus"]
    band = verdict["comparison_to_band_F2"]["nov_old_pair_band"]
    boot = verdict["bootstrap_95CI_mean"]
    rev_mean = verdict["reverse_KL_CnormB"]["mean"]

    # sanity: the distribution summary's mean/n must equal the verdict record (same window)
    dist_mean, dist_n = None, 0
    for line in open(INPUTS["distribution"][0]):
        if line.startswith("KL(B||C)"):
            mm = re.search(r"n=(\d+) mean=([0-9.eE+-]+)", line)
            dist_n, dist_mean = int(mm.group(1)), float(mm.group(2))
    if dist_n != 360 or abs(dist_mean - mean) > 1e-12:
        die(f"distribution mean {dist_mean} (n={dist_n}) != verdict mean {mean} — records disagree")

    clauses = [
        ("C1_mean", mean <= CONTINUITY, f"mean {mean} <= {CONTINUITY}",
         f"{100*(CONTINUITY-mean)/CONTINUITY:.1f}% below cap"),
        ("C2_top1", top1 >= TOP1_MIN, f"top-1 {top1}% >= {TOP1_MIN}%",
         f"+{top1-TOP1_MIN:.3f} pp"),
        ("C3_nonfinite", nonfinite == 0, f"non-finite {nonfinite} == 0",
         f"0 of {nf['of_each']} per arm"),
        ("C4_max", mx <= C4_CAP, f"max {mx} <= {C4_FACTOR}x band_max {BAND_MAX} = {C4_CAP}",
         f"{100*(C4_CAP-mx)/C4_CAP:.1f}% below cap"),
    ]
    failed = [c for c in clauses if not c[1]]
    verdict_v2 = "PASS" if not failed else "FAIL"

    rec = {
        "record": "w26c-fp8-l2-rule-v2-readjudication",
        "lane": "W26-C (implement-qwen4) consolidation",
        "date_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "claim_class": "tested",
        "scope": ("re-adjudication of the committed W24-A corpus records under rule v2; "
                  "no new measurement, no card, no service. Scope: corpus 184k / entropy corpus "
                  "030644e7 / December stack (prod 534f6e73 + d2edf75 vs twin a9a9bd03 + d2edf75) "
                  "/ n=360 / one window per arm. Not an equivalence proof."),
        "inputs": hashes,
        "quantity": ("KL(B-fp8 e4m3 global KV || C-f16 twin), nats, full vocab, position-aligned, "
                     "fp8-first (F2 convention); corpus n=360; scorer 60448f59f6684767"),
        "v1_adjudication": {
            "rule": ("W22-D PLAN s6.3 (sha 9c59e708...), frozen 2026-12-17; rule 3 PASS band "
                     "0 < mean <= 0.0028036 AND top-1 >= 99% AND no non-finite; rule 4 FAIL "
                     "mean > 0.0028036 OR top-1 < 99% OR non-finite OR max > 10*mean"),
            "verdict_of_record": "FAIL_AS_WRITTEN",
            "triggers": [f"mean {mean} > {MEAN_CAP_V1} (+{100*(mean-MEAN_CAP_V1)/MEAN_CAP_V1:.2f}%)",
                         f"max {mx} > 10*mean ({10*mean:.6f})"],
            "rule_defect": ("rule 4 max clause is self-contradictory: the F2 reference band's own "
                            f"max {band['max']} = {band['max']/band['mean']:.1f}x its own mean "
                            f"{band['mean']} violates max > 10*mean; the mean clause is a point "
                            "cap on a noisy statistic (bootstrap CI contains the band value)"),
        },
        "v2_adjudication": {
            "rule": ("rule v2, L2-RULE-V2-AMENDMENT.md s2 (pre-registered 2026-12-17): C1 "
                     f"mean <= {CONTINUITY}; C2 top-1 >= {TOP1_MIN}%; C3 no non-finite; C4 max <= "
                     f"{C4_FACTOR} x band_max = {C4_CAP}. Corpus-scale band-reproduction only."),
            "clauses": [{"clause": c[0], "pass": c[1], "statement": c[2], "margin": c[3]}
                        for c in clauses],
            "verdict": verdict_v2,
            "mandatory_reporting": {
                "v1_stricter_threshold_exceeded": mean > MEAN_CAP_V1,
                "v1_delta_pct": round(100 * (mean - MEAN_CAP_V1) / MEAN_CAP_V1, 2),
                "bootstrap_ci95_mean": boot,
                "band_reproduction_deltas_pct": {
                    "mean": round(100 * (mean - band["mean"]) / band["mean"], 1),
                    "p50": round(100 * (p50 - band["p50"]) / band["p50"], 1),
                    "p95": round(100 * (p95 - band["p95"]) / band["p95"], 1),
                    "p99": round(100 * (p99 - band["p99"]) / band["p99"], 1),
                    "max": round(100 * (mx - band["max"]) / band["max"], 1),
                    "reverse_mean": round(100 * (rev_mean - band["reverse_mean"])
                                            / band["reverse_mean"], 1),
                },
                "divergent_positions": [verdict["divergent_position"]],
            },
            "measured": {"mean": mean, "p50": p50, "p95": p95, "p99": p99, "max": mx,
                         "top1_agreement": verdict["top1_agreement"], "nonfinite": nonfinite,
                         "reverse_mean": rev_mean},
        },
        "both_adjudications_in": "lean-kernel:docs/34-DEPLOYMENT-LEDGER.md row 23",
        "corrections_applied_to": [
            "loom-optimized:tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md",
            "loom-optimized:tools/c2/refbase-20261215/w22a-exact-bisect/REPORT.md",
            "loom-optimized:tools/c2/refbase-20261215/w23a-rows-geometry/REPORT.md",
            "loom-optimized:tools/c2/refbase-20261215/w24b-determinism-boundary/REPORT.md",
        ],
        "open": ("window O (old-pair control) not runnable on the December stack (terminal "
                 "registration rejection, code 3, W24-A report s2) — O1-O5 not_attempted; the "
                 "+0.70% mean excess is reported, not attributed. Stop re-measuring fp8 quality "
                 "on this stack (master-architect verdict 2026-12-17)."),
    }
    with open(out, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    print(f"READJUDICATION {verdict_v2} under rule v2: " +
          "; ".join(f"{c[0]} {'PASS' if c[1] else 'FAIL'}" for c in clauses))
    print(f"v1 of record: FAIL_AS_WRITTEN (preserved) — both adjudications go to ledger row 23")
    print(f"record: {out}")


if __name__ == "__main__":
    main()