#!/usr/bin/env python3
"""Lane W2-B full-package build: 26 exported kernel roots for gfx1201, with the
ctrl config values supplied for the five inkling_ctrl_* roots.

Config provenance (see REPORT.md): the package declares @inkling.mix.ctrl_chunk /
@inkling.mix.ctrl_bf16 / @inkling.mix.ctrl_tokens with config.decl and NO defaults.
The served reference materializes them at runtime: program/prepare.loom
@config_kernels (lines ~79-93) publishes, per stage,
    inkling.mix.ctrl_chunk  = 256 if stage tokens <= 8 (decode) else 128
    inkling.mix.ctrl_tokens = 1   if decode            else 16
    inkling.mix.ctrl_bf16   = dense_type (0 = Q4_K_XL variant, 1 = Q8_K_XL)
and hooks_mix.loom @inkling_hook_ctrl_qkv/_ffn dispatch, for decode_rows (cap <= 8),
ctrl_down_msg + ctrl_apply_z (the chunk=256 shape) and otherwise ctrl_down +
ctrl_z + ctrl_apply (the chunk=128 shape). The refwin bundle HSACOs confirm:
ctrl_down/ctrl_z/ctrl_apply carry chunk=128 constants, ctrl_down_msg/ctrl_apply_z
carry chunk=256 constants, weight loads are f32 (bf16=0).

This driver therefore compiles:
  * all 26 exported roots with no extra config (Q1 path; 20 expected ok,
    inkling_experts_down_w64 expected TARGET/052 gfx11-only), and
  * the 5 ctrl roots under the served config shapes:
      decode-q4  : ctrl_chunk=256 ctrl_tokens=1  ctrl_bf16=0
      prefill-q4 : ctrl_chunk=128 ctrl_tokens=16 ctrl_bf16=0
      decode-q8  : ctrl_chunk=256 ctrl_tokens=1  ctrl_bf16=1   (Q8 card variant)
      prefill-q8 : ctrl_chunk=128 ctrl_tokens=16 ctrl_bf16=1
Per row recorded: compile rc, wmma count (objdump + report), register counts,
occupancy, limiting resource, LDS bytes, sha256s. Writes census-full.json.
Deterministic: no timestamps in the artifact.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

REF = "/home/user/projects/loom-optimized/tmp/ref-r9700"
HERE = os.path.dirname(os.path.abspath(__file__))
HSACO = os.path.join(HERE, "hsaco")
REPORTS = os.path.join(HERE, "reports")
CENSUS = os.path.join(HERE, "census-full.json")
LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LOOMLINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"
OBJDUMP = "/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump"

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


def sha256_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def module_order():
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


KERNEL_DEF_RE = re.compile(r"^kernel\.def\b")


def exported_roots(order):
    roots = []
    for rel in order:
        p = os.path.join(REF, rel)
        for line in open(p, encoding="utf-8"):
            if KERNEL_DEF_RE.match(line):
                m = re.search(r'export\("([^"]+)"\)\s*@([A-Za-z0-9_.]+)', line)
                if m:
                    roots.append((m.group(2), m.group(1)))
    return roots


def run(cmd, timeout):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def compile_row(root, order, configs, tag):
    """tag: '' for the plain row, or a shape name like 'decode-q4'."""
    stem = root if not tag else f"{root}.{tag}"
    link_loom = os.path.join(HSACO, f"{stem}.link.loom")
    hsaco = os.path.join(HSACO, f"{stem}.hsaco")
    report = os.path.join(REPORTS, f"{stem}.report.json")
    row = {"root": root, "shape": tag or None, "status": None,
           "configs": configs or []}
    cmd = [LOOMLINK] + [os.path.join(REF, p) for p in order] + \
          [f"--root=@{root}", "--mode=link", "--to=text", f"--output={link_loom}"]
    for c in configs or []:
        cmd.append(f"--config={c}")
    rc, so, se = run(cmd, 300)
    row["link_rc"] = rc
    if rc != 0:
        row["status"] = "link_failed"
        row["error"] = (se or so).strip()
        return row
    row["linked_module_sha256"] = sha256_file(link_loom)
    row["linked_module_bytes"] = os.path.getsize(link_loom)
    rc, so, se = run([LOOMC, link_loom, "--target=amdgpu:gfx1201",
                      "--format=amdgpu-hsaco", f"--output={hsaco}",
                      "--compile-report=details",
                      f"--compile-report-output={report}"], 900)
    row["compile_rc"] = rc
    if rc != 0:
        row["status"] = "compile_failed"
        row["error"] = (se or so).strip()
        return row
    rep = json.load(open(report))
    if rep.get("status", {}).get("code") != 0:
        row["status"] = "compile_report_error"
        row["error"] = json.dumps(rep.get("status"))
        return row
    rc2, do, de = run([OBJDUMP, "-d", hsaco], 120)
    wmma_mn = {}
    if rc2 == 0:
        for ln in do.splitlines():
            m = re.match(r"\s+(v_wmma\S*|v_madmq\S*|v_mad_mix\S*|v_dual_mad\S*)\s", ln)
            if m:
                wmma_mn[m.group(1)] = wmma_mn.get(m.group(1), 0) + 1
    tr = rep["target_resources"]
    mix = rep.get("static_instruction_mix", {})
    row.update({
        "status": "ok",
        "hsaco_sha256": sha256_file(hsaco),
        "hsaco_bytes": os.path.getsize(hsaco),
        "report_sha256": sha256_file(report),
        "wmma_count_objdump": sum(wmma_mn.values()),
        "wmma_mnemonics": wmma_mn,
        "wmma_count_report": mix.get("wmma_count"),
        "register_count_vector_final": tr["vector"]["final"]["register_count"],
        "register_count_scalar_final": tr["scalar"]["final"]["register_count"],
        "occupancy_percent": tr.get("occupancy_percent"),
        "limiting_resource": tr.get("limiting_resource"),
        "shared_memory_bytes": rep.get("memory", {}).get("local_bytes"),
        "workgroup_size": rep.get("workload", {}).get("workgroup_size"),
    })
    return row


def main():
    os.makedirs(HSACO, exist_ok=True)
    os.makedirs(REPORTS, exist_ok=True)
    order = module_order()
    roots = exported_roots(order)
    names = [r for r, _ in roots]
    assert len(names) == len(set(names)), f"duplicate roots: {names}"
    print(f"roots: {len(names)}", flush=True)
    census = {
        "source_package": REF,
        "model_json_order_files": len(order),
        "exported_kernel_roots": len(names),
        "ctrl_config_shapes": SHAPES,
        "roots": [],
    }
    jobs = [(r, [], "") for r in names]
    for r in CTRL_ROOTS:
        for shape, cfg in SHAPES.items():
            jobs.append((r, cfg, shape))
    for root, cfg, shape in jobs:
        tag = shape or "plain"
        print(f"--- {root} [{tag}] ...", flush=True)
        row = compile_row(root, order, cfg, shape)
        print(f"    {row['status']}", flush=True)
        census["roots"].append(row)
        with open(CENSUS, "w") as f:
            json.dump(census, f, indent=1)
            f.write("\n")
    ok = sum(1 for r in census["roots"] if r["status"] == "ok")
    census["counts"] = {"rows": len(census["roots"]), "compiled_ok": ok}
    with open(CENSUS, "w") as f:
        json.dump(census, f, indent=1)
        f.write("\n")
    print(f"done: {ok}/{len(census['roots'])} rows ok; census -> {CENSUS}")


if __name__ == "__main__":
    main()