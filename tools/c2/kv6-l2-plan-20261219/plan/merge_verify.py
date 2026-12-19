#!/usr/bin/env python3
"""Text->bytecode module verification for the capture instrument (card-free, no ROCm).

`loom-serve` compiles the package's five program files as one module, so a per-file
`loom-compile --root=` is not a valid check for the host-side files (`storage.loom` alone
fails with `SYMBOL/007: config '@llm.logits' requires an exact definition`, measured).
`loom-link --mode=merge --to=bc` converts the text module(s) to bytecode — the "the complete
module is verified before output is written" conversion the fp4 L2 lane used as its
full-module verify — and it does resolve the llm.loom config definitions that storage.loom
declares.

Scope: two of the five package files (llm.loom + storage.loom) exist in this repo.  This is
therefore a *partial* module verify: it proves the instrumented pair parses and links, not
that the five-file package serves.  Reported as PARTIAL, never as a serve verdict.

Variants verified per arm:
  src      the unpatched source pair
  patched  the stock instrument (storage extension gated on llm.capture_logits)
  uncond   the pre-registered fallback (extension unconditional, KL-CAPTURE-NOTES §1 (a))

Writes records/merge-verify.json; exit 0 iff every merge succeeds and the uncond variant's
instrument text is identical across arms.
"""
import difflib
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
C2 = "/home/user/projects/loom-optimized/tools/c2"
ARMS = os.path.join(CAMPAIGN, "tmp", "arms")
COMPILE = os.path.join(CAMPAIGN, "tmp", "compile")
OUT = os.path.join(CAMPAIGN, "records", "merge-verify.json")
LOOM_LINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"

SOURCES = {
    "A_int8so": {
        "llm.loom": f"{C2}/kvint8-apu-port-20261217/out/llm.int8so.loom",
        "storage.loom": f"{C2}/kvint8-apu-port-20261217/out/storage.int8.loom"},
    "B_int6g16": {
        "llm.loom": f"{C2}/kv6-apu-port-fix-20261219/out/llm.int6g16.loom",
        "storage.loom": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom"},
    "B_int6opt": {
        "llm.loom": f"{C2}/kv6-optimized-combine-20261219/out/llm.int6opt.loom",
        "storage.loom": f"{C2}/kv6-apu-port-fix-20261219/out/storage.int6g16.loom"},
    # OPTIONAL, non-decisional anchor arm (fp8 KV, pre-int8 program)
    "C_fp8": {
        "llm.loom": f"{C2}/s52-restore-20261212/programs/base.loom",
        "storage.loom": f"{C2}/apu-rebase-20261206/out/storage.rebase-fp8.loom"},
}


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def merge(files, tag):
    out = os.path.join(COMPILE, f"{tag}.merge.loombc")
    cmd = [LOOM_LINK, "--mode=merge", "--to=bc", *files, f"--output={out}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    row = {"tag": tag, "inputs": files, "rc": r.returncode,
           "stdout": r.stdout[-1500:], "stderr": r.stderr[-3000:]}
    if os.path.isfile(out):
        row["loombc_sha256"] = sha256(out)
        row["loombc_bytes"] = os.path.getsize(out)
    return row


def added_removed(a_lines, b_lines):
    sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    added, removed = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            added.extend(b_lines[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(a_lines[i1:i2])
    return added, removed


def main():
    os.makedirs(COMPILE, exist_ok=True)
    out = {"schema": "kv6l2-merge-verify/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "tool": LOOM_LINK,
           "scope": "llm.loom + storage.loom of each arm (2 of the package's 5 programs; "
                    "prepare/control/service/model.json are strix-play only)",
           "rows": {}, "checks": {}, "verdict": "PARTIAL"}
    ok = True
    for arm, src in SOURCES.items():
        arm_rows = {}
        for variant in ("src", "patched", "uncond"):
            if variant == "src":
                files = [src["llm.loom"], src["storage.loom"]]
                tag = f"{arm}.src"
            elif variant == "patched":
                files = [os.path.join(ARMS, arm, "program", "llm.loom"),
                         os.path.join(ARMS, arm, "program", "storage.loom")]
                tag = f"{arm}.patched"
            else:
                files = [os.path.join(ARMS, arm, "program", "llm.loom"),
                         os.path.join(ARMS, f"{arm}-uncond", "program", "storage.loom")]
                tag = f"{arm}.uncond"
            row = merge(files, tag)
            arm_rows[variant] = row
            ok = ok and row["rc"] == 0
        out["rows"][arm] = arm_rows

    out["checks"]["merge_rc_zero"] = {"status": "PASS" if ok else "FAIL",
                                      "rows": {a: {v: r["rc"] for v, r in rr.items()}
                                               for a, rr in out["rows"].items()}}

    # fallback identity: the uncond instrument text inserted into each arm must be identical
    inst = {}
    ok2 = True
    for arm, src in SOURCES.items():
        added, removed = added_removed(
            open(src["storage.loom"]).read().splitlines(),
            open(os.path.join(ARMS, f"{arm}-uncond", "program", "storage.loom")).read().splitlines())
        inst[arm] = {"added": len(added), "removed": len(removed),
                     "added_sha": hashlib.sha256("\n".join(added).encode()).hexdigest()[:16],
                     "removed_sha": hashlib.sha256("\n".join(removed).encode()).hexdigest()[:16]}
    sigs = {(v["added_sha"], v["removed_sha"], v["added"], v["removed"]) for v in inst.values()}
    ok2 = len(sigs) == 1
    out["checks"]["uncond_instrument_identical_across_arms"] = {
        "per_arm": inst, "status": "PASS" if ok2 else "FAIL"}

    ok3 = all(r["rc"] == 0 for a in out["rows"] for r in out["rows"][a].values())
    out["verdict"] = "PARTIAL_PASS" if (ok and ok2 and ok3) else "FAIL"
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for arm, rr in out["rows"].items():
        for variant, r in rr.items():
            print(f"{arm:10s} {variant:8s} rc={r['rc']} bytes={r.get('loombc_bytes')} "
                  f"sha={str(r.get('loombc_sha256'))[:12]}")
    print("uncond instrument identical across arms:",
          out["checks"]["uncond_instrument_identical_across_arms"]["status"])
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if out["verdict"] == "PARTIAL_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())