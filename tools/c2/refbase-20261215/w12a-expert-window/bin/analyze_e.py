#!/usr/bin/env python3
"""W12-A: compute E (distinct experts per visit) from the tap capture.

PLAN.md (w11b-expert-tap) §4, executed verbatim:
  - E_v per visit per session row (t=1: <= 8 distinct of 8 draws).
  - Pooled E_v over the 4 sessions' rows per visit (approximates the union of
    a concurrent t=4 step — caveat (a) of the plan).
  - D_step over nvfp4 visits (0..43) and q8_0 visits (44..47) separately.
  - Estimated distinct weight bytes per step:
        sum_{v<44} E_v * 2,985,984   (nvfp4 gu)
      + sum_{v>=44} E_v * 5,640,192  (q8_0 fused)
    vs the 4.2 GB issued figure (gu-only, t=4 = 44 x 32 x 2,985,984 B).
    Cache-served fraction = 1 - distinct/issued. Scope: gu bytes only.

Inputs: capture dir with rows.jsonl (+ rows.raw.gz, manifest.json) and
optionally replay.jsonl (determinism). Output: E-report.json on stdout and/or
--out; histogram printed.
"""
import argparse
import gzip
import hashlib
import json
import sys

NVFP4_GU = 2_985_984      # B per distinct expert, nvfp4 gu (visits 0..43)
Q8_FUSED = 5_640_192      # B per distinct expert, q8_0 fused (visits 44..47)
ISSUED_NVFP4_T4 = 44 * 32 * NVFP4_GU     # 4,204,216,320 B = the 4.2 GB figure
ISSUED_Q8_T4 = 4 * 32 * Q8_FUSED         # 721,944,576 B
ISSUED_NVFP4_T1 = 44 * 8 * NVFP4_GU      # 1,051,066,368 B
ISSUED_Q8_T1 = 4 * 8 * Q8_FUSED          # 180,486,144 B


def load_rows(path):
    rows = []
    with open(path) as f:
        for line in f:
            r = json.loads(line)
            if r.get("kind") == "decode" and r.get("valid"):
                rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("capture_dir")
    ap.add_argument("--out")
    a = ap.parse_args()
    d = a.capture_dir.rstrip("/")

    rows = load_rows(d + "/rows.jsonl")
    manifest = json.load(open(d + "/manifest.json"))
    by_sess = {}
    for r in rows:
        by_sess.setdefault(r["sess"], []).append(r)
    sess_ids = sorted(by_sess)
    report = {"record": "w12a-E-report", "capture_dir": d}

    # raw-bytes integrity: re-hash the gz stream against the manifest
    raw = gzip.open(d + "/rows.raw.gz", "rb").read()
    n_rows = manifest["total_decode_rows"]
    exp_bytes = n_rows * 8192
    report["raw_integrity"] = {
        "manifest_rows": n_rows, "rows_jsonl_valid": len(rows),
        "raw_bytes": len(raw), "expected_bytes": exp_bytes,
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "manifest_first_sha": manifest["rows"][0]["sha256"] if manifest["rows"] else None,
        "ok": len(raw) == exp_bytes and len(rows) == n_rows,
    }
    if not report["raw_integrity"]["ok"]:
        print(json.dumps(report, indent=1))
        raise SystemExit("FAIL: raw bytes / row count mismatch vs manifest")

    per_sess = {}
    for s in sess_ids:
        rr = sorted(by_sess[s], key=lambda r: r["step"])
        # per-row E_v: row["ids"][v] is a list of t*8 ids (t=1 -> 8)
        E = [[len(set(row["ids"][v])) for v in range(48)] for row in rr]
        # duplicates within a visit are possible (top-8 of 128 with ties -> distinct < 8)
        per_sess[s] = {
            "n_steps": len(rr),
            "E_v_mean_per_visit": [round(sum(E[i][v] for i in range(len(rr))) / len(rr), 3)
                                   for v in range(48)],
            "E_row_hist": _hist([e for row in E for e in row]),
            "distinct_bytes_step_mean": round(sum(
                sum(E[i][v] * (NVFP4_GU if v < 44 else Q8_FUSED) for v in range(48))
                for i in range(len(rr))) / len(rr), 1),
        }
        # per-step pooled distinct across visits
        D_nv = []
        D_q8 = []
        for row in rr:
            D_nv.append(len(set(x for v in range(44) for x in row["ids"][v])))
            D_q8.append(len(set(x for v in range(44, 48) for x in row["ids"][v])))
        per_sess[s]["D_step_nvfp4_mean"] = round(sum(D_nv) / len(D_nv), 2)
        per_sess[s]["D_step_q8_mean"] = round(sum(D_q8) / len(D_q8), 2)
        per_sess[s]["D_step_nvfp4_min_max"] = [min(D_nv), max(D_nv)]
        per_sess[s]["D_step_q8_min_max"] = [min(D_q8), max(D_q8)]
    report["per_session"] = {str(k): v for k, v in per_sess.items()}

    # pooled across sessions (the t=4-union approximation)
    pooled_E = []
    for v in range(48):
        pool = set()
        for s in sess_ids:
            for row in by_sess[s]:
                pool.update(row["ids"][v])
        pooled_E.append(len(pool))
    nv_bytes = sum(pooled_E[v] * NVFP4_GU for v in range(44))
    q8_bytes = sum(pooled_E[v] * Q8_FUSED for v in range(44, 48))
    report["pooled"] = {
        "E_v_per_visit": pooled_E,
        "E_v_nvfp4_mean": round(sum(pooled_E[:44]) / 44, 2),
        "E_v_q8_mean": round(sum(pooled_E[44:]) / 4, 2),
        "E_hist_per_visit_draws": _hist(pooled_E),
        "distinct_bytes_step_nvfp4_gu": nv_bytes,
        "distinct_bytes_step_q8_fused": q8_bytes,
        "distinct_bytes_step_total": nv_bytes + q8_bytes,
        "issued_nvfp4_gu_t4": ISSUED_NVFP4_T4,
        "issued_q8_fused_t4": ISSUED_Q8_T4,
        "cache_served_fraction_nvfp4_gu_vs_4p2GB": round(1 - nv_bytes / ISSUED_NVFP4_T4, 4),
        "cache_served_fraction_total_vs_t4_issued": round(
            1 - (nv_bytes + q8_bytes) / (ISSUED_NVFP4_T4 + ISSUED_Q8_T4), 4),
        "note": "pooled E_v over 4 sessions x 8 draws approximates a concurrent t=4 step "
                "(plan caveat a); issued figures are gu-only for the 4.2 GB comparison",
    }
    # t=1 single-session scope (every session separately vs t=1 issued)
    report["t1_scope"] = {
        "issued_nvfp4_gu_t1": ISSUED_NVFP4_T1,
        "issued_q8_fused_t1": ISSUED_Q8_T1,
        "per_session_distinct_bytes_mean": {
            str(s): per_sess[s]["distinct_bytes_step_mean"] for s in sess_ids},
    }

    # determinism: replay vs session 0
    try:
        rep = load_rows(d + "/replay.jsonl")
        base = sorted(by_sess[sess_ids[0]], key=lambda r: r["step"])
        if len(rep) != len(base):
            report["determinism"] = {"ok": False,
                                     "reason": "row count %d != original %d" % (len(rep), len(base))}
        else:
            diffs = [i for i, (x, y) in enumerate(zip(base, rep)) if x["ids"] != y["ids"]]
            report["determinism"] = {"ok": not diffs, "n_steps": len(base),
                                     "n_diff_steps": len(diffs), "first_diffs": diffs[:10]}
    except FileNotFoundError:
        report["determinism"] = {"ok": None, "reason": "no replay.jsonl"}

    out = json.dumps(report, indent=1)
    if a.out:
        open(a.out, "w").write(out + "\n")
    print(out)
    print("== E_v histogram (pooled distinct-of-%d draws per visit) ==" % (4 * 8))
    for k, v in sorted(report["pooled"]["E_hist_per_visit_draws"].items()):
        print("  E=%s: %d visits" % (k, v))


def _hist(vals):
    h = {}
    for v in vals:
        h[str(v)] = h.get(str(v), 0) + 1
    return h


if __name__ == "__main__":
    main()
