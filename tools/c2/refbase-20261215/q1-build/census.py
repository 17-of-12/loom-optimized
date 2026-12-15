#!/usr/bin/env python3
"""Lane Q1 census + gfx1201 compile driver for the Inkling-2-Mini reference package.

Part A (census): enumerate every kernel.def / template.def in the modular reference
  sources (/home/user/projects/loom-optimized/tmp/ref-r9700) -> name, kind, file, line.
Part B (roots): the exported kernel roots (kernel.def export("...") symbols) are compiled
  for amdgpu:gfx1201, one per root, via the SDK's own linker:
     loom-link <69 files in model.json order> --root=@ROOT --mode=link --to=text
     loom-compile <linked.loom> --target=amdgpu:gfx1201 --format=amdgpu-hsaco
  (The whole-program text concatenation cannot be compiled: @inkling.packet_capacity is
  overloaded func/config in this package and loom-compile's symbol table is unified -
  see REPORT.md. loom-link link mode materializes each root's closure instead.)
Per root recorded: wmma_count (llvm-objdump -d mnemonic count of v_wmma_* in the HSACO,
  cross-checked against the compile report's static_instruction_mix), vector/scalar final
  register_count, occupancy_percent, limiting_resource, shared-memory bytes.
Writes census.json next to this script. Deterministic: no timestamps in the artifact.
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
CENSUS = os.path.join(HERE, "census.json")
LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
LOOMLINK = "/home/austinsr/loom-0.3.0/.venv/bin/loom-link"
OBJDUMP = "/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump"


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
TEMPLATE_DEF_RE = re.compile(r"^template\.def\b")


def census_defs(order):
    rows = []
    roots = []
    for rel in order:
        p = os.path.join(REF, rel)
        for i, line in enumerate(open(p, encoding="utf-8"), 1):
            if KERNEL_DEF_RE.match(line):
                m = re.search(r'export\("([^"]+)"\)\s*@([A-Za-z0-9_.]+)', line)
                if not m:
                    m2 = re.search(r"@([A-Za-z0-9_.]+)\s*\(", line)
                    if not m2:
                        print(f"WARN {rel}:{i}: kernel.def without a symbol: {line[:80]}", file=sys.stderr)
                        continue
                    rows.append({"kind": "kernel.def", "name": m2.group(1), "export": None,
                                 "file": rel, "line": i})
                    continue
                exp, sym = m.group(1), m.group(2)
                rows.append({"kind": "kernel.def", "name": sym, "export": exp,
                             "file": rel, "line": i})
                roots.append(sym)
            elif TEMPLATE_DEF_RE.match(line):
                iface = re.match(r"^template\.def<@([^>]+)>", line)
                m = re.search(r"@([A-Za-z0-9_.]+)\s*\(", line)
                if not m:
                    print(f"WARN {rel}:{i}: template.def without symbol: {line[:80]}", file=sys.stderr)
                    continue
                rows.append({"kind": "template.def", "name": m.group(1),
                             "interface": iface.group(1) if iface else None,
                             "file": rel, "line": i})
    return rows, roots


def run(cmd, timeout):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def compile_root(root, order):
    link_loom = os.path.join(HSACO, f"{root}.link.loom")
    hsaco = os.path.join(HSACO, f"{root}.hsaco")
    report = os.path.join(REPORTS, f"{root}.report.json")
    row = {"root": root, "status": None}
    rc, so, se = run([LOOMLINK] + [os.path.join(REF, p) for p in order] +
                     [f"--root=@{root}", "--mode=link", "--to=text", f"--output={link_loom}"], 300)
    if rc != 0:
        row["status"] = "link_failed"
        row["error"] = (se or so).strip()
        return row
    row["linked_module_sha256"] = sha256_file(link_loom)
    row["linked_module_bytes"] = os.path.getsize(link_loom)
    rc, so, se = run([LOOMC, link_loom, "--target=amdgpu:gfx1201", "--format=amdgpu-hsaco",
                      f"--output={hsaco}", "--compile-report=details",
                      f"--compile-report-output={report}"], 900)
    if rc != 0:
        row["status"] = "compile_failed"
        row["error"] = (se or so).strip()
        return row
    rep = json.load(open(report))
    if rep.get("status", {}).get("code") != 0:
        row["status"] = "compile_report_error"
        row["error"] = json.dumps(rep.get("status"))
        return row
    # objdump mnemonic census of matrix instructions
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
        "matrix_count_report": mix.get("matrix_count"),
        "mfma_count_report": mix.get("mfma_count"),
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
    defs, roots = census_defs(order)
    # de-dup roots while preserving order; assert uniqueness
    assert len(roots) == len(set(roots)), f"duplicate root symbols: {roots}"
    print(f"census: {len(defs)} defs "
          f"({sum(1 for d in defs if d['kind']=='kernel.def')} kernel.def, "
          f"{sum(1 for d in defs if d['kind']=='template.def')} template.def), "
          f"{len(roots)} exported kernel roots")
    census = {
        "source_package": REF,
        "model_json_order_files": len(order),
        "defs": defs,
        "counts": {
            "kernel_def": sum(1 for d in defs if d["kind"] == "kernel.def"),
            "template_def": sum(1 for d in defs if d["kind"] == "template.def"),
            "exported_kernel_roots": len(roots),
        },
        "roots": [],
    }
    for root in roots:
        print(f"--- {root} ...", flush=True)
        row = compile_root(root, order)
        print(f"    {row['status']}", flush=True)
        census["roots"].append(row)
        with open(CENSUS, "w") as f:
            json.dump(census, f, indent=1)
            f.write("\n")
    ok = sum(1 for r in census["roots"] if r["status"] == "ok")
    census["counts"]["roots_compiled_ok"] = ok
    with open(CENSUS, "w") as f:
        json.dump(census, f, indent=1)
        f.write("\n")
    print(f"done: {ok}/{len(roots)} roots compiled; census -> {CENSUS}")


if __name__ == "__main__":
    main()
