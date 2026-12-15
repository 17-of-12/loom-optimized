#!/usr/bin/env python3
"""Build `code.json` — the W10-B `code` prompt-group corpus — deterministically.

Why a *slice* and not authored text: the repo already owns one hashed code corpus, and the
only corpus whose token count is registered (`tools/c2/kl-capture-corpus/kl-entropy.txt`,
sha256 030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3) is a Python module
(`pygments.lexers.pascal`) despite the W9-C amendment calling that file prose. Re-slicing the
corpus we already hash gives the `code` group a provenance nobody has to trust, and leaves the
prose stratum to `prose.json`. The W9-C amendment's §8 A-3 open item ("an unhashed dataset
slice cannot be registered") is closed for `code` by this file and by nothing else.

Construction rule (the whole rule, so the sha is reproducible):
  1. read the pinned corpus, refuse if its sha256 is not the pinned one;
  2. decode as UTF-8 with the same error policy `l2battery.corpus_text` uses;
  3. take four consecutive chunks of exactly `CHUNK` characters at offsets 0, C, 2C, 3C;
  4. write them under `texts` as `pyg-0 … pyg-3` plus the provenance fields.
No RNG, no template expansion, no reformatting: the file's sha is the corpus identity.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

CHUNK = 768                     # 4 chunks → 3,072 chars → 997 estimated tokens (3.0827 c/tok)
PINNED_SHA256 = "030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3"
HERE = os.path.dirname(os.path.abspath(__file__))    # …/refbase-20261215/w10b-l2-fixes/corpora
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))    # loom-optimized root
SOURCE = os.path.join(REPO, "tools", "c2", "kl-capture-corpus", "kl-entropy.txt")
OUT = os.path.join(HERE, "code.json")


def main() -> int:
    raw = open(SOURCE, "rb").read()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != PINNED_SHA256:
        print(f"REFUSED: {SOURCE} hashes {sha}, the pin says {PINNED_SHA256}", file=sys.stderr)
        return 1
    text = raw.decode("utf-8", errors="replace")
    texts = {f"pyg-{i}": text[i * CHUNK:(i + 1) * CHUNK] for i in range(4)}
    if sum(len(v) for v in texts.values()) != 4 * CHUNK:
        print(f"REFUSED: the source is shorter than {4 * CHUNK} characters", file=sys.stderr)
        return 1
    doc = {
        "group": "code",
        "kind": "source_code",
        "generator": "w10b-l2-fixes/corpora/build_code_corpus.py v1 (lane W10-B, 2026-12-15)",
        "construction": (f"deterministic slice of the pinned corpus: four consecutive "
                         f"{CHUNK}-character chunks at offsets 0/{CHUNK}/{2 * CHUNK}/{3 * CHUNK} "
                         f"of the decoded text; no RNG, so the file's sha256 is the corpus "
                         f"identity"),
        "provenance": (f"sliced from tools/c2/kl-capture-corpus/kl-entropy.txt "
                       f"(sha256 {PINNED_SHA256}), which the W8-C harness pins as "
                       f"PINNED['corpus.kl-entropy.txt']; that file is `pygments.lexers.pascal`, "
                       f"i.e. Python source — the W9-C amendment §4 describes it as prose and "
                       f"registers it under plain_qa, which is why the code group is sliced from "
                       f"it rather than sharing its registration"),
        "source_file": "tools/c2/kl-capture-corpus/kl-entropy.txt",
        "source_sha256": PINNED_SHA256,
        "chunk_chars": CHUNK,
        "texts": texts,
    }
    with open(OUT, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(f"wrote {OUT} ({sum(len(v) for v in texts.values())} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
