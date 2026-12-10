#!/usr/bin/env python3
"""loop-ctrl-par (L2): bridge census + L1 matrix for one T.

Usage: run_matrix.py <T> <group>
  group: main   -> S1 S2 S3 F1 CAT P1 P2 P2zr
         nc1    -> S2b P1b S3b P2b   (w_down byte flip)
         nc2    -> S1c S2c P1c S3c P2c (pure cur, no zeroed block)

Outputs: $D/work/runs/t<T>/{<stage>.counters.json, <stage>.ticks.json, shared/<file>.raw}
One bridge run per stage; counters extracted immediately (cross-lane guard:
extract fails if the kernel name is absent from the log).
"""
import json
import os
import random
import shutil
import struct
import subprocess
import sys

T = int(sys.argv[1])
GROUP = sys.argv[2] if len(sys.argv) > 2 else "main"

D = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # campaign dir
RUNS = os.path.join(D, "work", "runs", f"t{T}")
SH = os.path.join(RUNS, "shared")
os.makedirs(SH, exist_ok=True)
QUAL = "/home/austinsr/rocjitsu-venus"
HARNESS = f"{QUAL}/guest/harness-gfx1151"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
EXTRACT = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py"
COMP = os.path.join(D, "work", "compile")
H_BASE = "base-gfx1151.hsaco"
H_FUS = "fused-gfx1151.hsaco"
H_PAR = "par-gfx1151.hsaco"

K_CAT = "g_ink_concat_rms"
K_MV1 = "g_mv_bf16_k4608_r1"
K_MV4 = "g_mv_bf16_k4608_t4_r1"
K_AP = "g_ink_ctrl_apply"
K_FUS = "g_ink_ctrl_fused"
K_PAR = "g_ink_ctrl_par"
K_PCAT = "g_ink_ctrl_par_cat"

W_DOWN = 64 * 4608 * 2
CUR_B = T * 2304 * 4
CAT_B = T * 4608 * 4
Z_B = T * 64 * 4
OUT_B = T * 2304 * 4

# ---- inputs: identical to L3 run_chain.py generator (seed 20261210+T;
# main zeros bytes 16..32 of cur token 0 - the rms eps-guard path) ----
rng = random.Random(20261210 + T)

def f32(n, lo=-2.0, hi=2.0):
    return struct.pack(f"<{n}f", *[rng.uniform(lo, hi) for _ in range(n)])

def bf16(n, lo=-0.08, hi=0.08):
    out = bytearray()
    for _ in range(n):
        v = rng.uniform(lo, hi)
        bits = struct.unpack(">I", struct.pack(">f", v))[0] & 0xFFFF0000
        out += struct.pack("<H", bits >> 16)
    return bytes(out)

def gen_inputs(tag):
    d = os.path.join(RUNS, f"in-{tag}")
    os.makedirs(d, exist_ok=True)
    cur = f32(T * 2304)
    if tag == "":
        cur = cur[:16] + b"\x00" * 16 + cur[32:]
    msg = f32(2 * T * 2304)
    wd = bf16(64 * 4608)
    wg = bf16(2304 * 64)
    wf = bf16(2304 * 64)
    for name, data in (("cur", cur), ("msg", msg), ("w_down", wd),
                       ("w_gain", wg), ("w_forget", wf)):
        with open(os.path.join(d, name + ".raw"), "wb") as f:
            f.write(data)
    return d

def spec(stage, kernel, grid, block, args, hsaco):
    s = {"hsaco": hsaco, "kernel": kernel, "grid": grid, "block": block, "args": args}
    p = os.path.join(RUNS, stage + ".spec.json")
    json.dump(s, open(p, "w"), indent=1)
    return p

def ix(v):
    return {"type": "index", "value": v}

def buf(role, name, size=None, init=None, srcdir=None):
    b = {"type": "buffer", "name": name, "role": role, "file": name + ".raw"}
    if size is not None:
        b["size_bytes"] = size
    if init is not None:
        b["init"] = init
    return b

def ticks_for(logdir, kernel):
    path = os.path.join(logdir, "tick-span.log")
    if not os.path.exists(path):
        return None
    recs = [json.loads(l) for l in open(path) if l.strip()]
    mine = [r for r in recs if r.get("kernel_name") == kernel and "simulated_ticks" in r]
    if not mine:
        return None
    r = mine[-1]
    return {k: r.get(k) for k in ("kernel_name", "grid", "workgroups", "start_tick",
                                  "end_tick", "simulated_ticks",
                                  "wg_span_min", "wg_span_max", "wg_span_mean")}

def run_stage(stage, kernel, hsaco_name, grid, block, args, invariants):
    """One bridge run. args/grid/block are recorded in the spec for reference."""
    if os.path.exists(os.path.join(RUNS, stage + ".counters.json")) and \
       os.path.exists(os.path.join(RUNS, stage + ".ticks.json")):
        print(f"stage {stage}: cached, skip")
        return
    wd = os.path.join(RUNS, stage)
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    sp = json.load(open(os.path.join(RUNS, stage + ".spec.json")))
    shutil.copy(os.path.join(RUNS, stage + ".spec.json"), os.path.join(wd, "spec.json"))
    # stage workdir needs every input file referenced by the spec
    for a in sp["args"]:
        if a["type"] == "buffer" and a["role"] != "output":
            shutil.copy(os.path.join(SH, a["file"]), os.path.join(wd, a["file"]))
    shutil.copy(os.path.join(COMP, hsaco_name), os.path.join(wd, hsaco_name))
    env = dict(os.environ, PRESET="gfx1151", HARNESS=HARNESS)
    last = None
    for attempt in (1, 2, 3):
        p = subprocess.run(["bash", BRIDGE, wd, os.path.join(wd, "spec.json"), "1800"],
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=1900)
        if p.returncode == 0:
            break
        last = p
        if p.returncode == 75:
            print(f"stage {stage}: rc=75 (bridge lock held elsewhere), attempt {attempt}")
            continue
        print(f"STAGE {stage} FAILED rc={p.returncode}\n{p.stdout.decode()[-3000:]}", file=sys.stderr)
        sys.exit(1)
    else:
        print(f"STAGE {stage} FAILED after 3 attempts (lock)\n{last.stdout.decode()[-3000:]}", file=sys.stderr)
        sys.exit(1)
    po = os.path.join(RUNS, stage + ".plugin-out")
    shutil.rmtree(po, ignore_errors=True)
    shutil.copytree(f"{QUAL}/guest/plugin-out", po)
    r = subprocess.run([sys.executable, EXTRACT, po, kernel], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"counter extract failed for {kernel} (stage {stage}): {r.stderr}", file=sys.stderr)
        sys.exit(1)
    json.dump(json.loads(r.stdout), open(os.path.join(RUNS, stage + ".counters.json"), "w"), indent=1)
    tk = ticks_for(po, kernel)
    json.dump(tk, open(os.path.join(RUNS, stage + ".ticks.json"), "w"), indent=1)
    # copy output buffers back to shared
    for a in sp["args"]:
        if a["type"] == "buffer" and a["role"] in ("output", "rw"):
            src = os.path.join(wd, a["file"])
            if os.path.exists(src):
                shutil.copy(src, os.path.join(SH, a["file"]))
    print(f"stage {stage}: done")

def mv_kernel():
    return (K_MV1, 1) if T == 1 else (K_MV4, 4)

IN = gen_inputs("")
IN1 = gen_inputs("nc1") if GROUP == "nc1" else None
IN2 = gen_inputs("nc2") if GROUP == "nc2" else None

# NC1: flip one w_down byte (same position as L3: 12345)
if GROUP == "nc1":
    wd = bytearray(open(os.path.join(IN, "w_down.raw"), "rb").read())
    wd[12345 % len(wd)] ^= 0x40
    with open(os.path.join(IN1, "w_down.raw"), "wb") as f:
        f.write(bytes(wd))
    for n in ("cur", "msg", "w_gain", "w_forget"):
        shutil.copy(os.path.join(IN, n + ".raw"), os.path.join(IN1, n + ".raw"))

if GROUP == "main":
    # seed shared inputs
    for n in ("cur", "msg", "w_down", "w_gain", "w_forget"):
        shutil.copy(os.path.join(IN, n + ".raw"), os.path.join(SH, n + ".raw"))
    # S1 concat_rms (base)
    spec("S1", K_CAT, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"),
          buf("output", "cat_ref", CAT_B, init=0)], H_BASE)
    run_stage("S1", K_CAT, H_BASE, [T, 1, 1], [256, 1, 1], None, None)
    # S2 mv (base)
    k2, tg = mv_kernel()
    spec("S2", k2, [-( -T // tg), 64, 1], [160, 1, 1],
         [ix(64), ix(T), ix(0),
          buf("input", "cat_ref"), buf("input", "w_down"),
          buf("output", "z_ref", Z_B, init=0)], H_BASE)
    run_stage("S2", k2, H_BASE, [-( -T // tg), 64, 1], [160, 1, 1], None, None)
    # S3 apply (base)
    spec("S3", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_ref"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_ref", OUT_B, init=0)], H_BASE)
    run_stage("S3", K_AP, H_BASE, [T, 36, 1], [64, 1, 1], None, None)
    # F1 bit-identical fusion (L3)
    spec("F1", K_FUS, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_fused", OUT_B, init=0)], H_FUS)
    run_stage("F1", K_FUS, H_FUS, [T, 1, 1], [256, 1, 1], None, None)
    # CAT: rms verbatim in the par module (L1 G1 kernel)
    spec("CAT", K_PCAT, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"),
          buf("output", "cat_par", CAT_B, init=0)], H_PAR)
    run_stage("CAT", K_PCAT, H_PAR, [T, 1, 1], [256, 1, 1], None, None)
    # P1: parallel fusion down (K1)
    spec("P1", K_PAR, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
          buf("output", "z_par", Z_B, init=0)], H_PAR)
    run_stage("P1", K_PAR, H_PAR, [T, 1, 1], [256, 1, 1], None, None)
    # P2: apply (K2, verbatim S3) on z_par
    spec("P2", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_par"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_par", OUT_B, init=0)], H_PAR)
    run_stage("P2", K_AP, H_PAR, [T, 36, 1], [64, 1, 1], None, None)
    # P2zr: apply (K2) on z_ref  (L1 G2)
    spec("P2zr", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_ref"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_p2zr", OUT_B, init=0)], H_PAR)
    run_stage("P2zr", K_AP, H_PAR, [T, 36, 1], [64, 1, 1], None, None)

elif GROUP == "nc1":
    for n in ("cur", "msg", "w_gain", "w_forget"):
        shutil.copy(os.path.join(IN1, n + ".raw"), os.path.join(SH, n + ".raw"))
    shutil.copy(os.path.join(IN1, "w_down.raw"), os.path.join(SH, "w_down.raw"))
    k2, tg = mv_kernel()
    spec("S2b", k2, [-( -T // tg), 64, 1], [160, 1, 1],
         [ix(64), ix(T), ix(0),
          buf("input", "cat_ref"), buf("input", "w_down"),
          buf("output", "z_ref_nc1", Z_B, init=0)], H_BASE)
    run_stage("S2b", k2, H_BASE, [-( -T // tg), 64, 1], [160, 1, 1], None, None)
    spec("P1b", K_PAR, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
          buf("output", "z_par_nc1", Z_B, init=0)], H_PAR)
    run_stage("P1b", K_PAR, H_PAR, [T, 1, 1], [256, 1, 1], None, None)
    spec("S3b", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_ref_nc1"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_ref_nc1", OUT_B, init=0)], H_BASE)
    run_stage("S3b", K_AP, H_BASE, [T, 36, 1], [64, 1, 1], None, None)
    spec("P2b", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_par_nc1"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_par_nc1", OUT_B, init=0)], H_PAR)
    run_stage("P2b", K_AP, H_PAR, [T, 36, 1], [64, 1, 1], None, None)

elif GROUP == "nc2":
    for n in ("cur", "msg", "w_down", "w_gain", "w_forget"):
        shutil.copy(os.path.join(IN2, n + ".raw"), os.path.join(SH, n + ".raw"))
    spec("S1c", K_CAT, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"),
          buf("output", "cat_ref_nc2", CAT_B, init=0)], H_BASE)
    run_stage("S1c", K_CAT, H_BASE, [T, 1, 1], [256, 1, 1], None, None)
    k2, tg = mv_kernel()
    spec("S2c", k2, [-( -T // tg), 64, 1], [160, 1, 1],
         [ix(64), ix(T), ix(0),
          buf("input", "cat_ref_nc2"), buf("input", "w_down"),
          buf("output", "z_ref_nc2", Z_B, init=0)], H_BASE)
    run_stage("S2c", k2, H_BASE, [-( -T // tg), 64, 1], [160, 1, 1], None, None)
    spec("P1c", K_PAR, [T, 1, 1], [256, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
          buf("output", "z_par_nc2", Z_B, init=0)], H_PAR)
    run_stage("P1c", K_PAR, H_PAR, [T, 1, 1], [256, 1, 1], None, None)
    spec("S3c", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_ref_nc2"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_ref_nc2", OUT_B, init=0)], H_BASE)
    run_stage("S3c", K_AP, H_BASE, [T, 36, 1], [64, 1, 1], None, None)
    spec("P2c", K_AP, [T, 36, 1], [64, 1, 1],
         [ix(T), ix(1), ix(0), ix(2), ix(0),
          buf("input", "cur"), buf("input", "msg"), buf("input", "z_par_nc2"),
          buf("input", "w_gain"), buf("input", "w_forget"),
          buf("output", "out_par_nc2", OUT_B, init=0)], H_PAR)
    run_stage("P2c", K_AP, H_PAR, [T, 36, 1], [64, 1, 1], None, None)

else:
    print("unknown group", file=sys.stderr)
    sys.exit(64)

print(f"group {GROUP} T={T}: done")
