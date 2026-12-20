#!/usr/bin/env python3
import argparse, json, time, requests
BASE='http://127.0.0.1:8402'
def make_prompt(kind):
    if kind=='short':
        return 'What is 17 x 23? Reply with only the number.'
    if kind=='2k':
        para=('The quick brown fox jumps over the lazy dog. Pack my box with five dozen liquor jugs. '
              'How vexingly quick daft zebras jump! Sphinx of black quartz, judge my vow. ')
        return para*80
    if kind=='32k':
        para=('The quick brown fox jumps over the lazy dog. Pack my box with five dozen liquor jugs. '
              'How vexingly quick daft zebras jump! Sphinx of black quartz, judge my vow. ')
        return para*1200
    raise SystemExit(kind)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--kind',required=True); ap.add_argument('--max-tokens',type=int,default=64); ap.add_argument('--out',required=True)
    ap.add_argument('--temperature',type=float,default=0.0); ap.add_argument('--reasoning-effort',default='low')
    a=ap.parse_args()
    prompt=make_prompt(a.kind)
    body={'model':'mistralai/NemoChonk-Nano-95B-A7B-Preview','messages':[{'role':'user','content':prompt}],
          'max_tokens':a.max_tokens,'temperature':a.temperature,'reasoning_effort':a.reasoning_effort,'stream':True,'stream_options':{'include_usage':True}}
    t0=time.time(); r=requests.post(BASE+'/v1/chat/completions',json=body,stream=True,timeout=(10,600))
    out={'kind':a.kind,'status':r.status_code,'prompt_chars':len(prompt),'wall_s':None,'ttft_s':None,'decode_s':None}
    if r.status_code!=200:
        out['error']=r.text[:1000]; print(json.dumps(out,indent=1)); open(a.out,'w').write(json.dumps(out,indent=1)); return
    first=None; last=None; chunks=0; usage=None; content=[]; reasoning=[]
    for line in r.iter_lines(decode_unicode=True):
        if not line: continue
        if line.startswith('data:'):
            p=line[5:].strip()
            if p=='[DONE]': break
            try: j=json.loads(p)
            except Exception: continue
            if j.get('usage'): usage=j['usage']
            ch=j.get('choices') or []
            if ch:
                d=ch[0].get('delta') or {}
                c=d.get('content') or ''; rc=d.get('reasoning_content') or ''
                if c or rc:
                    now=time.time()
                    if first is None: first=now
                    last=now; chunks+=1
                    if c: content.append(c)
                    if rc: reasoning.append(rc)
    wall=time.time()-t0
    out.update({'wall_s':wall,'ttft_s':(first-t0) if first else None,'decode_s':(last-first) if first and last else None,
                'chunks':chunks,'usage':usage,'content_preview':''.join(content)[:200],'reasoning_chars':sum(map(len,reasoning))})
    if usage and first and last and last>first and usage.get('completion_tokens'):
        out['decode_tok_s']=(usage['completion_tokens']-1)/(last-first)
    if usage and first and usage.get('completion_tokens'):
        out['prefill_tok_s']=usage.get('prompt_tokens',0)/(first-t0) if first>t0 else None
    print(json.dumps(out,indent=1)); open(a.out,'w').write(json.dumps(out,indent=1)+'\n')
if __name__=='__main__': main()
