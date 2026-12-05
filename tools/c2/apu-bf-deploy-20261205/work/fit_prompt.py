#!/usr/bin/env python3
"""fit_prompt.py — fit the single-row 126k TTFT prompt on the live service (strix-play).

Tokenize-only: this script sends NO completions. It is run before the first graded
request (and before the plan commit) so the fitted prompt text + sha + token count
can be pinned in plan.json as a pre-registered fixture.

Protocol (inherited from tools/c2/apu-far-port-20261205/PLAN.md and the
tools/c2/apu-reference-diff-20261203 fit):
  * prompt generator: /home/austinsr/apuprof/driver.py :: prompt_for (deterministic
    LOG-line text for a given (chars, seed));
  * target 126,000 tokens, seed 131 (arbitrary, pinned), context 196,608,
    max_tokens 4 (the graded request's budget);
  * the 68k extension-prefix prompt for the deploy-time prefix-cache check is the
    LARGEST line-boundary prefix of the 126k text with token count in
    [67,900, 68,100] (same seed/generator -> a true token prefix).

Writes prompt-126k.json:
  { "target": 126000, "seed": 131,
    "prompt": {"chars": .., "tokens": .., "sha256": .., "text": ..},
    "prefix68": {"chars": .., "tokens": .., "sha256": .., "text": ..,
                 "is_line_prefix_of_prompt": true},
    "l2_answerable": { "2k": {"sha256": .., "tokens": ..},
                       "32k": {"sha256": .., "tokens": ..} } }
The l2 block re-pins the answerable key of l2prompts.json (sha256 of the text) so
the content-check fixtures are checked against one file.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import urllib.request

URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
DRIVER = "/home/austinsr/apuprof/driver.py"
TARGET = 126000
SEED = 131
CONTEXT = 196608
MAXTOK = 4
FLOOR = 125500            # accept band lower edge (pinned in plan.json)
PREFIX_LO, PREFIX_HI = 67900, 68100
CPTS_PRIOR = 2.7549       # chars/token prior from apu-reference-diff-20261203


def sha256_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def tokenize(text: str, timeout=600) -> int:
    body = json.dumps({"model": MODEL, "content": text}).encode()
    req = urllib.request.Request(URL + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def fit(prompt_for, seed, target, max_tokens, context, floor):
    cap = context - max_tokens
    cpts = CPTS_PRIOR
    chars = int(round(target * cpts))
    best, last = None, None
    for _ in range(12):
        text = prompt_for(chars, seed)
        toks = tokenize(text)
        if toks <= min(target, cap):
            if best is None or toks > best[1]:
                best = (text, toks, chars, sha256_text(text))
            if target - toks <= max(4, int(target * 0.0005)):
                break
            chars = min(int(cap * cpts), chars + max(1, int((target - toks) * cpts)))
        else:
            cpts = chars / float(toks)
            chars = max(1, chars - max(1, int((toks - min(target, cap)) * cpts)))
        if chars == last:
            break
        last = chars
    if best is None or best[1] < floor:
        raise SystemExit("cannot fit %d tokens for seed %d (floor %d)" % (target, seed, floor))
    return best


def line_prefix_in_band(text: str, lo: int, hi: int):
    """Largest line-boundary prefix of `text` whose token count is in [lo, hi]."""
    lines = text.split("\n")
    # binary search on the number of lines
    lo_l, hi_l, best = 0, len(lines), None
    while lo_l <= hi_l:
        mid = (lo_l + hi_l) // 2
        cand = "\n".join(lines[:mid])
        if cand:
            toks = tokenize(cand)
            if lo <= toks <= hi:
                if best is None or mid > best[0]:
                    best = (mid, toks, cand)
                lo_l = mid + 1
            elif toks > hi:
                hi_l = mid - 1
            else:
                lo_l = mid + 1
    return best


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else "prompt-126k.json"
    spec = importlib.util.spec_from_file_location("harness_driver", DRIVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prompt_for = mod.prompt_for

    text, toks, chars, sha = fit(prompt_for, SEED, TARGET, MAXTOK, CONTEXT, FLOOR)
    print("fitted: %d tokens, %d chars, sha256 %s" % (toks, chars, sha))

    pl = line_prefix_in_band(text, PREFIX_LO, PREFIX_HI)
    if pl is None:
        raise SystemExit("no line-boundary 68k prefix in [%d, %d]" % (PREFIX_LO, PREFIX_HI))
    p_lines, p_toks, p_text = pl
    is_prefix = text.startswith(p_text)
    if not is_prefix:
        raise SystemExit("internal error: prefix is not a text prefix")

    # re-pin the answerable keys of l2prompts.json (content-check fixtures)
    l2 = {}
    import os
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "l2prompts.json")) as fh:
        doc = json.load(fh)
    for depth in ("2k", "32k"):
        for r in doc["depths"][depth]:
            if r["key"] == "a":
                l2[depth] = {"sha256": sha256_text(r["text"]), "tokens": r["tokens"],
                             "file_sha256_note": "l2prompts.json pinned separately in plan.json"}
                break

    out = {"target": TARGET, "seed": SEED, "model": MODEL, "url": URL,
           "prompt": {"chars": chars, "tokens": toks, "sha256": sha, "text": text},
           "prefix68": {"chars": len(p_text), "tokens": p_toks, "sha256": sha256_text(p_text),
                        "text": p_text, "lines": p_lines,
                        "is_line_prefix_of_prompt": is_prefix},
           "l2_answerable": l2}
    with open(out_path, "w") as fh:
        json.dump(out, fh, indent=1)
    print("prefix68: %d tokens, %d lines, sha256 %s" % (p_toks, p_lines, out["prefix68"]["sha256"]))
    for depth in ("2k", "32k"):
        e = l2[depth]
        print("l2 %s answerable: %d tokens sha256 %s" % (depth, e["tokens"], e["sha256"]))
    print("wrote %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
