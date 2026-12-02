import json
base_model = "/home/austinsr/models/Inkling-2-Mini-fp8kv/model.json"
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
    p = "/home/austinsr/dspark20261202/k-draft%d.json" % d
    json.dump(deck, open(p, "w"), indent=1)
    print(p, "draft_depth", d)
