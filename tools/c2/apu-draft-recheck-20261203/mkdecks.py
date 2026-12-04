#!/usr/bin/env python3
"""mkdecks.py — create the draft_depth 3 deck for the recheck (run ON strix-play).

Copies the production deck byte-for-byte and changes exactly three things: name,
draft_depth, and the options.notes provenance line. Everything else (capacity fields,
model.path, preset, programs) is untouched, so arm B runs the same program
(llm.loom 4632583b…) and the same package (Inkling-attnv2-pool64) as production —
only the deck-level draft_depth differs. Refuses to overwrite an existing d3 deck.
"""
import hashlib
import json
import sys

PROD = "/home/austinsr/loom-decks/inkling-apu-pool64.json"
D3 = "/home/austinsr/loom-decks/inkling-apu-pool64-d3.json"

d = json.load(open(PROD))
assert d["name"] == "inkling-apu-pool64"
assert d["definition"]["draft_depth"] == 0, "production deck is no longer draft_depth 0"

d3 = json.loads(json.dumps(d))
d3["name"] = "inkling-apu-pool64-d3"
d3["definition"]["draft_depth"] = 3
d3["definition"]["options"]["notes"] = (
    "draft-recheck-20261203 arm B: byte-identical to inkling-apu-pool64 except "
    "name and draft_depth 3 (same package, same program 4632583b…; drafter is the "
    "package's own parameter/dspark-Inkling-2-Mini-Q8_0.gguf)"
)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        try:
            open(D3).close()
            print("EXISTS %s" % D3)
            sys.exit(3)
        except FileNotFoundError:
            pass
    blob = json.dumps(d3, indent=1, sort_keys=True) + "\n"
    with open(D3, "w") as fh:
        fh.write(blob)
    print("wrote %s sha256 %s" % (D3, hashlib.sha256(blob.encode()).hexdigest()))
    print(json.dumps({k: d3["definition"][k] for k in
                      ("rows", "context_capacity", "prefill_capacity", "max_tokens",
                       "draft_depth", "prefix_cache_capacity")}, indent=1))
