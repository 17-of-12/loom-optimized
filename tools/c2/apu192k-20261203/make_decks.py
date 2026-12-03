#!/usr/bin/env python3
"""make_decks.py <out-dir> — generate the three 196,608 A/B decks for apu192k-20261203.

The window spec fixes one definition for all three arms; the decks must differ ONLY in `name`
and `model.path`. Generating them from one template is how that is guaranteed (the same trick
tools/c2/mkdecks.py uses for the DSpark arms). Schema follows the production deck
/home/austinsr/loom-decks/inkling-apu-agent.json (rows/max_sessions/context_capacity/
prefill_capacity/max_tokens/draft_depth/continuation_epochs/prefix_cache_capacity/
admission_overtakes/options) — no keys are added outside definition.options.

Pre-registered deck (identical in all three):
  rows 4, max_sessions 4, context_capacity 196608, prefill_capacity 4096, max_tokens 512,
  draft_depth 0, continuation_epochs 1, prefix_cache_capacity 8, admission_overtakes 0

prefill_capacity 4096 is the gfx1151 ceiling (8192/16384 are compile-rejected —
docs/PREFIX-CACHE-1151-MEASURE.md); draft_depth 0 is the validated APU setting (depth 2 measured
-42 % single-session at 100K — AGENTS.md trap 45 / docs/POSTMORTEM-DSPARK-POOL-20261202.md).
"""
import json
import os
import sys

ARMS = [
    ("a192-stock", "Inkling-2-Mini-fp8kv"),   # A: stock fp8 KV control
    ("b192-int8", "Inkling-int8v3"),          # B: int8 KV program
    ("c192-v2", "Inkling-attnv2"),            # C: V2 attention program
]
DEFINITION = {
    "kind": "text",
    "max_sessions": 4,
    "rows": 4,
    "context_capacity": 196608,
    "prefill_capacity": 4096,
    "max_tokens": 512,
    "draft_depth": 0,
    "continuation_epochs": 1,
    "prefix_cache_capacity": 8,
    "admission_overtakes": 0,
    "options": {},
}


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    rows = int(sys.argv[2]) if len(sys.argv) > 2 else 4      # rows-2 fallback support
    os.makedirs(out_dir, exist_ok=True)
    for name, pkg in ARMS:
        definition = dict(DEFINITION, rows=rows)
        deck = {"name": name,
                "model": {"path": "/home/austinsr/models/%s/model.json" % pkg,
                          "preset": "chat", "programs": "source"},
                "definition": definition}
        path = os.path.join(out_dir, "%s.json" % name)
        with open(path, "w") as fh:
            json.dump(deck, fh, indent=1)
            fh.write("\n")
        print(path)
    # proof that the three definitions are byte-identical
    dumps = set()
    for name, _ in ARMS:
        d = json.load(open(os.path.join(out_dir, "%s.json" % name)))
        dumps.add(json.dumps(d["definition"], sort_keys=True))
    print("distinct definitions: %d (must be 1)" % len(dumps))


if __name__ == "__main__":
    main()
