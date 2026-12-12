#!/usr/bin/env python3
"""allocation-check.py — static allocation/ABI consistency check for a Loom program.

Why this exists
---------------
Two campaigns (AGENTS.md traps 46 and 52) burned card windows on programs that the
existing L1 chain and the compiler both accepted but the *service* rejected, in both
cases because an allocation the program references was not declared the way the
service materializes it:

  * trap 46 — `buffer.alloca` size expressions L1 cannot validate;
  * trap 52 — "The service billed an arena that did not contain the program's new
    buffer, and the program failed only at runtime."

`tools/c2/byte-accounting/verify_program.py` walks the `command.def` tree and checks
*shapes* (SSA defs/uses, buffer.view element counts, operand types) but it never asks
whether a reference's **root** is declared, nor whether the bytes a kernel addresses
are inside the root it was bound to. This script answers exactly those two questions,
offline, in one pass, with no Loom SDK and no card.

What it checks
--------------
  A. declaration inventory — every allocation source in the program is catalogued:
       `kernel.def export("K") @K(...) {...} launch(...) {...}`  -> kernel ABI params
       `command.def [public] target(@device) @C(...) launch(...) {...}`
                                                        -> command ABI params
       `%x = buffer.alloca<space> align(N) %size : buffer` -> scratch roots (+ bytes)
       `%x = command.parameter %root, "name" : view<T>`    -> parameter roots (+ bytes)
       `%x = index.constant N : offset|index`              -> offset constants
       `%x = index.scale|mul|addi ... `                    -> derivable offsets
  B. reference resolution — every buffer root referenced (`buffer.view %B[..]`,
     `buffer.fill`, `buffer.copy`, `kernel.launch` args, `func.call` args,
     `command.parameter %root`) resolves to a declaration in the enclosing
     definition (its own params, or any declaration/assignment in any enclosing
     region). Unresolved -> UNDECLARED_BUFFER.
  C. launch-site ABI — every `kernel.launch @K[..](args) : (types)` is checked against
     @K's declared signature: same arity, and the argument *at each index* must be the
     argument the signature names at that index (the documented binding rule —
     "a parameter without an entry cannot be bound", and the base program proves that
     the binding is positional, not by name). A parameter inserted at index i in a
     kernel signature while the matching argument is appended at the end is reported as
     ABI_DRIFT with the full mis-binding table.
  D. root coverage — for every `buffer.view %B[off] : buffer -> view<T>`, the accessed
     span (off + bytes(T) - 1) must be inside the byte extent of the root the reference
     resolves to. For a kernel body, the root is whatever the *call sites* bind to that
     parameter, so a mis-binding that points a kernel's output row at a smaller buffer
     is caught here too (ROOT_TOO_SMALL).
  E. storage cross-check — a command's launch parameters must be covered by the storage
     program's declarations for that command (given as --storage FILE). Optional: with-
     out it, checks A-D still run and E is reported as skipped.

Usage
  allocation-check.py PROGRAM [--storage STORAGE_LOOM] [--out report.json]
  allocation-check.py --selftest            (positive + negative controls, no args)
  allocation-check.py --compare BASE VARIANT  (report the per-kernel declaration diff)

Exit status: 0 = PASS, 1 = FAIL, 2 = usage/IO error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

# ---------------------------------------------------------------- element bytes

MAX_FINDINGS = 200

ELEMENT_BYTES = {
    "i8": 1, "u8": 1, "f8E4M3": 1, "f8E5M2": 1, "i1": 1, "i1u": 1,
    "i16": 2, "u16": 2, "f16": 2, "bf16": 2,
    "i32": 4, "u32": 4, "f32": 4, "i64": 8, "u64": 8, "f64": 8,
}


def type_bytes(t: str) -> int | None:
    """Byte size of a `view<...>` type, or None when the element type is unknown."""
    t = t.strip()
    if not t.startswith("view<") or not t.endswith(">"):
        return None
    inner = t[len("view<"):-1].strip()
    parts = inner.split("x")
    if len(parts) < 2:
        return None
    elem = parts[-1]
    dims = parts[:-1]
    n = 1
    for d in dims:
        if not d.isdigit():
            return None
        n *= int(d)
    nb = ELEMENT_BYTES.get(elem)
    return None if nb is None else n * nb


# ---------------------------------------------------------------- AST-lite model

class Definition:
    """A kernel.def / command.def / func.def and everything declared inside it."""

    def __init__(self, kind: str, name: str, params: list[tuple[str, str]],
                 abi_params: list[tuple[str, str]], start: int):
        self.kind = kind                     # kernel | command | func
        self.name = name                     # '@'-less local name (llm_advance, g_ink_...)
        self.params = params                 # leading () params (kernel config / func args)
        self.abi_params = abi_params         # the launch()/arg list the call sites bind to
        self.start = start                   # 1-based line of the definition header
        self.allocas: list[dict] = []        # {id, space, size_expr, bytes, line}
        self.command_params: list[dict] = []  # {id, root, weight, view, bytes, line}
        self.assigns: set[str] = set()       # every SSA name defined in the body
        self.views: list[dict] = []          # {root, off, view, bytes, line}
        self.launches: list[dict] = []       # {kernel, args, types, line}
        self.func_calls: list[dict] = []     # {callee, args, line}
        self.bindings: dict[str, list[tuple[str, str, int]]] = {}
        #                 param -> [(argument, defining definition, call line), ...]
        self.roots: dict[str, int] = {}      # declared name -> bytes
        self.consts: dict[str, int] = {}     # declared index/scalar constants -> value


# `command.def public target(@device) @cmd() launch(%a: buffer, ...) {`  (params, abi)
HEADER_COMMAND_LAUNCH = re.compile(
    r"^command\.def\s+(?:public\s+)?(?:target\(@\w+\)\s+)?@(\w+)\s*(?:\(([^)]*)\)\s*)?"
    r"launch\s*\(([^)]*)\)\s*\{")
# `command.def public @cmd(%a: buffer, ...) {`                      (params == abi)
HEADER_COMMAND = re.compile(
    r"^command\.def\s+(?:public\s+)?(?:target\(@\w+\)\s+)?@(\w+)\s*\(([^)]*)\)\s*\{")
HEADER_KERNEL = re.compile(r"^kernel\.def\s+(?:export\(\"([^\"]+)\"\)\s+)?@(\w+)\s*\(([^)]*)\)\s*\{")
HEADER_FUNC = re.compile(r"^func\.def\s+(?:public\s+|private\s+)?@(\w+)\s*\(([^)]*)\)\s*(?:->[^{]*)?\{")
KERNEL_LAUNCH_ABI = re.compile(r"^\}\s*launch\s*\(([^)]*)\)\s*\{")
FUNC_RESULT = re.compile(r"^\}\s*(?:->[^{]*)?\{")

ASSIGN = re.compile(r"^\s*(%\w+)\s*=\s*([A-Za-z_][\w.]*)")
ASSIGN_PLAIN = re.compile(r"^\s*(%\w+)\s*=")
# every name on the left of the first `=`: covers multi-result assignments
#   %reader, %writer, %fresh = func.call @g_gdn_slots(...)
#   %mine, %ft_sel = scf.for %si = [...] (%ok_s = ..., %cur_a = ...) -> (i1, index) {
ASSIGN_ALL = re.compile(r"^\s*((?:%[\w.]+\s*,\s*)*%[\w.]+)\s*=")
# the induction variable and the iter-args of a structured op are also definitions
SCF_FOR_VAR = re.compile(r"\bscf\.(?:for|while)\s+(%[\w.]+)")
SCF_ITER_ARGS = re.compile(r"\bscf\.(?:for|while|execute_region)\b[^\n]*?\(([^)]*)\)")
ALLOCATABLE_OPS = {"buffer.alloca", "buffer.alloc", "buffer.create", "buffer.assume"}
ALLOCA = re.compile(
    r"^\s*(%[\w.]+)\s*=\s*buffer\.(alloca|alloc|create)\s*<(\w+)>\s*(?:align\((\d+)\)\s+)?"
    r"(%[\w.]+|0x[0-9a-fA-F]+|\d+)\s*:\s*buffer")
CONSTANT = re.compile(r"^\s*(%?[\w.]+)\s*=\s*(index\.constant|scalar\.constant)\s+(\S+)\s*:")
COMMAND_PARAM = re.compile(
    r"^\s*(%\w+)\s*=\s*command\.parameter\s+(%\w+)\s*,\s*\"([^\"]*)\"\s*:\s*(view<[^>]+>)")
BUFFER_VIEW = re.compile(r"(?:^|[,\s(])(%[\w.]+)\s*\[\s*([^\]]*)\s*\]\s*:\s*buffer\s*->\s*(view<[^>]+>)")
SIMPLE_VIEW = re.compile(r"buffer\.view\s+(%[\w.]+)\s*\[([^\]]*)\]\s*:\s*buffer\s*->\s*(view<[^>]+>)")
KERNEL_LAUNCH = re.compile(
    r"kernel\.launch\s+@([\w.]+)(?:\[[^\]]*\])?\s*(?:\n?\s*(\([^)]*\))\s*(?:\n?\s*(\([^)]*\)))?)")
FUNC_CALL = re.compile(r"func\.call\s+@([\w.]+)\s*\(([^)]*)\)\s*:")
OPERAND_USE_OPS = {"buffer.fill", "buffer.copy", "buffer.pack", "buffer.store",
                   "kernel.launch", "func.call", "command.parameter"}


def split_params(text: str) -> list[tuple[str, str]]:
    """`( %a: index, %b: buffer )` -> [('%a','index'), ('%b','buffer')]."""
    out = []
    text = text.strip()
    if not text:
        return out
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            name, _, typ = part.partition(":")
            out.append((name.strip(), typ.strip()))
        else:
            out.append((part, ""))
    return out


def norm_ref(name: str) -> str:
    """Reference normalisation: a kernel's export name and its local name are the same
    addressable root (`@llm_advance` / `%llm_advance`, `@g_ink_attn_split_swa`)."""
    return name.lstrip("%")


class Program:
    def __init__(self, path: str, text: str):
        self.path = path
        self.lines = text.splitlines()
        self.definitions: list[Definition] = []
        self._parse()

    # -- parsing ----------------------------------------------------------
    def _parse(self) -> None:
        lines = self.lines
        i = 0
        n = len(lines)
        while i < n:
            line = lines[i]
            head = line.rstrip()
            mcl = HEADER_COMMAND_LAUNCH.match(head)
            m = HEADER_COMMAND.match(head)
            m2 = HEADER_KERNEL.match(head) if not (m or mcl) else None
            m3 = HEADER_FUNC.match(head) if not (m or mcl or m2) else None
            if not (m or mcl or m2 or m3):
                i += 1
                continue
            if mcl:
                kind, name = "command", mcl.group(1)
                params = split_params(mcl.group(2) or "")
                abi = split_params(mcl.group(3) or "")
                d = Definition(kind, name, params, abi, i + 1)
                self._scan_body(d, i, self._match_brace(i))
                self.definitions.append(d)
                i = self._match_brace(i) + 1
                continue
            if m:
                kind, name, params = "command", m.group(1), split_params(m.group(2))
                abi_line = None  # header params *are* the ABI for this form
            elif m2:
                kind, name, params = "kernel", (m2.group(1) or m2.group(2)), split_params(m2.group(3))
                abi_line = self._find_kernel_abi(i)
            else:
                kind, name, params = "func", m3.group(1), split_params(m3.group(2))
                abi_line = None  # func.def params are the ABI
            end = self._match_brace(i)
            d = Definition(kind, name, params, params if abi_line is None else split_params(abi_line[1]), i + 1)
            self._scan_body(d, i, end)
            if kind == "command" and abi_line is not None:
                d.abi_params = split_params(abi_line[1])
            elif kind == "kernel" and abi_line is not None:
                d.abi_params = split_params(abi_line[1])
            self.definitions.append(d)
            i = end + 1

    def _find_kernel_abi(self, start: int) -> tuple[int, str] | None:
        """The `} launch(...) {` line closing a kernel's config block."""
        depth = 0
        for j in range(start, min(start + 400, len(self.lines))):
            l = self.lines[j]
            m = KERNEL_LAUNCH_ABI.match(l.rstrip())
            if m:
                return (j, m.group(1))
            depth += l.count("{") - l.count("}")
            if j > start and depth <= 0:
                break
        return None

    def _match_brace(self, start: int) -> int:
        depth = 0
        for j in range(start, len(self.lines)):
            depth += self.lines[j].count("{") - self.lines[j].count("}")
            if depth <= 0 and j >= start:
                return j
        return len(self.lines) - 1

    def _scan_body(self, d: Definition, lo: int, hi: int) -> None:
        """Collect declarations, references and launch sites between lines [lo, hi]."""
        lines = self.lines
        for j in range(lo, hi + 1):
            l = lines[j].strip()
            if not l or l.startswith("//"):
                continue
            # ---- declarations
            ma = ALLOCA.match(l)
            if ma:
                d.assigns.add(ma.group(1))
                d.allocas.append({
                    "id": ma.group(1), "space": ma.group(3), "align": int(ma.group(4) or 0),
                    "size_expr": ma.group(5), "bytes": self._size_of(ma.group(5), d, lo, j),
                    "line": j + 1,
                })
                continue
            mp = COMMAND_PARAM.match(l)
            if mp:
                d.assigns.add(mp.group(1))
                d.command_params.append({
                    "id": mp.group(1), "root": mp.group(2), "weight": mp.group(3),
                    "view": mp.group(4), "bytes": type_bytes(mp.group(4)), "line": j + 1,
                })
                # a command.parameter derives from another root -> also a reference
                d.views.append({"root": mp.group(2), "off": "0", "view": mp.group(4),
                                "bytes": type_bytes(mp.group(4)), "line": j + 1})
                continue
            mc = CONSTANT.match(l)
            if mc:
                d.assigns.add(mc.group(1))
            else:
                # every SSA name this line defines, including multi-result forms
                mall = ASSIGN_ALL.match(l)
                if mall:
                    for name in mall.group(1).split(","):
                        name = name.strip()
                        if re.fullmatch(r"%[\w.]+", name):
                            d.assigns.add(name)
                for msv in SCF_FOR_VAR.findall(l):
                    d.assigns.add(msv)
                for margs in SCF_ITER_ARGS.findall(l):
                    for chunk in margs.split(","):
                        name = chunk.strip().split("=")[0].strip()
                        if re.fullmatch(r"%[\w.]+", name):
                            d.assigns.add(name)
            # views
            for root, off, view in SIMPLE_VIEW.findall(l):
                d.views.append({"root": root, "off": off.strip(), "view": view,
                                "bytes": type_bytes(view), "line": j + 1})
            # launches
            ml = KERNEL_LAUNCH.search(l)
            if ml and "kernel.launch" in l:
                args_txt, types_txt = self._launch_parens(l, ml)
                args = [a.strip() for a in args_txt.strip("()").split(",") if a.strip()]
                types = [t.strip() for t in types_txt.strip("()").split(",") if t.strip()]
                d.launches.append({"kernel": ml.group(1), "args": args, "types": types,
                                   "line": j + 1})
            mf = FUNC_CALL.search(l)
            if mf:
                d.func_calls.append({"callee": mf.group(1),
                                     "args": [a.strip() for a in mf.group(2).split(",") if a.strip()],
                                     "line": j + 1})

    def _launch_parens(self, line: str, m: re.Match) -> tuple[str, str]:
        """Return (args_paren, types_paren) for a possibly multi-line kernel.launch."""
        tail = line[m.end():] if m.end() <= len(line) else ""
        # Prefer the structured groups when the regex already captured them.
        if m.group(2) is not None:
            args = m.group(2)
            types = m.group(3) if m.group(3) is not None else m.group(2)
            return args, types
        return tail, tail

    def _size_of(self, expr: str, d: Definition, lo: int, upto: int) -> int | None:
        """Byte size a size expression denotes: a literal, or a name defined by
        index.constant / index.scale / index.mul / scalar.muli earlier in this body."""
        e = expr.strip()
        if re.fullmatch(r"\d+", e):
            return int(e)
        if e.startswith("0x"):
            return int(e, 16)
        table = getattr(self, "_cache", {}).get(d.name, {})
        if e in table:
            return table[e]
        # forward scan is intentionally avoided: Loom requires SSA dominance.
        return None

    # -- index constant table (rebuilt per definition, then cached) --------
    def _build_consts(self, d: Definition) -> dict[str, int]:
        consts: dict[str, int] = {}
        lines = self.lines
        hi = self._match_brace(d.start - 1)
        for j in range(d.start - 1, hi + 1):
            l = lines[j].strip()
            m = re.match(r"^(%\w+)\s*=\s*index\.constant\s+(\d+)\s*:\s*(index|offset)", l)
            if m:
                consts[m.group(1)] = int(m.group(2))
                continue
            m = re.match(r"^(%\w+)\s*=\s*scalar\.constant\s+(\d+)\s*:\s*i\w+", l)
            if m:
                consts[m.group(1)] = int(m.group(2))
                continue
            m = re.match(r"^(\w+)\s*=\s*index\.constant\s+(\d+)\s*:\s*(index|offset)", l)
            if m:
                consts[m.group(1)] = int(m.group(2))
                continue
            m = re.match(r"^(%\w+)\s*=\s*index\.scale\s+(%\w+)\s*,\s*(%\w+)\s*:\s*index,\s*offset\s*->\s*offset", l)
            if m and m.group(2) in consts and m.group(3) in consts:
                consts[m.group(1)] = consts[m.group(2)] * consts[m.group(3)]
                continue
            m = re.match(r"^(%\w+)\s*=\s*index\.mul\w*\s+(%\w+)\s*,\s*(%\w+)", l)
            if m and m.group(2) in consts and m.group(3) in consts:
                consts[m.group(1)] = consts[m.group(2)] * consts[m.group(3)]
                continue
            m = re.match(r"^(%\w+)\s*=\s*scalar\.muli\s+(%\w+)\s*,\s*(%\w+)", l)
            if m and m.group(2) in consts and m.group(3) in consts:
                consts[m.group(1)] = consts[m.group(2)] * consts[m.group(3)]
                continue
            m = re.match(r"^(\w+)\s*=\s*scalar\.constant\s+(\d+)\s*:\s*i\w+", l)
            if m:
                consts[m.group(1)] = int(m.group(2))
        return consts

    # -- analysis ----------------------------------------------------------
    def analyze(self) -> dict:
        findings: list[dict] = []
        stats = {"kernels": 0, "commands": 0, "funcs": 0, "allocas": 0,
                 "command_parameters": 0, "launch_sites": 0, "views": 0}
        by_name: dict[str, Definition] = {}
        for d in self.definitions:
            d.consts = self._build_consts(d)
            d.roots = self._own_roots(d)
            by_name.setdefault(d.name, d)
        for d in self.definitions:
            if d.kind == "kernel":
                stats["kernels"] += 1
            elif d.kind == "command":
                stats["commands"] += 1
            else:
                stats["funcs"] += 1
            stats["allocas"] += len(d.allocas)
            stats["command_parameters"] += len(d.command_params)
            stats["launch_sites"] += len(d.launches)
            stats["views"] += len(d.views)

            # ---- B: reference resolution ---------------------------------
            for ref in self._references(d):
                if not self._resolvable(d, ref["name"]):
                    findings.append(finding(
                        "UNDECLARED_BUFFER", ref["kind"],
                        f"{d.kind} @{d.name}:{ref['line']}",
                        f"reference to `{ref['name']}` has no declaration in @{d.name} "
                        f"(not a parameter, allocation, command.parameter, or SSA value)"))

            # ---- C: launch-site ABI --------------------------------------
            for site in d.launches:
                target = by_name.get(norm_ref(site["kernel"]))
                if target is None or target.kind != "kernel":
                    findings.append(finding(
                        "UNKNOWN_KERNEL", "kernel.launch",
                        f"{d.kind} @{d.name}:{site['line']}",
                        f"launches @<{site['kernel']}>, which no kernel.def declares"))
                    continue
                if len(site["args"]) != len(target.abi_params):
                    findings.append(finding(
                        "ARITY_MISMATCH", "kernel.launch",
                        f"{d.kind} @{d.name}:{site['line']}",
                        f"@{target.name} declares {len(target.abi_params)} parameters, "
                        f"the call supplies {len(site['args'])} arguments"))
                if site["types"] and len(site["types"]) != len(site["args"]):
                    findings.append(finding(
                        "TYPELIST_ARITY", "kernel.launch",
                        f"{d.kind} @{d.name}:{site['line']}",
                        f"{len(site['args'])} arguments but {len(site['types'])} entries "
                        f"in the argument type list"))
                for drift in self._drift(site, target):
                    findings.append(finding(
                        "ABI_DRIFT", "kernel.launch",
                        f"{d.kind} @{d.name}:{site['line']}",
                        f"@{target.name}: " + drift))

        # ---- D: root coverage (needs the whole binding graph) -------------
        self._bind_all(by_name)
        findings.extend(self._coverage(by_name))

        counts: dict[str, int] = {}
        for f in findings:
            counts[f["code"]] = counts.get(f["code"], 0) + 1
        return {"program": os.path.abspath(self.path), "stats": stats,
                "finding_counts": counts,
                "findings": findings[:MAX_FINDINGS],
                "findings_truncated": max(0, len(findings) - MAX_FINDINGS),
                "result": "PASS" if not findings else "FAIL"}

    def _own_roots(self, d: Definition) -> dict[str, int]:
        """Byte extent of every root this definition itself declares."""
        roots: dict[str, int] = {}
        for a in d.allocas:
            nb = a["bytes"] if a["bytes"] is not None else d.consts.get(a["size_expr"])
            if nb is not None:
                roots[a["id"]] = max(roots.get(a["id"], 0), nb)
        for cp in d.command_params:
            if cp["bytes"] is not None:
                roots[cp["id"]] = max(roots.get(cp["id"], 0), cp["bytes"])
        return roots

    def _bind_all(self, by_name: dict[str, Definition]) -> None:
        """For every kernel parameter, record the argument each call site binds to it."""
        for d in self.definitions:
            d.bindings = {}
        for d in self.definitions:
            for site in d.launches:
                t = by_name.get(norm_ref(site["kernel"]))
                if t is None or t.kind != "kernel":
                    continue
                for i, (pname, _ptype) in enumerate(t.abi_params[:len(site["args"])]):
                    t.bindings.setdefault(pname, []).append(
                        (site["args"][i], d.name, site["line"]))

    def _references(self, d: Definition) -> list[dict]:
        out = []
        for v in d.views:
            out.append({"name": v["root"], "kind": "buffer.view", "line": v["line"]})
        for cp in d.command_params:
            out.append({"name": cp["root"], "kind": "command.parameter", "line": cp["line"]})
        for s in d.launches:
            for a in s["args"]:
                if a.startswith("%"):
                    out.append({"name": a, "kind": "kernel.launch.arg", "line": s["line"]})
        for fc in d.func_calls:
            for a in fc["args"]:
                if a.startswith("%"):
                    out.append({"name": a, "kind": "func.call.arg", "line": fc["line"]})
        return out

    def _resolvable(self, d: Definition, name: str) -> bool:
        if name in d.assigns:
            return True
        for p in list(d.params) + list(d.abi_params):
            if p[0] == name:
                return True
        # `@name`-style root references (export names, e.g. %llm_advance in storage)
        return norm_ref(name) == d.name

    def _drift(self, site: dict, target: Definition) -> list[str]:
        """Report signature/call-site binding drift.

        A call site may rename an argument (the base program binds %q_in <- %q,
        %r_in <- %r_buf, %rel_bias <- %rbias_0) — that is *pairing*, allowed as long as
        the paired argument is at the same index. Drift is when the same argument name
        appears at a different index than its parameter, i.e. an insertion in the
        signature that the call site did not mirror at the same position.
        """
        out = []
        n = min(len(site["args"]), len(target.abi_params))
        # index map of arguments by name
        arg_index: dict[str, int] = {}
        for i, a in enumerate(site["args"]):
            arg_index.setdefault(a, i)
        moved = []
        for i, (pname, _ptype) in enumerate(target.abi_params[:n]):
            ai = arg_index.get(pname)
            if ai is not None and ai != i:
                moved.append((i, pname, ai))
        if not moved:
            return out
        # a param that moved is exactly the "inserted in the signature, appended in the
        # call" pattern; describe the full mis-binding for the affected window.
        det = []
        for i, pname, ai in moved:
            bound = site["args"][i] if i < len(site["args"]) else "<missing>"
            declared = target.abi_params[i][0]
            det.append(f"index {i}: parameter `{declared}` is bound to argument "
                       f"`{bound}` (that argument is declared at index {ai} of the ABI)")
        seen = set()
        lines = []
        for row in det:
            if row not in seen:
                seen.add(row)
                lines.append(row)
        return lines

    def _coverage(self, by_name: dict[str, Definition]) -> list[dict]:
        """Every view must fit inside the root it resolves to (bytes from the program).

        A definition sees its own roots and — for a kernel — the roots every call site
        binds to each of its parameters. The smallest binding wins: a kernel must be
        safe at every site that launches it.
        """
        out = []
        for d in self.definitions:
            roots = dict(d.roots)
            for pname, bound in d.bindings.items():
                known = [by_name[c].roots.get(a) for a, c, _ in bound if c in by_name]
                known = [k for k in known if k is not None]
                if known:
                    smallest = min(known)
                    if pname not in roots or smallest < roots[pname]:
                        roots[pname] = smallest
            for v in d.views:
                nb = v["bytes"]
                if nb is None:
                    continue
                off = 0
                if v["off"] not in ("0", "%zero", "") and v["off"].startswith("%"):
                    off = d.consts.get(v["off"], 0)
                if v["root"] in roots:
                    span = off + nb
                    if span > roots[v["root"]]:
                        out.append(finding(
                            "ROOT_TOO_SMALL", "buffer.view",
                            f"{d.kind} @{d.name}:{v['line']}",
                            f"view {v['view']} at offset {off} ({nb} B) needs {span} B "
                            f"from root `{v['root']}`, whose extent is {roots[v['root']]} B"))
        return out


def finding(code: str, kind: str, where: str, msg: str) -> dict:
    return {"code": code, "kind": kind, "where": where, "message": msg}


# ---------------------------------------------------------------- storage check

def check_storage(program: str, storage_path: str) -> list[dict]:
    """A command's launch parameters must be covered by the storage program."""
    out = []
    text = open(storage_path, encoding="utf-8", errors="replace").read()
    declared: dict[str, set[str]] = {}
    # `command.allocation @cmd [%a, %b, ...]` / `@storage.allocation @cmd [...]`
    for m in re.finditer(r"(?:command|storage)\.allocation\s+@(\w+)\s*\[([^\]]*)\]", text):
        declared[m.group(1)] = {p.strip() for p in m.group(2).split(",") if p.strip()}
    if not declared:
        return [finding("STORAGE_UNPARSED", "storage", os.path.abspath(storage_path),
                        "no allocation declarations found in the storage program")]
    prog = Program(program, open(program, encoding="utf-8", errors="replace").read())
    for d in prog.definitions:
        if d.kind != "command":
            continue
        params = {p for p, _ in d.abi_params}
        have = declared.get(d.name, set())
        missing = sorted(params - have)
        if missing:
            for p in missing:
                out.append(finding("STORAGE_NOT_DECLARED", "command.parameter",
                                   f"command @{d.name}",
                                   f"launch parameter `{p}` has no allocation entry in "
                                   f"{os.path.basename(storage_path)}"))
    return out


# ---------------------------------------------------------------- storage: 0.3 builder style
#
# A 0.3 storage program is code: `func.def @allocation(%records, %slot, %bytes, %clear)`
# writes rows into `%allocations` (`buffer.alloca<...>` sized `N x 24` bytes, viewed as
# `view<Nx3xi64>`, with `index.assume %slot [range(%slot, 0, N-1)]`), and every
# `func.call @allocation(%allocations, %cK, %bytes, %clear)` writes one slot of the
# table. The same file also declares the KV geometry (`%kv_position_bytes`,
# `%plane_count`, `%pool`) and the arena (`%arena_bytes`). Everything the program may
# address has to be inside what the storage declares -- that is the "billed arena" half
# of the check (AGENTS trap 52).
#
# Runtime contract (verified 2026-12-12 against hrx-system, tree 54b42d1d):
# `loom_serve_text_storage_initialize` in `loom/src/loom/serve/service/text/storage.c`
# maps the N*24-byte result buffer ONCE and reads record i at offset `i * 24` -- the
# host materializes the FINAL table state (LOOM_SERVE_TEXT_STORAGE_ALLOCATION_COUNT =
# 11 records). A conditional re-write of a slot that was already written is therefore a
# last-write-wins SIZE OVERRIDE, not a new row: row-count and slot-gap invariants apply
# to DISTINCT slots, and per-slot overrides are reported (slot_final / overrides) rather
# than flagged. This is the idiom the deployed pool64 storage.loom (sha 5133094f) uses
# for the llm.logits expansion of slot 5 (span_floor -> span_floor + per-slot vocab row).

BUILDER_ALLOCATION = re.compile(
    r"func\.call\s+@(\w+)\s*\(\s*(%[\w.]+)\s*,\s*(%[\w.]+|\d+)\s*,\s*"
    r"(%[\w.]+|\d+)\s*,\s*(%[\w.]+|\d+)\s*\)")


def parse_builder_storage(prog: "Program") -> dict:
    """Every allocation table a builder-style storage program declares, with its rows.

    A table is identified by the pair (function, root passed as its first argument):
    the function's own `buffer.view %records[...] : buffer -> view<Nx3xi64>` fixes the
    row count N, and each `func.call @allocation(root, slot, bytes, clear)` is one row.
    """
    by_name = {d.name: d for d in prog.definitions}
    tables: dict[tuple[str, str], dict] = {}
    for d in prog.definitions:
        if d.kind != "func":
            continue
        for fc in d.func_calls:
            g = by_name.get(fc["callee"])
            if g is None or not fc["args"]:
                continue
            arity = None
            for v in g.views:
                if v["root"] == fc["args"][0] or (g.params and v["root"] == g.params[0][0]):
                    t = v["view"]
                    m = re.match(r"view<(\d+)x3xi64>", t)
                    if m:
                        arity = max(arity or 0, int(m.group(1)))
            key = (fc["callee"], fc["args"][0])
            t = tables.setdefault(key, {"callee": fc["callee"], "root": fc["args"][0],
                                       "rows": [], "arity": arity, "from": d.name})
            if arity is not None:
                t["arity"] = max(t["arity"] or 0, arity)
            t["rows"].append({"slot": fc["args"][1], "bytes": fc["args"][2],
                              "clear": fc["args"][3], "line": fc["line"],
                              "via": d.name})
    # a func that is never called (a pure table builder) still counts as a table
    callees = {fc["callee"] for d in prog.definitions for fc in d.func_calls}
    for d in prog.definitions:
        if d.kind != "func" or d.name in callees:
            continue
        for v in d.views:
            m = re.match(r"view<(\d+)x3xi64>", v["view"])
            if not m:
                continue
            key = (d.name, v["root"])
            t = tables.setdefault(key, {"callee": d.name, "root": v["root"], "rows": [],
                                        "arity": int(m.group(1)), "from": d.name})
            t["arity"] = max(t["arity"] or 0, int(m.group(1)))
    return {"tables": {f"{a}:{b}": t for (a, b), t in tables.items()},
            "definitions": len(prog.definitions)}


SEED_PARAMS = {"maximum": 8192, "span_capacity": 800, "context": 196608,
               "pool": 4194304, "rows": 16, "pins": 0, "drafting": 0}


def eval_builder(text: str, seeds: dict[str, int]) -> dict[str, int]:
    """Evaluate the byte sizes a builder-style storage program computes from its params.

    The storage program is code, not a table (0.3 style): sizes are products and sums of
    the serve-time parameters (`--memory_bytes` sets the pool, the model.json sets
    maximum/rows/span_capacity). This walks the function bodies in order and evaluates the
    integer ops the builder uses, so the *declared* bytes come out of the file itself --
    the same job `tools/c2/byte-accounting/verify_program.py` does by hand-listing
    `want_sizes`, and the same inputs `bounds.py` takes.
    """
    v: dict[str, int] = {}
    for line in text.splitlines():
        l = line.strip()
        if not l:
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*(?:index|scalar)\.constant\s+(\d+)\s*:", l)
        if m:
            v[m.group(1)] = int(m.group(2)); continue
        m = re.match(r"^(%[\w.]+)\s*=\s*(?:scalar\.muli|index\.mul|index\.scale|"
                     r"scalar\.mului)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", l)
        if m:
            a, b = v.get(m.group(2)), v.get(m.group(3))
            if a is not None and b is not None:
                v[m.group(1)] = a * b
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*(?:scalar\.addi|index\.addi|index\.add|"
                     r"scalar\.addui)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", l)
        if m:
            a, b = v.get(m.group(2)), v.get(m.group(3))
            if a is not None and b is not None:
                v[m.group(1)] = a + b
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*(?:scalar\.divui|index\.div)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", l)
        if m:
            a, b = v.get(m.group(2)), v.get(m.group(3))
            if a is not None and b:
                v[m.group(1)] = a // b
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*(?:scalar\.maxui|index\.max)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", l)
        if m:
            a, b = v.get(m.group(2)), v.get(m.group(3))
            if a is not None and b is not None:
                v[m.group(1)] = max(a, b)
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*scalar\.cmpi\s+(ne|eq|slt|sge|ult|uge)\s+"
                     r"(%[\w.]+)\s*,\s*(%[\w.]+)\s*:", l)
        if m:
            a, b = v.get(m.group(3)), v.get(m.group(4))
            if a is None or b is None:
                continue
            ok = {"ne": a != b, "eq": a == b, "slt": a < b, "sge": a >= b,
                  "ult": a < b, "uge": a >= b}[m.group(2)]
            v[m.group(1)] = 1 if ok else 0
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*scf\.select\s+(%[\w.]+)\s*,\s*(%[\w.]+)\s*,\s*(%[\w.]+)", l)
        if m:
            c, a, b = v.get(m.group(2)), v.get(m.group(3)), v.get(m.group(4))
            if c is None or a is None or b is None:
                continue
            v[m.group(1)] = a if c else b
            continue
        m = re.match(r"^(%[\w.]+)\s*=\s*index\.cast\s+(%[\w.]+)\s*:", l)
        if m and m.group(2) in v:
            v[m.group(1)] = v[m.group(2)]
    for k, val in seeds.items():
        v.setdefault(f"%{k}", val)
        v.setdefault(k, val)
    # re-run once with the seeds available so parameter-derived sizes resolve too
    seeded = dict(v)
    for _ in range(2):
        head = {k: x for k, x in seeded.items()}
        for line in text.splitlines():
            l = line.strip()
            for rx, op in ((r"^(%[\w.]+)\s*=\s*(?:scalar\.muli|index\.mul|index\.scale)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", "mul"),
                           (r"^(%[\w.]+)\s*=\s*(?:scalar\.addi|index\.addi|index\.add)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", "add"),
                           (r"^(%[\w.]+)\s*=\s*(?:scalar\.divui|index\.div)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", "div"),
                           (r"^(%[\w.]+)\s*=\s*(?:scalar\.maxui|index\.max)\s+(%[\w.]+)\s*,\s*(%[\w.]+)", "max")):
                m = re.match(rx, l)
                if not m or m.group(1) in head:
                    continue
                a, b = head.get(m.group(2)), head.get(m.group(3))
                if a is None or b is None:
                    continue
                head[m.group(1)] = {"mul": a * b, "add": a + b, "div": a // b if b else 0,
                                    "max": max(a, b)}[op]
        v.update(head)
    return v


def program_arena_span(program_path: str) -> int | None:
    """Largest byte offset the program's own KV addressing can produce.

    The same inputs `tools/c2/byte-accounting/bounds.py` derives -- the program's own
    constants (position/page size, plane count) and the `index.assume [range(%pool_arg,
    LO, HI)]` bound it puts on its pool argument -- without needing a fixture. The
    addressing scheme is `(plane x pool + slot) x position_bytes`, so the region it can
    name is `planes x pool x position_bytes` bytes.
    """
    text = open(program_path, encoding="utf-8", errors="replace").read()
    best = None
    for body in re.split(r"\n(?=(?:kernel|func|command)\.def)", text):
        pools = [int(hi) for tgt, v, r, lo, hi in
                 re.findall(r"(?:(%[\w.]+)\s*=\s*)?index\.assume\s+(%[\w.]+)\s+"
                            r"\[range\((%[\w.]+),\s*(\d+),\s*(\d+)\)\]", body)
                 if "pool" in r or "pool" in v or "pool" in tgt]
        pos = [int(x) for x in re.findall(r"(?:index|scalar)\.constant\s+(\d+)\s*:\s*offset", body)
               if int(x) in (1024, 2048, 4096, 8192, 12288, 24576)]
        planes = [int(x) for x in re.findall(r"index\.constant\s+(\d+)\s*:\s*index", body)
                  if int(x) in (2, 4, 8, 16, 24, 32)]
        if not pools or not pos:
            continue
        span = max(pools) * min(pos)
        if planes:
            span = max(span, max(pools) * min(planes) * min(pos))
        best = span if best is None else max(best, span)
    return best


def check_builder_storage(storage_path: str, program_path: str | None = None,
                          seeds: dict[str, int] | None = None) -> dict:
    """Storage-internal invariants + the arena span the program can address.

    The table is modeled as FINAL STATE, the way the host materializer reads it
    (last-write-wins per slot; see the contract note above the parser): a slot
    written by several `@allocation` calls -- e.g. a baseline write followed by a
    conditional rewrite -- occupies one row, with the last write in program order
    winning. Wildcard slots (loop variables such as the zero-init `scf.for %i`) are
    treated as covering the whole table for gap purposes, since a sweep loop is the
    builder idiom for initializing every slot.
    """
    text = open(storage_path, encoding="utf-8", errors="replace").read()
    prog = Program(storage_path, text)
    st = parse_builder_storage(prog)
    vals = eval_builder(text, seeds or SEED_PARAMS)
    out: list[dict] = []
    tables = {}
    for key, t in st["tables"].items():
        n = t["arity"] or 0
        rows = t["rows"]
        row_reports = []
        concrete: dict[int, list[dict]] = {}
        wildcards = 0
        for r in rows:
            slot = r["slot"]
            sv = (vals.get(slot) if str(slot).startswith("%")
                  else int(slot) if str(slot).isdigit() else None)
            entry = {"slot": slot,
                     "slot_value": sv,
                     "bytes_name": r["bytes"],
                     "bytes": vals.get(r["bytes"]) if str(r["bytes"]).startswith("%")
                     else int(r["bytes"]) if str(r["bytes"]).isdigit() else None,
                     "line": r["line"]}
            row_reports.append(entry)
            if sv is None:
                wildcards += 1
            else:
                concrete.setdefault(sv, []).append(entry)
        tables[key] = {"arity": n, "rows": row_reports,
                       "wildcard_rows": wildcards,
                       "slot_final": {str(s): {"line": w[-1]["line"],
                                               "bytes_name": w[-1]["bytes_name"],
                                               "bytes": w[-1]["bytes"]}
                                      for s, w in sorted(concrete.items())},
                       "overrides": {str(s): [e["line"] for e in w]
                                     for s, w in sorted(concrete.items())
                                     if len(w) > 1}}
        where = f"{os.path.basename(storage_path)}:{key}"
        if len(concrete) > n:
            out.append(finding("STORAGE_ROW_COUNT", "storage.allocation", where,
                               f"`{key}` is declared for {n} slots but "
                               f"{len(concrete)} distinct slots are written to it"))
        out_of_range = sorted(s for s in concrete if not 0 <= s < n)
        uncovered = (sorted(s for s in range(n) if s not in concrete)
                     if wildcards == 0 else [])
        if out_of_range or uncovered:
            detail = []
            if out_of_range:
                detail.append(f"slots {out_of_range} are outside 0..{n - 1}")
            if uncovered:
                detail.append(f"slots {uncovered} are never written")
            out.append(finding("STORAGE_SLOT_GAP", "storage.allocation", where,
                               f"`{key}`: {'; '.join(detail)}"))
    arena = None
    for t in tables.values():
        for r in t["rows"]:
            if "arena" in (r["bytes_name"] or "") and r["bytes"] is not None:
                arena = r["bytes"] if arena is None else max(arena, r["bytes"])
    program_span = program_arena_span(program_path) if program_path else None
    if arena is not None and program_span is not None and program_span > arena:
        out.append(finding("ARENA_TOO_SMALL", "storage.allocation",
                           os.path.basename(storage_path),
                           f"the program can address {program_span} B of KV but the "
                           f"storage declares {arena} B of arena"))
    return {"storage": os.path.abspath(storage_path), "style": "builder",
            "tables": tables, "declared_arena_bytes": arena,
            "program_max_addressable_bytes": program_span,
            "findings": out, "result": "PASS" if not out else "FAIL"}


# ---------------------------------------------------------------- root ABI contract
#
# `--root-abi FILE` names the contract the service materialises for a model:
# {"commands": {"@llm_advance": [{"name": "weights", "type": "buffer"}, ...]}} (the same
# shape `tools/c2/byte-accounting/verify_program.py --root-abi` consumes). The program's
# `command.def ... launch(...)` list has to agree with it — that is the check that catches
# a root inserted into the ABI without a matching allocation, the C1 failure mode.

def check_root_abi(prog: "Program", path: str) -> list[dict]:
    out: list[dict] = []
    table = json.load(open(path, encoding="utf-8"))
    cmds = table.get("commands", table)
    for d in prog.definitions:
        if d.kind != "command":
            continue
        want = cmds.get("@" + d.name) or cmds.get(d.name)
        if want is None:
            out.append(finding(
                "ROOT_ABI_UNKNOWN_COMMAND", "root.abi",
                f"{os.path.basename(path)}: @{d.name}",
                f"the program declares command @{d.name} but the root ABI has no entry "
                f"for it"))
            continue
        have = [(n, t) for n, t in d.command_params]
        exp = [(w["name"], w.get("type", "buffer")) for w in want]
        if have != exp:
            out.append(finding(
                "ROOT_ABI_MISMATCH", "root.abi",
                f"{os.path.basename(path)}: @{d.name}",
                f"command @{d.name} launches {have} but the root ABI declares {exp}"))
    return out


# ---------------------------------------------------------------- compare
#
# `--compare BASE VARIANT` is how a candidate is judged against the program it replaces:
# every shared definition must be byte-identical unless `--expect-rename OLD NEW` says the
# rename was deliberate (mirrors `verify_program.py --expect-rename`).

def compare(base_path: str, variant_path: str,
            renames: list[tuple[str, str]] | None = None) -> dict:
    base = Program(base_path, open(base_path, encoding="utf-8", errors="replace").read()).analyze()
    variant = Program(variant_path,
                      open(variant_path, encoding="utf-8", errors="replace").read()).analyze()
    renames = list(renames or [])
    renamed_from = {o for o, _ in renames}
    renamed_to = {n for _, n in renames}
    findings = []
    base_sigs = _signatures(base_path)
    variant_sigs = _signatures(variant_path)
    for name, sig in base_sigs.items():
        if name in renamed_from:
            continue
        if name not in variant_sigs:
            findings.append(finding("DEFINITION_REMOVED", "compare", f"@{name}",
                                    f"@{name} exists in the base program and not in the "
                                    f"variant"))
        elif variant_sigs[name] != sig:
            findings.append(finding("DEFINITION_DRIFT", "compare", f"@{name}",
                                    f"@{name} differs from the base program\n"
                                    f"    base:    {sig}\n    variant: {variant_sigs[name]}"))
    for name in variant_sigs:
        if name in base_sigs or name in renamed_to:
            continue
        findings.append(finding("DEFINITION_ADDED", "compare", f"@{name}",
                                f"@{name} is new in the variant (not in the base program "
                                f"and not covered by --expect-rename)"))
    result = "PASS" if (not findings and base["result"] == "PASS") else "FAIL"
    return {"base": base, "variant": variant, "findings": findings,
            "renames": [{"from": o, "to": n} for o, n in renames],
            "result": result}


def _signatures(path: str) -> dict[str, str]:
    """name -> the exact declaration line of every definition in a program."""
    text = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out: dict[str, str] = {}
    for d in Program(path, "\n".join(text)).definitions:
        out[d.name] = text[d.start - 1].strip() if 0 < d.start <= len(text) else ""
    return out


# ---------------------------------------------------------------- selftest

def synthetic_drift_control(label: str, text: str) -> bool:
    """The self-contained negative control for the ABI drift detector.

    Take the text, insert one extra argument into one kernel's launch(...) list at
    the definition only, and require the checker to FAIL with ABI_DRIFT while the
    unmodified text PASSes. No historic artefact is ever read: callers pass either
    the built-in base program (tree-independent) or, e.g., the deployed pin's own
    text. On a real program the target is the first kernel with a same-name binding
    at an interior index k (1 <= k <= len(args)-2): the insertion at position 1
    shifts that parameter, and it stays inside the window the drift check examines
    (positions < min(args, abi_params)) — a binding only at index 0 or the last
    position would not be examined, so the control would prove nothing.
    """
    base_res = Program(label + " (unmodified)", text).analyze()
    if base_res["result"] != "PASS":
        print(f"[BAD] {label}: unmodified text is {base_res['result']} — the drift "
              f"control needs a clean base, else the FAIL proves nothing about the "
              f"insertion")
        return False
    prog = Program(label, text)
    by_name = {d.name: d for d in prog.definitions}
    mutated = None
    target_name, line_no = None, None
    for d in prog.definitions:
        if d.kind != "kernel" or len(d.abi_params) < 2:
            continue
        sites = [s for e in prog.definitions for s in e.launches
                 if by_name.get(norm_ref(s["kernel"])) is d]
        if not sites:
            continue
        j, _abi = prog._find_kernel_abi(d.start - 1)
        if j is None or not re.search(r"launch\s*\(\s*[^,]+,\s*", prog.lines[j]):
            continue
        for s in sites:
            na = len(s["args"])
            if not any(k < len(d.abi_params) and s["args"][k] == d.abi_params[k][0]
                       for k in range(1, na - 1)):
                continue
            line = prog.lines[j]
            m = re.search(r"(launch\s*\(\s*[^,]+,\s*)", line)
            if not m:
                continue
            lines = prog.lines[:]
            lines[j] = line[:m.end(1)] + "%abi_probe: buffer, " + line[m.end(1):]
            mutated, target_name, line_no = "\n".join(lines), d.name, j
            break
        if mutated is not None:
            break
    if mutated is None:
        print(f"[BAD] {label}: no kernel with an interior same-name binding — the "
              f"control cannot prove ABI_DRIFT on this text")
        return False
    mut_res = Program(label + " (definition-only launch-list insertion)", mutated).analyze()
    codes = sorted({f["code"] for f in mut_res["findings"]})
    n_drift = sum(1 for f in mut_res["findings"] if f["code"] == "ABI_DRIFT")
    good = mut_res["result"] == "FAIL" and "ABI_DRIFT" in codes
    print(f"[{'ok' if good else 'BAD'}] {label}: unmodified PASS; insertion into "
          f"@{target_name} line {line_no + 1} -> {mut_res['result']} "
          f"({','.join(codes) if codes else '-'}) with ABI_DRIFT x{n_drift}")
    return good


def selftest(program_path: str | None = None) -> int:
    """Positive control + negative controls, each mutating exactly one thing.

    With program_path, the synthetic ABI-drift control also runs on that
    program's own text (the gate passes the deployed pin); without it the
    control runs on the built-in base program only, so a bare selftest never
    depends on an artefact outside this tree.
    """
    base = """
kernel.def export("k_demo") @k_demo(%tokens: index) {
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%tokens) workgroup_size(%c1) : index
} launch(%tokens_arg: index, %src: buffer, %rel: buffer, %dst: buffer) {
  %zero = index.constant 0 : offset
  %v1 = buffer.view %src[%zero] : buffer -> view<1024xi8>
  %v2 = buffer.view %rel[%zero] : buffer -> view<65536xi8>
  %v3 = buffer.view %dst[%zero] : buffer -> view<1024xi8>
  kernel.return
}

command.def public target(@device) @cmd_demo() launch(%weights: buffer, %arena: buffer) {
  %tokens = index.constant 1 : index
  %c1 = index.constant 1 : index
  %rbias_0 = command.parameter %weights, "blk.0.rel_bias.weight" : view<65536xi8>
  %src_sz = index.constant 1024 : offset
  %src = buffer.alloca<global> align(16) %src_sz : buffer
  %dst_sz = index.constant 1024 : offset
  %dst = buffer.alloca<global> align(16) %dst_sz : buffer
  %r = kernel.launch @k_demo[%tokens](%tokens, %src, %rbias_0, %dst) : (index, buffer, view<65536xi8>, buffer)
  kernel.return
}
"""
    ok = True

    def run(label: str, src: str, expect: str, expect_code: str | None = None) -> None:
        nonlocal ok
        with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
            fh.write(src)
            path = fh.name
        try:
            res = Program(path, src).analyze()
        finally:
            os.unlink(path)
        codes = sorted({f["code"] for f in res["findings"]})
        good = res["result"] == expect and (expect_code is None or expect_code in codes)
        ok = ok and good
        print(f"[{'ok' if good else 'BAD'}] {label:44s} {res['result']:4s} "
              f"{','.join(codes) if codes else '-'}")

    run("control: minimal program", base, "PASS")

    # negative control 1: drop a declaration (the exact trap-52 shape)
    dropped = base.replace("  %src_sz = index.constant 1024 : offset\n"
                           "  %src = buffer.alloca<global> align(16) %src_sz : buffer\n", "")
    run("NEGATIVE: drop %src alloca", dropped, "FAIL", "UNDECLARED_BUFFER")

    # negative control 2: parameter inserted in the signature, argument appended at the
    # end — the C1 arm's exact defect on a smaller program.
    appended_sig = base.replace(
        "} launch(%tokens_arg: index, %src: buffer, %rel: buffer, %dst: buffer) {",
        "} launch(%tokens_arg: index, %src: buffer, %rel: buffer, %slab: buffer, %dst: buffer) {")
    appended_call = appended_sig.replace(
        "  %dst_sz = index.constant 1024 : offset\n"
        "  %dst = buffer.alloca<global> align(16) %dst_sz : buffer\n",
        "  %dst_sz = index.constant 1024 : offset\n"
        "  %dst = buffer.alloca<global> align(16) %dst_sz : buffer\n"
        "  %slab_sz = index.constant 512 : offset\n"
        "  %slab = buffer.alloca<global> align(256) %slab_sz : buffer\n")
    appended_call = appended_call.replace(
        "kernel.launch @k_demo[%tokens](%tokens, %src, %rbias_0, %dst) : "
        "(index, buffer, view<65536xi8>, buffer)",
        "kernel.launch @k_demo[%tokens](%tokens, %src, %rbias_0, %dst, %slab) : "
        "(index, buffer, view<65536xi8>, buffer, buffer)")
    run("NEGATIVE: param inserted, arg appended", appended_call, "FAIL", "ABI_DRIFT")
    # the same mutation also puts a 1024 B view on a 512 B root (param %dst <- %slab)
    run("NEGATIVE: ... and the mis-bound root is too small", appended_call,
        "FAIL", "ROOT_TOO_SMALL")

    # negative control 3: a view that exceeds its root
    overflow = base.replace("%v1 = buffer.view %src[%zero] : buffer -> view<1024xi8>",
                            "%v1 = buffer.view %src[%zero] : buffer -> view<4096xi8>")
    run("NEGATIVE: view 4096 B over a 1024 B root", overflow, "FAIL", "ROOT_TOO_SMALL")

    # negative control 4: arity mismatch
    arity = base.replace("(%tokens, %src, %rbias_0, %dst)", "(%tokens, %src, %rbias_0)")
    run("NEGATIVE: one argument fewer than the ABI", arity, "FAIL", "ARITY_MISMATCH")

    # positive control: storage coverage
    with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
        fh.write('command.allocation @cmd_demo [%weights, %arena, %rel_bias, %src, %dst]\n')
        sp = fh.name
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
            fh.write(base)
            pp = fh.name
        got = check_storage(pp, sp)
        os.unlink(pp)
    finally:
        os.unlink(sp)
    good = got == []
    ok = ok and good
    print(f"[{'ok' if good else 'BAD'}] {'control: storage covers the command':44s} "
          f"{'PASS' if good else 'FAIL'}")

    with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
        fh.write('command.allocation @cmd_demo [%weights]\n')
        sp = fh.name
    with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
        fh.write(base)
        pp = fh.name
    got = check_storage(pp, sp)
    os.unlink(pp)
    os.unlink(sp)
    good = bool(got) and all(f["code"] == "STORAGE_NOT_DECLARED" for f in got)
    ok = ok and good
    print(f"[{'ok' if good else 'BAD'}] {'NEGATIVE: storage row is missing roots':44s} "
          f"{'FAIL(expected)' if good else 'PASS'} ({len(got)} rows)")
    # builder-style storage: positive control + the two negative controls
    builder_ok = """
func.def @allocation(%records: buffer, %slot: index, %bytes: i64, %clear: i64) {
  %origin = index.constant 0 : offset
  %bounded = index.assume %slot [range(%slot, 0, 2)] : index
  %view = buffer.view %records[%origin] : buffer -> view<3x3xi64>
  func.return
}
func.def public @x_storage(%maximum: i64, %pool: i64) -> (buffer) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %c2 = index.constant 2 : index
  %c0_i64 = scalar.constant 0 : i64
  %c4_i64 = scalar.constant 4 : i64
  %c2048_i64 = scalar.constant 2048 : i64
  %token_bytes = scalar.muli %maximum, %c4_i64 : i64
  %pool_bytes = scalar.muli %pool, %c2048_i64 : i64
  %arena_bytes = scalar.addi %pool_bytes, %c4_i64 : i64
  %allocation_bytes = index.constant 72 : offset
  %allocations = buffer.alloca<private> align(8) %allocation_bytes : buffer
  func.call @allocation(%allocations, %c0, %token_bytes, %c0_i64) : (buffer, index, i64, i64)
  func.call @allocation(%allocations, %c1, %arena_bytes, %c0_i64) : (buffer, index, i64, i64)
  func.call @allocation(%allocations, %c2, %c4_i64, %c0_i64) : (buffer, index, i64, i64)
  func.return %allocations : buffer
}
"""
    program_ok = """
command.def public target(@device) @x() launch(%tokens: buffer, %arena: buffer) {
  %pool = index.assume %p [range(%p, 16, 4194304)] : index
  %pos_bytes = index.constant 2048 : offset
  %zero = index.constant 0 : offset
  kernel.return
}
"""
    def storage_case(label: str, storage: str, program: str, expect: str) -> None:
        nonlocal ok
        with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
            fh.write(storage); sp = fh.name
        with tempfile.NamedTemporaryFile("w", suffix=".loom", delete=False) as fh:
            fh.write(program); pp = fh.name
        r = check_builder_storage(sp, pp)
        os.unlink(sp); os.unlink(pp)
        good = r["result"] == expect
        ok = ok and good
        codes = ",".join(sorted({f["code"] for f in r["findings"]})) or "-"
        print(f"[{'ok' if good else 'BAD'}] {label:44s} {r['result']:4s} {codes}")

    storage_case("control: builder storage, 3 rows", builder_ok, program_ok, "PASS")
    # The deployed pool64 idiom: a slot is written unconditionally, then conditionally
    # re-written with a larger size (llm.logits expansion). Final-state semantics make
    # this ONE row with a size override -- must PASS with an override recorded.
    builder_override = builder_ok.replace(
        "  func.call @allocation(%allocations, %c2, %c4_i64, %c0_i64)"
        " : (buffer, index, i64, i64)\n",
        "  func.call @allocation(%allocations, %c2, %c4_i64, %c0_i64)"
        " : (buffer, index, i64, i64)\n"
        "  %flag = scalar.constant 1 : i64\n"
        "  %flagged = scalar.cmpi ne, %flag, %c0_i64 : i64\n"
        "  %big = scalar.constant 65536 : i64\n"
        "  scf.if %flagged {\n"
        "    func.call @allocation(%allocations, %c2, %big, %c0_i64)"
        " : (buffer, index, i64, i64)\n"
        "  }\n")
    storage_case("control: builder storage, conditional override", builder_override,
                 program_ok, "PASS")
    dropped = builder_ok.replace(
        "  func.call @allocation(%allocations, %c2, %c4_i64, %c0_i64)"
        " : (buffer, index, i64, i64)\n", "")
    storage_case("NEGATIVE: builder storage drops a row", dropped, program_ok, "FAIL")
    small = builder_ok.replace("%arena_bytes = scalar.addi %pool_bytes, %c4_i64 : i64",
                              "%arena_bytes = scalar.constant 8 : i64")
    big = program_ok.replace("range(%p, 16, 1024)", "range(%p, 16, 1048576)")
    storage_case("NEGATIVE: arena smaller than the program's span", small, big, "FAIL")

    # synthetic ABI-drift control: definition-only launch-list insertion must FAIL
    # with ABI_DRIFT while the unmodified text PASSes — the C1 arm's exact defect,
    # reproducible without the historic artefact (which is not in any tree).
    ok = synthetic_drift_control("built-in base program", base) and ok
    if program_path:
        text = open(program_path, encoding="utf-8", errors="replace").read()
        ok = synthetic_drift_control(program_path, text) and ok

    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ---------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="allocation-check.py",
        description="Static Loom allocation-safety checker (no GPU, no service).")
    ap.add_argument("program", nargs="?", help="program .loom file to check")
    ap.add_argument("--storage", help="storage .loom paired with PROGRAM (either style)")
    ap.add_argument("--root-abi", dest="root_abi",
                    help='root ABI contract JSON: {"commands": {"@cmd": [{"name","type"}...]}}')
    ap.add_argument("--compare", nargs=2, metavar=("BASE", "VARIANT"),
                    help="check a candidate against the program it replaces")
    ap.add_argument("--expect-rename", dest="expect_rename", action="append",
                    metavar=("OLD", "NEW"), default=[], nargs=2,
                    help="declare a deliberate rename (repeatable); without it a renamed "
                         "definition is reported as DEFINITION_REMOVED + DEFINITION_ADDED")
    for name, dflt in (("pool", SEED_PARAMS["pool"]), ("maximum", SEED_PARAMS["maximum"]),
                       ("rows", SEED_PARAMS["rows"]),
                       ("span-capacity", SEED_PARAMS["span_capacity"]),
                       ("context", SEED_PARAMS["context"]), ("pins", SEED_PARAMS["pins"]),
                       ("drafting", SEED_PARAMS["drafting"])):
        ap.add_argument(f"--{name.replace('_', '-')}", type=int, default=dflt,
                        help=f"serve-time parameter {name} (default {dflt}) used to "
                             "evaluate builder-style storage sizes")
    ap.add_argument("--out", help="write the full report as JSON")
    ap.add_argument("--max-print", dest="max_print", type=int, default=60)
    ap.add_argument("--selftest", nargs="?", const="", default=None, metavar="PROGRAM",
                    help="run the built-in controls; with PROGRAM, the synthetic "
                         "ABI-drift control also runs on that program's text")
    a = ap.parse_args(argv)

    if a.selftest is not None:
        return selftest(a.selftest or None)

    seeds = {"pool": a.pool, "maximum": a.maximum, "rows": a.rows,
             "span_capacity": a.span_capacity, "context": a.context, "pins": a.pins,
             "drafting": a.drafting}

    def storage_check(program_path: str) -> dict | None:
        if not a.storage:
            return None
        text = open(a.storage, encoding="utf-8", errors="replace").read()
        if re.search(r"(command|storage)\.allocation\s+@\w+\s*\[", text):
            st = {"style": "declarative",
                  "findings": check_storage(program_path, a.storage)}
        else:
            st = check_builder_storage(a.storage, program_path, seeds)
        st["result"] = "PASS" if not st["findings"] else "FAIL"
        return st

    if a.compare:
        base_path, variant_path = a.compare
        report = compare(base_path, variant_path, a.expect_rename)
        for key, path in (("base", base_path), ("variant", variant_path)):
            st = storage_check(path)
            report[key]["storage_check"] = st
            if st:
                report[f"{key}_storage_result"] = st["result"]
                report[key]["findings"] = list(report[key]["findings"]) + st["findings"]
                if st["findings"]:
                    report[key]["result"] = "FAIL"
            if a.root_abi:
                ra = check_root_abi(Program(path, open(path, encoding="utf-8",
                                                       errors="replace").read()),
                                    a.root_abi)
                report[f"{key}_root_abi"] = ra
                report[key]["findings"] = list(report[key]["findings"]) + ra
                if ra:
                    report[key]["result"] = "FAIL"
        ok = report["base"]["result"] == "PASS" and report["variant"]["result"] == "PASS"
        report["result"] = "PASS" if ok else "FAIL"
        for key in ("base", "variant"):
            r = report[key]
            print(f"{key:8s} {r['result']:4s} {json.dumps(r['stats'])}")
            for f in r["findings"][:a.max_print]:
                print(f"  {f['code']:22s} {f['where'][:44]:44s} {f['message'][:110]}")
            if len(r["findings"]) > a.max_print:
                print(f"  ... {len(r['findings']) - a.max_print} more")
        if a.out:
            with open(a.out, "w") as fh:
                json.dump(report, fh, indent=1)
        return 0 if ok else 1

    if not a.program:
        ap.error("PROGRAM required (or --selftest / --compare BASE VARIANT)")
    prog = Program(a.program, open(a.program, encoding="utf-8", errors="replace").read())
    res = prog.analyze()
    if a.root_abi:
        res["root_abi_check"] = check_root_abi(prog, a.root_abi)
        res["findings"] = res["findings"] + res["root_abi_check"]
    st = storage_check(a.program)
    if st:
        res["storage_check"] = st
        res["findings"] = res["findings"] + st["findings"]
    res["result"] = "PASS" if not res["findings"] else "FAIL"
    print(f"{res['result']:4s} {json.dumps(res['stats'])}")
    for f in res["findings"][:a.max_print]:
        print(f"  {f['code']:22s} {f['where'][:44]:44s} {f['message'][:110]}")
    if len(res["findings"]) > a.max_print:
        print(f"  ... {len(res['findings']) - a.max_print} more")
    if a.out:
        with open(a.out, "w") as fh:
            json.dump(res, fh, indent=1)
    return 0 if res["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
