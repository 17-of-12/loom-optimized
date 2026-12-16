#!/usr/bin/env python3
"""fingerprint_gate.py — W11-A primary gate scorer (VERIFY-PLAN.md §2, pre-registered).

Usage: fingerprint_gate.py <round.json> [<round.json> ...]   (or a directory of *.json)
One file per round, W8-A summary schema: {label, prompts_sha, cached_tokens_all_zero,
rows: [{session, tokens, prompt_tokens, cached_tokens, content, reason}, ... x4]}.

Computes the pre-registered decision rule:
  PASS          N >= 16 valid rounds AND exactly 1 distinct fingerprint
  FAIL          >= 2 distinct fingerprints among valid rounds
  INCONCLUSIVE  < 16 valid rounds, or any validity violation (reported)
Exit 0 = PASS, 1 = FAIL, 2 = INCONCLUSIVE, 3 = input error.
"""
import glob, hashlib, json, os, sys

MIN_ROUNDS = 16
PROMPT_SHAPE = (30000, 34000)

def text_sha(row):
    return hashlib.sha256((row["content"] + "\x00" + row["reason"]).encode()).hexdigest()

def valid_round(d):
    errs = []
    rows = d.get("rows", [])
    if len(rows) != 4:
        errs.append(f"session count {len(rows)} != 4")
    for r in rows:
        if r.get("tokens") != 256:
            errs.append(f"session {r.get('session')}: tokens {r.get('tokens')} != 256")
        pt = r.get("prompt_tokens")
        if pt is None or not (PROMPT_SHAPE[0] <= pt <= PROMPT_SHAPE[1]):
            errs.append(f"session {r.get('session')}: prompt_tokens {pt} outside {PROMPT_SHAPE}")
        if r.get("cached_tokens", 0) != 0:
            errs.append(f"session {r.get('session')}: cached_tokens {r.get('cached_tokens')} != 0 (warm round)")
    if d.get("cached_tokens_all_zero") is not True:
        errs.append("cached_tokens_all_zero != true")
    return errs

def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__); return 3
    files = []
    for a in args:
        files.extend(sorted(glob.glob(os.path.join(a, "*.json"))) if os.path.isdir(a) else [a])
    fps, invalid = {}, []
    for f in files:
        try:
            d = json.load(open(f))
        except Exception as e:
            print(f"INPUT ERROR {f}: {e}"); return 3
        label = d.get("label", os.path.basename(f))
        errs = valid_round(d)
        if errs:
            invalid.append((label, errs)); continue
        fp = tuple(text_sha(r) for r in sorted(d["rows"], key=lambda r: r["session"]))
        fps.setdefault(fp, []).append(label)
    n_valid = sum(len(v) for v in fps.values())
    print(f"rounds: {len(files)}  valid: {n_valid}  invalid: {len(invalid)}  "
          f"distinct fingerprints: {len(fps)}")
    for i, (fp, labels) in enumerate(sorted(fps.items(), key=lambda kv: -len(kv[1]))):
        print(f"  FP#{i}: {len(labels)} round(s)  sha[0:12]={fp[0][:12]}  rounds={labels}")
    for label, errs in invalid:
        print(f"  INVALID {label}: {'; '.join(errs)}")
    if len(fps) >= 2:
        print("VERDICT: FAIL - defect persists (>= 2 distinct fingerprints)"); return 1
    if len(fps) == 1 and n_valid >= MIN_ROUNDS:
        print(f"VERDICT: PASS - fix demonstrated ({n_valid}/{n_valid} rounds, one fingerprint)"); return 0
    print(f"VERDICT: INCONCLUSIVE (< {MIN_ROUNDS} valid rounds or validity violations)"); return 2

if __name__ == "__main__":
    sys.exit(main())