import json, time, urllib.request, random
URL="http://127.0.0.1:8402/v1"
with urllib.request.urlopen(f"{URL}/models", timeout=20) as f: M=json.load(f)["data"][0]["id"]
def trim():
    try:
        req = urllib.request.Request("http://127.0.0.1:8402/v1/pools/trim", data=b"{}", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        print("  trim:", e)
base = "The quick brown fox jumps over the lazy dog. "
out = []
for i, tag in enumerate(("alpha", "bravo", "charlie")):
    trim()
    content = (base.replace("quick", f"{tag}{i}")) * 6000 + "\n\nReply with OK."
    body = json.dumps({"model": M, "messages": [{"role": "user", "content": content}],
                       "max_tokens": 1, "temperature": 1.0}).encode()
    r = urllib.request.Request(f"{URL}/chat/completions", body, {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(r, timeout=1800) as f: d = json.load(f)
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read().decode()[:200]); break
    dt = time.time() - t0
    u = d["usage"]
    out.append({"trial": tag, "prompt_tokens": u["prompt_tokens"], "cached": u["prompt_tokens_details"]["cached_tokens"],
                "wall_s": round(dt, 2), "prefill_tps": round(u["prompt_tokens"] / dt, 1)})
print(json.dumps(out, indent=1))
