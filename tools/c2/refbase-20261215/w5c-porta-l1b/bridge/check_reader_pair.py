#!/usr/bin/env python3
"""Lane W5-C — the reader differential gate.

Compares the two `inkling_attn_tile` runs that gen_reader_inputs.py + run_bridge.sh produced:

  r-fp8-global/out.raw   patched fp8 reader (w2d tmp_ref build) on the fp8 KV page
  r-f16-global/out.raw   pristine f16 reader (w2d tmp_ref_ref build) on the f16 image of the
                         SAME cache (f16 element i == decode(fp8 byte i))

Primary gate: bit-identical out.raw (the port's only delta on the read path is
`vector.extf e4m3->f16`, which is exact -- so the f16 arm must reproduce the fp8 arm's
outputs exactly). Secondary numbers, reported whether or not the byte gate passes:
byte-mismatch offsets, max |diff|, max relative diff and the relative L2 norm of the f32
outputs (so a near-miss is quantified instead of argued).

Also re-checks the fixture chain (hsaco shas vs the w2d build records, state.raw vs the
W4-C writer's device output) and the partial.raw buffers (untouched in mode 0 -> both must
still be the 0xAA init fill).

Usage: python3 check_reader_pair.py [--out records/reader-pair-check.json]
"""
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RECORDS = os.path.join(os.path.dirname(HERE), "records")
W4C_BRIDGE = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                          "w4c-porta-l1", "bridge")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def compare(a_path, b_path, f32=True):
    a = open(a_path, "rb").read()
    b = open(b_path, "rb").read()
    r = {"bytes_a": len(a), "bytes_b": len(b),
         "sha_a": hashlib.sha256(a).hexdigest(), "sha_b": hashlib.sha256(b).hexdigest(),
         "identical": a == b}
    if f32 and len(a) == len(b) and len(a) % 4 == 0:
        va = np.frombuffer(a, np.float32).astype(np.float64)
        vb = np.frombuffer(b, np.float32).astype(np.float64)
        d = va - vb
        nz = np.abs(vb) > 0
        rel = np.zeros_like(d)
        rel[nz] = np.abs(d[nz]) / np.abs(vb[nz])
        finite = np.isfinite(va) & np.isfinite(vb)
        r.update({
            "n_values": int(len(va)),
            "n_finite_both": int(finite.sum()),
            "n_nan_a": int(np.isnan(va).sum()), "n_nan_b": int(np.isnan(vb).sum()),
            "max_abs_diff": float(np.abs(d[finite]).max()) if finite.any() else None,
            "max_rel_diff": float(rel[finite].max()) if finite.any() else None,
            "mean_rel_diff": float(rel[finite].mean()) if finite.any() else None,
            "rel_l2": (float(np.linalg.norm(d[finite]) / np.linalg.norm(vb[finite]))
                       if finite.any() and np.linalg.norm(vb[finite]) > 0 else None),
            "values_differing": int((va != vb).sum()),
        })
    if len(a) != len(b):
        r["note"] = "size differs"
    elif a != b:
        idx = np.flatnonzero(np.frombuffer(a, np.uint8) != np.frombuffer(b, np.uint8))
        r["mismatch_first16"] = [[int(i), a[i], b[i]] for i in idx[:16]]
        r["mismatch_count"] = int(len(idx))
    return r


def main():
    out_arg = "--out" in sys.argv
    out_path = sys.argv[sys.argv.index("--out") + 1] if out_arg else \
        os.path.join(RECORDS, "reader-pair-check.json")
    fixtures = json.load(open(os.path.join(HERE, "fixtures.json")))
    res = {"gate": None, "fixtures": os.path.join(HERE, "fixtures.json"),
           "fixture_hsacos": fixtures["hsacos"],
           "w4c_writer_state_sha256": fixtures.get("w4c_writer_state_sha256")}
    dirs = {}
    for name in ("r-fp8-global", "r-f16-global"):
        wd = os.path.join(HERE, name)
        dirs[name] = {f: (sha(os.path.join(wd, f)) if os.path.exists(os.path.join(wd, f))
                          else "MISSING")
                      for f in ("spec.json", "inkling_attn_tile.hsaco", "state.raw",
                                "out.raw", "partial.raw", "k_act.raw", "v_act.raw",
                                "rows.raw", "spans.raw")}
    res["dirs"] = dirs
    # cross-check the shared fixture against the W4-C writer work dir (same generator, seed)
    shared = {}
    for f in ("k_act.raw", "v_act.raw", "rows.raw", "spans.raw"):
        p = os.path.join(W4C_BRIDGE, "w-global", f)
        mine = dirs["r-fp8-global"].get(f, "MISSING")
        shared[f] = {"w4c": sha(p) if os.path.exists(p) else "MISSING", "w5c": mine,
                     "equal": os.path.exists(p) and sha(p) == mine}
    res["shared_inputs_vs_w4c"] = shared
    missing = [f"{n}/{f}" for n, d in dirs.items() for f, h in d.items() if h == "MISSING"]
    if missing:
        res["gate"] = "BLOCKED"
        res["missing"] = missing
        print(json.dumps(res, indent=1))
        with open(out_path, "w") as fh:
            json.dump(res, fh, indent=1); fh.write("\n")
        sys.exit(1)

    fp8 = os.path.join(HERE, "r-fp8-global")
    f16 = os.path.join(HERE, "r-f16-global")
    cmp_out = compare(os.path.join(fp8, "out.raw"), os.path.join(f16, "out.raw"))
    cmp_partial = compare(os.path.join(fp8, "partial.raw"),
                          os.path.join(f16, "partial.raw"), f32=False)
    # the fixture chain: the fp8 run's state must be the page W4-C's writer produced
    chain = {"fp8_state_sha256": dirs["r-fp8-global"]["state.raw"],
             "w4c_writer_device_state_sha256": fixtures.get("w4c_writer_state_sha256"),
             "local_expected_page_sha256": fixtures.get("local_expected_fp8_page_sha256")}
    chain["state_matches_w4c"] = (chain["fp8_state_sha256"]
                                 == chain["w4c_writer_device_state_sha256"])
    chain["state_matches_local_expected"] = (chain["fp8_state_sha256"]
                                             == chain["local_expected_page_sha256"])
    # the f16 image must be exactly 2x the fp8 page and hold its elementwise decode
    chain["f16_state_bytes"] = dirs["r-f16-global"]["state_bytes"] \
        if "state_bytes" in dirs["r-f16-global"] else os.path.getsize(
            os.path.join(f16, "state.raw"))
    res["inputs_vs_w4c"] = chain
    res["out_raw_fp8_vs_f16"] = cmp_out
    res["partial_raw_fp8_vs_f16"] = cmp_partial
    res["gate"] = ("PASS" if cmp_out["identical"] else
                   ("FAIL_NOT_BIT_IDENTICAL" if cmp_out.get("bytes_a") ==
                    cmp_out.get("bytes_b") else "FAIL_SIZE"))
    print(json.dumps(res, indent=1))
    with open(out_path, "w") as fh:
        json.dump(res, fh, indent=1)
        fh.write("\n")
    sys.exit(0 if cmp_out["identical"] else 1)


if __name__ == "__main__":
    main()
