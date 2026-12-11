#!/usr/bin/env python3
"""Point the L1 variant specs at the new ABI: the producer writes a dedicated
slab.raw (output), the attention kernels read slab.raw (input) and keep
rel_bias.raw purely as the 64 KiB table. Also refresh kernel.hsaco /
producer.hsaco from the recompiled variant roots."""
import json
import os
import shutil

D = "/home/austinsr/wt/c1/tools/c2/c1-relbias-20261210"
FIX = f"{D}/work/fixtures"
H = f"{D}/work/hsaco/variant"
sums = json.load(open(f"{D}/work/hsaco-sums.json"))

shapes = ["dense-p128", "dense-p2048", "q1-long", "q1-short", "q2-long",
          "q4-long", "span-4tok", "span-far", "swa-long", "swa-short",
          "swa-span-long", "swa-span-short"]

for s in shapes:
    vd = f"{FIX}/{s}/variant"
    spec = json.load(open(f"{vd}/spec.json"))
    prod = json.load(open(f"{vd}/spec_producer.json"))
    kern = spec["kernel"]
    tokens = spec["args"][0]["value"]

    # attention spec: insert slab input right after the rel_bias arg
    if not any(a.get("file") == "slab.raw" for a in spec["args"]):
        i = next(i for i, a in enumerate(spec["args"]) if a.get("file") == "rel_bias.raw")
        spec["args"].insert(i + 1, {"type": "buffer", "role": "input", "file": "slab.raw"})
        json.dump(spec, open(f"{vd}/spec.json", "w"), indent=2)

    # producer spec: output -> slab.raw sized t*24*1024*4
    slab_size = tokens * 24 * 1024 * 4
    out = next(a for a in prod["args"] if a.get("role") == "output")
    out["file"] = "slab.raw"
    out["size_bytes"] = slab_size
    out["init"] = 90
    json.dump(prod, open(f"{vd}/spec_producer.json", "w"), indent=2)

    # refresh hsacos
    shutil.copyfile(f"{H}/{kern}.hsaco", f"{vd}/kernel.hsaco")
    pname = sums[s]["producer_name"]
    shutil.copyfile(f"{H}/{pname}.hsaco", f"{vd}/producer.hsaco")
    print(f"{s:16s} kernel={kern:28s} tokens={tokens:4d} slab={slab_size}B")
print("done")
