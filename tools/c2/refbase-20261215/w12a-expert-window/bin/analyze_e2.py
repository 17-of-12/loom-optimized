#!/usr/bin/env python3
"""W12-A corrected E analysis (analyze_e2.py).

Supersedes the "pooled"/"cache_served_fraction" section of analyze_e.py,
which pooled E_v across ALL rows of a session (8128 draws/visit — the
whole-workload footprint) and then compared it to the per-step t=4 issued
volume, producing a meaningless negative fraction (-2.25). Do not publish
those two numbers.

What this computes, all from the same rows.jsonl (t=1 single-token appends):

  A. workload footprint per visit: distinct experts over all 1016 rows
     (what analyze_e's "pooled" actually measured — renamed honestly).

  B. t=4 approximation (PLAN caveat a, done per step index): for each step
     index i, union the 4 sessions' 8 draws per visit -> 32 draws, the
     distinct-expert count of a hypothetical concurrent t=4 batch step.
     Mean over the 254 step indices, vs the 32 slots a t=4 step issues per
     visit. Scope caveat: the 4 sessions are DIFFERENT prompts at the same
     step index; a real t=4 batch is 4 different sequences — same structure,
     different token distribution. This is an approximation, not a
     measurement of a real t=4 step.

  C. cross-step reuse at t=1 (single-stream decode): per visit, the fraction
     of a step's 8 draws already present in that visit's PREVIOUS step's
     distinct set. This is the reuse structure a decode-step cache would see
     at t=1 — the operationally meaningful number for the 4.2 GB question at
     t=1 scope (issued t=1 = 44*8*2,985,984 + 4*8*5,640,192 B).

  D. within-visit tie rate at t=1: rows where E_v < 8 (top-8 with ties).

Expert weight constants (W11-B PLAN / model card):
  nvfp4 gu (visits 0..43): 2,985,984 B/expert
  q8_0 fused (visits 44..47): 5,640,192 B/expert
"""
import json
import sys
from collections import Counter

NVFP4_GU = 2_985_984
Q8_FUSED = 5_640_192
N_VISITS = 48
N_GU = 44
ISSUED_T1_NV = N_GU * 8 * NVFP4_GU
ISSUED_T1_Q8 = (N_VISITS - N_GU) * 8 * Q8_FUSED
ISSUED_T4_NV = N_GU * 32 * NVFP4_GU
ISSUED_T4_Q8 = (N_VISITS - N_GU) * 32 * Q8_FUSED


def hist(vals):
    c = Counter(vals)
    return {str(k): c[k] for k in sorted(c)}


def main(capture_dir, out_path):
    rows = []
    with open(capture_dir + "/rows.jsonl") as f:
        for line in f:
            r = json.loads(line)
            if r.get("kind") == "decode" and r.get("valid"):
                rows.append(r)
    by_sess = {}
    for r in rows:
        by_sess.setdefault(r["sess"], []).append(r)
    sess_ids = sorted(by_sess)
    steps = sorted({r["step"] for r in rows})
    report = {
        "n_rows": len(rows),
        "sessions": sess_ids,
        "n_steps": len(steps),
        "scope": "t=1 single-token appends; 4 sessions = 4 different 33k-prompt "
                 "workloads, 254 completion tokens each",
    }

    # A. workload footprint per visit
    footprint = []
    for v in range(N_VISITS):
        pool = set()
        for s in sess_ids:
            for r in by_sess[s]:
                pool.update(r["ids"][v])
        footprint.append(len(pool))
    report["A_workload_footprint_per_visit"] = {
        "nvfp4_mean": round(sum(footprint[:N_GU]) / N_GU, 2),
        "q8_mean": round(sum(footprint[N_GU:]) / (N_VISITS - N_GU), 2),
        "nvfp4_hist": hist(footprint[:N_GU]),
        "note": "distinct experts per visit over all 1016 rows (8128 draws/visit); "
                "this is analyze_e's 'pooled' section renamed — NOT a per-step quantity",
    }

    # B. t=4 approximation, per step index
    per_visit_t4 = []  # mean over steps of per-visit distinct-of-32
    t4_distinct_bytes_nv, t4_distinct_bytes_q8 = [], []
    for i in steps:
        dv, nb, qb = [], 0, 0
        for v in range(N_VISITS):
            pool = set()
            for s in sess_ids:
                r = next((x for x in by_sess[s] if x["step"] == i), None)
                if r is not None:
                    pool.update(r["ids"][v])
            dv.append(len(pool))
            nb += len(pool) * (NVFP4_GU if v < N_GU else 0)
            qb += len(pool) * (0 if v < N_GU else Q8_FUSED)
        per_visit_t4.append(dv)
        t4_distinct_bytes_nv.append(nb)
        t4_distinct_bytes_q8.append(qb)
    mean_dv = [round(sum(per_visit_t4[i][v] for i in range(len(steps))) / len(steps), 3)
               for v in range(N_VISITS)]
    mean_nv = sum(t4_distinct_bytes_nv) / len(steps)
    mean_q8 = sum(t4_distinct_bytes_q8) / len(steps)
    report["B_t4_approximation_per_step_index"] = {
        "E_v_mean_of_32_draws_per_visit": mean_dv,
        "nvfp4_mean": round(sum(mean_dv[:N_GU]) / N_GU, 2),
        "q8_mean": round(sum(mean_dv[N_GU:]) / (N_VISITS - N_GU), 2),
        "distinct_bytes_step_nvfp4_gu": round(mean_nv, 1),
        "distinct_bytes_step_q8_fused": round(mean_q8, 1),
        "issued_t4_nvfp4_gu": ISSUED_T4_NV,
        "issued_t4_q8_fused": ISSUED_T4_Q8,
        "cache_served_fraction_nvfp4_gu": round(1 - mean_nv / ISSUED_T4_NV, 4),
        "cache_served_fraction_total": round(
            1 - (mean_nv + mean_q8) / (ISSUED_T4_NV + ISSUED_T4_Q8), 4),
        "caveat": "4 different prompts at the same step index approximate a t=4 batch "
                  "step (PLAN caveat a); not a measured t=4 step",
    }

    # C. cross-step reuse at t=1 (per visit, vs previous step's distinct set)
    reuse_nv, reuse_q8 = [], []
    for s in sess_ids:
        rr = sorted(by_sess[s], key=lambda r: r["step"])
        rn, rq = [], []
        for prev, cur in zip(rr, rr[1:]):
            nn = dd = 0
            for v in range(N_VISITS):
                pset = set(prev["ids"][v])
                cset = cur["ids"][v]
                hits = sum(1 for x in cset if x in pset)
                if v < N_GU:
                    nn += hits
                else:
                    dd += hits
            rn.append(nn / (N_GU * 8))
            rq.append(dd / ((N_VISITS - N_GU) * 8))
        reuse_nv.append(sum(rn) / len(rn))
        reuse_q8.append(sum(rq) / len(rq))
    report["C_cross_step_reuse_t1"] = {
        "nvfp4_reuse_fraction_mean": round(sum(reuse_nv) / len(reuse_nv), 4),
        "q8_reuse_fraction_mean": round(sum(reuse_q8) / len(reuse_q8), 4),
        "per_session_nvfp4": [round(x, 4) for x in reuse_nv],
        "issued_t1_nvfp4_gu": ISSUED_T1_NV,
        "issued_t1_q8_fused": ISSUED_T1_Q8,
        "note": "fraction of a step's draws already present in the SAME visit's previous "
                "step distinct set; at t=1 this is the only reuse a step cache sees "
                "(within-visit ties are 0, see D)",
    }

    # D. within-visit tie rate at t=1
    tie_rows = 0
    tie_visits = 0
    tot_visits = 0
    for r in rows:
        row_ties = False
        for v in range(N_VISITS):
            tot_visits += 1
            if len(set(r["ids"][v])) < 8:
                tie_visits += 1
                row_ties = True
        if row_ties:
            tie_rows += 1
    report["D_within_visit_ties_t1"] = {
        "rows_with_any_tie": tie_rows,
        "n_rows": len(rows),
        "visit_slots_with_ties": tie_visits,
        "n_visit_slots": tot_visits,
        "note": "top-8 of 128 with no ties => E_v saturated at 8 for those slots",
    }

    with open(out_path, "w") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])