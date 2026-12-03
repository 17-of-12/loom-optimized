#!/bin/bash
# verify-prod.sh — the post-restore verification battery: unit states + PIDs,
# /v1/status registration + compile block, /v1/models, program sha256, device holder,
# and one 391 completion probe (max_tokens 64, temperature 0.0 — the project's probe).
set -u
echo "--- units"
systemctl show loom-serve-apu.service -p ActiveState,MainPID
systemctl show loom-pool-guard-apu.service -p ActiveState,MainPID
echo "--- registration"
curl -s -m 10 http://127.0.0.1:8402/v1/status | python3 -c '
import json,sys
d=json.load(sys.stdin)
for m in d.get("data",[]):
    if m.get("id")=="inkling-apu-pool64":
        L=m.get("loom") or {}
        C=L.get("compilation") or {}
        print("registration:",L.get("registration"))
        print("ctx:",m.get("context_length"),"commands:",C.get("commands"),
              "kernels:",C.get("kernels"),"errors:",C.get("errors"))
        P=((L.get("parameters") or {}).get("primary") or {})
        print("pool reserved_bytes:",P.get("reserved_bytes"),"backing:",P.get("backing"))
        break
else:
    print("MODEL MISSING")
'
echo "--- models"
curl -s -m 10 http://127.0.0.1:8402/v1/models | python3 -c 'import json,sys; print([m.get("id") for m in json.load(sys.stdin).get("data",[])])'
echo "--- program sha"
sha256sum "$HOME/models/Inkling-attnv2-pool64/program/llm.loom"
echo "--- device holder"
fuser -v /dev/dri/renderD128 2>&1 || true
echo "--- 391 probe"
python3 - <<'PY'
import json,time,urllib.request
body={"model":"inkling-apu-pool64","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request("http://127.0.0.1:8402/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
t0=time.monotonic()
d=json.load(urllib.request.urlopen(req,timeout=600))
wall=time.monotonic()-t0
msg=(d.get("choices") or [{}])[0].get("message") or {}
print("content:",repr(msg.get("content")),"finish:",(d.get("choices") or [{}])[0].get("finish_reason"),
      "usage:",d.get("usage"),"wall_s:",round(wall,3))
PY
