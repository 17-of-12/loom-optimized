#!/usr/bin/env python3
"""mkdeck.py — render arm B's deck from arm A's exact bytes (the window's single controlled field).

    mkdeck.py render <arm-a-deck.json> <name> <draft_depth> <out.json>   # render + print the sha
    mkdeck.py verify <deck.json> <expected-sha>                          # sha gate, used by stage.sh
    mkdeck.py selftest                                                   # off-box, no ssh

Why a script and not a hand-edited file: the window's whole claim is that ONE executed field
differs between the arms, so the arm-B deck is *derived* from the arm-A deck's bytes rather than
retyped. `json.dumps(obj, indent=1)` reproduces the live deck byte-for-byte (asserted in the
selftest against the pinned arm-A text), which makes `deck-vs-arm-a.diff` a proof instead of a
description — a hand edit cannot promise that the other 24 bytes of `model.path` survived.

Precedent for rendering a depth variant of an existing deck instead of editing it in place:
`tools/c2/apu-draft-recheck-20261203/mkdecks.py` (its d3 deck is byte-identical to the d0 deck
except name and draft_depth) and `tools/c2/apu-ref-d0-decode-20261207/deck-inkling-2-mini-swift-
loom-d0.json` (its d0 render of the reference deck, `deck-vs-reference.diff` committed alongside).

Why the pre-existing `/home/austinsr/loom-decks/inkling-apu-pool64-d3.json` (sha `eb7ac164…`,
from apu-draft-recheck-20261203) is NOT reusable here: it carries `prefix_cache_capacity: 8` while
the live arm-A deck (`890fbb84…`) carries 16 (raised on 2026-12-05 by apu-bfcache-20261205). Using
it would change two executed fields at once — exactly the confound this window exists to remove —
and overwriting it would break that window's artifact. So this window renders and stages its own.
"""
import hashlib
import json
import sys

# The arm-A (live, production) deck text, as pinned by PROTOCOL.md §2. Kept here so the selftest can
# assert the render rule against the real bytes rather than against a fixture the test invented.
ARM_A_PIN_SHA = "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d"
ARM_A_SAMPLE = """{
 "name": "inkling-apu-pool64",
 "model": {
  "path": "/home/austinsr/models/Inkling-attnv2-pool64/model.json",
  "preset": "chat",
  "programs": "source"
 },
 "definition": {
  "kind": "text",
  "max_sessions": 4,
  "rows": 4,
  "context_capacity": 196608,
  "prefill_capacity": 4096,
  "max_tokens": 16384,
  "draft_depth": 0,
  "continuation_epochs": 1,
  "prefix_cache_capacity": 16,
  "admission_overtakes": 0,
  "options": {
   "notes": "strix-play deck for the pool64 experiment (tools/c2/apu-pool64-20261203). Identical capacity fields to inkling-apu-agent-v2 (rows 4, context 196,608, prefill 4096, max_tokens 16384, draft_depth 0, prefix_cache 8, FIFO) - only model.path changes, to the patched program package Inkling-attnv2-pool64 (llm.loom 4632583b80b36cfe..., five pool_arg index.assume ranges raised from 2,097,152 to 4,194,304; every other program file byte-identical to Inkling-attnv2). Served at --memory_bytes=32gib the pool is unchanged (2,097,152 positions); at 48gib the pool becomes 3,145,728 positions, which the unpatched program refuses to compile (TARGET/059). 2026-12-05 (tools/c2/apu-bfcache-20261205): prefix_cache_capacity raised 8 -> 16 for the BF program 854354a3 (repeat-round rule PASS at cap 16); all other fields unchanged."
  }
 }
}
"""

PROVENANCE = (" %s (tools/c2/%s): rendered from this exact file for arm B; the only changes are "
              "name -> %s and definition.draft_depth %s -> %s. The text above is the arm-A deck's "
              "own notes, unchanged.")


def render(src_text, name, draft_depth, window, today):
    """Return arm B's deck text: the arm-A object with `name`, `draft_depth` and the notes
    provenance changed, everything else — and every other byte — identical."""
    obj = json.loads(src_text)
    obj["name"] = name
    old_depth = obj["definition"]["draft_depth"]
    obj["definition"]["draft_depth"] = draft_depth
    obj["definition"]["options"]["notes"] = (
        obj["definition"]["options"].get("notes", "") + PROVENANCE % (today, window, name,
                                                                      old_depth, draft_depth))
    return json.dumps(obj, indent=1) + "\n", old_depth


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def selftest():
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-58s %s" % (name, detail)) if cond else ("FAIL %-58s %s" % (name, detail)))
        ok = ok and bool(cond)

    # 1. the pinned arm-A text hashes to the registered sha (a stale sample fails the window loudly)
    check("arm-A sample hashes to the registered deck sha", sha256(ARM_A_SAMPLE) == ARM_A_PIN_SHA,
          sha256(ARM_A_SAMPLE)[:16])
    # 2. the dump format is the live deck's format, so a render diff shows only real changes
    check("json.dumps(indent=1) round-trips the arm-A bytes unchanged",
          json.dumps(json.loads(ARM_A_SAMPLE), indent=1) + "\n" == ARM_A_SAMPLE, "")
    doc, old = render(ARM_A_SAMPLE, "inkling-apu-pool64-d3-rebased", 3,
                      "apu-deployed-d3-decode-20261207", "2026-12-07")
    o = json.loads(doc)
    a = json.loads(ARM_A_SAMPLE)
    # 3. every executed field but draft_depth survives
    executed = ["max_sessions", "rows", "context_capacity", "prefill_capacity", "max_tokens",
                "continuation_epochs", "prefix_cache_capacity", "admission_overtakes", "kind"]
    check("all non-draft_depth definition fields are unchanged",
          all(o["definition"][k] == a["definition"][k] for k in executed),
          " ".join("%s=%s" % (k, o["definition"][k]) for k in executed))
    check("model block unchanged", o["model"] == a["model"], o["model"]["path"])
    check("draft_depth is the changed field", o["definition"]["draft_depth"] == 3 and old == 0,
          "%s -> %s" % (old, o["definition"]["draft_depth"]))
    check("name carries the depth suffix (the deck name IS the served model id)",
          o["name"] == "inkling-apu-pool64-d3-rebased", o["name"])
    diff_lines = [(x, y) for x, y in zip(ARM_A_SAMPLE.splitlines(), doc.splitlines()) if x != y]
    check("the diff vs arm A is exactly 3 lines (name / draft_depth / notes)",
          len(diff_lines) == 3
          and diff_lines[0][0] == ' "name": "inkling-apu-pool64",'
          and diff_lines[1][0] == '  "draft_depth": 0,'
          and ' "notes"' in diff_lines[2][0],
          "changed lines: %s" % [l[:24] for l, _ in diff_lines])
    # 4. prepare.loom's own range: 0..7 (prepare.loom:95 `@require draft_depth <= 7`), so 3 is legal
    check("draft_depth 3 is inside the program's declared 0..7 range", 0 <= 3 <= 7, "")
    # 5. rendering twice is deterministic (the sha in analyze.py must be reproducible)
    doc2, _ = render(ARM_A_SAMPLE, "inkling-apu-pool64-d3-rebased", 3,
                     "apu-deployed-d3-decode-20261207", "2026-12-07")
    check("render is deterministic", sha256(doc) == sha256(doc2), sha256(doc)[:16])
    print("\nselftest: %s" % ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


def main(argv):
    if len(argv) > 1 and argv[1] == "selftest":
        return selftest()
    if len(argv) > 1 and argv[1] == "render":
        src, name, depth, out = argv[2:6]
        text, old = render(open(src).read(), name, int(depth), "apu-deployed-d3-decode-20261207",
                           "2026-12-07")
        open(out, "w").write(text)
        print("rendered %s (draft_depth %s -> %s) sha256 %s" % (out, old, depth, sha256(text)))
        return 0
    if len(argv) > 1 and argv[1] == "verify":
        path, want = argv[2:4]
        got = sha256(open(path).read())
        if got != want:
            print("VERIFY FAIL %s sha256 %s != expected %s" % (path, got, want))
            return 1
        print("VERIFY OK %s sha256 %s" % (path, got))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
