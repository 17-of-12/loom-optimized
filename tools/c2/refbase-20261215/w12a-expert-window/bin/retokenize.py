#!/usr/bin/env python3
"""W12-A: build the teacher sequence file from the pre-generation run.

Teacher sequence (W11-B PLAN §3 Step 0): the window's sessions are the
production completions' TEXTS re-encoded with the package tokenizer. Completion
text = reason + content (generation order: this model streams
reasoning_content before content; w6a text files keep the two parts separate).

Inputs (all pinned by the driver before this runs):
  --prompts    prompts.json (the 33k prompt strings, sha pinned)
  --text-dir   pregen run text dir (<label>.sess<k>.content/.reason.txt)
  --tokenizer  /opt/loom/Inkling-2-Mini-fp8kv/tokenizer.json (sha pinned)
  --label      pregen label
  --out        teacher.json

Output per session: prompt_ids, completion_ids, counts, max_id, vocab check
(all ids < 200058 — the tap package's @prepare_request rejects the rest),
text shas. CAVEAT carried from PLAN §3: re-encoded completion text may differ
from the decoded token sequence at BPE boundaries; E is measured on the
text-as-re-encoded.
"""
import argparse
import hashlib
import json
import sys

from tokenizers import Tokenizer

VOCAB = 200058


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompts", required=True)
    ap.add_argument("--text-dir", required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    tk = Tokenizer.from_file(a.tokenizer)
    prompts = json.load(open(a.prompts))
    if not isinstance(prompts, list) or len(prompts) != 4:
        raise SystemExit("FAIL: prompts.json must be a list of 4 strings")

    sessions = []
    for k, ptext in enumerate(prompts):
        cpath = "%s/%s.sess%d.content.txt" % (a.text_dir, a.label, k)
        rpath = "%s/%s.sess%d.reason.txt" % (a.text_dir, a.label, k)
        content = open(cpath, encoding="utf-8").read()
        reason = open(rpath, encoding="utf-8").read()
        comp_text = reason + content  # generation order
        pids = tk.encode(ptext).ids
        cids = tk.encode(comp_text).ids
        for name, ids in (("prompt", pids), ("completion", cids)):
            if not ids:
                raise SystemExit("FAIL: sess%d %s encodes to 0 tokens" % (k, name))
            bad = [x for x in ids if x >= VOCAB]
            if bad:
                raise SystemExit("FAIL: sess%d %s has %d ids >= %d (first %r)"
                                 % (k, name, len(bad), VOCAB, bad[:5]))
        sessions.append({
            "idx": k,
            "prompt_text_sha256": sha_bytes(ptext.encode("utf-8")),
            "prompt_ids": pids,
            "prompt_n": len(pids),
            "content_sha256": sha_bytes(content.encode("utf-8")),
            "reason_sha256": sha_bytes(reason.encode("utf-8")),
            "completion_text_sha256": sha_bytes(comp_text.encode("utf-8")),
            "completion_ids": cids,
            "completion_n": len(cids),
            "max_id": max(max(pids), max(cids)),
        })
        print("sess%d: prompt %d tok, completion %d tok (content %d B, reason %d B), max_id %d"
              % (k, len(pids), len(cids), len(content.encode()), len(reason.encode()),
                 sessions[-1]["max_id"]), flush=True)

    doc = {
        "record": "w12a-teacher-sequence",
        "tokenizer": a.tokenizer,
        "tokenizer_sha256": sha_bytes(open(a.tokenizer, "rb").read()),
        "prompts_sha256": sha_bytes(open(a.prompts, "rb").read()),
        "label": a.label,
        "vocab_bound": VOCAB,
        "completion_text_order": "reason + content (generation order)",
        "caveat": "re-encoded text may differ from the decoded token sequence at BPE boundaries (PLAN §3 Step 0)",
        "sessions": sessions,
    }
    json.dump(doc, open(a.out, "w"))
    print("teacher file:", a.out)
    print("teacher sha256:", sha_bytes(open(a.out, "rb").read()))


if __name__ == "__main__":
    main()
