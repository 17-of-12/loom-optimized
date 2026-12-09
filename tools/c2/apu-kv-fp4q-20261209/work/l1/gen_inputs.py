#!/usr/bin/env python3
"""gen_inputs.py -- fixtures + bridge specs for the reduced-shape far chain (arm F).

    ./gen_inputs.py shapes                 --print the derived shape/size table
    ./gen_inputs.py gen OUT --preset P --hsaco-dir D [--kernel far_zero,far,ts2]
    ./gen_inputs.py gen OUT --preset P --hsaco-dir D --run   --also run + score

WHY THIS EXISTS. The far/near prefill port shipped with only `g_ink_far_zero` ever
executed on the emulator; the `far -> ts2 -> att` links never ran, and the reason was
partly that nobody could say, from the program alone, what a *correct* launch spec for
them looks like. Every number in a spec -- grid, block, the value of each index
argument, the size and element type of each buffer -- used to be typed by hand. Here
none of them are: everything is read out of the program.

HOW EACH PIECE IS DERIVED (and refused when it cannot be, never defaulted):

  signature   the argument list of each kernel comes from its own `} launch(...)` line
              (arm_f_small.llm:25216 far, :25800 far_zero, :25831 ts2). The spec cannot
              drift from what the code object expects.
  binding     the kernel's parameter names are not the caller's buffer names: the far
              kernel calls its attention output `%out`, the command that launches it
              calls it `%att`, and the rdna3 template that launches ts2 calls it `%a14`.
              `caller_map` follows the *invocation sites* (a `kernel.launch @sym(...)`
              in the command body, or a `template.apply<@T>(...)` whose body launches
              the kernel) and requires exact arity at every hop, so the mapping
              out -> att, q -> q, tiles -> flash_tiles, ... is read, not guessed.
  buffer size  the max over every `buffer.view <buf>[off] -> view<dims x type>` the
              caller and the kernel make of that buffer (with `off` and any `[...]`
              dynamic dimension constant-folded through the body's own integer ops), the
              `buffer.alloca<global> align(N) %size` the caller allocated for it, and
              the `command.parameter ... : view<NxT>` declaration. `rel_bias` is the
              case that needs the max: the command passes a quantized weight
              (`view<65536xi8>`) and the kernel views it as `view<1024x16xf32>` -- both
              65,536 B; a buffer with no derivable size at all is refused.
  index args  `tokens`, `context`, `pool` and `layer` are checked against the kernel's
              own `index.assume` constraints (`[range(%tokens_arg, 16, 8192),
              multiple_of(%tokens_arg, 16)]`, `[range(%context_arg, 16, 1048576)]`,
              `[range(%pool_arg, 16, 2147483584)]`); a value outside them is refused.
              `layer` comes from the reduced program's manifest (`derived.max_far_layer`).
  grid/block  from the kernel's own `kernel.launch.config workgroups(...)
              workgroup_size(...)` line, with the operands folded (far: workgroups
              (%tokens/16, 8, 1) x workgroup_size(768) -- the 768 lanes the port
              reported), so the launch shape is the authored one.
  arena       the plane size is derived twice -- from far's `%page_bytes = 16384 : offset`
              (a page holds 16 tokens, so one token's row in one plane is 1024 B) and
              from the widest fp8 view of %arena (ts2's `view<8x128xf8E4M3>` -> 1024 B)
              -- and the two must agree; a kernel may view *less* than a token row (far
              reads `view<8xf8E4M3>` rows), which is legal, a *wider* view is not. The
              arena's total size is (layer*2 + 2) * pool * plane_bytes, which is the same
              formula tools/c2/gen_checks.py uses (`narena = 2 * ctx * 1024`).

CONTENT. `make_arrays` generates every buffer exactly once and the specs, the staged
`.raw` files and oracle.py all use those same bytes, so what the emulator reads is what
the oracle expects, byte for byte. Float operands are seeded uniform(-1,1) cast to the
declared element type (for the arena, e4m3fn-encoded bytes -- see `fp8_e4m3_encode`).
`origins` is the documented 40-byte row record (word 4 = the page-map origin) plus the
identity page map; `tiles` is the documented tile list (word 0 = the count, then each
tile's start row). Buffers a kernel writes are *poisoned* rather than zeroed wherever
the kernel's own initialiser is not part of the contract, so an unwritten buffer shows
up as a mismatch instead of a false match.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PROGRAM = os.path.join(HERE, "arm_f_small.llm")
MANIFEST = os.path.join(HERE, "reduced_manifest.json")
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge"
QUAL_GUEST = os.environ.get("QUAL", "/home/austinsr/rocjitsu-venus") + "/guest"

KERNELS = ("far_zero", "far", "ts2", "kv_prep_store")
KERNEL_SYM = {"far_zero": "g_ink_far_zero",
              "far": "g_ink_attention_flash2_far",
              "ts2": "g_ink_attention_flash2_ts2",
              "kv_prep_store": "g_ink_kv_prep_store"}

# Canonical stage order for make_arrays' rng consumption. The writer was added in
# REPORT3; its k_in/v_in come from a SEPARATE rng (rng_kv) so the main rng stream --
# q, arena, r, rel_bias, sinks, gate, in this order -- is byte-identical to the stream
# REPORT2's fixture used (its far/ts2 shas must stay reproducible), and the writer's
# arena never consumes the main stream at a different position than far's did.
KIND_ORDER = ("far_zero", "far", "ts2", "kv_prep_store")
KV_IN_SEED_DELTA = 0xE717

ELEM_BYTES = {"f8E4M3": 1, "f8E5M2": 1, "f16": 2, "bf16": 2, "f32": 4, "i8": 1,
              "i16": 2, "i32": 4, "i64": 8}
NP_TYPE = {"f8E4M3": np.uint8, "f8E5M2": np.uint8, "f16": np.float16,
           "bf16": np.float16, "f32": np.float32, "i8": np.int8, "i16": np.int16,
           "i32": np.int32, "i64": np.int64}

# `command.def @llm_advance(%a0: index, ...)` / `template.def<@x> target(@rdna3)
# @x_rdna3(%g0: index, ...)` / `kernel.def export("sym") @sym(...)`.
RE_DEF = re.compile(
    # `func.def` is a scope kind too -- and it is the one that holds `@g_kv_offset*`,
    # so leaving it out meant parse_scopes never saw the arena addressers at all.
    r"^(command|template|kernel|procedure|func)\.def\b"
    r"(?:\s+(?:public|inline|private))?"   # command.def public / func.def inline
    r"\s*(?:<@([\w.]+)>)?"                     # template.def<@x> (no space)

    r"(?:\s+target\(@[\w]+\))?"            # target(@rdna3)
    r"(?:\s+export\(\"([\w.]+)\"\))?"      # kernel.def export("sym")
    r"(?:\s+@([\w.]+))?"                   # @sym / @x_rdna3
    r"\s*\(([^)]*)\)"                       # (the declared parameter list)
)
# `kernel.launch @sym[%g0](%a0, %a1, ...)` and `template.apply<@T>(%g0, %a0, ...)`
RE_INVOKE = re.compile(r"^\s*(kernel\.launch @([\w.]+)|template\.apply<@([\w.]+)>)"
                       r"(?:\[[^\]]*\])?\s*\(([^)]*)\)")
# `%x = buffer.alloca<global> align(256) %size : buffer`
RE_ALLOCA = re.compile(r"^\s*(%\w+) = buffer\.alloca<(\w+)> align\((\d+)\) (%\w+)"
                       r"(?: : offset)? : buffer$")
# `%x = command.parameter %y, "name" : view<65536xi8>`
RE_PARAM = re.compile(r"^\s*(%\w+) = command\.parameter %\w+, \"[^\"]*\" : view<([^>]+)>")
# `%x = buffer.view %buf[%off] : buffer -> view<8x128xf8E4M3>` (or with a layout)
RE_VIEW = re.compile(r"buffer\.view %(\w+)\[([^\]]*)\] : buffer -> view<([^>,]+)(?:,[^>]*)?>")
# `%x = <op> <operands>` for the constant folder
RE_ASSIGN = re.compile(r"^\s*(%\w+)\s*=\s*([a-z_][a-z0-9_.]*)\s+(.*?)(?:\s*:.*)?$")
# `%tokens_arg = index.assume %tokens_arg[...] : index` style constraints
RE_ASSUME = re.compile(r"%(\w+)\s*=\s*index\.assume\s+%(\w+)[^]]*\]"
                       r"?:?\s*index|^\s*(%\w+)\s*=\s*index\.assume")


def die(msg):
    sys.stderr.write("gen_inputs: REFUSE: %s\n" % msg)
    sys.exit(1)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# -------------------------------------------------------------- e4m3fn encoding

def fp8_e4m3_encode(x):
    """float32 -> the e4m3fn byte pattern (this numpy build has no float8 dtype).

    e4m3fn: bias 7, 4 exponent bits, 3 mantissa bits, max finite 448, smallest
    subnormal 2^-9. NOTE (REPORT3): this encoder has a carry bug -- when the mantissa
    rounds up to 16 it clamps to 15 instead of carrying into the exponent (1.9987
    encodes as 1.875, not 2.0; ~5% of values affected). The arena FIXTURE stream stays
    on this encoder so REPORT2's staged bytes remain reproducible -- the fixture only
    needs to be *random fp8 bytes*, which this still delivers. The DEVICE's fptrunc is
    true round-to-nearest (measured: the writer's K rows match fp8_e4m3_encode_rne
    1024/1024, this one 977/1024), so anything modelling device stores -- the oracle's
    writer model -- uses fp8_e4m3_encode_rne.
    """
    x = np.asarray(x, np.float64)
    sign = (x < 0)
    a = np.abs(x)
    nz = a > 0
    e = np.floor(np.log2(np.where(nz, a, 1.0)))
    sub = e < -6
    ec = np.clip(e, -6, 8).astype(np.int64)                  # unbiased exponent
    step = np.where(sub, 2.0 ** -9, np.ldexp(1.0, (ec - 3).astype(np.int32)))
    max_m = np.where(sub, 7, np.where(ec >= 8, 14, 15))      # 0x7e == 448 is the max
    m = np.maximum(np.minimum(np.round(a / step).astype(np.int64), max_m),
                   np.where(sub, 0, 8))                      # normals keep the hidden 1
    bits = np.where(sub, np.clip(m, 0, 7),
                    ((ec + 7) << 3) | (m - 8)).astype(np.uint8)
    bits = np.where(nz, bits, np.uint8(0))
    return np.where(sign, bits | np.uint8(0x80), bits).astype(np.uint8)


def fp8_e4m3_encode_rne(x, ties="even"):
    """float32 -> e4m3fn byte pattern, true round-to-nearest WITH mantissa carry.

    The device's vector.fptrunc-to-e4m3 (measured in REPORT3's writer runs: the K rows
    match this encoder byte-for-byte where fp8_e4m3_encode misses ~5% at binade
    boundaries). Nearest grid value, ties per `ties` ('even' = IEEE RNE, 'down'/'up'
    for the probe); values above 448 saturate to 0x7e (the device's overflow behaviour
    is untested -- no fixture value comes near it)."""
    x = np.asarray(x, np.float64)
    sign = np.signbit(x)
    a = np.abs(x)
    idx = np.searchsorted(_E4M3_POS_VALS, a, side="left")
    idx = np.clip(idx, 1, len(_E4M3_POS_VALS) - 1)
    lo, hi = idx - 1, idx
    vlo = _E4M3_POS_VALS[lo]
    vhi = _E4M3_POS_VALS[hi]
    dlo, dhi = a - vlo, vhi - a
    take_hi = dhi < dlo
    if ties == "even":
        mid = (dlo == dhi)
        take_hi |= mid & ((_E4M3_POS_CODES[hi] & 1) == 0)
    elif ties == "up":
        take_hi |= (dlo == dhi)
    elif ties != "down":
        raise ValueError("ties must be even/down/up")
    code = np.where(take_hi, _E4M3_POS_CODES[hi], _E4M3_POS_CODES[lo])
    code = np.where(a > _E4M3_POS_VALS[-1], np.uint8(0x7E), code)   # saturate
    code = np.where(sign & (a > 0), code | np.uint8(0x80), code)
    return code.astype(np.uint8)


def fp8_e4m3_decode(b):
    """e4m3fn byte pattern -> float32 (exactly what `vector.extf` yields on device).

    0x7F and 0xFF are the two e4m3fn NaN patterns: the device decodes them to
    NaN and this table must too. The old body fell through to the normal formula
    and returned finite +/-480 for those codes -- an e4m3fn deviation that let a
    fixture byte 0x7F in the fp4 scale regions score as a finite number on host
    while the device read NaN (the 49,152-NaN far/ts2 failure of 2026-12-09).
    The finite-code values (0x00..0x7E) are unchanged, so the encoder lookup and
    every arena that avoids the NaN patterns are byte-for-byte unaffected."""
    b = np.asarray(b, np.uint8)
    sign = np.where((b & 0x80).astype(bool), -1.0, 1.0)
    bits = (b & 0x7F).astype(np.int64)
    e = (bits >> 3) - 7
    mant = bits & 0x7
    sub = e == -7
    normal = np.ldexp(1.0, np.clip(e, -6, 8).astype(np.int32)) * (1.0 + mant / 8.0)
    v = np.where(sub, mant * 2.0 ** -9, normal)
    v = np.where((b & np.uint8(0x7F)) == np.uint8(0x7F), np.float32("nan"), v)
    return (sign * v).astype(np.float32)


_E4M3_POS_CODES = np.arange(0x7F, dtype=np.uint8)          # 0x7F is NaN in e4m3fn
_E4M3_POS_VALS = fp8_e4m3_decode(_E4M3_POS_CODES).astype(np.float64)


# ------------------------------------------------------------- program parsing

class Scope:
    """One `command.def` / `template.def` / `kernel.def` / `procedure.def` scope."""

    def __init__(self, kind, name, line, params, body):
        self.kind, self.name, self.line = kind, name, line
        self.params = params                      # [%a0, %a1, ...] as declared
        self.body = body


def parse_scopes(lines):
    """Every def scope in the program, keyed by name (prefixed by kind)."""
    scopes = {}
    for i, l in enumerate(lines):
        m = RE_DEF.match(l)
        if not m:
            continue
        kind, tpl, export, at, plist = m.groups()
        name = at or export or tpl
        if not name:
            continue
        # a scope ends at a `}` in column 0 -- indented `}` close nested regions, not
        # the scope, and stopping at them truncates the body (see the far kernel, whose
        # real body starts at the `} launch(...) {` line and runs to column-0 `}`).
        body, j = [], i + 1
        while j < len(lines) and lines[j] not in ("}", "};"):
            body.append(lines[j])
            j += 1
        params = [x.strip().split(":")[0].strip()
                  for x in plist.split(",") if x.strip()]
        sc = Scope(kind, name, i + 1, params, body)
        keys = ["%s:%s" % (kind, name)]
        if kind == "template" and tpl and at:
            # `template.def<@a> target(@rdna3) @a_rdna3(...)` is applied as @a, so both
            # spellings have to resolve to the same scope
            keys.append("template:%s" % tpl)
        for k in keys:
            scopes.setdefault(k, sc)
    return scopes


def find_kernel(scopes, sym, hint=None):
    """The kernel scope for `sym` (preferring `kernel:sym`, else any scope named sym)."""
    for key in ([hint] if hint else []) + ["kernel:%s" % sym]:
        if key in scopes:
            return scopes[key]
    for k, s in scopes.items():
        if s.kind == "kernel" and s.name == sym:
            return s
    die("kernel `%s` is not defined in the program" % sym)


def launch_sig(body):
    """[(name, type)] from the `} launch(...)` line of a kernel body."""
    for l in body:
        if l.startswith("} launch(") or l.strip().startswith("} launch("):
            inner = l.strip()[len("} launch("):].rsplit(")", 1)[0]
            out = []
            for part in inner.split(","):
                part = part.strip()
                if part:
                    name, _, ty = part.partition(":")
                    out.append((name.strip(), ty.strip()))
            return out
    # some kernels put the signature on the def line itself
    return None


def invocations(body):
    """[(callee, [args])] for every `kernel.launch @x[..](...)` / `template.apply<@X>(...)`
    in one body."""
    out = []
    for l in body:
        m = RE_INVOKE.match(l)
        if not m:
            continue
        callee = m.group(2) or m.group(3)
        kind = "kernel" if m.group(2) else "template"
        args = [x.strip() for x in m.group(4).split(",") if x.strip()]
        out.append((("%s:%s" % (kind, callee)), args))
    return out


def fold(body, seed=None):
    """Constant-fold the integer SSA values of a body -> {%name: int}.

    Covers the ops Loom uses for sizes, offsets and indices: index.constant /
    arith.constant, index.add|sub|mul|div (+ arith.*), index.scale (a*b), index.cast,
    arith.extui/trunci/index_cast and index.assume (whose result is its operand).
    Unknown ops stay unknown; a run is repeated to a bounded fixpoint because Loom is
    SSA (definitions always precede uses, so two passes suffice; eight is generous).
    """
    env = dict(seed or {})
    for _ in range(8):
        changed = False
        for l in body:
            m = RE_ASSIGN.match(l)
            if not m:
                continue
            name, op, rest = m.group(1), m.group(2), m.group(3).strip()
            if name in env:
                continue
            v = None
            if op in ("index.constant", "arith.constant", "scalar.constant"):
                mm = re.match(r"^(-?\d+)$", rest)
                if mm:
                    v = int(mm.group(1))
            elif op == "index.assume":
                mm = re.match(r"^(%\w+)", rest)
                if mm and mm.group(1) in env:
                    v = env[mm.group(1)]
            else:
                args = [x.strip() for x in rest.split(",")]
                vals = [env.get(x) if x.startswith("%") else
                        (int(x) if x.lstrip("-").isdigit() else None) for x in args]
                two = len(args) == 2 and None not in vals
                if op in ("index.add", "arith.addi") and two:
                    v = vals[0] + vals[1]
                elif op == "index.madd" and len(args) == 3 and None not in vals:
                    v = vals[0] * vals[1] + vals[2]
                elif op in ("index.sub", "arith.subi") and two:
                    v = vals[0] - vals[1]
                elif op in ("index.mul", "arith.muli", "index.scale", "arith.mulf") \
                        and two:
                    v = vals[0] * vals[1]
                elif op in ("index.div", "arith.divui", "arith.divsi") \
                        and two and vals[1]:
                    v = vals[0] // vals[1]
                elif op in ("index.cast", "arith.extui", "arith.trunci",
                            "arith.index_cast") and vals and vals[0] is not None:
                    v = vals[0]
            if v is not None:
                env[name] = v
                changed = True
        if not changed:
            break
    return env


def view_bytes(dims, env):
    """(bytes, elem_type) for a `view<...>` type, resolving `[...]` dims via env."""
    parts = dims.split("x")
    elem, nums = parts[-1], parts[:-1]
    if elem not in ELEM_BYTES:
        die("view element type %r has no known width" % elem)
    n = 1
    for x in nums:
        if x.startswith("[") and x.endswith("]"):
            inner = x[1:-1].strip()
            sym = inner if inner.startswith("%") else "%" + inner
            if sym not in env:
                die("view dimension %r is not constant-foldable" % x)
            n *= env[sym]
        elif x.isdigit():
            n *= int(x)
        else:
            die("view dimension %r is neither a literal nor a known symbol" % x)
    return n * ELEM_BYTES[elem], elem


def buffer_sizes(body, env):
    """{buffer_name: (bytes, elem_type)} from every view / alloca / command.parameter
    that names a buffer in one scope. Keys are bare (no leading `%`) so a caller name and
    a kernel parameter name compare equal."""
    out = {}
    for l in body:
        m = RE_PARAM.match(l)
        if m:
            name, dims = m.group(1), m.group(2)
            size, elem = view_bytes(dims, env)
            name = name.lstrip('%')
            if name not in out or size > out[name][0]:
                out[name] = (size, elem)
    for l in body:
        m = RE_ALLOCA.match(l)
        if m:
            name, size_sym = m.group(1), m.group(4)
            if size_sym in env:
                name = name.lstrip('%')
                if name in out:
                    if env[size_sym] > out[name][0]:
                        out[name] = (env[size_sym], out[name][1])
                else:
                    out[name] = (env[size_sym], "f32")
    for l in body:
        for m in RE_VIEW.finditer(l):
            buf, off_expr, dims = m.group(1), m.group(2).strip(), m.group(3)
            size, elem = view_bytes(dims, env)
            if off_expr.startswith("%"):
                if off_expr not in env:
                    continue                       # unfoldable offset: not this buffer
                off = env[off_expr] * ELEM_BYTES[elem]
            elif off_expr.isdigit():
                off = int(off_expr) * ELEM_BYTES[elem]
            else:
                continue
            need = off + size
            buf = buf.lstrip('%')
            if buf not in out or need > out[buf][0]:
                out[buf] = (need, elem)
    return out


def assume_ranges(body):
    """{%name: (lo, hi, multiple_of)} for the `index.assume` constraints in a body."""
    out = {}
    for l in body:
        m = re.match(r"^\s*(%\w+)(?:\s*=\s*index\.assume\s+(%\w+))?[^\[]*\[(.*?)\]", l)
        if not m or "index.assume" not in l:
            continue
        names = [g for g in (m.group(1), m.group(2)) if g]
        rng = re.search(r"range\(%\w+,\s*(\d+),\s*(\d+)\)", m.group(3))
        mult = re.search(r"multiple_of\(%\w+,\s*(\d+)\)", m.group(3))
        if not rng:
            continue
        for n in names:
            out[n] = (int(rng.group(1)), int(rng.group(2)),
                      int(mult.group(1)) if mult else None)
    return out


# ------------------------------------------------------------- the caller binding

def caller_map(scopes, kernel_key, params, cmd_key, cmd_scope):
    """{kernel_param_without_%: caller_ssa_without_%} for one kernel.

    The kernel's parameter names (`%out`) are not the caller's buffer names (`%att`):
    only the invocation site binds them, so that is what we read. Two invocation forms
    exist and both are followed:

      1. `kernel.launch @sym[%g](%a0, %a1, ...)` -- positional, arity must match
         exactly, otherwise this refuses rather than guess.
      2. `template.apply<@T>(%g, %a0, ...)` in the command, where T's own body contains
         form 1. The command's args bind to T's declared parameters (also positional),
         and T's launch binds those to the kernel's parameters: two hops, each checked.

    The requested command is searched first, then every other scope in the program (the
    reduced program is generated at one shape, so a binding from any of its commands is
    still a fact about the program, and buffer sizes are cross-checked in `all_sizes`).
    """
    pnames = [p if isinstance(p, str) else p[0] for p in params]
    order = [cmd_key] + [k for k in sorted(scopes) if k != cmd_key]
    for scope_key in order:
        sc = scopes[scope_key]
        for callee, args in invocations(sc.body):
            mapped = None
            if callee == kernel_key:
                if len(args) != len(pnames):
                    die("%s: `%s` in %s passes %d args, the kernel declares %d"
                        % (kernel_key, callee, scope_key, len(args), len(params)))
                mapped = dict(zip([p.lstrip("%") for p in pnames],
                                  [a.lstrip("%") for a in args]))
            elif callee.startswith("template:"):
                tkey = callee
                if tkey not in scopes or scope_key != cmd_key:
                    continue
                tsc = scopes[tkey]
                if len(args) != len(tsc.params):
                    continue
                # hop 1: command args -> template params
                hop1 = dict(zip([p.lstrip("%") for p in tsc.params],
                                [a.lstrip("%") for a in args]))
                # hop 2: template body's launch of our kernel -> kernel params
                for c2, a2 in invocations(tsc.body):
                    if c2 != kernel_key or len(a2) != len(params):
                        continue
                    mapped = {}
                    for p, src in zip(pnames, a2):
                        if p.lstrip("%") != src.lstrip("%"):
                            mapped[p.lstrip("%")] = hop1.get(src.lstrip("%"), "")
                        else:
                            mapped[p.lstrip("%")] = src.lstrip("%")
                    break
            if mapped:
                return mapped, scope_key
    die("%s: no invocation site in %s (or anywhere in the program)"
        % (kernel_key, cmd_key))


def scope_closure(scopes, cmd_key):
    """{cmd_key} plus every template/procedure scope it invokes, transitively."""
    wanted, stack = set(), [cmd_key]
    while stack:
        k = stack.pop()
        if k in wanted:
            continue
        sc = scopes.get(k)
        if sc is None or sc.kind not in ("command", "template", "procedure"):
            continue
        wanted.add(k)
        for callee, _args in invocations(sc.body):
            if callee in scopes:
                stack.append(callee)
    return wanted


def all_sizes(scopes, seed=None, only=None):
    """{ssa_buffer_name: (bytes, elem_type)} merged over every scope. Two scopes that
    give the same buffer different sizes are a refusal.

    `seed` carries the shape values the caller was asked for (tokens/context/pool/layer),
    because a command's buffer sizes are written as `index.scale %t, %q_bytes` -- without
    knowing %t there is nothing to fold, and the sizes of the *caller's* buffers are half
    of what a spec needs (the kernel only ever views tiles of them).

    `only` (a set of scope keys, from scope_closure) restricts the merge to those scopes.
    The rebase lane uses it to size a program from the command under test: the reference
    program declares %head at 492,106,752 B in @llm_advance and @llm_verify but at
    84,934,656 B in @llm_dflash_propose (the drafter's token count), and a program-wide
    merge refuses the program although the command the chain drives answers the question
    that matters. With `only` the disagreement is still a refusal - inside that closure."""
    out = {}
    for key, sc in sorted(scopes.items()):
        if sc.kind not in ("command", "template", "procedure"):
            continue
        if only is not None and key not in only:
            continue
        for name, (b, d) in buffer_sizes(sc.body, fold(sc.body, seed)).items():
            if name in out and out[name][0] != b:
                die("buffer %%%s is %d bytes in one scope and %d in another"
                    % (name, out[name][0], b))
            out.setdefault(name, (b, d))
    return out


# ------------------------------------------------------------------ arena addressing
# The KV arena's ROW MODEL is a property of the program's own addresser, not of a design
# note. A program states it in `func.def inline @g_kv_offset[8|16]`; two spellings exist
# in this fleet and they differ in one term:
#
#   %position_bytes = index.constant 1024 : offset        (fp8)   / 2048 (f16)
#   %plane_slot     = index.madd %plane, %pool, %slot
#   %bytes          = index.scale %plane_slot, %position_bytes
#       -> PLANE-MAJOR. plane p, slot s lives at (p * pool + s) * pos_bytes and its row
#          is pos_bytes long: one value per byte (f8E4M3/i8) or per two bytes (f16).
#          `KVH x D = 8 x 128 = 1024` values per plane is TRUE here, and that is the only
#          place the harness was ever entitled to say it.
#
#   %position_bytes = index.constant 1104 : offset
#   %kv_gap         = index.constant 528  : offset
#   %pair           = index.div %bounded_plane, %c2
#   %pair_slot      = index.madd %pair, %pool, %slot
#   %bytes_k        = index.scale %pair_slot, %position_bytes
#   %bytes_v        = index.scale %isv, %kv_gap              (isv = plane % 2)
#       -> PAIR-RECORD (fp4). ONE 1,104 B record holds TWO planes -- K's 528 B at +0 and
#          V's 576 B at +528 -- so a plane's own row is 552 B (half the record), never
#          pos_bytes, and the pool's 1,280 slots span 1,280 records for BOTH planes.
#          The record is the fp4 layout (fp4_record_layout below), so its values are
#          packed e2m1 pairs plus e8m0 scales -- which no fp8/f16 plane decode can read.
#
# Before this, gen_inputs modelled EVERY arena as `(layer*2+2) x pool x pos_bytes` rows
# of `KVH x D` single-byte values (true only for plane_major; the reason the fp4 program
# died with the bare `ARENA_ROW_MODEL` refusal), and bounds.py/oracle.py each re-derived
# a row size from the program. `kv_addressing()` is now the single reader of the
# addresser: shape_table puts its result in the table, and bounds.py, oracle.py,
# chain3.py and authored_shape all take the row model from there.
#
# WHAT IS READ vs WHAT IS TABULATED. `model`, `pos_bytes`, `kv_gap`, `pair_half` and the
# two half offsets come from the program's own constants -- if the program's addresser
# has no `index.div %plane, 2` / `%kv_gap` pair, it is plane-major by construction. The
# split INSIDE a half (512 payload + 8 e8m0 + 8 pad for K, 512 + 64 for V) is the fp4
# layout, which the addresser names only as `kv_gap = 528`; it is tabulated once below,
# copied from `tools/c2/apu-kv-fp4b-patch-20261208/work/gen_f4e2m1_pair_storage.py:58-60`
# (`K_PAYLOAD, K_SCALE, K_PAD = 512, 8, 8` / `V_PAYLOAD, V_SCALE = 512, 64`), whose own
# header cites docs/22 -- and `512 + 8 + 8 == 528 == kv_gap` is checked against the
# program, so the table cannot silently disagree with the program that uses it.
FP4_K_PAYLOAD, FP4_K_SCALE, FP4_K_PAD = 512, 8, 8
FP4_V_PAYLOAD, FP4_V_SCALE = 512, 64

def finite_fp8_bytes(rng, n):
    """n random bytes that are all FINITE e4m3 patterns. 0x7F and 0xFF are the two e4m3fn
    NaNs; they are remapped to 0x7E / 0xFE (the largest finite magnitudes). As an fp4
    payload any nibble pair decodes, so this costs the fp4 reading nothing, but it is what
    makes the SAME bytes readable through the program's fp8 carrier view without NaNs:
    a fixture that put 0x7F in a K payload makes the retyped program's K row NaN, the
    reader's output NaN, and the score a measurement of NaN rather than of the program."""
    b = rng.integers(0, 256, n, dtype=np.uint8)
    b = np.where(b == np.uint8(0x7F), np.uint8(0x7E), b)
    return np.where(b == np.uint8(0xFF), np.uint8(0xFE), b)


def fp4_random_record(rng, ad):
    """One position record of random but DECODABLE fp4 content: random payload nibbles
    (finite as fp8 too -- see `finite_fp8_bytes`), and scale bytes drawn from 120..135
    (any e8m0 that has a value), so the record can always be read back through
    `fp4_record_decode`. Random *bytes* for the scales would sometimes draw 0xFF -- the
    fp8e4m3fn NaN, which has no value -- and turn a scoring run into a refusal for a
    reason the program has nothing to do with. (Nor may the window contain
    0x7F, the other e4m3fn NaN -- see the 0x7F -> 0x7E remap below.)"""
    rec = np.zeros(ad["pos_bytes"], np.uint8)
    for h in (ad["plane"]["k"], ad["plane"]["v"]):
        rec[h["off"]:h["off"] + h["payload"]] = finite_fp8_bytes(rng, h["payload"])
        nscale = h["bytes"] - h["payload"]
        if nscale:
            # 120..135 = "any e8m0 that has a value" -- but the window CONTAINS
            # 0x7F (127), the other e4m3fn NaN. The scale/pad bytes sit inside
            # the carrier's kv-head-4 rows (K dims 0..15, V dims 0..63), so a
            # drawn 0x7F made the retyped program's kv-head-4 row NaN and the
            # reader's output NaN (the 49,152-NaN far/ts2 failure of
            # 2026-12-09; the host expectation stayed finite only because the
            # old fp8_e4m3_decode scored 0x7F as 480). Remap 0x7F -> 0x7E
            # (e8m0 2^-1, finite e4m3) as finite_fp8_bytes does for payloads;
            # 0xFF cannot fall in 120..135.
            sb = rng.integers(120, 136, nscale, dtype=np.uint8)
            sb = np.where(sb == np.uint8(0x7F), np.uint8(0x7E), sb)
            rec[h["off"] + h["payload"]:h["off"] + h["bytes"]] = sb
    return rec


def fp4_random_arena(ad, rng, total_bytes):
    """A whole pair-record arena: (layer+1) * pool records plus whatever bytes the
    program's widest view reaches past the last record (see arena_bytes), filled with
    `fp4_random_record`s. This is what lets arm B score a slot the writer never touched:
    the staged bytes have a defined fp4 value, so the expectation is exact."""
    n_rec, rem = divmod(int(total_bytes), ad["pos_bytes"])
    rows = [fp4_random_record(rng, ad) for _ in range(n_rec)]
    if rem:
        rows.append(rng.integers(0, 256, rem, dtype=np.uint8))
    return np.concatenate(rows)


def _const(body, name):
    """The value of `%name = index.constant N` (or `scalar.constant N`) in a body."""
    for l in body:
        m = re.search(r"%s\s*=\s*(?:index|scalar)\.constant\s+(\d+)" % re.escape(name), l)
        if m:
            return int(m.group(1))
    return None


def _addresser(name, line, body):
    """One `@g_kv_offset*` addresser, read out of its own body."""
    pos_bytes = _const(body, "%position_bytes")
    if pos_bytes is None:
        return None
    kv_gap = _const(body, "%kv_gap")
    c2 = _const(body, "%c2")
    div_plane = any(re.search(r"%\w*\s*=\s*index\.div\s+%\w*plane\w*,\s*%c2\b", l)
                    or re.search(r"%\w*\s*=\s*index\.div\s+%\w*plane\w*,\s*2\b", l)
                    for l in body)
    madd_pair = any(re.search(r"%\w*\s*=\s*index\.madd\s+%\w*pair\w*,\s*%pool,\s*%\w+", l)
                    for l in body)
    madd_plane = any(re.search(r"%\w*\s*=\s*index\.madd\s+%plane\w*,\s*%pool,\s*%\w+", l)
                     for l in body)
    pair_record = kv_gap is not None and (div_plane or madd_pair) and not madd_plane
    if not pair_record and not madd_plane:
        return None                       # not an addresser we understand -- refused below
    return {"name": name, "line": line, "pos_bytes": pos_bytes,
            "model": "pair_record" if pair_record else "plane_major",
            "kv_gap": kv_gap, "c2": c2,
            "addressing": ("index.madd %plane, %pool, %slot" if madd_plane
                           else "index.div %plane, %c2 then index.madd %pair, %pool, %slot")}


def kv_addressing(program=None, lines=None, pool=0, pos_bytes=None, element=None,
                  layer=0):
    """The arena addressing for a program (see the block above for what it reads).

    `pos_bytes` picks WHICH addresser when a program defines several (the fp4f program
    carries both: `@g_kv_offset` at 2,048 and `@g_kv_offset8` at 1,104). With no
    `pos_bytes` and several addressers, the call refuses -- guessing which plane model a
    kernel means is exactly the bug this function exists to remove.
    """
    if lines is None:
        with open(program or DEFAULT_PROGRAM) as f:
            lines = f.read().split("\n")
    addrs = []
    for _key, sc in sorted(parse_scopes(lines).items()):
        if "kv" not in sc.name.lower() or "offset" not in sc.name.lower():
            continue
        a = _addresser(sc.name, sc.line, sc.body)
        if a:
            addrs.append(a)
    if pos_bytes is None:
        want = sorted({a["pos_bytes"] for a in addrs})
        if len(want) > 1:
            die("ARENA_ADDRESSING: the program defines %d row sizes %s; pass pos_bytes"
                % (len(want), want))
        pos_bytes = want[0] if want else None
    hit = [a for a in addrs if a["pos_bytes"] == pos_bytes]
    if not hit:
        die("ARENA_ADDRESSING: no @g_kv_offset* addresser with pos_bytes %s in %s (found %s)"
            % (pos_bytes, program or DEFAULT_PROGRAM,
               sorted({(a["name"], a["pos_bytes"]) for a in addrs})))
    a = dict(hit[0])
    a["pool"] = int(pool)
    a["layer"] = int(layer)                 # the fixture's layer: the arena holds L+1 pairs
    a["element"] = element
    if a["model"] == "pair_record":
        k_bytes = a["kv_gap"]
        v_bytes = a["pos_bytes"] - a["kv_gap"]
        if FP4_K_PAYLOAD + FP4_K_SCALE + FP4_K_PAD != k_bytes:
            die("ARENA_ADDRESSING: %s says the K half is %d B but the fp4 layout table "
                "says %d + %d + %d = %d (payload + e8m0 + pad)"
                % (a["name"], k_bytes, FP4_K_PAYLOAD, FP4_K_SCALE, FP4_K_PAD,
                   FP4_K_PAYLOAD + FP4_K_SCALE + FP4_K_PAD))
        if FP4_V_PAYLOAD + FP4_V_SCALE != v_bytes:
            die("ARENA_ADDRESSING: %s says the V half is %d B but the fp4 layout table "
                "says %d + %d = %d (payload + e8m0)"
                % (a["name"], v_bytes, FP4_V_PAYLOAD, FP4_V_SCALE,
                   FP4_V_PAYLOAD + FP4_V_SCALE))
        # `carrier` is how many bytes a store at that address actually writes: the fp8
        # carrier the program has (one byte per value x 1,024 values = 1,024 B), which is
        # MORE than the half the layout reserves (528 B K / 576 B V). That gap is the
        # store-side mixed-element defect the campaign reports, and the reason the
        # fixture's K half cannot be the only thing a reader finds there.
        a["plane"] = {
            "k": {"off": 0, "bytes": k_bytes, "payload": FP4_K_PAYLOAD,
                  "scale": FP4_K_SCALE, "group": FP4_K_PAYLOAD * 2 // FP4_K_SCALE,
                  "carrier": FP4_K_PAYLOAD * 2},
            "v": {"off": a["kv_gap"], "bytes": v_bytes, "payload": FP4_V_PAYLOAD,
                  "scale": FP4_V_SCALE, "group": FP4_V_PAYLOAD * 2 // FP4_V_SCALE,
                  "carrier": FP4_V_PAYLOAD * 2},
        }
        a["row_bytes"] = a["pos_bytes"]          # a record; the halves are in a["plane"]
    else:
        if element is None:
            die("ARENA_ADDRESSING: a plane-major row of %d B needs the arena element type "
                "to know how many values it holds" % pos_bytes)
        n_val = pos_bytes // ELEM_BYTES[element]
        if n_val != KVH * D:
            die("ARENA_ROW_MODEL: %s says a plane row is %d B of %s = %d values, not "
                "KVH x D = %d x %d = %d"
                % (a["name"], pos_bytes, element, n_val, KVH, D, KVH * D))
        a["plane"] = {n: {"off": 0, "bytes": pos_bytes, "payload": pos_bytes,
                          "scale": 0, "group": 1,
                          "carrier": ELEM_BYTES[element] * (pos_bytes
                                                            // ELEM_BYTES[element])}
                      for n in ("k", "v")}
        a["row_bytes"] = pos_bytes
    return a


def addressing_of(sh=None, program=None, pool=0, pos_bytes=None, element=None,
                  layer=None):
    """The addressing from a shape table (what every consumer has), or straight from a
    program. `shape_table` caches it in `sh["addressing"]`; a table written before that
    key existed is rebuilt from `sh`'s own program/pos_bytes/element, so the legacy
    three-arg callers (oracle.reader_planes, oracle.expected_arena) keep working."""
    if sh is not None and sh.get("addressing"):
        return sh["addressing"]
    if sh is not None:
        return kv_addressing(sh.get("program"), pool=sh.get("pool", pool),
                             pos_bytes=sh.get("arena_plane_bytes", pos_bytes),
                             element=sh.get("arena_elem", element),
                             layer=sh.get("layer", layer or 0))
    if program is None and not os.path.exists(DEFAULT_PROGRAM):
        die("addressing_of: no sh and no program, and the built-in default "
            "%s does not exist -- pass program= or addressing=" % DEFAULT_PROGRAM)
    return kv_addressing(program, pool=pool, pos_bytes=pos_bytes, element=element,
                         layer=layer or 0)


def arena_bytes(sh):
    """The arena's size in bytes, from the addressing -- and for every plane-major
    program this is EXACTLY the old `(layer*2+2) * pool * pos_bytes`, because there the
    widest view equals the row size. For a pair-record arena the records are
    (layer+1) * pool (K and V share one record) and the program's widest view at the
    last V address (1,024 B, in a 576 B half) reaches 448 B past the last record, so the
    arena is that much bigger than the record space -- which is the store-side half of
    the mixed-element defect the campaign reports, not a sizing preference."""
    ad = addressing_of(sh)
    layer, pool = int(sh["layer"]), int(sh["pool"])
    if ad["model"] == "plane_major":
        return (layer * 2 + 2) * pool * ad["row_bytes"]
    last = (layer * pool + pool - 1) * ad["pos_bytes"]
    v = ad["plane"]["v"]
    return last + v["off"] + max(v["bytes"], _widest_view(sh, "v"))


def _widest_view(sh, which):
    """How many bytes a store/load at ONE K/V address touches, for `which` ('k'/'v').

    The answer is the addressing's `carrier` (the value the program's widest view at that
    address covers: pos_bytes for a plane-major plane, the 1,024 B fp8 carrier for an fp4
    pair-record plane whose own half is 528/576 B). It is NOT the size of the arena buffer
    an argument points at -- a kernel's arena operand is the whole pool, so taking the
    buffer size as a view width made the last V address reach 22 MiB past its record."""
    ad = addressing_of(sh)
    if ad.get("plane", {}).get(which, {}).get("carrier"):
        return int(ad["plane"][which]["carrier"])
    return int(sh.get("arena_view_bytes", 0))


# ------------------------------------------------------------------ shape table

# Buffers the caller passes in but whose size is a *layout* fact, spelled out from the
# program's own numbers (see the module docstring) rather than from a declaration.
CALLER_SIZED = {
    # the arena's size is the addressing's, not a re-derived formula (see arena_bytes);
    # an explicit `arena_bytes` override still wins -- that is how the bounds-refusal
    # demo hands a small arena to a big layer.
    "arena": lambda sh: sh.get("arena_bytes") or arena_bytes(sh),
    "origins": lambda sh: 40 + 4 * sh["blocks"],
}
CALLER_DTYPE = {"arena": "f8E4M3", "origins": "i32"}


def arena_elem(body):
    """The element type of the kernel's widest %arena view, by byte width -- the same
    rule bounds.kernel_geometry uses (inlined here so gen_inputs does not import
    bounds, which imports gen_inputs). None when the kernel has no %arena view
    (far_zero). Added for the converted f16-geometry variant: the fixture's plane
    decode must follow the program's own element type, not an assumed fp8 one.

    Returns `(elem, widest_bytes)`: the byte width is needed by the mixed-element rule
    in `shape_table` and `bounds.kernel_geometry` already reports it per kernel.
    """
    elem, widest = None, 0
    for line in body:
        mv = re.search(r"buffer\.view\s+%arena\[[^\]]*\]\s*:\s*buffer\s*->\s*view<([^>,]+)", line)
        if not mv:
            continue
        dims = mv.group(1)
        e = dims.split("x")[-1]
        n = 1
        for d in dims.split("x")[:-1]:
            n *= int(d) if d.isdigit() else 0
        if e in ELEM_BYTES and n * ELEM_BYTES[e] > widest:
            elem, widest = e, n * ELEM_BYTES[e]
    return elem, widest


def arena_plane(sc, env, body):
    """The arena plane size, from `%page_bytes / 16` and from the widest fp8 view of
    %arena. Both are checked; a kernel may view less than a token's row, never more."""
    page = env.get("%page_bytes")
    fp8 = max([b for n, (b, d) in buffer_sizes(body, env).items()
               if d in ("f8E4M3", "f8E5M2")] or [0])
    if page:
        plane = page // 16
        if fp8 > plane:
            die("%s: the widest fp8 view of %arena is %d B but a token's row in a page "
                "is %d B (page_bytes=%d)" % (sc.name, fp8, plane, page))
        return plane
    return fp8 or None


def shape_table(program=DEFAULT_PROGRAM, tokens=128, context=1280, pool=1280,
                expect_sha=None, command="llm_advance", kernels=KERNELS,
                layer=None, arena_plane_bytes=None, arena_bytes=None,
                page_map="identity", kernel_sym=None, layout_scope="program"):
    """The derived shape table. `kernels` chooses which kernels get specs; the layout
    pass always reads all of KERNELS, because the arena layout is a program-wide fact
    that an individual kernel (far_zero) references without defining.

    `layout_scope` (added by the rebase lane) is "program" (the rule above, every scope)
    or "command" (only the closure of `command=`), which is what a program with several
    command shapes needs - see all_sizes' `only`.

    `kernel_sym` (added by the rebase lane) replaces the built-in KERNEL_SYM kind->symbol
    table so the harness can be driven against a program whose kernels are named
    differently (the reference/rebased Inkling program). It must cover every requested
    kind and may not invent kinds: an unknown kind or a missing symbol is a die(), never
    a silent fall back to the built-in name.

    REPORT3 overrides (all recorded in the table, none silent):
      layer               the layer the chain runs at (default: the reduced program's
                          manifest max_far_layer). The writer admits [0, 7], far/ts2
                          [0, 47]; the arena formula is (layer*2+2) planes.
      arena_plane_bytes   override the derived per-position bytes (REPORT3 never needs
                          it: the variant's 2048 is derived from the variant program's
                          own constants -- kept for completeness, and a disagreement
                          with EVERY kernel's derived value is a refusal).
      arena_bytes         override the arena's TOTAL bytes -- this is how the bound
                          refusal is demonstrated (a layer-0-sized arena handed to a
                          layer-7 kernel). The bounds check (bounds.py) is what decides
                          whether the override is runnable.
      page_map            "identity" (block i -> physical i, REPORT2's fixture) or
                          "boundary" (the run's referenced blocks reversed, so the
                          first tokens of the run land on physical pool/16 - 1 and the
                          max-slot term sits on the arena's last byte)."""
    if page_map not in ("identity", "boundary"):
        die("page_map must be identity|boundary, got %r" % page_map)
    if not os.path.exists(program):
        die("program %s does not exist" % program)
    sha = sha256_file(program)
    lines = open(program).read().split("\n")
    if layer is None:
        layer = 0
        if expect_sha is None and os.path.exists(MANIFEST):
            man = json.load(open(MANIFEST))
            if os.path.abspath(man.get("output", "")) == os.path.abspath(program):
                expect_sha = man["output_sha256"]
                pool = man.get("pool", pool)
                layer = man.get("derived", {}).get("max_far_layer", 0)
    if expect_sha and sha != expect_sha:
        die("program sha256 %s != expected %s" % (sha, expect_sha))

    sym_map = dict(KERNEL_SYM)
    if kernel_sym is not None:
        if not isinstance(kernel_sym, dict) or not kernel_sym:
            die("kernel_sym must be a non-empty {kind: symbol} mapping, got %r" % (kernel_sym,))
        unknown = sorted(set(kernel_sym) - set(KERNELS))
        if unknown:
            die("kernel_sym has no such kernel kind(s) %s (known: %s)"
                % (unknown, ",".join(KERNELS)))
        missing = sorted(set(kernels) - set(kernel_sym))
        if missing:
            die("kernel_sym has no symbol for %s (requested kernels: %s)"
                % (missing, ",".join(kernels)))
        sym_map.update(kernel_sym)

    scopes = parse_scopes(lines)
    seed = {"%t": tokens, "%tokens": tokens, "%tokens_arg": tokens,
            "%context": context, "%context_arg": context,
            "%pool": pool, "%pool_arg": pool, "%spans": 1,
            "%layer": layer, "%layer_arg": layer}
    cmd_key = "command:%s" % command
    if cmd_key not in scopes:
        die("command @%s not found in the program" % command)
    cmd = scopes[cmd_key]
    if layout_scope not in ("program", "command"):
        die("layout_scope must be program|command, got %r" % layout_scope)
    sizes = all_sizes(scopes, seed,
                      scope_closure(scopes, cmd_key) if layout_scope == "command" else None)
    sh = {"program": os.path.abspath(program), "program_sha256": sha,
          "tokens": tokens, "context": context, "pool": pool, "layer": layer,
          "blocks": (context + 15) // 16, "command": command,
          "command_def_line": cmd.line, "arena_plane_bytes": None, "kernels": {},
          "page_map": page_map, "arena_elem": None}
    if arena_bytes is not None:
        sh["arena_bytes"] = arena_bytes          # the bounds check judges this, not us

    parsed = {}
    for kind in KERNELS:
        sym = sym_map[kind]
        ks = find_kernel(scopes, sym)
        params = launch_sig(ks.body)
        if params is None:
            die("%s: no `} launch(...)` signature line" % sym)
        env = fold(ks.body, {"%tokens_arg": tokens, "%tokens": tokens,
                             "%layer_arg": layer, "%layer": layer,
                             "%context_arg": context, "%context": context,
                             "%pool_arg": pool, "%pool": pool})
        grid, block = launch_config(ks.body, env)
        plane = arena_plane(ks, env, ks.body)
        if plane is not None and sh["arena_plane_bytes"] not in (None, plane):
            die("arena plane size disagreement: %s says %d, another kernel says %d"
                % (sym, plane, sh["arena_plane_bytes"]))
        if plane is not None:
            sh["arena_plane_bytes"] = plane
        elem, elem_bytes = arena_elem(ks.body)
        parsed[kind] = (ks, params, env, grid, block, plane, elem, elem_bytes)
    if sh["arena_plane_bytes"] is None:
        die("no kernel defines the arena plane size (no %page_bytes, no fp8 view)")
    # The element type is a fact about the arena the SPEC'D kernels see -- a
    # mixed-geometry program (the quarantined split: f16 readers over an fp8 writer)
    # is described world-by-world: the writer stage's table is fp8, the readers'
    # table is f16. So the check runs over `kernels`, not over every kernel the layout
    # pass reads (plane size keeps the program-wide rule above).
    #
    # apu-kv-fp4f-20261209 adds the third case: the spec'd kernels disagree because one
    # of them views the arena through a NARROWER type than the pool's carrier. The fp4
    # pair-interleaved program is exactly that -- `g_ink_attention_flash2_far` keeps
    # eight `view<8xf8E4M3>` prologue reads, the `both`-plane sites the fp4b patcher
    # defers because one view cannot carry both the per-token-128 K and the channel-32 V
    # encoding (`retype_views.py`, `both_view_sites: 4`) -- while every writer stores the
    # 128-byte `view<8x32x4xi8>` carrier. Refusing there costs the lane its L1
    # measurement without naming a real defect, so the disagreement is RECORDING
    # (`arena_elem_all`, `arena_elem_bytes`) and the fixture takes the widest view, the
    # bytes the writers actually store. A one-element program is untouched: the mapping
    # has a single entry, `arena_elem == arena_elem_all[0]`, and the existing baselines
    # (deployed, rebase-fp8-honest, variant) resolve exactly as before.
    widths = {}
    for k in kernels:
        if k in parsed and parsed[k][6] is not None:
            e, w = parsed[k][6], parsed[k][7]
            widths[e] = max(widths.get(e, 0), w)
    if not widths:
        die("no spec'd kernel views %arena (no element type to decode the fixture planes with)")
    sh["arena_elem_all"] = sorted(widths)
    sh["arena_elem_bytes"] = widths
    sh["arena_elem"] = max(widths, key=lambda e: widths[e])
    sh["arena_plane_bytes_derived"] = sh["arena_plane_bytes"]
    if arena_plane_bytes is not None and arena_plane_bytes != sh["arena_plane_bytes"]:
        die("--arena-plane-bytes %d disagrees with every kernel's derived %d" 
            % (arena_plane_bytes, sh["arena_plane_bytes"]))
    # The addressing is recorded AFTER the override check so the table always carries the
    # row model the fixture will actually be built with (see kv_addressing).
    sh["addressing"] = kv_addressing(program, lines=lines, pool=pool,
                                     pos_bytes=sh["arena_plane_bytes"],
                                     element=sh["arena_elem"], layer=layer)

    for kind in kernels:
        if kind not in parsed:
            die("unknown kernel %r (known: %s)" % (kind, ",".join(KERNELS)))
        ks, params, env, grid, block, plane, _elem, _elem_bytes = parsed[kind]
        bound, via = caller_map(scopes, "kernel:%s" % ks.name, params, cmd_key, cmd)
        checks = assume_ranges(ks.body)
        kn = buffer_sizes(ks.body, env)
        spec_args, missing = [], []
        for name, ty in params:
            nm = name.lstrip("%")
            if ty in ("index", "i32"):
                val = {"tokens": tokens, "tokens_arg": tokens,
                       "context": context, "context_arg": context,
                       "pool": pool, "pool_arg": pool,
                       "layer": layer, "layer_arg": layer, "sliding": 0,
                       "blocks": (context + 15) // 16,
                       "blocks_arg": (context + 15) // 16}.get(nm)
                if val is None:
                    missing.append("%s (%s)" % (name, ty))
                    continue
                chk = checks.get(name)
                if chk:
                    lo, hi, mult = chk
                    if not (lo <= val <= hi):
                        die("%s: %s = %d violates its own range [%d, %d]"
                            % (ks.name, name, val, lo, hi))
                    if mult and val % mult:
                        die("%s: %s = %d violates multiple_of(%d)"
                            % (ks.name, name, val, mult))
                spec_args.append({"name": nm, "type": "index", "value": val})
                continue
            size = dtype = None
            src = ""
            if nm in kn:
                size, dtype, src = kn[nm][0], kn[nm][1], "kernel_view"
            caller = bound.get(nm, "")
            if caller in sizes and (size is None or sizes[caller][0] > size):
                size, dtype, src = sizes[caller][0], sizes[caller][1], "caller"
            if nm in CALLER_SIZED and CALLER_SIZED[nm](sh) > (size or 0):
                size, src = CALLER_SIZED[nm](sh), "layout"
                dtype = dtype or CALLER_DTYPE[nm]
            if size is None:
                missing.append("%s (buffer)" % name)
                continue
            spec_args.append({"name": nm, "type": "buffer", "dtype": dtype,
                              "size_bytes": size, "src": src, "caller": "%" + caller})
        if missing:
            die("%s: no derivable value/size for %s" % (ks.name, missing))
        sh["kernels"][kind] = {"symbol": ks.name, "def_line": ks.line, "grid": grid,
                               "block": block, "via": via, "args": spec_args,
                               "arena_plane_bytes": plane}
    return sh


def launch_config(body, env):
    """(grid, block) from the kernel's own `kernel.launch.config` line."""
    for l in body:
        m = re.match(r"^\s*kernel\.launch\.config\s+workgroups\(([^)]*)\)\s+"
                     r"workgroup_size\(([^)]*)\)", l)
        if not m:
            continue

        def resolve(expr):
            expr = expr.strip()
            if expr.startswith("%"):
                if expr in env:
                    return env[expr]
                die("launch.config operand %s is not constant-foldable" % expr)
            if not expr.isdigit():
                die("launch.config operand %r is neither a literal nor a symbol" % expr)
            return int(expr)

        return ([resolve(x) for x in m.group(1).split(",")],
                [resolve(x) for x in m.group(2).split(",")])
    die("no `kernel.launch.config` line in the kernel body")


# ---------------------------------------------------------------- the fixtures

# The authored fixture shapes, from tools/c2/fixtures.py (the C2 fixture generator for
# these very kernels): q (t,24,128) f32 at q_scale 6, r (t,24,16) f32 at 0.3, gate
# (t,24,128) f32 ~N(0,1), sinks (t,24) f32 U(-1,1), rel_bias (1024,16) f32, info (t,4)
# i32 (col 1 = the token's absolute position, col 2 = valid), tiles (t,) i32 (the tile
# list), origins (10+blocks,) i32, far_m/far_l (t,24) f32, far_end (t,) i32.
# `make_arrays` uses these to check every derived size twice: once from the program
# (`shape_table`) and once from the authored shape of the operand it names.
QH, D, KVH = 24, 128, 8
QA_SCALE, R_SCALE = 6.0, 0.3


def pool_rows(sh):
    """Rows (tokens) per arena plane: the pool the program was generated with."""
    return sh["pool"]


def authored_shape(sh, name, dtype):
    """(n_elems, np_dtype) the fixture's operand `name` must have, or None."""
    t, blocks = sh["tokens"], sh["blocks"]
    table = {
        "q": (t, QH, D), "out": (t, QH, D), "att": (t, QH, D), "gate": (t, QH, D),
        "r": (t, QH, 16), "sinks": (t, QH), "far_m": (t, QH), "far_l": (t, QH),
        "rel_bias": (1024, 16),
        # the writer's pre-RMSNorm inputs (REPORT3): (tokens, 8 KV heads, 32 lanes,
        # 4 f32) = one 128-dim row per (token, head), the shape the kernel's own
        # view<[%tokens]x8x32x4xf32> and the command's %kv_bytes = 4096 alloca name.
        "k_in": (t, KVH, 32, 4), "v_in": (t, KVH, 32, 4),
    }
    if name in table:
        return table[name], NP_TYPE[dtype]
    if name == "info":
        return (t, 4), np.int32
    if name == "tiles":
        return (t,), np.int32
    if name == "origins":
        return (10 + blocks,), np.int32
    if name == "far_end":
        return (t,), np.int32
    if name in ("arena", "k_plane", "v_plane") and sh.get("addressing"):
        ad = addressing_of(sh)
        pb = sh.get("arena_plane_bytes")
        # The sizes come from the addressing, not from a re-derived `(layer*2+2) x pool`
        # formula -- see arena_bytes. plane_major keeps exactly that shape, so every
        # pre-fp4 program's fixture is untouched. pair_record's arena is flat because
        # one record holds two planes of different widths (528 B K, 576 B V) and the
        # program's widest view at the last address reaches past the last record; a
        # plane under pair_record is the decoded (pool, KVH, D) values, which is what
        # the oracle and chain3 both consume it as.
        if name == "arena":
            n = sh.get("arena_bytes") or arena_bytes(sh)
            if pb and n % pb == 0 and ad["model"] == "plane_major":
                return (n // pb, pb), np.uint8
            return (n,), np.uint8
        if ad["model"] == "pair_record":
            # a packed plane holds more values than the address space has bytes (512 B
            # of payload = 1,024 e2m1 values), so the fixture is the decoded values.
            h = ad["plane"]["k" if name == "k_plane" else "v"]
            if h["payload"] * 2 > h["bytes"]:
                return (pool_rows(sh), KVH, D), np.float16
            return (pool_rows(sh), h["bytes"]), np.uint8
        return (pool_rows(sh), pb), np.uint8
    if name in ("arena", "k_plane", "v_plane") and sh["arena_plane_bytes"]:
        pb = sh["arena_plane_bytes"]
        if name == "arena":
            rows = (sh["arena_bytes"] // pb) if sh.get("arena_bytes") \
                else (sh["layer"] * 2 + 2) * pool_rows(sh)
            return (rows, pb), np.uint8
        return (pool_rows(sh), pb), np.uint8
    return None


def make_arrays(sh, seed=0x5EED):
    """The canonical fixture arrays, one per buffer argument, exactly as big as the
    specs declare them (a size that disagrees with the authored operand shape refuses).

    Content follows tools/c2/fixtures.py: seeded normals at the authored scales for q/r/
    gate, U(-1,1) for sinks/rel_bias, the documented info/tiles/origins records, and a
    *poison* for buffers the kernel writes (`out`/`att`, `far_m`, `far_l`) so an unwritten
    buffer cannot read back as a match. `info` and `pos` also carry the token positions
    the kernels and the oracle both score against."""
    t, blocks, ctx = sh["tokens"], sh["blocks"], sh["context"]
    rng = np.random.default_rng(seed)
    rng_kv = np.random.default_rng(seed + KV_IN_SEED_DELTA)
    pos = context_pos(sh)
    out = {}

    def build(name, dtype, size_bytes):
        """One operand, by name -- the authored rule, verified against the derived size."""
        spec = authored_shape(sh, name, dtype)
        if spec is None:
            die("%s: no authored fixture rule for this operand (dtype %s)" % (name, dtype))
        shape, npdt = spec
        arr = None
        if name in ("q",):
            arr = (QA_SCALE * rng.standard_normal(shape)).astype(np.float32)
        elif name == "r":
            arr = (R_SCALE * rng.standard_normal(shape)).astype(np.float32)
        elif name == "gate":
            arr = rng.standard_normal(shape).astype(np.float32)
        elif name in ("sinks",):
            arr = rng.uniform(-1.0, 1.0, shape).astype(np.float32)
        elif name == "rel_bias":
            arr = rng.uniform(-1.0, 1.0, shape).astype(np.float32)
        elif name in ("arena", "k_plane", "v_plane"):
            # The content follows the addressing. plane_major: random e4m3 bytes, one
            # per value (the pre-fp4f rule, byte-identical for the reference arm).
            # pair_record: random *fp4 records*, so that every way of reading a slot --
            # the layout's fp4 view and the program's fp8 carrier view -- answers with
            # something the harness can decode rather than accidentally refusing.
            # The bytes come from `size_bytes` (what the program declares for THIS
            # operand); `shape` is only the authored reshape, and a pair-record arena is
            # flat, so the two only have to agree when the authored rule is 2-D.
            ad = addressing_of(sh) if sh.get("addressing") else None
            if ad is not None and ad["model"] == "pair_record" and name == "arena":
                arr = fp4_random_arena(ad, rng, size_bytes)
                if arr.size != size_bytes:
                    die("arena: built %d bytes for a %d byte declaration"
                        % (arr.size, size_bytes))
            elif ad is not None and ad["model"] == "pair_record":
                import oracle as orcl            # function-level: oracle imports us
                arr = orcl.reader_planes(out["arena"], ad["pool"], sh["layer"],
                                         ad["pos_bytes"], ad["element"])[
                    0 if name == "k_plane" else 1]
            else:
                arr = fp8_e4m3_encode(rng.uniform(-1, 1, shape).astype(np.float32))
        elif name in ("k_in", "v_in"):
            # separate rng (rng_kv): see KIND_ORDER -- the main stream stays REPORT2's
            arr = rng_kv.standard_normal(shape).astype(np.float32)
        elif name == "info":
            # row record per token: [row, absolute position, valid, reserved]
            arr = np.zeros(shape, np.int32)
            arr[:, 1] = pos
            arr[:, 2] = 1
        elif name == "tiles":
            # the aligned-tile list: count, then each tile's first row (prefill form:
            # every full 16-token tile of the context, in order)
            arr = np.zeros(shape, np.int32)
            n_full = t // 16
            if arr.size:
                arr[0] = n_full
            if arr.size > n_full:
                arr[1:1 + n_full] = 16 * np.arange(n_full)
        elif name == "origins":
            # 40-byte row record (word 8, i.e. bytes 32..39, = the page-map origin, in
            # bytes) followed by the page map: block i -> physical page map[i]
            arr = np.zeros(shape, np.int32)
            arr[8] = 40
            arr[10:10 + blocks] = page_map_of(sh)
        elif name in ("out", "att", "far_m", "far_l", "far_end"):
            # written by the kernel: poison (0xff bytes -> NaN as f32, -1 as i32) so an
            # unwritten buffer shows up as a mismatch instead of a false match
            if npdt == np.float32:
                arr = np.full(shape, np.uint32(0xFFFFFFFF).view(np.float32), np.float32) \
                    if False else np.full(shape, np.nan, np.float32)
            else:
                arr = np.full(shape, -1, npdt)
        else:
            die("%s: no authored fixture rule" % name)
        if arr.nbytes != size_bytes:
            die("%s: fixture is %d bytes, the program says %d (shape %s %s)"
                % (name, arr.nbytes, size_bytes, shape, npdt.__name__))
        return arr

    for kind in [k for k in KIND_ORDER if k in sh["kernels"]] + \
            [k for k in sh["kernels"] if k not in KIND_ORDER]:
        for a in sh["kernels"][kind]["args"]:
            if a["type"] != "buffer":
                continue
            key = a["name"]
            if key in out:
                continue
            if key in ("k_in", "v_in"):
                continue                      # built below, from rng_kv
            out[key] = build(a["name"], a["dtype"], a["size_bytes"])
    for key in ("k_in", "v_in"):
        if key not in out:
            for kind in sh["kernels"]:
                for a in sh["kernels"][kind]["args"]:
                    if a["type"] == "buffer" and a["name"] == key:
                        out[key] = build(key, a["dtype"], a["size_bytes"])

    # The two arena planes, in the shape the oracle indexes them. The ONE place that
    # answers "which bytes are plane 2*layer" is oracle.reader_planes (it asks the
    # program's addressing); gen_inputs used to slice them out here with the plane-major
    # arithmetic, which is kept for plane_major and now simply calls the same function so
    # the fixture and the scorer cannot disagree about a plane's bytes.
    arena = out.get("arena")
    if arena is not None and sh.get("addressing"):
        import oracle as orcl                    # function-level: oracle imports us
        ad = addressing_of(sh)
        k, v = orcl.reader_planes(arena, sh["pool"], sh["layer"], ad["pos_bytes"],
                                  ad["element"], addressing=ad)
        out["k_plane"], out["v_plane"] = k, v
    # a table without an addressing cannot have an arena operand at all (authored_shape
    # refuses it), so there is nothing else to do here.
    out["pos"] = pos.astype(np.int32)
    return out


def context_pos(sh):
    """Absolute position of each token: the last `tokens` entries of the context."""
    t, ctx = sh["tokens"], sh["context"]
    return ctx - t + np.arange(t)


def page_map_of(sh):
    """The fixture's page map (block -> physical page), per sh["page_map"].

    identity: block i -> physical i (REPORT2's fixture).
    boundary: the run's referenced blocks (pos//16 over the fixture's positions) are
    REVERSED within their contiguous range, every other block stays identity. For
    context 1280 the run references blocks 72..79, so map[72+k] = 79-k: the run's
    FIRST 16 tokens (positions 1152..1167) land on physical page 79 = pool/16 - 1,
    slots 1264..1279, and the max-slot term (plane 15, slot pool-1) sits exactly on
    the arena's last byte. It is a bijection on the referenced range, so no two tokens
    race for one slot (a map that folds several blocks onto one physical page would).
    """
    blocks = sh["blocks"]
    pm = np.arange(blocks, dtype=np.int32)
    if sh.get("page_map", "identity") == "boundary":
        pos = context_pos(sh)
        referenced = sorted({int(p) // 16 for p in pos})
        lo, hi = referenced[0], referenced[-1]
        if hi - lo + 1 != len(referenced):
            die("page_map=boundary: referenced blocks %s..%s are not contiguous"
                % (lo, hi))
        pm[lo:hi + 1] = np.arange(hi, lo - 1, -1, dtype=np.int32)
    return pm


# ------------------------------------------------------------------ spec write

# The buffers each kernel writes, as {name: (role, init)} -- see harness.cpp:
#   "output" allocates the device buffer, memsets `init`, launches, writes the file
#            back. The staged file content is discarded by the memset, so this role is
#            only for buffers the kernel never reads; `init: 255` poisons them so an
#            element the kernel fails to write cannot pass as a match.
#   "rw"     stages the file AND copies it back; no init (an init would erase the
#            staged bytes), so this is what a buffer the kernel both reads and writes
#            needs (ts2 reads the att that far wrote).
WRITTEN = {
    "far_zero": {"far_end": ("output", 255)},
    "far": {"out": ("output", 255), "far_m": ("output", 255),
            "far_l": ("output", 255), "far_end": ("output", 255)},
    "ts2": {"out": ("rw", None)},
    # the writer stores into the arena through g_kv_offset8; the arena is staged from
    # the fixture (random fp8) and copied back after the run, so "rw" (no memset --
    # an init would erase the staged bytes the writer does not overwrite)
    "kv_prep_store": {"arena": ("rw", None)},
}


def spec_for(sh, kind, preset, hsaco):
    k = sh["kernels"][kind]
    args = []
    for a in k["args"]:
        if a["type"] == "index":
            args.append({"type": "index", "value": a["value"]})
            continue
        role, init = WRITTEN[kind].get(a["name"], ("input", None))
        entry = {"type": "buffer", "name": a["name"], "role": role,
                 "file": "%s.raw" % a["name"], "size_bytes": a["size_bytes"],
                 "dtype": a["dtype"]}
        if init is not None:
            entry["init"] = init
        args.append(entry)
    spec = {"hsaco": os.path.basename(hsaco), "kernel": k["symbol"],
            "grid": k["grid"], "block": k["block"], "args": args}
    spec["_meta"] = {"preset": preset, "kind": kind,
                     "hsaco_sha256": sha256_file(hsaco),
                     "program": sh["program"],
                     "program_sha256": sh["program_sha256"],
                     "shape": {k2: v for k2, v in sh.items() if k2 != "kernels"}}
    return spec


def find_hsaco(hdir, kind, symbol=None):
    """The hsaco for `kind` inside `hsaco_dir`.

    Naming follows the compile convention (`<program>.<symbol>.hsaco`), so the plain
    names are tried first and then any `<anything>.<symbol>.hsaco` the directory holds
    (a control compiles `arm_f_p1055.g_ink_attention_flash2_far.hsaco`).

    `symbol` overrides the built-in KERNEL_SYM name for `kind` (the rebase lane compiles
    programs whose kernels are named elsewhere); omitting it keeps the old behaviour."""
    if symbol is None:
        if kind not in KERNEL_SYM:
            die("no symbol for kernel kind %r (known: %s)" % (kind, ",".join(KERNELS)))
        sym = KERNEL_SYM[kind]
    else:
        sym = symbol
    for c in (os.path.join(hdir, "arm_f_small.%s.hsaco" % sym),
              os.path.join(hdir, "arm_f.%s.hsaco" % sym),
              os.path.join(hdir, "%s.hsaco" % sym)):
        if os.path.exists(c):
            return c
    matches = sorted(f for f in os.listdir(hdir) if f.endswith(".%s.hsaco" % sym)) \
        if os.path.isdir(hdir) else []
    if matches:
        return os.path.join(hdir, matches[0])
    die("hsaco for %s not found in %s" % (kind, hdir))


def write_run(sh, kind, preset, hsaco, outroot, arrays=None, suffix=None):
    """Create outroot/<preset>/<kind[_suffix]>/{spec.json, kernel.hsaco, <arg>.raw}.

    `suffix` keeps more than one variant of the same (preset, kernel) on disk -- the
    negative controls run the same kernel over several fixtures and each run needs its
    own directory (run_bridge itself refuses a reused workdir)."""
    arrays = arrays if arrays is not None else make_arrays(sh)
    d = os.path.join(outroot, preset, kind if suffix is None else "%s_%s" % (kind, suffix))
    os.makedirs(d, exist_ok=True)
    hs = os.path.join(d, os.path.basename(hsaco))
    if os.path.abspath(hs) != os.path.abspath(hsaco):
        shutil.copy2(hsaco, hs)
    spec = spec_for(sh, kind, preset, hsaco)
    with open(os.path.join(d, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")
    for a in sh["kernels"][kind]["args"]:
        if a["type"] != "buffer":
            continue
        with open(os.path.join(d, "%s.raw" % a["name"]), "wb") as f:
            f.write(arrays[a["name"]].tobytes())
    return d, spec


def harness_for(preset):
    for c in (os.path.join(HERE, "harness-%s" % preset),
              "%s/harness-%s" % (QUAL_GUEST, preset), "%s/harness" % QUAL_GUEST):
        if os.path.exists(c):
            return c
    die("no harness binary for preset %s (looked in %s and %s)"
        % (preset, HERE, QUAL_GUEST))


def run_one(rundir, spec_path, preset, timeout=600, log=None, bridge=None):
    """Run one spec through the bridge; the harness writes the written buffers back into
    rundir. Returns (rc, bridge output)."""
    bridge = bridge or os.path.join(BRIDGE, "run_bridge.sh")
    env = dict(os.environ, PRESET=preset, HARNESS=harness_for(preset))
    p = subprocess.run(["bash", bridge, rundir, spec_path, str(timeout)],
                       capture_output=True, text=True, env=env)
    txt = p.stdout + p.stderr
    if log:
        with open(log, "w") as f:
            f.write("$ PRESET=%s HARNESS=%s bash %s %s %s %s\n"
                    % (preset, env["HARNESS"], bridge, rundir, spec_path, timeout))
            f.write(txt)
    return p.returncode, txt


# ------------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["shapes", "gen"])
    ap.add_argument("out", nargs="?", default=os.path.join(HERE, "runs"))
    ap.add_argument("--program", default=DEFAULT_PROGRAM)
    ap.add_argument("--tokens", type=int, default=128)
    ap.add_argument("--context", type=int, default=1280)
    ap.add_argument("--pool", type=int, default=1280)
    ap.add_argument("--expect-sha256", default=None)
    ap.add_argument("--command", default="llm_advance")
    ap.add_argument("--layer", type=int, default=None)
    ap.add_argument("--arena-plane-bytes", type=int, default=None)
    ap.add_argument("--arena-bytes", type=int, default=None)
    ap.add_argument("--page-map", default="identity", choices=["identity", "boundary"])
    ap.add_argument("--preset", default="gfx1151")
    ap.add_argument("--hsaco-dir", default=None)
    ap.add_argument("--kernel", default=",".join(KERNELS))
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args(argv)

    kinds = [k.strip() for k in a.kernel.split(",") if k.strip()]
    sh = shape_table(a.program, a.tokens, a.context, a.pool, a.expect_sha256,
                     a.command, kernels=tuple(kinds), layer=a.layer,
                     arena_plane_bytes=a.arena_plane_bytes, arena_bytes=a.arena_bytes,
                     page_map=a.page_map)
    if a.cmd == "shapes":
        print(json.dumps(sh, indent=2))
        return 0

    hdir = a.hsaco_dir or os.path.join(HERE, "compile1151_small")
    arrays = make_arrays(sh)
    runs = []
    for kind in kinds:
        hs = find_hsaco(hdir, kind)
        d, spec = write_run(sh, kind, a.preset, hs, a.out, arrays)
        row = {"kind": kind, "rundir": d, "hsaco": hs,
               "hsaco_sha256": spec["_meta"]["hsaco_sha256"]}
        if a.run:
            rc, txt = run_one(d, os.path.join(d, "spec.json"), a.preset, a.timeout,
                              log=os.path.join(d, "run.log"))
            row["run_rc"] = rc
            row["run"] = [l for l in txt.strip().split("\n") if l][-1] if txt else ""
            if rc == 0:
                import oracle
                row["oracle"] = oracle.check(d, kind)
        runs.append(row)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "shapes.json"), "w") as f:
        json.dump(sh, f, indent=2)
        f.write("\n")
    print(json.dumps({"out": os.path.abspath(a.out), "preset": a.preset,
                      "hsaco_dir": hdir, "runs": runs}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
