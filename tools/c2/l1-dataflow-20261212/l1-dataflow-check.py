#!/usr/bin/env python3
"""l1-dataflow-check.py -- does a program's LAUNCH GRAPH produce what its kernels READ?

The L1 equivalence gate compares each kernel against its fixtures. It never asks whether
the program that launches those kernels wires the buffers together. That blind spot cost
the C1 arm-B window on 2026-12-12: `programs/variant-l1.loom` passed L1 **12/12 shapes
bit-identically** while its producer kernel `@g_ink_attn_rel_slab` (and `..._log2`) had
**zero launch sites** in any command, so the reader `@g_ink_attn_split_swa` kept reading
`%rel_bias[65536] : view<[%tokens]x24x1024xf32>` from a `view<65536xi8>` weight table --
a silent, deterministic out-of-bounds read that answered wrong when served
(`c1-wrongout-20261212/records/sentinel-experiment-20261212.json`, `NOTES.md`).

Two static checks, both derivable from the program text with no SDK and no device:

  1. DEAD_PRODUCER -- an exported kernel that WRITES a buffer region some live kernel
     READS, but which is launched from no command. Names the producer and every reader.
     A kernel that is exported and writes nothing, or whose output nothing reads, is not
     reported (that is the difference between a check and a lint: `kernel-index.sh`
     already lists zero-launch kernels; the claim that matters is "content was read that
     nobody produced").

  2. BINDING_TOO_SMALL -- a kernel reads `arg[off]` (a `buffer.view` at offset `off` into
     a buffer argument) where the buffer the launch site actually binds to that argument
     is smaller than `off + extent`. Reported with the arithmetic
     (`off + extent > bytes`), per binding, at the smallest binding.
     `apu-swastage-20261211/allocation-check.py` also has a ROOT_TOO_SMALL, but it skips
     every view whose element count is not statically knowable -- it returns None for
     `view<[%tokens]x24x1024xf32>` and moves on. That is exactly the class of view that
     read past the 65,536-byte table in arm B, which is why that checker returned PASS
     (`c1-fixtures-20261212/records/allocation-check-20261212.json`: 4,756 views, 0
     findings). Here a dynamic dimension is resolved through the program's own
     `index.assume ... [range(x, LO, HI)]` and the MINIMUM extent is used, so a failure is
     a failure at every legal value of the dimension, never a guess.

Coverage this check deliberately does not claim (stated so a PASS is not over-read):
  * `template.apply<@T>` sites are expanded one level (T's body's `kernel.launch` args are
    mapped through T's parameter list to the caller's arguments); a second nesting level
    reports as unresolved rather than as a pass.
  * Arguments whose size the program does not state (a `buffer`-typed parameter with no
    `view<...>` size, a `config.get`-derived size) are counted in
    `bindings_unresolved` and printed -- an argument that cannot be sized cannot be
    checked, and that is a number in the report, not a silence.
  * `buffer.alloca` sizes come from the definition's own constant table (SSA order); a
    size expression the table cannot evaluate is counted, not assumed.

Usage
  l1-dataflow-check.py PROGRAM [PROGRAM ...]     check the named programs (0 PASS/1 FAIL)
  l1-dataflow-check.py --all [--registry FILE]   check every registered program, compare
                                                 each result with its registered verdict
  l1-dataflow-check.py --selftest                built-in controls (no file needed)
  l1-dataflow-check.py ... --out REPORT.json     write the machine-readable report
Exit: 0 ok, 1 a finding / a registered verdict that moved, 2 usage or unreadable input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MAX_LIST = 6  # cap per-finding lists; the count is always exact

ELEMENT_BYTES = {
    "i8": 1, "u8": 1, "f8E4M3": 1, "f8E5M2": 1, "i1": 1, "i1u": 1,
    "i16": 2, "u16": 2, "f16": 2, "bf16": 2,
    "i32": 4, "u32": 4, "f32": 4, "i64": 8, "u64": 8, "f64": 8,
}

# --- grammar -----------------------------------------------------------------
# Definition headers are anchored at column 0 (verified against both c1-fixtures
# programs: 0 indented `kernel.def`, 0 indented `template.def`).
KERNEL_H = re.compile(
    r"^kernel\.def\b(?:\s+target\(@[\w.]+\))?\s*(?:export\(\"([^\"]+)\"\)\s*)?@([\w.]+)"
    r"\s*(\([^)]*\))?\s*\{")
COMMAND_H = re.compile(
    r"^command\.def\b(?:\s+public)?\s*(?:target\(@[\w.]+\))?\s*@([\w.]+)\s*(\([^)]*\))?\s*"
    r"(?:launch\s*\(([^)]*)\))?\s*\{")
FUNC_H = re.compile(r"^func\.def\b(?:\s+public|\s+private)?\s*@([\w.]+)\s*(\([^)]*\))[^{]*\{")
TEMPLATE_H = re.compile(
    r"^template\.def(?:<\s*@([\w.]+)\s*>)?(?:\s+target\(@[\w.]+\))?\s*@([\w.]+)\s*(\([^)]*\))"
    r"\s*\{")
# a kernel's launch(...) ABI lives on the line closing its config block: `} launch(...)  {`
KERNEL_ABI = re.compile(r"^\}\s*launch\s*\(([^)]*)\)\s*\{")
# inner ops
ASSIGN_ALL = re.compile(r"^\s*((?:%[\w.]+\s*,\s*)*%[\w.]+)\s*=")
CONSTANT = re.compile(r"^\s*(%[\w.]+)\s*=\s*(index\.constant|scalar\.constant)\s+(\S+)\s*:")
ASSUME = re.compile(r"^\s*(%[\w.]+)\s*=\s*index\.assume\s+%[\w.]+\s+\[([^\]]*)\]")
RANGE = re.compile(r"range\(%[\w.]+,\s*(\d+),\s*(\d+)\)")
BINOPS = ("index.add", "index.sub", "index.mul", "index.min", "index.max", "index.div",
          "index.rem", "index.scale")
BINOP = re.compile(r"^\s*(%[\w.]+)\s*=\s?(" + "|".join(BINOPS) + r")\s+(%[\w.]+),\s*(%[\w.]+)\s*:")
CAST = re.compile(r"^\s*(%[\w.]+)\s*=\s*index\.cast\s+(%[\w.]+)\s*:")
ALLOCATABLE_OPS = ("alloca", "alloc", "create", "assume")
ALLOCA = re.compile(
    r"^\s*(%[\w.]+)\s*=\s*buffer\.(" + "|".join(ALLOCATABLE_OPS) + r")\s*<(\w+)>\s*"
    r"(?:align\((\d+)\)\s+)?(%[\w.]+|0x[0-9a-fA-F]+|\d+)\s*:\s*buffer")
COMMAND_PARAM = re.compile(
    r"^\s*(%[\w.]+)\s*=\s*command\.parameter\s+(%[\w.]+)\s*,\s*\"([^\"]*)\"\s*:\s*(view<[^>]+>)")
VIEW_DECL = re.compile(r"(?:^|[,\s(])(%[\w.]+)\s*=\s*buffer\.view\s+(%[\w.]+)\s*\[([^\]]*)\]"
                       r"\s*:\s*buffer\s*->\s*(view<[^>]+>)")
WRITE_ACC = re.compile(r"(?:^|[,\s(])(?:view\.store|vector\.store|buffer\.store)\s+"
                       r"(?:\S+\s*,\s*)?(%[\w.]+)\s*\[([^\]]*)\]")
READ_ACC = re.compile(r"(?:^|[,\s(])(?:view\.load|vector\.load|buffer\.load)\s+"
                      r"(?:\S+\s*,\s*)?(%[\w.]+)\s*\[([^\]]*)\]")
LAUNCH = re.compile(r"(?<![\w.])kernel\.launch\s+@([\w.]+)(?:\[[^\]]*\])?\s*(\(([^)]*)\))?")
APPLY = re.compile(r"template\.apply\s*<\s*@([\w.]+)\s*>\s*(\(([^)]*)\))?")


def split_params(text: str) -> list[tuple[str, str]]:
    """`( %a: index, %b: buffer )` -> [('%a','index'), ...]."""
    out = []
    for part in (text or "").strip().strip("()").split(","):
        part = part.strip()
        if not part:
            continue
        name, _, typ = part.partition(":")
        out.append((name.strip(), typ.strip()))
    return out


def view_extent(view_type: str, consts: dict[str, tuple[int, int]]) -> tuple[int, int] | None:
    """(min_bytes, max_bytes) a `view<...>` can denote, or None when unprovable.

    Dimensions are either literals (`24`), bracketed dynamic dimensions (`[%tokens]`), or
    plain names in Loom's vector-ish form. A dynamic dimension is resolved through the
    defining scope's constant table, where `index.assume ... [range(x, LO, HI)]` records
    (LO, HI); a literal records (N, N). Unknown element type or unknown dimension is
    None -- reported as unjudged, never silently passed.
    """
    t = view_type.strip()
    if not (t.startswith("view<") and t.endswith(">")):
        return None
    inner = t[5:-1].strip()
    if not inner:
        return None
    parts = inner.split("x")
    elem = parts[-1]
    dims = parts[:-1]
    nb = ELEMENT_BYTES.get(elem)
    if nb is None:
        return None
    lo, hi = 1, 1
    for d in dims:
        d = d.strip()
        m = re.fullmatch(r"\[(%?[\w.]+)\]", d)
        if m:
            name = m.group(1)
            if re.fullmatch(r"\d+", name):
                continue  # bracketed literal
            rng = consts.get(name)
            if rng is None:
                return None
            lo *= rng[0]
            hi *= rng[1]
        elif re.fullmatch(r"\d+", d):
            lo *= int(d)
            hi *= int(d)
        else:
            rng = consts.get(d if d.startswith("%") else "%" + d)
            if rng is None:
                return None
            lo *= rng[0]
            hi *= rng[1]
    return lo * nb, hi * nb


class Scope:
    """One kernel.def / command.def / func.def / template.def and everything under it."""

    def __init__(self, kind: str, name: str, params: list[tuple[str, str]],
                 abi: list[tuple[str, str]], line: int, export_name: str | None = None):
        self.kind = kind
        self.name = name
        self.params = params
        self.abi = abi
        self.line = line
        self.export_name = export_name
        self.consts: dict[str, tuple[int, int]] = {}     # name -> (min, max)
        self.roots: dict[str, int] = {}                  # name -> bytes (min)
        self.ids: dict[str, str] = {}                    # name -> program-wide root id
        self.views: list[dict] = []                      # declared buffer.views
        self.views_by_name: dict[str, dict] = {}
        self.views_by_root: dict[str, list[dict]] = {}
        self.writes: dict[str, list[dict]] = {}           # root -> [view records written]
        self.reads: dict[str, list[dict]] = {}            # root -> [view records read]
        self.sites: list[dict] = []                       # {kind,target,args,line}
        self.templates: list["Scope"] = []
        self.text_end = line

    def add(self, d: dict) -> None:
        self.views.append(d)
        self.views_by_name.setdefault(d["name"], d)
        self.views_by_root.setdefault(d["root"], []).append(d)

    @property
    def label(self) -> str:
        return f"{self.kind} @{self.name}:{self.line}"


class Program:
    def __init__(self, path: str, text: str):
        self.path = path
        self.text = text
        self.lines = text.splitlines()
        self.scopes: list[Scope] = []
        self.kernels: dict[str, Scope] = {}        # by @name and by export("...") name
        self.templates: dict[str, Scope] = {}
        self._parse()

    # -- parsing ---------------------------------------------------------
    def _headers(self, lines: list[str], lo: int, hi: int) -> list[tuple[int, str, str, str]]:
        """(line_index, kind, name, rest) for every definition header inside [lo, hi]."""
        out = []
        for j in range(lo, hi + 1):
            s = lines[j]
            if s.startswith("kernel.def"):
                m = KERNEL_H.match(s)
                if m:
                    out.append((j, "kernel", m.group(2) or m.group(1) or "", s))
            elif s.startswith("command.def"):
                m = COMMAND_H.match(s)
                if m and m.group(1):
                    out.append((j, "command", m.group(1), s))
            elif s.startswith("func.def"):
                m = FUNC_H.match(s)
                if m:
                    out.append((j, "func", m.group(1), s))
            elif s.startswith("template.def"):
                m = TEMPLATE_H.match(s)
                if m:
                    out.append((j, "template", m.group(1) or m.group(2), s))
        return out

    def _parse(self) -> None:
        lines = self.lines
        n = len(lines)
        j = 0
        while j < n:
            found = self._headers(lines, j, j)
            if not found:
                j += 1
                continue
            idx, kind, name, header = found[0]
            if kind == "kernel":
                m = KERNEL_H.match(header)
                params = split_params(m.group(3) or "")
                end = self._match_brace(idx)
                abi_line = self._find_abi(idx, end)
                abi = split_params(abi_line[1]) if abi_line else params
                sc = Scope("kernel", name, params, abi, idx + 1, export_name=m.group(1))
                self._scan(sc, (abi_line[0] + 1) if abi_line else idx + 1, end - 1)
                self.kernels.setdefault(name, sc)
                if m.group(1):
                    self.kernels.setdefault(m.group(1), sc)
            elif kind == "command":
                m = COMMAND_H.match(header)
                params = split_params(m.group(2) or "")
                abi = split_params(m.group(3)) if m.group(3) else params
                end = self._match_brace(idx)
                sc = Scope("command", name, params, abi, idx + 1)
                self._scan_command(sc, idx + 1, end)
            elif kind == "func":
                m = FUNC_H.match(header)
                params = split_params(m.group(2) or "")
                end = self._match_brace(idx)
                sc = Scope("func", name, params, params, idx + 1)
                self._scan(sc, idx + 1, end)
            else:  # template.def at top level
                m = TEMPLATE_H.match(header)
                params = split_params(m.group(3) or "")
                end = self._match_brace(idx)
                sc = Scope("template", m.group(1) or m.group(2), params, params, idx + 1)
                self._scan(sc, idx + 1, end)
                self.templates.setdefault(sc.name, sc)
            sc.text_end = end
            self.scopes.append(sc)
            j = end + 1

    def _find_abi(self, start: int, end: int) -> tuple[int, str] | None:
        """A kernel's `} launch(...)  {` line -- the line that closes its config block and
        carries the launch ABI every call site binds to. Searched only inside the
        definition's own brace extent, so a kernel without one never borrows a later
        kernel's ABI."""
        for j in range(start + 1, end):
            m = KERNEL_ABI.match(self.lines[j].rstrip())
            if m:
                return (j, m.group(1))
        return None

    def _match_brace(self, start: int) -> int:
        depth = 0
        for j in range(start, len(self.lines)):
            depth += self.lines[j].count("{") - self.lines[j].count("}")
            if depth <= 0 and j >= start:
                return j
        return len(self.lines) - 1

    def _scan_command(self, sc: Scope, lo: int, hi: int) -> None:
        """A command body: its own ops, plus the template.def blocks nested inside it."""
        j = lo
        while j <= hi:
            s = self.lines[j].lstrip()
            if s.startswith("template.def"):
                m = TEMPLATE_H.match(s)
                if m:
                    end = self._match_brace(j)
                    t = Scope("template", m.group(1) or m.group(2),
                              split_params(m.group(3) or ""), split_params(m.group(3) or ""),
                              j + 1)
                    self._scan(t, j + 1, end)
                    sc.templates.append(t)
                    self.templates.setdefault(t.name, t)
                    j = end + 1
                    continue
            self._scan_line(sc, j)
            j += 1

    def _scan(self, sc: Scope, lo: int, hi: int) -> None:
        for j in range(lo, hi + 1):
            self._scan_line(sc, j)

    def _scan_line(self, sc: Scope, j: int) -> None:
        line = self.lines[j].strip()
        if not line or line.startswith("//"):
            return
        ln = j + 1
        # ---- declarations -------------------------------------------------
        mc = CONSTANT.match(line)
        if mc and re.fullmatch(r"-?\d+", mc.group(3)):
            v = int(mc.group(3))
            sc.consts.setdefault(mc.group(1), (v, v))
        else:
            ma = ASSUME.match(line)
            if ma:
                rng = RANGE.search(ma.group(2) or "")
                if rng:
                    sc.consts.setdefault(ma.group(1), (int(rng.group(1)), int(rng.group(2))))
            else:
                mb = BINOP.match(line)
                if mb and mb.group(2) in sc.consts and mb.group(3) in sc.consts:
                    a, b = sc.consts[mb.group(2)], sc.consts[mb.group(3)]
                    op = mb.group(1)
                    fn = {"index.add": lambda x, y: x + y, "index.sub": lambda x, y: x - y,
                          "index.mul": lambda x, y: x * y, "index.scale": lambda x, y: x * y,
                          "index.min": min, "index.max": max,
                          "index.div": (lambda x, y: x // y if y else None),
                          "index.rem": (lambda x, y: x % y if y else None)}[op]
                    lo_v, hi_v = fn(a[0], b[0]), fn(a[1], b[1])
                    if lo_v is not None and hi_v is not None:
                        sc.consts.setdefault(mb.group(1), (min(lo_v, hi_v), max(lo_v, hi_v)))
                else:
                    mk = CAST.match(line)
                    if mk and mk.group(2) in sc.consts:
                        sc.consts.setdefault(mk.group(1), sc.consts[mk.group(2)])
        # Typed parameters are sized roots too (`%a5: view<7520256xi8>`); SSA names that
        # are not allocatable results and not views carry no size and are left unjudged.
        # sized roots: command.parameter and buffer.alloca
        mp = COMMAND_PARAM.match(line)
        if mp:
            sc.ids.setdefault(mp.group(1), mp.group(3))  # the exported buffer symbol
            nb = view_extent(mp.group(4), sc.consts)
            if nb is not None:
                sc.roots[mp.group(1)] = min(sc.roots.get(mp.group(1), nb[0]), nb[0])
        mal = ALLOCA.match(line)
        if mal:
            sc.ids.setdefault(mal.group(1), f"{sc.name}{mal.group(1)}")
            nb = None
            expr = mal.group(5)
            if re.fullmatch(r"\d+", expr):
                nb = int(expr)
            elif expr in sc.consts:
                nb = sc.consts[expr][0]
            elif expr.startswith("0x"):
                nb = int(expr, 16)
            if nb is not None:
                sc.roots[mal.group(1)] = min(sc.roots.get(mal.group(1), nb), nb)
        for pname, ptype in list(sc.params) + list(sc.abi):
            if ptype.startswith("view<"):
                sc.ids.setdefault(pname, f"{sc.name}{pname}")
                nb = view_extent(ptype, sc.consts)
                if nb is not None:
                    sc.roots[pname] = min(sc.roots.get(pname, nb[0]), nb[0])
        # ---- views --------------------------------------------------------
        for name, root, off, vtype in VIEW_DECL.findall(line):
            v = {"name": name, "root": root, "off": off.strip(), "view": vtype, "line": ln}
            sc.add(v)
        # ---- accesses -----------------------------------------------------
        for vname, _idx in WRITE_ACC.findall(line):
            v = sc.views_by_name.get(vname)
            if v is not None:
                sc.writes.setdefault(v["root"], []).append(v)
        for vname, _idx in READ_ACC.findall(line):
            v = sc.views_by_name.get(vname)
            if v is not None:
                sc.reads.setdefault(v["root"], []).append(v)
        # ---- dispatch sites ----------------------------------------------
        ml = LAUNCH.search(line)
        if ml and "kernel.launch" in line:
            args = [a.strip() for a in (ml.group(3) or "").split(",") if a.strip()]
            sc.sites.append({"kind": "kernel.launch", "target": ml.group(1),
                             "args": args, "line": ln})
        ma = APPLY.search(line)
        if ma:
            args = [a.strip() for a in (ma.group(3) or "").split(",") if a.strip()]
            sc.sites.append({"kind": "template.apply", "target": ma.group(1),
                             "args": args, "line": ln})

    # -- derived views ----------------------------------------------------
    def launch_counts(self) -> dict[str, int]:
        """kernel name -> static launch sites, counting sites inside template bodies."""
        counts: dict[str, int] = {}

        def add(scope: Scope) -> None:
            for s in scope.sites:
                if s["kind"] == "kernel.launch":
                    counts[s["target"]] = counts.get(s["target"], 0) + 1
            for t in scope.templates:
                add(t)

        for sc in self.scopes:
            add(sc)
        return counts

    def effective_sites(self, sc: Scope) -> list[tuple[str, list[str], int, str]]:
        """(kernel, args_in_scoped_terms, line, via) for a scope, templates expanded.

        A `kernel.launch` inside `template.def<@T>` names T's own parameters; the
        `template.apply<@T>(...)` site in the command binds those parameters. Expanding
        one level turns template launches into command-scope launches, so a kernel reached
        only through a template is still seen as launched (check 1) and its bindings are
        still sized (check 2). Two levels of nesting report as unresolved.
        """
        out: list[tuple[str, list[str], int, str]] = []
        for s in sc.sites:
            if s["kind"] == "kernel.launch":
                out.append((s["target"], s["args"], s["line"], sc.name))
        for t in sc.templates:
            applies = [s for s in sc.sites if s["kind"] == "template.apply"
                       and s["target"] == t.name]
            for ks in t.sites:
                if ks["kind"] != "kernel.launch":
                    continue
                for ap in applies:
                    mapped = [ap["args"][i] if i < len(ap["args"]) else None
                              for i in range(len(t.abi))]
                    out.append((ks["target"], [a for a in mapped if a], ks["line"],
                                f"{sc.name}>template {t.name}"))
        return out


# ---------------------------------------------------------------- the checks

class Graph:
    """Buffer identity, and what every kernel produces and consumes through it.

    `buffer.view %p[off]` inside a kernel names one of that kernel's own parameters; the
    buffer it denotes is whatever the launch sites bind to that parameter -- a
    `command.parameter "llm.rel_norm_bias"` symbol or a `buffer.alloca` in the enclosing
    command, or, for a kernel launched from inside a `template.def`, the argument that the
    matching `template.apply` passes. Resolving that indirection is what lets both checks
    reason about "the same buffer" instead of "the same local name":

      * a launched kernel's parameter resolves through its own launch sites (one level of
        template expansion -- a second nesting level reports as unresolved, never as a
        pass);
      * an unlaunched kernel has no sites of its own, so its parameter resolves through
        every other kernel's binding of the same parameter name: the naming convention the
        C1 pair shared (`%rel_bias` in the dead producer and in the reader that kept
        reading it, which is exactly the observation recorded in NOTES.md). A dead writer
        whose parameter name appears nowhere else is counted in `accessors_unattributed`
        and skipped, never guessed at.
    """

    def __init__(self, prog: Program):
        self.prog = prog
        self.counts = prog.launch_counts()               # kernel -> static launch sites
        # (kernel, param) -> [(defining scope, bound argument, site line)] -- the only
        # evidence the program gives that a parameter denotes a given buffer.
        self.bindings: dict[tuple[str, str], list[tuple[Scope, str, int]]] = {}
        self.sites: list[tuple[str, str, int]] = []      # (via, kernel, line)
        self.param_index: dict[str, set[str]] = {}       # param name -> root ids anywhere
        self.id_bytes: dict[str, int] = {}               # root id -> bytes (min)
        for sc in prog.scopes:
            for name, size in sc.roots.items():
                rid = sc.ids.get(name)
                if rid is not None:
                    self._size(rid, size)
            for kname, args, line, via in prog.effective_sites(sc):
                K = prog.kernels.get(kname)
                if K is None or kname != K.name:
                    continue                             # export-name aliases count once
                self.sites.append((via, kname, line))
                for i, arg in enumerate(args[:len(K.abi)]):
                    self.bindings.setdefault((kname, K.abi[i][0]), []).append(
                        (sc, arg, line))
        for (_k, pname), bound in self.bindings.items():
            for sc, arg, _line in bound:
                for rid in self.ids_in(sc, arg):
                    self.param_index.setdefault(pname, set()).add(rid)
        # Accessors, split by how solid the buffer identity is.
        #   exact    -- the kernel IS launched and the buffer is what its launch site binds
        #               (this is the only class check 2 judges, and the only class that
        #               proves something was really consumed);
        #   inferred -- the kernel is exported but never launched, so its parameter denotes
        #               nothing on its own; the buffer is attributed by parameter-name
        #               convention (the C1 pair shared `%rel_bias`). Used only to name the
        #               dead producer of a region somebody does read.
        self.access: list[dict] = []                      # exact accessors (check 2 input)
        self.writes_by_id: dict[str, list[dict]] = {}     # id -> writes (exact + inferred)
        self.reads_by_id: dict[str, list[dict]] = {}      # id -> reads (exact only)
        self.unattributed = 0                             # accesses with no resolvable buf
        for name, K in sorted(prog.kernels.items()):
            if name != K.name:
                continue                                  # export-name aliases are one scope
            live = self.counts.get(name, 0) > 0
            for bucket in ("writes", "reads"):
                for root, views in sorted(getattr(K, bucket).items()):
                    exact = self.exact_for(name, root)     # [(id, bytes)] from its own sites
                    inferred = [] if exact or live else sorted(self.param_index.get(root, ()))
                    if not exact and not inferred:
                        self.unattributed += len(views)
                    targets = ([(rid, sz, False) for rid, sz in exact]
                               + [(rid, self.id_bytes.get(rid), True) for rid in inferred])
                    for v in views:
                        ext = view_extent(v["view"], K.consts)
                        off = self.offset_of(K, v["off"])
                        if ext is None or off is None:
                            continue
                        for rid, size, was_inferred in targets:
                            rec = {"kernel": name, "op": bucket[:-1], "root": root,
                                   "id": rid, "size": size, "off": off, "ext": ext,
                                   "line": v["line"], "view": v["view"],
                                   "via": self.how(name), "inferred": was_inferred}
                            if not was_inferred:
                                self.access.append(rec)
                            if bucket == "writes" or not was_inferred:
                                (self.writes_by_id if bucket == "writes"
                                 else self.reads_by_id).setdefault(rid, []).append(rec)

    # -- helpers ----------------------------------------------------------
    def _size(self, rid: str, size: int) -> None:
        cur = self.id_bytes.get(rid)
        self.id_bytes[rid] = size if cur is None else min(cur, size)

    @staticmethod
    def ids_in(scope: Scope, arg: str) -> set[str]:
        """The buffer ids a scope's own term `arg` denotes (empty when it is not a buffer)."""
        rid = scope.ids.get(arg)
        return set() if rid is None else {rid}

    def exact_for(self, kname: str, param: str) -> list[tuple[str, int | None]]:
        """(buffer id, bytes) pairs a parameter denotes, from that kernel's own launch
        sites. Empty for a kernel that is never launched -- its parameters denote nothing
        until something launches it, which is why check 1 needs a second, weaker notion of
        identity for the dead-producer side."""
        out: list[tuple[str, int | None]] = []
        for sc, arg, _line in self.bindings.get((kname, param), []):
            rid = sc.ids.get(arg)
            if rid is not None:
                out.append((rid, sc.roots.get(arg)))
        return out

    def how(self, kname: str) -> str:
        """`@cmd:65775` or `@cmd:65775 > template @t` -- where that kernel is launched from."""
        for via, target, line in self.sites:
            if target == kname:
                return via
        return f"unlaunched(def @{self.prog.kernels[kname].line})"

    def unique_accesses(self) -> list[dict]:
        """One entry per (kernel, op, parameter, view), against the SMALLEST buffer that
        parameter is ever bound to. A kernel launched from several commands (the Inkling
        program launches most kernels from `llm_advance`, `llm_verify` and
        `llm_dflash_propose`, each binding a different block's weights) would otherwise
        report the same defective view once per launch site: 1,424 findings where there are
        6 defective views. Sizes are min-aggregated, and every site is still named."""
        best: dict[tuple, dict] = {}
        for a in self.access:
            key = (a["kernel"], a["op"], a["root"], a["view"], a["off"])
            cur = best.get(key)
            if cur is None or (a["size"] is not None
                               and (cur["size"] is None or a["size"] < cur["size"])):
                best[key] = a
        return sorted(best.values(), key=lambda a: (a["kernel"], a["line"]))

    @staticmethod
    def offset_of(scope: Scope, off: str) -> int | None:
        if re.fullmatch(r"\d+", off):
            return int(off)
        return scope.consts.get(off, (None, None))[0]


def overlaps(a: dict, b: dict) -> bool:
    """Byte-range overlap between two accessors. An unbounded extent counts as overlapping
    -- the alternative is to miss the class of defect this check exists to catch (a
    65,536 B table read at offset 65,536)."""
    return not (a["off"] + a["ext"][1] <= b["off"] or b["off"] + b["ext"][1] <= a["off"])


MAX_FINDINGS = 60

# Which reads count as evidence for check 1.
#   "unproduced" (default) -- only a read that cannot be served from the buffer its
#       parameter is bound to (`off + extent > bytes`) is reported. Measured on the two
#       staged programs: base.loom 0, variant-l1.loom 44. This is the conservative
#       setting and it is what makes the section usable as a gate: the deployed program
#       is green and the C1 arm-B program is red, which is the whole point of the check.
#   "all" -- every read of a buffer region that no launched kernel writes is reported,
#       whether or not the read fits. Measured: base.loom 0, variant-l1.loom 68 -- the
#       44 the default reports plus 24 whose reads are servable. The default keeps the
#       narrower rule anyway: from the program text alone, "the producer's launch site was
#       deleted" (the C1 defect) and "we ship this kernel variant without launching it"
#       (49 of the deployed program's 248 kernel definitions, listed as a known property
#       by scripts/kernel-index.sh) are only distinguishable when the read is provably
#       unservable, and a check that cannot tell the two apart must not fire on the one
#       it cannot prove.
DEAD_EVIDENCE = os.environ.get("L1_DATAFLOW_DEAD_EVIDENCE", "unproduced")


def check_program(path: str, text: str) -> dict:
    """Run both checks over one program text and return its report dict."""
    prog = Program(path, text)
    g = Graph(prog)
    findings: list[dict] = []
    counts = {"DEAD_PRODUCER": 0, "BINDING_TOO_SMALL": 0}

    def add(code: str, where: str, message: str) -> None:
        counts[code] += 1
        if len(findings) < MAX_FINDINGS:
            findings.append({"code": code, "where": where, "message": message})

    stats = {
        "kernel_defs": sum(1 for s in prog.scopes if s.kind == "kernel"),
        "command_defs": sum(1 for s in prog.scopes if s.kind == "command"),
        "func_defs": sum(1 for s in prog.scopes if s.kind == "func"),
        "template_defs": sum(1 for s in prog.scopes if s.kind == "template")
        + sum(len(s.templates) for s in prog.scopes),
        "launch_sites": sum(g.counts.values()),
        "unlaunched_kernel_defs": sum(1 for s in prog.scopes
                                      if s.kind == "kernel" and g.counts.get(s.name, 0) == 0),
        "buffer_ids": len(g.id_bytes),
        "accessors_judged": len(g.access),
        "accessors_unattributed": g.unattributed,
        "views_static": 0, "views_dynamic": 0, "views_unjudged": 0,
    }
    for K in sorted(prog.kernels.values(), key=lambda k: k.name):
        for _root, views in sorted(K.views_by_root.items()):
            for v in views:
                if view_extent(v["view"], K.consts) is None \
                        or Graph.offset_of(K, v["off"]) is None:
                    stats["views_unjudged"] += 1
                elif "[" in v["view"]:
                    stats["views_dynamic"] += 1
                else:
                    stats["views_static"] += 1

    # ---- check 2: BINDING_TOO_SMALL --------------------------------------
    # Every exact access, read or write, must fit inside the buffer its parameter is bound
    # to at that launch site: `off + extent > bytes` is printed verbatim. For a dynamic
    # extent (`view<[%tokens]x24x1024xf32>`) the MINIMUM legal size is used, so a failure
    # holds at every legal token count -- and that is precisely the class
    # `apu-swastage-20261211/allocation-check.py` refuses to judge: its `view_bytes`
    # returns None whenever the element count is not a literal, which is why it passed
    # arm B with 4,756 views and 0 findings (c1-fixtures-20261212/records/
    # allocation-check-20261212.json). Here the same view is judged through the scope's own
    # `index.assume ... [range(%tokens, 1, 8192)]`.
    for a in g.unique_accesses():
        size = a["size"]
        if size is None:
            continue
        if a["off"] + a["ext"][0] > size:
            span = str(a["ext"][0]) + " B" + ("" if a["ext"][1] == a["ext"][0]
                                              else ", up to " + str(a["ext"][1]) + " B")
            add("BINDING_TOO_SMALL",
                "kernel @" + a["kernel"] + ":" + str(a["line"]) + " -> " + a["id"],
                "kernel @" + a["kernel"] + " "
                + ("reads" if a["op"] == "read" else "writes") + " " + a["root"] + "["
                + str(a["off"]) + "] : " + a["view"] + " (" + span + "); " + a["via"]
                + " binds that parameter to " + a["id"] + ", which is " + str(size)
                + " B (" + str(a["off"]) + " + " + str(a["ext"][0]) + " = "
                + str(a["off"] + a["ext"][0]) + " > " + str(size) + ")")

    # ---- check 1: DEAD_PRODUCER -----------------------------------------
    # Read-driven, so every finding is about content something actually consumes. For each
    # region a LAUNCHED kernel reads, look at who writes that same buffer region:
    #   * a launched kernel writes it            -> the content exists, nothing to say;
    #   * only unlaunched kernels write it       -> the content was consumed and nobody
    #                                               produced it: fail, naming both sides;
    #   * nothing writes it at all               -> an input buffer (weights, token data),
    #                                               which is normal and not this check's
    #                                               business.
    # Identity for the reader side is exact (the buffer its launch site binds). For the
    # unlaunched side the program states no binding at all, so the buffer is attributed by
    # parameter-name convention -- the convention the C1 pair shared (`%rel_bias` in the
    # dead producer and in the reader that kept reading it, the very observation in
    # NOTES.md). That inference is only trusted where the read itself cannot be served
    # (`off + extent > bytes`), which is what keeps the finding a fact rather than a guess.
    live_writers: dict[str, set[str]] = {}
    for a in g.access:
        if a["op"] == "write":
            live_writers.setdefault(a["id"], set()).add(a["kernel"])
    dead_writers: dict[str, set[str]] = {}
    for rid, recs in g.writes_by_id.items():
        for r in recs:
            if r["inferred"]:
                dead_writers.setdefault(rid, set()).add(r["kernel"])
    groups: dict[tuple, dict] = {}
    for a in sorted(g.access, key=lambda a: (a["id"], a["off"], a["line"])):
        if a["op"] != "read" or a["size"] is None:
            continue
        if DEAD_EVIDENCE == "unproduced" and a["off"] + a["ext"][0] <= a["size"]:
            continue                                     # the read is served: not our class
        if a["id"] in live_writers or a["id"] not in dead_writers:
            continue
        grp = groups.setdefault((a["id"], a["off"], a["ext"][0], a["view"]),
                                {"producers": set(), "readers": set()})
        grp["producers"] |= dead_writers[a["id"]]
        grp["readers"].add(a["kernel"])
    for (rid, off, ext, view), grp in sorted(groups.items()):
        producers = ", ".join("@" + k for k in sorted(grp["producers"])[:MAX_LIST])
        more_p = "" if len(grp["producers"]) <= MAX_LIST else (
            " (+" + str(len(grp["producers"]) - MAX_LIST) + " more)")
        readers = ", ".join("@" + k for k in sorted(grp["readers"])[:MAX_LIST])
        more_r = "" if len(grp["readers"]) <= MAX_LIST else (
            " (+" + str(len(grp["readers"]) - MAX_LIST) + " more)")
        add("DEAD_PRODUCER", rid,
            "buffer " + rid + "[" + str(off) + ", " + str(off + ext) + ") : " + view
            + " is read by " + readers + more_r + ", but "
            + ("its only writer" if len(grp["producers"]) == 1 else "all of its writers")
            + " -- " + producers + more_p + " -- "
            + ("has" if len(grp["producers"]) == 1 else "have")
            + " 0 launch sites in any command")

    return {"program": os.path.abspath(path), "stats": stats,
            "finding_counts": dict(counts), "findings": findings,
            "findings_total": sum(counts.values()),
            "result": "PASS" if not counts["DEAD_PRODUCER"] and not counts["BINDING_TOO_SMALL"]
            else "FAIL"}


# ---------------------------------------------------------------- selftest
# Built-in fixtures. Every control states the verdict it must produce, so a parser
# regression that turns a FAIL into a PASS -- the vacuity failure mode the 2026-12-06 gate
# audit named, and the one that let arm B through -- is itself a test failure. No files, no
# device, no SDK.

BASE = """\
kernel.def export("k_prod") @k_prod(%tokens: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%tokens) workgroup_size(%c1) : index
} launch(%t: index, %buf: buffer) {
  %zero = index.constant 0 : offset
  %ov = buffer.view %buf[%zero] : buffer -> view<64xf32>
  %f = scalar.constant 0.0 : f32
  view.store %f, %ov[%c0] : f32, view<64xf32>
  kernel.return
}

kernel.def export("k_read") @k_read(%tokens: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%tokens) workgroup_size(%c1) : index
} launch(%t: index, %buf: buffer) {
  %zero = index.constant 0 : offset
  %iv = buffer.view %buf[%zero] : buffer -> view<64xf32>
  %x = view.load %iv[%c0] : view<64xf32> -> f32
  kernel.return
}

command.def public target(@device) @cmd() launch(%weights: buffer) {
  %c1 = index.constant 1 : index
  %w = command.parameter %weights, "llm.weights" : view<256xi8>
  kernel.launch @k_prod[%c1](%c1, %w) : (index, buffer)
  kernel.launch @k_read[%c1](%c1, %w) : (index, buffer)
  command.return
}
"""
# The C1 shape: the producer's launch site is gone; its output is still read.
# The C1 defect reproduced in miniature: the producer writes the slab that lives at offset
# 64 of a 64-byte buffer (`llm.tab`), the consumer reads that same region, and only the
# consumer is launched -- the arm-B shape (a `view<[%tokens]x24x1024xf32>` slab at offset
# 65,536 of a 65,536-byte `blk.N.attn_rel_bias.weight`, read by kernels that were served
# wrong). It fails BOTH checks and the messages name both kernels.
C1 = """\
kernel.def export("k_producer") @k_producer(%t: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%t) workgroup_size(%c1) : index
} launch(%t0: index, %buf: buffer) {
  %slab = index.constant 64 : offset
  %v = buffer.view %buf[%slab] : buffer -> view<16xf32>
  %f = scalar.constant 0.0 : f32
  view.store %f, %v[%c0] : f32, view<16xf32>
  kernel.return
}

kernel.def export("k_consumer") @k_consumer(%t: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%t) workgroup_size(%c1) : index
} launch(%t0: index, %buf: buffer) {
  %slab = index.constant 64 : offset
  %v = buffer.view %buf[%slab] : buffer -> view<16xf32>
  %x = view.load %v[%c0] : view<16xf32> -> f32
  kernel.return
}

command.def public target(@device) @cmd4() launch(%weights: buffer) {
  %c1 = index.constant 1 : index
  %w = command.parameter %weights, "llm.tab" : view<64xi8>
  kernel.launch @k_consumer[%c1](%c1, %w) : (index, buffer)
  command.return
}
"""
# BASE with the producer's launch site removed. Documented scope limit, pinned down: an
# in-bounds read whose only writer is unlaunched is not reported from a single file (that
# needs the previous program as context -- see DEAD_EVIDENCE), so this control says PASS on
# purpose rather than hiding the limit.
DEAD_INBOUNDS = BASE.replace("  kernel.launch @k_prod[%c1](%c1, %w) : (index, buffer)\n",
                             "")
# An unlaunched kernel whose output nothing reads: exported, writes, stays unlaunched.
# This is the "not a lint" control -- kernel-index.sh already lists zero-launch kernels.
ORPHAN = BASE.replace('%w = command.parameter %weights, "llm.weights" : view<256xi8>',
                      '%w = command.parameter %weights, "llm.weights" : view<256xi8>\n'
                      '  %u = command.parameter %weights, "llm.unused" : view<256xi8>')\
    .replace("kernel.def export(\"k_read\")", "kernel.def export(\"k_read\") -- x")\
    .replace("%x = view.load %iv[%c0] : view<64xf32> -> f32",
             "%x = view.load %iv[%c0] : view<64xf32> -> f32\n"
             "  %ov2 = buffer.view %buf[%zero] : buffer -> view<64xf32>\n"
             "  view.store %x, %ov2[%c0] : f32, view<64xf32>")
# Check 2, static extent: 128 + 256 > 256.
OVER = BASE.replace("%ov = buffer.view %buf[%zero] : buffer -> view<64xf32>",
                    "%ov = buffer.view %buf[128] : buffer -> view<64xf32>")
# Check 2, dynamic extent: view<[%t]x8xf32> over a 32 B buffer (allocation-check.py skips
# every view whose element count is not a literal; this is that class).
DYN = """\
kernel.def export("k_dyn") @k_dyn(%tokens: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%tokens) workgroup_size(%c1) : index
} launch(%tokens_arg: index, %in: buffer) {
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 4, 64)] : index
  %zero = index.constant 0 : offset
  %iv = buffer.view %in[%zero] : buffer -> view<[%tokens]x8xf32>
  %x = view.load %iv[%c0] : view<[%tokens]x8xf32> -> f32
  kernel.return
}

command.def public target(@device) @cmd2() launch(%weights: buffer) {
  %c1 = index.constant 1 : index
  %w = command.parameter %weights, "llm.small" : view<32xi8>
  kernel.launch @k_dyn[%c1](%c1, %w) : (index, buffer)
  command.return
}
"""
# A kernel reached only through template.apply: launched (so not dead) and its binding is
# checkable through the template's argument mapping. `k_w` writes the big buffer, `k_i`
# reads a buffer that the apply binds to an 8-byte alloca.
TEMPLATE = """\
kernel.def export("k_i") @k_i(%t: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%t) workgroup_size(%c1) : index
} launch(%t0: index, %b0: buffer) {
  %zero = index.constant 0 : offset
  %iv = buffer.view %b0[%zero] : buffer -> view<64xf32>
  %x = view.load %iv[%c0] : view<64xf32> -> f32
  kernel.return
}

kernel.def export("k_w") @k_w(%t: index) {
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  kernel.launch.config workgroups(%t) workgroup_size(%c1) : index
} launch(%t0: index, %b0: buffer) {
  %zero = index.constant 0 : offset
  %ov = buffer.view %b0[%zero] : buffer -> view<64xf32>
  %f = scalar.constant 0.0 : f32
  view.store %f, %ov[%c0] : f32, view<64xf32>
  kernel.return
}

command.def public target(@device) @cmd3() launch(%weights: buffer) {
  %c1 = index.constant 1 : index
  %w = command.parameter %weights, "llm.big" : view<256xi8>
  %a_sz = index.constant 8 : offset
  %a = buffer.alloca<global> align(16) %a_sz : buffer
  kernel.launch @k_w[%c1](%c1, %w) : (index, buffer)
  template.def<@t_wrap> target(@device) @t_wrap_dev(%t1: index, %b1: buffer) {
    kernel.launch @k_i[%t1](%t1, %b1) : (index, buffer)
    template.return
  }
  template.apply<@t_wrap>(%c1, %a) : (index, buffer)
  command.return
}
"""
# Same shape with a correctly sized binding: proves template expansion also PASSES, i.e.
# the template path is not a source of false failures.
TEMPLATE_OK = TEMPLATE.replace("%a_sz = index.constant 8 : offset",
                               "%a_sz = index.constant 256 : offset")

# (label, source, expected result, expected finding codes)
CONTROLS = [
    ("base: producer launched, reader launched, binding sized", BASE, "PASS", []),
    ("C1 shape in miniature: an unlaunched producer writes the region a launched consumer "
     "reads past its buffer -- names both kernels and fails both checks", C1, "FAIL",
     ["BINDING_TOO_SMALL", "DEAD_PRODUCER"]),
    ("scope limit: an in-bounds read whose only writer is unlaunched is not reported from "
     "one file (that needs the previous program; see DEAD_EVIDENCE)", DEAD_INBOUNDS,
     "PASS", []),
    ("not a lint: unlaunched kernel whose output nothing reads", ORPHAN, "PASS", []),
    ("static extent overruns its buffer (128 + 256 > 256)", OVER, "FAIL",
     ["BINDING_TOO_SMALL"]),
    ("dynamic extent overruns its buffer (the class allocation-check.py skips)",
     DYN, "FAIL", ["BINDING_TOO_SMALL"]),
    ("template.apply binding too small (sites inside templates must be resolved)",
     TEMPLATE, "FAIL", ["BINDING_TOO_SMALL"]),
    ("template.apply binding correctly sized (no false failure)", TEMPLATE_OK, "PASS", []),
]


def selftest() -> int:
    ok = True
    for label, src, want, codes in CONTROLS:
        rep = check_program("<selftest>", src)
        got_codes = sorted(c for c, n in rep["finding_counts"].items() if n)
        good = rep["result"] == want and got_codes == sorted(codes)
        ok = ok and good
        detail = f"{rep['result']} {got_codes}"
        want_detail = f"{want} {sorted(codes)}"
        print(f"{'ok  ' if good else 'FAIL'} {label}\n       got      {detail}"
              + ("" if good else f"\n       expected {want_detail}"))
    # Registered programs must reproduce their registered verdicts.
    here = Path(__file__).resolve().parent
    reg = here / "programs.json"
    if reg.is_file():
        ok = run_registry(reg, quiet=True)[0] and ok
    else:
        print("note: no programs.json beside the script -- nothing registered")
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1
# ---------------------------------------------------------------- registry

def resolve_program(entry_path: str, here: Path) -> Path | None:
    """Registered program paths: absolute, or resolved against every ancestor directory.
    Ancestors rather than a hard-coded ``../..`` because the same registry has to resolve in
    the main checkout, in a git worktree of it, and in a shallow export (the pattern
    lean-kernel:scripts/allocation-abi-check.py uses for the same problem)."""
    p = Path(entry_path)
    if p.is_absolute():
        return p if p.is_file() else None
    for d in [here, *here.parents]:
        c = d / p
        if c.is_file():
            return c
    return None


def run_registry(reg_path: Path, quiet: bool = False) -> tuple[bool, list[dict]]:
    """Run every registered program and compare its result with the registered verdict.

    The same doctrine as lean-kernel:scripts/arena-pairs.json: a registered verdict that
    moved is a named failure. The C1 arm-B program is REGISTERED AS BROKEN, so the gate is
    green while it still fails the way it was recorded to fail, and goes red the moment
    anyone changes it -- in either direction, including a fix nobody re-registered.
    """
    reg = json.loads(reg_path.read_text())
    ok = True
    reports: list[dict] = []
    for entry in reg["programs"]:
        path = resolve_program(entry["path"], reg_path.parent)
        if path is None:
            print(f"FAIL [registry] {entry['role']}: registered path {entry['path']} "
                  f"does not exist")
            ok = False
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            print(f"FAIL [registry] {entry['role']}: sha256 {digest[:16]}... is not the "
                  f"registered {entry['sha256'][:16]}... (the file moved; re-register it)")
            ok = False
        rep = {"role": entry["role"], **check_program(str(path),
                                                       path.read_text(errors="replace"))}
        reports.append(rep)
        want = entry["expect"]["result"]
        if rep["result"] != want:
            print(f"FAIL [registry] {entry['role']}: result {rep['result']}, registered "
                  f"{want}")
            ok = False
        for code, want_n in entry["expect"].get("codes", {}).items():
            got_n = rep["finding_counts"].get(code, 0)
            if got_n != want_n:
                print(f"FAIL [registry] {entry['role']}: {code}={got_n}, registered "
                      f"{want_n}")
                ok = False
        if not quiet:
            print(f"{'ok  ' if rep['result'] == want else 'FAIL'} {entry['role']}: "
                  f"{rep['result']} {rep['finding_counts']} (registered {want})")
    return ok, reports


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="l1-dataflow-check.py",
        description="Static launch-graph checks (DEAD_PRODUCER, BINDING_TOO_SMALL) for "
                    "loom program texts. See the module docstring.")
    ap.add_argument("programs", nargs="*", help="program file(s) to check")
    ap.add_argument("--all", action="store_true",
                    help="check every program in the registry and compare each result with "
                         "its registered verdict (default registry: programs.json here)")
    ap.add_argument("--registry", default=None, help="override the registry path")
    ap.add_argument("--selftest", action="store_true", help="run the built-in controls")
    ap.add_argument("--out", default=None, help="write the JSON report here")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()


    reports: list[dict] = []
    if args.all:
        reg = Path(args.registry) if args.registry else \
            Path(__file__).resolve().parent / "programs.json"
        if not reg.is_file():
            print(f"l1-dataflow-check: no registry at {reg}; pass PROGRAM paths or "
                  f"--registry", file=sys.stderr)
            return 2
        ok, reports = run_registry(reg)
    else:
        if not args.programs:
            ap.error("give one or more PROGRAM paths, or --all, or --selftest")
        ok = True
        for p in args.programs:
            path = Path(p)
            if not path.is_file():
                print(f"l1-dataflow-check: cannot read {p}", file=sys.stderr)
                return 2
            rep = check_program(p, path.read_text(errors="replace"))
            reports.append(rep)
            ok = ok and rep["result"] == "PASS"

    for rep in reports:
        print(f"\n=== {rep['program']}")
        print(f"    stats {json.dumps(rep['stats'])}")
        print(f"    {rep['result']} {rep['finding_counts']} "
              f"(total {rep['findings_total']}, shown {len(rep['findings'])})")
        for f in rep["findings"]:
            print(f"    {f['code']} {f['where']}: {f['message']}")
    if args.out:
        Path(args.out).write_text(json.dumps(
            {"schema": "l1-dataflow/1",
             "checks": ["DEAD_PRODUCER", "BINDING_TOO_SMALL"],
             "programs": reports}, indent=1) + "\n")
        print(f"\nreport: {args.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
