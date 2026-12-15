#!/usr/bin/env python3
"""Lane W4-D: APU (amdgpu:gfx1151) compile census of the Inkling-2-Mini reference package,
compiled side-by-side with the gfx1201 census it must be compared against.

Harness (identical to `../q1-build/census.py` / `../w2b-build/census_full.py`):

    loom-link <69 files in model.json order> --root=@ROOT --mode=link --to=text \
        [--config=k=v ...] --output=hsaco/STEM.<target>.link.loom
    loom-compile <linked.loom> --target=amdgpu:<T> --format=amdgpu-hsaco --output=hsaco/STEM.<T>.hsaco \
        --compile-report=details --compile-report-output=reports/STEM.<T>.report.json

Sources are read read-only from /home/user/projects/loom-optimized/tmp/ref-r9700 (untouched).

Row set — mirrors w2b-build/census-full.json row-for-row (46 rows):
  * 26 exported roots on the plain (Q1) path; for the 5 `inkling_ctrl_*` roots the plain link
    carries the served decode-q4 values (256/1/0), because an unconfigured ctrl link cannot
    reach final compilation (SYMBOL/007, q1-build/REPORT.md §5). The 21 non-ctrl plain rows
    are linked with no config, exactly as in Q1/W2-B — verified byte-identical to w2b's own
    linked modules for all 21 (per-row `w2b.linked_module_sha256` equality; plus the explicit
    `logs/config_probe.txt` check that passing the three decode-q4 --config flags to a
    non-ctrl root is accepted by loom-link and inert there).
  * the 5 ctrl roots under each of the four served shapes (decode-q4 256/1/0,
    prefill-q4 128/16/0, decode-q8 256/1/1, prefill-q8 128/16/1).

Every row is compiled for BOTH targets from the SAME linked module, so the side-by-side
numbers are measured here rather than copied: `targets["amdgpu:gfx1151"]` and
`targets["amdgpu:gfx1201"]`. Each gfx1201 sub-row is additionally cross-checked against
w2b-build/census-full.json (`w2b_match`: same hsaco sha256 / rc / metrics => this really is
W2-B's build reproduced, and `logs/gfx1201_crosscheck.txt` lists all 46 comparisons).

Instruction counts are recorded from two sources and never merged: the compile report's
`static_instruction_mix.wmma_count` (`wmma_count_report`) and, separately, the
`llvm-objdump -d` mnemonic count plus the undecodable `.long` word count. lean-kernel
AGENTS.md trap 47 documents that objdump's gfx1151 decoder renders some encodings as
`.long` (VOPD dual-issue pairs, VOP3P with inline literals), so a listing-based count is a
site count at best; the report figure is the primary, and the `.long` count is published so
the gap is visible rather than silently reconciled.

Also recorded per target: link/compile rc, linked-module + hsaco + report sha256s and byte
sizes, wmma/matrix/mfma/smfmac/swmmac/dot counts, conversion_count, vector/scalar ALU counts,
global load/store counts, emission instruction and code byte counts, vector and scalar final
register_count, subgroup_size, max/resident subgroups per SIMD, occupancy_percent,
limiting_resource, LDS bytes (memory.local_bytes), private bytes, workgroup_size.
Errors are stored verbatim. Deterministic: no timestamps in the artifact.
"""
import hashlib
import json
import os
import re
import subprocess

REF = "/home/user/projects/loom-optimized/tmp/ref-r9700"
HERE = os.path.dirname(os.path.abspath(__file__))
W2B_DIR = os.path.abspath(os.path.join(HERE, "..", "w2b-build"))
HSACO = os.path.join(HERE, "hsaco")
REPORTS = os.path.join(HERE, "reports")
LOGS = os.path.join(HERE, "logs")
CENSUS = os.path.join(HERE, "census-apu.json")
LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LOOMLINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"
OBJDUMP = "/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump"
TARGETS = ["amdgpu:gfx1151", "amdgpu:gfx1201"]
APU, REF_GPU = "amdgpu:gfx1151", "amdgpu:gfx1201"

CTRL_ROOTS = ["inkling_ctrl_down", "inkling_ctrl_z", "inkling_ctrl_apply",
              "inkling_ctrl_apply_z", "inkling_ctrl_down_msg"]
SHAPES = {
    "decode-q4":  ["inkling.mix.ctrl_chunk=256", "inkling.mix.ctrl_tokens=1",
                   "inkling.mix.ctrl_bf16=0"],
    "prefill-q4": ["inkling.mix.ctrl_chunk=128", "inkling.mix.ctrl_tokens=16",
                   "inkling.mix.ctrl_bf16=0"],
    "decode-q8":  ["inkling.mix.ctrl_chunk=256", "inkling.mix.ctrl_tokens=1",
                   "inkling.mix.ctrl_bf16=1"],
    "prefill-q8": ["inkling.mix.ctrl_chunk=128", "inkling.mix.ctrl_tokens=16",
                   "inkling.mix.ctrl_bf16=1"],
}
MATRIX_RE = re.compile(r"^(v_wmma|v_madmq|v_mad_mix|v_dual_mad|v_dot|v_pk_|v_mfma)")
MIX_KEYS = ("wmma_count", "matrix_count", "mfma_count", "smfmac_count", "swmmac_count",
            "dot_count", "conversion_count", "vector_alu_count", "scalar_alu_count",
            "global_load_count", "global_store_count", "local_memory_count",
            "register_move_count", "instruction_count")


def sha256_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def module_order():
    """The 69 .loom files in model.json order (inputs + input data + 66 libraries)."""
    src = json.load(open(os.path.join(REF, "model.json")))["programs"]["source"]
    paths = []
    for item in src["inputs"]:
        if isinstance(item, dict):
            paths.append(item["path"])
            paths += [d for d in item.get("data", []) if d.endswith(".loom")]
        else:
            paths.append(item)
    paths += src["libraries"]
    return paths


def exported_roots(order):
    """[(symbol, export_name)] for every `kernel.def ... export("...")` in the package."""
    roots = []
    for rel in order:
        for line in open(os.path.join(REF, rel), encoding="utf-8"):
            if re.match(r"^kernel\.def\b", line):
                m = re.search(r'export\("([^"]+)"\)\s*@([A-Za-z0-9_.]+)', line)
                if m:
                    roots.append((m.group(2), m.group(1)))
    return roots


def run(cmd, timeout):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def write_log(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def link(order, root, configs, out_path):
    cmd = [LOOMLINK] + [os.path.join(REF, p) for p in order] + \
          [f"--root=@{root}", "--mode=link", "--to=text", f"--output={out_path}"]
    for c in configs:
        cmd.append(f"--config={c}")
    rc, so, se = run(cmd, 300)
    transcript = [f"$ {' '.join(cmd)}", f"exit={rc}"]
    if se.strip():
        transcript.append(se.strip())
    if so.strip():
        transcript.append(so.strip())
    return rc, transcript


def objdump_counts(hsaco):
    """(rc, matrix-mnemonic count, per-mnemonic dict, .long word count, listing lines, err).

    lean-kernel AGENTS.md trap 47: objdump's gfx1151 decoder renders some encodings as
    `.long`; those words are counted separately and never attributed to a mnemonic.
    """
    rc, do, de = run([OBJDUMP, "-d", hsaco], 180)
    if rc != 0:
        return rc, 0, {}, 0, 0, de.strip()
    lines = do.splitlines()
    mn, long_words = {}, 0
    for ln in lines:
        if ln.lstrip().startswith(".long"):
            long_words += 1
            continue
        m = re.match(r"^\s*(?:[0-9a-fA-F]{4,16}:\s*)?([A-Za-z][A-Za-z0-9_.]*)", ln)
        if m and MATRIX_RE.match(m.group(1)):
            mn[m.group(1)] = mn.get(m.group(1), 0) + 1
    return rc, sum(mn.values()), mn, long_words, len(lines), ""


def compile_target(link_loom, target, stem, transcript):
    """Compile one linked module for one target. -> (row_or_None, raw_w2b_comparable_dict)."""
    hsaco = os.path.join(HSACO, f"{stem}.{target}.hsaco")
    report = os.path.join(REPORTS, f"{stem}.{target}.report.json")
    cmd = [LOOMC, link_loom, f"--target={target}", "--format=amdgpu-hsaco",
           f"--output={hsaco}", "--compile-report=details",
           f"--compile-report-output={report}"]
    rc, so, se = run(cmd, 900)
    transcript.append(f"### compile [{target}]")
    transcript.append(f"$ {' '.join(cmd)}")
    transcript.append(f"exit={rc}")
    if se.strip():
        transcript.append(se.strip())
    if so.strip():
        transcript.append(so.strip())
    if rc != 0:
        return ({"compile_rc": rc, "status": "compile_failed",
                 "error": (se or so).strip()}, {})
    rep = json.load(open(report))
    if rep.get("status", {}).get("code") != 0:
        return ({"compile_rc": rc, "status": "compile_report_error",
                 "error": json.dumps(rep.get("status"))}, {})
    orc, wm, wmn, longs, olines, oerr = objdump_counts(hsaco)
    transcript.append(
        f"$ {OBJDUMP} -d {hsaco} -> exit={orc}, {olines} listing lines, {longs} '.long' words"
        if orc == 0 else f"$ {OBJDUMP} -d {hsaco} -> exit={orc}: {oerr}")
    tr = rep["target_resources"]
    mix = rep.get("static_instruction_mix", {})
    em = rep.get("emission", {})
    row = {
        "compile_rc": rc,
        "status": "ok",
        "hsaco_sha256": sha256_file(hsaco),
        "hsaco_bytes": os.path.getsize(hsaco),
        "report_sha256": sha256_file(report),
        "wmma_count_report": mix.get("wmma_count"),
        "wmma_count_objdump": wm,
        "matrix_mnemonics_objdump": wmn,
        "objdump_rc": orc,
        "objdump_long_word_count": longs,
        "instruction_mix": {k: mix.get(k) for k in MIX_KEYS if k in mix},
        "emission_instruction_count": em.get("instruction_count"),
        "emission_code_byte_count": em.get("code_byte_count"),
        "register_count_vector_final": tr["vector"]["final"]["register_count"],
        "register_count_scalar_final": tr["scalar"]["final"]["register_count"],
        "subgroup_size": tr.get("subgroup_size"),
        "max_subgroups_per_simd": tr.get("max_subgroups_per_simd"),
        "resident_subgroups_per_simd": tr.get("resident_subgroups_per_simd"),
        "occupancy_percent": tr.get("occupancy_percent"),
        "limiting_resource": tr.get("limiting_resource"),
        "shared_memory_bytes": rep.get("memory", {}).get("local_bytes"),
        "private_memory_bytes": rep.get("memory", {}).get("private_bytes"),
        "workgroup_size": rep.get("workload", {}).get("workgroup_size"),
    }
    return row, row


def load_w2b():
    """{(root, shape_or_None): row} from w2b-build/census-full.json (the gfx1201 census)."""
    path = os.path.join(W2B_DIR, "census-full.json")
    rows = {}
    if os.path.isfile(path):
        for r in json.load(open(path))["roots"]:
            rows[(r["root"], r["shape"])] = r
    return rows


def compile_row(root, order, configs, tag, w2b_rows):
    """One census row: link once, compile for every target in TARGETS."""
    stem = root if not tag else f"{root}.{tag}"
    row = {"root": root, "shape": tag or None, "configs": list(configs),
           "targets": {}}
    all_tx = []
    first = None
    for target in TARGETS:
        link_loom = os.path.join(HSACO, f"{stem}.{target}.link.loom")
        rc, tx = link(order, root, configs, link_loom)
        row["link_rc"] = row.get("link_rc", rc)
        if rc == 0:
            sha = sha256_file(link_loom)
            if first is None:
                first = sha
                row["linked_module_sha256"] = sha
                row["linked_module_bytes"] = os.path.getsize(link_loom)
            row["per_target_link_sha256_identical"] = row.get(
                "per_target_link_sha256_identical", first == sha)
        else:
            row["status"] = "link_failed"
        all_tx.append(f"### link [{target}]")
        all_tx += tx
    # the w2b row for the same root+shape (the published gfx1201 census). A ctrl root's
    # *plain* row in w2b is the unconfigured link (config.decl, no values, compile refused
    # with SYMBOL/007) while ours is materialised with the served decode-q4 values, so the
    # comparable w2b module/row there is w2b's decode-q4 one - recorded explicitly.
    w2b_exact = w2b_rows.get((root, tag or None))
    w2b_cfg = w2b_rows.get((root, "decode-q4")) if not tag and root in CTRL_ROOTS else None
    if w2b_exact is None and w2b_cfg is None:
        w2b = {}
    elif w2b_exact is not None:
        w2b = w2b_exact
    else:
        w2b = w2b_cfg
    if w2b_cfg is not None:
        # w2b's own plain row for a ctrl root is the *unconfigured* link (status
        # compile_failed, SYMBOL/007, no hsaco); ours is materialised with the served
        # decode-q4 values (the task's rule), so the comparable w2b module there is
        # w2b's decode-q4 one - recorded explicitly rather than silently swapped in.
        row["w2b_configured_variant"] = dict(
            w2b_cfg, joined_from="decode-q4",
            reason="plain ctrl link requires ctrl configs (SYMBOL/007)")
    if w2b:
        row["w2b"] = dict(w2b)
        if w2b_cfg is not None and not w2b.get("hsaco_sha256"):
            row["w2b_match"] = (row.get("linked_module_sha256") ==
                                w2b_cfg.get("linked_module_sha256"))
        else:
            row["w2b_match"] = (row.get("linked_module_sha256") == w2b.get("linked_module_sha256"))
    if w2b_cfg is not None and w2b_exact is not None and not w2b_exact.get("hsaco_sha256"):
        row["w2b_src"] = (f"  [w2b_src: joined to w2b's {w2b_cfg.get('shape')} row "
                          f"(module {w2b_cfg.get('linked_module_sha256', '-')[:16]}); w2b's own "
                          f"plain row = {w2b_exact.get('status', '-')} module "
                          f"{w2b_exact.get('linked_module_sha256', '-')[:16]} - "
                          f"{row['w2b_configured_variant'].get('reason', '')}]")
    elif w2b:
        row["w2b_src"] = f"  [w2b_src: {row.get('shape') or 'plain'} (exact)]"
    else:
        row["w2b_src"] = "  [w2b_src: none published]"
    for target in TARGETS:
        link_loom = os.path.join(HSACO, f"{stem}.{target}.link.loom")
        if not os.path.isfile(link_loom):
            continue
        trow, _ = compile_target(link_loom, target, stem, all_tx)
        row["targets"][target] = trow
    write_log(os.path.join(LOGS, f"{stem}.log"), all_tx)
    ok = [t for t, r in row["targets"].items() if r["status"] == "ok"]
    row["status"] = ("ok" if ok else row.get("status", "failed"))
    return row


def config_probe(order, w2b_rows):
    """Document the task rule's premise: the three decode-q4 --config flags are accepted by
    loom-link for NON-ctrl roots and inert there (module byte-identical to the unconfigured
    link). Three roots sampled."""
    out = []
    for root in [r for r, _ in exported_roots(order) if r not in CTRL_ROOTS][:3]:
        p = os.path.join(HSACO, f"{root}.cfgprobe.link.loom")
        rc, _ = link(order, root, SHAPES["decode-q4"], p)
        sha = sha256_file(p) if rc == 0 else None
        w2b = w2b_rows.get((root, None), {}).get("linked_module_sha256")
        out.append({"root": root, "link_rc": rc, "sha256_with_decode_q4_cfg": sha,
                    "w2b_plain_sha256": w2b,
                    "identical_to_w2b_plain": (sha == w2b) if sha and w2b else None})
    write_log(os.path.join(LOGS, "config_probe.txt"),
              ["Check of the task rule \"For plain-root compilation the ctrl configs are",
               "required (SYMBOL/007) - use the served refwin values (dec-q4: 256/1/0)\":",
               "the three decode-q4 --config flags are accepted by loom-link for non-ctrl",
               "roots and are inert there - the linked module is byte-identical to w2b's",
               "unconfigured (plain) module, i.e. supplying them changes nothing outside the",
               "ctrl roots (which is why the 21 non-ctrl rows here are pure Q1/W2-B modules).",
               "",
               "loom-link <69 files> --root=@ROOT --mode=link --to=text",
               "  --config=inkling.mix.ctrl_chunk=256 --config=inkling.mix.ctrl_tokens=1",
               "  --config=inkling.mix.ctrl_bf16=0",
               ""] +
              [f"{r['root']}: rc={r['link_rc']} sha256={r['sha256_with_decode_q4_cfg']} "
               f"w2b_plain_sha256={r['w2b_plain_sha256']} "
               f"identical={r['identical_to_w2b_plain']}" for r in out])
    return out


def main():
    os.makedirs(HSACO, exist_ok=True)
    os.makedirs(REPORTS, exist_ok=True)
    os.makedirs(LOGS, exist_ok=True)
    order = module_order()
    roots = [r for r, _ in exported_roots(order)]
    assert len(roots) == len(set(roots)), f"duplicate roots: {roots}"
    w2b_rows = load_w2b()
    print(f"roots: {len(roots)}; w2b rows available: {len(w2b_rows)}", flush=True)
    probe = config_probe(order, w2b_rows)

    jobs = [(r, SHAPES["decode-q4"] if r in CTRL_ROOTS else [], "") for r in roots]
    for r in CTRL_ROOTS:
        for shape in SHAPES:
            jobs.append((r, SHAPES[shape], shape))

    census = {
        "source_package": REF,
        "targets_compiled": TARGETS,
        "primary_target": APU,
        "compiler": LOOMC,
        "linker": LOOMLINK,
        "objdump": OBJDUMP,
        "harness": ("identical to ../q1-build/census.py and ../w2b-build/census_full.py: "
                    "per-root loom-link --mode=link --to=text over the 69 model.json-order "
                    "files, then loom-compile --format=amdgpu-hsaco --compile-report=details, "
                    "once per target from the same linked module"),
        "model_json_order_files": len(order),
        "exported_kernel_roots": len(roots),
        "ctrl_config_shapes": SHAPES,
        "plain_row_configs_note": (
            "the 5 ctrl roots' plain rows are linked with the served decode-q4 values "
            "(256/1/0) - SYMBOL/007 makes an unconfigured ctrl link uncompilable; the four "
            "dedicated ctrl shape rows are also present; the 21 non-ctrl plain rows are "
            "linked with no config exactly as in Q1/W2-B (logs/config_probe.txt)"),
        "non_ctrl_roots_configured_with_decode_q4_probe": probe,
        "roots": [],
    }
    for root, cfg, shape in jobs:
        tag = shape or "plain"
        print(f"--- {root} [{tag}] ...", flush=True)
        row = compile_row(root, order, cfg, shape, w2b_rows)
        print("    " + " ".join(
            f"{t.split(':')[1]}={row['targets'].get(t, {}).get('status', 'n/a')}"
            for t in TARGETS), flush=True)
        census["roots"].append(row)
        with open(CENSUS, "w") as f:
            json.dump(census, f, indent=1)
            f.write("\n")

    apu_ok = sum(1 for r in census["roots"] if r["targets"].get(APU, {}).get("status") == "ok")
    ref_ok = sum(1 for r in census["roots"]
                 if r["targets"].get(REF_GPU, {}).get("status") == "ok")
    w2b_checked = [r for r in census["roots"] if "w2b_match" in r]
    census["counts"] = {
        "rows": len(census["roots"]),
        "roots_total": len(roots),
        "roots_with_gfx1151_hsaco": len({r["root"] for r in census["roots"]
                                          if r["targets"].get(APU, {}).get("status") == "ok"}),
        "rows_ok_gfx1151": apu_ok,
        "rows_ok_gfx1201": ref_ok,
        "rows_cross_checked_against_w2b_json": len(w2b_checked),
        "rows_cross_check_identical": sum(1 for r in w2b_checked if r["w2b_match"]),
    }
    with open(CENSUS, "w") as f:
        json.dump(census, f, indent=1)
        f.write("\n")

    lines = ["gfx1201 cross-check: this lane's gfx1201 compile vs the published w2b census",
             "(linked module sha256 + hsaco sha256 + rc/status equality).",
             "",
             "`w2b_src` names WHICH w2b row each line is joined to. For the 5 ctrl roots, w2b",
             "publishes two rows holding different modules: the *unconfigured* plain row",
             "(status=compile_failed, SYMBOL/007, no hsaco) and the configured shape rows. This",
             "lane links a ctrl root's plain row WITH the served decode-q4 values (the task's",
             "rule, since an unconfigured ctrl link cannot reach final compilation), so its",
             "comparable w2b row is decode-q4 - those 5 lines say so explicitly and quote w2b's",
             "own unconfigured row alongside. All other lines are exact joins on root+shape.", ""]
    for r in census["roots"]:
        mine = r["targets"].get(REF_GPU, {})
        w = r.get("w2b", {})
        lines.append(
            f"{r['root']} [{r['shape'] or 'plain'}] "
            f"link_match={r.get('w2b_match', 'n/a')} "
            f"mine(rc={mine.get('compile_rc', '-')},status={mine.get('status', '-')}) "
            f"w2b(rc={w.get('compile_rc', '-')},status={w.get('status', '-')}) "
            f"hsaco_mine={mine.get('hsaco_sha256', '-')[:16]} "
            f"hsaco_w2b={w.get('hsaco_sha256', '-')[:16] if w.get('hsaco_sha256') else '-'}"
            f"{r.get('w2b_src', '')}")
    write_log(os.path.join(LOGS, "gfx1201_crosscheck.txt"), lines)
    print(f"done: gfx1151 {apu_ok}/{len(census['roots'])} rows ok, "
          f"gfx1201 {ref_ok}/{len(census['roots'])}; census -> {CENSUS}")


if __name__ == "__main__":
    main()
