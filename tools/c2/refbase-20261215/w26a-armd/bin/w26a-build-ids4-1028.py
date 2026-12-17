#!/usr/bin/env python3
"""w23b-build-ids.py — build the EXP-2 sequence id files (venus side, no card).

Spec: W22-B REPORT §4.2 (tools/c2/refbase-20261215/w22b-logit-export/REPORT.md).

  * source: w22a-exact-bisect base corpus prompts_base.json (9beebe04...), 4 salted
    texts of 33,375 tokens each (w22a cut-method.json base_local_counts). NOTE: the
    W22-B report cites the source at w22a-exact-bisect/work/prompts_base.json, which
    does not exist on venus; the file with the pinned sha lives at
    w10a-deploy/evidence/casper-work/prompts_base.json — same 9beebe04 content.
  * tokenizer: package tokenizer.json a45fdc4e... (== w13a-p1-sequence/tokenizer.json,
    byte-identical per W22-A PLAN; also /home/user/projects/inkling/work/kl/).
  * tokenizer lib: W22-B names tmp/w15a/tok-venv/bin/python3 (tokenizers 0.21.0).
    W22-A recorded 33,375 with tokenizers 0.23.3 (its work/venv). This script runs
    the tokenization with whatever interpreter executes it and GATES the result on
    G-id-1/G-id-2; run it with tok-venv first. If 0.21.0 fails a gate, the number
    that killed it goes in the report verbatim before any fallback is tried.
  * gates (fail closed, named):
      G-id-1  len(ids[i]) == 33375 for all four i
      G-id-2  len(encode(prompts1.json[0] @ pin-1025)) == 1010
              (the value the SERVICE reported: w22a records/casper-records/
               cutverify-1025.json, expected_local 1010, all 4 prompts)
  * outputs (into --outdir), all {"ids": ...} JSON:
      w22b-base-ids.json   {"ids": [4 full arrays]}   (intermediate, provenance)
      ids1-512.json        {"ids": base[0][:512]}     (single text: text 0, the
      ids1-1024.json       same convention as W22-A's prompts1.json = cuts[0],
      ids1-1025.json       w22a-cut.py:73 — arms A/C single-session)
      ids1-1026.json
      ids4-1024.json       {"ids": [base[i][:1024] for i in 0..3]}  (4 arrays,
      ids4-1025.json       one per session — arm B reproduces W22-A's x4 salted-
                           text geometry; verdict rule 2's "argmax against W22-A's
                           4 families" requires the four sessions to differ)
  * receipt: --receipt-out JSON with every input/output sha, token counts, the
    tokenizer library version, and the gate verdicts.

Sequence arms cut ids[:D] (no chat template, no -15): the sequence depth IS the id
count, and the 1,024/1,025 pair is preserved exactly (W22-B §4.2 bullet 4).
"""
import argparse
import hashlib
import json
import sys

BASE_SHA = "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c"
TOK_SHA = "a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1"
BASE_COUNT = 33375
P1025_COUNT = 1010


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="prompts_base.json (9beebe04)")
    ap.add_argument("--tokenizer", required=True, help="package tokenizer.json (a45fdc4e)")
    ap.add_argument("--p1025", required=True, help="w22a scan/pin-1025/prompts1.json (G-id-2)")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--receipt-out", required=True)
    a = ap.parse_args()

    import tokenizers as tz
    from tokenizers import Tokenizer

    # input pins — fail here, before any tokenization
    for path, want, what in [(a.base, BASE_SHA, "prompts_base.json"),
                             (a.tokenizer, TOK_SHA, "tokenizer.json")]:
        got = sha_file(path)
        if got != want:
            sys.exit("REFUSED: %s sha %s != pinned %s" % (what, got, want))

    tok = Tokenizer.from_file(a.tokenizer)
    base = json.load(open(a.base))
    if not isinstance(base, list) or len(base) != 4:
        sys.exit("REFUSED: prompts_base.json must be a list of 4 texts")
    full_ids = [tok.encode(p).ids for p in base]

    # G-id-1
    counts = [len(i) for i in full_ids]
    if counts != [BASE_COUNT] * 4:
        sys.exit("REFUSED: G-id-1 FAIL: token counts %r != [%d x4] (tokenizers %s)"
                 % (counts, BASE_COUNT, tz.__version__))

    # G-id-2
    p1025 = json.load(open(a.p1025))
    if not isinstance(p1025, list) or len(p1025) != 1:
        sys.exit("REFUSED: pin-1025/prompts1.json must be a 1-element list")
    n1025 = len(tok.encode(p1025[0]).ids)
    if n1025 != P1025_COUNT:
        sys.exit("REFUSED: G-id-2 FAIL: local tokenize(pin-1025/prompts1.json) = %d != %d "
                 "(service-reported; tokenizers %s)" % (n1025, P1025_COUNT, tz.__version__))

    import os
    os.makedirs(a.outdir, exist_ok=True)

    def write_ids(name, payload):
        p = os.path.join(a.outdir, name)
        with open(p, "w") as fh:
            json.dump(payload, fh)
        return p, sha_file(p)

    written = {}
    p, s = write_ids("w22b-base-ids.json", {"ids": full_ids})
    written["w22b-base-ids.json"] = {"sha256": s, "n_ids": counts, "fmt": "4 full arrays"}
    for D in (512, 1024, 1025, 1026):
        p, s = write_ids("ids1-%d.json" % D, {"ids": full_ids[0][:D]})
        written["ids1-%d.json" % D] = {"sha256": s, "n_ids": D, "fmt": "flat, text 0"}
    for D in (1024, 1025, 1028):
        p, s = write_ids("ids4-%d.json" % D,
                         {"ids": [full_ids[i][:D] for i in range(4)]})
        written["ids4-%d.json" % D] = {"sha256": s, "n_ids": [D] * 4,
                                       "fmt": "per_session (4 arrays)"}

    # slice-integrity re-read (fail closed if a file on disk disagrees with the plan)
    for name in written:
        d = json.load(open(os.path.join(a.outdir, name)))["ids"]
        if isinstance(d[0], list):
            lens = sorted({len(x) for x in d})
            if len(lens) != 1 or lens[0] != written[name]["n_ids"][0]:
                sys.exit("REFUSED: %s re-read length %r off plan" % (name, lens))
        else:
            if len(d) != written[name]["n_ids"]:
                sys.exit("REFUSED: %s re-read length %d off plan" % (name, len(d)))

    receipt = {"base_sha256": sha_file(a.base), "tokenizer_sha256": sha_file(a.tokenizer),
               "tokenizers_version": tz.__version__,
               "python": sys.version.split()[0],
               "gates": {"G-id-1": "PASS (counts %r)" % counts,
                         "G-id-2": "PASS (pin-1025 local count %d == service %d)"
                                   % (n1025, P1025_COUNT)},
               "outputs": written}
    with open(a.receipt_out, "w") as fh:
        json.dump(receipt, fh, indent=1)
    print("BUILD OK: %d gates PASS, %d files written, tokenizers %s"
          % (2, len(written), tz.__version__))
    for k, v in written.items():
        print("  %s  %s" % (v["sha256"], k))


if __name__ == "__main__":
    main()