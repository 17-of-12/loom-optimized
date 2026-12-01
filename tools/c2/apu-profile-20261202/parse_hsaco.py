#!/usr/bin/env python3
import re, sys
txt = open(sys.argv[1]).read()
# split into kernel blocks
blocks = re.split(r"- \.name:\s+", txt)
rows = []
for b in blocks[1:]:
    name = b.split("\n")[0].strip()
    def g(pat):
        m = re.search(pat, b)
        return m.group(1) if m else None
    rows.append((name, g(r"num_vgprs:\s+(\d+)"), g(r"num_sgprs:\s+(\d+)"),
                 g(r"group_segment_fixed_size:\s+(\d+)"), g(r"private_segment_fixed_size:\s+(\d+)")))
hdr = f"{'kernel':48s} {'vgpr':>5s} {'sgpr':>5s} {'lds':>8s} {'scratch':>8s} {'waves/CU*':>9s}"
print(hdr)
for name, vg, sg, lds, scr in sorted(rows):
    vg, lds, scr = int(vg or 0), int(lds or 0), int(scr or 0)
    # RDNA3: 512 VGPR/CU... 32-lane waves: waves_by_vgpr = 1024// (vg+16) (RDNA3: 1024 VGPR per CU incl 16 hidden)
    wv = 1024 // (vg + 16) if vg else 0
    wl = 65536 // lds if lds else 99
    occ = min(wv, wl, 10)
    print(f"{name:48s} {vg:5d} {int(sg or 0):5d} {lds:8d} {scr:8d} {occ:9d}")
