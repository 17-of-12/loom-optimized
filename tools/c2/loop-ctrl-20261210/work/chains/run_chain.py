#!/usr/bin/env python3
"""L1 chain for the loop_ctrl fusion: base chain vs fused kernel on the emulator.

Base chain (per plane, t < 64):
  S1 g_ink_concat_rms        -> cat
  S2 g_mv_bf16_k4608_r1 (t==1) | g_mv_bf16_k4608_t4_r1 (1<t<64) -> z
  S3 g_ink_ctrl_apply        -> out_ref
Fused:
  F1 g_ink_ctrl_fused        -> out_fused

Gate: out_ref == out_fused byte-exact. Negative controls:
  NC1 fused with one w_down byte flipped      -> must differ
  NC2 fused with pairwise (non-sequential) 5-partial combine -> must differ
  NC3 fused with cur row 0 zeroed             -> must differ (both sides re-run)

Usage: python3 run_chain.py <T> <outdir> [hsaco_dir]
Counters: one bridge run per dispatch; plugin logs copied per stage.
"""
import json, os, shutil, struct, subprocess, sys

QUAL = "/home/austinsr/rocjitsu-venus"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
EXTRACT = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py"
HARNESS = f"{QUAL}/guest/harness-gfx1151"
COMP = os.path.dirname(os.path.abspath(__file__)) + "/../compile"

T = int(sys.argv[1])
OUT = sys.argv[2]
HSACO_DIR = sys.argv[3] if len(sys.argv) > 3 else COMP
os.makedirs(OUT, exist_ok=True)

W_DOWN = 64 * 4608 * 2        # 589824
W_UP = 2304 * 64 * 2          # 294912
CUR_B = T * 2304 * 4
MSG_B = 2 * T * 2304 * 4
CAT_B = T * 4608 * 4
Z_B = T * 64 * 4
OUT_B = T * 2304 * 4

rng = __import__("random").Random(20261210 + T)

def f32(n, lo=-2.0, hi=2.0):
    return struct.pack(f"<{n}f", *[rng.uniform(lo, hi) for _ in range(n)])

def bf16(n, lo=-0.08, hi=0.08):
    # pack f32 -> bf16 (round to nearest even via struct roundtrip)
    out = bytearray()
    for _ in range(n):
        v = rng.uniform(lo, hi)
        bits = struct.unpack(">I", struct.pack(">f", v))[0] & 0xFFFF0000
        out += struct.pack("<H", bits >> 16)
    return bytes(out)

def w(name, data):
    with open(name, "wb") as f:
        f.write(data)
    return name

def gen_inputs(tag=""):
    d = os.path.join(OUT, tag)
    os.makedirs(d, exist_ok=True)
    cur = f32(T * 2304)
    # zero one 4-block of cur token 0 (rms eps-guard path, like normquant's nz=0 case)
    if tag == "":
        cur = cur[:16] + b"\x00" * 16 + cur[32:]
    msg = f32(2 * T * 2304)
    wd = bf16(64 * 4608)
    wg = bf16(2304 * 64)
    wf = bf16(2304 * 64)
    w(os.path.join(d, "cur.raw"), cur)
    w(os.path.join(d, "msg.raw"), msg)
    w(os.path.join(d, "w_down.raw"), wd)
    w(os.path.join(d, "w_gain.raw"), wg)
    w(os.path.join(d, "w_forget.raw"), wf)
    return d

def spec(name, kernel, grid, block, args, hsaco):
    s = {"hsaco": hsaco, "kernel": kernel, "grid": grid, "block": block, "args": args}
    p = os.path.join(OUT, name + ".spec.json")
    json.dump(s, open(p, "w"), indent=1)
    return p

def buf(role, name, size=None, init=None):
    b = {"type": "buffer", "name": name, "role": role, "file": name + ".raw"}
    if size is not None:
        b["size_bytes"] = size
    if init is not None:
        b["init"] = init
    return b

def run_stage(stage, specfile, tag, hsaco_name, kernel, d):
    wd = os.path.join(OUT, stage)
    os.makedirs(wd, exist_ok=True)
    shutil.copy(specfile, os.path.join(wd, "spec.json"))
    for f in ("cur.raw", "msg.raw", "w_down.raw", "w_gain.raw", "w_forget.raw", "cat.raw", "z.raw"):
        if os.path.exists(os.path.join(d, f)):
            shutil.copy(os.path.join(d, f), os.path.join(wd, f))
    shutil.copy(os.path.join(HACO_DIR, hsaco_name), os.path.join(wd, hsaco_name))
    env = dict(os.environ, PRESET="gfx1151", HARNESS=HARNESS)
    rc = subprocess.run(
        ["bash", BRIDGE, wd, os.path.join(wd, "spec.json"), "1800"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1900)
    if rc.returncode != 0:
        print(f"STAGE {stage} FAILED rc={rc.returncode}\n{rc.stdout.decode()[-3000:]}", file=sys.stderr)
        sys.exit(1)
    # extract counters
    import time
    po = f"/home/austinsr/wt/loopctl-pout-{tag}-{stage}"
    shutil.rmtree(po, ignore_errors=True)
    shutil.copytree(f"{QUAL}/guest/plugin-out", po)
    cfile = os.path.join(OUT, f"{stage}.counters.json")
    r = subprocess.run([sys.executable, EXTRACT, po, kernel], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"counter extract failed for {kernel}: {r.stderr}", file=sys.stderr)
        sys.exit(1)
    json.dump(json.loads(r.stdout), open(cfile, "w"), indent=1)
    # copy output buffers back
    sp = json.load(open(specfile))
    for a in sp["args"]:
        if a["type"] == "buffer" and (a["role"] in ("output", "rw")):
            src = os.path.join(wd, a["file"])
            dst = os.path.join(d, a["file"])
            if os.path.exists(src):
                shutil.copy(src, dst)
    return json.loads(r.stdout)

def cmp_bytes(p1, p2):
    b1, b2 = open(p1, "rb").read(), open(p2, "rb").read()
    if len(b1) != len(b2):
        return False, f"len {len(b1)} vs {len(b2)}"
    diff = sum(1 for a, b in zip(b1, b2) if a != b)
    return diff == 0, f"diff_bytes={diff}/{len(b1)}"

HACO_DIR = os.path.abspath(HSACO_DIR)
IN = gen_inputs("")

K_CAT = "g_ink_concat_rms"
K_MV1 = "g_mv_bf16_k4608_r1"
K_MV4 = "g_mv_bf16_k4608_t4_r1"
K_AP = "g_ink_ctrl_apply"
K_FUS = "g_ink_ctrl_fused"
H_BASE = "base-gfx1151.hsaco"
H_FUS = "fused-gfx1151.hsaco"

# S1 concat_rms
s1 = spec("S1", K_CAT, [T, 1, 1], [256, 1, 1],
          [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
           {"type": "index", "value": 2}, {"type": "index", "value": 0},
           buf("input", "cur"), buf("input", "msg"), buf("output", "cat", CAT_B, init=0)], H_BASE)
c_s1 = run_stage("S1", s1, "chain", H_BASE, K_CAT, IN)

# S2 mv (r1 for T==1, t4_r1 otherwise)
if T == 1:
    k2, tg = K_MV1, 1
else:
    k2, tg = K_MV4, 4
s2 = spec("S2", k2, [-( -T // tg), 64, 1], [160, 1, 1],
          [{"type": "index", "value": 64}, {"type": "index", "value": T}, {"type": "index", "value": 0},
           buf("input", "cat"), buf("input", "w_down"), buf("output", "z", Z_B, init=0)], H_BASE)
c_s2 = run_stage("S2", s2, "chain", H_BASE, k2, IN)

# S3 apply
s3 = spec("S3", K_AP, [T, 36, 1], [64, 1, 1],
          [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
           {"type": "index", "value": 2}, {"type": "index", "value": 0},
           buf("input", "cur"), buf("input", "msg"), buf("input", "z"),
           buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_ref", OUT_B, init=0)], H_BASE)
c_s3 = run_stage("S3", s3, "chain", H_BASE, K_AP, IN)

# F1 fused
f1 = spec("F1", K_FUS, [T, 1, 1], [256, 1, 1],
          [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
           {"type": "index", "value": 2}, {"type": "index", "value": 0},
           buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
           buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_fused", OUT_B, init=0)], H_FUS)
c_f1 = run_stage("F1", f1, "chain", H_FUS, K_FUS, IN)

ok, detail = cmp_bytes(os.path.join(IN, "out_ref.raw"), os.path.join(IN, "out_fused.raw"))
result = {
    "T": T,
    "stages": {"S1": c_s1, "S2": c_s2, "S3": c_s3, "F1": c_f1},
    "gate": {"byte_identical": ok, "detail": detail},
}

# ---- negative controls ----
nc = {}
# NC1: main inputs, only w_down one byte flipped
d1 = os.path.join(OUT, "nc1")
os.makedirs(d1, exist_ok=True)
for f in ("cur.raw", "msg.raw", "w_gain.raw", "w_forget.raw"):
    shutil.copy(os.path.join(IN, f), os.path.join(d1, f))
b = bytearray(open(os.path.join(IN, "w_down.raw"), "rb").read())
b[12345] ^= 0xFF
open(os.path.join(d1, "w_down.raw"), "wb").write(bytes(b))
f1b = spec("F1b", K_FUS, [T, 1, 1], [256, 1, 1],
           [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
            {"type": "index", "value": 2}, {"type": "index", "value": 0},
            buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
            buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_nc1", OUT_B, init=0)], H_FUS)
run_stage("F1b", f1b, "nc1", H_FUS, K_FUS, d1)
o1, d1s = cmp_bytes(os.path.join(IN, "out_ref.raw"), os.path.join(d1, "out_nc1.raw"))
nc["NC1_wdown_flip"] = {"must_differ": not o1, "detail": d1s}
shutil.rmtree(d1)

# NC2: pairwise (non-sequential) 5-partial combine variant
f1d = spec("F1d", "g_ink_ctrl_fused_nc2", [T, 1, 1], [256, 1, 1],
           [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
            {"type": "index", "value": 2}, {"type": "index", "value": 0},
            buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
            buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_nc2", OUT_B, init=0)], "fused-nc2-gfx1151.hsaco")
run_stage("F1d", f1d, "nc2", "fused-nc2-gfx1151.hsaco", "g_ink_ctrl_fused_nc2", IN)
o0, d0s = cmp_bytes(os.path.join(IN, "out_ref.raw"), os.path.join(IN, "out_nc2.raw"))
nc["NC2_pairwise_combine"] = {"must_differ": not o0, "detail": d0s}

# NC3: cur row 0 zeroed (both sides re-run with the mutated input)
d3 = os.path.join(OUT, "nc3")
os.makedirs(d3, exist_ok=True)
for f in ("msg.raw", "w_down.raw", "w_gain.raw", "w_forget.raw"):
    shutil.copy(os.path.join(IN, f), os.path.join(d3, f))
open(os.path.join(d3, "cur.raw"), "wb").write(b"\x00" * CUR_B)
# re-run S1 and S2 on the mutated input (z depends on cur)
s1b = spec("S1b", K_CAT, [T, 1, 1], [256, 1, 1],
           [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
            {"type": "index", "value": 2}, {"type": "index", "value": 0},
            buf("input", "cur"), buf("input", "msg"), buf("output", "cat", CAT_B, init=0)], H_BASE)
run_stage("S1b", s1b, "nc3", H_BASE, K_CAT, d3)
k2b, tgb = (K_MV1, 1) if T == 1 else (K_MV4, 4)
s2b = spec("S2b", k2b, [-( -T // tgb), 64, 1], [160, 1, 1],
           [{"type": "index", "value": 64}, {"type": "index", "value": T}, {"type": "index", "value": 0},
            buf("input", "cat"), buf("input", "w_down"), buf("output", "z", Z_B, init=0)], H_BASE)
run_stage("S2b", s2b, "nc3", H_BASE, k2b, d3)
s3b = spec("S3b", K_AP, [T, 36, 1], [64, 1, 1],
           [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
            {"type": "index", "value": 2}, {"type": "index", "value": 0},
            buf("input", "cur"), buf("input", "msg"), buf("input", "z"),
            buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_ref_nc3", OUT_B, init=0)], H_BASE)
run_stage("S3b", s3b, "nc3", H_BASE, K_AP, d3)
f1c = spec("F1c", K_FUS, [T, 1, 1], [256, 1, 1],
           [{"type": "index", "value": T}, {"type": "index", "value": 1}, {"type": "index", "value": 0},
            {"type": "index", "value": 2}, {"type": "index", "value": 0},
            buf("input", "cur"), buf("input", "msg"), buf("input", "w_down"),
            buf("input", "w_gain"), buf("input", "w_forget"), buf("output", "out_fused_nc3", OUT_B, init=0)], H_FUS)
run_stage("F1c", f1c, "nc3", H_FUS, K_FUS, d3)
# mutated chain vs mutated fused must STILL match (construction), and differ from original
o2, d2s = cmp_bytes(os.path.join(d3, "out_ref_nc3.raw"), os.path.join(d3, "out_fused_nc3.raw"))
o3, d3s = cmp_bytes(os.path.join(IN, "out_ref.raw"), os.path.join(d3, "out_ref_nc3.raw"))
nc["NC3_cur_zero_row0"] = {"mutated_chain_vs_fused_identical": o2, "d1": d2s,
                           "mutated_differs_from_original": not o3, "d2": d3s}
shutil.rmtree(d3)

result["negative_controls"] = nc
result["pass"] = result["gate"]["byte_identical"] and nc["NC1_wdown_flip"]["must_differ"] \
    and nc["NC2_pairwise_combine"]["must_differ"] \
    and nc["NC3_cur_zero_row0"]["mutated_chain_vs_fused_identical"] \
    and nc["NC3_cur_zero_row0"]["mutated_differs_from_original"]
json.dump(result, open(os.path.join(OUT, "result.json"), "w"), indent=1)
print(json.dumps({"T": T, "gate": result["gate"], "nc": {k: {kk: vv for kk, vv in v.items() if kk != "detail" or kk == "d1"} for k, v in nc.items()}, "pass": result["pass"]}, indent=1))
