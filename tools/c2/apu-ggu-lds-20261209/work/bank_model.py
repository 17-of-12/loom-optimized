"""Calibrated bank model. Stride is in WORDS (f16 -> W/2 words per row)."""
BANKS = 32
def hits_for(rows, blocks, W, swz):
    words = W // 2
    h = [0]*BANKS
    for r in rows:
        for k in blocks:
            start = (swz(r,k)*4 + r*words) % BANKS
            for w in range(4):
                h[(start+w) % BANKS] += 1
    return h
def analyse(W, swz):
    worst = 0; worst_desc = ""; classes = {}
    def chk(desc, rows, blocks):
        nonlocal worst, worst_desc
        h = hits_for(rows, blocks, W, swz)
        ideal = len(h) and (sum(h)//BANKS)
        ratio = max(h)/ideal if ideal else 0
        cls = desc.split()[0]
        classes[cls] = max(classes.get(cls,0), ratio)
        if ratio > worst: worst, worst_desc = ratio, desc
    for r0 in (0,16,32,48,64,80,96,112):
        for k in range(8): chk("load16", range(r0,r0+16), [k])
    for r0 in (0,16,32,48,64,80,96,112):
        for j in range(4): chk("xstore", range(r0,r0+16), [j, j+4])
    for r0 in (0,8,16,24,32,40,48,56):
        for half in (0,1): chk("wstore", range(r0,r0+8), [half, half+2, half+4, half+6])
    return worst, worst_desc, classes
print("  CALIBRATION (must reproduce two measured facts)")
for W, name in ((72,"padded base 36,864 B, measured conflict-free"), (64,"unpadded 32,768 B, measured -50.6%")):
    w, d, c = analyse(W, lambda r,k: k)
    print(f"    W={W}: worst {w:.2f}x ({d})  per class {{k: round(v,2) for k,v in c.items()}}")
print()
print("  SWIZZLE CANDIDATES  phys_block = k ^ h(r)")
cands = {
 "r & 7": lambda r: r & 7,
 "(r + r//8) & 7": lambda r: (r + r//8) & 7,
 "(r + 2*(r//8)) & 7": lambda r: (r + 2*(r//8)) & 7,
 "(r + 4*(r//8)) & 7": lambda r: (r + 4*(r//8)) & 7,
 "(3r + r//8) & 7": lambda r: (3*r + r//8) & 7,
}
for nm, h in cands.items():
    for W in (64, 72):
        w, d, c = analyse(W, lambda r,k,h=h: k ^ h(r))
        print(f"    {nm:<22} W={W}: worst {w:.2f}x ({d})  classes {({k: round(v,2) for k,v in c.items()})}")
