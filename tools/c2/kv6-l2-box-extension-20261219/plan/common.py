#!/usr/bin/env python3
"""Shared constants for the kv6 L2 box extension (2026-12-19).

One difference from `kv6-l2-plan-20261219/plan/`: the five-file set.  `prepare.loom`,
`control.loom` and `service.loom` were copied read-only from strix-play into `box/program/`
(`box/PINS.txt` records the remote path and both shas), so every arm can now be assembled
and censused as a *package* instead of a (llm, storage) pair.

`model.json` is `box/model.json`.  The four `vision_*` program files came along because the
package's own `model.json programs.source` names them: an arm is a copy of the whole
package, so a module-level check that ignores them is checking a subset.
"""
import hashlib
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
BOX = os.path.join(CAMPAIGN, "box")
C2 = "/home/user/projects/loom-optimized/tools/c2"
PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
LOOM_LINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"
LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
TARGET = "amdgpu:gfx1151"

# arms: llm.loom + storage.loom differ (repo copies of the campaign outputs);
# everything else is the box package, byte-identical in every arm.
ARMS = {
    "A_int8so": {  # control: what strix-play serves today (ledger row 25 family)
        "llm.loom": f"{C2}/kvint8-apu-port-20261217/out/llm.int8so.loom",
        "storage.loom": f"{C2}/kvint8-apu-port-20261217/out/storage.int8.loom",
        "role": "control, deployed int8-g32",
    },
    "B_int6g16": {  # treatment: the format-representative kv6 base
        "llm.loom": f"{C2}/kv6-apu-port-fix-20261219/out/llm.int6g16.loom",
        "storage.loom": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom",
        "role": "treatment, kv6 g16 base",
    },
    "B_int6opt": {  # optional third arm, same format as B
        "llm.loom": f"{C2}/kv6-optimized-combine-20261219/out/llm.int6opt.loom",
        "storage.loom": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom",
        "role": "treatment, kv6 g16 q1/q2/q4 optimized (optional)",
    },
    "C_fp8": {  # optional, non-decisional fp8 anchor arm
        "llm.loom": f"{C2}/s52-restore-20261212/programs/base.loom",
        "storage.loom": f"{C2}/apu-rebase-20261206/out/storage.rebase-fp8.loom",
        "role": "optional non-decisional fp8-KV anchor",
    },
}

# files every arm shares, copied read-only from the production APU package
SHARED_PROGRAM = ("prepare.loom", "control.loom", "service.loom")
VISION_PROGRAM = ("vision_prepare.loom", "vision_control.loom",
                  "vision_stages.loom", "vision_encoder.loom")
MODEL_JSON = os.path.join(BOX, "model.json")

# patcher hunk producers, per file
HUNK_FUNCS = {
    "llm.loom": "llm_hunks",
    "storage.loom": "storage_hunks",
    "prepare.loom": "prepare_hunks",
    "control.loom": "control_hunks",
    "service.loom": "service_hunks",
}
EXPECTED_HUNKS = {"llm.loom": 3, "storage.loom": 2, "prepare.loom": 5,
                  "control.loom": 5, "service.loom": 1}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_patcher(path=PATCHER):
    if not os.path.isfile(path):
        raise SystemExit(f"patcher not found: {path}")
    spec = importlib.util.spec_from_file_location("kl_patch_seq", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def hunk_pairs(mod, filename):
    """(old, new) pairs for one file, normalised across the patcher's two return shapes."""
    ret = getattr(mod, HUNK_FUNCS[filename])()
    roles = None
    if isinstance(ret, tuple) and len(ret) == 2 and isinstance(ret[0], list):
        ret, roles = ret[0], ret[1]  # control_hunks -> (hunks, roles)
    pairs = []
    for item in ret:
        if not (isinstance(item, tuple) and len(item) >= 2):
            raise SystemExit(f"{filename}: unexpected hunk shape {type(item).__name__}")
        pairs.append((item[0], item[1]))
    return pairs, roles


def arm_files(arm, root=None):
    """The five instrumented program files of `arm`.

    root=None -> the unpatched sources (llm/storage from the repo, three from the box).
    root=<dir> -> <dir>/program/<file> (a built arm).
    """
    if root is not None:
        return {f: os.path.join(root, "program", f)
                for f in ("llm.loom", "storage.loom") + SHARED_PROGRAM}
    files = {f: ARMS[arm][f] for f in ("llm.loom", "storage.loom")}
    files.update({f: os.path.join(BOX, "program", f) for f in SHARED_PROGRAM})
    return files


def source_files_9(arm):
    """The package's whole `programs.source` set, in model.json order (inputs, libraries)."""
    src = arm_files(arm)
    return [src["prepare.loom"], src["control.loom"], src["storage.loom"],
            src["service.loom"],
            os.path.join(BOX, "program", "vision_prepare.loom"),
            os.path.join(BOX, "program", "vision_control.loom"),
            src["llm.loom"],
            os.path.join(BOX, "program", "vision_stages.loom"),
            os.path.join(BOX, "program", "vision_encoder.loom")]