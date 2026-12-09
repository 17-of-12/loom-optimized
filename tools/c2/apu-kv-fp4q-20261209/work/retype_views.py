#!/usr/bin/env python3
"""apu-kv-fp4f-20261209 -- retype the fp8 KV views to #encoding.f4e2m1 storage.

Copied forward from `../apu-kv-fp4r-views-20261209/work/retype_views.py` (that lane is the
record of the refuted hypothesis and is left untouched). The one behavioural change here is
`enc_symbols()` and its rule for defs whose views are inline `f8E4M3` -- see that docstring;
the measurement that forced it is `../REPORT.md` and `../records/compile-counts.json`.

Ordered stages over the fp4b pair-interleaved program
(`apu-kv-fp4b-patch-20261208/work/llm.f4e2m1-pair-kv.loom`, sha256
26b5ff49f44029bfe9210170ddc5140ffbc247f5ae92dab936684a87988e799c):

  k     step 1  K-side views    -> #encoding.f4e2m1<scale_format = e8m0,
                                   scale_group_elements = 128, scale_operands = 1,
                                   scale_topology = per_token>
  kv    step 2  V-side views    -> #encoding.f4e2m1<scale_format = e8m0,
                                   scale_group_elements = 32, scale_operands = 1,
                                   scale_topology = channel>
  conv  step 3  value path      -> the fp8 vector type on every retyped load/store is
                                   replaced by the i8 carrier type and bridged with
                                   `vector.bitcast` (the e2m1 -> e4m3fn exact widening
                                   proved by Lark.NumericFormats for all 16 codes).

Nothing index-arithmetic is touched: the edits are (a) the view type at a `buffer.view`
site, (b) the same annotation on every line that names that view, (c) the value type on
the `vector.load` / `vector.store` lines that consume it, and (d) the `encoding.layout`
/ `encoding.define` symbols a coded view requires.

A site whose plane cannot be derived is fatal (UNCLASSIFIED_SITE) -- never a guess.
The plane comes from the published site table when it states it, otherwise from the
lineage of the offset operand (addresser call -> the actual `%plane` argument;
cast/add/select -> unfold the operands; a select over a K arm and a V arm -> `both`,
which is listed and deferred rather than retyped, because one view cannot carry both
the per-token-128 K encoding and the channel-32 V encoding).

exit: 0 ok, 1 classification or validation failure, 2 usage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

PAIR_SHA256 = "26b5ff49f44029bfe9210170ddc5140ffbc247f5ae92dab936684a87988e799c"
HERE = os.path.dirname(os.path.abspath(__file__))
C2 = os.path.normpath(os.path.join(HERE, "..", ".."))
BASE_TABLE = os.path.join(C2, "apu-kv-fp4b-patch-20261208", "records",
                          "kv-sites-apu-c8ab834b.json")
PAIR_TABLE = os.path.join(C2, "apu-kv-fp4b-patch-20261208", "records",
                          "fp4-pair-patch-c8ab834b.json")
PAIR_PROGRAM = os.path.join(C2, "apu-kv-fp4b-patch-20261208", "work",
                            "llm.f4e2m1-pair-kv.loom")

DEF_KINDS = ("kernel.def", "func.def", "command.def", "template.def", "low.func.def",
             "target.def", "device.def", "region.def", "cluster.def", "kernel.table",
             "target.decl", "amdgpu.target")
DEF_RE = re.compile(r"^(%s)\b(.*)$" % "|".join(re.escape(k) for k in DEF_KINDS))
EXPORT_RE = re.compile(r'export\("([^"]+)"\)')
AT_RE = re.compile(r"@([A-Za-z0-9_.]+)")
ASSIGN_RE = re.compile(r"^\s*(%[A-Za-z0-9_]+)\s*=")
SYMRX = r"%[A-Za-z0-9_]+"
FP8_VIEW_RE = re.compile(r"view\s*<\s*([0-9]+(?:x[0-9]+)*)\s*x\s*f8E4M3\s*>")
# a view that already carries a named encoding: `view<8x32x4xi8, %sym>` / `view<...,
# @sym>`. A stage run over a program it just produced must recognise its own output,
# otherwise the second run dies with VIEW_SYNTAX on the line it wrote in the first.
CODED_VIEW_RE = re.compile(r"view\s*<\s*([0-9]+(?:x[0-9]+)*)\s*x\s*(i8|f8E4M3)\s*,"
                           r"\s*(%?[@]?[A-Za-z0-9_.]+)\s*>")
VECTOR_FP8_RE = re.compile(r"vector\s*<\s*([0-9]+)\s*x\s*f8E4M3\s*>")
BUFFER_VIEW_RE = re.compile(r"^\s*(?P<sym>%s)\s*=\s*buffer\.view\s+(?P<buf>%s)\[(?P<off>[^\]]*)\]"
                      % (SYMRX, SYMRX))
CALL_VIEW_RE = re.compile(r"^\s*(?P<sym>%s)\s*=\s*view\s*<[^>]*>\(\s*(?P<off>%s)\s*\)"
                      % (SYMRX, SYMRX))
STORE_RE = re.compile(r"^\s*vector\.store\s+(%s)" % SYMRX)
INVOKE_RE = re.compile(r"(?:low\.invoke|func\.call|command\.invoke|template\.invoke|func\.invoke)\s+@([A-Za-z0-9_.]+)\(([^)]*)\)")
SELECT_RE = re.compile(r"\b(?:scf\.select|arith\.select)\b")
BINARY_OPS = ("index.add", "index.sub", "index.mul", "index.scale", "index.madd",
              "index.cast", "arith.addi", "arith.muli", "arith.extui", "arith.trunci")
CONST_RE = re.compile(r"^%c([0-9]+)(_o|_i32|_index|_offset|_u32|_f32)?$")
CONST_PLANE_RE = CONST_RE
ADDR_FAMILIES = ("g_kv_offset", "g_kv_offset8", "g_kv_offset8i")
FAMILY_ARGS = {"g_kv_offset": 6, "g_kv_offset8": 6, "g_kv_offset8i": 6}
PLANE_ARG = 4   # (%origins, %row, %position, %blocks, %plane, %pool)
GAP_ADD_RE = re.compile(r"^(%[A-Za-z0-9_]+)\s*=\s*index\.add\s+(%[A-Za-z0-9_]+)\s*,")
SELECT_ROW_RE = re.compile(r"^(%[A-Za-z0-9_]+)\s*=\s*(?:scf|arith)\.select\s")

ENCODING = {
    "k": ("f4k", "scale_group_elements = 128, scale_operands = 1, scale_topology = per_token"),
    "v": ("f4v", "scale_group_elements = 32, scale_operands = 1, scale_topology = channel"),
}


def read_lines(path):
    """Program text as a list of lines (the pinned files are utf-8, newline-terminated)."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read().split("\n")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def die(code, msg):
    sys.stderr.write("%s\n" % msg)
    sys.exit(code)


class Def(object):
    __slots__ = ("kind", "name", "start", "end", "body_open", "lines")

    def __init__(self, kind, name, start, end):
        self.kind, self.name, self.start, self.end = kind, name, start, end
        self.body_open, self.lines = None, {}

    @property
    def key(self):
        """Def *names* repeat (target variants `@f_rdna4`, `template.def<@sel> @f_rdna3`,
        the `g16_...` wrapper family), so every site is grouped by name AND header line.
        Grouping by name alone merges a kernel with its target twin and makes one def's
        encoding answer for both, which then fails in apply_edits with REPLACE_MISS."""
        return "%s@%d" % (self.name, self.start)


def parse_defs(lines):
    """Def spans are delimited by successive def headers (the shipped convention)."""
    heads = []
    for i, line in enumerate(lines, 1):
        m = DEF_RE.match(line)
        if not m:
            continue
        nm = EXPORT_RE.search(m.group(2)) or AT_RE.search(m.group(2))
        heads.append((m.group(1), nm.group(1) if nm else "<anon>", i))
    defs = []
    for idx, (kind, name, start) in enumerate(heads):
        end = heads[idx + 1][2] - 1 if idx + 1 < len(heads) else len(lines)
        d = Def(kind, name, start, end)
        if kind == "kernel.def":
            for j in range(start, end + 1):
                if re.match(r"^\}?\s*launch\(", lines[j - 1]):
                    # The body starts on the line AFTER `} launch(...)`: that line closes
                    # the launch-config region the header opened and opens the body. Using
                    # the launch line itself put insertions *inside the config region*, so
                    # a value defined there is invisible to the body and loom-compile says
                    # `error [ENCODING/004]: result type references encoding value ...
                    # which is not defined at this point` (found 2026-12-09).
                    d.body_open = j + 1
                    break
            if d.body_open is None:
                die(1, "NO_BODY %s line %d: no `launch(` line in the def span" % (name, start))
        else:
            # A header may wrap: the region opens on the first line that carries `{`, and
            # the body is the line after it. Inserting at the header line itself would put
            # definitions outside the def (before its `func.def` line).
            j = start
            while j <= end and "{" not in lines[j - 1]:
                j += 1
            d.body_open = j + 1 if j <= end else start + 1
        defs.append(d)
    return defs


def index_assignments(defs, lines):
    for d in defs:
        d.lines = {}
        for j in range(d.body_open, d.end + 1):
            m = ASSIGN_RE.match(lines[j - 1])
            if m:
                d.lines.setdefault(m.group(1), []).append(j)


def owner_of(defs, line):
    lo = None
    for d in defs:
        if d.start <= line:
            lo = d
        else:
            break
    return lo


def split_args(blob):
    out, depth, cur = [], 0, ""
    for ch in blob:
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [a for a in out if a]


class Classifier(object):
    """Plane of an offset symbol; the rule that fired is returned with the plane.

      table        the published site table states the plane for this (def, symbol)
      const        %c0 / %c0_o / %c1_i32 -- the plane literal itself
      signature    `low.invoke @<addresser>(...)`: the plane is the actual argument in
                   the signature's `%plane` position (0 -> K, 1 -> V)
      select       scf.select/arith.select over a K arm and a V arm -> `both`
      unfold       index.add/sub/mul/scale/madd/cast, arith.*: union the operand planes
      materialize  `X = view<...>(off)` / `X = buffer.view %b[off]`: recurse on `off`
      name         last resort, the symbol's own k/v prefix
      none         -> (None, reason): the caller refuses the file instead of guessing
    """

    def __init__(self, defs, lines, seed, allow_names=True):
        self.defs, self.lines, self.seed, self.cache = defs, lines, seed, {}
        # `--infer` / `--no-strict` decide whether a name may stand in for a stated plane;
        # `--strict` without `--infer` keeps rule 2 off, so a symbol the tables and the
        # lineage say nothing about is reported instead of guessed.
        self.allow_names = allow_names

    def _def_of(self, sym, before):
        d = owner_of(self.defs, before)
        if d is None:
            return None
        for ln in reversed(d.lines.get(sym, [])):
            if ln < before:
                return ln, self.lines[ln - 1]
        return None

    def plane(self, sym, before, depth=0):
        key = (sym, before)
        if key in self.cache:
            return self.cache[key]
        r = self._plane(sym, before, depth)
        self.cache[key] = r
        return r

    def _plane(self, sym, before, depth):
        d = owner_of(self.defs, before)
        if d is None:
            return None, "no def owns line %d" % before
        for name in (d.name, d.name.split(".")[-1]):
            if (name, sym) in self.seed:
                return self.seed[(name, sym)], "table(%s)" % name
        if depth > 12:
            return None, "lineage depth exceeded at %s (line %d)" % (sym, before)
        hit = self._def_of(sym, before)
        s = hit[1].strip() if hit else ""
        ln = hit[0] if hit else before

        # 1. the symbol is an addresser call: the plane is its %plane argument's value
        inv = INVOKE_RE.search(s) if s else None
        if (inv and inv.group(1) in ADDR_FAMILIES
                and len(split_args(inv.group(2))) == FAMILY_ARGS[inv.group(1)]):
            return self._plane_arg(split_args(inv.group(2))[PLANE_ARG], ln, depth + 1)

        # 2. the symbol's own name: this program names every K-side value %k*, V-side %v*
        nm = sym.lstrip("%")
        if self.allow_names:
            if nm[:1].lower() == "k" and not nm.lower().startswith("kv"):
                return "k", "name(%s)@%d" % (sym, ln)
            if nm[:1].lower() == "v":
                return "v", "name(%s)@%d" % (sym, ln)

        if hit is None:
            return None, "no definition of %s in %s" % (sym, d.name)

        # 3. select / arithmetic / assume: union of the operand planes (`both` absorbs)
        fold = self._unfold(s, sym, ln, depth)
        if fold:
            return fold

        # 4. a materialised view: follow the offset it was materialised from
        mv = CALL_VIEW_RE.match(s) or BUFFER_VIEW_RE.match(s)
        if mv and mv.group("off"):
            return self.plane(mv.group("off"), ln, depth + 1)
        return None, "unresolved(%s)@%d: %s" % (sym, ln, s[:120])

    def _plane_arg(self, arg, ln, depth):
        """The plane carried by an addresser `%plane` argument (even -> K, odd -> V).

        Parity is only meaningful here: a %c constant elsewhere in the program is a byte
        or slot offset, and reading its parity as a plane is how a K offset ends up
        labelled V. Offsets are handled by rule 2 (name) or rule 3 (unfold), not here.
        """
        m = CONST_RE.match(arg)
        if m:
            return ("k" if int(m.group(1)) % 2 == 0 else "v"), "plane_const(%s)@%d" % (arg, ln)
        p, via = self.plane(arg, ln, depth)
        if p:
            return p, "plane_arg(%s:%s)@%d" % (arg, via, ln)
        return None, "unresolved plane argument %s@%d" % (arg, ln)

    def _unfold(self, s, sym, ln, depth):
        """select / arithmetic / assume: union the planes of the operand symbols."""
        ops = [a for a in re.findall(SYMRX, s) if a != sym]
        if not ops:
            return None
        kind = None
        if SELECT_RE.search(s):
            kind = "select"
            m = re.search(r"=\s*(?:scf|arith)\.select\s+(%s)" % SYMRX, s)
            if m:
                ops = [a for a in ops if a != m.group(1)] or ops[1:]
        elif any(op in s for op in BINARY_OPS):
            kind = "arith"
        elif "index.assume" in s or "scalar.assume" in s:
            kind = "assume"
        if kind is None:
            return None
        planes, via = set(), []
        for arm in ops[:4]:
            p, w = self.plane(arm, ln, depth + 1)
            if p:
                planes.add(p)
                via.append("%s:%s" % (arm, w))
        if not planes:
            return None
        if "both" in planes or planes == {"k", "v"}:
            return "both", "%s(%s)@%d" % (kind, ",".join(via), ln)
        return planes.pop(), "%s(%s)@%d" % (kind, ",".join(via), ln)


def load_seeds(pair_table, base_table):
    """(def, symbol) -> plane, straight from the two published tables.

    apu-kv-fp4b-patch-20261208/records/fp4-pair-patch-c8ab834b.json
        77 rows. The `gap_add` rows are the authoritative K/V pairing of this program:
        each one is `%V = index.add %K, %kv_gap : offset`, so `%K` is a K-side offset
        and `%V` its V-side mate. `pair_scale` rows name the K plane offsets, and the
        single `select_use` row (far's `%ld_d1 = scf.select %is_k, ...`) marks a symbol
        that serves both planes.
    apu-kv-fp4-20261207/records/kv-sites-apu-c8ab834b.json
        `sites[].views_on_kv_offsets[]` maps every published view symbol to its offset
        symbol and the addresser region that produced it; the plane is then whatever the
        pair table says about that offset.
    """
    seed, notes = {}, {}
    if pair_table and os.path.exists(pair_table):
        doc = json.load(open(pair_table, encoding="utf-8"))
        for r in doc.get("sites", []):
            dname, cls = r.get("def", ""), r.get("cls", "")
            text, after = r.get("text", ""), r.get("after", "")
            if cls == "gap_add":
                m = GAP_ADD_RE.match(after) or GAP_ADD_RE.match(text)
                if m:
                    seed[(dname, m.group(1))] = "v"
                    seed[(dname, m.group(2))] = "k"
                    notes["gap_add"] = notes.get("gap_add", 0) + 1
            elif cls == "pair_scale":
                m = ASSIGN_RE.match(text)
                if m:
                    seed[(dname, m.group(1))] = "k"
                    notes["pair_scale"] = notes.get("pair_scale", 0) + 1
            elif cls == "select_use":
                m = SELECT_ROW_RE.match(text)
                if m:
                    seed[(dname, m.group(1))] = "both"
                    notes["select_use"] = notes.get("select_use", 0) + 1
            elif cls in ("low_invoke", "invoke"):
                m = INVOKE_RE.search(text)
                if m and m.group(1) in ADDR_FAMILIES:
                    args = split_args(m.group(2))
                    if len(args) == FAMILY_ARGS[m.group(1)]:
                        mp = CONST_RE.match(args[PLANE_ARG])
                        if mp:
                            seed[(dname, args[0])] = ("k" if int(mp.group(1)) % 2 == 0
                                                      else "v")
                            notes["invoke"] = notes.get("invoke", 0) + 1
    if base_table and os.path.exists(base_table):
        doc = json.load(open(base_table, encoding="utf-8"))
        entries = doc.get("sites", []) if isinstance(doc, dict) else doc
        for entry in entries:
            dname = entry.get("def") or entry.get("name") if isinstance(entry, dict) else None
            if not dname:
                continue
            for v in entry.get("views_on_kv_offsets", []):
                vsym, osym = "%" + v.get("view", ""), v.get("offset", "")
                for cand in (dname, dname.split(".")[-1]):
                    if (cand, osym) in seed and (cand, vsym) not in seed:
                        seed[(cand, vsym)] = seed[(cand, osym)]
                        notes["base_view_join"] = notes.get("base_view_join", 0) + 1
    return seed, notes


def enc_symbols(def_name, plane, body):
    """The encoding symbols a coded view of `plane` needs, for one def -- or none.

    They are SSA names and must carry the `%`: the base program spells every encoding that
    way (`%out_layout = encoding.layout.strided [%c1, %cqd] : encoding<layout>`, used as
    `view<128x64xf16, %out_layout>`). Without the `%` the file parses no more than an
    unadorned identifier would anywhere else, and the first `loom-compile` says so:
    `error [PARSE/003]: unexpected token \'g_..._f4v_layout\', expected op name`
    (found by work/compile_counts.py on 2026-12-09; the pair-patch table stores the
    bare identifier, which is why generating from it lost the sigil).

    The rule this lane adds: **a def whose views are already inline `f8E4M3` gets no
    encoding at all** -- `[]`, not a private triple. A def spells a view either inline
    (`view<8x32x4xf8E4M3>`, the type carries the element format and names no encoding) or
    coded (`view<8x32x4 x f8E4M3, %sym>` / `view<8x32x4 x i8, %sym>`, the type names one).
    If every fp8 view in the body is the inline spelling and the body declares no encoding,
    the program itself is telling us it addresses that array without one, so the def keeps
    that answer and the retype writes the inline carrier (`view<8x32x4xi8>`, unspaced like
    every other inline view in this program) instead of
    inventing `%<def>_f4k_{layout,schema,storage}`.

    Why the private triple is wrong there, measured rather than argued (fp4r's
    `swap_def.py`, records `swaps-g_ink_kv_prep_store_lv.json` / `swaps-pairkv-donor.json`,
    table reproduced in ../REPORT.md): splicing the synthesised `g_ink_kv_prep_store_lv`
    definition into the base program -- identical to the base's own definition apart from the
    six triple lines and the two carrier rewrites -- gives four
    `error [ENCODING/004]: SSA encoding value not visible at point of use`, and reverting
    that one def to the base version makes the same retyped program compile (rc 0). The
    message names a value from a *different* kernel (`%m0r0c1_2`, `%i0r0c0`, `%unused_3`
    depending on the splice), so it is not a name we could reuse or rename our way out of:
    the defect is declaring an encoding in a def that addresses its array inline. A def that
    does carry coded views keeps the private triple (the `else` branch), which is what the
    `kv` stage now sees for every def the `k` stage already converted.
    """
    if inline_views_only(body):
        return []
    tag = ENCODING[plane][0]
    return ["%%%s_%s_layout" % (def_name, tag), "%%%s_%s_schema" % (def_name, tag),
            "%%%s_%s_storage" % (def_name, tag)]


def inline_views_only(body):
    """True when `body` addresses its arrays inline: fp8 views present, no coded view.

    The pair program spells every KV view inline (`view<8x32x4xf8E4M3>`), so this is the
    normal answer for its defs; a body with a coded view (`view<... x i8, %sym>`) has an
    encoding to name and is not covered by the rule. An fp8-less body (a def whose views
    were all retyped by an earlier stage) is not covered either -- nothing to reuse.
    """
    return bool(FP8_VIEW_RE.search(body)) and not CODED_VIEW_RE.search(body)


def def_body_lines(defs, lines):
    """{def_key: body text} -- the text `enc_symbols` rules on, keyed like the sites.

    Keyed by `Def.key` (name + header line), because def names repeat across target
    variants; the `retype` loop looks a site's def up by that key.
    """
    return {d.key: "\n".join(lines[d.body_open - 1:d.end]) for d in defs}


def retype(args, allow_names=True):
    """Stages k / kv: retype the views of one plane, record the value-path edits.

    Steps 1-3 of the tool's contract: read and verify the program, parse its definitions,
    build the plane table, classify every fp8 view site, and produce the edit set for the
    requested plane. Step 3 (the value path) is *recorded* here and *applied* by
    `--stage conv`, so the value work is reviewable before it lands in the program.
    """
    lines = read_lines(args.program)
    if args.base_sha and sha256(args.program) != args.base_sha:
        die(1, "SHA_MISMATCH %s != %s" % (args.program, args.base_sha))
    defs = parse_defs(lines)
    index_assignments(defs, lines)
    bodies = def_body_lines(defs, lines)
    seed, seed_notes = load_seeds(args.pair_table, args.table)
    cls = Classifier(defs, lines, seed)
    want = "k" if args.stage == "k" else "v"

    # A *site* is a line that defines a view: `X = buffer.view %b[off] : buffer -> view<T>`
    # or the materialise form `X = view<T>(off)`. Lines that merely annotate an existing
    # view (`vector.load %X[...] : view<T> -> ...`) are collected under their view below.
    sites, seen = [], set()
    for i, line in enumerate(lines, 1):
        d = owner_of(defs, i)
        if d is None:
            continue
        mv = BUFFER_VIEW_RE.match(line) or CALL_VIEW_RE.match(line)
        if not mv:
            continue
        sym, off = mv.group("sym"), mv.group("off")
        for m in FP8_VIEW_RE.finditer(line):
            if (d.key, m.group(1), sym) in seen:
                continue
            seen.add((d.key, m.group(1), sym))
            plane, via = cls.plane(off, i)
            sites.append({"line": i, "def": d.name, "def_key": d.key, "def_kind": d.kind,
                          "symbol": sym, "shape": m.group(1), "plane": plane, "via": via,
                          "text": line.rstrip("\n")})
    if not sites:
        die(1, "NO_SITES: no fp8 view types in %s" % args.program)

    targets = [s for s in sites if s["plane"] == want]
    unclassified = [s for s in sites if s["plane"] is None]
    deferred = [s for s in sites if s["plane"] == "both"]
    if args.strict and unclassified:
        die(1, "UNCLASSIFIED_SITE\n" + "\n".join(
            "  %d %s %s %s" % (s["line"], s["def"], s["symbol"], s["via"])
            for s in unclassified[:50]))
    if not targets:
        die(1, "NO_TARGETS: no %s-plane view sites in %s" % (want, args.program))

    by_def = {}
    for s in targets:
        by_def.setdefault(s["def_key"], []).append(s)
    inserts, replacements, values = {}, {}, []
    seen_values = set()
    for dkey in sorted(by_def):
        d = [x for x in defs if x.key == dkey][0]
        syms = enc_symbols(d.name, want, bodies[dkey])
        layout, schema, storage = (syms if syms else ("", "", ""))
        if syms:
            inserts[d.body_open] = [
                "  %s = encoding.layout.dense : encoding<layout>" % layout,
                "  %s = encoding.define #encoding.f4e2m1<scale_format = e8m0, %s>"
                " : encoding<schema>" % (schema, ENCODING[want][1]),
                "  %s = encoding.define #encoding.storage {layout = %s : encoding<layout>,"
                " schema = %s : encoding<schema>} : encoding<storage>"
                % (storage, layout, schema),
            ]
        for s in sorted(by_def[dkey], key=lambda x: x["line"]):
            s["layout"], s["schema"], s["storage"] = layout, schema, storage
            old_view = re.search(r"view\s*<\s*%s\s*x\s*f8E4M3\s*>" % re.escape(s["shape"]),
                                 s["text"]).group(0)
            # inline carrier when the def has no encoding to name, coded carrier otherwise.
            # The inline spelling is unspaced (`view<8x32x4xi8>`) exactly as the program
            # spells its inline views (`view<8x32x4xf8E4M3>`, `view<[%tokens]x8x32x4xf32>`);
            # the spaced form only appears where a comma-separated encoding follows. The
            # L1 harness reads the same text: gen_inputs.view_bytes splits the type on `x`
            # and takes the last part as the element type, so `view<8x32x4 x i8>` dies there
            # with "view element type ' i8' has no known width" while `view<8x32x4xi8>`
            # resolves to ELEM_BYTES['i8'] = 1 (found 2026-12-09 running chain3.py on the
            # first fp4f output).
            new_view = ("view<%s x i8, %s>" % (s["shape"], storage) if storage
                        else "view<%sxi8>" % s["shape"])
            s["new_view"] = new_view
            vlines = [j for j in range(d.body_open, d.end + 1)
                      if s["symbol"] and s["symbol"] in lines[j - 1]
                      and old_view in lines[j - 1]]
            if not vlines:
                die(1, "NO_VALUE_LINES %s line %d: the view symbol never reappears with its "
                       "own type inside the def, so its value path cannot be recorded"
                       % (dkey, s["line"]))
            s["lines_touched"] = len(vlines)
            s["value_lines"] = vlines
            for j in vlines:
                ln = lines[j - 1]
                if (old_view, new_view) not in replacements.setdefault(j, []):
                    replacements[j].append((old_view, new_view))
                op = ("view" if ("buffer.view" in ln or CALL_VIEW_RE.match(ln)) else
                      "load" if "vector.load" in ln else
                      "store" if "vector.store" in ln else "annotate")
                am = ASSIGN_RE.match(ln)
                value = am.group(1) if am else (
                    STORE_RE.match(ln).group(1) if STORE_RE.match(ln) else "")
                consumers = []
                if op == "load" and value:
                    # The symbol always appears with its `%`, and `\b` before a `%` never
                    # matches (a space is not a word char) -- which is how every consumer
                    # silently escaped repointing on 2026-12-09 and left
                    # `%x = vector.extf %v : vector<16xf8E4M3> ...` reading the i8 carrier.
                    pat = re.compile(re.escape(value) + r"(?![\w%])")
                    for k in range(j + 1, d.end + 1):
                        if pat.search(lines[k - 1]):
                            consumers.append(k)
                for vm in VECTOR_FP8_RE.finditer(ln):
                    # one record per (def, line, type, op, value): a def can reach the same
                    # load line through several of its views, and duplicates here made two
                    # cast names for one value, which stage conv then chained into
                    # `%kh8_p0_pt_f8e4m3_2_f8e4m3` (loom-compile: undefined SSA value).
                    if (dkey, j, vm.group(0), op, value) in seen_values:
                        continue
                    seen_values.add((dkey, j, vm.group(0), op, value))
                    values.append({"def": d.name, "def_key": dkey, "plane": want,
                                   "view": s["symbol"], "view_line": s["line"], "line": j,
                                   "op": op, "value": value, "vector_type": vm.group(0),
                                   "carrier_type": "vector<%s x i8>" % vm.group(1),
                                   "consumers": consumers, "line_text": ln.strip(),
                                   "cast": "",
                                   # step 3: a load's bridge goes after the load (it consumes
                                   # the load result); a store's goes before it (the store
                                   # consumes the bridge). `--stage conv` honours this.
                                   "placement": "before" if op == "store" else "after"})
    if not values:
        die(1, "NO_VALUE_TYPES: no vector types recorded for the retyped views")
    # Step 3 needs one deterministic cast name per (def, fp8 value); assigned once here so
    # stage conv never has to invent (or disagree about) one.
    used = set()
    for v in sorted(values, key=lambda x: (x["def_key"], x["line"], x["vector_type"])):
        base = ("%s_f8e4m3" % v["value"]) if v["value"] else "%f8e4m3"
        # every op that names a value needs a unique name, not just loads: a def stores to
        # several records from one fp8 value (`vector.store %t, ...` repeated across the
        # unrolled body), so the old `and v["op"] == "load"` guard left every store with
        # the same name and stage conv emitted duplicate definitions.
        nm, n = base, 2
        while (v["def_key"], nm) in used:
            nm, n = "%s_%d" % (base, n), n + 1
        used.add((v["def_key"], nm))
        v["cast"] = nm
    return lines, defs, sites, targets, deferred, unclassified, replacements, inserts, values


def apply_edits(lines, replacements, ins_before, ins_after, out_path):
    """Apply the recorded edits and return {input_line: output_line}.

    A record addresses the file it was produced from, while its own output carries extra
    lines (the encoding definitions, the bitcast bridges). Every later consumer -- the next
    stage, `assemble_check.py`, a human reading the markdown -- resolves lines against the
    OUTPUT, so each record is written in output coordinates and this function is the only
    place that knows the mapping. Insertions are split into before/after so a store's
    bridge can precede the store that consumes it.
    """
    out, mapping = [], {}
    for i, line in enumerate(lines, 1):
        for add in ins_before.get(i, []):
            out.append(add)
        new = line
        reps = sorted(set(replacements.get(i, [])), key=lambda p: -len(p[0]))
        if reps:
            # One simultaneous pass, longest pattern first. Sequential str.replace lets a
            # later pattern rewrite what an earlier one just wrote: `%X -> %X_f8e4m3` plus
            # a second `%X -> %X_f8e4m3_2` produced `%X_f8e4m3_f8e4m3`, which loom-compile
            # reports as `error [PARSE/001]: undefined SSA value`. set() cannot separate
            # those (the tuples differ only in the replacement), so the mapping is built
            # from the canonicalised set and each pattern resolves to exactly one rewrite.
            by_old = {}
            for old, rep in reps:
                if old not in line:
                    die(1, "REPLACE_MISS line %d: %r (not found in %r)" % (i, old,
                                                                            line.strip()))
                if old in by_old and by_old[old] != rep:
                    die(1, "REPLACE_CONFLICT line %d: %r -> both %r and %r" % (i, old,
                                                                                by_old[old], rep))
                by_old[old] = rep
            new = re.compile("|".join(re.escape(o) for o in
                                      sorted(by_old, key=len, reverse=True))).sub(
                lambda m: by_old[m.group(0)], new)
        out.append(new)
        mapping[i] = len(out)
        for add in ins_after.get(i, []):
            out.append(add)
    data = "\n".join(out)
    if not data.endswith("\n"):
        data += "\n"
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(data)
    return mapping


def consumer_lines(lines, d, from_line, value_symbol):
    """Lines of `d` after `from_line` that read `value_symbol`, limited to the region the
    value is defined in.

    Recomputed against the file in hand instead of trusting the k/kv record's `consumers`
    list: those numbers were written in the pair program's coordinates and only the
    records' own `line` field is re-based by each stage, so a nested list is one rewrite
    behind. A stale number used to be skipped silently, which left
    `%kh_p0 = vector.extf %kh8_p0 : vector<16xf8E4M3> to vector<16xf16>` reading the i8
    carrier while the fp8 type still named the pre-bitcast value -- loom-compile:
    `[TYPE/001] 'input' type vector<16xi8> does not match 'type annotation' type
    vector<16xf8E4M3>` (found 2026-12-09 by work/compile_counts.py).

    Two guards keep the scan inside the value's own scope:
      * the scan stops at the first less-indented line, i.e. the end of the region the
        value lives in -- otherwise a *sibling* region's identically named value
        (`%kh8` is defined once per `scf.if` arm in `g_ink_attn_direct`) is captured;
      * a line that *defines* the symbol is never a consumer of it. Repointing a
        definition is what produced `error [PARSE/001]: undefined SSA value '%kh8'`
        (`%kh8 = vector.load ...` became `%kh8_f8e4m3 = vector.load ...`, deleting the
        name other lines still read).
    """
    out = []
    if not value_symbol or d is None:
        return out
    pat = re.compile(re.escape(value_symbol) + r"(?![\w%])")
    asg = re.compile(r"^\s*" + re.escape(value_symbol) + r"\s*=")
    base = lines[from_line - 1]
    indent = len(base) - len(base.lstrip())
    for cl in range(from_line + 1, d.end + 1):
        line = lines[cl - 1]
        if not line.strip():
            continue
        if len(line) - len(line.lstrip()) < indent:
            break                                   # the region the value lives in ended
        if "vector.bitcast" in line:
            continue                                # a bridge we inserted ourselves
        if asg.match(line):
            continue                                # a definition, not a use
        if pat.search(line):
            out.append(cl)
    return out


def stage_conv(args):
    """Stage conv: replays the value-path conversions recorded by the k / kv stages.

    `--json` is the k or kv record, `--json-out` writes the conv record. Every fp8 value the
    earlier stage recorded (op, placement, fp8 type, carrier type, cast symbol, consumers)
    is turned into the i8 carrier plus a `vector.bitcast` -- the SDK's own migration answer
    (pack_semantics_migration_0_2_0_to_0_3_0.md s8.4: "Replace vector types explicitly...
    `vector<N x f8E4M3>` -> `vector<N x i8>` + `vector.bitcast") and the route
    `Lark.NumericFormats` proves exact for all 16 e2m1 codes. The program's own
    `@g_nvfp4_deq16_low` is a *decode* (v_perm), not a cast: correct, but inlining it would
    delete the single line the proof covers, so it stays behind `--inline-decode`, which
    currently refuses (the choice and its reasoning are written up in REPORT.md).
    """
    lines = read_lines(args.program)
    doc = json.load(open(args.json_in, encoding="utf-8"))
    values = doc["values"]
    if doc.get("out_sha256") and sha256(args.program) != doc["out_sha256"]:
        die(1, "SHA_MISMATCH: %s != record %s" % (args.program, doc["out_sha256"]))
    if getattr(args, "inline_decode", False):
        die(2, "INLINE_DECODE_NOT_IMPLEMENTED: @g_nvfp4_deq16_low decodes (v_perm) rather "
               "than bitcasts; the carrier+bitcast route is the one with a proof -- see "
               "REPORT.md, and pass without --inline-decode")
    replacements, ins_before, ins_after, convs = {}, {}, {}, []
    defs_here = parse_defs(lines)
    for v in values:
        ln = v["line"]
        if v["op"] not in ("load", "store"):
            continue
        d_here = owner_of(defs_here, ln)
        if d_here is None or d_here.name != v["def"]:
            die(1, "CONV_DEF_MISMATCH line %d: the record says %s, this file's def is %s "
                   "(%s) -- a record addressed to another file" % (
                       ln, v["def"], d_here.name if d_here else "<no def>", args.program))
        text = lines[ln - 1]
        old_v, new_v = v["vector_type"], v["carrier_type"]
        if old_v.replace(" ", "") not in text.replace(" ", ""):
            die(1, "CONV_MISS line %d: %s absent from %r" % (ln, old_v, text.strip()))
        cast = v.get("cast") or (("%s_f8e4m3" % v["value"]) if v["value"] else "%f8e4m3")
        indent = re.match(r"\s*", text).group(0)
        bridge = "%s%s = vector.bitcast %s : %s to %s"
        placement = v.get("placement") or ("before" if v["op"] == "store" else "after")
        if v["op"] == "load":
            # the load now yields the carrier, so the bridge that restores the fp8 type goes
            # *after* it, and every consumer of the fp8 value is repointed at the cast.
            replacements.setdefault(ln, []).append((old_v, new_v))
            ins_after.setdefault(ln, []).append(bridge % (indent, cast, v["value"],
                                                          new_v, old_v))
            cs = consumer_lines(lines, d_here, ln, v["value"])
            for cl in cs:
                replacements.setdefault(cl, []).append((v["value"], cast))
        else:
            # store side: the fp8 value is produced upstream (a vector.fptrunc), so the
            # bridge to the carrier must precede the store, which then stores the i8.
            if placement == "before":
                ins_before.setdefault(ln, []).insert(
                    0, bridge % (indent, cast, v["value"], old_v, new_v))
            else:
                ins_after.setdefault(ln, []).append(
                    bridge % (indent, cast, v["value"], old_v, new_v))
            replacements.setdefault(ln, []).append((old_v, new_v))
            if v["value"] and ("%s," % v["value"]) in text:
                replacements.setdefault(ln, []).append(("%s," % v["value"], "%s," % cast))
        convs.append({"def": v.get("def"), "def_key": v.get("def_key", v.get("def")),
                      "plane": v["plane"], "view": v.get("view", ""), "line": ln,
                      "op": v["op"], "value": v["value"], "cast": cast,
                      "placement": placement, "vector_type": old_v,
                      "carrier_type": new_v,
                      "consumers": cs if v["op"] == "load" else [],
                      "consumers_recorded": v.get("consumers", []),
                      "line_text": v.get("line_text", text.strip())})
    if not convs:
        die(1, "NO_CONVERSIONS: the record %s carries no load/store fp8 values" % args.json_in)
    mapping = apply_edits(lines, replacements, ins_before, ins_after, args.out)
    for c in convs:
        c["line"] = mapping.get(c["line"], c["line"])
    out = {"schema": "fp4r-conversions-v1",
           "stage": "conv",
           "program": os.path.basename(args.program),
           "program_sha256": sha256(args.program),
           "out": os.path.basename(args.out),
           "out_sha256": sha256(args.out),
           "route": "vector.bitcast (e2m1 -> e4m3fn exact widening, Lark.NumericFormats)",
           "counts": {"conversion_sites": len(convs),
                      "loads": sum(1 for c in convs if c["op"] == "load"),
                      "stores": sum(1 for c in convs if c["op"] == "store"),
                      "fp8_value_types": len({c["vector_type"] for c in convs}),
                      "carrier_types": len({c["carrier_type"] for c in convs})},
           "conversions": convs}
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
        fh.write("\n")
    with open(args.markdown, "w", encoding="utf-8") as fh:
        fh.write("# conv -- value-path conversions\n\n")
        fh.write("input  `%s` sha256 `%s`\noutput `%s` sha256 `%s`\n\n"
                 % (args.program, out["program_sha256"], args.out, out["out_sha256"]))
        fh.write("route: %s\n\n" % out["route"])
        fh.write("Lines are line numbers in the output file `%s`.\n\n" % args.out)
        fh.write("| metric | value |\n|---|---|\n")
        for k in sorted(out["counts"]):
            fh.write("| %s | %d |\n" % (k, out["counts"][k]))
        fh.write("\n## conversions\n\n")
        fh.write("| def | plane | line | op | placement | fp8 type | carrier | cast |\n")
        fh.write("|---|---|---|---|---|---|---|---|\n")
        for c in convs:
            fh.write("| %s | %s | %d | %s | %s | `%s` | `%s` | `%s` |\n"
                     % (c["def"], c["plane"], c["line"], c["op"], c["placement"],
                        c["vector_type"], c["carrier_type"], c["cast"]))
    print("conv -> %s (sha256 %s, %d conversions)"
          % (args.out, out["out_sha256"], len(convs)))


def md_report(path, doc):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# %s\n\n" % os.path.basename(path))
        fh.write("stage `%s`\n\n" % doc["stage"])
        fh.write("input  `%s` sha256 `%s`\noutput `%s` sha256 `%s`\n\n"
                 % (doc["program"], doc["program_sha256"], doc["out"], doc["out_sha256"]))
        fh.write("| metric | value |\n|---|---|\n")
        for k in sorted(doc["counts"]):
            fh.write("| %s | %d |\n" % (k, doc["counts"][k]))
        fh.write("\n## retyped view sites\n\n")
        fh.write("| def | line | symbol | shape | plane | classified via | lines | new view type |\n")
        fh.write("|---|---|---|---|---|---|---|---|\n")
        for s in doc["retyped"]:
            fh.write("| %s | %d | %s | `%s` | %s | %s | %d | `%s` |\n"
                     % (s["def"], s["line"], s["symbol"], s["shape"], s["plane"], s["via"],
                        s.get("lines_touched", 1),
                        s.get("new_view", "view<%s x i8, %s>" % (s["shape"], s["storage"]))))
        if doc["deferred_both"]:
            fh.write("\n## deferred -- one view serves both planes\n\n")
            fh.write("| def | line | symbol | shape | classified via | text |\n|---|---|---|---|---|---|\n")
            for s in doc["deferred_both"]:
                fh.write("| %s | %d | %s | `%s` | %s | `%s` |\n"
                         % (s["def"], s["line"], s["symbol"], s["shape"], s["via"],
                            s["text"].strip()))
        if doc["unclassified"]:
            fh.write("\n## unclassified\n\n")
            for s in doc["unclassified"]:
                fh.write("- %d %s %s: %s\n" % (s["line"], s["def"], s["symbol"], s["via"]))


def main():
    ap = argparse.ArgumentParser(prog="retype_views.py")
    ap.add_argument("stage", choices=["k", "kv", "conv"])
    ap.add_argument("--program", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", default=None, help="k/kv record (read by conv)")
    ap.add_argument("--json-out", default=None, help="conv record (written by conv)")
    ap.add_argument("--markdown", required=True)
    ap.add_argument("--table", default=BASE_TABLE,
                    help="published 20261207 kv-sites table (view -> offset)")
    ap.add_argument("--pair-table", default=PAIR_TABLE,
                    help="published 20261208 pair-patch table (offset -> plane)")
    ap.add_argument("--base-sha", default=PAIR_SHA256)
    ap.add_argument("--prev-json", default=None,
                    help="previous stage's record (kv reads the k record to carry its "
                         "value conversions forward)")
    ap.add_argument("--strict", dest="strict", action="store_true", default=True,
                    help="die on any unclassifiable site (default)")
    ap.add_argument("--no-strict", dest="strict", action="store_false")
    ap.add_argument("--infer", action="store_true",
                    help="allow the name/format rules to decide a plane the tables do not "
                         "state (needed for fixture programs; the pair program needs none)")
    ap.add_argument("--inline-decode", action="store_true",
                    help="conv: use @g_nvfp4_deq16_low instead of vector.bitcast "
                         "(refuses: see stage_conv)")
    args = ap.parse_args()

    if args.stage == "conv":
        if not args.json or not args.json_out:
            die(2, "conv needs --json (the k/kv record) and --json-out")
        stage_conv(argparse.Namespace(program=args.program, json_in=args.json,
                                      json_out=args.json_out, out=args.out,
                                      markdown=args.markdown,
                                      inline_decode=args.inline_decode))
        return

    # stages k and kv are the same computation over one plane; kv runs on k's output and
    # carries k's value records forward so conv sees both planes.
    (lines, defs, sites, targets, deferred, unclassified, replacements, inserts,
     values) = retype(args, allow_names=args.infer)
    mapping = apply_edits(lines, replacements, {}, inserts, args.out)

    inherited = []
    if args.prev_json:
        prev = json.load(open(args.prev_json, encoding="utf-8"))
        if prev.get("stage") not in ("k", "kv"):
            die(2, "--prev-json must be a k or kv record")
        for v in prev.get("values", []):
            if v.get("plane") != "k":
                continue
            v = dict(v)
            v["line"] = mapping.get(v["line"], v["line"])   # recorded in our output space
            inherited.append(v)
    remap = lambda rows: [dict(r, line=mapping.get(r["line"], r["line"])) for r in rows]
    doc = {
        "schema": "fp4r-view-sites-v1",
        "stage": args.stage,
        "program": os.path.basename(args.program),
        "program_sha256": sha256(args.program),
        "out": os.path.basename(args.out),
        "out_sha256": sha256(args.out),
        "base_sha256_expected": args.base_sha,
        "line_space": "line numbers in this record are line numbers in %s" % args.out,
        "counts": {
            "fp8_view_sites": len(sites),
            "k_view_sites": sum(1 for s in sites if s["plane"] == "k"),
            "v_view_sites": sum(1 for s in sites if s["plane"] == "v"),
            "both_view_sites": len(deferred),
            "unclassified_sites": len(unclassified),
            "retyped_this_stage": len(targets),
            "lines_changed": len(replacements),
            "encoding_symbols_added": len(inserts) * 3,
            "defs_addressing_inline": len({s["def_key"] for s in targets
                                          if not s.get("storage")}),
            "defs_touched": len({s["def_key"] for s in targets}),
            "value_conversions_recorded": len(values),
            "value_types_distinct": len({v["vector_type"] for v in values}),
            "defs_in_program": len(defs),
            "def_names_in_program": len({d.name for d in defs}),
            "def_headers_in_program": len(defs),
        },
        "inherited_value_conversions": len(inherited),
        "sites": remap(sites),
        "retyped": remap(sorted(targets, key=lambda s: (s["def_key"], s["line"]))),
        "deferred_both": remap(sorted(deferred, key=lambda s: (s["def_key"], s["line"]))),
        "unclassified": remap(sorted(unclassified, key=lambda s: (s["def_key"], s["line"]))),
        "values": sorted(
            [dict(v, line=mapping.get(v["line"], v["line"])) for v in values] + inherited,
            key=lambda v: (v["def_key"], v["line"], v["vector_type"])),
    }
    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")
    md_report(args.markdown, doc)
    print("%s -> %s (sha256 %s)" % (args.stage, args.out, doc["out_sha256"]))
    print(json.dumps(doc["counts"], indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
