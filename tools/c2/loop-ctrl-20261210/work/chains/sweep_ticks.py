#!/usr/bin/env python3
"""Task 5 census: per-shape emulator counters, base chain (3 dispatches) vs fused (1).

For each T: run S1 (concat_rms), S2 (mv_r1 if T==1 else mv_t4_r1), S3 (apply), F1 (fused),
one bridge run per dispatch. Record: simulated_ticks (tick-span dispatch record),
wave_instructions + instruction families (counter extract), and analytic global bytes.
"""
import json, os, shutil, struct, subprocess, sys, random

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

QUAL = "/home/austinsr/rocjitsu-venus"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
EXTRACT = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py"
HARNESS = f"{QUAL}/guest/harness-gfx1151"
HERE = os.path.dirname(os.path.abspath(__file__))

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(HERE, "sweep.json"), what='tick sweep', force="--force" in sys.argv)
COMP = HERE + "/../compile"
POUT_ROOT = "/home/austinsr/wt"

Ts = [1, 2, 3, 4, 8, 16, 32, 48, 59]
if len(sys.argv) > 1:
    Ts = [int(x) for x in sys.argv[1].split(",")]

def f32s(rng, n, lo=-2.0, hi=2.0):
    return struct.pack(f"<{n}f", *[rng.uniform(lo, hi) for _ in range(n)])

def bf16s(rng, n, lo=-0.08, hi=0.08):
    out = bytearray()
    for _ in range(n):
        bits = struct.unpack(">I", struct.pack(">f", rng.uniform(lo, hi)))[0] & 0xFFFF0000
        out += struct.pack("<H", bits >> 16)
    return bytes(out)

def stage(wd, name, kernel, grid, block, args, hsaco_name, kernel_file, in_dir):
    os.makedirs(wd, exist_ok=True)
    json.dump({"hsaco": hsaco_name, "kernel": kernel, "grid": grid, "block": block, "args": args},
              open(os.path.join(wd, "spec.json"), "w"))
    shutil.copy(os.path.join(COMP, hsaco_name), os.path.join(wd, hsaco_name))
    for a in args:
        if a["type"] == "buffer" and a["role"] == "input":
            src = os.path.join(in_dir, a["file"])
            if os.path.exists(src):
                shutil.copy(src, os.path.join(wd, a["file"]))
    env = dict(os.environ, PRESET="gfx1151", HARNESS=HARNESS)
    rc = subprocess.run(["bash", BRIDGE, wd, os.path.join(wd, "spec.json"), "1800"],
                        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1900)
    if rc.returncode != 0:
        print(f"FAILED {name} T rc={rc.returncode}\n{rc.stdout.decode()[-2000:]}", file=sys.stderr)
        sys.exit(1)
    po = os.path.join(POUT_ROOT, f"loopctl-pout-{name}")
    shutil.rmtree(po, ignore_errors=True)
    shutil.copytree(f"{QUAL}/guest/plugin-out", po)
    ticks = None
    for line in open(os.path.join(po, "tick-span.log")):
        rec = json.loads(line)
        if "simulated_ticks" in rec and rec.get("kernel_name") == kernel_file:
            ticks = rec
            break
    r = subprocess.run([sys.executable, EXTRACT, po, kernel], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"counter extract failed {kernel}: {r.stderr}", file=sys.stderr)
        sys.exit(1)
    return ticks, json.loads(r.stdout)

result = {"T_list": Ts, "rows": {}}
for T in Ts:
    rng = random.Random(20261210 + T)
    d = os.path.join(HERE, f"sweep_T{T}")
    os.makedirs(d, exist_ok=True)
    cur = f32s(rng, T * 2304)
    msg = f32s(rng, 2 * T * 2304)
    wd_ = bf16s(rng, 64 * 4608)
    wg = bf16s(rng, 2304 * 64)
    wf = bf16s(rng, 2304 * 64)
    open(os.path.join(d, "cur.raw"), "wb").write(cur)
    open(os.path.join(d, "msg.raw"), "wb").write(msg)
    open(os.path.join(d, "w_down.raw"), "wb").write(wd_)
    open(os.path.join(d, "w_gain.raw"), "wb").write(wg)
    open(os.path.join(d, "w_forget.raw"), "wb").write(wf)

    def B(role, name, size=None, init=None):
        b = {"type": "buffer", "name": name, "role": role, "file": name + ".raw"}
        if size is not None: b["size_bytes"] = size
        if init is not None: b["init"] = init
        return b
    IX = lambda v: {"type": "index", "value": v}

    CAT_B, Z_B, OUT_B = T * 18432, T * 256, T * 9216
    common5 = [IX(T), IX(1), IX(0), IX(2), IX(0)]
    if T == 1:
        k2, tg = "g_mv_bf16_k4608_r1", 1
    else:
        k2, tg = "g_mv_bf16_k4608_t4_r1", 4
    stages = {
        "S1": ("g_ink_concat_rms", [T, 1, 1], [256, 1, 1],
               common5 + [B("input", "cur"), B("input", "msg"), B("output", "cat", CAT_B, 0)], "base-gfx1151.hsaco"),
        "S2": (k2, [-( -T // tg), 64, 1], [160, 1, 1],
               [IX(64), IX(T), IX(0), B("input", "cat"), B("input", "w_down"), B("output", "z", Z_B, 0)], "base-gfx1151.hsaco"),
        "S3": ("g_ink_ctrl_apply", [T, 36, 1], [64, 1, 1],
               common5 + [B("input", "cur"), B("input", "msg"), B("input", "z"), B("input", "w_gain"),
                          B("input", "w_forget"), B("output", "out_ref", OUT_B, 0)], "base-gfx1151.hsaco"),
        "F1": ("g_ink_ctrl_fused", [T, 1, 1], [256, 1, 1],
               common5 + [B("input", "cur"), B("input", "msg"), B("input", "w_down"), B("input", "w_gain"),
                          B("input", "w_forget"), B("output", "out_fused", OUT_B, 0)], "fused-gfx1151.hsaco"),
    }
    row = {}
    for tag, (kern, grid, block, args, hsaco) in stages.items():
        # stage outputs (cat, z) land in d so later stages can read them
        t_rec, cnt = stage(os.path.join(d, tag), tag, kern, grid, block, args, hsaco, kern, d)
        row[tag] = {
            "kernel": kern,
            "grid": grid,
            "workgroups": t_rec["workgroups"] if t_rec else None,
            "simulated_ticks": t_rec["simulated_ticks"] if t_rec else None,
            "wg_span_max": t_rec.get("wg_span_max") if t_rec else None,
            "wave_instructions": cnt["wave_instructions"],
            "families": cnt["families"],
            "vgprs": cnt["vgprs"],
        }
        for a in args:
            if a["type"] == "buffer" and a["role"] in ("output", "rw"):
                src = os.path.join(d, tag, a["file"])
                if os.path.exists(src):
                    shutil.copy(src, os.path.join(d, a["file"]))
    result["rows"][str(T)] = row
    writesafety.safe_write(os.path.join(HERE, "sweep.json"),
                          json.dumps(result, indent=1),
                          what="tick sweep", force="--force" in sys.argv)
    base_ticks = row["S1"]["simulated_ticks"] + row["S2"]["simulated_ticks"] + row["S3"]["simulated_ticks"]
    base_wi = row["S1"]["wave_instructions"] + row["S2"]["wave_instructions"] + row["S3"]["wave_instructions"]
    print(f"T={T:3d} base_ticks={base_ticks:8d} fused_ticks={row['F1']['simulated_ticks']:8d} | "
          f"base_wi={base_wi:8d} fused_wi={row['F1']['wave_instructions']:8d} "
          f"(per-token: base {base_ticks/T:8.1f} vs fused {row['F1']['simulated_ticks']/T:8.1f} ticks; "
          f"base {base_wi/T:8.1f} vs fused {row['F1']['wave_instructions']/T:8.1f} wi)")
print("done")
