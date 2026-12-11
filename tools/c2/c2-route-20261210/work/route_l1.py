#!/usr/bin/env python3
"""C2 route L1: merged route+bucket kernel vs the live two-stage pair.

Arms per shape:
  A0  pair stage 0: g_ink_moe_topk_lv, grid [t,1,1], block 128
  A1  pair stage 1: g_moe_bucket_split128i, grid [1,1,1], block 256 (reads A0's ids)
  B0  merged:       g_moe_route_bucket_split128i, grid [t+1,1,1], block 256

Gate (per the staged chain's exactness classes, applied A-vs-B):
  ids, wts                       byte-exact raw
  tile_info, tile_info64,
  split_meta[0:2], cnt128[0], cnt64[0]   byte-exact raw
  rowmap, pos                    byte-exact primary; order-invariant fallback
                                 (sorted multiset of rows + pos<->rowmap consistency)

Emulator counters per run via extract_counters.py (plugin-out is host-global:
snapshot immediately after each bridge run, while no other run can start).

Record: records/route-l1-record.json
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import moe_chain  # noqa: E402  (gen_fixture, fixture_geom for F1/F2)

BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
EXTRACT = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py"
QUAL = "/home/austinsr/rocjitsu-venus"
PLUGIN_OUT = f"{QUAL}/guest/plugin-out"
COMPILE = HERE
HSACO = {
    "topk": f"{COMPILE}/g_ink_moe_topk_lv.1151.hsaco",
    "bucket": f"{COMPILE}/g_moe_bucket_split128i.1151.hsaco",
    "merged": f"{COMPILE}/g_moe_route_bucket_split128i.1151.hsaco",
}

NAN = b"\xff\xff\xff\xff"
POISON = np.int32(-7).tobytes()


def fixture_geom(t: int):
    return moe_chain.fixture_geom(t)


def gen_R(t: int, root: str, dead=()):
    """Deterministic mini fixture: hand-placed top-8 sets (R1/R4/R16)."""
    rng_experts = 128
    rng = np.random.default_rng(1000 + t)
    bias = np.zeros(rng_experts, np.float32)
    dns = np.ones(rng_experts, np.float32)
    info = np.zeros((t, 4), np.int32)
    info[:, 2] = 1
    rlogits = np.full((t, rng_experts), -3.0, dtype=np.float32)
    rlogits -= (0.001 * np.arange(rng_experts, dtype=np.float32))[None, :]
    # per-token top-8 sets
    sets = []
    if t == 1:
        sets = [list(range(8))]
    elif t == 4:
        sets = [[(4 * tok + i) % 16 for i in range(8)] for tok in range(4)]
    else:  # t == 16, token 0 dead
        for tok in range(t):
            s = [0, 1, 2]
            i = 3
            while len(s) < 8:
                c = (tok * 13 + i * 7) % 64
                if c not in s:
                    s.append(c)
                i += 1
            sets.append(s[:8])
    for tok in range(t):
        if tok in dead:
            info[tok, 2] = 0
            continue
        for r, e in enumerate(sets[tok]):
            rlogits[tok, e] = 5.0 - 0.6 * r
    os.makedirs(root, exist_ok=True)
    def put(name, arr):
        p = os.path.join(root, name)
        arr.astype(arr.dtype).tofile(p)
        return p
    inputs = {
        "rlogits": put("rlogits.raw", rlogits.astype(np.float32)),
        "bias": put("bias.raw", bias),
        "dns": put("dns.raw", dns),
        "info": put("info.raw", info),
    }
    return inputs


def poison(path: str, n: int, fill: bytes):
    with open(path, "wb") as f:
        f.write(fill * (n // len(fill)))


def mk_outputs(root: str, t: int, max_tiles: int, max_rows: int, with_cnt_done=False):
    out = {}
    p = os.path.join(root, "ids.raw"); poison(p, t * 8 * 4, POISON); out["ids"] = p
    p = os.path.join(root, "wts.raw"); poison(p, t * 8 * 4, NAN); out["wts"] = p
    p = os.path.join(root, "tile_info.raw"); poison(p, max_tiles * 8, POISON); out["tile_info"] = p
    p = os.path.join(root, "tile_info64.raw"); poison(p, 1024, POISON); out["tile_info64"] = p
    p = os.path.join(root, "split_meta.raw"); poison(p, 256, POISON); out["split_meta"] = p
    p = os.path.join(root, "cnt128.raw"); poison(p, 256, POISON); out["cnt128"] = p
    p = os.path.join(root, "cnt64.raw"); poison(p, 256, POISON); out["cnt64"] = p
    p = os.path.join(root, "rowmap.raw"); poison(p, max_rows * 4, POISON); out["rowmap"] = p
    p = os.path.join(root, "pos.raw"); poison(p, t * 8 * 4, POISON); out["pos"] = p
    if with_cnt_done:
        p = os.path.join(root, "cnt_done.raw"); poison(p, 4, b"\x00\x00\x00\x00")
        out["cnt_done"] = p
    return out


def spec(kernel, grid, block, args, hsaco):
    return {
        "kernel": kernel,
        "grid": list(grid),
        "block": list(block),
        "hsaco": hsaco,
        "args": args,
    }


def iarg(v):
    return {"type": "index", "value": int(v)}


def barg(name, path, size, role="input"):
    return {"type": "buffer", "role": role, "name": name, "file": os.path.basename(path),
            "size_bytes": int(size)}


def run_bridge(stage: str, spec_path: str, timeout_s=900, retries=4):
    env = dict(os.environ, QUAL=QUAL, PRESET="gfx1151",
               HARNESS=f"{QUAL}/guest/harness-gfx1151")
    last = None
    for attempt in range(retries):
        p = subprocess.run(["bash", BRIDGE, stage, spec_path, str(timeout_s)],
                           env=env, capture_output=True, text=True)
        last = p
        if p.returncode == 75:  # bridge lock: another emulator run in flight; retry
            time.sleep(20)
            continue
        break
    se = os.path.join(stage, ".run-stderr")
    stderr = open(se).read() if os.path.exists(se) else last.stderr
    ok = last.returncode == 0 and "harness: ok" in stderr
    return last.returncode, ok, stderr.strip().splitlines()[-1] if stderr.strip() else ""


def _locked_plugin_out():
    """Hold the bridge's own flock while snapshotting the host-global plugin-out
    sink, so a concurrent lane cannot wipe it between our run and the copy."""
    lf = open(f"{QUAL}/guest/.run_bridge.lock", "w")
    deadline = time.time() + 300
    while True:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lf
        except BlockingIOError:
            if time.time() > deadline:
                lf.close()
                raise TimeoutError("plugin-out lock")
            time.sleep(5)


def snapshot_counters(stage: str, kernel: str):
    logs = os.path.join(stage, "plugin-out")
    os.makedirs(logs, exist_ok=True)
    lf = _locked_plugin_out()
    try:
        for f in ("logging.log", "throughput.log", "instruction-mix.log", "tick-span.log"):
            src = os.path.join(PLUGIN_OUT, f)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(logs, f))
        p = subprocess.run(["python3", EXTRACT, logs, kernel], capture_output=True, text=True)
        if p.returncode != 0:
            return {"error": p.stderr.strip()}
        return json.loads(p.stdout)
    finally:
        fcntl.flock(lf, fcntl.LOCK_UN)
        lf.close()


def run_arm(stage: str, spec_path: str, kernel: str, restage, max_tries=5):
    """Run one arm and snapshot its counters. The plugin-out snapshot can lose to a
    concurrent lane's run (window between our bridge exit and our lock grab; the
    lock serializes runs but not run-then-snapshot). If the snapshot does not
    contain our kernel, re-stage (re-poison) and re-run."""
    counters = {"error": "not run"}
    for attempt in range(max_tries):
        restage()
        rc, ok, note = run_bridge(stage, spec_path)
        if not ok:
            return rc, ok, note, {"error": "run failed: " + note}
        counters = snapshot_counters(stage, kernel)
        if "error" not in counters:
            return rc, ok, note, counters
    return rc, ok, note, counters


def order_invariant_rowmap_rowpos(rowmap: np.ndarray, pos: np.ndarray, max_rows: int):
    """Order-invariant signature: sorted multiset of row values + hole pattern is
    replaced by (count, min, max) since hole positions may legitimately move."""
    used = rowmap[rowmap >= 0]
    return {
        "row_used_count": int(used.size),
        "row_sorted": used.astype(np.int64).tobytes().hex() if used.size else "",
        "row_holes": int(max_rows - used.size),
    }


def rowpos_consistent(rowmap: np.ndarray, pos: np.ndarray):
    ok = True
    detail = None
    for a, r in enumerate(pos):
        if r < 0:
            continue
        if rowmap[r] != a:
            ok = False
            detail = (a, int(r), int(rowmap[r]))
            break
    return ok, detail


def main():
    shapes = [
        ("R1", 1, "R"), ("R4", 4, "R"), ("R16", 16, "R"), ("F2", 64, "F"), ("F1", 130, "F"),
    ]
    if len(sys.argv) > 1:
        shapes = [s for s in shapes if s[0] in sys.argv[1:]]
    record = {"date": time.strftime("%Y-%m-%d"), "lane": "c2-route-20261210",
              "bridge": BRIDGE, "preset": "gfx1151_r9700 (PRESET=gfx1151)",
              "shapes": {}}
    all_ok = True
    for name, t, kind in shapes:
        fix = os.path.join(HERE, "shapes", name)
        os.makedirs(fix, exist_ok=True)
        if kind == "R":
            dead = (0,) if name == "R16" else ()
            inputs = gen_R(t, fix, dead)
            g = fixture_geom(t)
            max_tiles, max_rows = g["max_tiles"], g["max_rows"]
        else:
            F = moe_chain.gen_fixture(name, fix)
            g = F["geom"]
            max_tiles, max_rows = g["max_tiles"], g["max_rows"]
            inputs = {k[:-4]: os.path.join(fix, "inputs", k)
                      for k in ("rlogits.raw", "bias.raw", "dns.raw", "info.raw")}
        for arm in ("A0", "A1", "B0"):
            stage = os.path.join(fix, arm)
            os.makedirs(stage, exist_ok=True)
            for k, v in inputs.items():
                shutil.copy(v, os.path.join(stage, os.path.basename(v)))
        # A0: topk
        A0 = os.path.join(fix, "A0"); A1 = os.path.join(fix, "A1"); B0 = os.path.join(fix, "B0")
        mk_outputs(A0, t, max_tiles, max_rows)
        outs1 = mk_outputs(A1, t, max_tiles, max_rows)
        outsB = mk_outputs(B0, t, max_tiles, max_rows, with_cnt_done=True)

        # ---- A0 ----
        s = spec("g_ink_moe_topk_lv", [t, 1, 1], [128, 1, 1], [
            iarg(t), iarg(0),
            barg("logits", inputs["rlogits"], t * 128 * 4),
            barg("bias", inputs["bias"], 512),
            barg("dn_scale", inputs["dns"], 512),
            barg("ids", os.path.join(A0, "ids.raw"), t * 8 * 4, "rw"),
            barg("wts", os.path.join(A0, "wts.raw"), t * 8 * 4, "rw"),
            barg("info", inputs["info"], t * 16),
        ], HSACO["topk"])
        sp = os.path.join(A0, "spec.json"); json.dump(s, open(sp, "w"))
        rc0, ok0, note0, A0c = run_arm(A0, sp, "g_ink_moe_topk_lv",
                                       lambda: mk_outputs(A0, t, max_tiles, max_rows))
        # ---- A1 (bucket on A0's ids; copied AFTER A0 ran) ----
        shutil.copy(os.path.join(A0, "ids.raw"), os.path.join(A1, "ids_in.raw"))
        s = spec("g_moe_bucket_split128i", [1, 1, 1], [256, 1, 1], [
            iarg(t), iarg(max_tiles),
            barg("info", inputs["info"], t * 16),
            barg("ids", os.path.join(A1, "ids_in.raw"), t * 8 * 4),
            barg("tile_info", outs1["tile_info"], max_tiles * 8, "rw"),
            barg("tile_info64", outs1["tile_info64"], 1024, "rw"),
            barg("split_meta", outs1["split_meta"], 256, "rw"),
            barg("cnt128", outs1["cnt128"], 256, "rw"),
            barg("cnt64", outs1["cnt64"], 256, "rw"),
            barg("rowmap", outs1["rowmap"], max_rows * 4, "rw"),
            barg("pos", outs1["pos"], t * 8 * 4, "rw"),
        ], HSACO["bucket"])
        sp = os.path.join(A1, "spec.json"); json.dump(s, open(sp, "w"))
        def restage_a1():
            mk_outputs(A1, t, max_tiles, max_rows)
            shutil.copy(os.path.join(A0, "ids.raw"), os.path.join(A1, "ids_in.raw"))
        rc1, ok1, note1, A1c = run_arm(A1, sp, "g_moe_bucket_split128i", restage_a1)
        # ---- B0 ----
        s = spec("g_moe_route_bucket_split128i", [t + 1, 1, 1], [256, 1, 1], [
            iarg(t), iarg(0), iarg(max_tiles),
            barg("logits", inputs["rlogits"], t * 128 * 4),
            barg("bias", inputs["bias"], 512),
            barg("dn_scale", inputs["dns"], 512),
            barg("ids", outsB["ids"], t * 8 * 4, "rw"),
            barg("wts", outsB["wts"], t * 8 * 4, "rw"),
            barg("info", inputs["info"], t * 16),
            barg("tile_info", outsB["tile_info"], max_tiles * 8, "rw"),
            barg("tile_info64", outsB["tile_info64"], 1024, "rw"),
            barg("split_meta", outsB["split_meta"], 256, "rw"),
            barg("cnt128", outsB["cnt128"], 256, "rw"),
            barg("cnt64", outsB["cnt64"], 256, "rw"),
            barg("rowmap", outsB["rowmap"], max_rows * 4, "rw"),
            barg("pos", outsB["pos"], t * 8 * 4, "rw"),
            barg("cnt_done", outsB["cnt_done"], 4, "rw"),
        ], HSACO["merged"])
        sp = os.path.join(B0, "spec.json"); json.dump(s, open(sp, "w"))
        rcB, okB, noteB, B0c = run_arm(B0, sp, "g_moe_route_bucket_split128i",
                                       lambda: mk_outputs(B0, t, max_tiles, max_rows,
                                                          with_cnt_done=True))
        entry = {
            "tokens": t, "max_tiles": max_tiles, "max_rows": max_rows,
            "runs": {"A0": [rc0, ok0, note0], "A1": [rc1, ok1, note1], "B0": [rcB, okB, noteB]},
            "counters": {"pair_topk": A0c, "pair_bucket": A1c, "merged": B0c},
        }
        if not (ok0 and ok1 and okB):
            entry["gate"] = "run_failed"
            all_ok = False
            record["shapes"][name] = entry
            continue

        cd = np.frombuffer(open(os.path.join(B0, "cnt_done.raw"), "rb").read()[:4], np.int32)
        entry["cnt_done_after_run"] = int(cd[0])

        # ---------- comparison ----------
        cmp = {}
        ids_a = open(os.path.join(A0, "ids.raw"), "rb").read()
        ids_b = open(os.path.join(B0, "ids.raw"), "rb").read()
        wts_a = open(os.path.join(A0, "wts.raw"), "rb").read()
        wts_b = open(os.path.join(B0, "wts.raw"), "rb").read()
        cmp["ids"] = {"byte_exact": ids_a == ids_b}
        cmp["wts"] = {"byte_exact": wts_a == wts_b}
        for f in ("tile_info", "tile_info64", "split_meta", "cnt128", "cnt64"):
            ra = open(os.path.join(A1, f + ".raw"), "rb").read()
            rb = open(os.path.join(B0, f + ".raw"), "rb").read()
            cmp[f] = {"byte_exact": ra == rb}
        rm_a = np.frombuffer(open(os.path.join(A1, "rowmap.raw"), "rb").read(), np.int32)
        rm_b = np.frombuffer(open(os.path.join(B0, "rowmap.raw"), "rb").read(), np.int32)
        ps_a = np.frombuffer(open(os.path.join(A1, "pos.raw"), "rb").read(), np.int32)
        ps_b = np.frombuffer(open(os.path.join(B0, "pos.raw"), "rb").read(), np.int32)
        rm_byte = rm_a.tobytes() == rm_b.tobytes()
        ps_byte = ps_a.tobytes() == ps_b.tobytes()
        rm_a_o = order_invariant_rowmap_rowpos(rm_a, ps_a, max_rows)
        rm_b_o = order_invariant_rowmap_rowpos(rm_b, ps_b, max_rows)
        c_a, cd_a = rowpos_consistent(rm_a, ps_a)
        c_b, cd_b = rowpos_consistent(rm_b, ps_b)
        cmp["rowmap"] = {"byte_exact": rm_byte,
                         "order_invariant_equal": rm_a_o == rm_b_o,
                         "A_consistent": c_a, "B_consistent": c_b,
                         "A_detail": cd_a, "B_detail": cd_b}
        cmp["pos"] = {"byte_exact": ps_byte}
        ok_cmp = all(v.get("byte_exact") for k, v in cmp.items() if k not in ("rowmap",))
        ok_cmp = ok_cmp and rm_byte and ps_byte and c_a and c_b
        ok_cmp = ok_cmp and entry["cnt_done_after_run"] == 0
        entry["compare"] = cmp
        entry["gate"] = "pass" if ok_cmp else "fail"
        if not ok_cmp:
            all_ok = False

        # counters summary
        def ck(c):
            if "error" in c:
                return None
            return {"wgs": c.get("workgroups"), "wave_instructions": c.get("wave_instructions"),
                    "families": c.get("families"), "wfs_wg": c.get("waves_per_workgroup")}
        entry["counters_summary"] = {
            "pair_topk": ck(A0c), "pair_bucket": ck(A1c), "merged": ck(B0c),
        }
        record["shapes"][name] = entry
        print(f"{name}: gate={entry['gate']}", flush=True)

    os.makedirs(os.path.join(HERE, "..", "records"), exist_ok=True)
    out = os.path.join(HERE, "..", "records", "route-l1-record.json")
    record["all_ok"] = all_ok
    json.dump(record, open(out, "w"), indent=2)
    print("record:", out)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
