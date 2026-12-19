#!/usr/bin/env python3
"""Card-free anchor census for the docs/23 L2 capture instrument (kv6 plan, 2026-12-19).

What it does, and what it cannot do
-----------------------------------
The L2 instrument is `inkling:bin/kl-patch-seq.py`: it turns a card package into a
`kind: sequence` capture package with five anchored patches (llm, storage, prepare,
control, service).  `patch()` refuses any anchor that does not occur exactly once, which
is the correct behaviour on the box but tells a *planning* lane nothing until the package
is on disk.  This script imports the patcher's own hunk lists (read-only, by path) and
counts every anchor in whichever program files are available **locally in this repo**.

Consequence, stated up front: only `llm.loom` and `storage.loom` exist in the repo for the
APU arms (the kv6/int8 port outputs).  `prepare.loom`, `control.loom`, `service.loom` and
`model.json` live only on strix-play inside the production package, so their anchors are
reported `NOT_AVAILABLE_LOCALLY` — a named blocker, never a pass.  A pass here means
"the two program files the format change touches accept the instrument"; it does not mean
the arm builds.

Exit codes: 0 every *tested* anchor is unique, 1 a tested anchor is not (fail closed),
2 usage/import failure.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
DEFAULT_PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"

# file -> hunk-producing function name in the patcher
HUNK_FUNCS = {
    "llm.loom": "llm_hunks",
    "storage.loom": "storage_hunks",
    "prepare.loom": "prepare_hunks",
    "control.loom": "control_hunks",
    "service.loom": "service_hunks",
}

# Arms this plan cares about.  `llm` = the KV-carrying program, `storage` = KV geometry.
ARMS = {
    "A_int8so": {  # arm A control: the deployed int8 scale_out program
        "llm": f"{C2}/kvint8-apu-port-20261217/out/llm.int8so.loom",
        "storage": f"{C2}/kvint8-apu-port-20261217/out/storage.int8.loom",
        "role": "control (deployed, ledger row 25 program family)",
    },
    "B_int6g16": {  # arm B, fixed 6-bit base: the format-representative program
        "llm": f"{C2}/kv6-apu-port-fix-20261219/out/llm.int6g16.loom",
        "storage": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom",
        "role": "treatment, format base (writer L1 PASS after the W2/high2 fix)",
    },
    "B_int6opt": {  # arm B', optimized candidate (same 6-bit format)
        "llm": f"{C2}/kv6-optimized-combine-20261219/out/llm.int6opt.loom",
        "storage": f"{C2}/kv6-optimized-combine-20261219/out/storage.int6g16.loom",
        "role": "treatment, optimized candidate (optional third arm; same storage as B)",
    },
    "C_fp8": {  # OPTIONAL, non-decisional: the pre-int8 fp8-KV APU program
        "llm": f"{C2}/s52-restore-20261212/programs/base.loom",
        "storage": f"{C2}/apu-rebase-20261206/out/storage.rebase-fp8.loom",
        "role": "optional anchor-reproduction arm (fp8 KV, sha c8ab834b/5133094f): its KL is "
                "vs fp8, not vs f16, so it can cross-check the additive s_out model but it "
                "decides nothing",
    },
}


def load_patcher(path):
    if not os.path.isfile(path):
        sys.exit(f"patcher not found: {path}")
    spec = importlib.util.spec_from_file_location("kl_patch_seq", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)  # module-level code only defines functions/constants
    except Exception as exc:  # noqa: BLE001
        sys.exit(f"cannot import patcher {path}: {type(exc).__name__}: {exc}")
    return mod


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hunk_pairs(mod, filename):
    """Normalise the patcher's hunk producers to a list of (old, new).

    Shapes in kl-patch-seq.py: llm/storage/prepare/service_hunks() return a list of
    (old, new) pairs; control_hunks() returns (hunks, roles) where hunks is that same
    list of pairs. Both are handled rather than assumed.
    """
    ret = getattr(mod, HUNK_FUNCS[filename])()
    if isinstance(ret, tuple) and len(ret) == 2 and isinstance(ret[0], list):
        ret = ret[0]  # control_hunks -> (hunks, roles)
    pairs = []
    for item in ret:
        if isinstance(item, tuple) and len(item) >= 2:
            pairs.append((item[0], item[1]))
        else:
            raise SystemExit(f"{filename}: unexpected hunk shape {type(item).__name__}")
    return pairs


def census_file(mod, path, filename):
    """Count every anchor of `filename`'s hunks in one program file."""
    hunks = [old for old, _new in _hunk_pairs(mod, filename)]
    with open(path, "r") as f:
        text = f.read()
    rows = []
    ok = True
    for i, old in enumerate(hunks):
        if hasattr(old, "findall"):  # the patcher's regex anchors
            n = len(old.findall(text))
            kind = "regex"
            preview = old.pattern.splitlines()[0][:96]
        else:
            n = text.count(old)
            kind = "literal"
            preview = old.splitlines()[0][:96] if old else ""
        ok = ok and (n == 1)
        rows.append({"hunk": i, "anchor_kind": kind, "occurrences": n,
                     "unique": n == 1, "first_line": preview,
                     "anchor_lines": (len(old.pattern.splitlines())
                                      if kind == "regex" else len(old.splitlines()))})
    return {"path": path, "sha256": sha256(path), "file_bytes": os.path.getsize(path),
            "hunk_count": len(hunks), "all_unique": ok, "hunks": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--patcher", default=DEFAULT_PATCHER)
    ap.add_argument("--package", action="append", default=[],
                    help="base package dir on the box (repeatable). Its program/"
                         "{prepare,control,service}.loom are censused too — the three files "
                         "the repo does not carry. Without it those anchors stay "
                         "NOT_AVAILABLE_LOCALLY, which is a blocker, not a pass.")
    ap.add_argument("--out", default=f"{os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))}/records/anchor-census.json")
    a = ap.parse_args()

    mod = load_patcher(a.patcher)
    patcher_sha = sha256(a.patcher)
    out = {
        "schema": "kv6l2-anchor-census/1",
        "generated_utc": None,
        "patcher": {"path": a.patcher, "sha256": patcher_sha},
        "scope_note": (
            "Only llm.loom and storage.loom of an APU arm exist in this repo. prepare.loom, "
            "control.loom, service.loom and model.json live only in the strix-play package "
            "(shas pinned in kvint8-apu-port-20261217/records/g0-pins.txt); their anchors are "
            "NOT_AVAILABLE_LOCALLY, which is a blocker, not a pass."),
        "arms": {},
        "files_not_available_locally": {
            "prepare.loom": {
                "box_sha256": "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb",
                "source": "tools/c2/kvint8-apu-port-20261217/records/g0-pins.txt:26"},
            "control.loom": {
                "box_sha256": "ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd",
                "source": "tools/c2/kvint8-apu-port-20261217/records/g0-pins.txt:25"},
            "service.loom": {
                "box_sha256": "5dcd083b26d98f39b3215f9f47b9acfaa08e62df406718cdb92aa0684323f7db",
                "source": "tools/c2/kvint8-apu-port-20261217/records/g0-pins.txt:27"},
            "model.json": {
                "box_sha256": "9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411",
                "source": "tools/c2/kvint8-apu-port-20261217/records/g0-pins.txt:28"},
        },
    }
    import time
    out["generated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    all_ok = True
    for arm, spec in ARMS.items():
        entry = {"role": spec["role"], "files": {}}
        for kind in ("llm", "storage"):
            path = spec[kind]
            filename = f"{kind}.loom"
            if not os.path.isfile(path):
                entry["files"][filename] = {"status": "MISSING_FILE", "path": path}
                all_ok = False
                continue
            r = census_file(mod, path, filename)
            r["status"] = "TESTED"
            entry["files"][filename] = r
            all_ok = all_ok and r["all_unique"]
        for missing in ("prepare.loom", "control.loom", "service.loom"):
            entry["files"][missing] = {
                "status": "NOT_AVAILABLE_LOCALLY",
                "reason": "lives only in the strix-play package; anchor must be counted on the box",
                "box_sha256": out["files_not_available_locally"][missing]["box_sha256"]}
        out["arms"][arm] = entry

    # box packages: the three files the repo does not carry
    out["box_packages"] = {}
    for pkg in a.package:
        entry = {"package": pkg, "files": {}}
        for filename in ("prepare.loom", "control.loom", "service.loom"):
            path = os.path.join(pkg, "program", filename)
            if not os.path.isfile(path):
                entry["files"][filename] = {"status": "MISSING_FILE", "path": path}
                all_ok = False
                continue
            r = census_file(mod, path, filename)
            r["status"] = "TESTED"
            entry["files"][filename] = r
            all_ok = all_ok and r["all_unique"]
        out["box_packages"][pkg] = entry

    scope = "ALL_FIVE_FILES" if out["box_packages"] and all_ok else "PARTIAL"
    out["verdict"] = ("PASS_" + scope) if all_ok else "FAIL"
    out["scope"] = scope
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    # console table
    print(f"patcher {patcher_sha[:12]}  {a.patcher}")
    for arm, e in out["arms"].items():
        for filename, r in e["files"].items():
            if r["status"] != "TESTED":
                print(f"{arm:10s} {filename:14s} {r['status']}")
                continue
            flags = " ".join(f"h{h['hunk']}={h['occurrences']}" for h in r["hunks"])
            print(f"{arm:10s} {filename:14s} TESTED hunks={r['hunk_count']} "
                  f"unique={r['all_unique']} {flags} sha={r['sha256'][:12]}")
    for pkg, e in out["box_packages"].items():
        for filename, r in e["files"].items():
            if r["status"] != "TESTED":
                print(f"BOX {pkg[-28:]:28s} {filename:14s} {r['status']}")
                continue
            flags = " ".join(f"h{h['hunk']}={h['occurrences']}" for h in r["hunks"])
            print(f"BOX {pkg[-28:]:28s} {filename:14s} TESTED hunks={r['hunk_count']} "
                  f"unique={r['all_unique']} {flags}")
    print(f"VERDICT {out['verdict']}  -> {a.out}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())