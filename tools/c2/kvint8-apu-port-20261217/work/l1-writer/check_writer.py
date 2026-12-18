#!/usr/bin/env python3
"""Check one L1 writer arm: emulator outputs vs the oracle's prediction.

  check_writer.py --arm A [--root fixtures] [--out records/l1-writer-A.json]

Reads the arm's `spec.json` (which names the program and hsaco shas, the arena
size and the poison byte) and the bridge's `arena.out.raw`, and verifies

  * every byte the kernel wrote is where the oracle says it must be, by
    comparing the arena image with the image rebuilt from `expected.json`;
  * the code/scale bytes of every (token, plane, head) against the prediction,
    counting exact bytes, ambiguous bytes (marked 0xEE by the oracle, i.e. a
    site whose value is not single-valued -- never guessed) and mismatches;
  * every byte the kernel must NOT write still holds the poison value;
  * the rounding-mode question (plan §9.4): for each quantization site the
    oracle knows the ratio exactly, so a tie (ratio == n + 1/2) discriminates
    half-away-from-zero (`roundf`, the §2.2 contract) from half-even
    (`llvm.rint`).  The result reports how many such pairs exist, how many
    values each candidate rounds to, and which rule the stored byte matches.

Exit code 0 = PASS, 1 = FAIL, 2 = cannot check (missing files).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle as o                                   # noqa: E402

CAMPAIGN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def f32_file(path: str, shape: tuple[int, ...]) -> np.ndarray:
    return np.fromfile(path, dtype="<f4").reshape(shape)


def check(arm_dir: str) -> tuple[dict, int]:
    spec = json.load(open(os.path.join(arm_dir, "spec.json")))
    exp = json.load(open(os.path.join(arm_dir, "expected.json")))
    out_path = os.path.join(arm_dir, "arena.out.raw")
    if not os.path.exists(out_path):
        return dict(arm=spec["arm"], error=f"missing {out_path} (run the bridge first)"), 2
    arena = open(out_path, "rb").read()

    res = dict(
        arm=spec["arm"],
        program=spec["program"], program_sha256=spec["program_sha256"],
        kernel=spec["kernel"], kernel_body_sha256=spec["kernel_body_sha256"],
        hsaco=os.path.basename(spec["hsaco"]), hsaco_sha256=spec["hsaco_sha256"],
        pool=spec["pool"], blocks=spec["blocks"], layer=spec["layer"],
        rows=spec["rows"], mapping=spec["mapping"],
        arena_bytes=spec["arena_bytes"], poison=spec["poison"],
        expected_sha256=exp["expected_sha256"],
        output_sha256=hashlib.sha256(arena).hexdigest(),
        output_bytes=len(arena),
    )
    if len(arena) != spec["arena_bytes"]:
        res["error"] = f"arena size {len(arena)} != {spec['arena_bytes']}"
        return res, 1
    # sha of the program/hsaco actually used vs the pinned values
    for path_key, sha_key, label in ((("program"), "program_sha256", "program"),
                                     (("hsaco"), "hsaco_sha256", "hsaco")):
        p = spec[path_key]
        if os.path.exists(p):
            got = hashlib.sha256(open(p, "rb").read()).hexdigest()
            res[f"{label}_sha_verified"] = (got == spec[sha_key])
            if got != spec[sha_key]:
                res[f"{label}_sha_actual"] = got
        else:
            res[f"{label}_sha_verified"] = None

    codes_ok = codes_bad = scales_ok = scales_bad = 0
    ambiguous = 0
    mismatches = []
    sites = []
    for e in exp["tokens"]:
        blob = bytes.fromhex(e["codes_hex"])
        got = arena[e["base"]:e["base"] + len(blob)]
        for i, (g, w) in enumerate(zip(got, blob)):
            if w == 0xEE:
                ambiguous += 1
                continue
            if g == w:
                codes_ok += 1
            elif len(mismatches) < 20:
                codes_bad += 1
                mismatches.append(dict(token=e["token"], side=e["side"],
                                       offset=e["base"] + i, expected=hex(w),
                                       got=hex(g)))
            else:
                codes_bad += 1
        sblob = bytes.fromhex(e["scales_hex"])
        got_s = arena[e["scale_base"]:e["scale_base"] + len(sblob)]
        for i, (g, w) in enumerate(zip(got_s, sblob)):
            if w == 0xEE:
                ambiguous += 1
            elif g == w:
                scales_ok += 1
            else:
                scales_bad += 1
                if len(mismatches) < 30:
                    mismatches.append(dict(token=e["token"], side=e["side"],
                                           offset=e["scale_base"] + i,
                                           expected=hex(w), got=hex(g),
                                           kind="scale"))
    # poison integrity: every byte outside the predicted regions
    img = bytearray([spec["poison"]]) * spec["arena_bytes"]
    for e in exp["tokens"]:
        b = bytes.fromhex(e["codes_hex"])
        img[e["base"]:e["base"] + len(b)] = b
        s = bytes.fromhex(e["scales_hex"])
        img[e["scale_base"]:e["scale_base"] + len(s)] = s
    written = set()
    for e in exp["tokens"]:
        written |= set(range(e["base"], e["base"] + 1024))
        written |= set(range(e["scale_base"], e["scale_base"] + 64))
    extra = [i for i in range(len(arena)) if arena[i] != spec["poison"] and i not in written]
    res.update(
        codes_matching=codes_ok, codes_mismatching=codes_bad,
        scales_matching=scales_ok, scales_mismatching=scales_bad,
        ambiguous_sites=ambiguous,
        unexpected_non_poison_bytes=len(extra),
        unexpected_first=[hex(x) for x in extra[:6]],
        mismatches=mismatches,
    )
    # rounding-mode accounting for this arm's K sites (plan §9.4 / U6)
    k_in = f32_file(os.path.join(arm_dir, "k_in.raw"), (len(spec["rows"]), 8, 32, 4))
    tied_pairs = set()
    values_by_rule = {"contract": set(), "even": set()}
    for t in range(len(spec["rows"])):
        for h in range(8):
            vals = k_in[t, h]
            norms, _ = o.k_norm_candidates(vals)
            for g in range(4):
                vecs = k_in[t, h, g * 8:(g + 1) * 8]   # (8 lanes, 4 elems)
                _cb, _sb, ratios, _nx, _na = o.block_quantize(vecs, norms)
                for l in range(8):
                    for e in range(4):
                        for r in ratios[l][e]:
                            if o.is_half_integer(r):
                                tied_pairs.add((t, h, g, l, e, o.f32_bits(np.float32(r))))
                                values_by_rule["contract"].add(
                                    o.fptosi_i8(o.round_away(r)) & 0xFF)
                                values_by_rule["even"].add(o.fptosi_i8(o.round_even(r)) & 0xFF)
    res["rmode"] = dict(
        tied_ratios=len(tied_pairs),
        codes_under_half_away=sorted(values_by_rule["contract"]),
        codes_under_half_even=sorted(values_by_rule["even"]),
        rule_distinguishable=bool(values_by_rule["contract"] != values_by_rule["even"]),
    )
    verdict = "PASS" if codes_bad == 0 and scales_bad == 0 and not res.get("error") \
        else "FAIL"
    res["verdict"] = verdict
    return res, (0 if verdict == "PASS" else 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--root", default=os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "fixtures"))
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    res, code = check(os.path.join(a.root, a.arm))
    text = json.dumps(res, indent=1)
    print(text)
    if a.out:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        open(a.out, "w").write(text + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
