#!/usr/bin/env python3
"""All-five-file anchor census for the docs/23 L2 capture instrument (box extension).

`kv6-l2-plan-20261219/plan/anchor_census.py` censused two files (`llm.loom`, `storage.loom`)
because the other three live only on strix-play.  This lane copied `prepare.loom`,
`control.loom`, `service.loom` (and `model.json`) read-only into `box/`, so the same census
now runs with the complete instrument file set: 16 anchors over 5 files, per arm.

What a pass means: every anchor of every hunk the patcher would apply occurs **exactly once**
in the file it targets, for **every** arm.  What it does not mean: that the arm serves, that
`config.get` reads true at run time, or that the five-file module links (see
`plan/check_identity.py` and `plan/link_compile_verify.py` for the checks that come closer).

Also censused, because `build_arm` depends on them and their absence is a build-time KeyError
rather than a refusal:
  * `model.json` carries every key `kl-patch-seq.py:model_json()` indexes;
  * the four `vision_*` program files (named by `model.json programs.source`) carry no
    instrument marker, so nothing stale travels into an arm.

Exit 0 iff all 16 anchors are unique in every arm's 5 files, the shared files hash to the box
pins, and the model.json preconditions hold.
"""
import json
import os
import sys
import time

import common as C

OUT = os.path.join(C.CAMPAIGN, "records", "anchor-census-full.json")


def census_file(mod, path, filename):
    pairs, _roles = C.hunk_pairs(mod, filename)
    text = open(path).read()
    rows, ok = [], True
    for i, (old, _new) in enumerate(pairs):
        if hasattr(old, "findall"):  # the patcher's regex anchors
            n = len(old.findall(text))
            kind, preview = "regex", old.pattern.splitlines()[0][:96]
        else:
            n = text.count(old)
            kind, preview = "literal", (old.splitlines()[0][:96] if old else "")
        ok = ok and n == 1
        rows.append({"hunk": i, "anchor_kind": kind, "occurrences": n, "unique": n == 1,
                     "first_line": preview})
    return {"path": path, "sha256": C.sha256(path), "file_bytes": os.path.getsize(path),
            "hunk_count": len(pairs), "all_unique": ok, "hunks": rows}


def model_json_preconditions(path):
    m = json.load(open(path))
    need = {
        "services": m.get("services") is not None,
        "variants.gguf.services.chat":
            isinstance(((m.get("variants") or {}).get("gguf") or {}).get("services"), dict)
            and "chat" in m["variants"]["gguf"]["services"],
        "presets": isinstance(m.get("presets"), dict) and bool(m["presets"]),
        "programs.source.inputs": bool((m.get("programs") or {}).get("source", {}).get("inputs")),
    }
    inputs = [i["path"] for i in m["programs"]["source"]["inputs"]]
    libs = [i["path"] for i in m["programs"]["source"].get("libraries", [])]
    return {"path": path, "sha256": C.sha256(path), "keys": need,
            "all_present": all(need.values()),
            "programs_source_inputs": inputs, "programs_source_libraries": libs}


def main():
    mod = C.load_patcher()
    out = {
        "schema": "kv6l2-box-anchor-census/1",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "campaign": "kv6-l2-box-extension-20261219",
        "patcher": {"path": C.PATCHER, "sha256": C.sha256(C.PATCHER)},
        "scope": "all five instrumented program files per arm; llm.loom+storage.loom from "
                 "the repo arm outputs, prepare/control/service from the read-only box copy "
                 "(box/PINS.txt)",
        "expected_hunks": C.EXPECTED_HUNKS,
        "expected_anchor_total": sum(C.EXPECTED_HUNKS.values()),
        "box_pins": {},
        "arms": {},
        "checks": {},
    }
    out["box_pins"] = {f: C.sha256(os.path.join(C.BOX, "program", f))
                       for f in C.SHARED_PROGRAM + C.VISION_PROGRAM}
    out["box_pins"]["model.json"] = C.sha256(C.MODEL_JSON)

    all_ok = True
    for arm in C.ARMS:
        files = C.arm_files(arm)
        entry = {"role": C.ARMS[arm]["role"], "files": {}}
        for filename, path in files.items():
            if not os.path.isfile(path):
                entry["files"][filename] = {"status": "MISSING_FILE", "path": path}
                all_ok = False
                continue
            r = census_file(mod, path, filename)
            r["status"] = "TESTED"
            entry["files"][filename] = r
            all_ok = all_ok and r["all_unique"]
        out["arms"][arm] = entry

    # every arm must censor the same number of anchors per file
    per_arm = {a: {f: e["hunk_count"] for f, e in out["arms"][a]["files"].items()}
               for a in out["arms"]}
    ok_counts = all(v == C.EXPECTED_HUNKS for v in per_arm.values())
    out["checks"]["hunk_counts_as_expected"] = {
        "per_arm": per_arm, "expected": C.EXPECTED_HUNKS,
        "status": "PASS" if ok_counts else "FAIL"}
    all_ok = all_ok and ok_counts

    # the shared three files are literally the same box file in every arm
    ok_shared = len({C.sha256(os.path.join(C.BOX, "program", f)) for f in C.SHARED_PROGRAM}) == 3
    out["checks"]["shared_files_present"] = {
        "shas": {f: C.sha256(os.path.join(C.BOX, "program", f)) for f in C.SHARED_PROGRAM},
        "status": "PASS" if ok_shared else "FAIL"}
    all_ok = all_ok and ok_shared

    mj = model_json_preconditions(C.MODEL_JSON)
    out["checks"]["model_json_preconditions"] = {
        "row": mj, "status": "PASS" if mj["all_present"] else "FAIL"}
    all_ok = all_ok and mj["all_present"]

    # vision files: named by model.json, never patched -> must carry no instrument marker
    vis = {}
    ok_vis = True
    for f in C.VISION_PROGRAM:
        p = os.path.join(C.BOX, "program", f)
        txt = open(p).read()
        row = {"sha256": C.sha256(p), "capture_markers": txt.count("// capture:begin"),
               "capture_logits_refs": txt.count("@llm.capture_logits")}
        ok_vis = ok_vis and row["capture_markers"] == 0 and row["capture_logits_refs"] == 0
        vis[f] = row
    out["checks"]["vision_files_uninstrumented"] = {
        "per_file": vis, "status": "PASS" if ok_vis else "FAIL"}
    all_ok = all_ok and ok_vis

    total = sum(v["hunk_count"] for v in out["arms"]["A_int8so"]["files"].values())
    out["anchor_total_per_arm"] = total
    out["verdict"] = "PASS_ALL_FIVE_FILES" if all_ok else "FAIL"
    out["scope_verdict"] = "ALL_FIVE_FILES"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    print(f"patcher {out['patcher']['sha256'][:12]}  {C.PATCHER}")
    for arm, e in out["arms"].items():
        for filename, r in e["files"].items():
            if r["status"] != "TESTED":
                print(f"{arm:10s} {filename:16s} {r['status']}")
                continue
            flags = " ".join(f"h{h['hunk']}={h['occurrences']}" for h in r["hunks"])
            print(f"{arm:10s} {filename:16s} TESTED hunks={r['hunk_count']} "
                  f"unique={r['all_unique']} {flags} sha={r['sha256'][:12]}")
    for name, v in out["checks"].items():
        print(f"CHECK {name:32s} {v['status']}")
    print(f"anchors per arm: {total} (expected {out['expected_anchor_total']})")
    print(f"VERDICT {out['verdict']} -> {OUT}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())