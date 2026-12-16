#!/usr/bin/env python3
"""W20-A cap-0 one-sided canary (RUN-SHEET W18-B §4.3, verbatim logic).

Same prompt twice in this service lifetime, no restart; expect cached_tokens == 0
on the second probe. Writes {"cached_tokens_per_probe": [v1, v2]} to out_path.
"""
import json, sys, urllib.request

port, model, prompts_path, out_path = sys.argv[1:5]
prompt = json.load(open(prompts_path))[0]
vals = []
for i in (1, 2):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": 1, "temperature": 0}).encode()
    req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port,
                                 data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        usage = None
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except Exception:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
    vals.append((usage or {}).get("prompt_tokens_details", {}).get("cached_tokens", 0))
open(out_path, "w").write(json.dumps({"cached_tokens_per_probe": vals}) + "\n")
print("canary cached_tokens:", vals)