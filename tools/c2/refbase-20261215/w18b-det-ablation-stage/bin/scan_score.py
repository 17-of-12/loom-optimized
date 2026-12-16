#!/usr/bin/env python3
"""scan_score.py — descriptive depth-scan scorer for the W17-C ablation window
(W18-B staging addendum D6). The pre-registered scorers (fingerprint_gate.py,
ablation_decision.py) hard-code PROMPT_SHAPE (30000, 34000) and tokens == 256,
so depth-scan rounds at 8,183 / 15,990 / 4,090-4,100 tokens are INVALID to them
by construction. This scorer counts fingerprints per depth per arm with a
parameterized shape gate and computes NO verdict — the plan's scan is
descriptive only (PLAN.md §5: "no verdict is computed from it"). The
pre-registered decision rule lives only in ablation_decision.py and is not
touched here.

Validity (same fields as fingerprint_gate.py, shape gate parameterized):
  4 rows, tokens == 256, pmin <= prompt_tokens <= pmax, cached_tokens == 0,
  cached_tokens_all_zero == true. Fingerprint = per-session tuple of
  sha256(content + NUL + reason), rounds sorted by session.

Usage:
  scan_score.py --rounds <dir|file> --pmin <int> --pmax <int> [--label <name>]
                [--json <path>]
Exit: 0 ok (always, when inputs parse), 3 input error. No verdict exit codes.
"""
import argparse
import glob
import hashlib
import json
import os
import sys

MIN_ROWS = 4
TOKENS = 256


def text_sha(row):
    return hashlib.sha256((row["content"] + "\x00" + row["reason"]).encode()).hexdigest()


def valid_round(d, pmin, pmax):
    errs = []
    rows = d.get("rows", [])
    if len(rows) != MIN_ROWS:
        errs.append(f"session count {len(rows)} != 4")
    for r in rows:
        if r.get("tokens") != TOKENS:
            errs.append(f"session {r.get('session')}: tokens {r.get('tokens')} != 256")
        pt = r.get("prompt_tokens")
        if pt is None or not (pmin <= pt <= pmax):
            errs.append(f"session {r.get('session')}: prompt_tokens {pt} outside [{pmin},{pmax}]")
        if r.get("cached_tokens", 0) != 0:
            errs.append(f"session {r.get('session')}: cached_tokens "
                        f"{r.get('cached_tokens')} != 0 (warm round)")
    if d.get("cached_tokens_all_zero") is not True:
        errs.append("cached_tokens_all_zero != true")
    return errs


def score(paths, pmin, pmax):
    fps, invalid = {}, []
    for f in paths:
        d = json.load(open(f))
        label = d.get("label", os.path.basename(f))
        errs = valid_round(d, pmin, pmax)
        if errs:
            invalid.append((label, errs))
            continue
        fp = tuple(text_sha(r) for r in sorted(d["rows"], key=lambda r: r["session"]))
        fps.setdefault(fp, []).append(label)
    n_valid = sum(len(v) for v in fps.values())
    counts = sorted((len(v) for v in fps.values()), reverse=True)
    return {"files": len(paths), "valid": n_valid, "invalid": len(invalid),
            "distinct_fingerprints": len(fps),
            "repertoire": counts,
            "modal_agreement": (counts[0] / n_valid) if n_valid else None,
            "invalid_detail": invalid}


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="scan-score-selftest-")

    def mk(path, label, salt, ptok):
        rows = [{"session": k, "tokens": 256, "prompt_tokens": ptok, "cached_tokens": 0,
                 "content": f"c{salt} s{k}", "reason": f"r{salt} s{k}"} for k in range(4)]
        json.dump({"label": label, "prompts_sha": "0" * 64,
                   "cached_tokens_all_zero": True, "rows": rows}, open(path, "w"))

    d = os.path.join(tmp, "rounds")
    os.makedirs(d)
    for r in range(8):  # 6 clean at depth 8183, 2 divergent (distinct salts)
        mk(os.path.join(d, f"r{r}.json"), f"r{r}", 0 if r < 6 else r, 8183)
    s = score(sorted(glob.glob(os.path.join(d, "*.json"))), 8000, 8400)
    assert s["valid"] == 8 and s["distinct_fingerprints"] == 3, s
    assert s["repertoire"] == [6, 1, 1], s
    assert abs(s["modal_agreement"] - 0.75) < 1e-9, s
    # wrong shape window -> all invalid (proves the gate is live, not decorative)
    s2 = score(sorted(glob.glob(os.path.join(d, "*.json"))), 30000, 34000)
    assert s2["valid"] == 0 and s2["invalid"] == 8, s2
    # warm round invalid
    p = os.path.join(d, "r0.json")
    j = json.load(open(p)); j["rows"][0]["cached_tokens"] = 7
    json.dump(j, open(p, "w"))
    s3 = score([p], 8000, 8400)
    assert s3["valid"] == 0 and s3["invalid"] == 1, s3
    print("scan_score.py --selftest: PASS (3 cases)")
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", required=True)
    ap.add_argument("--pmin", type=int, required=True)
    ap.add_argument("--pmax", type=int, required=True)
    ap.add_argument("--label", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    if not os.path.exists(a.rounds):
        print(f"INPUT ERROR: missing {a.rounds}")
        return 3
    paths = sorted(glob.glob(os.path.join(a.rounds, "*.json"))) \
        if os.path.isdir(a.rounds) else [a.rounds]
    try:
        s = score(paths, a.pmin, a.pmax)
    except Exception as e:
        print(f"INPUT ERROR: {e}")
        return 3
    name = a.label or os.path.basename(a.rounds)
    ag = "n/a" if s["modal_agreement"] is None else f"{s['modal_agreement'] * 100:.1f}%"
    print(f"{name} [{a.pmin},{a.pmax}]: files {s['files']}  valid {s['valid']}  "
          f"invalid {s['invalid']}  distinct {s['distinct_fingerprints']}  "
          f"repertoire {s['repertoire']}  modal agreement {ag}  "
          f"(descriptive; no verdict — PLAN.md §5)")
    for label, errs in s["invalid_detail"]:
        print(f"  INVALID {label}: {'; '.join(errs)}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"label": name, "pmin": a.pmin, "pmax": a.pmax, **s}, fh,
                      indent=2, sort_keys=True)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
