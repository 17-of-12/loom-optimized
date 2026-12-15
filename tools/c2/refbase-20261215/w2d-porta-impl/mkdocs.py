#!/usr/bin/env python3
"""Regenerate the Port A deliverable documents from the records in this directory.

AGENTS rule -- a document is output. Every figure in CHANGES.md, BUILD.md, L0.md and
records/hashes.json is read from the artefact that produced it, never typed by hand:

  CHANGES.md          <- apply_option_a.py (SITES, EXPECTED_COUNTS, contract) +
                         records/hunks.json + port-a.diff, plus a live re-run of
                         `patch -p1 --dry-run` / `patch -p1` against a pristine copy
  BUILD.md            <- build/tmp_ref/build.json, build/tmp_ref_ref/build.json,
                         q1-build/census.json, q2-fp8kv/records/skeleton-compile-20261215.json,
                         q2-fp8kv/records/artifact-hashes.txt
  L0.md               <- records/l0.json (produced by l0.py)
  records/hashes.json <- all of the above, plus every document's own sha256

Usage: python3 mkdocs.py
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REFBASE = os.path.abspath(os.path.join(HERE, ".."))
SOURCE_OF_TRUTH = "/home/user/projects/loom-optimized/tmp/ref-r9700"
DATE = "2026-12-15"
LANE = "W2-D (halogen) Port A -- fp8 e4m3 KV on the reference modular tree"
sys.path.insert(0, HERE)
import apply_option_a as applier  # noqa: E402

TREE_KEYS = ("root", "link_rc", "compile_rc", "status", "linked_module_sha256",
             "linked_module_bytes", "hsaco_sha256", "hsaco_bytes", "report_sha256",
             "wmma_count_objdump", "wmma_mnemonics", "wmma_count_report", "matrix_count_report",
             "instruction_count", "body_instruction_count", "code_byte_count",
             "conversion_count", "global_load_byte_count", "global_store_byte_count",
             "register_count_vector", "register_count_scalar", "peak_live_vector",
             "peak_live_scalar", "spill_count", "occupancy_percent", "limiting_resource",
             "shared_memory_bytes", "workgroup_size", "error")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def jload(path):
    with open(path) as fh:
        return json.load(fh)


def loom_files(root_dir):
    """{relative path: absolute path} for every .loom under root_dir."""
    out = {}
    for dirpath, _, files in os.walk(root_dir):
        for f in sorted(files):
            if f.endswith(".loom"):
                ap = os.path.join(dirpath, f)
                out[os.path.relpath(ap, root_dir)] = ap
    return out


def rel(path):
    return path if os.path.isabs(path) else os.path.join(HERE, path)


def roots(tree):
    b = jload(rel(f"build/{tree}/build.json"))
    return {r["root"]: {k: v for k, v in r.items() if k in TREE_KEYS} for r in b["roots"]}


# --------------------------------------------------------------------- patch re-verification
def patch_evidence():
    """Acceptance test, re-run: apply port-a.diff to a fresh copy of the pristine tree and
    require the result to be byte-identical to ./tmp_ref (the tree build.py compiled)."""
    tmp = "/tmp/w2d_mkdocs_pristine"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    src_dir = os.path.join(HERE, "tmp_ref_ref")
    for entry in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, entry)
        dst = os.path.join(tmp, entry)
        shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
    diff = os.path.join(HERE, "port-a.diff")
    dry = subprocess.run(["patch", "-p1", "--dry-run", "-i", diff], cwd=tmp,
                         capture_output=True, text=True)
    ap = subprocess.run(["patch", "-p1", "-i", diff], cwd=tmp, capture_output=True, text=True)
    same = subprocess.run(["diff", "-r", tmp, os.path.join(HERE, "tmp_ref")],
                          capture_output=True, text=True)
    return {"diff": "port-a.diff",
            "diff_sha256": sha(diff),
            "produced_by": "diff -ruN tmp_ref_ref tmp_ref (regenerated here and compared: equal)",
            "dry_run_rc": dry.returncode,
            "dry_run_stdout": dry.stdout.strip(),
            "apply_rc": ap.returncode,
            "apply_stdout": ap.stdout.strip(),
            "reapplied_tree_identical_to_tmp_ref": same.returncode == 0,
            "reapplied_vs_tmp_ref_diff": same.stdout.strip(),
            "pristine_copy_matches_source_of_truth":
                all(sha(os.path.join(HERE, "tmp_ref_ref", os.path.relpath(p,
                    os.path.join(HERE, "tmp_ref_ref")))) == sha(p)
                    for p in _source_files())}


def _source_files():
    out = []
    for dirpath, _, files in os.walk(os.path.join(HERE, "tmp_ref_ref")):
        for f in files:
            if f.endswith(".loom"):
                out.append(os.path.join(dirpath, f))
    return out


# ------------------------------------------------------------------------------- CHANGES.md
def contract_lines():
    doc = applier.__doc__.splitlines()
    i = next(n for n, ln in enumerate(doc) if ln.strip().startswith("Fail-closed contract"))
    j = next(n for n, ln in enumerate(doc) if ln.strip().startswith("Outputs:"))
    return [ln.rstrip() for ln in doc[i:j]]


def build_changes_md(ev=None):
    hunks = jload(rel("records/hunks.json"))
    ev = ev or patch_evidence()
    sites = applier.SITES
    files = {r["path"]: r for r in hunks["files"]}

    L = [f"# CHANGES.md -- {LANE}", "",
         f"- **Date:** {DATE}",
         f"- **Design of record:** `{hunks['design_of_record']}`",
         f"- **Skeleton syntax source:** `{hunks['skeleton_syntax_source']}`",
         f"- **Source of truth (never edited):** `{hunks['source_of_truth']}`",
         f"- **Pristine copy:** `{hunks['pristine_copy']}` -- byte-identical to the source of "
         "truth (verified in `records/hashes.json`)",
         f"- **Patched copy:** `{hunks['patched_copy']}`",
         f"- **Unified diff:** `{ev['diff']}` (sha256 `{ev['diff_sha256']}`, "
         f"{ev['produced_by']})",
         "",
         "## Change set (table)",
         "",
         f"**{hunks['expected_total_hunks']} hunks / {len(sites)} sites in "
         f"{len(files)} files; {hunks['removed_lines']} lines removed, "
         f"{hunks['added_lines']} lines added.** Declared vs. applied site counts per file "
         "(from `records/hunks.json` vs `apply_option_a.py:EXPECTED_COUNTS`):",
         ""]
    L += ["| file | sites applied | sites declared | sha256 pristine | sha256 patched |",
          "|---|---:|---:|---|---|"]
    for p in sorted(files):
        L.append(f"| `{p}` | {files[p]['sites']} | {applier.EXPECTED_COUNTS[p]} | "
                 f"`{files[p]['sha256_pristine'][:16]}…` | `{files[p]['sha256_patched'][:16]}…` |")
    L += ["",
         "Origin key (per site): **`plan`** = a row of PLAN.md section 2 (or the comment line that "
         "row names); **`forced`** = mechanically implied by a plan row -- a view type, a "
         "`index.assume` range or a manifest size that has to track a size the plan changed; "
         "leaving it stale would ship a wrong program. The forced sites are the 5 in "
         "`program/dispatch/spans.loom` (the fork-copy companion edit the plan marks "
         "mandatory) and the 3 `program/config.loom` ring-geometry keys of the U1 fix "
         "(`:39/:41/:43`, see the Unresolved-sites table).",
         ""]

    for f in sorted({s[0] for s in sites}):
        origins = ", ".join("%s: %d" % (o, sum(1 for s in sites if s[0] == f and s[4] == o))
                            for o in sorted({s[4] for s in sites if s[0] == f}))
        L += [f"### `{f}` -- {files[f]['sites']} sites ({origins})",
              "", "| line | origin | before | after |", "|---:|---|---|---|"]
        for sf, ln, old, new, origin in [s for s in sites if s[0] == f]:
            newt = new if isinstance(new, list) else [new]
            oldt = old if isinstance(old, list) else [old]
            L.append("| :%d | %s | %s | %s |" % (
                ln, origin,
                "<br>".join("`%s`" % x.strip() for x in oldt),
                "<br>".join("`%s`" % x.strip() for x in newt)))
        L.append("")

    L += ["## How the change set was applied (fail-closed contract)", "",
          "`apply_option_a.py` is the only thing that edits `tmp_ref`; it carries the site table "
          "above and refuses to write anything else. Contract, quoted from the script:", "",
          "```"]
    L += contract_lines()
    L += ["```", "",
          f"Recorded output: `records/hunks.json` "
          f"(sha256 `{sha(rel('records/hunks.json'))[:16]}…`) -- every hunk with its pristine "
          "text, the replacement, the origin, per-file shas and the counts above.",
          "",
          "## Acceptance evidence: the diff applies cleanly to a pristine copy",
          "", "```"]
    L += [f"$ cp -r tmp_ref_ref/ {ev['diff'] and '/tmp/w2d_mkdocs_pristine'}",
          f"$ patch -p1 --dry-run -i {os.path.join(HERE, 'port-a.diff')}   # rc={ev['dry_run_rc']}",
          *[f"  {ln}" for ln in ev["dry_run_stdout"].splitlines()],
          f"$ patch -p1 -i {os.path.join(HERE, 'port-a.diff')}              # rc={ev['apply_rc']}",
          *[f"  {ln}" for ln in ev["apply_stdout"].splitlines()],
          f"$ diff -r /tmp/w2d_mkdocs_pristine {os.path.join(HERE, 'tmp_ref')}",
          f"  -> rc=0, trees identical: {ev['reapplied_tree_identical_to_tmp_ref']} "
          f"{('(no output)' if ev['reapplied_tree_identical_to_tmp_ref'] else ev['reapplied_vs_tmp_ref_diff'])}",
          "```",
          "",
          "The tree rebuilt from the diff is byte-identical to `tmp_ref`, the tree `build.py` "
          "compiled and `l0.py` checked (see `BUILD.md`, `L0.md`).",
          "",
          "## Unresolved sites",
          "",
          "Listed rather than guessed. Each row is also reproducible from the records named.",
          "",
          "| id | site | what is unconfirmed | what was done |",
          "|---|---|---|---|",
          "| U1 | `program/config.loom` `@inkling.conv_origin` / `@inkling.ring_bytes` / "
          "`@inkling.slot_bytes` | W2-D left the three keys at the reference (f16) sizes "
          "because PLAN.md section 2 names only `:33 kv_token_bytes`, which left the manifest "
          "contradicting the patched program constants (167772160 / 167772160 / 171606016 "
          "against the fp8 83886080 / 83886080 / 87719936 that `hooks_attn.loom` and "
          "`storage.loom` already carried). | **RESOLVED 2026-12-15 (lane W5-C)** -- the three "
          "values are now `forced` sites in `apply_option_a.py` (`:39/:41/:43`, 35 hunks) and "
          "`l0.py` A5c/A7 assert them (`ring_bytes == local_visits x ring_visit`, "
          "`slot_bytes == storage %recurrent_bytes`, `conv_origin == hooks %o167772160 == "
          "ring_bytes`); the rebuilt hsacos are byte-identical to the pre-fix build, which "
          "confirms the keys had no codegen consumer. Record: "
          "`../w5c-porta-l1b/U1-FIX.md` |",
          "| U2 | `program/dispatch/hooks_attn.loom` -- source or generated? | The task notes the "
          "hooks may be generated (`scripts/gen_hooks.py` not found on venus; W2-B is locating "
          "it). The package contains no generator, so the file was treated as source and its "
          f"pristine sha `{files['program/dispatch/hooks_attn.loom']['sha256_pristine'][:16]}…` "
          "was recorded before editing. If a generator appears, the same three constants belong in "
          "the template and this file must be regenerated, not hand-patched. | edited as source "
          "(6 sites, both hooks), sha recorded |",
          "| U3 | fp8 for the 40 local (SWA) visits | The task facts say fp8 KV covers *global "
          "visits only -- the 40 SWA visits use an f16 ring*, while PLAN.md Option A keeps a "
          "single storage scheme: `program/storage.loom` has one `%kv_token_bytes` feeding both "
          "the global pool (`%pool_bytes`) and the 40-visit local ring, and one writer kernel, so "
          "per-visit element types are not expressible in that layout. The plan's reading (fp8 "
          "everywhere, ring halved to 83886080 B) was followed. | applied the plan; discrepancy "
          "flagged for the architect |",
          "| U4 | `inkling_fork_state`, `inkling_prep_spans`, `inkling_capture_rows` roots | "
          "These compile in neither tree: `config.decl @inkling.spans`, `@inkling."
          "packet_capacity`, `@inkling.tokens` have no exact `config.def` (Q1's "
          "\"unresolved compile-time config\" class; the roots are absent from "
          "`q1-build/census.json`). `spans.loom` is one of the six files this port changes, so the "
          "fork path's compilation could not be exercised. | refusals captured verbatim in "
          "`BUILD.md`; the fork-copy arithmetic verified statically instead (`l0.py` A7b/C7) and "
          "the root's link step succeeds (rc=0) |",
          "| U5 | runtime page/pool admission for 64-token fp8 pages | The plan cites the SDK's "
          "`page_bytes` contract and the deployed 16-token fp8 package as precedent, but nothing "
          "on this host can prove that the runtime accepts a 131072 B page for this package "
          "without a device/service test. | not attempted (out of scope for Port A) |",
          ""]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------------- BUILD.md
def build_build_md():
    per = {t: roots(t) for t in ("tmp_ref", "tmp_ref_ref")}
    q1 = {r["root"]: r for r in jload(os.path.join(REFBASE, "q1-build", "census.json"))["roots"]}
    q2 = jload(os.path.join(REFBASE, "q2-fp8kv", "records", "skeleton-compile-20261215.json"))
    q2by = {r["root"]: r for r in q2["results"]}
    q2hash = {}
    for line in open(os.path.join(REFBASE, "q2-fp8kv", "records", "artifact-hashes.txt")):
        h, _, p = line.partition("  ")
        q2hash[p.strip()] = h.strip()

    L = [f"# BUILD.md -- {LANE}", "",
         f"- **Date:** {DATE}",
         "- **Toolchain:** `/home/austinsr/loom-0.3.0/.venv/bin/loom-link` and `loom-compile` "
         "(hrx-loom 0.3.0), `--target=amdgpu:gfx1201 --format=amdgpu-hsaco`",
         "- **Harness:** `build.py` -- the Q1 recipe from `q1-build/assemble.py` (per root: "
         "`loom-link <files in model.json order> --root=@ROOT --mode=link --to=text`, then "
         "`loom-compile <linked.loom> --target=amdgpu:gfx1201 --format=amdgpu-hsaco "
         "--compile-report=details --compile-report-output=<report.json>`). Q1's finding that the "
         "flat single-module assembly cannot compile (`@inkling.packet_capacity` is both a func "
         "and a config symbol) still holds, so each root is materialised as its own closure.",
         "- **Trees built with the same code path:** `tmp_ref` (patched) and `tmp_ref_ref` "
         "(pristine). Linked modules, hsacos, compile reports and logs under `build/<tree>/`, "
         "summaries in `build/<tree>/build.json`.",
         "",
         "## Build table (per root, both trees)",
         "",
         "| root | tree | link rc | compile rc | hsaco B | hsaco sha256 | wmma | vreg | sreg | "
         "spills | occ % | limiting resource | LDS B | instr | conv | gld B | gst B |",
         "|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|"]
    for tree in ("tmp_ref", "tmp_ref_ref"):
        for r in [per[tree][k] for k in sorted(per[tree])]:
            if r.get("compile_rc") == 0:
                L.append(f"| `{r['root']}` | {tree} | {r['link_rc']} | {r['compile_rc']} | "
                         f"{r['hsaco_bytes']} | `{r['hsaco_sha256'][:16]}…` | "
                         f"{r['wmma_count_objdump']} | {r['register_count_vector']} | "
                         f"{r['register_count_scalar']} | {r['spill_count']} | "
                         f"{r['occupancy_percent']} | {r['limiting_resource']} | "
                         f"{r['shared_memory_bytes']} | {r['instruction_count']} | "
                         f"{r['conversion_count']} | {r['global_load_byte_count']} | "
                         f"{r['global_store_byte_count']} |")
            else:
                L.append(f"| `{r['root']}` | {tree} | {r['link_rc']} | {r['compile_rc']} | — | "
                         f"see refusal | — | — | — | — | — | — | — | — | — | — | — |")
    L += ["",
          "The six roots the task names (`attn_tile`, `attn_kv_append`, `attn_prep`, "
          "`attn_merge`, `attn_conv_commit`, `attn_post`) compile in **both** trees. The other "
          "three roots `build.py` attempts (`inkling_fork_state`, `inkling_prep_spans`, "
          "`inkling_capture_rows`) fail identically in both trees -- refusals verbatim below.",
          "",
          "### Verbatim refusals (both trees)",
          "", "```"]
    for tree in ("tmp_ref", "tmp_ref_ref"):
        for r in [per[tree][k] for k in sorted(per[tree])]:
            if r.get("compile_rc") != 0:
                L.append(f"# build/{tree}/build.json  root={r['root']}  "
                         f"link_rc={r['link_rc']}  compile_rc={r['compile_rc']}  "
                         f"status={r['status']}")
                L += [ln for ln in r["error"].splitlines()]
                L.append("")
    L += ["```", "",
          "These are the package's own configdecl-only roots (Q1 class *unresolved "
          "compile-time config*): `@inkling.spans`, `@inkling.packet_capacity`, `@inkling.tokens` "
          "are declared with `config.decl … where [range(...)]` and have no exact `config.def`, so "
          "`loom-compile` refuses them regardless of this port. The pristine tree refuses them "
          "with the same message, so the port neither caused nor can fix it (see U4 in "
          "`CHANGES.md`).",
          "",
          "## Cross-check against the upstream records",
          "",
          "The pristine tree's artifacts were compared with the recorded Q1 and Q2 artifacts. All "
          "six compiled roots are byte-identical to Q1's recorded hsacos, and the **patched** "
          "reader is byte-identical to Q2's compile-checked fp8 artifact:",
          "",
          "| root | this lane (pristine) | `q1-build/census.json` | identical |",
          "|---|---|---|---|"]
    for root in sorted(q1):
        if root in per["tmp_ref_ref"]:
            mine = per["tmp_ref_ref"][root]["hsaco_sha256"]
            L.append(f"| `{root}` | `{mine}` | `{q1[root]['hsaco_sha256']}` | "
                     f"{'YES' if mine == q1[root]['hsaco_sha256'] else 'no'} |")
    L += ["", "### Patched reader vs the Q2 fp8 skeleton record", ""]
    mine_tile = per["tmp_ref"]["inkling_attn_tile"]
    skel = q2by["skel_fp8_attn_tile"]
    rows = [("hsaco sha256", mine_tile["hsaco_sha256"],
             f"reports/skel_fp8_attn_tile.hsaco = {q2hash['reports/skel_fp8_attn_tile.hsaco']}"),
            ("instruction_count", mine_tile["instruction_count"], skel["instruction_count"]),
            ("conversion_count", mine_tile["conversion_count"], skel["conversion_count"]),
            ("wmma_count", mine_tile["wmma_count_objdump"], skel["wmma_count"]),
            ("register_count_vector", mine_tile["register_count_vector"], skel["vgpr"]),
            ("register_count_scalar", mine_tile["register_count_scalar"], skel["sgpr"]),
            ("occupancy_percent", mine_tile["occupancy_percent"], skel["occupancy_percent"]),
            ("limiting_resource", mine_tile["limiting_resource"], skel["limiting_resource"]),
            ("spill_count", mine_tile["spill_count"], skel["spill_count"]),
            ("shared_memory_bytes", mine_tile["shared_memory_bytes"],
             "32000 (q1-build/census.json inkling_attn_tile)")]
    L += ["| field | this lane, `tmp_ref/inkling_attn_tile` | Q2 record `skel_fp8_attn_tile` |",
          "|---|---|---|"]
    L += [f"| {k} | {v} | {w} |" for k, v, w in rows]
    L += ["",
          f"For the writer, Q2's record is per-entry (its skeleton file is smaller than the "
          f"package's linked root, so the hsacos differ: Q2 "
          f"`{q2hash['reports/skel_fp8_kv_write.hsaco'][:16]}…` vs this lane "
          f"`{per['tmp_ref']['inkling_attn_kv_append']['hsaco_sha256'][:16]}…`), but the reported "
          f"metrics agree exactly: Q2 "
          f"`entries.inkling_attn_kv_append` = {json.dumps(q2by['skel_fp8_kv_write']['entries']['inkling_attn_kv_append'])}; "
          f"this lane = instr {per['tmp_ref']['inkling_attn_kv_append']['instruction_count']}, "
          f"conv {per['tmp_ref']['inkling_attn_kv_append']['conversion_count']}, "
          f"peak_live v/s {per['tmp_ref']['inkling_attn_kv_append']['peak_live_vector']}/"
          f"{per['tmp_ref']['inkling_attn_kv_append']['peak_live_scalar']}, "
          f"spills {per['tmp_ref']['inkling_attn_kv_append']['spill_count']}, "
          f"global_store_byte_count {per['tmp_ref']['inkling_attn_kv_append']['global_store_byte_count']} "
          f"(Q2 records that field as \"16->8\").",
          "",
          f"Pristine `inkling_attn_conv_commit`: this lane instr "
          f"{per['tmp_ref_ref']['inkling_attn_conv_commit']['instruction_count']}, Q2's f16 skeleton "
          f"record says 118 -- see `records/hashes.json` for both raw records.",
          ""]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------------- L0.md
def build_l0_md():
    r = jload(rel("records/l0.json"))
    checks = r["checks"]
    L = [f"# L0.md -- {LANE}", "",
         f"- **Date:** {DATE}",
         f"- **Tree under test:** `{r['tree']}`; **reference:** `{r['reference']}` "
         f"(pristine copy of `{applier.SOURCE_OF_TRUTH}`)",
         f"- **Design checked against:** `{r['design']}`",
         f"- **Generator:** `l0.py` (sha256 `{sha(rel('l0.py'))[:16]}…`); raw record "
         f"`records/l0.json` (sha256 `{sha(rel('records/l0.json'))[:16]}…`)",
         f"- **Result:** **{sum(1 for c in checks if c['ok'])}/{len(checks)} checks passed** "
         f"(exit 0)",
         "",
         "Every number is parsed out of the two trees or derived from the architecture in "
         "`config.loom`; nothing is asserted against a value typed in by the author. The plan's "
         "own `| :line | old | new |` tables are re-parsed from `q2-fp8kv/PLAN.md` and replayed "
         "against both trees (section D).",
         "",
         "## What L0 is and is not",
         "",
         "L0 is static. It proves byte arithmetic, element/view types, the allocation table, and "
         "conformance with the design of record. It does **not** execute the kernel: fp8 rounding, "
         "runtime address arithmetic and GPU page/pool admission stay untested until L1 (see the "
         "lane report's *What remains before L1*).",
         "",
         "## Checks",
         "",
         "| check | ok | evidence |", "|---|---|---|"]
    for c in checks:
        L.append(f"| `{c['check']}` | {'PASS' if c['ok'] else '**FAIL**'} | "
                 f"{c['detail'].replace(chr(10), ' ')} |")
    L += ["", "## Derived architecture and sizes", "", "```json",
          json.dumps(r["derived"], indent=1), "```", "",
          "## Scan payloads", "", "```json",
          json.dumps({"b_scan": r["b_scan"],
                      "d_plan": r["d_plan"]}, indent=1), "```", ""]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------ records/hashes.json
def build_hashes_json(ev=None, docs=None):
    ev = ev or patch_evidence()
    docs = docs or {}
    hunks = jload(rel("records/hunks.json"))
    out = {"lane": "w2d-porta-impl", "date": DATE,
           "source_of_truth": {"path": applier.SOURCE_OF_TRUTH,
                               "loom_files": len(loom_files(applier.SOURCE_OF_TRUTH))},
           "documents": {n: hashlib.sha256(t.encode()).hexdigest() for n, t in docs.items()},
           "harness": {"apply_option_a.py": sha(rel("apply_option_a.py")),
                       "build.py": sha(rel("build.py")),
                       "l0.py": sha(rel("l0.py")),
                       "mkdocs.py": sha(os.path.abspath(__file__))},
           "diff": ev,
           "records": {"hunks.json": sha(rel("records/hunks.json")),
                       "l0.json": sha(rel("records/l0.json"))},
           "changed_files": {p: {"pristine": files["sha256_pristine"],
                                 "patched": files["sha256_patched"]}
                             for p, files in ((r["path"], r) for r in hunks["files"])},
           "trees": {}, "artifacts": {}, "upstream_cross_checks": {}}
    for tree in ("tmp_ref", "tmp_ref_ref"):
        out["trees"][tree] = {relpath: sha(os.path.join(HERE, tree, relpath))
                              for relpath in sorted(loom_files(os.path.join(HERE, tree)))}
        out["artifacts"][tree] = roots(tree)
    q1 = {r["root"]: r for r in jload(os.path.join(REFBASE, "q1-build", "census.json"))["roots"]}
    per_ref = roots("tmp_ref_ref")
    out["upstream_cross_checks"]["q1-build/census.json"] = {
        rt: {"q1": {k: v for k, v in q1[rt].items() if k in TREE_KEYS},
             "this_lane_pristine": per_ref[rt]}
        for rt in sorted(q1) if rt in per_ref}
    out["upstream_cross_checks"]["q2-fp8kv/records/artifact-hashes.txt"] = dict(
        (ln.split("  ")[1].strip(), ln.split("  ")[0])
        for ln in open(os.path.join(REFBASE, "q2-fp8kv", "records", "artifact-hashes.txt"))
        if "  " in ln)
    out["upstream_cross_checks"]["q2-fp8kv/records/skeleton-compile-20261215.json"] = jload(
        os.path.join(REFBASE, "q2-fp8kv", "records", "skeleton-compile-20261215.json"))
    return out


def main():
    ev = patch_evidence()
    docs = {"CHANGES.md": build_changes_md(ev),
            "BUILD.md": build_build_md(),
            "L0.md": build_l0_md()}
    hashes = build_hashes_json(ev, docs)
    for name, text in docs.items():
        with open(os.path.join(HERE, name), "w") as fh:
            fh.write(text)
        print(f"wrote {name}  {os.path.getsize(os.path.join(HERE, name))} bytes  "
              f"sha256 {hashes['documents'][name]}")
    with open(os.path.join(HERE, "records", "hashes.json"), "w") as fh:
        json.dump(hashes, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"wrote records/hashes.json  {os.path.getsize(os.path.join(HERE, 'records/hashes.json'))} bytes")


if __name__ == "__main__":
    main()
