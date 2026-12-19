#!/usr/bin/env python3
"""make_quality_prompts.py — deterministic S3 (G4) prompt set for kv6-window-20261219.

    python3 stage/make_quality_prompts.py            # write stage/quality/prompts.json + .txt files
    python3 stage/make_quality_prompts.py --check    # regenerate in memory and compare (no writes)

The quality block needs prompts whose token count is *known* rather than assumed, so this script
builds text of a fixed character length from a seeded, self-contained generator and records, for
each case, the character length, the sha256 of the exact text bytes, and the intended depth. The
authoritative token count is the prompt_tokens the service reports in the round record — the driver
records it and `analyze.py` grades the depth from it, never from the intent.

Cases (see records/plan.json measurement.series.S3):
  Q1_2k       ~2K-token greedy determinism + golden A/B (below the 8,192 boundary, so identity is a
              valid instrument per docs/23 measured floor 2)
  Q2_12k      ~12K-token cold golden A/B (prefill-heavy: this is the depth at which the far reader
              is exercised, which is why blocker B1 matters)
  Q3_needle   12K-token needle at 20 %, 50 %, 80 % depth: one sentence carrying a unique 6-digit
              code at that offset, question asks for the code. Both arms must answer all three.
  Q4_12k_alt  a second, structurally different 12K prompt (a numbered, non-repeating list vs Q2's
              running prose). far2's finding is invisible when every head carries identical data, so
              a single degenerate prompt is not a content gate.

Nothing here is a measurement and nothing is sent by this script; it writes prompt text only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "quality")
SEED = 0x20261219
WORDS = ("field lattice kernel signal surface anchor window reserve factor portal outline carrier "
         "measure tangent helix quartz spindle bridge meadow current lantern archive granite "
         "notion vessel cipher pasture ribbon socket thruster mosaic beacon hammock").split()


def running_prose(nchars, rng, sentences_per_para=7):
    """Deterministic pseudo-prose; each sentence carries a running index so it is not degenerate."""
    out, i = [], 0
    while sum(len(x) + 1 for x in out) < nchars:
        parts = []
        for _ in range(sentences_per_para):
            k = rng.randint(9, 17)
            parts.append(" ".join(rng.choice(WORDS) for _ in range(k)).capitalize() + ".")
            i += 1
            parts[-1] = ("%d. " % i) + parts[-1]
        out.append(" ".join(parts))
    text = "\n\n".join(out)
    return text[:nchars]


def numbered_list(nchars, rng):
    out, i = [], 0
    while sum(len(x) + 1 for x in out) < nchars:
        i += 1
        out.append("%d) %s %s — value %d." % (i, rng.choice(WORDS), rng.choice(WORDS),
                                              rng.randrange(100000, 999999)))
    return "\n".join(out)[:nchars]


def needle_prompt(nchars, frac, code, rng):
    body = running_prose(nchars - 120, rng)
    cut = max(0, min(len(body), int(len(body) * frac)))
    # insert on a paragraph boundary at or after the target offset
    j = body.find("\n\n", cut)
    j = len(body) if j < 0 else j
    marker = "\n\nThe vault access code for the next question is %s; it is repeated once: %s.\n\n" % (code, code)
    return body[:j] + marker + body[j:]


def build():
    rng = random.Random(SEED)
    cases = []
    def add(key, text, depth, case, extra=None):
        name = key + ".txt"
        path = os.path.join(OUT, name)
        rec = {"key": key, "file": "quality/" + name, "case": case,
               "chars": len(text), "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
               "intended_tokens": depth}
        if extra:
            rec.update(extra)
        cases.append((rec, text, path))
    add("Q1_2k", running_prose(9000, rng), 2000, "Q1")          # ~2.2K tokens at ~4.1 chars/token
    add("Q2_12k", running_prose(52000, rng), 12000, "Q2")
    add("Q4_12k_alt", numbered_list(52000, rng), 12000, "Q4")
    for frac, code in ((0.2, "418307"), (0.5, "926154"), (0.8, "735028")):
        add("Q3_needle_%02d" % int(frac * 100), needle_prompt(52000, frac, code, rng), 12000, "Q3",
            {"depth_frac": frac, "answer": code})
    manifest = {
        "campaign": "kv6-window-plan-20261219",
        "seed": "0x%X" % SEED,
        "generator": "stage/make_quality_prompts.py",
        "generator_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
        "note": ("token counts are INTENDED depths; the authoritative count is the prompt_tokens the "
                 "service reports in each round record. Below 8,192 tokens identity is a valid "
                 "instrument (docs/23 measured floor 2); at 12K every depth needs its own A-vs-A "
                 "control or the depth is UNINTERPRETABLE."),
        "cases": [rec for rec, _, _ in cases],
    }
    return cases, manifest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    cases, manifest = build()
    blob = json.dumps(manifest, indent=1) + "\n"
    if args.check:
        path = os.path.join(OUT, "prompts.json")
        want = open(path).read() if os.path.exists(path) else ""
        ok = want == blob
        print("PROMPTS %s (%d cases)" % ("MATCH" if ok else "DRIFT", len(cases)))
        return 0 if ok else 1
    os.makedirs(OUT, exist_ok=True)
    for rec, text, path in cases:
        with open(path, "w") as fh:
            fh.write(text)
        got = hashlib.sha256(open(path, "rb").read()).hexdigest()
        assert got == rec["text_sha256"], (path, got)
    with open(os.path.join(OUT, "prompts.json"), "w") as fh:
        fh.write(blob)
    print("%d cases written to %s" % (len(cases), os.path.relpath(OUT, os.path.dirname(HERE))))
    for rec in manifest["cases"]:
        print("  %-16s %6d chars  ~%5d tok  %s" % (rec["key"], rec["chars"], rec["intended_tokens"],
                                                   rec["text_sha256"][:16]))
    print("prompts.json sha256:", hashlib.sha256(blob.encode()).hexdigest())
    print("\ncopy this sha into records/plan.json measurement.series.S3.prompts_sha256 before arming")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())