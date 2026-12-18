import json, struct, sys, urllib.request, collections, os
BASE="https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/resolve/main/"
DT={"F32":"f32","F16":"f16","BF16":"bf16","U8":"u8","I8":"i8","F8_E4M3":"f8e4m3","F8_E5M2":"f8e5m2","F64":"f64","BOOL":"bool","I32":"i32","I16":"i16"}
out={}
for f in sys.argv[1:]:
    def rng(a,b):
        r=urllib.request.Request(BASE+f, headers={"Range":f"bytes={a}-{b}","User-Agent":"curl/8"})
        return urllib.request.urlopen(r, timeout=120).read()
    n=struct.unpack("<Q", rng(0,7))[0]
    h=json.loads(rng(8,8+n-1))
    h.pop("__metadata__",None)
    for k,v in h.items():
        out[f"{f}|{k}"]=(v["dtype"], v["shape"])
    print(f, "header tensors:", len(h), flush=True)
json.dump({k:list(v) for k,v in out.items()}, open("work/loom-survey/headers.json","w"))
print("total tensors:", len(out))
