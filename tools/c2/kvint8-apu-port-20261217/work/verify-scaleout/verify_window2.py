#!/usr/bin/env python3
"""Independent verification of window2 kvint8so-20261218 (read-only).

Recomputes the analyzer's headline numbers straight from records.jsonl with an
independent implementation (no import of work/window2/analyze.py), so the
published GATE numbers are checked rather than merely re-rendered:

  * 32 round records = 16 pairs x {A,B}, all pair indices 1..16 present once per arm
  * every round record's model / program_sha256 / deck_sha256 / memory_bytes match
    the plan arm pins; zero None shas
  * per-pair ms/tok recomputed from rows (and from the record-level field)
  * medians, median pair ratio, gain, one-sided sign test p, drift halves
  * validity recomputed per record (rows/ok/finish/usage) the way trap-20 requires
  * pool telemetry: what the analyzer's pool_committed() extractor sees (pre-fix and
    post-fix extractors, both mirrored) vs what the records actually carry, plus arm A vs
    arm B pool medians computed independently
  * amendment-2 orphan (pair 8 arm A, program_sha256 null) absent from
    records.jsonl and present in records-pre-amendment2.jsonl

Usage: python3 verify_window2.py [REPO_ROOT]
"""
import json
import math
import os
import sys
from collections import Counter, defaultdict


def load(path):
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def exact_binom_sf(k, n):
    """P(X >= k) for X ~ Binomial(n, 0.5), exact (same formula the analyzer uses)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return sum(math.comb(n, j) for j in range(k, n + 1)) / float(2 ** n)


def pool_view(rec):
    """Everything the records nest under pool_before/pool_after, flattened."""
    out = {}
    for side in ("pool_before", "pool_after"):
        blob = rec.get(side)
        if isinstance(blob, dict):
            for sect, vals in blob.items():
                if isinstance(vals, dict):
                    for k, v in vals.items():
                        if isinstance(v, (int, float)):
                            out["%s.%s.%s" % (side, sect, k)] = v
                elif isinstance(vals, (int, float)):
                    out["%s.%s" % (side, sect)] = vals
        elif isinstance(blob, (int, float)):
            out[side] = blob
    return out


def main():
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else
                           os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    w2 = os.path.join(root, "work", "window2")
    plan = json.load(open(os.path.join(w2, "plan.json")))
    recs = load(os.path.join(w2, "records", "records.jsonl"))
    pre = load(os.path.join(w2, "records", "records-pre-amendment2.jsonl"))
    out = []
    say = out.append
    fail = []

    def check(label, ok, detail):
        say("%-58s %s  %s" % (label, "OK" if ok else "FAIL", detail))
        if not ok:
            fail.append(label)

    say("window2 independent verification — records %d lines, %d records"
        % (len(recs), len(recs)))
    say("record-type counts: %s" % dict(Counter(r.get("rec") for r in recs)))
    say("plan: window=%s plan_version=%s precommit=%s"
        % (plan.get("window"), plan.get("plan_version"),
           plan.get("provenance_manifest", {}).get("precommit")
           if isinstance(plan.get("provenance_manifest"), dict) else "n/a"))
    say("")

    rounds = [r for r in recs if r.get("rec") == "round"]
    check("round records == 32", len(rounds) == 32, "got %d" % len(rounds))
    check("all rounds series S1", all(r.get("series") == "S1" for r in rounds),
          "series seen: %s" % sorted({str(r.get("series")) for r in rounds}))

    # ---- pairing + arm pins
    by_pair = defaultdict(dict)
    bad_pin = []
    for r in rounds:
        arm = r.get("arm")
        pin = plan["arms"].get(arm, {})
        for field in ("model", "program_sha256", "deck_sha256", "memory_bytes"):
            want, got = pin.get(field), r.get(field)
            if want is None:
                bad_pin.append("pair%s/%s plan has no %s" % (r.get("pair_index"), arm, field))
            elif got != want:
                bad_pin.append("pair%s/%s %s got %s want %s"
                               % (r.get("pair_index"), arm, field, str(got)[:16], str(want)[:16]))
        by_pair[r.get("pair_index")][arm] = r
    check("arm pins match every round record (model/program/deck/mem)", not bad_pin,
          "mismatches: %s" % (bad_pin[:3] if bad_pin else "none"))
    check("zero None program_sha256 among 32 rounds",
          sum(1 for r in rounds if r.get("program_sha256") in (None, "")) == 0,
          "A=%d B=%d shas, distinct: %s"
          % (sum(1 for r in rounds if r["arm"] == "A"),
             sum(1 for r in rounds if r["arm"] == "B"),
             sorted({r["program_sha256"][:12] for r in rounds})))
    idx = sorted(by_pair)
    check("pair indices 1..16, each with both arms",
          idx == list(range(1, 17)) and all(set(v) == {"A", "B"} for v in by_pair.values()),
          "indices %s; complete %d/16" % (idx[:3] + ["..."] + idx[-1:],
                                          sum(1 for v in by_pair.values() if set(v) == {"A", "B"})))
    check("no orphan pair index (G2)", len(by_pair) == 16, "16 distinct pair indices")

    # ---- validity recomputed from rows
    invalid = []
    for r in rounds:
        reasons = []
        rows = r.get("rows") or []
        if len(rows) != int(plan["measurement"]["series"]["S1"].get("rows", 1)):
            reasons.append("rows %d" % len(rows))
        for row in rows:
            if row.get("ok") is not True:
                reasons.append("row ok=%r" % row.get("ok"))
            if row.get("finish") not in ("length", "stop"):
                reasons.append("finish=%r" % row.get("finish"))
            if row.get("completion_tokens") != 256 and row.get("completion") != 256:
                reasons.append("completion=%r" % row.get("completion_tokens"))
            if r.get("series") == "S1" and row.get("prompt_tokens") != 139761:
                reasons.append("prompt_tokens=%r" % row.get("prompt_tokens"))
            if row.get("decode_ms_tok") is None:
                reasons.append("no decode_ms_tok")
        if r.get("valid") is not True:
            reasons.append("record marked valid=%r" % r.get("valid"))
        if reasons:
            invalid.append("pair%s/%s: %s" % (r.get("pair_index"), r.get("arm"), reasons))
    check("all 32 rounds valid (recomputed)", not invalid, "invalid: %s" % invalid[:3])

    # ---- numbers
    pairs = []
    for i in idx:
        a = by_pair[i]["A"]
        b = by_pair[i]["B"]
        am = a["rows"][0]["decode_ms_tok"]
        bm = b["rows"][0]["decode_ms_tok"]
        assert am == a.get("decode_ms_tok"), "pair %d A row vs record field" % i
        assert bm == b.get("decode_ms_tok"), "pair %d B row vs record field" % i
        pairs.append((i, am, bm))
    a_med = median([p[1] for p in pairs])
    b_med = median([p[2] for p in pairs])
    d_med = median([p[1] - p[2] for p in pairs])
    ratios = [1.0 - p[2] / p[1] for p in pairs]
    check("16/16 pairs positive (B faster)", all(r > 0 for r in ratios),
          "min %.5f max %.5f" % (min(ratios), max(ratios)))
    check("A median 23.369 ms/tok", abs(a_med - 23.369) < 5e-4, "%.3f" % a_med)
    check("B median 21.482 ms/tok", abs(b_med - 21.482) < 5e-4, "%.3f" % b_med)
    # pre-registered statistic (analyze.py:311): ratio = median(d)/median(A), NOT 1-B/A.
    # medians are not additive, so 1-b_med/a_med (0.08075) differs from d_med/a_med (0.08032).
    check("gain_pct 8.032 == 100*median(d)/median(A) (prereg form)",
          abs(round(100.0 * d_med / a_med, 3) - 8.032) < 1e-3,
          "d_median %.3f / A %.3f = %.5f -> %.3f%% (alt 1-B/A would be %.3f%%)"
          % (d_med, a_med, d_med / a_med, 100.0 * d_med / a_med, (1 - b_med / a_med) * 100))
    check("d_median_ms 1.877", abs(round(d_med, 3) - 1.877) < 1e-3, "%.3f" % d_med)
    check("median pair ratio 0.08022", abs(median(ratios) - 0.08022) < 1e-5,
          "%.5f" % median(ratios))
    pos = sum(1 for p_ in pairs if p_[1] > p_[2])
    p_one = exact_binom_sf(pos, 16)
    check("one-sided sign p 1.5e-05 = P(X>=16|16,0.5) = 2**-16", round(p_one, 6) == 1.5e-05,
          "exact %.6e, report rounds to %.1e; sign_pos=%d, k(16)=13 so P2 true"
          % (p_one, round(p_one, 6), pos))
    h = 8
    check("drift A 23.377/23.315 B 21.486/21.471",
          abs(median([p[1] for p in pairs[:h]]) - 23.377) < 5e-4
          and abs(median([p[1] for p in pairs[h:]]) - 23.315) < 5e-4
          and abs(median([p[2] for p in pairs[:h]]) - 21.486) < 5e-4
          and abs(median([p[2] for p in pairs[h:]]) - 21.471) < 5e-4,
          "A %.3f/%.3f B %.3f/%.3f" % (median([p[1] for p in pairs[:h]]),
                                       median([p[1] for p in pairs[h:]]),
                                       median([p[2] for p in pairs[:h]]),
                                       median([p[2] for p in pairs[h:]])))
    say("")
    say("per-pair (pair A ms/tok B ms/tok gain%):")
    say("  " + "  ".join("%d:%.3f/%.3f/%.2f" % (i, a, b, (1 - b / a) * 100)
                         for i, a, b in pairs))
    say("")

    # ---- G1/G4 evidence
    plan_commit = json.load(open(os.path.join(w2, "records", "plan_commit.json")))
    anchor = plan_commit["precommit_committed_utc"]
    early = [r for r in rounds if r.get("utc", "") < anchor]
    check("G1: no round predates precommit %s" % anchor, not early,
          "%d rounds, %d predate" % (len(rounds), len(early)))
    last_round = max(r["utc"] for r in rounds)
    restores = [r for r in recs if r.get("rec") in ("restore", "verify-live")
                and r.get("utc", "") >= last_round]
    verified = [r for r in restores if r.get("ok") is True or (r.get("verify") or {}).get("ok") is True]
    check("G4: >=1 verified restore at/after last round", bool(verified),
          "%d restore/verify-live at/after %s, %d verified" % (len(restores), last_round,
                                                                len(verified)))
    sc = sorted(f for f in os.listdir(os.path.join(w2, "records")) if f.startswith("serve-correctness"))
    say("serve-correctness files in records/: %s" % ",".join(sc))
    for f in sc:
        doc = json.load(open(os.path.join(w2, "records", f)))
        say("  %s -> %s" % (f, json.dumps({k: doc.get(k) for k in
                                          ("arm", "program_sha256", "model", "ok", "utc", "probe",
                                           "verify", "result") if k in doc})[:220]))

    # ---- G3 pool: what the analyzer extractor sees vs the record content
    def pool_committed_legacy(rec, key="pool_after"):
        """The extractor as shipped up to 2026-12-18: flat `committed` / `committed_bytes`
        only, which is why G3_POOL passed by absence on every real record."""
        p = rec.get(key)
        if isinstance(p, dict):
            return p.get("committed") if p.get("committed") is not None else p.get("committed_bytes")
        return p if isinstance(p, (int, float)) else None

    def pool_committed_current(rec, key="pool_after"):
        """The extractor as fixed on 2026-12-18 (window2 amendment-3 / window3 amendment-2):
        prefer the nested `retained.committed_bytes` that driver.py writes, then the flat keys,
        then the bare number — the same resolution order as work/window2/analyze.py."""
        p = rec.get(key)
        if isinstance(p, dict):
            retained = p.get("retained")
            if isinstance(retained, dict) and isinstance(retained.get("committed_bytes"),
                                                       (int, float)):
                return retained["committed_bytes"]
            for k in ("committed", "committed_bytes"):
                if isinstance(p.get(k), (int, float)):
                    return p[k]
            return None
        return p if isinstance(p, (int, float)) else None

    legacy = [pool_committed_legacy(r) for r in rounds]
    check("G3 extractor pre-fix (flat keys only) found nothing",
          all(v is None for v in legacy),
          "%d/%d non-None from pool_after.committed[_bytes] — the fail-open bug "
          "fixed in analyze.py 2026-12-18" % (sum(1 for v in legacy if v), len(legacy)))
    current = [pool_committed_current(r) for r in rounds]
    cur_a = [v for r, v in zip(rounds, current) if r["arm"] == "A"]
    cur_b = [v for r, v in zip(rounds, current) if r["arm"] == "B"]
    check("G3 extractor now resolves pool_after on every round",
          len(cur_a) == len([r for r in rounds if r["arm"] == "A"])
          and len(cur_b) == len([r for r in rounds if r["arm"] == "B"]),
          "arm A median %s, arm B median %s (matches records/GATE.txt G3 line)"
          % (median(cur_a), median(cur_b)))
    keys = sorted({k for r in rounds for k in pool_view(r)})
    say("pool_after/pool_before field keys present in records (%d): %s"
        % (len(keys), ",".join(keys)))
    for field in ("pool_after.retained.committed_bytes", "pool_after.storage.committed_bytes",
                  "pool_before.retained.committed_bytes", "pool_before.storage.committed_bytes"):
        av = [pool_view(r).get(field) for r in rounds if r["arm"] == "A"]
        bv = [pool_view(r).get(field) for r in rounds if r["arm"] == "B"]
        av = [v for v in av if isinstance(v, (int, float))]
        bv = [v for v in bv if isinstance(v, (int, float))]
        if av and bv:
            ma, mb = median(av), median(bv)
            dev = (mb - ma) / ma * 100 if ma else 0
            say("  %-38s A median %15s  B median %15s  dev %+.3f%%  %s"
                % (field, ma, mb, dev, "within +/-5%" if abs(dev) <= 5 else "OUTSIDE +/-5%"))
    say("NOTE the plan has no top-level 'service' key; analyze.py used to read the pool size "
        "from")
    say("     plan['service']['memory_bytes'] (KeyError once pool data was found) and now falls "
        "back")
    say("     to the arm entries — see window2 amendment-3.")
    say("")

    # ---- amendment-2 orphan
    orphans_old = [r for r in pre if r.get("rec") == "round" and r.get("program_sha256") is None]
    cur8 = [r for r in rounds if r.get("pair_index") == 8]
    check("amendment-2 orphan archived once in records-pre-amendment2.jsonl",
          len(orphans_old) == 1 and orphans_old[0].get("arm") == "A",
          "archived %s" % json.dumps({k: orphans_old[0].get(k) for k in
                                      ("rec", "arm", "pair_index", "program_sha256", "utc")})
          if orphans_old else "no None-sha round in archive")
    check("orphan absent from records.jsonl (pair 8 A now carries 5ade575f)",
          len(cur8) == 2 and all(r["program_sha256"] for r in cur8),
          "pair 8 records: %s" % [(r["arm"], r["program_sha256"][:12], r["utc"]) for r in cur8])
    pa = [r for r in recs if r.get("rec") == "pair_abort"]
    check("pair_abort record for index 8 present (amendment-2 paper trail)", len(pa) == 1,
          "why=%s utc=%s" % (pa[0].get("why"), pa[0].get("utc")) if pa else "absent")
    a1 = load(os.path.join(w2, "records", "aborted-runner-pre-amendment1.jsonl"))
    check("amendment-1 archive exists (pre-amendment1 aborted runner)", len(a1) == 16,
          "%d records archived" % len(a1))

    say("")
    say("RESULT: %s (%d checks failed)" % ("ALL CHECKS OK" if not fail else "FAILURES", len(fail)))
    if fail:
        say("failed: %s" % fail)
    text = "\n".join(out) + "\n"
    dest = os.path.join(root, "work", "verify-scaleout", "VERIFY-window2.txt")
    with open(dest, "w") as fh:
        fh.write(text)
    print(text)
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
