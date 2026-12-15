#!/usr/bin/env python3
"""Lane Q1 deterministic assembler: modular Inkling-2-Mini reference program -> one .loom file.

Source package : /home/user/projects/loom-optimized/tmp/ref-r9700/  (HF loom-fun-staging/
                 unsloth-Inkling-2-Mini-loom-r9700 @ 7158e348, local copy)
Rule (exact)   : model.json programs.source order, concatenated verbatim:
                   inputs : program/prepare.loom
                            + its .loom data file weights.loom (llm_config.json is not
                              Loom source and is absent from the local copy -> skipped, recorded)
                            + program/control/chat.loom
                   libraries : the 66 entries of programs.source.libraries, in declared order.
                 Each file contributes a one-line "// == file: <path> (<role>)" banner.

Flat-module collision rules (a modular program declares cross-module symbols with .decl lines;
in one module those collide with the .def that provides them, error SYMBOL/005; loom-compile's
symbol table is unified across func/config/kernel/template/command/target namespaces):
  R1  drop every top-level decl line (func/template/config/kernel/command/target .decl)
      whose symbol is defined by a def of the SAME KIND anywhere in the assembled set
      (kinds: func, template, config, kernel, command, target, rodata). Order-independent.
      A decl whose symbol is defined only under a DIFFERENT kind (the package's one
genuine overload: config.decl + func.def for @inkling.packet_capacity) is kept.
  R2  among surviving decl lines, drop later declarations of a symbol already declared
      (keep first occurrence in assembly order). The two import("json") @members decls
      (prepare.loom %json / chat.loom %text) are type-identical; first kept.
Fail closed: any symbol defined more than once, or an R2 merge of two decls whose
type signatures differ (parameter names aside), aborts with a named error.

Output: assembled.loom (sha256 + size printed), assemble.manifest.json (order, per-file
sha256, dropped/kept-decl accounting). Deterministic: no timestamps, no hash-order iteration.
"""
import hashlib
import json
import os
import re
import sys

REF = "/home/user/projects/loom-optimized/tmp/ref-r9700"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assembled.loom")
MANIFEST = os.path.join(HERE, "assemble.manifest.json")

SYM_PAREN_RE = re.compile(r"@([A-Za-z0-9_.]+)\(")          # func/template/kernel/command
SYM_CFG_RE = re.compile(r"@([A-Za-z0-9_.]+)\s*[:=]")        # config, global.rodata
SYM_TGT_RE = re.compile(r"@([A-Za-z0-9_.]+)\s*(?:\{|$)")    # target.decl, amdgpu.target
TYPE_RE = re.compile(r"\)\s*->\s*(.*)$")


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def kind_of(line):
    """-> ("def"|"decl", kind, symbol) for a top-level line, else None."""
    if re.match(r"^(?:func|template|config|kernel|command)\.def\b", line):
        kind, act = line.split()[0].split(".")[0], "def"
    elif re.match(r"^(?:func|template|config|kernel|command)\.decl\b", line):
        kind, act = line.split()[0].split(".")[0], "decl"
    elif re.match(r"^amdgpu\.target<", line):
        kind, act = "target", "def"
    elif re.match(r"^target\.decl\b", line):
        kind, act = "target", "decl"
    elif re.match(r"^global\.rodata\.def\b", line):
        kind, act = "rodata", "def"
    else:
        return None
    if kind in ("config", "rodata"):
        m = SYM_CFG_RE.search(line)
    elif kind == "target":
        m = SYM_TGT_RE.search(line)
    else:
        m = SYM_PAREN_RE.search(line)
    if not m:
        die(f"top-level {act} line without a symbol: {line[:100]}")
    return act, kind, m.group(1)


def classify(line):
    c = kind_of(line)
    return (c[0], c[2]) if c else None


def main():
    model = json.load(open(os.path.join(REF, "model.json")))
    src = model["programs"]["source"]

    # ---- assembly order, exactly per model.json -------------------------------
    order = []          # (relpath, role)
    skipped_data = []
    for item in src["inputs"]:
        if isinstance(item, dict):
            order.append((item["path"], "input"))
            for d in item.get("data", []):
                if d.endswith(".loom"):
                    order.append((d, "input-data"))
                else:
                    skipped_data.append(d)
        else:
            order.append((item, "input"))
    for lib in src["libraries"]:
        order.append((lib, "library"))

    files = []
    for rel, role in order:
        p = os.path.join(REF, rel)
        if not os.path.isfile(p):
            die(f"missing input file declared by model.json: {p}")
        text = open(p, encoding="utf-8").read()
        files.append((rel, role, text.splitlines(keepends=True)))

    # ---- pass 1: every defined (kind, symbol) in the set ----------------------
    def_syms = {}       # (kind, symbol) -> [(file, lineno)]
    for rel, _role, lines in files:
        for i, line in enumerate(lines, 1):
            c = kind_of(line)
            if c and c[0] == "def":
                def_syms.setdefault((c[1], c[2]), []).append((rel, i))
    for ks, where in sorted(def_syms.items()):
        if len(where) > 1:
            die(f"symbol defined more than once: {ks[1]} (kind {ks[0]}) at {where}")

    # ---- pass 2: filter decl lines (R1, R2) -----------------------------------
    dropped_r1 = []
    dropped_r2 = []
    seen_decl_syms = {}
    line_text = {}      # (rel, lineno) -> line, for the R2 signature check
    for rel, _role, lines in files:
        for i, line in enumerate(lines, 1):
            line_text[(rel, i)] = line

    out = []
    per_file = []
    kept_decl_syms = 0
    for rel, role, lines in files:
        kept = dropped = 0
        out.append(f"// == file: {rel} ({role})\n")
        for i, line in enumerate(lines, 1):
            c = kind_of(line)
            if c and c[0] == "decl":
                act, kind, sym = c
                if (kind, sym) in def_syms:
                    dropped_r1.append({"symbol": sym, "kind": kind, "file": rel, "line": i})
                    dropped += 1
                    continue
                if sym in seen_decl_syms:
                    dropped_r2.append({"symbol": sym, "file": rel, "line": i,
                                       "kept_first": seen_decl_syms[sym]})
                    dropped += 1
                    continue
                seen_decl_syms[sym] = {"file": rel, "line": i}
                kept_decl_syms += 1
                kept += 1
            out.append(line)
        per_file.append({"path": rel, "role": role,
                         "sha256": sha256_bytes(open(os.path.join(REF, rel), "rb").read()),
                         "lines": len(lines), "decl_lines_kept": kept,
                         "decl_lines_dropped": dropped})

    # ---- fail-closed: every R2 merge must be type-identical (param names aside) --
    def norm_type(s):
        return re.sub(r"%[A-Za-z0-9_]+", "", s)
    for d in dropped_r2:
        a, b = line_text[(d["file"], d["line"])], line_text[
            (d["kept_first"]["file"], d["kept_first"]["line"])]
        ma, mb = TYPE_RE.search(a), TYPE_RE.search(b)
        ta = ma.group(1).strip() if ma else ""
        tb = mb.group(1).strip() if mb else ""
        if norm_type(ta) != norm_type(tb) or norm_type(a) != norm_type(b):
            die(f"R2 merge of differing declarations for {d['symbol']}: "
                f"{d['kept_first']['file']}:{d['kept_first']['line']} vs "
                f"{d['file']}:{d['line']}")

    data = "".join(out).encode("utf-8")
    with open(OUT, "wb") as f:
        f.write(data)

    manifest = {
        "source_package": REF,
        "rule": ("model.json programs.source order: inputs (prepare.loom, weights.loom, "
                 "chat.loom) then the 66 libraries in declared order; verbatim concatenation "
                 "with per-file banners; decl lines dropped by R1 (declared symbol defined in "
                 "the set) and R2 (duplicate declaration of a symbol)"),
        "skipped_non_loom_data": skipped_data,
        "files": per_file,
        "counts": {
            "files": len(files),
            "defined_symbols": len(def_syms),
            "decl_dropped_R1_defined_in_set": len(dropped_r1),
            "decl_dropped_R2_duplicate": len(dropped_r2),
            "decl_kept": kept_decl_syms,
        },
        "dropped_R1": dropped_r1,
        "dropped_R2": dropped_r2,
        "output": {"path": OUT, "sha256": sha256_bytes(data), "bytes": len(data),
                   "lines": data.count(b"\n")},
    }
    with open(MANIFEST, "w") as f:
        json.dump(manifest, f, indent=1)
        f.write("\n")

    print(f"assembled {len(files)} files -> {OUT}")
    print(f"sha256 {sha256_bytes(data)}")
    print(f"bytes  {len(data)}")
    print(f"lines  {data.count(b'\n')}")
    print(f"R1 dropped {len(dropped_r1)}, R2 dropped {len(dropped_r2)}, kept {kept_decl_syms} decl symbols")
    if skipped_data:
        print(f"skipped non-loom data inputs: {skipped_data}")


if __name__ == "__main__":
    main()
