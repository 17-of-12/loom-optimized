#!/usr/bin/env python3
"""Quality gate for arm B (int8) — runs with B live; does not swap services itself."""
import json, os, subprocess, sys, time, hashlib, uuid, shlex
HERE=os.path.dirname(os.path.abspath(__file__))
MODEL="inkling-apu-pool64-kvint8"
SSH=["ssh","-o","BatchMode=yes","austinsr@192.168.6.143"]
REMOTE=r'''
import sys,json,time,urllib.request
req=json.load(sys.stdin)
body={"model":req["model"],"messages":[{"role":"user","content":req["prompt"]}],
      "max_tokens":req["max_tokens"],"temperature":req.get("temperature",0.0)}
hdr={"Content-Type":"application/json"}
if req.get("session"): hdr["X-Loom-Session"]=req["session"]
t0=time.time()
try:
    r=urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8402/v1/chat/completions",json.dumps(body).encode(),hdr),timeout=req.get("timeout",900))
    d=json.loads(r.read().decode())
    ch=(d.get("choices") or [{}])[0]
    m=ch.get("message") or {}
    print(json.dumps({"ok":True,"elapsed":round(time.time()-t0,3),"content":m.get("content") or "",
        "reasoning":m.get("reasoning_content") or "","usage":d.get("usage") or {},
        "finish":ch.get("finish_reason")}))
except Exception as e:
    print(json.dumps({"ok":False,"elapsed":round(time.time()-t0,3),"error":type(e).__name__+": "+str(e)[:400]}))
'''
def chat(prompt,max_tokens,temperature=0.0,session=None,timeout=900):
    p={"model":MODEL,"prompt":prompt,"max_tokens":max_tokens,"temperature":temperature,"session":session,"timeout":timeout}
    r=subprocess.run(SSH+["python3 -c " + shlex.quote(REMOTE)],input=json.dumps(p),capture_output=True,text=True,timeout=timeout+120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"ok":False,"error":"driver: "+r.stdout[-300:]+r.stderr[-300:]}
def sha(s): return hashlib.sha256((s or "").encode()).hexdigest()
def read_prompt(f):
    t=open(os.path.join(HERE,f)).read()
    return t
def main():
    out={"record_type":"quality-gate","arm":"B","model":MODEL,"utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
         "program_sha256":"5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59",
         "probes":{},"pass":False}
    probes=out["probes"]
    # Q1 17x23
    r=chat("What is 17 x 23? Reply with only the number.",64,0.0)
    probes["q1_17x23"]={**r,"pass":bool(r.get("ok") and "391" in ((r.get("content") or "")+(r.get("reasoning") or "")))}
    print("Q1",probes["q1_17x23"]["pass"], r.get("content","")[:80] if r.get("ok") else r.get("error"))
    # Q2 hello
    r=chat("Say hello in one short sentence.",256,0.0)
    probes["q2_hello"]={**r,"pass":bool(r.get("ok") and len(((r.get("content") or "")+(r.get("reasoning") or "")).strip())>0)}
    print("Q2",probes["q2_hello"]["pass"], (r.get("content") or "")[:80] if r.get("ok") else r.get("error"))
    # Q4 determinism 3 reps at 32K
    det=read_prompt("prompts/det32k.json")
    reps=[]
    for i in range(3):
        r=chat(det,256,0.0,session="q-det-%d-%s"%(i,uuid.uuid4().hex[:6]))
        reps.append(r)
        print("Q4 rep",i+1,r.get("ok"),r.get("elapsed"), sha((r.get("content") or "")+(r.get("reasoning") or ""))[:12] if r.get("ok") else r.get("error"))
        if not r.get("ok"): break
    hashes=[sha((r.get("content") or "")+(r.get("reasoning") or "")) for r in reps if r.get("ok")]
    probes["q4_det32k"]={"reps":reps,"distinct_h":len(set(hashes)),
        "pass":bool(len(reps)==3 and all(r.get("ok") for r in reps) and len(set(hashes))==1)}
    print("Q4 pass",probes["q4_det32k"]["pass"],"distinct",len(set(hashes)))
    # Q3 12K smoke
    smoke=read_prompt("prompts/smoke12k.json")
    r=chat("Summarize the log: how many lines are ok? Reply briefly after reading.\n\n"+smoke,256,0.0,session="q-smoke-"+uuid.uuid4().hex[:8])
    probes["q3_smoke12k"]={**r,"pass":bool(r.get("ok") and len(((r.get("content") or "")+(r.get("reasoning") or "")).strip())>0)}
    print("Q3",probes["q3_smoke12k"]["pass"], (r.get("content") or "")[:120].replace("\n"," ") if r.get("ok") else r.get("error"))
    # Q5 needle 127K
    needle=read_prompt("prompts/k127-needle.json")
    r=chat(needle,512,0.0,session="q-needle-"+uuid.uuid4().hex[:8],timeout=1200)
    text=(r.get("content") or "")+"\n"+(r.get("reasoning") or "")
    r_pass=bool(r.get("ok") and "GOLDEN-HERON-4471" in text)
    probes["q5_needle127k"]={**r,"expected_answer":"GOLDEN-HERON-4471","pass":r_pass}
    print("Q5",r_pass, "elapsed",r.get("elapsed"), "found", "GOLDEN-HERON-4471" in text if r.get("ok") else r.get("error"))
    out["pass"]=all(p.get("pass") for p in probes.values())
    out["verdict"]="PASS" if out["pass"] else "FAIL"
    os.makedirs(os.path.join(HERE,"records"),exist_ok=True)
    json.dump(out,open(os.path.join(HERE,"records","quality-20261218-int8.json"),"w"),indent=1)
    print("QUALITY",out["verdict"])
    return 0 if out["pass"] else 1
if __name__=="__main__":
    sys.exit(main())
