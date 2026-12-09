#!/usr/bin/env python3
"""attn_chain.py -- device-vs-oracle verification of the attention split/combine
family on the rocjitsu emulator (CPU only, no card).

The chain, and why the boundary is where it is:

    g_ink_attn_split      --pm,pl,po-->  g_ink_attn_combine  --> out (Q8 + scales)
    g_ink_attn_split_swa  --pm,pl,po--/

pm/pl/po is the family's whole contract: pm = the split's own max, pl = its sum
of exp(s - pm), po = its sum of exp(s - pm)*v. Both split variants write that
triple in the same layout (`[tokens]x24x64xf32`, `...x64x32x4xf32`), and the one
combine kernel reads it. Everything outside the triple -- the KV writer, the
fp8 arena / GDN ring, the Q8 consumer -- belongs to another chain and is not
scored here.

Each stage is one bridge dispatch (the harness launches one kernel per
process):
    split    grid [tokens, 8, 64]   block [96,1,1]
    combine  grid [tokens, 24, 1]   block [32,1,1]

Steps scored, by name:
    SPLIT_MAX, SPLIT_SUM, SPLIT_ACC   device partials vs the oracle's partials
    COMBINE_out, COMBINE_scale        oracle-combine(DEVICE partials) vs device out
    COMPOSE_single_shot               device composed output vs ONE-SHOT attention
    COMPOSE_identity_oracle_only      oracle-compose vs one-shot (math, no device)

Usage:
  python3 attn_chain.py --list
  python3 attn_chain.py --case dense-nk17            # gen + compile + run + score
  python3 attn_chain.py --all
  python3 attn_chain.py --case dense-nk129 --controls
  python3 attn_chain.py --case X --no-run --final DIR  # re-score an existing rundir

Every run carries a timeout (--timeout, default 900 s).
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import attn_oracle as AO  # noqa: E402

PROGRAM = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
PROGRAM_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
KERNEL_INDEX = "/home/user/projects/lean-kernel/docs/51-DEPLOYED-KERNEL-INDEX-APU.md"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
QUAL = "/home/austinsr/rocjitsu-venus"
LOOM_COMPILE = "/home/austinsr/loom/.venv/bin/loom-compile"
PRESET = "gfx1151"
ARCH = "gfx1151"
RUNDIR_DEFAULT = "/home/austinsr/tmp/apu-attn-chain-20261208"

SPLIT_DENSE = "g_ink_attn_split"          # llm.loom:44365 (launch sig at 44371)
SPLIT_SWA = "g_ink_attn_split_swa"        # llm.loom:42873 (launch sig at 42879)
SPLIT_SWA_SPAN = "g_ink_attn_split_swa_span"  # llm.loom:48966 (sig at 48972)
COMBINE = "g_ink_attn_combine"            # llm.loom:44561 (launch sig at 44566)

MUTATIONS = {
    None: {},
    "drop-max-rescale": {"drop_max_rescale": True},
    "split-stride": {"transpose_stride": True},
    "omit-sink": {"omit_sink": True},
}

# ------------------------------------------------------------------ cases
# nk  = n_keys for the dense variants (pos = nk-1, sliding = 0)
# pos = position for the swa variants (w_low = max(0, pos-1023))
# s_eff = min(ceil(nk/8), 64) ; chunk = ceil(nk/s_eff)
CASES = {
    "dense-nk1":     dict(kind="dense", nk=[1], ties=False),
    "dense-nk8":     dict(kind="dense", nk=[8], ties=False),
    "dense-nk9":     dict(kind="dense", nk=[9], ties=False),
    "dense-nk16":    dict(kind="dense", nk=[16], ties=False),
    "dense-nk17":    dict(kind="dense", nk=[17], ties=False),
    "dense-nk33":    dict(kind="dense", nk=[33], ties=False),
    "dense-nk65":    dict(kind="dense", nk=[65], ties=False),
    "dense-nk128":   dict(kind="dense", nk=[128], ties=False),
    "dense-nk129":   dict(kind="dense", nk=[129], ties=False),
    "dense-nk257":   dict(kind="dense", nk=[257], ties=False),
    "dense-nk1101":  dict(kind="dense", nk=[1101], ties=False),
    "dense-ties":    dict(kind="dense", nk=[32], ties=True),
    "dense-nk17-t2": dict(kind="dense", nk=[17, 9], ties=False),
    "dense-nk17-sink": dict(kind="dense", nk=[17], ties=False, big_sink=True),
    "swa-p255":      dict(kind="swa", nk=[256], pos=[255], ties=False),
    "swa-p1023":     dict(kind="swa", nk=[1024], pos=[1023], ties=False),
    "swa-p1100":     dict(kind="swa", nk=[1024], pos=[1100], ties=False),
    # the 4-token span twin (g_ink_attn_split_swa_span, 80 launches in the live
    # program): one workgroup carries 4 consecutive positions.
    "span-p3":       dict(kind="swa_span", pos=[0, 1, 2, 3], ties=False),
    "span-p1000":    dict(kind="swa_span", pos=[997, 998, 999, 1000], ties=False),
    "span-p1100":    dict(kind="swa_span", pos=[1097, 1098, 1099, 1100],
                          ties=False),
}


def spec_of(name):
    c = dict(CASES[name])
    c["name"] = name
    c["sliding"] = 1 if c["kind"] in ("swa", "swa_span") else 0
    if c["kind"] == "swa":
        c["tokens"] = 1
        c["pos"] = list(c["pos"])
    elif c["kind"] == "swa_span":
        c["tokens"] = 4
        c["pos"] = list(c["pos"])
    else:
        c["tokens"] = len(c["nk"])
        c["pos"] = [n - 1 for n in c["nk"]]
    c["w_low"] = [max(0, p - AO.C_WIN1) if c["sliding"] else 0 for p in c["pos"]]
    c["n_keys"] = [p - w + 1 for p, w in zip(c["pos"], c["w_low"])]
    c["layer"] = 0
    if c["kind"] == "swa_span":
        # the span partition comes from the FIRST token's n_keys (nk_min) and
        # the span's LAST position (n_keys = pos_last - wlo_0 + 1), and every
        # token is then masked to its own range inside the loop.
        base = c["w_low"][0]
        c["nk_min"] = c["n_keys"][0]
        c["nk_all"] = max(c["pos"]) - base + 1
        c["span_plan"] = AO.plan_from(c["nk_min"], c["nk_all"])
        s_eff = c["span_plan"][0]
        c["base"] = base
        c["plan_t"] = [c["span_plan"]] * c["tokens"]
        c["s_eff_t"] = [s_eff] * c["tokens"]
    else:
        c["plan"] = {n: AO.split_plan(n) for n in sorted(set(c["n_keys"]))}
        c["plan_t"] = [c["plan"][n] for n in c["n_keys"]]
        c["s_eff_t"] = [c["plan"][n][0] for n in c["n_keys"]]
    if c["kind"] == "dense":
        c["blocks"] = (max(c["n_keys"]) + 15) // 16
        c["pool"] = c["blocks"] * 16
        c["arena_bytes"] = 2 * c["pool"] * AO.POS_BYTES_FP8
    else:
        c["blocks"] = 1
        c["pool"] = 0
        c["arena_bytes"] = 2 * AO.RING_PLANE_BYTES
    return c


def buf_sizes(c):
    T = c["tokens"]
    return {
        "info": T * 4 * 4,
        "q_in": T * AO.N_QH * 32 * 4 * 4,
        "r_in": T * AO.N_QH * 16 * 4,
        "rel_bias": 1024 * 16 * 4,
        "gate": T * AO.N_QH * 32 * 4 * 4,
        "sinks": T * AO.N_QH * 4,
        "pm": T * AO.N_QH * AO.C_S * 4,
        "pl": T * AO.N_QH * AO.C_S * 4,
        "po": T * AO.N_QH * AO.C_S * 32 * 4 * 4,
        "out": T * 96 * 8 * 4 + T * 96 * 2 * 4,
        "origins": T * 40 + (2 * c["blocks"] * 4 if c["kind"] == "dense" else 0),
        "metadata": 16 + 9 * 4,
        "arena": c["arena_bytes"],
    }


# ------------------------------------------------------------------ fixture
class Rng:
    """splitmix64, so a fixture is reproducible from its seed alone."""

    def __init__(self, seed):
        self.s = seed & ((1 << 64) - 1)

    def next(self):
        self.s = (self.s + 0x9E3779B97F4A7C15) & ((1 << 64) - 1)
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & ((1 << 64) - 1)
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & ((1 << 64) - 1)
        return z ^ (z >> 31)

    def uni(self, lo, hi):
        return lo + (hi - lo) * ((self.next() >> 11) / 9007199254740992.0)


def seed_of(name, buf):
    return (0xA77E0000 + int(hashlib.sha256(("%s:%s" % (name, buf)).encode())
                              .hexdigest()[:8], 16))


def f8_bytes(rng, n):
    """e4m3 bytes decoding to |v| <= 3.75 and never NaN: the exponent field is
    kept in 0..8. An unrestricted byte stream reaches 448 and drives the scores
    to O(10) where the sink dominates and the composed output underflows the Q8
    scale -- a fixture artefact, not a kernel property."""
    codes = [b for b in range(256) if 0 <= ((b >> 3) & 0xF) <= 8]
    out = bytearray(n)
    for i in range(n):
        out[i] = codes[rng.next() % len(codes)]
    return bytes(out)


def f32_bytes(rng, n, lo=-1.0, hi=1.0, dtype=np.float32):
    a = np.empty(n, dtype=dtype)
    for i in range(n):
        a[i] = dtype(rng.uni(lo, hi))
    return a.tobytes()


def gen(c, stage):
    """Write every fixture buffer and both specs into <stage>."""
    os.makedirs(stage, exist_ok=True)
    sz = buf_sizes(c)
    name = c["name"]
    files = {}

    def put(n, data, name_out=None):
        p = os.path.join(stage, (name_out or n) + ".raw")
        with open(p, "wb") as f:
            f.write(data)
        files[name_out or n] = len(data)
        return p

    T = c["tokens"]
    put("info", b"".join(struct.pack("<4i", t, c["pos"][t], 1, 0)
                         for t in range(T)))
    put("q_in", f32_bytes(Rng(seed_of(name, "q")), sz["q_in"] // 4))
    put("r_in", f32_bytes(Rng(seed_of(name, "r")), sz["r_in"] // 4))
    put("gate", f32_bytes(Rng(seed_of(name, "gate")), sz["gate"] // 4, -2.0, 2.0,
                          np.float32))
    lo, hi = (-0.5, 0.5) if not c.get("big_sink") else (5.0, 6.0)
    put("sinks", f32_bytes(Rng(seed_of(name, "sink")), sz["sinks"] // 4, lo, hi,
                           np.float32))
    if c["ties"]:
        # ties case: zero the relative-position term and give every key the
        # same K and V, so every score in a row is identical.
        put("rel_bias", b"\0" * sz["rel_bias"])
    else:
        put("rel_bias", f32_bytes(Rng(seed_of(name, "rb")), sz["rel_bias"] // 4,
                                  -1.5, 1.5, np.float32))

    if c["kind"] == "dense":
        arena = (bytes([0x40]) * sz["arena"] if c["ties"]
                 else f8_bytes(Rng(seed_of(name, "arena")), sz["arena"]))
        map_base = T * 40
        recs = b"".join(struct.pack("<5q", 0, 0, 0, 0,
                                    map_base + t * c["blocks"] * 4) for t in range(T))
        maps = b"".join(struct.pack("<%di" % c["blocks"], *range(c["blocks"]))
                        for _ in range(T))
        put("origins", recs + maps)
    else:
        arena = (bytes([0x00, 0x3C]) * (sz["arena"] // 2) if c["ties"]
                 else f32_bytes(Rng(seed_of(name, "arena")), sz["arena"] // 2,
                                -1.0, 1.0, np.float16))
        put("origins", struct.pack("<5q", 0, 0, 0, 0, 0) * T)
        if c["kind"] == "swa_span":
            # one active span of 4 tokens: length, start, _, row, first, ...
            put("metadata", struct.pack("<4i", 1, 0, 0, 0) +
                struct.pack("<9i", 4, c["pos"][0], 0, 0, 0, 0, 0, 0, 0))
        else:
            put("metadata", struct.pack("<4i", 1, 0, 0, 0) +
                struct.pack("<9i", 1, 0, 0, 0, 0, 0, 0, 0, 0))
    put("arena", arena)

    # pm/pl/po staged as NaN: anything the split never writes stays NaN and the
    # combine must not read it. That is the "empty split" invariant, measured.
    qnan = struct.pack("<I", 0x7FC00000)
    put("pm", qnan * (sz["pm"] // 4))
    put("pl", qnan * (sz["pl"] // 4))
    put("po", qnan * (sz["po"] // 4))

    if c["kind"] == "dense":
        sargs = [T, c["blocks"], c["pool"], c["layer"], c["sliding"],
                 "info", "origins", "q_in", "r_in", "rel_bias", "arena",
                 "pm", "pl", "po"]
        ksplit = SPLIT_DENSE
    elif c["kind"] == "swa":
        sargs = [T, 1, 0, "metadata", "info", "origins", "q_in", "r_in",
                 "rel_bias", "arena", "pm", "pl", "po"]
        ksplit = SPLIT_SWA
    else:
        sargs = [T, 1, 0, "metadata", "origins", "q_in", "r_in", "rel_bias",
                 "arena", "pm", "pl", "po"]
        ksplit = SPLIT_SWA_SPAN
    spec_split = {
        "hsaco": "split.hsaco", "kernel": ksplit,
        "grid": [1 if c["kind"] == "swa_span" else T, 8, AO.C_S],
        "block": [96, 1, 1],
        "args": [_arg(n, sz, {"pm": "rw", "pl": "rw", "po": "rw"}) for n in sargs],
    }
    spec_comb = {
        "hsaco": "combine.hsaco", "kernel": COMBINE,
        "grid": [T, AO.N_QH, 1], "block": [32, 1, 1],
        "args": ([{"type": "index", "value": T},
                  {"type": "index", "value": c["sliding"]}] +
                 [_arg(n, sz, {}) for n in
                  ("info", "pm", "pl", "po", "sinks", "gate")] +
                 [dict(_arg("out", sz, {"out": "output"}, init=0x00))]),
    }
    for fn, spec in (("spec.split.json", spec_split),
                     ("spec.combine.json", spec_comb)):
        with open(os.path.join(stage, fn), "w") as f:
            json.dump(spec, f, indent=2)
            f.write("\n")

    man = {"case": name, "kind": c["kind"], "tokens": T, "pos": c["pos"],
           "w_low": c["w_low"], "n_keys": c["n_keys"],
           "s_eff": c["s_eff_t"],
           "chunk": [c["plan_t"][t][1] for t in range(T)],
           "blocks": c["blocks"], "pool": c["pool"],
           "arena_bytes": c["arena_bytes"],
           "files": {k: {"bytes": v, "sha256": hashlib.sha256(
               open(os.path.join(stage, k + ".raw"), "rb").read()).hexdigest()}
               for k, v in files.items()}}
    if c["kind"] == "dense":
        _s, _c, plan = c["plan"][max(c["n_keys"])]
        maxoff = 0
        for lo, en in plan:
            for kp in range(lo, en):
                koff = AO.kv_offset8(range(c["blocks"]), 0, kp, c["blocks"],
                                     c["layer"] * 2, c["pool"])
                maxoff = max(maxoff, koff + c["pool"] * AO.POS_BYTES_FP8 + 1023)
    else:
        maxoff = (AO.RING_ELEMS - 1) * 2048 + AO.RING_PLANE_BYTES + 2047
    man["max_offset"] = maxoff
    man["margin"] = c["arena_bytes"] - 1 - maxoff
    if man["margin"] < 0:
        raise SystemExit("OUT_OF_BOUNDS %s: %r" % (name, man))
    return man


def _arg(n, sz, roles, init=None):
    if isinstance(n, int):
        return {"type": "index", "value": n}
    d = {"type": "buffer", "role": roles.get(n, "input"), "file": n + ".raw"}
    if d["role"] in ("output", "rw"):
        d["size_bytes"] = sz[n]
    if init is not None:
        d["init"] = init
    return d


# ------------------------------------------------------------------ compile
def compile_kernels(outdir):
    os.makedirs(outdir, exist_ok=True)
    got = {}
    for sym, fn in ((SPLIT_DENSE, "split"), (SPLIT_SWA, "split_swa"),
                    (SPLIT_SWA_SPAN, "split_swa_span"), (COMBINE, "combine")):
        hs = os.path.join(outdir, fn + ".hsaco")
        cmd = [LOOM_COMPILE, PROGRAM, "--target=amdgpu:" + ARCH,
               "--format=amdgpu-hsaco", "--root=@" + sym, "--output=" + hs,
               "--compile-report=details",
               "--compile-report-output=" + hs + ".report.json"]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            raise SystemExit("COMPILE_FAILED %s: %s%s" % (sym, p.stdout, p.stderr))
        got[sym] = {"name": fn, "hsaco": hs, "bytes": os.path.getsize(hs),
                    "sha256": hashlib.sha256(open(hs, "rb").read()).hexdigest(),
                    "seconds": round(time.time() - t0, 2)}
    return got


# ------------------------------------------------------------------ run
def run_stage(run_dir, spec, preset, timeout, log):
    env = dict(os.environ, PRESET=preset,
               HARNESS=os.path.join(QUAL, "guest", "harness-%s" % preset))
    cmd = ["bash", BRIDGE, run_dir, os.path.join(run_dir, spec), str(timeout)]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, env=env,
                       timeout=timeout + 60)
    txt = p.stdout + p.stderr
    with open(os.path.join(run_dir, log), "w") as f:
        f.write("$ PRESET=%s HARNESS=%s bash %s %s %s %s\n"
                % (env["PRESET"], env["HARNESS"], BRIDGE, run_dir,
                   os.path.join(run_dir, spec), timeout))
        f.write(txt)
    return p.returncode, txt, round(time.time() - t0, 2)


# ------------------------------------------------------------------ read back
def rd(path, dtype, count):
    return np.fromfile(path, dtype=dtype, count=count)


def build_rows(c, fixdir):
    """Rows[t][hd] with the exact f32 scores and the V vectors, read back from
    the fixture files the device actually saw (never from memory)."""
    T = c["tokens"]
    sz = buf_sizes(c)
    q = rd(os.path.join(fixdir, "q_in.raw"), np.float32,
           sz["q_in"] // 4).reshape(T, AO.N_QH, 32, 4).reshape(T, AO.N_QH, 128)
    r = rd(os.path.join(fixdir, "r_in.raw"), np.float32,
           sz["r_in"] // 4).reshape(T, AO.N_QH, 16)
    rb = rd(os.path.join(fixdir, "rel_bias.raw"), np.float32,
            sz["rel_bias"] // 4).reshape(1024, 16)
    rows = []
    if c["kind"] == "dense":
        arena = np.fromfile(os.path.join(fixdir, "arena.raw"), dtype=np.uint8)
        org = np.fromfile(os.path.join(fixdir, "origins.raw"), dtype=np.uint8)
        maps = []
        for t in range(T):
            mo = int(np.frombuffer(org[t * 40:(t + 1) * 40], dtype=np.int64)[4])
            maps.append(np.frombuffer(org[mo:mo + c["blocks"] * 4], dtype=np.int32))

        def kvec(t, kh, kp):
            koff = AO.kv_offset8(maps[t], t, kp, c["blocks"], c["layer"] * 2,
                                 c["pool"])
            kb = arena[koff + kh * 128:koff + kh * 128 + 128]
            voff = koff + c["pool"] * AO.POS_BYTES_FP8
            vb = arena[voff + kh * 128:voff + kh * 128 + 128]
            return AO.F8[kb].tolist(), AO.F8[vb].tolist()
    else:
        arena = np.fromfile(os.path.join(fixdir, "arena.raw"), dtype=np.uint16)

        def kvec(t, kh, kp):
            rp = kp % AO.C_RING
            base = rp * 1024                      # f16 elements per ring pos
            k = arena[base + kh * 128:base + kh * 128 + 128].view(np.float16)
            vb = base + AO.RING_PLANE_BYTES // 2
            v = arena[vb + kh * 128:vb + kh * 128 + 128].view(np.float16)
            return k.astype(np.float64).tolist(), v.astype(np.float64).tolist()

    for t in range(T):
        rowt = []
        qq = q[t].astype(np.float64)
        for hd in range(AO.N_QH):
            kh = hd // 3
            s32, v128 = [], []
            for kp in range(c["w_low"][t], c["pos"][t] + 1):
                k128, v = kvec(t, kh, kp)
                v128.append(v)
                dist = c["pos"][t] - kp
                s32.append(AO.score_to_f32(qq[hd].tolist(), k128,
                                           r[t][hd].astype(np.float64).tolist(),
                                           rb[dist].astype(np.float64).tolist()
                                           if dist < AO.C_EXT else None))
            rowt.append(AO.Row(c["w_low"][t], c["pos"][t], s32, v128,
                               base=c.get("base")))
        rows.append(rowt)
    gate = rd(os.path.join(fixdir, "gate.raw"), np.float32,
              sz["gate"] // 4).reshape(T, AO.N_QH, 128).astype(np.float64)
    sinks = rd(os.path.join(fixdir, "sinks.raw"), np.float32,
               sz["sinks"] // 4).reshape(T, AO.N_QH).astype(np.float64)
    return rows, gate, sinks


def read_out(c, rundir):
    """out.raw -> q[t][hd][128] int8 and the stored (scale, qtot) per group."""
    T = c["tokens"]
    raw = np.fromfile(os.path.join(rundir, "out.raw"), dtype=np.uint8)
    q = [[[0] * 128 for _ in range(AO.N_QH)] for _ in range(T)]
    meta = [[[None] * 4 for _ in range(AO.N_QH)] for _ in range(T)]
    for t in range(T):
        base = t * 3072
        mbase = T * 3072 + t * 768
        for hd in range(AO.N_QH):
            for j in range(4):
                off = base + (hd * 4 + j) * 32
                for k in range(8):
                    four = raw[off + k * 4: off + k * 4 + 4]
                    for cc in range(4):
                        b = int(four[cc])
                        q[t][hd][32 * j + 4 * k + cc] = b - 256 if b > 127 else b
                sc, qs = np.frombuffer(
                    raw[mbase + (hd * 4 + j) * 8: mbase + (hd * 4 + j) * 8 + 8],
                    dtype=np.float32)
                meta[t][hd][j] = (float(sc), float(qs))
    return q, meta


# ------------------------------------------------------------------ scoring
def gauss(n, u=2.0 ** -24):
    """gamma_n: the relative bound on n floating-point additions in one format."""
    return n * u / (1.0 - n * u)


class Step:
    def __init__(self, name):
        self.name = name
        self.max_abs = 0.0
        self.at = None
        self.n = 0
        self.n_exact = 0
        self.bound = 0.0
        self.over = []
        self.max_rel_m = 0.0     # max rel over elements with |oracle| >= 0.1*ref
        self.ref = 0.0
        self.first_diff = None   # first element that differs at all

    def add(self, got, exp, idx, bound, ref=None):
        d = abs(got - exp)
        self.n += 1
        if d == 0.0:
            self.n_exact += 1
        if d > 0.0 and self.first_diff is None:
            self.first_diff = {"idx": list(idx), "device": got, "oracle": exp,
                               "abs": d}
        if ref:
            self.ref = max(self.ref, ref)
            if abs(exp) >= 0.1 * ref and d / abs(exp) > self.max_rel_m:
                self.max_rel_m = d / abs(exp)
        if d > self.max_abs:
            self.max_abs = d
            self.at = {"idx": list(idx), "device": got, "oracle": exp}
        if bound > self.bound:
            self.bound = bound
        if d > bound and len(self.over) < 8:
            self.over.append({"idx": list(idx), "device": got, "oracle": exp,
                              "abs": d, "bound": bound})

    def verdict(self):
        return "REFUSE" if self.over else "ACCEPT"

    def row(self):
        return {"step": self.name, "n": self.n, "n_exact": self.n_exact,
                "max_abs": self.max_abs, "max_rel": (
                    self.max_abs / abs(self.at["oracle"])
                    if self.at and self.at["oracle"] else self.max_abs),
                "bound": self.bound, "verdict": self.verdict(),
                "ref": self.ref, "max_rel_meaningful": self.max_rel_m,
                "max_abs_over_ref": (self.max_abs / self.ref if self.ref else None),
                "first_diff": self.first_diff,
                "max_at": self.at, "over_bound": self.over}


def score(c, fixdir, rundir, mutation=None, ctx=None):
    """Score one run. `mutation` names a negative control (see MUTATIONS)."""
    m = MUTATIONS[mutation]
    if ctx is None:
        ctx = {}
    if not ctx.get("rows"):
        ctx["rows"], ctx["gate"], ctx["sinks"] = build_rows(c, fixdir)
    rows, gate, sinks = ctx["rows"], ctx["gate"], ctx["sinks"]
    T = c["tokens"]
    sz = buf_sizes(c)
    pm_d = rd(os.path.join(rundir, "pm.raw"), np.float32,
              sz["pm"] // 4).reshape(T, AO.N_QH, AO.C_S)
    pl_d = rd(os.path.join(rundir, "pl.raw"), np.float32,
              sz["pl"] // 4).reshape(T, AO.N_QH, AO.C_S)
    po_d = rd(os.path.join(rundir, "po.raw"), np.float32,
              sz["po"] // 4).reshape(T, AO.N_QH, AO.C_S, 128)
    q_d, meta_d = read_out(c, rundir)

    # ---- SPLIT: device partials vs the oracle's
    # the span kernels need the span's own partition; the t==1 kernels derive
    # theirs per row. The stride control is applied inside whichever applies.
    if c["kind"] == "swa_span":
        plans = ([AO.plan_from(c["nk_min"], c["nk_all"], transpose_stride=True)]
                 * T if m.get("transpose_stride") else c["plan_t"])
        _st = {"drop_max_rescale": m.get("drop_max_rescale", False)}
    else:
        plans = None
        _st = {k: v for k, v in m.items()
               if k in ("drop_max_rescale", "transpose_stride")}
    pm_o, pl_o, po_o = AO.split_reference(rows, plans=plans, **_st)
    s_m, s_l, s_a = Step("SPLIT_MAX"), Step("SPLIT_SUM"), Step("SPLIT_ACC")
    untouched, written_neginf = 0, 0
    for t in range(T):
        nk = c["n_keys"][t]
        s_eff = c["s_eff_t"][t]
        for hd in range(AO.N_QH):
            # the score-error bound: 144 products + 143 adds in f32, scaled by
            # this row's own magnitude (n_k terms of |q.k| are all of one size)
            sb = 4.0 * gauss(144) * max(
                1.0, max(abs(x) for x in rows[t][hd].s32))
            for sp in range(AO.C_S):
                if sp >= s_eff:
                    if np.isnan(pm_d[t][hd][sp]):
                        untouched += 1
                    elif float(pm_d[t][hd][sp]) == AO.NEG_INF:
                        written_neginf += 1
                    continue
                idx = (t, hd, sp)
                s_m.add(float(pm_d[t][hd][sp]), pm_o[t][hd][sp], idx, sb)
                ls = max(1.0, abs(pl_o[t][hd][sp]))
                s_l.add(float(pl_d[t][hd][sp]), pl_o[t][hd][sp], idx,
                        4.0 * gauss(nk) * ls)
                ob = 4.0 * gauss(nk) * max(1e-30, max(abs(x)
                                                      for x in po_o[t][hd][sp]))
                for i in range(128):
                    s_a.add(float(po_d[t][hd][sp][i]), po_o[t][hd][sp][i],
                            (t, hd, sp, i), ob)

    # ---- COMBINE (oracle combine on the DEVICE's partials) and COMPOSE
    s_c, s_q = Step("COMBINE_out"), Step("COMBINE_scale")
    s_ss = Step("COMPOSE_single_shot")
    s_id = Step("COMPOSE_identity_oracle_only")   # partials rounded to f32
    s_ix = Step("COMPOSE_identity_exact")         # no rounding at all
    pm_x, pl_x, po_x = AO.split_reference(
        rows, round_partials=False,
        plans=c["plan_t"] if c["kind"] == "swa_span" else None)
    per_hd = []
    for t in range(T):
        nk = c["n_keys"][t]
        s_eff = c["s_eff_t"][t]
        for hd in range(AO.N_QH):
            sink = float(sinks[t][hd])
            g128 = gate[t][hd].tolist()
            pmt = [float(x) for x in pm_d[t][hd]]
            plt = [float(x) for x in pl_d[t][hd]]
            pot = [[float(x) for x in po_d[t][hd][sp]] for sp in range(AO.C_S)]
            _, r_dev = AO.combine_reference(pmt, plt, pot, sink, g128, s_eff)
            amax = max(abs(x) for x in r_dev)
            qo, do = AO.quantise(r_dev)
            # device out, dequantised with the device's own stored scale. The
            # quantisation step is per 8-lane group (32 dims), so the tolerance
            # is too -- a head-wide tolerance hides a small group's LSB.
            for j in range(4):
                lo, hi = 32 * j, 32 * j + 32
                amax_j = max(abs(x) for x in r_dev[lo:hi])
                dq_j = AO.f32(amax_j / AO.f32(127.0)) if amax_j > 0 else 0.0
                atol = (dq_j / 2.0 + amax_j * 2.0 ** -11
                        + 4.0 * gauss(nk) * amax_j)
                for i in range(lo, hi):
                    s_c.add(q_d[t][hd][i] * meta_d[t][hd][j][0], r_dev[i],
                            (t, hd, i), atol, ref=amax_j)
                s_q.add(meta_d[t][hd][j][0], do[j][1], (t, hd, j), dq_j * 2.0 ** -10)
            # the single-shot reference: one softmax over all of this row's keys
            r_ss = AO.single_shot_reference(rows[t][hd], sink, g128,
                                            omit_sink=m.get("omit_sink", False))
            amax_ss = max(abs(x) for x in r_ss)
            # the composed output as the device actually wrote it: its int8
            # codes against its own f16 scale, per 8-lane group
            res_dev = dequant_device(q_d[t][hd], meta_d[t][hd])
            for j in range(4):
                lo, hi = 32 * j, 32 * j + 32
                amax_j = max(abs(x) for x in r_ss[lo:hi])
                dq_j = AO.f32(amax_j / AO.f32(127.0)) if amax_j > 0 else 0.0
                atol_ss = (dq_j / 2.0 + amax_j * 2.0 ** -11
                           + 4.0 * gauss(nk) * amax_j)
                for i in range(lo, hi):
                    s_ss.add(res_dev[i], r_ss[i], (t, hd, i), atol_ss,
                             ref=amax_j)
            # the identity, with no device in it at all. Two arms: partials
            # rounded to f32 (what the device is handed) and exact.
            _, r_oc = AO.combine_reference(pm_o[t][hd], pl_o[t][hd], po_o[t][hd],
                                           sink, g128, s_eff)
            _, r_ox = AO.combine_reference(pm_x[t][hd], pl_x[t][hd], po_x[t][hd],
                                           sink, g128, s_eff)
            for i in range(128):
                s_id.add(r_oc[i], r_ss[i], (t, hd, i), 16.0 * 2.0 ** -24 * amax_ss)
                s_ix.add(r_ox[i], r_ss[i], (t, hd, i),
                         4.0 * gauss(max(nk, 16), 2.0 ** -53) * max(amax_ss, 1e-30))
            per_hd.append({"t": t, "hd": hd, "s_eff": s_eff, "n_keys": nk,
                           "amax": amax, "quantum": amax / 127.0,
                           "compose_max_abs": max(abs(a - b) for a, b in
                                                  zip(res_dev, r_ss)),
                           "q8_differ": sum(1 for i in range(128)
                                            if q_d[t][hd][i] != qo[i])})
    # ---- fixture quality: is the fixture able to distinguish anything?
    fx = {"rows_with_2plus_split_max": 0, "empty_splits": 0,
          "empty_split_stored_neg_inf": 0, "inactive_rows": 0,
          "inactive_untouched_nan": untouched,
          "inactive_written_neg_inf": written_neginf}
    fx["inactive_rows"] = sum(AO.C_S - c["s_eff_t"][t]
                              for t in range(T)) * AO.N_QH
    ds, sp_ = [], []
    for t in range(T):
        nk = c["n_keys"][t]
        s_eff, chunk, plan = c["plan_t"][t]
        for hd in range(AO.N_QH):
            sc = rows[t][hd].s32
            ds.append(len(set(sc)))
            pms = [pm_o[t][hd][sp] for sp in range(s_eff) if pm_o[t][hd][sp] > -1e37]
            if pms:
                sp_.append(max(pms) - min(pms))
                if len(set(pms)) > 1:
                    fx["rows_with_2plus_split_max"] += 1
            for sp, (lo, en) in enumerate(plan):
                if lo >= en:                       # an empty split
                    fx["empty_splits"] += 1
                    if float(pm_d[t][hd][sp]) == AO.NEG_INF and \
                            float(pl_d[t][hd][sp]) == 0.0:
                        fx["empty_split_stored_neg_inf"] += 1
    fx["distinct_scores_min"] = min(ds) if ds else 0
    fx["distinct_scores_max"] = max(ds) if ds else 0
    fx["split_max_spread_min"] = min(sp_) if sp_ else 0.0
    fx["split_max_spread_max"] = max(sp_) if sp_ else 0.0
    fx["rows_total"] = AO.N_QH * T
    steps = [s_m, s_l, s_a, s_c, s_q, s_ss, s_id, s_ix]
    return {
        "case": c["name"], "mutation": mutation,
        "untouched_inactive": untouched,
        "inactive_written_neg_inf": written_neginf,
        "fixture": fx,
        "steps": [s.row() for s in steps],
        "verdict": "REFUSE" if any(s.verdict() == "REFUSE" for s in steps)
                   else "ACCEPT",
        "first_failing_step": next((s.name for s in steps
                                    if s.verdict() == "REFUSE"), None),
        "q8_differ": sum(p["q8_differ"] for p in per_hd),
        "q8_total": 128 * AO.N_QH * T,
        "per_hd": per_hd,
    }


def dequant_device(q128, meta):
    """The device's out buffer, dequantised with the device's own stored scale."""
    out = []
    for j in range(4):
        for i in range(32 * j, 32 * j + 32):
            out.append(q128[i] * meta[j][0])
    return out


def table_row(r):
    st = {s["step"]: s for s in r["steps"]}
    return {"case": r["case"], "verdict": r["verdict"],
            "first_failing_step": r["first_failing_step"],
            "SPLIT_MAX": st["SPLIT_MAX"]["max_abs"],
            "SPLIT_SUM": st["SPLIT_SUM"]["max_abs"],
            "SPLIT_ACC": st["SPLIT_ACC"]["max_abs"],
            "COMBINE_out": st["COMBINE_out"]["max_abs"],
            "COMPOSE_max_abs": st["COMPOSE_single_shot"]["max_abs"],
            "COMPOSE_max_abs_over_amax":
                st["COMPOSE_single_shot"]["max_abs_over_ref"],
            "COMPOSE_max_rel_meaningful":
                st["COMPOSE_single_shot"]["max_rel_meaningful"],
            "IDENTITY_f32_max_abs": st["COMPOSE_identity_oracle_only"]["max_abs"],
            "IDENTITY_exact_max_abs": st["COMPOSE_identity_exact"]["max_abs"],
            "COMPOSE_first_diff": st["COMPOSE_single_shot"]["first_diff"],
            "q8_differ": r["q8_differ"], "q8_total": r["q8_total"],
            "untouched_inactive": r["untouched_inactive"]}


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--controls", action="store_true")
    ap.add_argument("--no-run", action="store_true")
    ap.add_argument("--rundir", default=RUNDIR_DEFAULT)
    ap.add_argument("--out", default=os.path.join(HERE, "runs"))
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--preset", default=PRESET)
    a = ap.parse_args(argv)

    if a.list:
        for n in CASES:
            c = spec_of(n)
            print("%-16s %-8s tokens=%d pos=%s n_keys=%s s_eff=%s chunk=%s" % (
                n, c["kind"], c["tokens"], c["pos"], c["n_keys"],
                c["s_eff_t"], [c["plan_t"][t][1] for t in range(c["tokens"])]))
        return 0

    names = list(CASES) if a.all else [a.case]
    if names == [None]:
        ap.error("--case NAME or --all")
    prog_sha = hashlib.sha256(open(PROGRAM, "rb").read()).hexdigest()
    if prog_sha != PROGRAM_SHA:
        raise SystemExit("PROGRAM_SHA %s != pinned %s" % (prog_sha, PROGRAM_SHA))
    hsa = compile_kernels(os.path.join(a.rundir, "compile"))
    os.makedirs(a.out, exist_ok=True)

    summary, ctl_summary = [], []
    for name in names:
        c = spec_of(name)
        wd = os.path.join(a.rundir, name)
        if a.no_run:
            # re-score what is on disk; do not destroy the run it is scoring
            if not os.path.isdir(os.path.join(wd, "combine")):
                raise SystemExit("NO_RUN_DIR %s" % wd)
        else:
            shutil.rmtree(wd, ignore_errors=True)
        stage = os.path.join(wd, "stage")
        man = gen(c, stage)
        man["program_sha256"] = prog_sha
        man["hsaco"] = {k: {"name": v["name"], "sha256_v16": v["sha256"][:16],
                            "bytes": v["bytes"]} for k, v in hsa.items()}

        split_run = os.path.join(wd, "split")
        comb_run = os.path.join(wd, "combine")
        if not a.no_run:
            os.makedirs(split_run, exist_ok=True)
            os.makedirs(comb_run, exist_ok=True)
            # split dispatch
            sym = {"dense": SPLIT_DENSE, "swa": SPLIT_SWA,
                   "swa_span": SPLIT_SWA_SPAN}[c["kind"]]
            shutil.copy(hsa[sym]["hsaco"],
                        os.path.join(split_run, "split.hsaco"))
            for b in ("info", "q_in", "r_in", "rel_bias", "arena", "pm", "pl",
                      "po") + (("origins",) if c["kind"] == "dense"
                               else ("metadata", "origins")):
                shutil.copy(os.path.join(stage, b + ".raw"),
                            os.path.join(split_run, b + ".raw"))
            shutil.copy(os.path.join(stage, "spec.split.json"),
                        os.path.join(split_run, "spec.split.json"))
            rc, txt, secs = run_stage(split_run, "spec.split.json", a.preset,
                                      a.timeout, ".run.log")
            man.setdefault("runs", {})["split"] = {"rc": rc, "seconds": secs}
            if rc != 0:
                print("RUN_FAILED %s/split rc=%d\n%s" % (name, rc, txt))
                return 2
            # combine dispatch, fed the split's writeback
            shutil.copy(hsa[COMBINE]["hsaco"],
                        os.path.join(comb_run, "combine.hsaco"))
            for b in ("info", "sinks", "gate"):
                shutil.copy(os.path.join(stage, b + ".raw"),
                            os.path.join(comb_run, b + ".raw"))
            for b in ("pm", "pl", "po"):
                shutil.copy(os.path.join(split_run, b + ".raw"),
                            os.path.join(comb_run, b + ".raw"))
            shutil.copy(os.path.join(stage, "spec.combine.json"),
                        os.path.join(comb_run, "spec.combine.json"))
            rc, txt, secs = run_stage(comb_run, "spec.combine.json", a.preset,
                                      a.timeout, ".run.log")
            man.setdefault("runs", {})["combine"] = {"rc": rc, "seconds": secs}
            if rc != 0:
                print("RUN_FAILED %s/combine rc=%d\n%s" % (name, rc, txt))
                return 2

        ctx = {}
        r = score(c, stage, comb_run, None, ctx)
        r["manifest"] = man
        r["out_sha256"] = hashlib.sha256(
            open(os.path.join(comb_run, "out.raw"), "rb").read()).hexdigest()
        if a.controls:
            r["controls"] = []
            # --- device-arm control: one int8 perturbed in the composed output.
            # Shows the composed metric can fail, i.e. it is not inverted (the
            # REPORT3 lesson) and that a correct arm scores at the Q8 floor.
            pd_ = os.path.join(wd, "combine_pert_out")
            shutil.rmtree(pd_, ignore_errors=True)
            shutil.copytree(comb_run, pd_)
            ob = bytearray(open(os.path.join(pd_, "out.raw"), "rb").read())
            ob[0] = (ob[0] + 1) & 0xFF if ob[0] < 0x7F else (ob[0] - 1)
            open(os.path.join(pd_, "out.raw"), "wb").write(bytes(ob))
            rc_ = score(c, stage, pd_, None, ctx)
            r["controls"].append({
                "mutation": "device-out-1byte", "verdict": rc_["verdict"],
                "first_failing_step": rc_["first_failing_step"],
                "steps": [{"step": x["step"], "verdict": x["verdict"],
                           "max_abs": x["max_abs"], "bound": x["bound"]}
                          for x in rc_["steps"]]})
            ctl_summary.append({"case": name, "mutation": "device-out-1byte",
                                "verdict": rc_["verdict"],
                                "first_failing_step": rc_["first_failing_step"]})
            # --- device-arm non-vacuity: perturb q, re-run the whole chain, and
            # require the output to move AND the new run to ACCEPT.
            if not a.no_run:
                qd = os.path.join(wd, "qpert")
                shutil.rmtree(qd, ignore_errors=True)
                for sub in ("stage", "split", "combine"):
                    shutil.copytree(os.path.join(wd, sub),
                                    os.path.join(qd, sub))
                qp = os.path.join(qd, "stage", "q_in.raw")
                qa = np.fromfile(qp, dtype=np.float32)
                qa[::7] = (qa[::7].astype(np.float64) * 1.05).astype(np.float32)
                qa.astype(np.float32).tofile(qp)
                for sub in ("split", "combine"):
                    shutil.copy(qp, os.path.join(qd, sub, "q_in.raw"))
                rc2, _t, _s = run_stage(os.path.join(qd, "split"),
                                        "spec.split.json", a.preset, a.timeout,
                                        ".run.log")
                if rc2 != 0:
                    raise SystemExit("Q-PERTURB split failed rc=%d" % rc2)
                for b in ("pm", "pl", "po"):
                    shutil.copy(os.path.join(qd, "split", b + ".raw"),
                                os.path.join(qd, "combine", b + ".raw"))
                rc2, _t, _s = run_stage(os.path.join(qd, "combine"),
                                        "spec.combine.json", a.preset, a.timeout,
                                        ".run.log")
                if rc2 != 0:
                    raise SystemExit("Q-PERTURB combine failed rc=%d" % rc2)
                rq = score(c, os.path.join(qd, "stage"),
                           os.path.join(qd, "combine"), None)
                same = (hashlib.sha256(open(os.path.join(qd, "combine",
                                                         "out.raw"),
                                            "rb").read()).hexdigest()
                        == r["out_sha256"])
                r["controls"].append({
                    "mutation": "device-q-x1.05 (rerun both stages)",
                    "verdict": rq["verdict"],
                    "first_failing_step": rq["first_failing_step"],
                    "out_sha_unchanged": same,
                    "steps": [{"step": x["step"], "verdict": x["verdict"],
                               "max_abs": x["max_abs"], "bound": x["bound"]}
                              for x in rq["steps"]]})
                ctl_summary.append({"case": name, "mutation": "device-q-x1.05",
                                    "verdict": rq["verdict"],
                                    "first_failing_step": rq["first_failing_step"],
                                    "out_sha_unchanged": same})
            for mut in ("drop-max-rescale", "split-stride", "omit-sink"):
                rc_ = score(c, stage, comb_run, mut, ctx)
                r["controls"].append({
                    "mutation": mut, "verdict": rc_["verdict"],
                    "first_failing_step": rc_["first_failing_step"],
                    "steps": [{"step": s["step"], "verdict": s["verdict"],
                               "max_abs": s["max_abs"], "bound": s["bound"]}
                              for s in rc_["steps"]]})
                ctl_summary.append({
                    "case": name, "mutation": mut, "verdict": rc_["verdict"],
                    "first_failing_step": rc_["first_failing_step"]})
        with open(os.path.join(a.out, name + ".json"), "w") as f:
            json.dump(r, f, indent=2)
            f.write("\n")
        row = table_row(r)
        summary.append(row)
        print(json.dumps(row))
        if a.controls:
            for blk in r["controls"]:
                print("   %-30s -> %-8s first failing step: %s  %s" % (
                    blk["mutation"], blk["verdict"], blk["first_failing_step"],
                    " ".join("%s=%s" % (x["step"], x["verdict"])
                             for x in blk["steps"])))
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    if ctl_summary:
        with open(os.path.join(a.out, "controls.json"), "w") as f:
            json.dump(ctl_summary, f, indent=2)
            f.write("\n")
    bad = [s for s in summary if s["verdict"] != "ACCEPT"]
    print("attn_chain: %d case(s), %d ACCEPT, %d REFUSE" % (
        len(summary), len(summary) - len(bad), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())