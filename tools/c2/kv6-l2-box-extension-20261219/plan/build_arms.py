#!/usr/bin/env python3
"""Build the four L2 capture arms from the complete file set (card-free).

Same construction as `kl-patch-seq.py:build_arm()` minus the 18 GB weight package: an arm
here is the five instrumented program files plus `model.json`, because those are the files
the instrument touches and the files the identity/merge checks need.  The box package copy
inside `build_arm` exists to keep the `parameter` symlink; nothing in this lane serves, so
the weights are not copied (and `tmp/arms` therefore stays a few MB per arm, not 18 GB).

Each arm:
  program/{llm,storage}.loom  <- the arm's own repo sources (the format change)
  program/{prepare,control,service}.loom, model.json <- box/ (read-only copy of strix-play)

Patched with the patcher's own fail-closed `patch()` (an anchor that is not unique aborts),
and `model.json` with the patcher's own `model_json()`.

Writes records/build-arms.json; exit 0 iff every arm was built and model.json still parses.
"""
import json
import os
import shutil
import sys
import time

import common as C

ARMS_DIR = os.path.join(C.CAMPAIGN, "tmp", "arms")
OUT = os.path.join(C.CAMPAIGN, "records", "build-arms.json")


def main():
    mod = C.load_patcher()
    if os.path.isdir(ARMS_DIR):
        shutil.rmtree(ARMS_DIR)
    out = {"schema": "kv6l2-box-build-arms/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "patcher": {"path": C.PATCHER, "sha256": C.sha256(C.PATCHER)},
           "construction": "five program files + model.json per arm; no weights, no service, "
                           "no card",
           "arms": {}, "verdict": "PASS"}

    for arm in C.ARMS:
        dst = os.path.join(ARMS_DIR, arm)
        os.makedirs(os.path.join(dst, "program"), exist_ok=True)
        entry = {"role": C.ARMS[arm]["role"], "files": {}}
        for filename, src in C.arm_files(arm).items():
            if not os.path.isfile(src):
                raise SystemExit(f"missing source {src}")
            target = os.path.join(dst, "program", filename)
            shutil.copyfile(src, target)
            before = open(target).read().splitlines()
            pairs, roles = C.hunk_pairs(mod, filename)
            try:
                mod.patch(target, pairs, roles)
            except SystemExit as exc:
                out["arms"][arm] = {"status": "FAIL", "error": str(exc)}
                out["verdict"] = "FAIL"
                with open(OUT, "w") as f:
                    json.dump(out, f, indent=1)
                print(f"PATCH FAILED {arm}/{filename}: {exc}")
                return 1
            entry["files"][filename] = {
                "source_path": src,
                "source_sha256": C.sha256(src),
                "arm_path": target,
                "arm_sha256": C.sha256(target),
                "hunk_count": len(pairs),
                "source_lines": len(before),
                "arm_lines": len(open(target).read().splitlines()),
            }
        # model.json: the patcher's own transform
        mj_src = C.MODEL_JSON
        mj_dst = os.path.join(dst, "model.json")
        shutil.copyfile(mj_src, mj_dst)
        mod.model_json(mj_dst, arm)
        mj = json.load(open(mj_dst))
        entry["model_json"] = {
            "source_path": mj_src,
            "source_sha256": C.sha256(mj_src),
            "arm_sha256": C.sha256(mj_dst),
            "sequence_service": (mj.get("services") or {}).get("sequence"),
            "variant_sequence_config": ((mj.get("variants") or {}).get("gguf") or {})
            .get("services", {}).get("sequence", {}).get("config"),
            "presets_sequence": (mj.get("presets") or {}).get("sequence"),
        }
        out["arms"][arm] = entry

    # model.json must be byte-identical across arms (the transform does not name the arm)
    shas = {a: out["arms"][a]["model_json"]["arm_sha256"] for a in out["arms"]}
    out["checks"] = {"model_json_identical_across_arms": {
        "shas": shas, "identical": len(set(shas.values())) == 1}}
    if len(set(shas.values())) != 1:
        out["verdict"] = "FAIL"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for arm, e in out["arms"].items():
        deltas = " ".join(f"{f.split('.')[0]}+{v['arm_lines'] - v['source_lines']}"
                          for f, v in e["files"].items())
        print(f"{arm:10s} built  {deltas}  model.json={e['model_json']['arm_sha256'][:12]}")
    print(f"model.json identical across arms: "
          f"{out['checks']['model_json_identical_across_arms']['identical']}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())