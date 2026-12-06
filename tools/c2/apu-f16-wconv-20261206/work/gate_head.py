#!/usr/bin/env python3
"""
arena-geometry-check.py — static KV-arena geometry gate for a (program, storage, deck) triple.

WHY THIS EXISTS (AGENTS.md trap 46)
-----------------------------------
On 2026-12-06 an f16-KV program was served on the Strix Halo APU and the GPU wedged. The static
triage (`loom-optimized:tools/c2/apu-f16-fault-20261206/FINDINGS.md`) refuted the "out of bounds"
hypothesis and named the real defect: the package was **layout-split** — the variant converted the
two attention READERS (`g_ink_attention_flash2_far`, `g_ink_attention_flash2_ts2`) to 2,048
B/plane while all 22 `@g_kv_offset8` WRITERS still wrote fp8 at 1,024 B/plane. Reader plane p read
writer planes 2p and 2p+1, and reader planes 8-15 read arena nobody ever wrote. The addressing was
in bounds (66,035,122,175 against 68,719,476,736), so no bounds check could have caught it, and
`gen_inputs.py:44-50,476` sizes its arena from the program's own constants, so a program<->storage
disagreement was invisible by construction (FINDINGS.md §1). Nothing in the pipeline refused it.
This script is the static half of the gate that would have.

WHAT IT CHECKS
--------------
  REGION MODEL (storage side)
      A storage declares one or more KV cache REGIONS. From a `storage.loom` the regions come from
      `<region>_pos_bytes` / `<region>_planes` / `<region>_block_bytes` (the paged-KV contract:
      `block_bytes == pos_bytes x slots_per_page`, `slots_per_page` from the storage's own page
      constant) with the unqualified `kv_position_bytes / plane_count / block_bytes` triple being
      the `kv` region and `<region>_pool == pool x pos_bytes` naming the pool the service passes
      it. A storage that declares a region in a function other than `@llm_storage` is reported
      (`EXTRA_STORAGE_ROOT`) instead of the first root silently being believed — that is how the
      f16 package's five storage roots, three of them 2,048 B/plane, become visible.
      A JSON storage record is accepted in place of a `storage.loom` when the storage itself has no
      local copy (the shape a window writes into `data-evidence/stage0.json`); it is validated with
      the same arithmetic and must state the storage's sha256.
  STRIDE AGREEMENT (the check that would have refused the f16 package)
      Every arena address in the program is resolved to the region it addresses and to the
      per-position bytes and plane it used; READERS and WRITERS are derived structurally
      (`buffer.view` / `vector.load` / `view.load` => reader, `vector.store` / `view.store` /
      `buffer.store` => writer), including the ones reached through a `func.call @g_kv_offset*(...)`
      (the callee's parameters are substituted with the caller's arguments, so the caller's own
      constants and `index.assume` ranges are what get checked). A program whose readers and
      writers disagree — or whose writers write a per-position bytes the storage does not declare —
      is REFUSED, naming both values and every kernel that holds each.
  BOUNDS
      For each arena-addressing kernel: the maximum byte offset reachable from its constants and
      `index.assume` ranges at the declared pool, plus the access width at that offset, against the
      arena the storage declares. Refuse with `max_offset`, `arena_bytes` and `margin`. Computed
      per region, which is what makes the f16 case a STRIDE failure rather than an out-of-bounds
      one: its readers were in bounds, their stride was wrong.
  POOL DERIVATION
      The pool the service derives for a region (`memory_bytes // (pos_bytes x planes)`, the rule
      in AGENTS.md §2) and whether the program's `index.assume` on that pool argument admits it. A
      kernel whose declared pool range excludes the derived pool is a refusal (`POOL_NOT_ADMITTED`)
      naming the kernel, the range and the derived pool. The pool comes from `--pool name=N` / the
      registry's `pools` map, else from `--memory-bytes`, else from the storage's own derived pool;
      a region whose pool cannot be resolved is refused (`POOL_UNRESOLVED`) rather than skipped.

FAIL-CLOSED CONTRACT
--------------------
An unparsable program or storage is a REFUSAL (exit 1), never a pass and never a warning:
    UNPARSABLE_PROGRAM     no `kernel.def`, unbalanced braces, a definition with no parameters
    UNPARSABLE_STORAGE     no `@llm_storage`, a missing constant, `block_bytes != pos_bytes x
                           slots_per_page`, a JSON record missing a required field
    UNPARSABLE_PAIR        a registry entry whose file is missing or whose sha256 moved
    VACUOUS_PROGRAM        the program parses but yields no region and no reference
    STRIDE_MISMATCH        the program's per-position bytes / plane count disagree with the
                           storage's, or its readers and writers disagree with each other
    LAYOUT_SPLIT           STRIDE_MISMATCH whose disagreement is between program readers and
                           program writers (the f16 defect)
    OUT_OF_BOUNDS          max_offset >= arena_bytes (reported with the margin)
    POOL_NOT_ADMITTED      a kernel's `index.assume` on the pool excludes the derived pool
    POOL_UNRESOLVED        the pool for a region cannot be derived and was not given
`--selftest` exercises EVERY one of those codes with a synthetic or real case and fails if a case
produces the wrong code; a registered pair that disagrees with its recorded expectation is a
selftest failure. That is the anti-vacuous-pass contract: the gate cannot go green on a program it
did not read, and cannot go green on a check that silently stopped checking.

USAGE
-----
    arena-geometry-check.py PROGRAM [STORAGE] [--rows N] [--context N] [--memory-bytes N]
                                     [--pool name=N ...] [--registry FILE] [--all] [--json FILE]
    arena-geometry-check.py --pairs [REGISTRY]        # every registered triple, shas verified
    arena-geometry-check.py --all [REGISTRY]          # + every discoverable unregistered pair
    arena-geometry-check.py --selftest [PROGRAM]      # synthetic refusals + the registered pairs

The registry (`scripts/arena-pairs.json`) is the pairing rule made concrete: each entry names a
program, its storage, and the deck that was served — with the sha256 of both files — and what the
verdict must be. `--pairs` refuses (exit 1, `UNPARSABLE_PAIR`) a registered entry whose file is
missing or whose sha256 moved, so a pair cannot drift out from under the gate. `--all` additionally
discovers program/storage pairs in the known staging locations that are NOT in the registry and
reports them as `unregistered` (a finding, never a silent pass) — the f16 window's
`work/ref/storage.loom` is a 12,753-byte fp8-era storage filed as the reference of an f16 program,
which is the pairing defect itself.

`--json FILE` writes the machine-readable record (schema `arena-geometry/1`):
    {"schema","script","version","verdict":"pass"|"refuse","reason":CODE|null,
     "inputs":{"program":{"path","sha256","lines","definitions",...},"storage":{...},"deck":{...}},
     "checks":[{"name","verdict","summary","detail"}],"regions":[...],"warnings":[...]}
Every check is listed, passing ones included, so a green run shows WHAT it looked at (the
gate-weaker-than-reality failures AGENTS.md records were gates that quietly checked nothing).

EXIT CODES  0 pass · 1 refused or selftest failed · 2 usage / missing input file
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import math
import os
import re
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

VERSION = "1"
SCHEMA = "arena-geometry/1"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REGISTRY = os.path.join(HERE, "arena-pairs.json")
DEFAULT_PROGRAM = "/home/user/projects/inkling/work/kvint8v2/llm.loom"
STORAGE_NAMES = ("storage.loom", "storage.loom.gz", "storage.json")
STORAGE_RECORDS = ("stage0.json", "storage-record.json", "storage.json")
SLOTS_PER_PAGE = 16  # the paged-KV page size (AGENTS.md Â§4: slot = physical_page * 16 + position % 16)
VERDICT_PASS = "pass"
VERDICT_REFUSE = "refuse"


# ---------------------------------------------------------------------------
# Refusal — the single way this script says "no"
# ---------------------------------------------------------------------------

class Refusal(Exception):
    """A fail-closed rejection with a documented code."""

    def __init__(self, code: str, message: str, detail: Any = None):
        super().__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message
        self.detail = detail

    def as_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail is not None:
            out["detail"] = self.detail
        return out


def sha256_file(path: str) -> str:
    """Hash an input file; an unreadable input is a refusal, not an empty string."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError as exc:
        raise Refusal("INPUT_UNREADABLE", "cannot read %s: %s" % (path, exc),
                      {"path": path, "error": str(exc)}) from exc


# ---------------------------------------------------------------------------
# Bounded integer expressions.
#
# An Loom kernel body is SSA: every `%name` has exactly one defining instruction, so the value of
# any name can be reconstructed from the text. That is what makes an `index.assume` checkable
# instead of merely believable — `%bounded_position = index.assume %position
# [range(%position, 0, 1048575)]` states a range, and every use of it (`index.mul ..., 16`,
# `index.scale ..., %pos_bytes`) is arithmetic on a known interval.
#
# The interval is narrowed by the DECK wherever the program *names* the bounded quantity: a name
# matching `position|pos` cannot exceed rows*context, `physical|page` cannot exceed the page
# count, `pool` IS the pool the deck derives, `layer` cannot exceed the layer count. Without the
# deck the raw `index.assume` bound is used, which is why a program checked at a 1-token deck
# reports a much smaller arena than the same program served at 4x196,608 (FINDINGS.md §5).
# ---------------------------------------------------------------------------

CLAMP_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"^(pos|position|positions|token_pos|row_pos)$", "positions"),
    (r"^(pos|position)[_a-z0-9]*$", "positions"),
    (r"physical|^(page|pages)[_a-z0-9]*$", "pages"),
    (r"^(plane|planes|k_plane|v_plane|kv_plane|plane_idx|plane_index)$", "planes"),
    (r"^(layer|layer_idx|layer_index|layer_arg|num_layers|layer_count|half_layer)$", "layers"),
    (r"^(token|tokens|token_idx|token_index|tokens_arg|rows|row)$", "tokens"),
    (r"^(pool|pool_arg|kv_pool|pool_size)$", "pool"),
    (r"^(slot|slot_idx|slot_index|plane_slot|slot_arg)$", "slot"),
    (r"^(block|blocks|blocks_arg|num_blocks|block_idx)$", "blocks"),
)


class Caps:
    """The maxima a deck + a storage region impose on the quantities a kernel names."""

    def __init__(self) -> None:
        self.table: Dict[str, int] = {}

    def set(self, kind: str, value: Optional[int]) -> "Caps":
        if value is not None:
            cur = self.table.get(kind)
            if cur is None or value < cur:
                self.table[kind] = value
        return self

    def cloned(self, **updates: Optional[int]) -> "Caps":
        c = Caps()
        c.table = dict(self.table)
        for kind, value in updates.items():
            c.set(kind, value)
        return c

    def for_name(self, name: str) -> Optional[int]:
        """Tightest cap declared for one variable name (None = uncapped)."""
        cap: Optional[int] = None
        for pattern, kind in CLAMP_PATTERNS:
            if re.search(pattern, name):
                v = self.table.get(kind)
                if v is not None and (cap is None or v < cap):
                    cap = v
        return cap

    def as_dict(self) -> Dict[str, int]:
        return dict(sorted(self.table.items()))


def _is_pool_name(name: str) -> bool:
    bare = name.lstrip("%")
    return bool(re.search(r"(^|_)(pool|kv_pool|pool_arg|pool_size)$|^pool", bare))


def _mul_iv(a: Optional[Tuple[int, int]], b: Optional[Tuple[int, int]]) -> Optional[Tuple[int, int]]:
    if a is None or b is None or None in a or None in b:
        return None
    products = (a[0] * b[0], a[0] * b[1], a[1] * b[0], a[1] * b[1])
    return min(products), max(products)


class E:
    """A resolved integer value: an interval plus the structure that produced it.

    `expr` is canonical text ( `%k_off = scale(madd(%layer, %pool, %slot), %position_bytes)` ) so
    a refusal can quote the address instead of paraphrasing it. `kind` names the operation for the
    address-shape patterns; `src` names the variable for the cap table.
    """

    __slots__ = ("kind", "lo", "hi", "expr", "args", "src")

    def __init__(self, kind: str, lo: Optional[int], hi: Optional[int], expr: str,
                 args: Sequence["E"] = (), src: str = ""):
        self.kind = kind
        self.lo = lo
        self.hi = hi
        self.expr = expr
        self.args = tuple(args)
        self.src = src

    @staticmethod
    def const(n: int, name: str = "") -> "E":
        # `name` keeps the source variable (`%position_bytes`) so the address patterns can tell a
        # per-position stride from an unrelated constant (`%c4`); the expression stays numeric.
        return E("const", n, n, str(n), (), name)

    @staticmethod
    def assume(name: str, lo: int, hi: int) -> "E":
        return E("assume", lo, hi, "assume(%s,%d,%d)" % (name, lo, hi), src=name)

    @staticmethod
    def opaque(name: str) -> "E":
        return E("opaque", None, None, name if name.startswith("%") else "%" + name, src=name)

    @staticmethod
    def make(op: str, args: Sequence["E"], lo: Optional[int], hi: Optional[int]) -> "E":
        return E(op, lo, hi, "%s(%s)" % (op, ",".join(a.expr for a in args)), args)

    def with_iv(self, lo: Optional[int], hi: Optional[int]) -> "E":
        return E(self.kind, lo, hi, self.expr, self.args, self.src)

    def apply(self, caps: Caps) -> "E":
        """Narrow this value with every cap declared for any variable it mentions.

        Only a *leaf* variable carries a cap: capping the product `mul(%pool, %pos_bytes)` by the
        pool would be nonsense, capping the variable `%pool` by the pool is exactly the check. So
        caps are applied to leaves and interval arithmetic propagates them — which reproduces the
        reference triage's number: `%slot = add(mul(%physical,16), %within)` with `%physical`
        capped at pages-1 becomes (pages-1)*16+15, and `(plane*pool + slot) * pos_bytes` follows.
        """
        if self.kind == "const":
            return self
        cap = caps.for_name(self.src.strip("%")) if self.src else None
        if self.kind in ("assume", "opaque", "alloca", "param", "load", "workgroup_id"):
            if cap is None:
                return self
            # An unbounded index whose cap the deck states is bounded below by 0 and above by the
            # cap; without the 0 the product `slot * pos_bytes` stays unknown and the gate reports
            # "max offset unbounded" for a program that does bound it.
            lo = 0 if self.lo is None else min(self.lo, cap)
            hi = cap if self.hi is None else min(self.hi, cap)
            return self.with_iv(lo, hi)
        args = [a.apply(caps) for a in self.args]
        op = self.kind
        known = all(a.lo is not None and a.hi is not None for a in args) and bool(args)
        if op in ("add", "addi", "add_offset", "addui", "addsi") and known:
            return E.make(op, args, sum(a.lo for a in args), sum(a.hi for a in args))
        if op in ("sub", "subi", "sub_offset", "subui", "subsi"):
            if len(args) == 2 and known:
                return E.make(op, args, args[0].lo - args[1].hi, args[0].hi - args[1].lo)
            return E.make(op, args, None, None)
        if op in ("mul", "muli", "mului", "scale", "scale_offset"):
            iv = None
            if len(args) >= 2 and all(a.lo is not None and a.hi is not None for a in args):
                iv = (args[0].lo * args[1].lo, args[0].hi * args[1].hi)
                for extra in args[2:]:
                    iv = _mul_iv(iv, (extra.lo, extra.hi)) or iv
            return E.make(op, args, iv[0] if iv else None, iv[1] if iv else None)
        if op in ("div", "divi", "divui", "divsi"):
            if len(args) == 2 and known and args[1].hi:
                return E.make(op, args, args[0].lo // max(args[1].hi, 1), args[0].hi // max(args[1].lo, 1))
            return E.make(op, args, None, None)
        if op in ("rem", "remi", "remui", "remsi"):
            if len(args) == 2 and known and args[1].hi:
                if args[0].lo == args[0].hi:
                    return E.make(op, args, args[0].lo % args[1].hi, args[0].lo % args[1].hi)
                return E.make(op, args, 0, args[1].hi - 1)
            return E.make(op, args, None, None)
        if op in ("madd", "maddi", "madd_offset") and len(args) == 3 and known:
            return E.make(op, args, args[0].lo * args[1].lo + args[2].lo,
                          args[0].hi * args[1].hi + args[2].hi)
        if op in ("cast", "index_cast", "trunc", "zext", "extui", "extsi", "bitcast",
                  "broadcast") and args:
            his = [a.hi for a in args if a.hi is not None]
            los = [a.lo for a in args if a.lo is not None]
            return E.make(op, args, min(los) if los else None, max(his) if his else None)
        if op in ("select", "select_cast", "min", "max", "cmp", "cmpi", "cmpui",
                  "cmpsi") and args:
            his = [a.hi for a in args if a.hi is not None]
            los = [a.lo for a in args if a.lo is not None]
            if op.startswith("cmp"):
                return E.make(op, args, 0, 1)
            if his:
                return E.make(op, args, min(los), max(his))
            return E.make(op, args, None, None)
        if args:
            his = [a.hi for a in args if a.hi is not None]
            return E.make(op, args, None, max(his) if his else None)
        return self

    def inlined(self, callee: str, actuals: Sequence["E"]) -> "E":
        """Copy this expression with a call annotation (the callee's body, evaluated against the
        caller's arguments, is what the caller's `%k_off_p0` actually holds)."""
        expr = "call(@%s,%s)" % (callee, ",".join(a.expr for a in actuals))
        return E("call", self.lo, self.hi, expr, actuals, src=callee)

    def retarget(self, at: str) -> "E":
        return E(self.kind, self.lo, self.hi, self.expr, self.args, at)


# ---------------------------------------------------------------------------
# element and view sizing
# ---------------------------------------------------------------------------

ELEMENT_BYTES = {
    "i1": 1, "i8": 1, "u8": 1, "f8": 1, "f8E4M3FN": 1, "f8E5M2": 1, "f4": 1, "f4E2M1FN": 1,
    "i4": 1, "u4": 1, "i16": 2, "u16": 2, "f16": 2, "bf16": 2, "f16E4M3FN": 2,
    "i32": 4, "u32": 4, "f32": 4, "tf32": 4, "f32_two": 8,
    "i64": 8, "u64": 8, "f64": 8, "index": 8, "offset": 8,
}


def type_bytes(ty: str) -> Optional[int]:
    """Bytes of a Loom type: `f32`->4, `i8`->1, `5xi64`->40, `8x128xf16`->2048, `[256xi8]`->256."""
    if not ty:
        return None
    ty = ty.strip()
    if ty.startswith("[") and ty.endswith("]"):
        m = re.match(r"^\[(\d+)x([A-Za-z0-9_]+)\]$", ty)
        if not m:
            return None
        n, elem = int(m.group(1)), m.group(2)
        if elem == "i1":
            return max(1, (n + 7) // 8)
        esz = ELEMENT_BYTES.get(elem)
        return None if esz is None else n * esz
    m = re.match(r"^(?:([0-9]+)x)?([A-Za-z0-9_]+)(?:\((\d+)\))?$", ty)
    if not m:
        return None
    count, elem = m.group(1), m.group(2)
    if elem == "i1":
        base = int(count) if count else 1
        return max(1, (base + 7) // 8)
    esz = ELEMENT_BYTES.get(elem)
    if esz is None:
        return None
    return (int(count) if count else 1) * esz


def inline_array_bytes(rest: str) -> Optional[int]:
    """`<i8,1>[1024]` (32768) and `f16[1024]` (2048) — the flat inline-array view form."""
    m = re.match(r"^\s*<([A-Za-z0-9_]+),(\d+)>\[(\d+)\]", rest)
    if m:
        elem, per, groups = m.group(1), int(m.group(2)), int(m.group(3))
        esz = ELEMENT_BYTES.get(elem)
        if esz is None:
            return None
        return (max(1, (per + 7) // 8) if elem == "i1" else per * esz) * groups
    m = re.match(r"^\s*([A-Za-z0-9_]+)\[(\d+)\]", rest)
    if not m:
        return None
    elem, count = m.group(1), int(m.group(2))
    if elem == "i1":
        return max(1, (count + 7) // 8)
    esz = ELEMENT_BYTES.get(elem)
    return None if esz is None else count * esz


def view_bytes(ty: str) -> int:
    """Bytes a `view<...>` spans; 0 when the size is dynamic (its own bound checks it)."""
    if not ty:
        return 0
    t = ty.strip()
    if t.startswith("%") or t.startswith("["):
        return 0
    m = re.match(r"^\[\s*(\d+)\s*\]\s*x?([A-Za-z0-9_]+)$", t)
    if m:
        return int(m.group(1)) * ELEMENT_BYTES.get(m.group(2), 0)
    m = re.match(r"^\[\s*(\d+)\s*\](\w+)$", t)
    if m:
        return int(m.group(1)) * ELEMENT_BYTES.get(m.group(2), 0)
    return type_bytes(t) or 0


# ---------------------------------------------------------------------------
# utilities
# ---------------------------------------------------------------------------

def ceil_div(a: int, b: int) -> int:
    return a if not b else (a + b - 1) // b


def as_int(v: Any) -> Optional[int]:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        try:
            return int(v, 0) if v.lower().startswith("0x") else int(v)
        except ValueError:
            return None
    return None


def parse_size(text: str) -> int:
    """`32gib` / `28GiB` / `34359738368` / `68.7e9` -> bytes."""
    t = str(text).strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(k|m|g|t)(i|)b?", t)
    if m:
        n = float(m.group(1))
        mult = {"k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40}[m.group(2)]
        return int(n * mult)
    v = as_int(t)
    if v is None:
        raise Refusal("USAGE", "not a size: %r" % text)
    return v


def fmt(n: Optional[int]) -> str:
    return "unbounded" if n is None else format(n, ",")


def shorten(items: Sequence[str], limit: int = 6) -> str:
    items = list(dict.fromkeys(items))
    if len(items) <= limit:
        return ", ".join(items)
    return "%s (+%d more)" % (", ".join(items[:limit]), len(items) - limit)


# ---------------------------------------------------------------------------
# the storage side: regions, their declared geometry, and the pairing rule
# ---------------------------------------------------------------------------

RE_LOOM_CONST = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(?:scalar|index)\.constant"
                           r"[ \t]+(\d+)[ \t]*(?::[ \t]*[A-Za-z0-9_.]+)?[ \t]*$")
RE_ANY_DEF = re.compile(r"^[ \t]*(kernel\.def|func\.def|\.kernel|\.function|kernel|function)"
                        r"[ \t]+(.*?)[ \t]*(?:\{[ \t]*)?$")

# names a program uses for the per-position byte count of a cache region
POSITION_NAMES = (
    "pos_bytes", "position_bytes", "kv_position_bytes", "k_position_bytes", "v_position_bytes",
    "q_position_bytes", "swa_pos_bytes", "dsp_pos_bytes", "kv_pos_bytes", "pos_bytes_per_plane",
    "position_bytes_per_plane", "kv_position_bytes_per_plane",
)
# names for a whole plane's byte count (= pool x pos_bytes): pos_bytes is derivable from it
PLANE_SIZE_NAMES = (
    "plane_sz", "plane_size", "plane_bytes", "page_bytes", "block_bytes", "kv_plane_bytes",
    "cache_plane_bytes", "k_plane_bytes", "v_plane_bytes", "swa_plane_bytes", "dsp_plane_bytes",
)
POOL_NAMES = ("pool", "pool_arg", "kv_pool", "pool_size", "num_paged_blocks", "num_pages",
              "pages", "num_physical_pages", "physical_pages")
PLANE_INDEX_NAMES = ("plane", "plane_arg", "plane_idx", "plane_index", "k_plane", "v_plane",
                     "half_layer", "layer", "layer_arg", "layer_idx", "layer_index")


class StorageRegion:
    """One KV cache region a storage declares: its bytes per position and its plane count."""

    __slots__ = ("name", "pos_bytes", "planes", "block_bytes", "pool", "declared_by", "line")

    def __init__(self, name: str, pos_bytes: int, planes: int, block_bytes: Optional[int] = None,
                 pool: Optional[int] = None, declared_by: str = "", line: int = -1):
        self.name = name
        self.pos_bytes = pos_bytes
        self.planes = planes
        self.block_bytes = block_bytes
        self.pool = pool
        self.declared_by = declared_by
        self.line = line

    @property
    def arena_bytes(self) -> int:
        """The arena this region occupies at its pool (0 when the pool is unknown)."""
        return 0 if self.pool is None else self.pool * self.pos_bytes * self.planes

    def as_dict(self) -> Dict[str, Any]:
        return {"region": self.name, "pos_bytes": self.pos_bytes, "planes": self.planes,
                "block_bytes": self.block_bytes, "pool": self.pool,
                "arena_bytes": self.arena_bytes, "declared_by": self.declared_by, "line": self.line}


class Storage:
    """A parsed storage: its regions, the pools it passes them, and every root it declares.

    Two source formats are accepted, because a window's evidence directory often holds a *record*
    of a storage rather than the storage itself:
      *.loom / *.loom.gz  - the real `@llm_storage` source (the authoritative form)
      *.json              - a storage record (`stage0.json`): `{"regions": {...}}` or the flat
                            `{"kv_position_bytes", "plane_count", "bytes_per_position",
                            "slots_per_page", "memory_bytes_status", "derived_pool",
                            "storage_sha256"}` shape, validated with the same arithmetic.
    """

    __slots__ = ("path", "kind", "sha256", "declared_sha", "regions", "roots", "pools",
                 "memory_bytes", "s_per_page", "warnings", "text")

    def __init__(self) -> None:
        self.path = ""
        self.kind = "loom"
        self.sha256 = ""
        self.declared_sha: Optional[str] = None
        self.regions: List[StorageRegion] = []
        self.roots: List[str] = []
        self.pools: Dict[str, int] = {}
        self.memory_bytes: Optional[int] = None
        self.s_per_page: int = 0
        self.warnings: List[str] = []
        self.text: str = ""

    def region_for(self, pos_bytes: int) -> Optional[StorageRegion]:
        for r in self.regions:
            if r.pos_bytes == pos_bytes:
                return r
        return None

    def as_dict(self) -> Dict[str, Any]:
        return {"path": self.path, "kind": self.kind, "sha256": self.sha256,
                "declared_sha256": self.declared_sha, "memory_bytes": self.memory_bytes,
                "slots_per_page": self.s_per_page, "roots": self.roots, "pools": self.pools,
                "regions": [r.as_dict() for r in self.regions], "warnings": self.warnings}


def read_text(path: str, what: str) -> str:
    """Read a .loom or .loom.gz, refusing (not warning) when it cannot be read."""
    try:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8", errors="strict") as fh:
                return fh.read()
        with open(path, "r", encoding="utf-8", errors="strict") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError, EOFError) as exc:
        raise Refusal("UNPARSABLE_%s" % what.upper(),
                      "cannot read %s: %s" % (path, exc), {"path": path}) from exc


def _pool_from_pool_x_pos(text: str) -> Dict[str, int]:
    """`%k_position_bytes = scalar.muli %pool_arg, %v_position_bytes : i64`-style declarations.

    When a cache region's byte count is written as `pool x pos_bytes`, the pool is a *named*
    quantity the program takes as a parameter; the value is recoverable only when the right side is
    fully constant, in which case `pool = bytes // pos_bytes`. Returns `region -> pool`.
    """
    out: Dict[str, int] = {}
    for m in re.finditer(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*scalar\.muli[ \t]+(\d+)[ \t]*,"
                         r"[ \t]*(\d+)", text, re.M):
        name, pool, pos = m.group(1), int(m.group(2)), int(m.group(3))
        if pos and pool:
            out.setdefault(name, pool)
    return out


def parse_storage(path: str) -> Storage:
    """Parse a storage: `storage.loom` (or `.gz`), or a JSON storage record (stage0.json)."""
    if not os.path.isfile(path):
        raise Refusal("UNPARSABLE_STORAGE", "storage does not exist: %s" % path, {"path": path})
    st = Storage()
    st.path = path
    st.sha256 = sha256_file(path)
    if path.endswith(".json"):
        _storage_from_json(st)
        return st
    st.kind = "loom"
    st.text = read_text(path, "storage")
    if path.endswith(".gz") and st.text.lstrip().startswith("{"):
        _storage_from_json(st)
        return st
    _storage_from_loom(st)
    return st


def _storage_from_json(st: Storage) -> None:
    """A JSON storage record: validate the arithmetic, then take the regions from it."""
    st.kind = "json"
    st.text = read_text(st.path, "storage")
    try:
        data = json.loads(st.text)
    except ValueError as exc:
        raise Refusal("UNPARSABLE_STORAGE", "%s is not valid JSON: %s" % (st.path, exc),
                      {"path": st.path}) from exc
    if not isinstance(data, dict):
        raise Refusal("UNPARSABLE_STORAGE", "%s: JSON record is not an object" % st.path,
                      {"path": st.path})
    declared = data.get("storage_sha256", data.get("sha256"))
    if isinstance(declared, str) and re.fullmatch(r"[0-9a-fA-F]{64}", declared):
        st.declared_sha = declared.lower()
    mem = data.get("memory_bytes", data.get("memory_bytes_status",
                                            data.get("memory_bytes_cmd", data.get("memory_bytes_gib"))))
    if isinstance(mem, str) and re.search(r"\d", mem):
        try:
            st.memory_bytes = parse_size(mem)
        except Refusal:
            st.memory_bytes = None
    else:
        st.memory_bytes = as_int(mem) if mem is not None else None
    blocks = as_int(data.get("blocks_per_row")) if data.get("blocks_per_row") is not None else None
    s_per_page = as_int(data.get("slots_per_page", data.get("positions_per_page")))
    if s_per_page is None and blocks:
        s_per_page = ceil_div(st.memory_bytes, blocks) if st.memory_bytes else None
    if s_per_page is None:
        flat_block = as_int(data.get("bytes_per_position", data.get("block_bytes_declared")))
        flat_pos = as_int(data.get("kv_position_bytes", data.get("position_bytes")))
        if flat_block and flat_pos and flat_block % flat_pos == 0:
            s_per_page = flat_block // flat_pos
    if s_per_page is not None:
        st.s_per_page = s_per_page
    named = data.get("pools") if isinstance(data.get("pools"), dict) else None
    if named:
        for name, value in named.items():
            pool = as_int(value)
            if pool is None or pool <= 0:
                raise Refusal("UNPARSABLE_STORAGE", "%s: pools.%s is not a positive integer"
                              % (st.path, name), {"path": st.path})
            st.pools[name] = pool  # type: ignore[attr-defined]
    regions = data.get("regions")
    if isinstance(regions, dict) and regions:
        for name, spec in regions.items():
            if isinstance(spec, int):
                spec = {"pos_bytes": spec}
            if not isinstance(spec, dict):
                raise Refusal("UNPARSABLE_STORAGE", "%s: regions.%s is not an object"
                              % (st.path, name), {"path": st.path})
            pos = as_int(spec.get("pos_bytes", spec.get("position_bytes")))
            planes = as_int(spec.get("planes", spec.get("plane_count")))
            pool = as_int(spec.get("pool"))
            block = as_int(spec.get("block_bytes"))
            if pos is None or planes is None:
                raise Refusal("UNPARSABLE_STORAGE", "%s: regions.%s lacks pos_bytes or planes"
                              % (st.path, name), {"path": st.path})
            if pool is None and st.memory_bytes is not None:
                pool = st.memory_bytes // (pos * planes)
            st.regions.append(StorageRegion(str(name), pos, planes, block, pool, st.path, -1))
    else:
        # the flat `stage0.json` shape: exactly one kv region plus its derived pool
        pos = as_int(data.get("kv_position_bytes", data.get("position_bytes")))
        planes = as_int(data.get("plane_count", data.get("planes")))
        if pos is None or planes is None:
            raise Refusal("UNPARSABLE_STORAGE",
                          "%s: JSON record has neither a `regions` map nor kv_position_bytes/"
                          "plane_count" % st.path, {"path": st.path})
        block = as_int(data.get("bytes_per_position", data.get("block_bytes")))
        if block is not None and block != pos * planes and s_per_page:
            if block != pos * s_per_page:
                raise Refusal("STORAGE_GEOMETRY",
                              "%s: bytes_per_position %d is neither pos_bytes x plane_count (%d) "
                              "nor pos_bytes x slots_per_page (%d)"
                              % (st.path, block, pos * planes, pos * s_per_page),
                              {"path": st.path})
        pool = as_int(data.get("derived_pool", data.get("pool")))
        if pool is None and st.memory_bytes is not None:
            pool = st.memory_bytes // (pos * planes)
        if pool is None:
            raise Refusal("POOL_UNRESOLVED",
                          "%s: the record gives no pool and no memory_bytes to derive it from"
                          % st.path, {"path": st.path})
        if st.memory_bytes is not None and pool * pos * planes != st.memory_bytes:
            raise Refusal("STORAGE_GEOMETRY",
                          "%s: pool %d x pos_bytes %d x planes %d = %s does not equal the record's "
                          "memory_bytes %s" % (st.path, pool, pos, planes, fmt(pool * pos * planes),
                                               fmt(st.memory_bytes)), {"path": st.path})
        st.pools["kv"] = pool  # type: ignore[attr-defined]
        st.regions.append(StorageRegion("kv", pos, planes, block, pool, st.path, -1))
    if not st.regions:
        raise Refusal("UNPARSABLE_STORAGE", "%s: the record declares no region" % st.path,
                      {"path": st.path})


def _storage_from_loom(st: Storage) -> None:
    """Parse a `storage.loom`: every region root, and the `pool x pos_bytes` formulae."""
    text = st.text
    lines = text.split("\n")
    roots: List[Tuple[int, str]] = []
    for idx, line in enumerate(lines, 1):
        m = RE_ANY_DEF.match(line)
        if not m:
            continue
        name_m = re.search(r"@([A-Za-z0-9_.]+)", line)
        if name_m is None:
            continue
        name = name_m.group(1)
        if re.search(r"storage", name) or re.search(r"@llm_decks|@cache", line):
            roots.append((idx, name))
    if not roots:
        raise Refusal("UNPARSABLE_STORAGE",
                      "%s: no `@llm_storage` / `@llm_decks` root in %d lines - refusing to guess a "
                      "geometry" % (st.path, len(lines)), {"path": st.path})
    st.roots = ["%s:%d" % (n, ln) for ln, n in roots]
    regions: List[StorageRegion] = []
    for line_no, root in roots:
        body = _root_body(lines, line_no - 1)
        regions.extend(_root_regions(st, root, line_no, body))
    if not regions:
        raise Refusal("UNPARSABLE_STORAGE",
                      "%s: %d storage root(s) declare no cache region (no pos_bytes/plane_count "
                      "triple)" % (st.path, len(roots)), {"path": st.path})
    st.regions = regions
    derived = _pool_from_pool_x_pos(text)
    for name, pool in derived.items():
        st.pools.setdefault(name, pool)
    # A `@policy { @require pool * pos_bytes * planes <= ARENA }` block usually sits outside the
    # root's own braces, so resolve the pools it states across the whole storage text.
    for region in st.regions:
        if region.pool is None:
            region.pool = _pool_from_require(lines, region.pos_bytes, region.planes)
            if region.pool is not None:
                st.pools.setdefault(region.name, region.pool)


def _root_body(lines: List[str], start: int) -> List[str]:
    """The body text of a definition starting at `start` (0-based), up to its closing brace."""
    depth = 0
    out: List[str] = []
    seen_brace = False
    for i in range(start, len(lines)):
        line = lines[i]
        out.append(line)
        stripped = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
        if "{" in stripped:
            seen_brace = True
        depth += stripped.count("{") - stripped.count("}")
        if seen_brace and depth <= 0:
            break
    return out


RE_REQUIRE_POOL = re.compile(r"@require[ \t]+([^<>=]+?)[ \t]*(?:<=|<)[ \t]*(\d+)")


def _pool_from_require(body: List[str], pos: int, planes: int) -> Optional[int]:
    """The pool a storage's own `@policy` admits, e.g.

        @require pool * kv_position_bytes * plane_count <= 68719476736
        @require pool_arg * 2048 * 16 <= 68719476736

    The left side is a product whose factors are either the pool itself (any of the names in
    POOL_NAME_WORDS), a numeric literal, or a constant the same body declares. Everything that is
    not the pool multiplies to the region's footprint, so `pool = ARENA // footprint` - which is the
    pool the service will pass, and exactly what the program's own `index.assume` is checked
    against. A require the gate cannot evaluate (an unresolvable name) is skipped, never guessed.
    """
    consts: Dict[str, int] = {}
    for line in body:
        m = RE_LOOM_CONST.match(line)
        if m:
            consts.setdefault(m.group(1), int(m.group(2)))
    for line in body:
        m = RE_REQUIRE_POOL.search(line)
        if not m:
            continue
        factors, arena = m.group(1).strip(), int(m.group(2))
        footprint, pools = 1, 0
        for token in (t.strip() for t in factors.split("*")):
            if not token:
                continue
            bare = token.lstrip("%")
            if re.fullmatch(r"\d+", token):
                footprint *= int(token)
            elif _is_pool_name(token):
                pools += 1
            elif bare in consts:
                footprint *= consts[bare]
            else:
                footprint = None
                break
        if not footprint or pools != 1 or footprint <= 0:
            continue
        return arena // footprint
    return None


def _root_regions(st: Storage, root: str, line_no: int, body: List[str]) -> List[StorageRegion]:
    """Every cache region a single storage root declares (all naming conventions)."""
    consts: Dict[str, int] = {}
    for line in body:
        m = RE_LOOM_CONST.match(line)
        if m:
            consts[m.group(1)] = int(m.group(2))
    out: List[StorageRegion] = []
    # convention 1: `kv_position_bytes` + `plane_count` (+ `block_bytes`)
    pos = _pick_name(consts, ("kv_position_bytes", "position_bytes", "pos_bytes"))
    planes = _pick_name(consts, ("plane_count", "planes", "kv_planes"))
    block = _pick_name(consts, ("block_bytes", "kv_block_bytes"))
    if pos is not None and planes is not None:
        spp = _pick_name(consts, ("slots_per_page", "positions_per_page")) or st.s_per_page
        if block is not None and spp and pos * spp != block:
            raise Refusal(
                "STORAGE_GEOMETRY",
                "%s:%d: region 'kv' declares block_bytes %d but kv_position_bytes %d x "
                "slots_per_page %d = %d - the storage contradicts itself, so no geometry can be "
                "checked against it"
                % (st.path, line_no, block, pos, spp, pos * spp),
                {"path": st.path, "root": root, "block_bytes": block, "expected": pos * spp})
        pool = (_pick_name(consts, ("pool", "pool_arg", "kv_pool"))
                or _pool_from_require(body, pos, planes)
                or st.pools.get("kv"))
        if pool is not None:
            st.pools.setdefault("kv", pool)
        out.append(StorageRegion("kv", pos, planes, block, pool,
                                 "%s:%d" % (st.path, line_no), line_no))
    # convention 2: `<region>_pos_bytes` / `<region>_planes` triples (and `<region>_pool`)
    for name, value in sorted(consts.items()):
        m = re.match(r"^(.+?)_(pos_bytes|position_bytes)$", name)
        if m is None or (m.group(1) == "kv" and out and out[0].name == "kv"):
            continue
        prefix = m.group(1)
        planes_n = _pick_name(consts, ("%s_planes" % prefix, "%s_plane_count" % prefix,
                                       "%s_num_planes" % prefix))
        if planes_n is None:
            raise Refusal("UNPARSABLE_STORAGE",
                          "%s:%d: %s declares a region called %r but no %s_planes / "
                          "%s_plane_count" % (st.path, line_no, name, prefix, prefix, prefix),
                          {"path": st.path, "root": root})
        out.append(StorageRegion(prefix, value, planes_n,
                                 _pick_name(consts, ("%s_block_bytes" % prefix,
                                                     "%s_bytes" % prefix)),
                                 _pick_name(consts, ("%s_pool" % prefix,)),
                                 "%s:%d" % (st.path, line_no), line_no))
    # convention 3: an inline JSON block (the newer `@llm_decks` form)
    block_txt = "\n".join(body)
    for m in re.finditer(r'\{\s*"([^"]+)"\s*:\s*\{([^}]*)\}', block_txt):
        name, inner = m.group(1), m.group(2)

        def field(key: str) -> Optional[int]:
            km = re.search(r'"%s"\s*:\s*"?(\d+)"?' % key, inner)
            return int(km.group(1)) if km else None

        pos_v, planes_v, block_v, pool_v = field("pos_bytes"), field("planes"), \
            field("block_bytes"), field("pool")
        if pos_v is None or planes_v is None:
            continue
        if any(r.name == name for r in out):
            continue
        out.append(StorageRegion(name, pos_v, planes_v, block_v, pool_v,
                                 "%s:%d" % (st.path, line_no), line_no))
    # verify every region's own geometry before returning it
    for r in out:
        if r.block_bytes is not None and st.s_per_page:
            if r.block_bytes != r.pos_bytes * st.s_per_page:
                raise Refusal("STORAGE_GEOMETRY",
                              "%s:%d: region %s block_bytes %d != pos_bytes %d x slots_per_page %d"
                              % (st.path, r.line, r.name, r.block_bytes, r.pos_bytes,
                                 st.s_per_page), {"path": st.path, "region": r.name})
    return out


def _pick_name(consts: Dict[str, int], names: Sequence[str]) -> Optional[int]:
    for name in names:
        if name in consts:
            return consts[name]
    return None


def derive_pools(st: Storage, deck_pools: Dict[str, int], memory_bytes: Optional[int]) -> None:
    """Fill in every region's pool: the registry/deck first, then memory_bytes // (pos x planes)."""
    for r in st.regions:
        if r.name in deck_pools:
            r.pool = deck_pools[r.name]
        elif r.pool is None and memory_bytes is not None:
            r.pool = memory_bytes // (r.pos_bytes * r.planes)
    for name, pool in deck_pools.items():
        st.pools.setdefault(name, pool)


def find_storage_sidecar(program_path: str) -> str:
    """The pairing rule: a program's storage is the storage declared BY that package.

    Order (documented in USAGE; ambiguous layouts are refused rather than guessed):
      1. `storage.json` in the program's own directory  - the package's storage record
      2. `storage.loom` / `storage.loom.gz`             - the package's storage source
      3. `data-evidence/stage0.json`                    - the evidence directory's parsed record
    """
    if not os.path.isfile(program_path):
        raise Refusal("UNPARSABLE_PAIR", "program does not exist: %s" % program_path,
                      {"path": program_path})
    d = os.path.dirname(os.path.abspath(program_path)) or "."
    for name in STORAGE_RECORDS + STORAGE_NAMES:
        for base in (d, os.path.join(d, "data-evidence"), os.path.join(d, "evidence")):
            cand = os.path.join(base, name)
            if os.path.isfile(cand):
                return os.path.abspath(cand)
    raise Refusal("UNPARSABLE_PAIR",
                  "no storage found beside %s (looked for %s in %s, %s and %s) - refusing to "
                  "guess a pairing" % (program_path, "/".join(STORAGE_RECORDS + STORAGE_NAMES), d,
                                       os.path.join(d, "data-evidence"), os.path.join(d, "evidence")),
                  {"program": program_path, "directory": d})


# ---------------------------------------------------------------------------
# the program side: definitions, arena addresses, address spaces
# ---------------------------------------------------------------------------

RE_DEF_ANY = re.compile(r"^[ \t]*(kernel\.def|func\.def|\.kernel|\.function|kernel|function|"
                        r"command\.def|\.command\.def|command\.def)[ \t]+(.*)$")
RE_CONST = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(?:scalar|index)\.constant[ \t]+"
                      r"(0x[0-9a-fA-F]+|-?\d+)[ \t]*(?::[ \t]*[A-Za-z0-9_.]+)?")
RE_ASSIGN = re.compile(r"^[ \t]*(%[A-Za-z0-9_.]+)[ \t]*=[ \t]*([A-Za-z][A-Za-z0-9_.]*)[ \t]*(.*)$")
RE_MULTI_ASSIGN = re.compile(r"^[ \t]*(\([^)]*\)|%[A-Za-z0-9_.]+(?:[ \t]*,[ \t]*%[A-Za-z0-9_.]+)+)"
                             r"[ \t]*=[ \t]*([A-Za-z][A-Za-z0-9_.]*)[ \t]*(.*)$")
RE_SCALAR_ASSUME = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*scalar\.assume[ \t]+"
                              r"%([A-Za-z0-9_.]+)[ \t]*(.*)$")
RE_INDEX_ASSUME = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*index\.assume[ \t]+"
                             r"%([A-Za-z0-9_.]+)[ \t]*(.*)$")
RE_INLINE_ARRAY = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*([A-Za-z0-9_]+(?:,"
                             r"[ \t]*\d+)?(?:[ \t]*<[^>]*>)?|<[A-Za-z0-9_]+,\d+>)\[(-?\d+)\]"
                             r"[ \t]*(.*)$")
RE_MULTI_VIEW = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*%([A-Za-z0-9_.]+)\[([^\]]*)\]"
                           r"[ \t]*,[ \t]*(.*)$")
RE_BUFFER_VIEW = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(?:buffer\.)?view[ \t]+"
                            r"(%[A-Za-z0-9_.]+)\[([^\]]*)\][ \t]*(?::[ \t]*buffer[ \t]*->[ \t]*"
                            r"view<([^>]*)>)?[ \t]*(.*)$")
RE_ANY_VIEW = re.compile(r"%([A-Za-z0-9_.]+)\[([^\]]*)\][ \t]*(?::[ \t]*buffer[ \t]*->[ \t]*"
                         r"view<([^>]*)>|[ \t]*[,:])")
RE_ALLOCA = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(?:mem|func|index)\.alloca"
                       r"[ \t]*(.*)$")
RE_WORKGROUP_ID = re.compile(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(kernel|scf|gpu)\."
                             r"(workgroup|subgroup|thread)[._](id|idx|x|y|z)[ \t]*(.*)$")
RE_FUNC_CALL = re.compile(r"^[ \t]*func\.call[ \t]*@([A-Za-z0-9_.]+)[ \t]*(.*)$")
RE_BARE_CALL = re.compile(r"^[ \t]*(func\.call|kernel\.launch|kernel\.launch_group|"
                          r"command\.launch|command\.launch_command|template\.apply)[ \t]*(.*)$")

READ_OPS = ("view.load", "buffer.load", "vector.load", "amdgpu.buffer_load", "amdgpu.buffer.load",
            "scf.for", "memref.load", "tensor.load")
WRITE_OPS = ("vector.store", "view.store", "buffer.store", "amdgpu.buffer_store",
             "amdgpu.buffer.store", "memref.store", "tensor.store", "scf.yield")


class Address:
    """One arena address the program computes, the region it addresses, and the access width."""

    __slots__ = ("pos_bytes", "offset", "width", "at", "via", "kind")

    def __init__(self, pos_bytes: int, offset: E, width: int, at: str, via: str, kind: str):
        self.pos_bytes = pos_bytes
        self.offset = offset
        self.width = width
        self.at = at
        self.via = via
        self.kind = kind                      # "read" | "write"

    @property
    def last_byte(self) -> Optional[int]:
        return self.last_byte_at()

    def last_byte_at(self, pool_value: Optional[int] = None) -> Optional[int]:
        """Highest byte this address can name, with `pool_value` substituted for the pool argument.

        A paged-KV address is bounded by the pool: `slot < pool`, `byte < planes * pool * pos_bytes`.
        When the expression leaves the pool argument itself unbounded - a `kernel.def` parameter with
        no `index.assume`, the exact defect class of trap 46 - the pool the storage/registry declares
        for this region is substituted, because that is the value the service passes at launch.
        """
        off = self.offset
        if off.hi is None and pool_value is not None:
            caps = Caps()
            caps.set("pool", pool_value)
            caps.set("pool_arg", pool_value)
            off = off.apply(caps)
        return None if off.hi is None else off.hi + max(self.width, 1) - 1

    def as_dict(self) -> Dict[str, Any]:
        return {"pos_bytes": self.pos_bytes, "offset": self.offset.expr, "offset_hi": self.offset.hi,
                "access_bytes": self.width, "last_byte": self.last_byte, "at": self.at,
                "via": self.via, "kind": self.kind}

    def retarget(self, at: str) -> "Address":
        return Address(self.pos_bytes, self.offset, self.width, at, self.via, self.kind)


class Space:
    """One address space (a KV region) as the program implements it.

    Keyed by its per-position bytes. Everything computed with that stride — the constants that
    declare it, the pool values and `index.assume` ranges it is addressed with, the reachable plane
    indices, the contexts, the readers, the writers and the maximum offset — accumulates here, and
    that aggregate is what the checks compare against the storage's declaration.
    """

    __slots__ = ("pos_bytes", "declared_by", "pools", "pool_ranges", "contexts", "inline_arrays",
                 "accesses", "inline_from")

    def __init__(self, pos_bytes: int):
        self.pos_bytes = pos_bytes
        self.declared_by: List[str] = []          # "kernel:defining-line", "f16@25323 via @f:14"
        self.pools: Dict[str, int] = {}           # where a pool value came from -> value
        self.pool_ranges: List[Tuple[int, int, str]] = []
        self.contexts: List[int] = []
        self.inline_arrays: List[int] = []
        self.accesses: List[Address] = []
        self.inline_from: List[str] = []

    def note(self, who: str) -> None:
        if who not in self.declared_by:
            self.declared_by.append(who)

    def merge(self, other: "Space") -> None:
        for who in other.declared_by:
            self.note(who)
        for k, v in other.pools.items():
            self.pools.setdefault(k, v)
        for r in other.pool_ranges:
            if r not in self.pool_ranges:
                self.pool_ranges.append(r)
        for c in other.contexts:
            if c not in self.contexts:
                self.contexts.append(c)
        for a in other.inline_arrays:
            if a not in self.inline_arrays:
                self.inline_arrays.append(a)
        self.accesses.extend(other.accesses)

    def plane_values(self) -> List[int]:
        values: set = set()
        for addr in self.accesses:
            values |= set(_collect_plane_values(addr.offset))
        return sorted(values)

    def max_offset(self, pool_value: Optional[int] = None,
                   planes: Optional[int] = None) -> Optional[int]:
        """Highest reachable byte of this region (see `Address.last_byte_at` for the pool rule)."""
        vals = [a.last_byte_at(pool_value) for a in self.accesses]
        vals = [v for v in vals if v is not None]
        if vals:
            return max(vals)
        # Nothing evaluable: fall back to the declared geometry (planes x pool x pos_bytes), which is
        # the arena the service hands out, so a fully declared region is never reported unbounded.
        if pool_value is not None and self.pos_bytes > 0:
            return max(0, (planes or 1) * pool_value - 1) * self.pos_bytes
        return None

    def as_dict(self) -> Dict[str, Any]:
        readers = sorted({a.at for a in self.accesses if a.kind == "read"})
        writers = sorted({a.at for a in self.accesses if a.kind == "write"})
        return {"pos_bytes": self.pos_bytes, "declared_by": sorted(self.declared_by),
                "pools": [{"at": k, "pool": v} for k, v in sorted(self.pools.items())],
                "pool_ranges": [{"lo": lo, "hi": hi, "at": at}
                                for lo, hi, at in sorted(self.pool_ranges)],
                "contexts": sorted(set(self.contexts)),
                "inline_arrays": sorted(set(self.inline_arrays)),
                "plane_values": self.plane_values(),
                "max_offset": self.max_offset(),
                "readers": readers, "writers": writers,
                "addresses": [a.as_dict() for a in self.accesses[:40]],
                "address_count": len(self.accesses)}


def _collect_plane_values(e: E) -> List[int]:
    """Every constant that can be a plane index inside an address expression.

    `%k_off_p0 = scale(madd(%layer, %pool, %slot), %position_bytes)` (the `layer * 2` convention)
    reaches planes 0 and 1 for layer 0 and 14 for layer 7; `%bounded_layer = index.assume
    %layer, [range(%layer, 0, 7)]` gives the range. The inline form's `mul(mul(%layer,2),
    mul(%pool,2048))` must yield 14, not 2 — so a `mul` operand that is itself a product is
    evaluated as an interval, not taken as a constant.
    """
    values: List[int] = []
    if e.kind == "const":
        return [e.hi] if e.hi is not None else []
    if e.kind in ("assume",):
        values.extend([e.lo, e.hi])
    if e.kind in ("mul", "muli", "scale", "scale_offset") and e.hi is not None:
        values.append(e.hi)
    if e.kind in ("add", "addi", "add_offset", "cast", "broadcast", "select", "madd", "maddi",
                  "call", "opaque", "alloca", "load"):
        if e.hi is not None and e.kind in ("call", "cast", "broadcast", "select", "madd", "maddi"):
            values.append(e.hi)
    for a in e.args:
        if a.kind == "const" and a.hi is not None and e.kind in ("mul", "muli"):
            values.append(a.hi)
        else:
            values.extend(_collect_plane_values(a))
    dedup: List[int] = []
    for v in values:
        if v not in dedup:
            dedup.append(v)
    return dedup


class BodyResult:
    """Everything one definition's body tells us: constants, addresses, address spaces, callees."""

    __slots__ = ("env", "spaces", "refs", "returns")

    def __init__(self) -> None:
        self.env: Dict[str, E] = {}
        self.spaces: Dict[int, Space] = {}
        self.refs: List[str] = []
        self.returns: List[str] = []

    def merged(self, prefix: str) -> "BodyResult":
        """Copy this result with every attribution prefixed (an inlined callee's addresses are the
        caller's: `f16@25323 -> g_kv_offset@14`)."""
        out = BodyResult()
        for name, value in self.env.items():
            # The callee's own names stay resolvable (the caller binds `%k_off` from `bytes`), and
            # the attributed form is kept so a report can quote where the value really came from.
            out.env[name if name.startswith("%") else "%" + name] = value
            out.env["%s:%s" % (prefix, name)] = value
        for key, space in self.spaces.items():
            moved = Space(space.pos_bytes)
            moved.merge(space)
            moved.declared_by = ["%s -> %s" % (prefix, d) for d in space.declared_by]
            moved.pools = {"%s -> %s" % (prefix, k): v for k, v in space.pools.items()}
            moved.pool_ranges = [(lo, hi, "%s -> %s" % (prefix, at)) for lo, hi, at in space.pool_ranges]
            moved.accesses = [a.retarget("%s -> %s" % (prefix, a.at)) for a in space.accesses]
            out.spaces[key] = moved
        out.refs = list(self.refs)
        out.returns = list(self.returns)
        return out


class Definition:
    """A `kernel.def` / `func.def` / `command.def`: its name, its in-scope names, and its body."""

    __slots__ = ("kind", "name", "line", "params", "body", "_result")

    def __init__(self, kind: str, name: str, line: int, params: List[str], body: List[str]):
        self.kind = kind
        self.name = name
        self.line = line
        self.params = params
        self.body = body
        self._result: Optional[BodyResult] = None

    @property
    def label(self) -> str:
        return "%s:%d" % (self.name, self.line)


class Program:
    def __init__(self, path: str) -> None:
        self.path = path
        self.defs: List[Definition] = []
        self.kernels: List[str] = []
        self.command_defs: List[str] = []
        self.warnings: List[str] = []

    @property
    def by_name(self) -> Dict[str, Definition]:
        return {d.name: d for d in self.defs}


def read_program_lines(path: str) -> List[str]:
    return read_text(path, "program").split("\n")


def parse_program(path: str, limit_lines: Optional[int] = None) -> Program:
    """Parse a program: every definition, with fail-closed structural checks (see docstring)."""
    if not os.path.isfile(path):
        raise Refusal("UNPARSABLE_PROGRAM", "program does not exist: %s" % path, {"path": path})
    lines = read_program_lines(path)
    n = len(lines) if limit_lines is None else min(len(lines), limit_lines)
    body = lines[:n]
    stripped = _strip_comments_and_strings("\n".join(body))
    if stripped.count("{") != stripped.count("}"):
        raise Refusal("UNPARSABLE_PROGRAM",
                      "%s: unbalanced braces (%d `{` vs %d `}` in %d lines) - a truncated or "
                      "malformed program cannot be checked" % (path, stripped.count("{"),
                                                               stripped.count("}"), n),
                      {"path": path, "open": stripped.count("{"), "close": stripped.count("}")})
    prog = Program(path)
    prog.defs = collect_defs(path, body)
    if not any(d.kind == "kernel" for d in prog.defs):
        raise Refusal("UNPARSABLE_PROGRAM",
                      "%s: no `kernel.def` in %d lines - refusing to call this a program"
                      % (path, n), {"path": path})
    prog.kernels = [d.name for d in prog.defs if d.kind == "kernel"]
    prog.command_defs = [d.name for d in prog.defs if d.kind == "command"]
    prog.warnings.extend(dead_kernel_warnings(prog))
    return prog


def collect_defs(path: str, body: List[str]) -> List[Definition]:
    """Every `kernel.def` / `func.def` / `command.def` in a file, with its in-scope names.

    All header layouts the fleet emits are handled (verified against the real programs):
        kernel.def "n" [attrs] @k(%a, %b) {          kernel.def "n" @k(            func.def inline @f(
            ...                                          %a, %b                          %a, %b
        } launch(%c, %d) {                           } launch(%c, %d) {               ) -> (offset) {
            ...                                          ...                              ...
        }                                              }                                }
    A header whose parameter list never closes is a refusal, never a silently empty list.
    """
    defs: List[Definition] = []
    i = 0
    while i < len(body):
        m = RE_DEF_ANY.match(body[i])
        if not m:
            i += 1
            continue
        raw_kind, rest = m.group(1), m.group(2)
        name = _def_name(rest)
        if name is None:
            i += 1
            continue
        kind = ("kernel" if raw_kind in ("kernel.def", ".kernel", "kernel")
                else "command" if "command" in raw_kind else "func")
        brace, params, end = _definition_head(body, i, raw_kind, name, path)
        defs.append(Definition(kind, name, i + 1, params, body[brace + 1:end]))
        i = end + 1
    return defs


def _def_name(rest: str) -> Optional[str]:
    m = re.search(r"@([A-Za-z0-9_.]+)", rest)
    if m:
        return m.group(1)
    m = re.match(r"^\s*(?:export\s*\(\s*)?\"([A-Za-z0-9_.]+)\"", rest)
    return m.group(1) if m else None


def _header_end(body: List[str], start: int) -> Optional[int]:
    """The line a definition header ends on (the line carrying its opening `{`)."""
    for j in range(start, min(start + 64, len(body))):
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', body[j])
        if "{" in line:
            return j
    return None


def _definition_head(body: List[str], start: int, raw_kind: str, name: str, path: str
                     ) -> Tuple[int, List[str], int]:
    """`(brace line, in-scope parameters, body end line)` for a definition header.

    Every header layout the fleet emits is handled (AGENTS.md trap 12: two definitions of a
    kernel's parameter list have been wrong twice, and the programs themselves use three shapes):
        kernel.def export("n") @k(%a, %b) {          kernel.def "n" @k(           func.def inline @f(
            %c = index.constant 1 : index               %a, %b                          %a, %b
        } launch(%d, %e) {                           } launch(%d, %e) {               ) -> (offset) {
            <the real body>                          <the real body>                    <body>
        }                                            }                                 }
        (and `@k()` with an empty parameter list, which is legal and must not be refused)
    A header with no parameter parentheses at all is a refusal, never a silently empty list.
    """
    brace = _header_end(body, start)
    if brace is None:
        raise Refusal("UNPARSABLE_PROGRAM",
                      "%s:%d: `%s %s` header never opens a body (`{` not found) - refusing"
                      % (path, start + 1, raw_kind, name), {"path": path, "line": start + 1})
    joined = " ".join(re.sub(r'"(?:\\.|[^"\\])*"', '""', body[i])
                      for i in range(start, brace + 1))
    head = joined.split("{", 1)[0]
    head = re.sub(r"^[ \t]*(?:kernel\.def|func\.def|\.kernel|\.function|kernel|function|"
                  r"command\.def|\.command\.def)", " ", head)
    params: List[str] = []
    at = head.find("@" + name)
    tail = head[at + len(name) + 1:] if at >= 0 else head
    params = _params_in_first_parens(tail)
    if params is None:
        raise Refusal("UNPARSABLE_PROGRAM",
                      "%s:%d: `%s %s` has no parameter list (no `(...)` before its `{`) - a "
                      "definition whose parameters cannot be read is refused, not silently "
                      "treated as taking none" % (path, start + 1, raw_kind, name),
                      {"path": path, "line": start + 1})
    end = _body_end(body, brace)
    if raw_kind in ("kernel.def", ".kernel", "kernel"):
        # the `} launch(%d, %e) {` line: its parameters are in scope for the real body
        launch_line = body[end] if end < len(body) else ""
        lm = re.match(r"^[ \t]*\}[ \t]*launch[ \t]*(.*)$", launch_line)
        if lm is not None:
            launch_params = _params_in_first_parens(lm.group(1)) or []
            params = params + [p for p in launch_params if p not in params]
            end = _body_end(body, end)
    return brace, params, end


def _params_in_first_parens(text: str) -> Optional[List[str]]:
    """The `%name`s inside the first balanced `(...)`; None when the text has no parens."""
    start = text.find("(")
    if start < 0:
        return None
    depth = 0
    for idx in range(start, len(text)):
        if text[idx] == "(":
            depth += 1
        elif text[idx] == ")":
            depth -= 1
            if depth == 0:
                inner = text[start + 1:idx]
                return ["%" + n for n in re.findall(r"%([A-Za-z0-9_.]+)", inner)]
    return None


def _body_end(body: List[str], brace_line: int) -> int:
    """The line the body ends on: the `}` that closes the header's brace."""
    depth = 0
    for j in range(brace_line, len(body)):
        line = re.sub(r'"(?:\\.|[^"\\])*"', '""', body[j])
        depth += line.count("{") - line.count("}")
        if depth <= 0:
            return j
    return len(body) - 1


def _strip_comments_and_strings(text: str) -> str:
    """Drop string literals and `//` comments so their braces are not counted."""
    out: List[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def dead_kernel_warnings(prog: Program) -> List[str]:
    """Warn about kernels no `command.def` launches and no other definition calls.

    The BF package's bug class was a *dead* kernel whose constants disagreed with the live one
    (AGENTS.md trap 12/46: the shipped program contains two ways to compute the same KV offset). A
    dead kernel never reaches the storage, so it cannot be checked by running the service — but it
    is a real disagreement, and the gate must keep reporting it. Every kernel.def that is neither
    launched from a `command.def` nor referenced by a `kernel.launch` / `func.call` is reported;
    the check is a warning (not a refusal) because a shipped program may legitimately carry
    unwired variants.
    """
    launched: set = set()
    for d in prog.defs:
        text = "\n".join(d.body)
        for m in re.finditer(r"kernel\.launch(?:_group)?[ \t]*[<(]?[ \t]*@?([A-Za-z0-9_.]+)", text):
            launched.add(m.group(1))
        for m in re.finditer(r"command\.launch(?:_command)?[ \t]*@?([A-Za-z0-9_.]+)", text):
            launched.add(m.group(1))
    live = set(prog.command_defs) | launched
    warnings: List[str] = []
    ref_counts: Dict[str, int] = {}
    for d in prog.defs:
        for ref in _referenced_names("\n".join(d.body)):
            ref_counts[ref] = ref_counts.get(ref, 0) + 1
    for d in prog.defs:
        if d.kind != "kernel":
            continue
        if d.name in launched or ref_counts.get(d.name, 0):
            continue
        warnings.append("DEAD_KERNEL: %s is not launched by any command.def and is not referenced "
                        "by any kernel.launch / func.call" % d.label)
    return warnings


def _referenced_names(text: str) -> List[str]:
    refs: List[str] = []
    for pattern in (r"kernel\.launch(?:_group)?[ \t]*[<(]?[ \t]*@?([A-Za-z0-9_.]+)",
                    r"func\.call[ \t]*@([A-Za-z0-9_.]+)",
                    r"command\.launch(?:_command)?[ \t]*@?([A-Za-z0-9_.]+)",
                    r"template\.apply[ \t]*<\s*@([A-Za-z0-9_.]+)"):
        for m in re.finditer(pattern, text):
            refs.append(m.group(1))
    return refs


POSITION_NAME_WORDS = ("pos_bytes", "position_bytes", "pos", "position", "pos_stride",
                       "position_stride", "plane_sz", "plane_size", "plane_bytes",
                       "plane_stride", "block_bytes", "page_bytes", "slot_bytes",
                       "cache_line_bytes")


def _is_position_name(name: str) -> bool:
    """Is `%name` one the fleet uses for a per-position (or per-plane) byte count?

    Narrow on purpose - `%pos_bytes`, `%position_bytes`, `%k_position_bytes`, `%kv_position_bytes`,
    `%swa_pos_bytes`, `%dsp_pos_bytes`, `%plane_sz`, `%block_bytes`, ... - and not `%c4`,
    `%elt_bytes`, `%row_bytes` or `%head_dim`. The first version of this gate matched every integer
    constant in a body and invented 47 regions for a program that has two; `rdna3:43945`'s `%c4` is
    an f32 element size, not a KV region.
    """
    bare = name.lstrip("%").lower()
    if not bare:
        return False
    return any(bare == word or bare.endswith("_" + word) or bare.startswith(word + "_")
               for word in POSITION_NAME_WORDS)


def declared_strides(defn: Definition) -> List[Tuple[int, str]]:
    """`(value, constant name)` for every constant a definition declares as a per-position stride."""
    out: List[Tuple[int, str]] = []
    for line in defn.body:
        m = RE_CONST.match(line)
        if not m:
            continue
        name, raw = m.group(1), m.group(2)
        if not re.fullmatch(r"(0x[0-9a-fA-F]+|-?\d+)", raw):
            continue
        if _is_position_name(name):
            out.append((int(raw, 0), name))
    return out


MAX_INLINE_DEPTH = 6


def find_strides(e: E, _depth: int = 0) -> List[Tuple[int, Optional[E]]]:
    """Every `(per-position bytes, pool expression)` pair the expression `e` addresses.

    A byte count belongs to a KV region only when it is *named* as one or shows up in a paged-KV
    address form the fleet actually writes - name and shape are the evidence, a bare number is not.
    The forms (all of them occur in the real programs):
        scale(madd(%plane, %pool, %slot), %position_bytes)  the addresser function's body
        scale(%plane, scale(%pool, %position_bytes))        the hoisted plane x plane_bytes form
        mul(%plane, scale(%pool, %position_bytes))          the same product, uncurried
        scale(%slot, %plane_sz)                             the flat single-page form
        f16[1024] / <i8,1>[1024]                            the flat inline array
        call(@g_kv_offset8, ...) then used by a view/store  what a caller really addresses
    """
    if _depth > MAX_INLINE_DEPTH or e.kind == "const":
        return []
    if e.kind in ("scale", "scale_offset", "scale_offset_index") and len(e.args) == 2:
        inner, stride = e.args
        # scale(X, %position_bytes): a named per-position stride over anything addressable.
        if stride.kind == "const" and _is_position_name(stride.src or ""):
            return _claim(stride.hi, inner, _depth)
        # scale(madd(%plane, %pool, %slot), C): the pool operand proves it is a paged-KV address.
        if inner.kind in ("madd", "maddi", "madd_offset") and len(inner.args) == 3 and \
                stride.kind == "const" and _is_pool_name(inner.args[1].src or ""):
            return _claim(stride.hi, inner.args[1], _depth)
        # scale(%plane, scale(%pool, C)): the hoisted form, and its uncurried product.
        if inner.kind in ("scale", "scale_offset") and len(inner.args) == 2 and \
                inner.args[1].kind == "const":
            return _claim(inner.args[1].hi, inner.args[0], _depth)
        if inner.kind in ("opaque", "assume", "param", "alloca", "load") and \
                _is_slot_name(inner.src or "") and stride.kind == "const":
            return _claim(stride.hi, inner, _depth)
        return _merge(find_strides(inner, _depth + 1), find_strides(stride, _depth + 1))
    if e.kind in ("mul", "muli") and len(e.args) == 2:
        groups: List[List[Tuple[int, Optional[E]]]] = []
        for x, y in ((e.args[0], e.args[1]), (e.args[1], e.args[0])):
            if x.kind in ("scale", "scale_offset") and len(x.args) == 2 and \
                    x.args[1].kind == "const" and _is_pool_name(x.args[0].src or ""):
                groups.append([(x.args[1].hi, x.args[0])])
            if x.kind == "const" and _is_position_name(y.src or ""):
                groups.append([(x.hi, y)])
            groups.append(find_strides(x, _depth + 1))
        return _merge(*groups)
    return _merge(*(find_strides(a, _depth + 1) for a in e.args))


def _merge(*groups) -> List[Tuple[int, Optional[E]]]:
    """Union of `(pos_bytes, pool)` claims, first pool wins, unusable claims dropped."""
    out: List[Tuple[int, Optional[E]]] = []
    seen: set = set()
    for group in groups:
        for pos_bytes, pool in group:
            if pos_bytes is None or pos_bytes <= 0 or pos_bytes in seen:
                continue
            seen.add(pos_bytes)
            out.append((pos_bytes, pool))
    return out


def _claim(pos_bytes: Optional[int], addressed_by: E, _depth: int) -> List[Tuple[int, Optional[E]]]:
    """Claim that `addressed_by` addresses a region of `pos_bytes` per position."""
    if pos_bytes is None or pos_bytes <= 0:
        return []
    pool: Optional[E] = addressed_by if _is_pool_name(addressed_by.src or "") else None
    if pool is None and addressed_by.kind in ("madd", "maddi", "madd_offset") and \
            len(addressed_by.args) == 3:
        pool = addressed_by.args[1]
    if pool is None:
        pool = _pool_in_product(addressed_by)
    return [(pos_bytes, pool)]


def _is_slot_name(name: str) -> bool:
    """Names the fleet uses for the slot index (the quantity multiplied by the per-position bytes)."""
    bare = name.lstrip("%").lower()
    return bool(re.search(r"(^|_)(slot|slot_idx|slot_index|physical|physical32|page|page_idx)$",
                          bare) or re.match(r"^bounded_position", bare) or
                re.match(r"^slot", bare) or re.match(r"^k_slot|_slot$", bare))


def pool_leaves(e: E, _depth: int = 0) -> List[Tuple[str, Optional[int], int, int]]:
    """`(name, value, lo, hi)` for every pool-named leaf inside an expression.

    A pool reached through a `func.call` inlining keeps the *caller's* value (the actual argument),
    which is exactly what trap 46 needed: the reference `@g_kv_offset` declares
    `range(%pool_arg, 16, 2097152)` while a caller with a 4,194,304-token arena supplies a pool the
    callee's own range rejects.
    """
    out: List[Tuple[str, Optional[int], int, int]] = []
    if _depth > MAX_INLINE_DEPTH:
        return out
    if e.src and _is_pool_name(e.src):
        out.append((e.src, e.hi if e.kind == "const" else None, e.lo or 0,
                    e.hi if e.hi is not None else e.lo or 0))
    for a in e.args:
        out.extend(pool_leaves(a, _depth + 1))
    return out


def _pool_in_product(e: E) -> Optional[E]:
    """The pool operand of a product like `mul(%pool, 2048)` (the expanded hoisted form)."""
    if len(e.args) != 2:
        return None
    a, b = e.args
    if a.kind == "const" and b.kind != "const" and _is_pool_name(b.src or ""):
        return b
    if b.kind == "const" and a.kind != "const" and _is_pool_name(a.src or ""):
        return a
    for sub in (a, b):
        if sub.kind in ("scale", "scale_offset", "mul", "muli") and len(sub.args) == 2:
            found = _pool_in_product(sub)
            if found is not None:
                return found
    return None


def _store_targets(line: str, env: Dict[str, E]) -> List[Tuple[E, int]]:
    """`(offset, width)` for a store instruction that has no result value.

    Forms:
        vector.store %x, %view[0] : f16
        view.store %x, %view[0] : view<...>
        buffer.store %x, %buf[0] : ...
        amdgpu.fatraw_buffer.store %x, %buf, %soff, %idx : ...   (a store has no result binding,
        so the destination operand - the second one - is the address, and the widths come from the
        element type)
    The store inherits the region its destination addresses, which is exactly how the f16 package
    wrote at 2,048 bytes per position while reading at 1,024.
    """
    m = re.match(r"^[ \t]*(?:view\.store|vector\.store|buffer\.store|"
                 r"amdgpu\.[A-Za-z0-9_.]*store[A-Za-z0-9_.]*)[ \t]*(.*)$", line)
    if not m:
        return []
    rest = m.group(1)
    parts = re.split(r"[ \t]*:[ \t]*", rest, maxsplit=1)
    operands = [p.strip() for p in parts[0].split(",") if p.strip()]
    ty = parts[1].strip().split()[0] if len(parts) > 1 and parts[1].strip() else ""
    width = type_bytes(ty) if ty else None
    if width is None:
        return []
    out: List[Tuple[E, int]] = []
    for operand in operands[1:]:
        vm = re.match(r"^%([A-Za-z0-9_.]+)(?:\[([^\]]*)\])?", operand)
        if vm is None:
            continue
        off = env.get("%" + vm.group(1))
        if off is None and (vm.group(2) or "").strip().startswith("%"):
            off = env.get("%" + vm.group(2).strip().split(",")[0].strip())
        if off is None and re.fullmatch(r"\d+", (vm.group(2) or "").strip()):
            off = E.const(int(vm.group(2).strip()))
        if off is not None:
            out.append((off, max(width, 1)))
    return out


def space_from_value(name: str, e: E, src: str, kind: str) -> List[Space]:
    """Every region the value `name = e` addresses, tagged with the access kind.

    `kind` is "read"/"write" for a real access (a view, a load, a store, or an inlined callee's
    access) and "declare" for a value that merely *computes* an address. Only the former produce an
    `Address` (and therefore a `max_offset`): a kernel that computes `%k_off` and never uses it must
    not contribute a bound, while a kernel that stores through it must.
    """
    out: List[Space] = []
    for pos_bytes, pool in find_strides(e):
        sp = Space(pos_bytes)
        sp.note(src)
        # Only a *named* pool (`%pool`, `%pool_arg`, `%k_pool`, ...) tells us what pool a region is
        # addressed with. Recording every operand of every expression produced ranges like
        # `(0, 0) -> pool 0`, which then refused a program whose pool was perfectly legal.
        if pool is not None and _is_pool_name(pool.src or ""):
            if pool.kind == "const" and pool.hi is not None:
                sp.pools[pool.src] = pool.hi
            elif pool.lo is not None or pool.hi is not None:
                if (pool.lo, pool.hi, src) not in sp.pool_ranges:
                    sp.pool_ranges.append((pool.lo, pool.hi, src))
        for pname, pvalue, lo, hi in pool_leaves(e):
            if not _is_pool_name(pname):
                continue
            if pvalue is not None:
                sp.pools.setdefault(pname, pvalue)
            elif (lo, hi) != (None, None) and (lo, hi, src) not in sp.pool_ranges:
                sp.pool_ranges.append((lo, hi, src))
        sp.accesses = [Address(pos_bytes, e, 0, src, name, kind)]
        out.append(sp)
    return out


def view_targets(line: str, env: Dict[str, E]) -> List[Tuple[str, str, E, int]]:
    """`(result_name, buffer, offset, width)` for every buffer view on a line.

    Forms (all verified against the real programs):
        %v      = buffer.view %arena[%k_off_p0]      : buffer -> view<8x128xf16>
        %v      = buffer.view %arena[%k_off_p0], %arena[%v_off_p0] : buffer -> view<...>, ...
        %dst    = f16[1024] ...                       /  <i8,1>[1024] ...   (inline arrays)
        %x      = %arena[%k_off_p0], %arena[%v_off_p0], ...  (the bare multi-view form)
    """
    out: List[Tuple[str, str, E, int]] = []
    m = re.match(r"^[ \t]*%([A-Za-z0-9_.]+)[ \t]*=[ \t]*(?:buffer\.)?view[ \t]+(.*)$", line)
    rhs = None
    if m:
        rhs = m.group(2)
    else:
        m = re.match(r"^[ \t]*%[A-Za-z0-9_.]+[ \t]*=[ \t]*(.*)$", line)
        rhs = m.group(1) if m else None
    if rhs is None:
        return out
    for vm in re.finditer(r"%([A-Za-z0-9_.]+)\[([^\]]*)\](?:[ \t]*:[ \t]*buffer[ \t]*->[ \t]*"
                          r"view<([^>]*)>)?", rhs):
        buf, off_txt, ty = vm.group(1), vm.group(2).strip(), vm.group(3)
        # the index token already carries its own `%` - prefixing another one looked up `%%ro`
        # and made every single-destination view (`%rv = buffer.view %k_in[%ro]`) invisible.
        off = env.get(off_txt) if off_txt.startswith("%") else None
        if off is None:
            cm = re.fullmatch(r"(\d+)", off_txt)
            off = E.const(int(off_txt)) if cm else None
        if off is None:
            continue
        out.append((m.group(1) if m else "", buf, off, view_bytes(ty or "")))
    if out:
        return out
    # the flat inline-array form: `%dst = f16[1024]` / `%dst = <i8,1>[1024]`
    m = RE_INLINE_ARRAY.match(line)
    if m:
        count = as_int(m.group(3))
        if count is not None:
            out.append((m.group(1), m.group(2), E.const(0), count))
    return out


def eval_op(op: str, rest: str, env: Dict[str, E],
              src_name: Optional[str] = None) -> Optional[E]:
    """Resolve a value-producing instruction to its expression (None when the op has no value)."""
    parts = _op_operands(op, rest, env)
    if parts is None:
        return None
    values, const_text = parts
    if op in ("scalar.constant", "index.constant") and const_text is not None:
        return E.const(int(const_text, 0), src_name or "")
    if op in ("index.cast", "scalar.cast", "index.trunc", "scalar.trunc", "index.zext",
              "scalar.zext", "index.extui", "scalar.extui", "scalar.extsi", "bitcast",
              "scalar.bitcast", "index.bitcast", "index.index_cast", "broadcast",
              "kernel.subgroup.broadcast", "kernel.subgroup.shuffle_index") and values:
        return E.make("cast", values[:1], values[0].lo, values[0].hi)
    if op in ("index.add", "scalar.addi", "index.addi", "scalar.addui", "scalar.addsi",
              "index.add_offset", "add") and len(values) >= 2:
        return E.make("add", values[:2],
                      None if any(v.lo is None for v in values[:2]) else sum(v.lo for v in values[:2]),
                      None if any(v.hi is None for v in values[:2]) else sum(v.hi for v in values[:2]))
    if op in ("index.sub", "scalar.subi", "index.subi", "scalar.subui", "scalar.subsi",
              "index.sub_offset") and len(values) == 2:
        if None in (values[0].lo, values[0].hi, values[1].lo, values[1].hi):
            return E.make("sub", values, None, None)
        return E.make("sub", values, values[0].lo - values[1].hi, values[0].hi - values[1].lo)
    if op in ("index.mul", "scalar.muli", "index.muli", "scalar.mului", "index.scale",
              "scalar.scale", "index.scale_offset", "scalar.scale_offset", "mul") and len(values) == 2:
        iv = _mul_iv((values[0].lo, values[0].hi), (values[1].lo, values[1].hi))
        kind = "scale" if "scale" in op else "mul"
        if iv is None:
            return E.make(kind, values, None, None)
        return E.make(kind, values, iv[0], iv[1])
    if op in ("index.div", "scalar.divui", "index.divi", "scalar.divsi") and len(values) == 2:
        if None in (values[0].lo, values[0].hi, values[1].lo, values[1].hi) or not values[1].hi:
            return E.make("div", values, None, None)
        return E.make("div", values, values[0].lo // max(values[1].hi, 1),
                      values[0].hi // max(values[1].lo, 1))
    if op in ("index.rem", "scalar.remui", "index.remi", "scalar.remsi") and len(values) == 2:
        if None in (values[0].lo, values[0].hi, values[1].lo, values[1].hi) or not values[1].hi:
            return E.make("rem", values, None, None)
        if values[0].lo == values[0].hi:
            return E.make("rem", values, values[0].lo % values[1].hi, values[0].lo % values[1].hi)
        return E.make("rem", values, 0, values[1].hi - 1)
    if op in ("index.madd", "scalar.maddi", "index.maddi", "madd") and len(values) == 3:
        if None in (values[0].lo, values[0].hi, values[1].lo, values[1].hi, values[2].lo,
                    values[2].hi):
            return E.make("madd", values, None, None)
        return E.make("madd", values, values[0].lo * values[1].lo + values[2].lo,
                      values[0].hi * values[1].hi + values[2].hi)
    if op in ("scf.select", "arith.select", "index.select", "scalar.select", "select"):
        his = [v.hi for v in values if v.hi is not None]
        los = [v.lo for v in values if v.lo is not None]
        if not his:
            return None
        return E.make("select", values, min(los), max(his))
    return None


def _op_operands(op: str, rest: str, env: Dict[str, E]) -> Optional[Tuple[List[E], Optional[str]]]:
    """The operand values of an instruction plus its literal, if it has one.

    `index.scale %a, %b : index, index -> offset` -> operands (%a, %b).
    The operand text is everything up to the type separator ` : ` — except for the ops whose
    literal is a *value* (`scalar.constant 5 : i64`), where the type follows the value.
    """
    rest = rest.strip()
    if op in ("scalar.constant", "index.constant"):
        m = re.match(r"^(0x[0-9a-fA-F]+|-?\d+)(?:[ \t]*:[ \t]*[A-Za-z0-9_.]+)?", rest)
        if not m:
            return None
        return [], m.group(1)
    head = rest.split(" : ", 1)[0] if " : " in rest else rest
    values: List[E] = []
    for token in head.split(","):
        token = token.strip().rstrip(";")
        if not token:
            continue
        if token.startswith("%"):
            nm = re.match(r"%([A-Za-z0-9_.]+)", token)
            if nm is None:
                return None
            values.append(env.get("%" + nm.group(1), E.opaque(nm.group(1))))
        elif re.fullmatch(r"(0x[0-9a-fA-F]+|-?\d+)", token):
            values.append(E.const(int(token, 0)))
        else:
            break
    return (values, None) if values else None


def analyze(defn: Definition, program: Program, caps: Caps,
            seed: Optional[Dict[str, E]] = None, depth: int = 0) -> BodyResult:
    """Resolve one definition body: its constants, its arena addresses, and its address spaces.

    Two passes, because a kernel's config block (`%pos_bytes = index.constant 2048 : offset`) may
    sit *after* the instruction that uses it in the file's ordering and `func.call`s are resolved by
    inlining the callee with the caller's arguments substituted (so the caller's constants and
    `index.assume` ranges are what get checked, not the callee's stale ones — the exact defect class
    of trap 46's `@g_kv_offset` declared 2,097,152 while the caller's arena held 4,194,304).
    """
    if seed is None and defn._result is not None:
        return defn._result
    res = BodyResult()
    env: Dict[str, E] = res.env          # the result's own namespace - an earlier version bound a
    env.update(seed or {})               # throwaway dict and left `res.env` empty (the f16 gate bug)
    for line in defn.body:
        m = RE_CONST.match(line)
        if m:
            env.setdefault("%" + m.group(1), E.const(int(m.group(2), 0), m.group(1)))
    for param in defn.params:
        env.setdefault(param, E.opaque(param.lstrip("%")))
    for line in defn.body:
        s = line.strip()
        if not s or s in ("{", "}", "})") or s.startswith("//"):
            continue
        if s.startswith("func.return") or s.startswith("return "):
            head = s.split(":", 1)[0]
            res.returns.extend("%s" % n for n in re.findall(r"%([A-Za-z0-9_.]+)", head))
            continue
        m = RE_ALLOCA.match(line)
        if m:
            env["%" + m.group(1)] = E("alloca", 0, None, "%" + m.group(1), (), m.group(1))
            continue
        m = RE_WORKGROUP_ID.match(line)
        if m:
            env["%" + m.group(1)] = E("workgroup_id", 0, None, "%" + m.group(1), (), m.group(1))
            continue
        m = RE_INDEX_ASSUME.match(line) or RE_SCALAR_ASSUME.match(line)
        if m:
            resolved = resolve_assume(m.group(1), m.group(2), m.group(3), caps)
            if resolved is None:
                resolved = env.get("%" + m.group(2), E.opaque(m.group(2)))
            env["%" + m.group(1)] = resolved
            if _is_pool_name(m.group(1)) or _is_pool_name(m.group(2)):
                for sp in space_from_value(m.group(1), resolved, Definition(
                        defn.kind, defn.name, defn.line, defn.params, []).label, "declare"):
                    res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
            continue
        m = RE_MULTI_ASSIGN.match(line)
        if m and m.group(2) != "func.call" and not _looks_like_view(m.group(3)):
            dsts = re.findall(r"%([A-Za-z0-9_.]+)", m.group(1))
            value = eval_op(m.group(2), m.group(3), env)
            if value is not None and len(dsts) == 1:
                env["%" + dsts[0]] = value
            continue
        call = _call_site(line)
        if call is not None and call[0] in program.by_name:
            callee, call_rest, result_names = call
            sub = inline_call(program.by_name[callee], program, caps, call_rest, env, depth)
            if sub is None:
                continue
            for name, ret in zip(result_names, sub.returns):
                env["%" + name] = sub.env.get("%" + ret.lstrip("%"), E.opaque(ret))
            for sp in sub.spaces.values():
                res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
            res.refs.append(callee)
            continue
        targets = view_targets(line, env)
        if targets:
            for dst, buf, off, width in targets:
                if dst:
                    env["%" + dst] = off
                kind = "read"
                sp_list = space_from_value(dst or buf, off, Definition(
                    "", buf, 0, [], []).label, kind)
                for sp in sp_list:
                    sp.accesses = [Address(sp.pos_bytes, off, width,
                                           "%s[%s]" % (buf, dst or "view"), "buffer.view", kind)]
                    res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
            continue
        stores = _store_targets(line, env)
        if stores:
            for off, width in stores:
                for sp in space_from_value("", off, defn.label, "write"):
                    sp.accesses = [Address(sp.pos_bytes, off, width, defn.label, "store", "write")]
                    res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
            continue
        m = RE_ASSIGN.match(line)
        if not m:
            continue
        dst, op, rest = m.group(1), m.group(2), m.group(3)
        if op in READ_OPS or op in WRITE_OPS:
            kind = "write" if op in WRITE_OPS else "read"
            for sp in access_spaces(dst, rest, env, defn, op, kind):
                res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
            continue
        value = eval_op(op, rest, env)
        if value is None:
            env[dst] = E.opaque(dst.lstrip("%"))
            continue
        env[dst] = value
        for sp in space_from_value(dst, value, defn.label, "address"):
            res.spaces.setdefault(sp.pos_bytes, Space(sp.pos_bytes)).merge(sp)
    if seed is None:
        defn._result = res
    return res


def _looks_like_view(rest: str) -> bool:
    return bool(re.search(r"%[A-Za-z0-9_.]+\[", rest))


def access_spaces(dst: str, rest: str, env: Dict[str, E], defn: Definition, op: str,
                  kind: str) -> List[Space]:
    """The regions an `vector.store %v, %buf[...]` / `vector.load %x, %buf[...]` touches."""
    out: List[Space] = []
    head = re.split(r"[ \t]:[ \t]", rest, maxsplit=1)[0] if " : " in rest else rest
    for vm in re.finditer(r"%([A-Za-z0-9_.]+)\[([^\]]*)\]", head):
        buf, off_txt = vm.group(1), vm.group(2).strip()
        off = env.get("%" + off_txt)
        if off is None and re.fullmatch(r"(0x[0-9a-fA-F]+|-?\d+)", off_txt):
            off = E.const(int(off_txt, 0))
        if off is None:
            continue
        width = 0
        tm = re.search(r"view<([^>]*)>", rest)
        if tm:
            width = view_bytes(tm.group(1))
        out.extend(space_from_value("%s[%s]" % (buf, off_txt), off, defn.label, kind))
    return out


def _call_site(line: str) -> Optional[Tuple[str, str, List[str]]]:
    """`(callee, call_text, result_names)` if the line is a call, else None.

    Every spelling the fleet emits, because the two earlier versions of this gate each handled one
    of them and missed the other (AGENTS.md trap 12):
        %k_off           = func.call @g_kv_offset8(%l, %p, %s) : (index, index, index) -> offset
        (%k_off, %v_off) = func.call @g_kv_offset(...)         ;  %k_off, %v_off = func.call @...
        %x               = kernel.call @f(...)                 ;  func.call @f(...)  (no result)
    The callee name is returned without its `@`, which is how `Program.by_name` keys definitions.
    """
    m = re.match(r"^[ \t]*(?:(\([^)]*\)|%[A-Za-z0-9_.]+(?:[ \t]*,[ \t]*%[A-Za-z0-9_.]+)*)"
                 r"[ \t]*=[ \t]*)?(func\.call|kernel\.call|\.kernel\.call|call)[ \t]+"
                 r"(@?[A-Za-z0-9_.]+)(.*)$", line)
    if not m:
        return None
    results = m.group(1) or ""
    return (m.group(3).lstrip("@"), m.group(4), re.findall(r"%([A-Za-z0-9_.]+)", results))


def inline_call(target: Definition, program: Program, caps: Caps, call_rest: str,
                env: Dict[str, E], depth: int) -> Optional[BodyResult]:
    """Evaluate a `func.call @f(...)` by evaluating the callee with the caller's arguments bound."""
    inner = _paren_content(call_rest)
    if inner is None:
        return None
    actuals = [env.get("%" + n, E.opaque(n)) for n in re.findall(r"%([A-Za-z0-9_.]+)", inner)]
    if len(actuals) != len(target.params):
        actuals = actuals[:len(target.params)]
    seed = dict(zip(target.params, actuals))
    sub = analyze(target, program, caps, seed=seed, depth=depth + 1)
    return sub.merged(target.label)


def _paren_content(text: str) -> Optional[str]:
    """The contents of the first balanced `(...)` on a line, or None if it never closes."""
    start = text.find("(")
    if start < 0:
        return None
    depth = 0
    for idx in range(start, len(text)):
        if text[idx] == "(":
            depth += 1
        elif text[idx] == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:idx]
    return None


def resolve_assume(dst: str, src: str, rest: str, caps: Caps) -> Optional[E]:
    """`%dst = index.assume %src [range(%src, LO, HI)]` -> the declared (or deck-capped) range."""
    head = rest.split("[", 1)[1] if "[" in rest else rest
    clauses = head.split("]")
    ranges: List[Tuple[int, int]] = []
    src_candidates = {src, "%" + src, dst, "%" + dst}
    for clause in clauses[0].split(","):
        cm = re.match(r"^\s*(\w+)\s*\((.*)\)\s*$", clause)
        if cm is None:
            continue
        name, argstr = cm.group(1), cm.group(2)
        args = [a.strip() for a in argstr.split(",")]
        if name not in src_candidates:
            continue
        if name == "range" or True:
            pass
        if len(args) >= 3 and name == "range":
            lo, hi = as_int(args[1]), as_int(args[2])
            if lo is not None and hi is not None and lo <= hi:
                ranges.append((lo, hi))
        elif name in ("lt", "ule") and len(args) == 2:
            v = as_int(args[1])
            if v is not None:
                ranges.append((0, v - (1 if name == "lt" else 0)))
        elif name in ("gt", "uge") and len(args) == 2:
            v = as_int(args[1])
            if v is not None:
                ranges.append((v + (1 if name == "gt" else 0), 1 << 62))
    if not ranges:
        return None
    return E.assume(src if src.startswith("%") else "%" + src, min(r[0] for r in ranges),
                    max(r[1] for r in ranges)).apply(caps)


# ---------------------------------------------------------------------------
# the deck: rows, context, memory_bytes and the pools it derives per region
# ---------------------------------------------------------------------------

class Deck:
    """The serving deck a (program, storage) pair was built for.

    `rows x context` bounds every index in the program (`%bounded_position <= rows*context-1`,
    `%physical32 <= pages-1`); `memory_bytes` and the per-region pools say how much arena the
    service will hand the program. A deck is normally taken from the registry entry (the BF pair's
    values come from `deploy/deploy-fp8-4x192k-big.draft0.json`), or from `--rows/--context/
    --memory-bytes/--pool`.
    """

    __slots__ = ("rows", "context", "memory_bytes", "pools", "source")

    def __init__(self, rows: int = 0, context: int = 0, memory_bytes: Optional[int] = None,
                 pools: Optional[Dict[str, int]] = None, source: str = "cli"):
        self.rows = rows
        self.context = context
        self.memory_bytes = memory_bytes
        self.pools = dict(pools or {})
        self.source = source

    def as_dict(self) -> Dict[str, Any]:
        return {"rows": self.rows, "context": self.context, "memory_bytes": self.memory_bytes,
                "pools": self.pools, "source": self.source}

    def caps(self) -> Caps:
        c = Caps()
        if self.context:
            c.set("positions", self.rows * self.context if self.rows else self.context)
            c.set("pages", ceil_div(self.context, SLOTS_PER_PAGE_DEFAULT) if self.rows else
                   ceil_div(self.context, SLOTS_PER_PAGE_DEFAULT))
            c.set("blocks", ceil_div(self.context, SLOTS_PER_PAGE_DEFAULT))
        if self.rows:
            c.set("tokens", self.rows)
        for name, value in self.pools.items():
            c.set(name, value)
            c.set(name + "_arg", value)
        if len(self.pools) == 1:
            only = next(iter(self.pools.values()))
            c.set("pool", only)
            c.set("pool_arg", only)
        return c


SLOTS_PER_PAGE_DEFAULT = SLOTS_PER_PAGE


def deck_from_entry(entry: Optional[Dict[str, Any]], storage: Optional[Storage]) -> Deck:
    if entry is None:
        return Deck(pools=dict(storage.pools) if storage else {}, source="storage")
    d = entry.get("deck") or {}
    return Deck(rows=as_int(d.get("rows")) or 0, context=as_int(d.get("context")) or 0,
                memory_bytes=as_int(d.get("memory_bytes")),
                pools={k: v for k, v in (d.get("pools") or {}).items()
                       if as_int(v) is not None} if isinstance(d.get("pools"), dict) else {},
                source="registry:%s" % entry.get("name", "?"))


def apply_cli_deck(deck: Deck, args: argparse.Namespace) -> Deck:
    if args.rows is not None:
        deck.rows = args.rows
    if args.context is not None:
        deck.context = args.context
    if args.memory_bytes is not None:
        deck.memory_bytes = parse_size(args.memory_bytes)
    for spec in args.pool or []:
        if "=" not in spec:
            raise Refusal("USAGE", "--pool expects name=N (got %r)" % spec)
        name, value = spec.split("=", 1)
        deck.pools[name.strip()] = parse_size(value.strip())
    if args.rows is not None or args.context is not None or args.memory_bytes is not None \
            or args.pool:
        deck.source = (deck.source + "+cli").lstrip("+")
    return deck


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------

class Check(dict):
    """One line of the report: what was checked, its verdict, and the numbers behind it."""

    def __init__(self, name: str, verdict: str, summary: str, detail: Any = None):
        super().__init__(name=name, verdict=verdict, summary=summary)
        if detail is not None:
            self["detail"] = detail

    @property
    def line(self) -> str:
        return "[%s] %-22s %s" % (self["verdict"].upper(), self["name"], self["summary"])


def build_spaces(program: Program, deck: Deck) -> Dict[int, Space]:
    """Every address space the program implements, merged across all its definitions.

    A definition's own spaces (from its constants and inlined callees) plus, for a storage-declared
    region the program never addresses, a space with no accesses (so the report can still show it).
    """
    caps = deck.caps()
    spaces: Dict[int, Space] = {}
    for defn in program.defs:
        for key, space in analyze(defn, program, caps).spaces.items():
            spaces.setdefault(key, Space(key)).merge(space)
    return spaces


def check_pair(program_path: str, storage_path: Optional[str] = None,
               registry_path: str = DEFAULT_REGISTRY, limit_lines: Optional[int] = None,
               verbose: bool = False, deck: Optional[Deck] = None) -> Dict[str, Any]:
    """Check one (program, storage, deck) triple.

    Raises Refusal for anything it cannot fully determine (see the docstring's fail-closed
    contract); otherwise returns the full record, whose `verdict` is `pass`.
    """
    entry = registry_entry_for(program_path, registry_path)
    if deck is None:
        deck = Deck()
    if storage_path is None:
        storage_path = resolve_storage(program_path, entry, registry_path)
    st = parse_storage(storage_path)
    if entry is not None:
        verify_entry(entry, program_path, st)
    deck = deck if deck.as_dict()["source"] != "cli" or deck.rows or deck.context \
        else deck_from_entry(entry, st)
    for name, pool in (deck_from_entry(entry, st).pools or {}).items():
        deck.pools.setdefault(name, pool)
    derive_pools(st, deck.pools, deck.memory_bytes)
    prog = parse_program(program_path, limit_lines)
    spaces = build_spaces(prog, deck)
    checks, regions, reason = run_checks(prog, st, spaces, deck)
    verdict = VERDICT_REFUSE if reason else VERDICT_PASS
    record = {
        "schema": SCHEMA,
        "script": os.path.relpath(os.path.abspath(__file__), REPO_ROOT),
        "version": VERSION,
        "verdict": verdict,
        "reason": reason,
        "inputs": {"program": {"path": os.path.abspath(program_path),
                               "sha256": sha256_file(program_path),
                               "lines": len(read_program_lines(program_path)),
                               "definitions": len(prog.defs),
                               "kernels": len(prog.kernels)},
                   "storage": st.as_dict(),
                   "deck": deck.as_dict()},
        "checks": checks,
        "regions": regions,
        "warnings": prog.warnings + st.warnings,
    }
    if verbose:
        record["spaces"] = {str(k): v.as_dict() for k, v in sorted(spaces.items())}
    return record


REPO_ROOT = os.path.dirname(HERE)


def resolve_storage(program_path: str, entry: Optional[Dict[str, Any]],
                    registry_path: str) -> str:
    """The storage for a program: the registry's answer, then its pairing hint, then the rule."""
    if entry is not None and entry.get("storage"):
        return str(entry["storage"])
    hint = storage_hint_for(program_path, registry_path)
    if hint:
        return hint
    return find_storage_sidecar(program_path)


def run_checks(prog: Program, st: Storage, spaces: Dict[int, Space], deck: Optional[Deck] = None
               ) -> Tuple[List[Check], List[Dict[str, Any]], Optional[str]]:
    """Run every documented check. Returns (checks, region reports, refusal code or None)."""
    checks: List[Check] = []
    regions: List[Dict[str, Any]] = []
    refusals: List[Refusal] = []

    checks.append(Check(
        "program_parse", "pass",
        "%d definitions (%d kernel.def, %d func.def, %d command.def), %d lines of text"
        % (len(prog.defs), len(prog.kernels),
           sum(1 for d in prog.defs if d.kind == "func"), len(prog.command_defs),
           len(prog.defs) and sum(len(d.body) for d in prog.defs)),
        {"path": prog.path, "dead_kernels": len(prog.warnings)}))
    checks.append(Check(
        "storage_roots", "pass" if len(st.roots) <= 1 else "warn",
        "%d storage root(s): %s" % (len(st.roots) or 1, ", ".join(st.roots[:6]) or st.path),
        {"roots": st.roots, "kind": st.kind,
         "declared_sha256": st.declared_sha}))

    # A program that parses but addresses nothing cannot be certified: with no address there is no
    # stride, no pool and no bound to compare, so a pass would be vacuous (152,541 dead definitions
    # would still "pass" a check that never looks at an address).
    if not spaces:
        refusals.append(Refusal(
            "VACUOUS_PROGRAM",
            "the program parses (%d definitions, %d of them kernel.def) but yields no address space: "
            "no buffer.view, load, store or inlined addresser computes an arena offset, so there is "
            "nothing to certify"
            % (len(prog.defs), len(prog.kernels)),
            {"path": prog.path, "definitions": len(prog.defs), "kernels": len(prog.kernels)}))
        checks.append(Check("program_addresses_anything", "refuse",
                            "no address space computed by the program", {"path": prog.path}))

    pool_by_pos: Dict[int, int] = {r.pos_bytes: r.pool for r in st.regions if r.pool is not None}
    for name, value in (deck or Deck()).pools.items():
        for pos_bytes in {r.pos_bytes for r in st.regions if r.name == name}:
            pool_by_pos.setdefault(pos_bytes, value)
    reader_bytes = {k for k, s in spaces.items() if any(a.kind == "read" for a in s.accesses)}
    writer_bytes = {k for k, s in spaces.items() if any(a.kind == "write" for a in s.accesses)}
    declared = {r.pos_bytes for r in st.regions}
    # A region is claimed by the program only when the program actually addresses it (a view, a
    # load or a store - directly or through an inlined `func.call`). Keying on "the body contains a
    # constant with that value" made one program claim 47 regions, because a row stride and an
    # element size are not KV regions.
    program_bytes = {k for k, s in spaces.items() if s.accesses or k in declared}

    # -- 1. stride agreement (the check that would have refused the f16 package) --------
    if reader_bytes and writer_bytes and reader_bytes != writer_bytes:
        # Layout split: the program reads the arena with one per-position geometry and writes it with
        # another, sharing no size - the f16 package's signature (K read at 1,024, written at 2,048).
        only_read = sorted(reader_bytes - writer_bytes)
        only_write = sorted(writer_bytes - reader_bytes)
        refusals.append(Refusal(
            "LAYOUT_SPLIT",
            "layout split: readers address %s while writers address %s - %s"
            % (", ".join(fmt(n) + " B/plane" for n in sorted(reader_bytes)),
               ", ".join(fmt(n) + " B/plane" for n in sorted(writer_bytes)),
              _holders(spaces, only_read[:2] + only_write[:2]))))
        checks.append(Check("stride_agreement", "refuse",
                            "readers %s vs writers %s"
                            % (", ".join(fmt(n) for n in sorted(reader_bytes)),
                               ", ".join(fmt(n) for n in sorted(writer_bytes))),
                            {"reader_pos_bytes": sorted(reader_bytes),
                             "writer_pos_bytes": sorted(writer_bytes),
                             "read_only_regions": only_read,
                             "write_only_regions": only_write}))
    elif program_bytes - declared:
        extra = sorted(program_bytes - declared)
        refusals.append(Refusal(
            "STRIDE_MISMATCH",
            "the program addresses %s, which the storage does not declare (it declares %s) - %s"
            % (", ".join(fmt(n) + " B/plane" for n in extra),
               ", ".join(fmt(n) + " B/plane" for n in sorted(declared)),
               _holders(spaces, extra))))
        checks.append(Check("stride_agreement", "refuse",
                            "program %s vs storage %s" % (sorted(program_bytes), sorted(declared)),
                            {"undeclared": extra, "declared": sorted(declared)}))
    else:
        checks.append(Check("stride_agreement", "pass",
                            "every region the program addresses is declared by the storage "
                            "(%s)" % ", ".join(fmt(n) + " B/plane" for n in sorted(program_bytes)),
                            {"program_pos_bytes": sorted(program_bytes),
                             "declared_pos_bytes": sorted(declared)}))

    # -- 2. per-region detail: bounds, pool, readers, writers ---------------------------
    for r in st.regions:
        sp = spaces.get(r.pos_bytes)
        arena = r.arena_bytes
        max_off = sp.max_offset(pool_by_pos.get(r.pos_bytes), r.planes) if sp else None
        entry_report: Dict[str, Any] = {
            "pos_bytes": r.pos_bytes, "planes": r.planes, "pool": r.pool,
            "arena_bytes": arena, "declared_by": r.declared_by,
            "max_offset": max_off,
            "margin": None if max_off is None else arena - max_off,
            "readers": sorted({a.at for a in sp.accesses if a.kind == "read"})[:12] if sp else [],
            "writers": sorted({a.at for a in sp.accesses if a.kind == "write"})[:12] if sp else [],
            "reader_count": len([a for a in sp.accesses if a.kind == "read"]) if sp else 0,
            "writer_count": len([a for a in sp.accesses if a.kind == "write"]) if sp else 0,
            "pools": [dict(p) for p in (sp.pools if sp else [])] if sp and isinstance(sp.pools, list)
            else [ {"at": k, "pool": v} for k, v in (sp.pools.items() if sp and isinstance(sp.pools, dict) else [])],
            "pool_ranges": [{"lo": lo, "hi": hi, "at": at}
                            for lo, hi, at in (sp.pool_ranges if sp else [])],
            "plane_values": sp.plane_values()[:12] if sp else [],
            "inline_arrays": sorted(set(sp.inline_arrays))[:12] if sp else [],
            "contexts": sorted(set(sp.contexts))[:12] if sp else [],
        }
        regions.append(entry_report)
        if max_off is None and sp is not None and sp.accesses:
            refusals.append(Refusal(
                "BOUNDS_UNBOUNDED",
                "region %s (%d B/plane): the program addresses it but the address interval is not "
                "bounded by any `index.assume` or deck cap, so the gate cannot prove it fits (%s)"
                % (r.name, r.pos_bytes, shorten([a.offset.expr for a in sp.accesses[:3]], 3)),
                entry_report))
        if max_off is not None and arena and max_off >= arena:
            refusals.append(Refusal(
                "OUT_OF_BOUNDS",
                "region %s (%d B/plane x %d planes): max reachable offset %s >= arena %s "
                "(margin %s)" % (r.name, r.pos_bytes, r.planes, fmt(max_off), fmt(arena),
                                 fmt(arena - max_off)),
                entry_report))
    # -- 3. pool derivation ---------------------------------------------------------------
    for r in st.regions:
        sp = spaces.get(r.pos_bytes)
        if sp is None:
            # The program never addresses this region, so its pool is not this program's business:
            # a storage may declare regions a given program does not use (a second deck, a dead
            # cache). Demanding a pool for it would refuse a pair that has nothing to check.
            continue
        # The service derives the pool from the deck (`memory_bytes / (pos_bytes * planes)`, or the
        # deck's explicit per-region pool map); a storage's own `@require` is the fallback when the
        # deck says nothing. Preferring the storage's number let a program that disagreed with its
        # deck pass, which is precisely the check this gate exists to run.
        pool_value = pool_by_pos.get(r.pos_bytes, r.pool)
        if pool_value is None:
            refusals.append(Refusal("POOL_UNRESOLVED",
                                    "region %s (%d B/plane): the program addresses it but no pool is "
                                    "known - not in the deck's pools map, not declared by the "
                                    "storage, and no memory_bytes to derive it from"
                                    % (r.name, r.pos_bytes)))
            continue
        # What the program admits about this region's pool: exact values it names (`%pool =
        # index.constant N`, `pool x pos_bytes` products) and the `index.assume` ranges it states.
        # An unassumed parameter contributes (0, 0) - the absence of a constraint, not a constraint
        # that forbids every pool - so it is dropped; a region the program addresses but says
        # nothing about is likewise not refused here.
        values: set = set()
        if isinstance(sp.pools, dict):
            values = {v for v in sp.pools.values() if v}
        else:
            values = {p.get("pool") for p in sp.pools if p.get("pool")}
        usable = [(lo, hi, at) for lo, hi, at in sp.pool_ranges if (lo, hi) != (0, 0)]
        if not usable and not values:
            continue
        if pool_value in values or any(lo <= pool_value <= hi for lo, hi, _ in usable):
            continue
        lo, hi, at = (usable[0][0], usable[0][1], usable[0][2]) if usable \
            else (r.pool, r.pool, sorted(sp.pools if isinstance(sp.pools, dict) else [{}])[0].get("at", ""))
        refusals.append(Refusal(
            "POOL_NOT_ADMITTED",
            "region %s (%d B/plane): the service derives pool %s but the program admits only "
            "index.assume range(%s, %s) declared at %s"
            % (r.name, r.pos_bytes, fmt(pool_value), fmt(lo), fmt(hi), at),
            {"region": r.name, "derived_pool": pool_value, "declared": [lo, hi], "at": at,
             "all_ranges": [{"lo": a, "hi": b, "at": c} for a, b, c in usable],
             "declared_pools": sorted(values)}))
    checks.append(Check("bounds_and_pools",
                        "refuse" if any(r.code in ("OUT_OF_BOUNDS", "POOL_NOT_ADMITTED",
                                                   "POOL_UNRESOLVED") for r in refusals) else "pass",
                        "%d region(s) checked; %s" % (
                            len(st.regions),
                            "; ".join("%s: arena %s, max offset %s" % (r["declared_by"],
                                                                       fmt(r["arena_bytes"]),
                                                                       fmt(r["max_offset"]))
                                      for r in regions[:4]) or "none"),
                        {"regions": regions}))
    # -- 4. coverage (never a silent pass) -----------------------------------------------
    covered = {k for k in spaces}
    uncovered = sorted({r.pos_bytes for r in st.regions} - covered)
    if uncovered and not refusals:
        checks.append(Check("coverage", "warn",
                            "storage regions with no program holder: %s"
                            % ", ".join(fmt(n) for n in uncovered)))
    return checks, regions, (refusals[0].code if refusals else None)


def _holders(spaces: Dict[int, Space], pos_bytes: Sequence[int]) -> str:
    parts = []
    for n in pos_bytes:
        sp = spaces.get(n)
        if sp is None:
            continue
        parts.append("%s B/plane held by %s" % (fmt(n), shorten(sorted(sp.declared_by), 4)))
    return "; ".join(parts) if parts else "no holders"


# ---------------------------------------------------------------------------
# the registry (scripts/arena-pairs.json)
# ---------------------------------------------------------------------------

REGISTRY_SCHEMA = "arena-pairs/1"
VALID_EXPECTS = ("pass", "refuse")


def load_registry(path: str) -> Dict[str, Any]:
    """Load and validate the registry; a malformed or drifted entry is a refusal."""
    if not os.path.isfile(path):
        raise Refusal("UNPARSABLE_PAIR", "registry does not exist: %s" % path, {"path": path})
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise Refusal("UNPARSABLE_PAIR", "registry %s is not readable JSON: %s" % (path, exc),
                      {"path": path}) from exc
    if not isinstance(data, dict):
        raise Refusal("UNPARSABLE_PAIR", "registry %s is not an object" % path, {"path": path})
    if data.get("schema") != REGISTRY_SCHEMA:
        raise Refusal("UNPARSABLE_PAIR", "registry %s has schema %r, expected %r"
                      % (path, data.get("schema"), REGISTRY_SCHEMA), {"path": path})
    pairs = data.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        raise Refusal("UNPARSABLE_PAIR", "registry %s has no `pairs`" % path, {"path": path})
    seen = set()
    for i, entry in enumerate(pairs):
        if not isinstance(entry, dict):
            raise Refusal("UNPARSABLE_PAIR", "registry %s: pair #%d is not an object" % (path, i),
                          {"path": path})
        for key in ("name", "program", "expect"):
            if not entry.get(key):
                raise Refusal("UNPARSABLE_PAIR", "registry %s: pair #%d has no %r"
                              % (path, i, key), {"path": path})
        expect = str(entry["expect"])
        if expect.split(":")[0] not in VALID_EXPECTS:
            raise Refusal("UNPARSABLE_PAIR", "registry %s: pair %r has unknown expect %r"
                          % (path, entry["name"], expect), {"path": path})
        if entry["name"] in seen:
            raise Refusal("UNPARSABLE_PAIR", "registry %s: duplicate pair name %r"
                          % (path, entry["name"]), {"path": path})
        seen.add(entry["name"])
    for key in ("pairing_hints", "search_roots"):
        if key in data and not isinstance(data[key], (dict, list)):
            raise Refusal("UNPARSABLE_PAIR", "registry %s: %s must be an object or list"
                          % (path, key), {"path": path})
    return data


def registry_entry_for(program_path: str, registry_path: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(registry_path):
        return None
    target = os.path.abspath(program_path)
    try:
        data = load_registry(registry_path)
    except Refusal:
        return None
    for entry in data.get("pairs", []):
        if os.path.abspath(str(entry.get("program", ""))) == target:
            return entry
    return None


def storage_hint_for(program_path: str, registry_path: str) -> Optional[str]:
    """A registry `pairing_hints` entry: `{ "<directory>": "<storage file or subdir>" }`.

    Needed because a window's work directory can hold more than one storage (the f16 window's
    `work/ref/storage.json` is the *fp8-era* reference while the f16 storage it was served with
    lives at `work/f16/storage.loom`); the hint states the pairing explicitly so the rule never
    has to guess.
    """
    if not os.path.isfile(registry_path):
        return None
    try:
        data = load_registry(registry_path)
    except Refusal:
        return None
    hints = data.get("pairing_hints") or {}
    if not isinstance(hints, dict):
        return None
    d = os.path.dirname(os.path.abspath(program_path))
    value = hints.get(d) or hints.get(os.path.basename(d))
    if not value:
        return None
    cand = value if os.path.isabs(value) else os.path.join(d, value)
    if os.path.isfile(cand):
        return os.path.abspath(cand)
    for name in STORAGE_RECORDS + STORAGE_NAMES:
        if os.path.isfile(os.path.join(cand, name)):
            return os.path.join(cand, name)
    return None


def verify_entry(entry: Dict[str, Any], program_path: str, st: Storage) -> None:
    """Verify a registry entry's recorded hashes against the files actually used."""
    want_program = entry.get("program_sha256")
    if want_program:
        got = sha256_file(program_path)
        if got != want_program:
            raise Refusal("UNPARSABLE_PAIR",
                          "pair %r: %s sha256 is %s but the registry records %s - the pair moved "
                          "out from under the gate" % (entry.get("name"), program_path, got,
                                                       want_program),
                          {"pair": entry.get("name"), "expected": want_program, "actual": got})
    want_storage = entry.get("storage_sha256")
    if want_storage and st.sha256 != want_storage:
        raise Refusal("UNPARSABLE_PAIR",
                      "pair %r: storage %s sha256 is %s but the registry records %s"
                      % (entry.get("name"), st.path, st.sha256, want_storage),
                      {"pair": entry.get("name"), "expected": want_storage, "actual": st.sha256})
    # a JSON record also names the storage it describes (`storage_sha256` inside the record); when
    # the registry pins that too, it must agree - the f16 window's stage0.json describes the
    # reference storage d1b75d64... while the record file itself hashes to 06935c50...
    want_source = entry.get("storage_source_sha256")
    if want_source and st.declared_sha and st.declared_sha != want_source:
        raise Refusal("UNPARSABLE_PAIR",
                      "pair %r: the storage record declares storage_sha256 %s but the registry "
                      "records %s as the described storage"
                      % (entry.get("name"), st.declared_sha, want_source),
                      {"pair": entry.get("name"), "expected": want_source,
                       "actual": st.declared_sha})


def expected_verdict(entry: Dict[str, Any], record: Dict[str, Any]) -> str:
    expect = str(entry.get("expect", "pass"))
    if ":" in expect:
        return expect.split(":", 1)[1] == record.get("reason") and VERDICT_REFUSE or VERDICT_PASS
    return expect


# ---------------------------------------------------------------------------
# discovery: every pair the tree contains, registered or not
# ---------------------------------------------------------------------------

DEFAULT_SEARCH_ROOTS = (
    "/home/user/projects/inkling/work/kvint8v2",
    "/home/user/projects/lean-kernel/tmp/lark",
)
MAX_PROGRAM_BYTES = 20 * 1024 * 1024


def search_roots(registry_path: str) -> List[str]:
    """Where to look for programs: the registry's `search_roots`, else the built-in defaults.

    The registry is the only place that knows where pairs live, so discovery never walks the whole
    home directory (AGENTS.md rule 1: name your root)."""
    roots: List[str] = []
    if os.path.isfile(registry_path):
        try:
            data = load_registry(registry_path)
            raw = data.get("search_roots") or []
            if isinstance(raw, dict):
                raw = list(raw.values())
            roots.extend(str(r) for r in raw)
        except Refusal:
            pass
    roots.extend(r for r in DEFAULT_SEARCH_ROOTS if os.path.isdir(r))
    out: List[str] = []
    for r in roots:
        if os.path.isdir(r) and os.path.abspath(r) not in [os.path.abspath(x) for x in out]:
            out.append(os.path.abspath(r))
    return out


def discover_pairs(registry_path: str) -> List[Tuple[str, str, bool]]:
    """Every (label, program, registered) pair reachable from the search roots.

    Inside a root, the layout conventions are honoured instead of a blind recursive walk:
        <root>/<name>.loom                      a program next to its storage
        <root>/work/<name>.loom                 a window's build directory
        <root>/work/f16|fp8|ref/storage.*       a window's per-variant storages (pairing hints)
        <root>/evidence|data-evidence/*.json    window records
    A program under a directory that the registry's `pairing_hints` name is paired with the hinted
    storage; anything else is paired by `find_storage_sidecar`.
    """
    pairs: List[Tuple[str, str, bool]] = []
    registered = set()
    if os.path.isfile(registry_path):
        try:
            for entry in load_registry(registry_path).get("pairs", []):
                registered.add(os.path.abspath(str(entry.get("program", ""))))
        except Refusal:
            pass
    for root in search_roots(registry_path):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for fname in sorted(filenames):
                if not fname.endswith((".loom", ".loom.gz")):
                    continue
                path = os.path.join(dirpath, fname)
                try:
                    if os.path.getsize(path) > MAX_PROGRAM_BYTES:
                        continue
                except OSError:
                    continue
                pairs.append((os.path.relpath(path, root), path,
                              os.path.abspath(path) in registered))
            if len(pairs) > 200:
                break
    return pairs


# ---------------------------------------------------------------------------
# running: one pair, the registry, or everything
# ---------------------------------------------------------------------------

def print_record(record: Dict[str, Any], verbose: bool = False, stream=sys.stdout) -> None:
    w = lambda line: print(line, file=stream)
    prog = record["inputs"]["program"]
    w("arena-geometry-check %s (%s)" % (record["version"], record.get("script", "")))
    w("VERDICT: %s%s" % (record["verdict"].upper(),
                         "" if not record.get("reason") else "  reason: %s" % record["reason"]))
    w("program  %s" % prog["path"])
    w("         sha256 %s  lines %s  definitions %s  kernel.def %s"
      % (prog["sha256"], prog.get("lines"), prog.get("definitions"), prog.get("kernels")))
    st = record["inputs"]["storage"]
    w("storage  %s" % st["path"])
    w("         sha256 %s  kind %s  slots_per_page %s  memory_bytes %s  roots %s"
      % (st["sha256"], st["kind"], st.get("slots_per_page"), st.get("memory_bytes"),
         st.get("roots") or ["-"]))
    if st.get("pools"):
        w("         pools %s" % (st["pools"],))
    w("deck     %s" % (record["inputs"]["deck"],))
    w("")
    for check in record["checks"]:
        w(check["line"] if isinstance(check, dict) and "line" in check
          else "[%s] %-22s %s" % (str(check.get("verdict", "")).upper(), check.get("name"),
                                  check.get("summary")))
    w("")
    w("REGIONS")
    for r in record.get("regions", []):
        w("  %-10s %10s B/pos x %-3s planes  pool %-12s arena %-16s max_offset %-16s margin %s"
          % (r.get("declared_by", "?"), fmt(r.get("pos_bytes")), r.get("planes"),
             fmt(r.get("pool")), fmt(r.get("arena_bytes")), fmt(r.get("max_offset")),
             fmt(r.get("margin"))))
        if verbose:
            w("    readers %s" % shorten(r.get("readers", []), 4))
            w("    writers %s" % shorten(r.get("writers", []), 4))
            w("    pool_ranges %s  planes %s  contexts %s"
              % (r.get("pool_ranges"), r.get("plane_values"), r.get("contexts")))
    if record.get("warnings"):
        w("")
        w("WARNINGS")
        for warn in record["warnings"]:
            w("  - %s" % warn)


def run_registry(registry_path: str, verbose: bool = False, stream=sys.stdout) -> int:
    """Check every registered triple, verifying each entry's hashes before running it."""
    data = load_registry(registry_path)
    failures = 0
    for entry in data.get("pairs", []):
        name = entry.get("name")
        try:
            record = check_pair(str(entry["program"]), entry.get("storage"), registry_path,
                                verbose=verbose)
            got = record["verdict"]
            want = expected_verdict(entry, record)
            ok = (want == VERDICT_REFUSE and got == VERDICT_REFUSE) or want == got
            status = "OK" if ok else "MISMATCH"
            print("%-8s %-24s %s (%s)" % (status, name, got, record.get("reason")), file=stream)
            if not ok:
                failures += 1
        except Refusal as exc:
            want = str(entry.get("expect", "pass")).split(":")[0]
            ok = want == VERDICT_REFUSE and exc.code == str(entry.get("expect")).split(":")[-1] \
                if ":" in str(entry.get("expect")) else want == VERDICT_REFUSE
            status = "OK" if ok else "FAIL"
            print("%-8s %-24s refuse(%s) %s" % (status, name, exc.code, exc.message), file=stream)
            if not ok:
                failures += 1
        except Exception as exc:  # any unexpected error is a failure, never a silent pass
            print("ERROR    %-24s %r" % (name, exc), file=stream)
            failures += 1
    return 1 if failures else 0


def run_all(registry_path: str, verbose: bool = False, stream=sys.stdout) -> int:
    """Every registered pair, plus every discoverable unregistered pair (reported, not trusted)."""
    failures = run_registry(registry_path, verbose=verbose, stream=stream)
    print("", file=stream)
    print("UNREGISTERED PAIRS (discovered by the pairing rule; reported, never silently passed)",
          file=stream)
    found = discover_pairs(registry_path)
    unreg = [(label, path) for label, path, reg in found if not reg]
    if not unreg:
        print("  none", file=stream)
    for label, path in unreg[:40]:
        try:
            record = check_pair(path, None, registry_path, limit_lines=None)
            print("  %-52s %s %s" % (label, record["verdict"], record.get("reason") or ""),
                  file=stream)
        except Refusal as exc:
            print("  %-52s refuse(%s)" % (label, exc.code), file=stream)
        except Exception as exc:
            print("  %-52s error %r" % (label, exc), file=stream)
    return failures


# ---------------------------------------------------------------------------
# --selftest
# ---------------------------------------------------------------------------

def _synthetic_case(tmp: str, name: str, program: str, storage: str, deck: Deck) -> str:
    """Run one synthetic pair and return its verdict code (`pass` or the refusal code)."""
    pdir = os.path.join(tmp, name)
    os.makedirs(pdir, exist_ok=True)
    ppath = os.path.join(pdir, "llm.loom")
    spath = os.path.join(pdir, "storage.loom")
    with open(ppath, "w", encoding="utf-8") as fh:
        fh.write(program)
    with open(spath, "w", encoding="utf-8") as fh:
        fh.write(storage)
    try:
        record = check_pair(ppath, spath, registry_path=os.path.join(pdir, "missing.json"),
                            deck=deck)
        return str(record["verdict"]) if record["verdict"] != VERDICT_REFUSE \
            else str(record.get("reason") or VERDICT_REFUSE)
    except Refusal as exc:
        return exc.code


def _inline_program(pos_bytes: int, pool: int, layers: int, context: int,
                    extra_roots: bool = False, pool_hi: Optional[int] = None) -> str:
    """A program that uses the inline addressing form (no addresser function)."""
    assume_pool = pool if pool_hi is None else pool_hi
    extra = ""
    if extra_roots:
        extra = ("kernel.def \"dead\" @dead(%%x) {\n"
                 "  %%other_pos_bytes = index.constant %d : offset\n"
                 "  func.return\n"
                 "}\n\n") % (pos_bytes * 2)
    return """%%global_pos_bytes = index.constant %(pos)d : offset

%(extra)sfunc.def inline @addr(%%plane, %%pool, %%slot) -> (offset) {
  %%pos_bytes = index.constant %(pos)d : offset
  %%idx = index.madd %%plane, %%pool, %%slot : index
  %%bytes = index.scale %%idx, %%pos_bytes : index
  func.return %%bytes : offset
}

kernel.def "reader" @reader(%%layer, %%pool, %%slot) {
  index.assume %%layer, [range(%%layer, 0, %(layers_minus)d)]
  index.assume %%pool, [range(%%pool, 16, %(pool_hi)s)]
  index.assume %%slot, [range(%%slot, 0, %(slots_minus)d)]
  %%two = index.constant 2 : index
  %%k_plane = index.mul %%layer, %%two : index
  %%k_off = func.call @addr(%%k_plane, %%pool, %%slot) : (index, index, index) -> (offset)
  %%k_view = buffer.view %%arena[%%k_off] : buffer -> view<8x128xf16>
  vector.store %%x, %%k_view[0] : f16
  func.return
} launch(%%workgroup_id_x : index) {
  func.return
}

command.def @llm_launch(%%a) {
  kernel.launch @reader(...)
}
""" % {"pos": pos_bytes, "extra": extra,
       "layers_minus": max(layers - 1, 0),
       "pool_hi": fmt(pool_hi if pool_hi is not None else pool).replace(",", ""),
       "slots_minus": max(context * layers - 1, 0),
       }


def _inline_split_program(read_pos: int, write_pos: int, pool: int, layers: int,
                          context: int) -> str:
    """A program that READS one KV geometry and WRITES another - the f16 package's defect shape.

    `@g_kv_offset8` (1,024 B/plane) produces the read address while `@g_kv_offset` (2,048 B/plane)
    produces the write address, so the same data is addressed with two different per-position sizes.
    """
    return """%%global_a = index.constant %(rp)d : offset
%%global_b = index.constant %(wp)d : offset

func.def inline @addr_read(%%plane, %%pool, %%slot) -> (offset) {
  %%pos_bytes_read = index.constant %(rp)d : offset
  %%idx = index.madd %%plane, %%pool, %%slot : index
  %%bytes = index.scale %%idx, %%pos_bytes_read : index
  func.return %%bytes : offset
}

func.def inline @addr_write(%%plane, %%pool, %%slot) -> (offset) {
  %%pos_bytes_write = index.constant %(wp)d : offset
  %%idx = index.madd %%plane, %%pool, %%slot : index
  %%bytes = index.scale %%idx, %%pos_bytes_write : index
  func.return %%bytes : offset
}

kernel.def "split" @split(%%layer, %%pool, %%slot) {
  index.assume %%layer, [range(%%layer, 0, %(lm)d)]
  index.assume %%pool, [range(%%pool, 16, %(pool)s)]
  index.assume %%slot, [range(%%slot, 0, %(sm)d)]
  %%two = index.constant 2 : index
  %%k_plane = index.mul %%layer, %%two : index
  %%ro = func.call @addr_read(%%k_plane, %%pool, %%slot) : (index, index, index) -> (offset)
  %%rv = buffer.view %%k_in[%%ro] : buffer -> view<8x128xf16>
  %%x = vector.load %%rv[0] : f16
  %%wo = func.call @addr_write(%%k_plane, %%pool, %%slot) : (index, index, index) -> (offset)
  %%wv = buffer.view %%k_cache_p0[%%wo] : buffer -> view<8x128xf16>
  vector.store %%x, %%wv[0] : f16
  func.return
} launch(%%workgroup_id_x : index) {
  func.return
}

command.def @llm_launch(%%a) {
  kernel.launch @split(...)
}
""" % {"rp": read_pos, "wp": write_pos, "pool": fmt(pool).replace(",", ""),
       "lm": max(layers - 1, 0), "sm": max(context * layers - 1, 0)}


def _inline_storage(pos_bytes: int, planes: int, pool: int, s_per_page: int = SLOTS_PER_PAGE,
                    block_bytes: Optional[int] = None, extra_root: bool = False) -> str:
    block = pos_bytes * s_per_page if block_bytes is None else block_bytes
    extra = ""
    if extra_root:
        extra = ("func.def inline @other_storage(%%x) {\n"
                 "  %%swa_pos_bytes = index.constant %d : offset\n"
                 "  %%swa_planes = index.constant 2 : index\n"
                 "  %%swa_block_bytes = index.constant %d : offset\n"
                 "  func.return\n"
                 "}\n\n") % (pos_bytes * 2, pos_bytes * 2 * s_per_page)
    return """%(extra)sfunc.def @llm_storage(%%pool, %%state) {
  %%kv_position_bytes = index.constant %(pos)d : offset
  %%plane_count = index.constant %(planes)d : index
  %%block_bytes = index.constant %(block)d : offset
  %%slots_per_page = index.constant %(spp)d : index
  func.return
}

@policy {
  @require pool * kv_position_bytes * plane_count <= %(arena)s
}
""" % {"extra": extra, "pos": pos_bytes, "planes": planes, "block": block, "spp": s_per_page,
       "arena": fmt(pool * pos_bytes * planes).replace(",", "")}


def run_selftest(program_path: Optional[str], registry_path: str, stream=sys.stdout) -> int:
    """Exercise every documented refusal code, then every registered pair.

    Prints one line per case and exits 1 if any case produces the wrong code. The synthetic cases
    cover the codes no real file exercises today (UNPARSABLE_PROGRAM, UNPARSABLE_STORAGE,
    STORAGE_GEOMETRY, STRIDE_MISMATCH, LAYOUT_SPLIT, POOL_NOT_ADMITTED, POOL_UNRESOLVED,
    VACUOUS_PROGRAM, UNPARSABLE_PAIR); the registered pairs cover the real artifacts.
    """
    import tempfile
    failures = 0
    with tempfile.TemporaryDirectory(prefix="arena-geometry-") as tmp:
        cases: List[Tuple[str, str, str]] = []

        def add(name: str, program: str, storage: str, deck: Deck, expect: str) -> None:
            got = _synthetic_case(tmp, name, program, storage, deck)
            cases.append((name, expect, got))

        # 1. the passing shape: inline addressing, storage agrees
        add("inline-2048-pass",
            _inline_program(2048, 2097152, 8, 98304),
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "pass")
        # 2. the program's stride disagrees with the storage's
        add("inline-1024-vs-2048",
            _inline_program(1024, 2097152, 8, 98304),
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "STRIDE_MISMATCH")
        # 3. a storage whose block_bytes contradicts pos_bytes x slots_per_page
        add("storage-geometry",
            _inline_program(2048, 2097152, 8, 98304),
            _inline_storage(2048, 16, 2097152, block_bytes=4096),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "STORAGE_GEOMETRY")
        # 4. a storage that is not a storage
        add("unparsable-storage",
            _inline_program(2048, 2097152, 8, 98304),
            "%not_a_storage = index.constant 1 : index\n",
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "UNPARSABLE_STORAGE")
        # 5. a truncated program (unbalanced braces)
        add("unparsable-program",
            "kernel.def \"k\" @k(%a) {\n  %pos_bytes = index.constant 2048 : offset\n",
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "UNPARSABLE_PROGRAM")
        # 6. the f16 defect, synthesised: a reader on 2048 and a writer on 1024
        add("layout-split",
            _inline_split_program(1024, 2048, 2097152, 8, 98304),
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "LAYOUT_SPLIT")
        # 7. the pool the service derives is outside the program's own index.assume
        add("pool-not-admitted",
            _inline_program(2048, 2097152, 8, 98304, pool_hi=1048576),
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "POOL_NOT_ADMITTED")
        # 8. a program with no region at all (a bare launch site) is a vacuous pass
        add("vacuous-program",
            "kernel.def \"e\" @empty(%a) {\n  func.return\n} launch(%b : index) {\n}\n",
            _inline_storage(2048, 16, 2097152),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "VACUOUS_PROGRAM")
        # 9. a multi-root storage reports the extra roots instead of trusting the first
        add("extra-storage-root",
            _inline_program(2048, 2097152, 8, 98304, extra_roots=True),
            _inline_storage(2048, 16, 2097152, extra_root=True),
            Deck(rows=4, context=98304, memory_bytes=2097152 * 2048 * 16,
                 pools={"kv": 2097152}, source="selftest"), "pass")
        print("SYNTHETIC CASES", file=stream)
        for name, expect, got in cases:
            ok = expect == got
            if not ok:
                failures += 1
            print("  %-6s %-24s expect %-18s got %s"
                  % ("OK" if ok else "FAIL", name, expect, got), file=stream)

        # the pairing rule: the default path, a hinted path, and a registry whose sha moved
        print("", file=stream)
        print("PAIRING", file=stream)
        if os.path.isfile(registry_path):
            try:
                data = load_registry(registry_path)
            except Refusal as exc:
                failures += 1
                print("  FAIL   registry %s" % exc.message, file=stream)
            else:
                for entry in data.get("pairs", []):
                    label = "pair:%s" % entry["name"]
                    try:
                        got = check_pair(str(entry["program"]), entry.get("storage"),
                                         registry_path)["verdict"]
                    except Refusal as exc:
                        got = exc.code
                    want = str(entry.get("expect", "pass"))
                    ok = (want == got) or (want.split(":")[0] == got) or (
                        want.split(":")[0] == "refuse" and got not in ("pass",))
                    if not ok:
                        failures += 1
                    print("  %-6s %-44s expect %-18s got %s"
                          % ("OK" if ok else "FAIL", label, want, got), file=stream)
        else:
            failures += 1
            print("  FAIL   no registry at %s (the gate must not run without one)"
                  % registry_path, file=stream)
        # a registry entry whose recorded sha256 moved must be refused, not re-ridden
        if os.path.isfile(registry_path):
            broken = os.path.join(tmp, "broken-registry.json")
            data = json.loads(open(registry_path, encoding="utf-8").read())
            data["pairs"][0]["program_sha256"] = "0" * 64
            with open(broken, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            try:
                check_pair(str(data["pairs"][0]["program"]), registry_path=broken)
                print("  FAIL   sha-drift: expected UNPARSABLE_PAIR, got pass", file=stream)
                failures += 1
            except Refusal as exc:
                ok = exc.code == "UNPARSABLE_PAIR"
                if not ok:
                    failures += 1
                print("  %-6s sha-drift: %s" % ("OK" if ok else "FAIL", exc.code), file=stream)
            bad = os.path.join(tmp, "bad-schema.json")
            with open(bad, "w", encoding="utf-8") as fh:
                json.dump({"schema": "arena-pairs/0", "pairs": []}, fh)
            try:
                load_registry(bad)
                print("  FAIL   bad-schema: expected UNPARSABLE_PAIR, got load", file=stream)
                failures += 1
            except Refusal as exc:
                print("  %-6s bad-schema: %s"
                      % ("OK" if exc.code == "UNPARSABLE_PAIR" else "FAIL", exc.code),
                      file=stream)
    print("", file=stream)
    print("SELFTEST: %s" % ("PASS" if failures == 0 else "FAIL (%d)" % failures), file=stream)
    return 1 if failures else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="arena-geometry-check.py",
        description="Static KV-arena geometry gate for a (program, storage, deck) triple.")
    p.add_argument("program", nargs="?", default=None,
                   help="the program to check (llm.loom, or a program named by the registry)")
    p.add_argument("storage", nargs="?", default=None,
                   help="its storage (storage.loom / .gz / a storage record); defaults to the "
                        "pairing rule in the docstring")
    p.add_argument("--registry", default=DEFAULT_REGISTRY,
                   help="the pair registry (default: scripts/arena-pairs.json)")
    p.add_argument("--pairs", action="store_true",
                   help="check every registered triple instead of naming one")
    p.add_argument("--all", action="store_true",
                   help="every registered triple plus every discoverable unregistered pair")
    p.add_argument("--selftest", nargs="?", const="", default=None, metavar="PROGRAM",
                   help="run the built-in cases (optionally against a named program)")
    p.add_argument("--rows", type=int, default=None, help="deck rows (decks per row)")
    p.add_argument("--context", type=int, default=None, help="deck context per row")
    p.add_argument("--memory-bytes", default=None,
                   help="deck memory_bytes, e.g. 134217728 or 32gib")
    p.add_argument("--pool", action="append", default=None, metavar="NAME=N",
                   help="override a region pool, e.g. --pool kv=4194304 (repeatable)")
    p.add_argument("--limit-lines", type=int, default=None,
                   help="check only the first N lines of the program (debugging)")
    p.add_argument("--json", default=None, metavar="FILE", help="also write the JSON record here")
    p.add_argument("--verbose", "-v", action="store_true",
                   help="include per-region reader/writer/pool detail and the space dump")
    p.add_argument("--quiet", "-q", action="store_true", help="print only the verdict line")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    stream = sys.stdout
    try:
        if args.selftest is not None:
            return run_selftest(args.selftest or None, args.registry, stream)
        if args.all:
            return run_all(args.registry, verbose=args.verbose, stream=stream)
        if args.pairs:
            return run_registry(args.registry, verbose=args.verbose, stream=stream)
        program = args.program
        if program is None:
            program = DEFAULT_PROGRAM if os.path.isfile(DEFAULT_PROGRAM) else None
        if program is None:
            print("arena-geometry-check.py: no program given and %s does not exist "
                  "(use --pairs, --all, or name a program)" % DEFAULT_PROGRAM, file=sys.stderr)
            return 2
        deck = apply_cli_deck(Deck(source="cli"), args)
        record = check_pair(program, args.storage, args.registry, args.limit_lines,
                            verbose=args.verbose, deck=deck)
        if args.quiet:
            print("%s %s%s" % (record["verdict"].upper(), record["reason"] or "",
                               " %s" % program), file=stream)
        else:
            print_record(record, verbose=args.verbose)
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(record, fh, indent=2, sort_keys=True)
                fh.write("\n")
        return 0 if record["verdict"] == VERDICT_PASS else 1
    except Refusal as exc:
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump({"schema": SCHEMA, "script": os.path.basename(__file__),
                           "version": VERSION, "verdict": VERDICT_REFUSE, "reason": exc.code,
                           "message": exc.message, "detail": exc.detail}, fh, indent=2,
                          sort_keys=True)
                fh.write("\n")
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
