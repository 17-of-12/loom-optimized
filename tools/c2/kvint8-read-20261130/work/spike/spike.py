#!/usr/bin/env python3
"""Spike: g_ink_attn_split (e4m3 read path) on gfx1151 emulator vs numpy model.
Purpose: validate harness plumbing + reference model BEFORE building patch_read.
Arena layout = BASE (1024 stride, e4m3 K & V) against the store-patched program
(read path still e4m3 there).
"""
import json, os, struct, subprocess, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.dirname(os.path.dirname(HERE))           # kvint8-read-20261130
LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
RUN = "/home/austinsr/strix-emu-gfx1151/run.sh"
QUAL = "/home/austinsr/rocjitsu-venus"
sys.path.insert(0, "/home/user/projects/loom-optimized/tools/c2/quality-kvfmt-20261129")
from e4m3 import to_e4m3

TOKENS, BLOCKS, POOL, LAYER, SLIDING = 8, 64, 1024, 0, 0
PB = 1024                      # base stride
TOK_ROW = [0]*8
TOK_POS = [0, 1, 15, 16, 1023, 0, 1, 7]
ARENA = 2 * POOL * PB
MASK64 = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15
SEED = 0x5245414432303236

def splitmix64(seed):
    state = seed
    while True:
        state = (state + GOLDEN) & MASK64
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        yield (z ^ (z >> 31)) & MASK64

def f32_from_z(z):
    return struct.unpack("<f", struct.pack("<f", (z / 2.0 ** 64) * 4.0 - 2.0))[0]

# ---- e4m3 byte grid: value -> byte (decode every byte, invert) ----
def e4m3_decode(b):
    b = np.asarray(b, dtype=np.uint8)
    s = ((b >> 7) & 1).astype(np.int64)
    e = ((b >> 3) & 15).astype(np.int64)
    m = (b & 7).astype(np.int64)
    val = np.where(e == 0, m * 2.0 ** -9, (1.0 + m / 8.0) * 2.0 ** (e - 7)).astype(np.float32)
    val = np.where((b == 0x7F) | (b == 0xFF), np.nan, val)
    return np.where(s == 1, -val, val).astype(np.float32)

def e4m3_table():
    vals = e4m3_decode(np.arange(256, dtype=np.uint8))
    t = {}
    for byte, v in zip(np.arange(256), vals):
        if not np.isnan(v):
            key = np.float32(v)
            t.setdefault(int(key.view(np.uint32)), byte)
    return t

E4TBL = e4m3_table()

def e4m3_bytes(vals_f32):
    """f32 array -> e4m3 bytes (round to e4m3 grid first via to_e4m3 f64)."""
    w = to_e4m3(vals_f32.astype(np.float64)).astype(np.float32)
    return np.fromiter((E4TBL[int(v.view(np.uint32))] for v in np.ravel(w)),
                       dtype=np.uint8, count=w.size).reshape(w.shape)

def main():
    t0 = time.time()
    it = splitmix64(SEED)
    # K / V f32 source values (then quantized to e4m3 for the arena)
    K = np.empty((1024, 8, 128), dtype=np.float32)   # per position
    for p in range(1024):
        for h in range(8):
            for e in range(128):
                K[p, h, e] = f32_from_z(next(it))
    # crafted K entries (exact grid values)
    K[0, 0, :]   = ([0.5, -0.5, 0.0, -0.0, 448.0, -448.0, 2**-9, -2**-9] + [0.125]*120)
    K[0, 1, 0:32] = 2**-9                     # subnormal block
    K[1, 2, 100:128] = -128.0
    V = np.empty((1024, 8, 128), dtype=np.float32)
    for p in range(1024):
        for h in range(8):
            for e in range(128):
                V[p, h, e] = f32_from_z(next(it))
    V[5, 3, :] = [448.0, -448.0, 2**-9, -2**-9] + [0.0]*124
    Kb = e4m3_bytes(K)
    Vb = e4m3_bytes(V)
    Kd = e4m3_decode(Kb)   # what the read path actually sees
    Vd = e4m3_decode(Vb)

    q = np.empty((TOKENS, 24, 32, 4), dtype=np.float32)
    for t in range(TOKENS):
        for h in range(24):
            for l in range(32):
                for e in range(4):
                    q[t, h, l, e] = f32_from_z(next(it))
    r = np.empty((TOKENS, 24, 16), dtype=np.float32)
    for t in range(TOKENS):
        for h in range(24):
            for e in range(16):
                r[t, h, e] = f32_from_z(next(it)) * 0.05
    rb = np.empty((1024, 16), dtype=np.float32)
    for d in range(1024):
        for e in range(16):
            rb[d, e] = f32_from_z(next(it)) * 0.05

    # arena (base layout): slot p: K at p*PB, V at (POOL+p)*PB
    arena = np.full(ARENA, 0xA5, dtype=np.uint8)
    for p in range(1024):
        arena[p*PB:(p+1)*PB] = Kb[p].ravel()
        arena[(POOL+p)*PB:(POOL+p+1)*PB] = Vb[p].ravel()

    info = np.zeros((TOKENS, 4), dtype=np.int32)
    for t in range(TOKENS):
        info[t] = (TOK_ROW[t], TOK_POS[t], 1, 0)
    origins = bytearray(40 + BLOCKS*4)
    struct.pack_into("<5q", origins, 0, 0, 0, 0, 0, 40)
    for p in range(BLOCKS):
        struct.pack_into("<i", origins, 40 + p*4, p)

    wd = os.path.join(HERE, "wd-base")
    os.makedirs(wd, exist_ok=True)
    q.astype("<f4").tofile(wd + "/q.raw"); r.astype("<f4").tofile(wd + "/r.raw")
    rb.astype("<f4").tofile(wd + "/rel_bias.raw"); info.astype("<i4").tofile(wd + "/info.raw")
    open(wd + "/origins.raw", "wb").write(origins)
    arena.tofile(wd + "/arena_in.raw")
    spec = {
        "hsaco": "kernel.hsaco", "kernel": "g_ink_attn_split",
        "grid": [TOKENS, 8, 256], "block": [96, 1, 1],
        "args": [
            {"type": "index", "value": TOKENS},
            {"type": "index", "value": BLOCKS},
            {"type": "index", "value": POOL},
            {"type": "index", "value": LAYER},
            {"type": "index", "value": SLIDING},
            {"type": "buffer", "role": "input",  "file": "info.raw"},
            {"type": "buffer", "role": "input",  "file": "origins.raw"},
            {"type": "buffer", "role": "input",  "file": "q.raw"},
            {"type": "buffer", "role": "input",  "file": "r.raw"},
            {"type": "buffer", "role": "input",  "file": "rel_bias.raw"},
            {"type": "buffer", "role": "input",  "file": "arena_in.raw"},
            {"type": "buffer", "role": "output", "file": "pm.raw", "size_bytes": TOKENS*24*256*4, "init": 0xA5},
            {"type": "buffer", "role": "output", "file": "pl.raw", "size_bytes": TOKENS*24*256*4, "init": 0xA5},
            {"type": "buffer", "role": "output", "file": "po.raw", "size_bytes": TOKENS*24*256*128*4, "init": 0xA5},
        ],
    }
    json.dump(spec, open(wd + "/spec.json", "w"), indent=2)

    # compile (store-patched program, e4m3 read still active)
    c = subprocess.run([LOOM_COMPILE, os.path.join(D, "work-store-patched.loom"),
                        "--target=amdgpu:gfx1151", "--format=amdgpu-hsaco",
                        "--root=@g_ink_attn_split", "--output=" + wd + "/kernel.hsaco"],
                       capture_output=True, text=True, timeout=300)
    print("compile rc=", c.returncode, c.stderr[-400:] if c.stderr else "")
    if c.returncode != 0:
        sys.exit(1)

    # run
    env = dict(os.environ, QUAL=QUAL)
    rr = subprocess.run(["bash", RUN, "gfx1151", wd, wd + "/spec.json", "600"],
                        capture_output=True, text=True, timeout=640, env=env)
    print("run rc=", rr.returncode)
    print(rr.stderr[-1500:])
    if rr.returncode != 0:
        print(open(wd + "/.run-stderr", errors="replace").read()[-3000:])
        sys.exit(1)

    pm = np.fromfile(wd + "/pm.raw", dtype=np.float32).reshape(TOKENS, 24, 256)
    pl = np.fromfile(wd + "/pl.raw", dtype=np.float32).reshape(TOKENS, 24, 256)
    po = np.fromfile(wd + "/po.raw", dtype=np.float32).reshape(TOKENS, 24, 256, 32, 4)

    # ---------------- numpy model ----------------
    SCALE = np.float32(0.08838834764831843)
    NEG_INF = np.float32(-3.40282347e+38)

    def dotf4(a4, b4):
        acc = np.float32(0.0)
        for e in range(4):
            acc = np.float32(np.float32(a4[e] * b4[e]) + acc)   # mul then add (no fma)
        return acc

    def dotf16(a16, b16):
        acc = np.float32(0.0)
        for e in range(16):
            acc = np.float32(np.float32(a16[e] * b16[e]) + acc)
        return acc

    def reduce32(x):
        x = x.astype(np.float32)
        for off in (16, 8, 4, 2, 1):
            x[:32 - off] = (x[:32 - off] + x[off:]).astype(np.float32)
        return x[0]

    # ---- model v2 (clean) ----
    ref_pm = np.full((TOKENS, 24, 256), float("nan"))
    ref_pl = np.full((TOKENS, 24, 256), float("nan"))
    ref_po = np.full((TOKENS, 24, 256, 32, 4), float("nan"))
    for t in range(TOKENS):
        pos = TOK_POS[t]
        n_keys = pos + 1
        s_eff = min(256, (n_keys + 7) // 8)
        chunk = (n_keys + s_eff - 1) // s_eff
        for kh in range(8):
            for w in range(3):
                hd = kh * 3 + w
                q4 = q[t, hd]                      # (32,4)
                r16 = r[t, hd]
                for sp in range(s_eff):
                    st = min(sp * chunk, n_keys); en = min(st + chunk, n_keys)
                    m = float(NEG_INF); l = 0.0
                    acc = np.zeros(32, dtype=np.float32)     # per-lane scalar acc? NO: 4 elems per lane
                    ac4 = np.zeros((32, 4), dtype=np.float32)
                    for kp in range(st, en):
                        k4 = Kd[kp, kh].reshape(32, 4)
                        p4 = np.array([dotf4(q4[la], k4[la]) for la in range(32)], dtype=np.float32)
                        s_qk = reduce32(p4)
                        dist = pos - kp
                        rbv = dotf16(r16, rb[dist]) if dist < 1024 else 0.0
                        s = float(np.float32(s_qk) + np.float32(rbv))
                        nm = max(m, s)
                        al = float(np.exp(float(np.float32(m - nm))))
                        l = float(np.float32(np.float32(l) * np.float32(al)))
                        pv = float(np.exp(float(np.float32(s - nm))))
                        l = float(np.float32(np.float32(l) + np.float32(pv)))
                        v4 = Vd[kp, kh].reshape(32, 4)
                        as4 = (ac4 * np.float32(al)).astype(np.float32)
                        for la in range(32):
                            for e in range(4):
                                ac4[la, e] = np.float32(np.float32(np.float32(pv) * v4[la, e]) + as4[la, e])
                        m = nm
                    ref_pm[t, hd, sp] = np.float32(m)
                    ref_pl[t, hd, sp] = np.float32(l)
                    ref_po[t, hd, sp] = ac4
    # ---- compare ----
    def cmp(name, dev, ref, rtol, atol, finite_only=True):
        refm = np.isfinite(ref)
        neq = int((dev[refm] == ref[refm]).sum()); n = int(refm.sum())
        close = np.isclose(dev[refm], ref[refm], rtol=rtol, atol=atol)
        print(f"{name}: exact {100*neq/n:.4f}%  close {100*close.sum()/n:.4f}%  ({close.sum()}/{n})")
        bad = np.argwhere(~close)
        for i in bad[:8]:
            print("   ", tuple(i), "dev", dev[tuple(i)], "ref", ref[tuple(i)])
        return close.sum(), n
    cm = cmp("pm", pm, ref_pm, 1e-6, 1e-6)
    cl = cmp("pl", pl, ref_pl, 1e-5, 1e-5)
    co = cmp("po", po, ref_po, 1e-5, 1e-5)
    # exact sub-gates: pos==0 tokens -> l==1 exact, po == Vd exact
    for t in [0, 5]:
        assert TOK_POS[t] == 0
        hd_ok = (pl[t, :, 0] == 1.0).all()
        po_ok = (po[t, :, 0] == ref_po[t, :, 0]).all()
        pm_close = np.isclose(pm[t, :, 0], ref_pm[t, :, 0], rtol=1e-6, atol=1e-6).all()
        print(f"t{t} (pos=0): l==1 exact {bool(hd_ok)}; po==V exact {bool(po_ok)}; pm close {bool(pm_close)}")
    # inactive splits must be init fill
    fill = np.frombuffer(b"\xa5\xa5\xa5\xa5", dtype=np.float32)[0]
    inact = 0; inact_ok = 0
    for t in range(TOKENS):
        pos = TOK_POS[t]; s_eff = min(256, (pos + 1 + 7) // 8)
        for sp in range(s_eff, 256):
            inact += 1
            if pm[t, :, sp] == fill and pl[t, :, sp] == fill and (po[t, :, sp] == fill).all():
                inact_ok += 1
    print(f"inactive splits untouched: {inact_ok}/{inact}")
    print(f"elapsed {time.time()-t0:.1f}s")

if __name__ == "__main__":
    main()
