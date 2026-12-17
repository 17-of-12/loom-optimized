#!/usr/bin/env python3
"""w23a-cut.py — exact-depth prompt cut generator for W23-A (venus-side, no card).

Method identical to w22a-cut.py (w22a-exact-bisect work dir): for target usage depth D,
cut each salted base prompt to ids[:D-15] (constant +15 chat-template overhead), decode,
assert re-encode round-trip == ids exactly (fail closed). Emits per depth:
  prompts.json  (4 prompts)   — cross-check only for W23-A (no 4-session arms)
  prompts1.json (prompt[0])   — nsess=1 arms (B1)
  prompts2.json (prompts[0:2]) — nsess=2 arms (A1/A2 on the rows=2 deck, B2)

Extra fail-closed check: at depth 1025 the regenerated prompts4/prompts1 shas MUST equal
the W22-A pinned shas (f76e7bf6... / 1054c9b6...) — method-identity with the prior window.
"""
import argparse, hashlib, json, os, sys
from tokenizers import Tokenizer

W22A_1025_PROMPTS4 = "f76e7bf6b2000ca4b874a0f364d361d5f077d9edfab4fb94990a34cecb7b9332"
W22A_1025_PROMPTS1 = "1054c9b6c8e39cbb8d56c20bd49970d0865865b275887aa0c2bf50abbfba512b"

def sha(b): return hashlib.sha256(b).hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--prompts", required=True, help="prompts_base.json (9beebe04)")
    ap.add_argument("--depths", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--shas-out", required=True)
    ap.add_argument("--method-out", required=True)
    ap.add_argument("--overhead", type=int, default=15)
    a = ap.parse_args()

    tok = Tokenizer.from_file(a.tokenizer)
    base = json.load(open(a.prompts))
    assert len(base) == 4, "expected 4 base prompts"
    assert sha(open(a.prompts, "rb").read()) == \
        "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c", "base prompt sha drift"
    full_ids = [tok.encode(p).ids for p in base]
    counts = sorted(set(len(i) for i in full_ids))
    assert counts == [33375], "base prompt token count drift: %r" % counts

    method = {"overhead": a.overhead,
              "base_sha": sha(open(a.prompts, 'rb').read()),
              "base_local_counts": [len(i) for i in full_ids], "cuts": {}}
    sha_lines = []
    for D in [int(x) for x in a.depths.split()]:
        k = D - a.overhead
        assert k > 0
        cuts = []
        for i, full in enumerate(full_ids):
            cut = full[:k]
            text = tok.decode(cut)
            re = tok.encode(text).ids
            if re != cut:
                sys.exit("CUT_ROUNDTRIP_FAILED depth=%d prompt=%d: re-encode len %d != %d (ids identical: %s)"
                         % (D, i, len(re), k, re == cut))
            cuts.append(text)
        assert len(set(cuts)) == 4, "cuts not distinct at depth %d" % D
        assert len(set(cuts[:2])) == 2
        d = os.path.join(a.outdir, "pin-%d" % D)
        os.makedirs(d, exist_ok=True)
        p4 = os.path.join(d, "prompts.json")
        p1 = os.path.join(d, "prompts1.json")
        p2 = os.path.join(d, "prompts2.json")
        with open(p4, "w") as fh: json.dump(cuts, fh)
        with open(p1, "w") as fh: json.dump([cuts[0]], fh)
        with open(p2, "w") as fh: json.dump(cuts[:2], fh)
        s4, s1, s2 = (sha(open(p, 'rb').read()) for p in (p4, p1, p2))
        if D == 1025:
            if s4 != W22A_1025_PROMPTS4 or s1 != W22A_1025_PROMPTS1:
                sys.exit("W22A_METHOD_MISMATCH at 1025: prompts4=%s (want %s) prompts1=%s (want %s)"
                         % (s4, W22A_1025_PROMPTS4, s1, W22A_1025_PROMPTS1))
        for p, s in ((p4, s4), (p1, s1), (p2, s2)):
            sha_lines.append("%s  %s" % (s, p))
        method["cuts"][str(D)] = {"target_usage": D, "local_k": k,
                                  "prompts4_sha": s4, "prompts1_sha": s1, "prompts2_sha": s2,
                                  "local_counts": [len(tok.encode(t).ids) for t in cuts]}
        print("D=%5d k=%5d  prompts4=%s prompts1=%s prompts2=%s" % (D, k, s4[:16], s1[:16], s2[:16]))
    with open(a.shas_out, "w") as fh:
        fh.write("\n".join(sha_lines) + "\n")
    with open(a.method_out, "w") as fh:
        json.dump(method, fh, indent=1)
        fh.write("\n")
    print("cut generation ok ->", a.outdir)

if __name__ == "__main__":
    sys.exit(main())