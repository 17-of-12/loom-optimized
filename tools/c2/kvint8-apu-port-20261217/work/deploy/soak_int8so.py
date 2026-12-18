#!/usr/bin/env python3
import json,os,time,threading,urllib.request,hashlib,sys,subprocess,statistics
URL="http://127.0.0.1:8402"
MODEL="inkling-apu-pool64-d3-rebased"
PROGRAM_SHA="7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"
PROGRAM_PATH="/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom"
PROMPTS="/home/austinsr/prompts-4x192k.json"
OUT="/home/austinsr/kvint8so-deploy-soak.json"
MAXTOK=256; TEMP=1.0; TIMEOUT=1800
REF_MS=141.552  # S52 fp8 arm-B 4x192K median reference; degrade if >1.25x
def sh(cmd):
    p=subprocess.run(["bash","-c",cmd],capture_output=True,text=True,timeout=60)
    return p.returncode,(p.stdout+p.stderr).strip()
def dmesg_faults():
    rc,o=sh("dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' || echo 0")
    try: return int(o.split()[0])
    except: return -1
def status():
    try:
        with urllib.request.urlopen(URL+"/v1/status",timeout=10) as r:
            d=json.loads(r.read().decode())
        models=[m.get("id") for m in d.get("data",[])]
        reg=None; errs=None
        for m in d.get("data",[]):
            if m.get("id")==MODEL:
                lo=m.get("loom") or {}
                reg=lo.get("registration"); errs=(lo.get("compilation") or {}).get("errors")
        pools=(((d.get("server") or {}).get("resources") or {}).get("pools") or [])
        pool=(pools[0].get("memory",{}).get("retained",{}) if pools else {})
        return {"model_ids":models,"registration":reg,"compile_errors":errs,
                "pool":{k:pool.get(k) for k in ("limit_bytes","committed_bytes","cached_bytes","peak_bytes")}}
    except Exception as e:
        return {"error":repr(e)}
def probe():
    body={"model":MODEL,"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":64,"temperature":0.0}
    t0=time.time()
    try:
        req=urllib.request.Request(URL+"/v1/chat/completions",json.dumps(body).encode(),{"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=120) as r: d=json.loads(r.read().decode())
        txt=((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return {"ok":True,"content":txt[:100],"contains_391":"391" in txt,"seconds":round(time.time()-t0,2)}
    except Exception as e:
        return {"ok":False,"error":repr(e)[:200]}
def stream_completion(prompt,max_tokens,temperature,session,timeout):
    body={"model":MODEL,"messages":[{"role":"user","content":prompt}],"max_tokens":max_tokens,
          "temperature":temperature,"stream":True,"stream_options":{"include_usage":True}}
    req=urllib.request.Request(URL+"/v1/chat/completions",data=json.dumps(body).encode(),
        headers={"Content-Type":"application/json","Accept":"text/event-stream","X-Loom-Session":session})
    t0=time.time(); first=None; usage=None; finish=None; n=0; content=[]
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r:
            for raw in r:
                s=raw.decode("utf-8","replace").strip()
                if not s.startswith("data:"): continue
                pl=s[5:].strip()
                if pl=="[DONE]": break
                try: d=json.loads(pl)
                except: continue
                ch=(d.get("choices") or [{}])[0]; dl=ch.get("delta") or {}
                if dl.get("content") or dl.get("reasoning_content"):
                    if first is None: first=time.time()
                    n+=1
                if dl.get("content"): content.append(dl["content"])
                finish=ch.get("finish_reason") or finish
                if d.get("usage"): usage=d["usage"]
        t1=time.time()
        u=usage or {}
        comp=u.get("completion_tokens")
        gen=(t1-(first or t1))
        return {"ok":True,"session":session,"ttft_s":round((first or t1)-t0,3),"gen_s":round(gen,3),
                "chunks":n,"finish":finish,"prompt_tokens":u.get("prompt_tokens"),
                "cached_tokens":(u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "completion_tokens":comp,"decode_ms_tok":(round(1000.0*gen/comp,3) if comp else None),
                "wall_s":round(t1-t0,1),"content_sha256":hashlib.sha256("".join(content).encode()).hexdigest()}
    except Exception as e:
        return {"ok":False,"session":session,"error":type(e).__name__+": "+str(e)[:300],"wall_s":round(time.time()-t0,1)}
def memory():
    try:
        with open("/proc/meminfo") as f: mi={}
        # not used; keep simple
    except Exception: pass
    st=status()
    return {"dmesg_page_faults":dmesg_faults(),"status":st}
def round_verdict(pid_before,before):
    st=status(); mem=memory(); rc,unit=sh("systemctl show -p MainPID -p ActiveState loom-serve-apu")
    rc2,guard=sh("systemctl show -p MainPID -p ActiveState loom-pool-guard-apu")
    pid=None
    for line in unit.splitlines():
        if line.startswith("MainPID="): pid=line.split("=",1)[1]
    comp=probe()
    models=st.get("model_ids") or []
    v={"models_non_empty":bool(models),"models_contain_served":MODEL in models,
       "units_active":("ActiveState=active" in unit and "ActiveState=active" in guard),
       "mainpid_unchanged":bool(pid_before) and pid==pid_before,"main_pid":pid,
       "registration_ready":st.get("registration")=="ready","compile_errors_zero":st.get("compile_errors")==0,
       "completion":comp,"memory":mem,"status":st,
       "page_fault_delta":(None if mem["dmesg_page_faults"] is None or before.get("dmesg_page_faults") is None else mem["dmesg_page_faults"]-before["dmesg_page_faults"])}
    v["passed"]=all([v["models_non_empty"],v["models_contain_served"],v["units_active"],v["mainpid_unchanged"],
                     v["registration_ready"],v["compile_errors_zero"],comp.get("ok")])
    return v
def main():
    live_sha=sh("sha256sum %s | cut -d" " -f1" % PROGRAM_PATH)[1].split()[0]
    if live_sha != PROGRAM_SHA:
        raise SystemExit("live program sha %s != expected %s" % (live_sha, PROGRAM_SHA))
    doc=json.load(open(PROMPTS))
    prompts=[{"key":p["key"],"text":p["text"]} for p in doc["prompts"]]
    for p in doc["prompts"]:
        if hashlib.sha256(p["text"].encode()).hexdigest()!=p["sha256"]: raise SystemExit("prompt sha drift")
    rc,unit=sh("systemctl show -p MainPID loom-serve-apu"); pid=unit.split("=",1)[1].strip()
    out={"model":MODEL,"program_sha256":PROGRAM_SHA,
         "prompts_sha256":hashlib.sha256(open(PROMPTS,'rb').read()).hexdigest(),"pid_at_deploy":pid,"rounds":[]}
    for rnd in (1,2):
        before=memory(); t0=time.time(); salt=hashlib.sha256(f"kvint8-deploy:{rnd}".encode()).hexdigest()[:12]
        results=[None]*len(prompts)
        def fire(i,p):
            sess=f"kvint8-deploy-{salt}-{p['key']}-{i}"
            res=None
            for _ in (1,2):
                res=stream_completion(f"[kvint8-deploy-{salt}]\n{p['text']}",MAXTOK,TEMP,sess,TIMEOUT)
                if res.get("ok"): break
                time.sleep(5)
            results[i]=res
        ts=[threading.Thread(target=fire,args=(i,p)) for i,p in enumerate(prompts)]
        for t in ts: t.start()
        for t in ts: t.join(TIMEOUT+120)
        wall=round(time.time()-t0,1)
        rows=[]
        for i,p in enumerate(prompts):
            r=results[i] or {"ok":False,"error":"thread did not return"}
            row=dict(r); row["key"]=p["key"]; rows.append(row)
        ver=round_verdict(pid,before)
        ok=[r for r in rows if r.get("ok")]
        med=statistics.median([r["decode_ms_tok"] for r in ok if r.get("decode_ms_tok")]) if ok else None
        agg=round(sum(r.get("completion_tokens") or 0 for r in ok)/wall,3) if wall else None
        deg = (med is not None and med > REF_MS*1.25) or (not ver["passed"]) or len(ok)!=len(prompts)
        body={"round":rnd,"salt":salt,"wall_s":wall,"rows":rows,"verify":ver,
              "sessions_ok":len(ok),"sessions_total":len(prompts),
              "decode_ms_tok_median":med,"decode_agg_tok_s":agg,"degraded":bool(deg),
              "ref_ms_tok":REF_MS,"degrade_threshold_ms_tok":round(REF_MS*1.25,3)}
        out["rounds"].append(body)
        print(f"round {rnd}: sessions {len(ok)}/{len(prompts)} wall={wall}s decode_ms_tok={med} agg={agg} tok/s degraded={deg} units={ver['units_active']} pid_same={ver['mainpid_unchanged']} reg={ver['registration_ready']} faults_delta={ver['page_fault_delta']} probe={ver['completion'].get('contains_391')}",flush=True)
        if deg: break
    out["all_rounds_passed"]=len(out["rounds"])==2 and all(not r["degraded"] for r in out["rounds"])
    json.dump(out,open(OUT,"w"),indent=1)
    print("SOAK", "PASS" if out["all_rounds_passed"] else "FAIL", OUT)
    return 0 if out["all_rounds_passed"] else 1
if __name__=="__main__": sys.exit(main())
