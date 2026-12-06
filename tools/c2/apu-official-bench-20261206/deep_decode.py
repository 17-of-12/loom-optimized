import json,time,urllib.request
URL="http://127.0.0.1:8402/v1"
with urllib.request.urlopen(f"{URL}/models",timeout=20) as f: M=json.load(f)["data"][0]["id"]
filler="The quick brown fox jumps over the lazy dog. "
def ask(n):
    content=filler*11000+"\n\nReply with a short sentence about foxes."   # ~132k tokens
    body=json.dumps({"model":M,"messages":[{"role":"user","content":content}],
                     "max_tokens":n,"temperature":1.0}).encode()
    r=urllib.request.Request(f"{URL}/chat/completions",body,{"Content-Type":"application/json"})
    t0=time.time()
    with urllib.request.urlopen(r,timeout=1800) as f: d=json.load(f)
    u=d["usage"]
    return {"wall":round(time.time()-t0,2),"pt":u["prompt_tokens"],"ct":u["completion_tokens"],
            "cached":u["prompt_tokens_details"]["cached_tokens"]}
# warm the prefix so both measured requests read the same cache state; without this the
# first request pays the whole 132K prefill and the 8/256 delta is meaningless (measured: 86.5s
# cold against 9.5s warm, which inverted the sign of the decode rate).
for _ in range(2): ask(1)
a=ask(8); b=ask(256)
dt=b["wall"]-a["wall"]; n=b["ct"]-a["ct"]
print(json.dumps({"prompt_tokens":b["pt"],"cached":b["cached"],"wall_8":a["wall"],"wall_256":b["wall"],
                  "new_tokens":n,"decode_tps":round(n/dt,2) if dt>0 and n>0 else None}, indent=1))
