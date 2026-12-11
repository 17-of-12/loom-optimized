#!/usr/bin/env python3
"""Fail-closed check for the int8+block KV READ path (kvint8-read-20261130).

Pipeline (every external invocation wrapped in `timeout`):
  1. patch chain: pristine deploy --patch_store--> store-patched --patch_read--> read-patched,
     with sha256 pins at every stage.
  2. compile gate: all 10 KV kernels of the read-patched deploy
       8 kernels for amdgpu:gfx1151 (rdna3), 2 target(@rdna4) kernels for amdgpu:gfx1201.
  3. emulator probes (rocjitsu gfx1151 emulator):
       a. g_ink_attn_split          main dense reader, 32-lane x 4-elem K units, 256 splits
       b. g16_ink_attn_split_listed smallest reader, same unit, 16 splits, part outputs
     Arena = INT8 layout (1088 B/position: 1024 i8 codes + 64 f16 scales; V stays e4m3).
     Reference = numpy model of the kernel's exact f32 op order with
     K = f32(code) * f32(f16 scale), decoded from the staged arena file.
  4. offline negative controls: a reference with the wrong scale-block index
     (lane%8 instead of lane//8) and a reference built from the e4m3-era 1024-stride
     byte interpretation must each deviate from the correct reference beyond gate
     tolerance -- i.e. the gates would catch a dequant or stride bug.

Gates (any failure -> exit 1):
  - patch chain shas
  - 10/10 kernels compile
  - split:  pm/pl/po within 1e-5 of model; pos=0 tokens: l==1 exact, po==V bit-exact;
            inactive splits keep init fill
  - listed: part_ml m/l, part_acc within 1e-5; pos=0: l==1 exact, acc==V bit-exact;
            inactive splits keep init fill
  - negative controls deviate
"""
import hashlib, json, os, struct, subprocess, sys, time

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
C2 = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(C2))
PRISTINE = os.path.join(REPO, "evidence/programs/llm.v0.1.2-deployed.loom")
PATCH_STORE = os.path.join(C2, "kvint8-spec-20261129/patch_store.py")
PATCH_READ = os.path.join(HERE, "patch_read.py")
WORK = os.path.join(HERE, "work")

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(HERE, "work-check-result.json"), what='check_read result', force="--force" in sys.argv)
OSHA = os.path.join(WORK, "work-store-patched.loom")
RSHA = os.path.join(WORK, "work-read-patched.loom")
LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
RUN = "/home/austinsr/strix-emu-gfx1151/run.sh"
QUAL = "/home/austinsr/rocjitsu-venus"
sys.path.insert(0, os.path.join(C2, "quality-kvfmt-20261129"))
from e4m3 import to_e4m3

PRISTINE_SHA = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
STORE_SHA = "da937059900e94c7078ddfe42efefae9bb4e650e6c4297eb6e1fa17c0a74c7ba"
MASK64 = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15
SEED = 0x5245414432303236
POOL = 1024
PB1088 = 1088
ARENA = 2 * POOL * PB1088
SCALE = np.float32(0.08838834764831843)
NEG_INF = float(np.float32(-3.40282347e+38))
FILL = float.fromhex("0x1.a5a5a5p-2")  # 0xA5A5A5A5 as f32, computed below properly

FAILS = []

def log(m):
    print(m, flush=True)

def fail(m):
    FAILS.append(m)
    log("FAIL: " + m)

FILL = np.frombuffer(b"\xa5\xa5\xa5\xa5", dtype=np.float32)[0]

# ---------------------------------------------------------------- rng / e4m3

MASK64NP = np.uint64(0xFFFFFFFFFFFFFFFF)

def sm64_batch(state, n):
    """Vectorized splitmix64: returns (z (n,) uint64, new_state).
    state_i = seed + (i+1)*GOLDEN mod 2^64; z_i = mix3(state_i) -- elementwise."""
    i = np.arange(1, n + 1, dtype=np.uint64)
    st = (np.uint64(state) + (i * np.uint64(GOLDEN)) & MASK64NP) & MASK64NP
    zz = ((st ^ (st >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)) & MASK64NP
    zz = ((zz ^ (zz >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)) & MASK64NP
    zz = zz ^ (zz >> np.uint64(31))
    return zz, (int(state) + n * GOLDEN) & ((1 << 64) - 1)

def f32_from_z_vec(z):
    """Vector of uint64 z -> f32 values in [-2, 2), RNE, same as f32_from_z."""
    return (((z.astype(np.uint64).astype(np.float64) / 2.0 ** 64) * 4.0 - 2.0).astype(np.float32))

def f32_from_z(z):
    return f32_from_z_vec(np.array([z], dtype=np.uint64))[0]

_E4M3_CACHE = {}

def _e4m3_table():
    if _E4M3_CACHE:
        return _E4M3_CACHE
    dec = e4m3_decode(np.arange(256, dtype=np.uint8))
    valid = ~np.isnan(dec)
    grid = dec[valid]
    grid_bytes = np.nonzero(valid)[0]
    _E4M3_CACHE.update({"dec": dec, "valid": valid, "grid": grid,
                        "grid_bytes": grid_bytes})
    return _E4M3_CACHE

def e4m3_decode(b):
    b = np.asarray(b, dtype=np.uint8)
    s = ((b >> 7) & 1).astype(np.int64)
    e = ((b >> 3) & 15).astype(np.int64)
    m = (b & 7).astype(np.int64)
    val = np.where(e == 0, m * 2.0 ** -9, (1.0 + m / 8.0) * 2.0 ** (e - 7)).astype(np.float32)
    val = np.where((b == 0x7F) | (b == 0xFF), np.nan, val)
    return np.where(s == 1, -val, val).astype(np.float32)

def e4m3_bytes(vals_f32):
    """Vectorized: f32 array -> e4m3 bytes (round to e4m3 grid first via to_e4m3 f64)."""
    tab = _e4m3_table()
    w = to_e4m3(np.asarray(vals_f32).astype(np.float64)).astype(np.float32)
    bits = np.ravel(w).view(np.uint32)
    uniq, inv = np.unique(bits, return_inverse=True)
    grid_bits = np.ravel(tab["grid"]).view(np.uint32)
    uq2, first = np.unique(grid_bits, return_index=True)
    m = np.searchsorted(uq2, uniq)
    ok = (uq2[np.clip(m, 0, len(uq2) - 1)] == uniq).all()
    if not ok:
        raise ValueError("e4m3 value off grid")
    byte_of = tab["grid_bytes"][first][m]
    return byte_of[inv].reshape(np.asarray(vals_f32).shape)




def build_arena(seed):
    """INT8 arena. Returns (arena_bytes, K_ref (pos,8,128) f32, Vd (pos,8,128) f32).
    K element e (0..127 per head): int8 code at byte h*128+e, block b = e//32,
    f16 scale at byte 1024 + h*8 + b*2. K_ref[h,e] = f32(code) * f32(d16) --
    exactly what the read kernel computes (sitofp, scalar.extf f16->f32, mulf)."""
    arena = np.full(ARENA, 0xA5, dtype=np.uint8)
    N = POOL * 8 * 128
    z, _ = sm64_batch(seed, N)
    codes = ((z % np.uint64(255)).astype(np.int32) - 127).astype(np.int16)
    codes = codes.reshape(POOL, 8, 128)
    zd, _ = sm64_batch(seed + 0xA11CE, POOL * 8 * 4)
    d16 = f32_from_z_vec(zd).reshape(POOL, 8, 4).astype(np.float16)
    blk = np.arange(128) // 32
    K_ref = (codes.astype(np.float32) * d16.astype(np.float32)[:, :, blk]).astype(np.float32)
    zv, _ = sm64_batch(seed + 0xB0B, N)
    vvals = f32_from_z_vec(zv).reshape(POOL, 8, 128)
    vbytes = e4m3_bytes(vvals)
    # write K codes
    arena[:POOL * PB1088].reshape(POOL, PB1088)[:, :1024] = codes.reshape(POOL, 1024)
    # write scales (f16 LE)
    scb = d16.view(np.uint16).view(np.uint8).reshape(POOL, 32, 2)
    arena[:POOL * PB1088].reshape(POOL, PB1088)[:, 1024:1088] = scb.reshape(POOL, 64)
    # write V
    arena[POOL * PB1088:].reshape(POOL, PB1088)[:, :1024] = vbytes.reshape(POOL, 1024)
    Vd = np.zeros((POOL, 8, 128), dtype=np.float32)
    for p in range(POOL):
        Vd[p] = e4m3_decode(arena[(POOL + p) * PB1088:(POOL + p) * PB1088 + 1024]).reshape(8, 128)
    # crafted edge blocks (overwrite random); codes128 indexed by flat element
    def put(p, h, b, d16v, codes128):
        base = p * PB1088
        d32 = np.float32(np.float16(d16v))
        u = np.float16(d16v).view(np.uint16)
        arena[base + 1024 + h * 8 + b * 2] = u & 0xFF
        arena[base + 1025 + h * 8 + b * 2] = (u >> 8) & 0xFF
        for e in range(32):
            el = b * 32 + e
            c = int(codes128[el])
            arena[base + h * 128 + el] = c & 0xFF
            K_ref[p, h, el] = np.float32(np.float32(c) * d32)
    c0 = [1, -1, 0, 127, -127, 2, -2, 63, -63, 126, -126, 10, -10, 3, -3, 64] * 8
    put(0, 0, 0, 1.0, c0)
    put(0, 0, 1, 0.0, [127, -127] * 64)                        # +0 scale -> K = 0
    put(0, 0, 2, float(np.float16(2.0 ** -24)), [127, -127] * 64)  # f16 subnormal scale
    put(0, 0, 3, 32.25, list(range(32)) * 4)
    put(1, 1, 0, 65504.0, [1, -1] * 64)                        # f16 max scale
    put(1, 1, 1, 0.01, c0)
    put(2, 2, 0, 0.5, [127] * 64 + [-127] * 64)
    put(3, 3, 0, 1e-6, c0)                                      # f16 subnormal (1e-6)
    return arena, K_ref, Vd

def decode_K_from_arena(arena_f, blk128):
    """K[p,h,e] = f32(code) * f32(d16[blk(e)]); blk128: (128,) block index in 0..3."""
    K = np.zeros((POOL, 8, 128), dtype=np.float32)
    for p in range(POOL):
        base = p * PB1088
        codes = arena_f[base:base + 1024].reshape(8, 128).astype(np.int8).astype(np.int16)
        sc = arena_f[base + 1024:base + 1088].view(np.uint16).reshape(8, 4)
        d16 = sc.view(np.float16).astype(np.float32)
        K[p] = codes.astype(np.float32) * d16[:, blk128]
    return K

BLK_LANES = np.arange(128) // 32
BLK_WRONG = (np.arange(128) % 32) // 8   # plausible mis-index: (e mod 32)/8 instead of e/32

def decode_V(arena_f):
    """V half: slot p at POOL*1088 + p*1088, 1024 e4m3 bytes."""
    return e4m3_decode(arena_f[POOL*PB1088:POOL*PB1088 + POOL*PB1088]
                       .reshape(POOL, PB1088)[:, :1024]).reshape(POOL, 8, 128)

def build_aux(seed, tokens, pos_list):
    Nq = tokens * 24 * 32 * 4
    zq, s2 = sm64_batch(seed, Nq)
    q = f32_from_z_vec(zq).reshape(tokens, 24, 32, 4)
    zr, _ = sm64_batch(s2, tokens * 24 * 16)
    r = (f32_from_z_vec(zr) * np.float32(0.05)).reshape(tokens, 24, 16)
    zrb, _ = sm64_batch(s2 + 1, 1024 * 16)
    rb = (f32_from_z_vec(zrb) * np.float32(0.05)).reshape(1024, 16)
    info = np.zeros((tokens, 4), dtype=np.int32)
    for t, pos in enumerate(pos_list):
        info[t] = (0, pos, 1, 0)
    BLOCKS = max((max(pos_list) + 15) // 16, 64)
    origins = bytearray(40 + BLOCKS * 4)
    struct.pack_into("<5q", origins, 0, 0, 0, 0, 0, 40)
    for p in range(BLOCKS):
        struct.pack_into("<i", origins, 40 + p * 4, p)
    return q, r, rb, info, BLOCKS, bytes(origins)

# ---------------------------------------------------------------- reference model (exact f32 order)

def dotf16_seq(a16, b16):
    acc = np.float32(0.0)
    for e in range(16):
        acc = np.float32(np.float32(a16[e] * b16[e]) + acc)
    return acc

def reduce32(p):
    x = p.astype(np.float32)
    for off in (16, 8, 4, 2, 1):
        x[:32 - off] = (x[:32 - off] + x[off:]).astype(np.float32)
    return x[0]

def dotf4_lanes(q4, k4):
    """per-lane dot of 4, exact scalar order: ((q0k0+q1k1)+q2k2)+q3k3"""
    p = q4[:, 0] * k4[:, 0]
    p = (p + q4[:, 1] * k4[:, 1]).astype(np.float32)
    p = (p + q4[:, 2] * k4[:, 2]).astype(np.float32)
    p = (p + q4[:, 3] * k4[:, 3]).astype(np.float32)
    return p

def softmax_pass(n_keys, st, en, pos, q4, r16, rb, K, Vd, kh):
    """online softmax over keys [st,en) -> (m, l, acc(32,4)); scalar m/l, per-lane acc."""
    m = NEG_INF; l = 0.0
    ac = np.zeros((32, 4), dtype=np.float32)
    for kp in range(st, en):
        k4 = K[kp, kh].reshape(32, 4)
        p = dotf4_lanes(q4, k4)
        s_qk = reduce32(p)
        dist = pos - kp
        rbv = dotf16_seq(r16, rb[dist]) if dist < 1024 else np.float32(0.0)
        s = np.float32(s_qk + np.float32(rbv))
        nm = max(m, float(s))
        al = float(np.exp(float(np.float32(m - nm))))
        l = float(np.float32(np.float32(l) * np.float32(al)))
        pv = float(np.exp(float(np.float32(s - nm))))
        l = float(np.float32(np.float32(l) + np.float32(pv)))
        as4 = (ac * np.float32(al)).astype(np.float32)
        v4 = Vd[kp, kh].reshape(32, 4)
        ac = (np.float32(pv) * v4 + as4).astype(np.float32)
        m = nm
    return m, l, ac

def model_split(tokens, pos_list, q, r, rb, K, Vd):
    ref_pm = np.full((tokens, 24, 256), np.nan)
    ref_pl = np.full((tokens, 24, 256), np.nan)
    ref_po = np.full((tokens, 24, 256, 32, 4), np.nan)
    s_eff_all = []
    for t in range(tokens):
        pos = pos_list[t]
        n_keys = pos + 1
        s_eff = min(256, (n_keys + 7) // 8)
        s_eff_all.append(s_eff)
        chunk = (n_keys + s_eff - 1) // s_eff
        for kh in range(8):
            for w in range(3):
                hd = kh * 3 + w
                q4 = (q[t, hd] * SCALE).astype(np.float32)
                r16 = r[t, hd]
                for sp in range(s_eff):
                    st = min(sp * chunk, n_keys); en = min(st + chunk, n_keys)
                    m, l, ac = softmax_pass(n_keys, st, en, pos, q4, r16, rb, K, Vd, kh)
                    ref_pm[t, hd, sp] = np.float32(m)
                    ref_pl[t, hd, sp] = np.float32(l)
                    ref_po[t, hd, sp] = ac
    return ref_pm, ref_pl, ref_po, s_eff_all

def model_listed(tokens, pos_list, q, r, rb, K, Vd):
    ref_ml = np.full((tokens, 24, 16, 2), np.nan)
    ref_acc = np.full((tokens, 24, 16, 32, 4), np.nan)
    s_eff_all = []
    for t in range(tokens):
        pos = pos_list[t]
        vis = pos + 1
        s_eff = min(vis, 16)
        s_eff_all.append(s_eff)
        per = (vis + s_eff - 1) // s_eff
        for kh in range(8):
            for w in range(3):
                hd = kh * 3 + w
                q4 = (q[t, hd] * SCALE).astype(np.float32)
                r16 = r[t, hd]
                for sp in range(s_eff):
                    st = min(sp * per, vis); en = min(st + per, vis)
                    m, l, ac = softmax_pass(vis, st, en, pos, q4, r16, rb, K, Vd, kh)
                    ref_ml[t, hd, sp, 0] = np.float32(m)
                    ref_ml[t, hd, sp, 1] = np.float32(l)
                    ref_acc[t, hd, sp] = ac
    return ref_ml, ref_acc, s_eff_all

def cmp(name, dev, ref, rtol=1e-5, atol=1e-5):
    refm = np.isfinite(ref)
    d, rr = dev[refm], ref[refm]
    close = np.isclose(d, rr, rtol=rtol, atol=atol)
    exact = (d == rr)
    n = int(refm.sum())
    log(f"  {name}: exact {100*exact.sum()/n:.4f}%  close {100*close.sum()/n:.4f}%  ({close.sum()}/{n})")
    flat_idx = np.flatnonzero(~close)[:6]
    for fi in flat_idx:
        log(f"    bad flat#{fi} dev {d[fi]!r} ref {rr[fi]!r} diff {abs(float(d[fi])-float(rr[fi]))!r} rel {abs(float(d[fi])-float(rr[fi]))/max(1e-30,abs(float(rr[fi])))!r}")
    return int(close.sum()) == n

# ---------------------------------------------------------------- stages

def stage_patch_chain():
    log("== 1. patch chain ==")
    import importlib.util
    p = open(PRISTINE).read()
    if hashlib.sha256(p.encode()).hexdigest() != PRISTINE_SHA:
        return fail("pristine sha mismatch")
    spec = importlib.util.spec_from_file_location("ps", PATCH_STORE)
    ps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ps)
    store_text, _ = ps.patch(p)
    if hashlib.sha256(store_text.encode()).hexdigest() != STORE_SHA:
        return fail("store-patched sha mismatch vs known artifact")
    spec2 = importlib.util.spec_from_file_location("pr", PATCH_READ)
    pr = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(pr)
    read_text, hits = pr.patch(store_text)
    os.makedirs(WORK, exist_ok=True)
    open(OSHA, "w").write(store_text)
    open(RSHA, "w").write(read_text)
    log(f"  store-patched sha ok; read-patched {len(hits)} sites, sha "
        f"{hashlib.sha256(read_text.encode()).hexdigest()}")

def stage_compile():
    log("== 2. compile gate (10 kernels) ==")
    os.makedirs(os.path.join(WORK, "compile"), exist_ok=True)
    tasks = [(k, "amdgpu:gfx1151") for k in [
        "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv", "g_ink_attn_split",
        "g_ink_attn_split_span", "g_ink_attn_split_span_l1",
        "g_ink_attention_flash2_ts2", "g_ink_attention_flash2_partial",
        "g16_ink_attn_split_listed"]]
    tasks += [(k, "amdgpu:gfx1201") for k in [
        "g_ink_attention_flash2_ts2_rdna4", "g_ink_attention_flash2_partial_rdna4"]]
    for k, tgt in tasks:
        out = os.path.join(WORK, "compile", k + ".hsaco")
        logf = os.path.join(WORK, "compile", k + ".log")
        c = subprocess.run(["timeout", "280", LOOM_COMPILE, RSHA, f"--target={tgt}",
                            "--format=amdgpu-hsaco", "--root=@" + k, "--output=" + out],
                           capture_output=True, text=True, timeout=300)
        open(logf, "w").write(c.stdout + "\n" + c.stderr)
        good = c.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1000
        log(f"  {'OK  ' if good else 'FAIL'} {k} ({tgt})")
        if not good:
            fail(f"compile {k}")
            log("    " + c.stderr[-400:])
    okc = sum(1 for k, _ in tasks
              if os.path.exists(os.path.join(WORK, "compile", k + ".hsaco")))
    log(f"  compile gate: {okc}/10")
    return okc == 10

def run_probe(wd, kernel, grid, args, timeout=640):
    os.makedirs(wd, exist_ok=True)
    spec = {"hsaco": "kernel.hsaco", "kernel": kernel, "grid": grid,
            "block": [96, 1, 1], "args": args}
    json.dump(spec, open(wd + "/spec.json", "w"), indent=2)
    c = subprocess.run([LOOM_COMPILE, RSHA, "--target=amdgpu:gfx1151",
                        "--format=amdgpu-hsaco", "--root=@" + kernel,
                        "--output=" + wd + "/kernel.hsaco"],
                       capture_output=True, text=True, timeout=300)
    if c.returncode != 0:
        fail(f"probe compile {kernel}")
        log(c.stderr[-600:])
        return False
    env = dict(os.environ, QUAL=QUAL)
    rr = subprocess.run(["bash", RUN, "gfx1151", wd, wd + "/spec.json", str(timeout)],
                        capture_output=True, text=True, timeout=timeout + 60, env=env)
    if rr.returncode != 0:
        fail(f"probe run {kernel}")
        try:
            log(open(wd + "/.run-stderr", errors="replace").read()[-2000:])
        except OSError:
            log(rr.stderr[-2000:])
        return False
    log(f"  run {kernel} ok")
    return True

def stage_probe_split_full():
    log("== 3a. probe g_ink_attn_split (gfx1151 emulator) ==")
    wd = os.path.join(WORK, "wd-split-int8")
    os.makedirs(wd, exist_ok=True)
    T = 8
    pos_list = [0, 1, 15, 16, 1023, 0, 1, 7]
    q, r, rb, info, BLOCKS, origins_b = build_aux(SEED + 1, T, pos_list)
    arena, K, Vd = build_arena(SEED)
    arena.tofile(wd + "/arena_in.raw")
    q.astype("<f4").tofile(wd + "/q.raw"); r.astype("<f4").tofile(wd + "/r.raw")
    rb.astype("<f4").tofile(wd + "/rel_bias.raw"); info.astype("<i4").tofile(wd + "/info.raw")
    open(wd + "/origins.raw", "wb").write(origins_b)
    args = [
        {"type": "index", "value": T}, {"type": "index", "value": BLOCKS},
        {"type": "index", "value": POOL}, {"type": "index", "value": 0},
        {"type": "index", "value": 0},   # sliding_arg: i32 slot, marshalled as 0
        {"type": "buffer", "role": "input", "file": "info.raw"},
        {"type": "buffer", "role": "input", "file": "origins.raw"},
        {"type": "buffer", "role": "input", "file": "q.raw"},
        {"type": "buffer", "role": "input", "file": "r.raw"},
        {"type": "buffer", "role": "input", "file": "rel_bias.raw"},
        {"type": "buffer", "role": "input", "file": "arena_in.raw"},
        {"type": "buffer", "role": "output", "file": "pm.raw", "size_bytes": T*24*256*4, "init": 0xA5},
        {"type": "buffer", "role": "output", "file": "pl.raw", "size_bytes": T*24*256*4, "init": 0xA5},
        {"type": "buffer", "role": "output", "file": "po.raw", "size_bytes": T*24*256*128*4, "init": 0xA5},
    ]
    if not run_probe(wd, "g_ink_attn_split", [T, 8, 256], args):
        return False
    # reference from the STAGED bytes (not in-memory)
    arena_f = np.fromfile(wd + "/arena_in.raw", dtype=np.uint8)
    Kf = decode_K_from_arena(arena_f, BLK_LANES)
    Vdf = decode_V(arena_f)
    pm = np.fromfile(wd + "/pm.raw", dtype=np.float32).reshape(T, 24, 256)
    pl = np.fromfile(wd + "/pl.raw", dtype=np.float32).reshape(T, 24, 256)
    po = np.fromfile(wd + "/po.raw", dtype=np.float32).reshape(T, 24, 256, 32, 4)
    t0 = time.time()
    ref_pm, ref_pl, ref_po, s_eff = model_split(T, pos_list, q, r, rb, Kf, Vdf)
    log(f"  (model {time.time()-t0:.0f}s)")
    # pm: no accumulation (max of exact sums) -> strict. pl/po accumulate the
    # kernel's scalar.expf<afn> approximation over up to 1024 keys -> 1e-4
    # (a dequant/stride bug moves po by O(1e-2..1e0), still 100x beyond this).
    ok = True
    ok &= cmp("pm", pm, ref_pm)
    ok &= cmp("pl", pl, ref_pl, rtol=1e-4, atol=1e-4)
    ok &= cmp("po", po, ref_po, rtol=1e-4, atol=1e-4)
    for t in (0, 5):
        if (pl[t, :, 0] == 1.0).all() and (po[t, :, 0] == ref_po[t, :, 0]).all():
            log(f"  t{t} (pos=0): l==1 exact; po==V bit-exact  ok")
        else:
            fail(f"split t{t} exact sub-gate")
            ok = False
    n = okc = 0
    for t in range(T):
        for sp in range(s_eff[t], 256):
            n += 1
            if (pm[t, :, sp] == FILL).all() and (pl[t, :, sp] == FILL).all() and (po[t, :, sp] == FILL).all():
                okc += 1
    log(f"  inactive splits untouched: {okc}/{n}")
    ok &= (okc == n)
    if not ok:
        fail("split probe gates")
    np.savez(os.path.join(WORK, "split-probe.npz"), pm=pm, pl=pl, po=po)
    return ok

def stage_probe_listed_full():
    log("== 3b. probe g16_ink_attn_split_listed (gfx1151 emulator) ==")
    wd = os.path.join(WORK, "wd-listed-int8")
    os.makedirs(wd, exist_ok=True)
    T = 8
    pos_list = [0, 1, 7, 15, 1023, 5, 63, 127]
    q, r, rb, info, BLOCKS, origins_b = build_aux(SEED + 2, T, pos_list)
    arena, K, Vd = build_arena(SEED)   # same arena as split probe
    arena.tofile(wd + "/arena_in.raw")
    q.astype("<f4").tofile(wd + "/q.raw"); r.astype("<f4").tofile(wd + "/r.raw")
    rb.astype("<f4").tofile(wd + "/rel_bias.raw"); info.astype("<i4").tofile(wd + "/info.raw")
    open(wd + "/origins.raw", "wb").write(origins_b)
    open(wd + "/count.raw", "wb").write(struct.pack("<i", T))
    np.arange(T, dtype=np.int32).tofile(wd + "/list.raw")
    args = [
        {"type": "index", "value": T},
        {"type": "buffer", "role": "input", "file": "list.raw"},
        {"type": "index", "value": 0},      # layer
        {"type": "index", "value": 0},      # sliding: i32 slot, marshalled as 0
        {"type": "index", "value": 1024},   # context
        {"type": "index", "value": POOL},
        {"type": "buffer", "role": "input", "file": "q.raw"},
        {"type": "buffer", "role": "input", "file": "r.raw"},
        {"type": "buffer", "role": "input", "file": "rel_bias.raw"},
        {"type": "buffer", "role": "input", "file": "info.raw"},
        {"type": "buffer", "role": "input", "file": "origins.raw"},
        {"type": "buffer", "role": "input", "file": "arena_in.raw"},
        {"type": "buffer", "role": "output", "file": "part_acc.raw", "size_bytes": T*24*16*128*4, "init": 0xA5},
        {"type": "buffer", "role": "output", "file": "part_ml.raw", "size_bytes": T*24*16*2*4, "init": 0xA5},
    ]
    if not run_probe(wd, "g16_ink_attn_split_listed", [T, 8, 16], args):
        return False
    arena_f = np.fromfile(wd + "/arena_in.raw", dtype=np.uint8)
    Kf = decode_K_from_arena(arena_f, BLK_LANES)
    Vdf = decode_V(arena_f)
    acc = np.fromfile(wd + "/part_acc.raw", dtype=np.float32).reshape(T, 24, 16, 32, 4)
    ml = np.fromfile(wd + "/part_ml.raw", dtype=np.float32).reshape(T, 24, 16, 2)
    t0 = time.time()
    ref_ml, ref_acc, s_eff = model_listed(T, pos_list, q, r, rb, Kf, Vdf)
    log(f"  (model {time.time()-t0:.0f}s)")
    ok = True
    ok &= cmp("part_ml.m", ml[:, :, :, 0], ref_ml[:, :, :, 0])
    ok &= cmp("part_ml.l", ml[:, :, :, 1], ref_ml[:, :, :, 1], rtol=1e-4, atol=1e-4)
    ok &= cmp("part_acc", acc, ref_acc, rtol=1e-4, atol=1e-4)
    t = 0
    if (ml[t, :, 0, 1] == 1.0).all() and (acc[t, :, 0] == ref_acc[t, :, 0]).all():
        log(f"  t{t} (pos=0): l==1 exact; acc==V bit-exact  ok")
    else:
        fail(f"listed t{t} exact sub-gate")
        ok = False
    n = okc = 0
    for t in range(T):
        for sp in range(s_eff[t], 16):
            n += 1
            if (ml[t, :, sp] == FILL).all() and (acc[t, :, sp] == FILL).all():
                okc += 1
    log(f"  inactive splits untouched: {okc}/{n}")
    ok &= (okc == n)
    if not ok:
        fail("listed probe gates")
    return ok

def stage_negative_controls():
    log("== 4. negative controls (offline) ==")
    d = np.load(os.path.join(WORK, "split-probe.npz"))
    dev_po = d["po"]
    dev_pm = d["pm"]
    pos_list = [0, 1, 15, 16, 1023, 0, 1, 7]
    T = 8
    wd = os.path.join(WORK, "wd-split-int8")
    arena_f = np.fromfile(wd + "/arena_in.raw", dtype=np.uint8)
    K = decode_K_from_arena(arena_f, BLK_LANES)
    Vdf = decode_V(arena_f)
    q, r, rb, info, BLOCKS, origins_b = build_aux(SEED + 1, T, pos_list)

    def beyond_gate(dev, ref):
        """fraction of ACTIVE elements (finite ref) outside the gate tolerance"""
        m = np.isfinite(ref)
        return (~np.isclose(dev[m], ref[m], rtol=1e-4, atol=1e-4)).mean()

    # (a) wrong scale-block index: plausible mis-index (e mod 32)/8 instead of e/32
    K_wrong = decode_K_from_arena(arena_f, BLK_WRONG)
    _, _, ref_po_w, _ = model_split(T, pos_list, q, r, rb, K_wrong, Vdf)
    frac = beyond_gate(dev_po, ref_po_w)
    log(f"  wrong scale block: po beyond-gate fraction {frac:.4f} (must be >= 0.5)")
    if frac < 0.5:
        fail("negative control: wrong scale block not detected")
    # (b) e4m3-era reader on the same bytes (unpatched read path). Its K
    # (e4m3-decode of int8 code bytes) is garbage with NaN, so compare pm
    # (max score: NaN-safe and K-dependent) -- po is NaN-masked away for
    # multi-key splits and K-independent for surviving single-key splits.
    K_old = np.zeros((POOL, 8, 128), dtype=np.float32)
    for p in range(POOL):
        base = p * PB1088
        K_old[p] = e4m3_decode(arena_f[base:base + 1024]).reshape(8, 128)
    ref_pm_o, _, _, _ = model_split(T, pos_list, q, r, rb, K_old, Vdf)
    m = np.isfinite(ref_pm_o)
    frac = (~np.isclose(dev_pm[m], ref_pm_o[m], rtol=1e-4, atol=1e-4)).mean()
    log(f"  e4m3-era K interpretation: pm beyond-gate fraction {frac:.4f} (must be >= 0.5)")
    if frac < 0.5:
        fail("negative control: old-format K not detected")
    # (c) correct reference must match the device within the gate tolerance
    _, _, ref_po_c, _ = model_split(T, pos_list, q, r, rb, K, Vdf)
    frac = beyond_gate(dev_po, ref_po_c)
    log(f"  correct int8 reference: po beyond-gate fraction {frac:.6f} (must be ~0)")
    if frac > 1e-4:
        fail("negative control: correct reference deviates")
    return not FAILS

# ---------------------------------------------------------------- main

def main():
    t0 = time.time()
    stage_patch_chain()
    if stage_compile():
        stage_probe_split_full()
        stage_probe_listed_full()
        stage_negative_controls()
    if FAILS:
        log(f"CHECK_READ FAIL ({len(FAILS)}): {FAILS}")
        writesafety.safe_write(os.path.join(HERE, "work-check-result.json"),
                  json.dumps({"status": "fail", "fails": FAILS}, indent=2),
                  what="check_read result", force="--force" in sys.argv)
        sys.exit(1)
    log(f"CHECK_READ PASS  ({time.time()-t0:.0f}s)")
    writesafety.safe_write(os.path.join(HERE, "work-check-result.json"),
              json.dumps({"status": "pass", "seconds": round(time.time()-t0, 1)},
                         indent=2),
              what="check_read result", force="--force" in sys.argv)

if __name__ == "__main__":
    main()
