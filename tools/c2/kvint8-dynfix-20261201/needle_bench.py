#!/usr/bin/env python3
"""127K needle + rate measurement for the int8v3 deep arm (and 10K arm).

Streaming client: measures TTFT, prefill tok/s (prompt_tokens/TTFT),
decode tok/s ((completion-1)/(end-ttft)), and checks needle recovery.
Usage: needle_bench.py <target_prompt_tokens> <label>
"""
import json
import sys
import time
import urllib.request

URL = "http://192.168.4.14:8402/v1/chat/completions"
MODEL = "int8v3-deep"
NEEDLE = "The retrieval key is ZQK-7XN-442-PLM."

target = int(sys.argv[1])
label = sys.argv[2]

PARA = (
    "The archive clerk noted that each morning the lamps were lit in the order the "
    "ships had arrived, so that the harbor master could see at a glance which vessels "
    "still waited for their manifests. Below the warehouse, the old pump hissed through "
    "brine and gravel, and the rope coiled on the bollard kept a faint memory of the tide."
)
# char/token estimate ~4.1; scale to target tokens, needle at char midpoint
n_chars = int(target * 4.26)   # measured 4.26 chars/token on this filler
n_reps = n_chars // len(PARA)
filler = (PARA + " ") * n_reps
needle_pos = len(filler) // 2
prompt = filler[:needle_pos] + NEEDLE + " " + filler[needle_pos:]
prompt += " What is the retrieval key? Reply with only the key."

body = json.dumps({
    "model": MODEL,
    "messages": [{"role": "user", "content": prompt}],
    "max_tokens": 256,
    "temperature": 0,
    "stream": True,
    "stream_options": {"include_usage": True},
}).encode()

req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
t0 = time.time()
ttft = None
tend = None
content = []
reasoning = []
prompt_tokens = None
completion_tokens = None
stream_tokens = 0

with urllib.request.urlopen(req, timeout=1700) as r:
    for raw in r:
        line = raw.decode().strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            d = json.loads(payload)
        except json.JSONDecodeError:
            continue
        ch = d.get("choices") or []
        if ch:
            delta = ch[0].get("delta") or {}
            c = delta.get("content")
            rc = delta.get("reasoning_content")
            if c:
                content.append(c)
            elif rc:
                reasoning.append(rc)
            if c or rc:
                stream_tokens += 1
                if ttft is None:
                    ttft = time.time()
        u = d.get("usage")
        if u:
            prompt_tokens = u.get("prompt_tokens")
            completion_tokens = u.get("completion_tokens")
tend = time.time()

comp = completion_tokens if completion_tokens is not None else stream_tokens
decode_rate = (comp - 1) / (tend - ttft) if (ttft and tend > ttft and comp > 1) else float("nan")
prefill_rate = prompt_tokens / (ttft - t0) if (prompt_tokens and ttft) else float("nan")
text = "".join(content)
full = "".join(reasoning) + "\n" + text
needle_ok = "ZQK-7XN-442-PLM" in (text if text else full)
print(json.dumps({
    "label": label,
    "prompt_chars": len(prompt),
    "prompt_tokens": prompt_tokens,
    "completion_tokens": comp,
    "reasoning_chars": len("".join(reasoning)),
    "ttft_s": round(ttft - t0, 2) if ttft else None,
    "total_s": round(tend - t0, 2),
    "prefill_tok_s": round(prefill_rate, 2),
    "decode_tok_s": round(decode_rate, 3),
    "needle_ok": needle_ok,
    "text": text[:300],
}, indent=1))
