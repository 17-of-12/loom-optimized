#!/usr/bin/env python3
"""ablation_decision.py — W17-C pre-registered decision rule for the cache-capacity ablation
(PLAN.md §5). Card-free scorer over fingerprint-round JSON files.

Inputs:
    --armA <dir|file>   prefix_cache_capacity 2 (production) rounds
    --armB <dir|file>   prefix_cache_capacity 0 rounds
    --scan <dir>        optional depth-scan rounds (descriptive only; cannot override the
                        binary verdict — PLAN.md §5)
    --json <path>       optional machine-readable result

Round files follow the W8-A summary schema consumed by
w11a-determinism-a/bin/fingerprint_gate.py:
    {label, prompts_sha, cached_tokens_all_zero,
     rows: [{session, tokens, prompt_tokens, cached_tokens, content, reason}, ... x4]}
Validity and fingerprinting are an INDEPENDENT copy of fingerprint_gate.py's rules
(MIN_ROUNDS 16, PROMPT_SHAPE (30000, 34000), tokens == 256, cached_tokens == 0,
fingerprint = sha256(content + NUL + reason) per session, rounds sorted by session).

Pre-registered decision rule (PLAN.md §5, verbatim intent — W16-B Arm A acceptance):
    armA FAIL (>= 2 distinct fingerprints) AND armB PASS (exactly 1, >= 16 valid)
        -> LOCALIZES_TO_PREFIX_CACHE   (exit 0)  the cap-2 pin/COW path is causally implicated
    armA FAIL AND armB FAIL
        -> ELSEWHERE                   (exit 1)  prefix-cache reuse path exonerated;
                                                 defect is paged-KV / H-B / drafter-side
    armA not FAIL (defect does not reproduce on the production deck)
        -> INVALID                     (exit 2)  W16-B acceptance (i): the deck delta
                                                 invalidates the comparison; STOP, no claim
    either arm INCONCLUSIVE (< 16 valid rounds or validity violations)
        -> INVALID                     (exit 2)  extend that arm (pre-registered: up to 48
                                                 rounds) and re-score before any verdict

The rule is binary by design. A partial attenuation (armB >= 2 fingerprints but a much
higher modal agreement than armA) is NOT a verdict; the script reports the agreements so
the window can state the attenuation descriptively, and no causal claim beyond the binary
rule may be written from it.

Exit codes: 0 LOCALIZES, 1 ELSEWHERE, 2 INVALID, 3 input error / usage.
    (0/1/2/3 convention mirrors fingerprint_gate.py so the two scorers compose.)
"""
import hashlib
import json
import os
import sys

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
            errs.append(f"session {r.get('session')}: cached_tokens "
                        f"{r.get('cached_tokens')} != 0 (warm round)")
    if d.get("cached_tokens_all_zero") is not True:
        errs.append("cached_tokens_all_zero != true")
    return errs


def round_files(a):
    import glob
    return sorted(glob.glob(os.path.join(a, "*.json"))) if os.path.isdir(a) else [a]


def score(paths):
    fps, invalid = {}, []
    for f in paths:
        try:
            d = json.load(open(f))
        except Exception as e:
            raise SystemExit(f"INPUT ERROR {f}: {e}")
        label = d.get("label", os.path.basename(f))
        errs = valid_round(d)
        if errs:
            invalid.append((label, errs))
            continue
        fp = tuple(text_sha(r) for r in sorted(d["rows"], key=lambda r: r["session"]))
        fps.setdefault(fp, []).append(label)
    n_valid = sum(len(v) for v in fps.values())
    if len(fps) >= 2:
        verdict = "FAIL"
    elif n_valid >= MIN_ROUNDS:
        verdict = "PASS"
    else:
        verdict = "INCONCLUSIVE"
    counts = sorted((len(v) for v in fps.values()), reverse=True)
    agreement = (counts[0] / n_valid) if n_valid else None
    return {"files": len(paths), "valid": n_valid, "invalid": len(invalid),
            "distinct_fingerprints": len(fps), "verdict": verdict,
            "repertoire": counts, "modal_agreement": agreement,
            "invalid_detail": invalid}


def main(argv):
    armA_dir = armB_dir = scan_dir = json_out = None
    i = 0
    while i < len(argv):
        if argv[i] == "--armA" and i + 1 < len(argv):
            armA_dir = argv[i + 1]; i += 2
        elif argv[i] == "--armB" and i + 1 < len(argv):
            armB_dir = argv[i + 1]; i += 2
        elif argv[i] == "--scan" and i + 1 < len(argv):
            scan_dir = argv[i + 1]; i += 2
        elif argv[i] == "--json" and i + 1 < len(argv):
            json_out = argv[i + 1]; i += 2
        elif argv[i] == "--selftest":
            return selftest()
        else:
            print(__doc__)
            return 3
    if not armA_dir or not armB_dir:
        print(__doc__)
        return 3
    for p in (armA_dir, armB_dir):
        if not os.path.exists(p):
            print(f"INPUT ERROR: missing {p}")
            return 3

    A = score(round_files(armA_dir))
    B = score(round_files(armB_dir))
    scan = score(round_files(scan_dir)) if scan_dir else None

    def line(name, s):
        ag = "n/a" if s["modal_agreement"] is None else f"{s['modal_agreement'] * 100:.1f}%"
        return (f"{name}: files {s['files']}  valid {s['valid']}  invalid {s['invalid']}  "
                f"distinct {s['distinct_fingerprints']}  repertoire {s['repertoire']}  "
                f"modal agreement {ag}  gate {s['verdict']}")

    print(line("armA (cap 2)", A))
    print(line("armB (cap 0)", B))
    if scan:
        print(line("scan (descriptive only)", scan))

    if A["verdict"] == "INCONCLUSIVE" or B["verdict"] == "INCONCLUSIVE":
        verdict, code = ("INVALID - an arm is under-powered (< %d valid rounds or validity "
                         "violations); extend that arm to 48 rounds (pre-registered) and "
                         "re-score" % MIN_ROUNDS), 2
    elif A["verdict"] != "FAIL":
        verdict, code = ("INVALID - the defect does not reproduce on the production deck "
                         "(armA gate %s); W16-B acceptance (i): the deck delta invalidates "
                         "the comparison. STOP, no mechanism claim." % A["verdict"]), 2
    elif B["verdict"] == "PASS":
        verdict, code = ("LOCALIZES_TO_PREFIX_CACHE - cap 2 diverges, cap 0 gives one "
                         "fingerprint across all valid rounds; the cap-2 pin/COW path is "
                         "causally implicated.", 0)
    else:
        verdict, code = ("ELSEWHERE - both arms diverge; the prefix-cache reuse path is "
                         "exonerated; the defect is paged-KV / H-B / drafter-side "
                         "(W16-B Arm A outcome (iii)).", 1)

    # descriptive only: attenuation must never be reported as a verdict
    if (A["modal_agreement"] is not None and B["modal_agreement"] is not None
            and A["distinct_fingerprints"] >= 2 and B["distinct_fingerprints"] >= 2):
        print(f"NOTE (descriptive, not a verdict): both arms diverge; modal agreement "
              f"cap2 {A['modal_agreement'] * 100:.1f}% vs cap0 {B['modal_agreement'] * 100:.1f}%")

    print(f"VERDICT: {verdict}")
    out = {"armA": A, "armB": B, "scan": scan, "verdict": verdict,
           "exit_code": code, "rule": "PLAN.md §5 (W16-B Arm A acceptance, pre-registered)"}
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(out, fh, indent=2, sort_keys=True)
            fh.write("\n")
    return code


# ------------------------------------------------------------------ selftest
def _mk_round(path, label, fpsalt, ptok=33390):
    # content depends ONLY on fpsalt: rounds sharing a salt must share a fingerprint
    rows = [{"session": k, "tokens": 256, "prompt_tokens": ptok, "cached_tokens": 0,
             "content": f"content {fpsalt} s{k}",
             "reason": f"reason {fpsalt} s{k}"} for k in range(4)]
    json.dump({"label": label, "prompts_sha": "0" * 64, "cached_tokens_all_zero": True,
               "rows": rows}, open(path, "w"))


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w17c-ablation-selftest-")
    a, b = os.path.join(tmp, "armA"), os.path.join(tmp, "armB")
    os.makedirs(a); os.makedirs(b)

    def run(argv):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(argv)
        return rc, buf.getvalue()

    # 1. A FAIL (2 fingerprints, 16 rounds), B PASS (1 fingerprint, 16 rounds) -> 0
    for r in range(16):
        _mk_round(os.path.join(a, f"a{r:02d}.json"), f"a{r}", r % 2)
    for r in range(16):
        _mk_round(os.path.join(b, f"b{r:02d}.json"), f"b{r}", 0)
    rc, out = run(["--armA", a, "--armB", b])
    assert rc == 0 and "LOCALIZES_TO_PREFIX_CACHE" in out, (rc, out)
    # 2. A FAIL, B FAIL -> 1
    for r in range(16):
        _mk_round(os.path.join(b, f"b{r:02d}.json"), f"b{r}", r % 3)
    rc, out = run(["--armA", a, "--armB", b])
    assert rc == 1 and "ELSEWHERE" in out, (rc, out)
    # 3. A clean (1 fingerprint) -> INVALID (defect does not reproduce)
    a2 = os.path.join(tmp, "armA2"); os.makedirs(a2)
    for r in range(16):
        _mk_round(os.path.join(a2, f"a{r:02d}.json"), f"a{r}", 0)
    rc, out = run(["--armA", a2, "--armB", b])
    assert rc == 2 and "INVALID" in out, (rc, out)
    # 4. B under-powered (8 valid rounds) -> INVALID
    b2 = os.path.join(tmp, "armB2"); os.makedirs(b2)
    for r in range(8):
        _mk_round(os.path.join(b2, f"b{r:02d}.json"), f"b{r}", 0)
    rc, out = run(["--armA", a, "--armB", b2])
    assert rc == 2 and "INVALID" in out and "under-powered" in out, (rc, out)
    # 5. validity violation (warm round) makes a round invalid -> under-powered -> INVALID
    b3 = os.path.join(tmp, "armB3"); os.makedirs(b3)
    for r in range(16):
        p = os.path.join(b3, f"b{r:02d}.json")
        _mk_round(p, f"b{r}", 0)
        if r >= 8:
            d = json.load(open(p))
            d["rows"][0]["cached_tokens"] = 12345
            json.dump(d, open(p, "w"))
    rc, out = run(["--armA", a, "--armB", b3])
    assert rc == 2 and "INVALID" in out, (rc, out)
    # 6. missing input -> 3
    rc, _ = run(["--armA", os.path.join(tmp, "nope"), "--armB", b])
    assert rc == 3
    # 7. attenuation (both FAIL, B much cleaner) -> still ELSEWHERE, NOTE printed
    rc, out = run(["--armA", a, "--armB", b])
    assert rc == 1 and "NOTE" in out, (rc, out)
    print("ablation_decision.py --selftest: PASS (7 cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
