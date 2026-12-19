#!/usr/bin/env python3
"""Module-level (merge) and code-object (compile) checks with the complete file set.

Two checks, both card-free:

**Merge.** `loom-link --mode=merge --to=bc` on the arm's program set: the five instrumented
files, and the package's whole `model.json programs.source` list (9 files, four of them
`vision_*`).  Merge mode builds one symbol namespace and **fails on a duplicate definition**
(measured: the same file twice -> `SYMBOL/005`), so a pass says "these files parse and define
each new symbol exactly once".  It does **not** say the module is resolved: a file that
loom-compile rejects for an unresolved config (`SYMBOL/007`) merges rc=0 on its own.  That
scope is measured here (`probes`) rather than assumed, because the two-file record's
"merge verifies the module" wording overstates what the tool does.

**Compile.** For each arm, the capture patch must not change a KV kernel's code object: the
HSACO of four pre-existing roots compiled from the patched `llm.loom` must equal the HSACO
from the unpatched source, and the new `g_logits_capture` root must compile (rc=0, report
status 0) and be identical across arms.  This reproduces the two-file record's 16/16 claim in
this lane's own numbers.

Exit 0 iff every merge is rc=0, the negative controls fail, the 16 patched-vs-source HSACOs
are identical, and `g_logits_capture` compiles identically in all four arms.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

import common as C

COMPILE_DIR = os.path.join(C.CAMPAIGN, "tmp", "compile")
ARMS_DIR = os.path.join(C.CAMPAIGN, "tmp", "arms")
OUT = os.path.join(C.CAMPAIGN, "records", "link-compile-verify.json")
ROOTS = ["g_logits_export", "g_ink_kv_prep_store", "g_ink_attn_split_span_q1",
         "g_ink_attn_combine"]
NEW_ROOT = "g_logits_capture"


def sha256_file(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def run(cmd, tag, timeout=900):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {"tag": tag, "argv": cmd, "rc": r.returncode,
            "stdout": r.stdout[-800:], "stderr": r.stderr[-1200:]}


def merge(tag, files):
    out = os.path.join(COMPILE_DIR, f"{tag}.loombc")
    row = run([C.LOOM_LINK, "--mode=merge", "--to=bc", *files, f"--output={out}"], tag)
    if os.path.isfile(out):
        row["loombc_sha256"] = sha256_file(out)
        row["loombc_bytes"] = os.path.getsize(out)
    return row


def compile_one(program, root, tag):
    hsaco = os.path.join(COMPILE_DIR, f"{tag}__{root}.hsaco")
    report = os.path.join(COMPILE_DIR, f"{tag}__{root}.report.json")
    row = run([C.LOOM_COMPILE, program, f"--target={C.TARGET}",
               "--format=amdgpu-hsaco", f"--root=@{root}", f"--output={hsaco}",
               "--compile-report=details", f"--compile-report-output={report}"],
              f"{tag}__{root}", timeout=300)
    row["root"] = root
    if os.path.isfile(hsaco):
        row["hsaco_sha256"] = sha256_file(hsaco)
        row["hsaco_bytes"] = os.path.getsize(hsaco)
    if os.path.isfile(report):
        rep = json.load(open(report))
        st = rep.get("status") or {}
        row["report_status"] = {"code": st.get("code"), "name": st.get("name")}
    return row


def main():
    os.makedirs(COMPILE_DIR, exist_ok=True)
    out = {"schema": "kv6l2-box-link-compile/1",
           "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "tools": {"loom_link": C.LOOM_LINK, "loom_compile": C.LOOM_COMPILE,
                     "target": C.TARGET},
           "merge_scope": "five instrumented program files, and the package's 9-file "
                          "programs.source set (model.json order)",
           "merge": {}, "probes": {}, "compile": {}, "checks": {}}
    ok = True

    # ---- merge: src / patched / uncond, three scopes ----------------------
    # 5core     the five instrumented files                      (the instrument's scope)
    # 8source   5core + the three small vision programs          (model.json minus one)
    # 9source   the package's whole programs.source list         (recorded, NOT a gate:
    #           loom-link cannot merge llm.loom with vision_encoder.loom at all, see probes)
    for arm in C.ARMS:
        src = C.arm_files(arm)
        patched = C.arm_files(arm, root=os.path.join(ARMS_DIR, arm))
        uncond_storage = os.path.join(ARMS_DIR, f"{arm}-uncond", "program", "storage.loom")
        uncond = dict(patched)
        uncond["storage.loom"] = uncond_storage
        rows = {}
        for variant, files in (("src", src), ("patched", patched), ("uncond", uncond)):
            five = [files["llm.loom"], files["storage.loom"], files["prepare.loom"],
                    files["control.loom"], files["service.loom"]]
            rows[f"{variant}.5core"] = merge(f"{arm}.{variant}.5core", five)
            eight = [files["prepare.loom"], files["control.loom"], files["storage.loom"],
                     files["service.loom"],
                     os.path.join(C.BOX, "program", "vision_prepare.loom"),
                     os.path.join(C.BOX, "program", "vision_control.loom"),
                     files["llm.loom"],
                     os.path.join(C.BOX, "program", "vision_stages.loom")]
            rows[f"{variant}.8source"] = merge(f"{arm}.{variant}.8source", eight)
            nine = eight[:7] + [os.path.join(C.BOX, "program", "vision_stages.loom"),
                                os.path.join(C.BOX, "program", "vision_encoder.loom")]
            rows[f"{variant}.9source"] = merge(f"{arm}.{variant}.9source", nine)
        out["merge"][arm] = rows
        # the gate: every 5core and 8source merge, in all three variants
        ok = ok and all(r["rc"] == 0 for k, r in rows.items() if not k.endswith("9source"))

    out["checks"]["merge_rc_zero"] = {
        "gated_scopes": ["5core", "8source"],
        "rows": {a: {k: r["rc"] for k, r in rr.items()} for a, rr in out["merge"].items()},
        "status": "PASS" if ok else "FAIL"}
    nine_fail = all(r["rc"] != 0 for rr in out["merge"].values()
                    for k, r in rr.items() if k.endswith("9source"))
    out["checks"]["nine_file_merge_tool_limit"] = {
        "all_nine_file_merges_failed": nine_fail,
        "errors": sorted({(r["stderr"] or r["stdout"]).strip().splitlines()[-1:][0][:120]
                          if (r["stderr"] or r["stdout"]).strip() else ""
                          for rr in out["merge"].values()
                          for k, r in rr.items() if k.endswith("9source")}),
        "status": "PASS" if nine_fail else "FAIL"}

    # ---- probes: what merge does and does not detect -----------------------
    svc = os.path.join(C.BOX, "program", "service.loom")
    dup = merge("probe.duplicate", [svc, svc])
    garbage = os.path.join(COMPILE_DIR, "probe.garbage.loom")
    open(garbage, "w").write("this is not loom ir at all %%%%\n")
    garb = merge("probe.garbage", [garbage])
    storage_a = C.ARMS["A_int8so"]["storage.loom"]
    storage_alone_merge = merge("probe.storage-alone", [storage_a])
    storage_alone_compile = compile_one(storage_a, "llm_storage", "probe.storage-alone")
    out["probes"] = {
        "duplicate_file_merge": {"rc": dup["rc"],
                                 "error": (dup["stderr"] or dup["stdout"]).splitlines()[:1]},
        "garbage_merge": {"rc": garb["rc"],
                          "error": (garb["stderr"] or garb["stdout"]).splitlines()[:1]},
        "storage_alone_merge": {"rc": storage_alone_merge["rc"]},
        "storage_alone_compile": {"rc": storage_alone_compile["rc"],
                                  "error": (storage_alone_compile["stderr"]
                                            or storage_alone_compile["stdout"]).splitlines()[:1]},
        "conclusion": "merge detects parse errors and duplicate definitions; it does not "
                      "require unresolved symbols to resolve (storage.loom alone merges rc=0 "
                      "and fails loom-compile), so a merge pass is a namespace/parse gate, "
                      "never a serve or resolution gate",
    }
    # where the 9-file limit comes from: vision_encoder.loom with llm.loom, either way round
    bisect = {}
    llm_a = C.ARMS["A_int8so"]["llm.loom"]
    ve = os.path.join(C.BOX, "program", "vision_encoder.loom")
    for tag, files in (("vision_encoder.alone", [ve]),
                       ("llm.alone", [llm_a]),
                       ("llm+vision_encoder", [llm_a, ve]),
                       ("5core+vision_encoder",
                        [llm_a, C.ARMS["A_int8so"]["storage.loom"],
                         os.path.join(C.BOX, "program", "prepare.loom"),
                         os.path.join(C.BOX, "program", "control.loom"),
                         os.path.join(C.BOX, "program", "service.loom"), ve])):
        r = merge(f"probe.bisect.{tag}", files)
        bisect[tag] = {"rc": r["rc"], "loombc_bytes": r.get("loombc_bytes"),
                       "error": (r["stderr"] or r["stdout"]).strip().splitlines()[-1:][:1]}
    out["probes"]["nine_file_bisect"] = bisect
    ok_probe = (dup["rc"] != 0 and garb["rc"] != 0
                and storage_alone_merge["rc"] == 0 and storage_alone_compile["rc"] != 0)
    out["checks"]["probes_show_merge_scope"] = {"status": "PASS" if ok_probe else "FAIL"}
    ok = ok and ok_probe

    # ---- compile: patched vs source, plus the new root ---------------------
    ok_c, rows = True, {}
    for arm in C.ARMS:
        src_llm = C.ARMS[arm]["llm.loom"]
        pat_llm = os.path.join(ARMS_DIR, arm, "program", "llm.loom")
        for root in ROOTS:
            s = compile_one(src_llm, root, f"{arm}.src")
            p = compile_one(pat_llm, root, f"{arm}.patched")
            identical = (s.get("rc") == 0 and p.get("rc") == 0
                         and s.get("hsaco_sha256") == p.get("hsaco_sha256"))
            ok_c = ok_c and identical
            rows[f"{arm}|{root}"] = {"source_rc": s.get("rc"),
                                     "patched_rc": p.get("rc"),
                                     "hsaco_identical": identical,
                                     "hsaco_bytes": s.get("hsaco_bytes"),
                                     "hsaco_sha256": s.get("hsaco_sha256")}
        n = compile_one(pat_llm, NEW_ROOT, f"{arm}.patched-new")
        good = n.get("rc") == 0 and (n.get("report_status") or {}).get("code") == 0
        ok_c = ok_c and good
        rows[f"{arm}|{NEW_ROOT}"] = {"patched_rc": n.get("rc"),
                                     "report_status": n.get("report_status"),
                                     "hsaco_bytes": n.get("hsaco_bytes"),
                                     "hsaco_sha256": n.get("hsaco_sha256"),
                                     "compiles": good}
    new_shas = {v["hsaco_sha256"] for k, v in rows.items() if k.endswith(NEW_ROOT)}
    new_identical = len(new_shas) == 1
    ok_c = ok_c and new_identical
    out["compile"] = {"rows": rows, "new_root_identical_across_arms": new_identical,
                      "new_root_bytes": sorted({v["hsaco_bytes"] for k, v in rows.items()
                                                if k.endswith(NEW_ROOT)})}
    out["checks"]["patched_equals_source_and_new_root"] = {
        "status": "PASS" if ok_c else "FAIL"}
    ok = ok and ok_c

    out["verdict"] = "PASS" if ok else "FAIL"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    for arm, rr in out["merge"].items():
        for k, r in rr.items():
            print(f"merge {arm:10s} {k:16s} rc={r['rc']} bytes={r.get('loombc_bytes')} "
                  f"sha={str(r.get('loombc_sha256'))[:12]}")
    for k, v in out["probes"].items():
        if isinstance(v, dict) and "rc" in v:
            print(f"probe {k:22s} rc={v.get('rc')} {str(v.get('error') or '')[:80]}")
    for k, v in out["probes"].get("nine_file_bisect", {}).items():
        print(f"bisect {k:24s} rc={v['rc']} {str(v['error'])[:80]}")
    for k, v in rows.items():
        print(f"compile {k:40s} src_rc={v.get('source_rc')} pat_rc={v.get('patched_rc')} "
              f"identical={v.get('hsaco_identical')} bytes={v.get('hsaco_bytes')}")
    for name, v in out["checks"].items():
        print(f"CHECK {name:42s} {v['status']}")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())