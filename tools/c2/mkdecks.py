#!/usr/bin/env python3
"""mkdecks.py [out-dir] — build the k-draft{0,2,8} arm decks (the DSpark draft_depth arms).

Default: out-dir = $HOME/dspark20261202, model = $HOME/models/Inkling-2-Mini-fp8kv/model.json (the
gfx1151 APU layout). Deck geometry is the card base (rows 4, ctx 196608, prefill 4096, max_tokens
32768, prefix 2, epochs 1) — see evidence/deploy-fp8-4x192k-big.json.
Context: docs/POSTMORTEM-DSPARK-POOL-20261202.md — depth 2 retains 21.4 GiB of pool `cached` per
4×60K burst (0.010 GiB at 0) → terminal code 8; draft_depth 0 is the validated 4×192K setting.
"""
import json, os, sys

out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser("~"), "dspark20261202")
base_model = os.path.join(os.path.expanduser("~"), "models", "Inkling-2-Mini-fp8kv", "model.json")
for d in (0, 2, 8):
    deck = {
        "name": "k-draft%d" % d,
        "model": {"path": base_model, "preset": "chat", "programs": "source"},
        "definition": {
            "kind": "text",
            "max_sessions": 4,
            "rows": 4,
            "context_capacity": 196608,
            "prefill_capacity": 4096,
            "max_tokens": 32768,
            "draft_depth": d,
            "continuation_epochs": 1,
            "prefix_cache_capacity": 2,
            "options": {},
        },
    }
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, "k-draft%d.json" % d)
    json.dump(deck, open(p, "w"), indent=1)
    print(p, "draft_depth", d)
