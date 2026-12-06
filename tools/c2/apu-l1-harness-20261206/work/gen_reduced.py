#!/usr/bin/env python3
"""gen_reduced.py -- derive a reduced-shape Loom program from a full one (fail-closed).

    ./gen_reduced.py --program .../arm_f.llm --out work/arm_f_small.llm \
                     [--pool 1280] [--layers 1] [--expect-sha256 146a8b54...]
    ./gen_reduced.py --program ... --selftest

Why this exists: the emulator gives the guest 29.9 GiB (gfx1201_r9700 preset,
`local_mem_size` 32061259776) / 51.5 GiB (gfx1151 preset, 55319121920) and the
served program's KV arena is `layers x 2 planes x pool x pos_bytes` with
pos_bytes 1024 (e4m3, 1 B/dim x 128 dims x 8 KV heads). The served pool makes
that 34.691 GiB, so a smaller pool is required to hand the arena to the bridge
harness. Layer count and pool are the two levers, and both are declared in the
program, so the reduction is a program edit -- done here rather than by hand so
that every rule is stated and every wrong input is refused with a message.

Rules (each one refuses, printing `gen_reduced: REFUSE: ...` and exiting 1):

  R1 input hash    -- the input program must hash to --expect-sha256 (default:
                      arm F `146a8b54...`). A reduced program is only meaningful
                      if its source is the program under test.
  R2 pool decl     -- exactly ONE `config.decl @llm.pool : %value: index where
                      [range(%value, LO, HI)]` line exists; it is replaced by
                      `config.def @llm.pool = <pool> : index`. The requested pool
                      must satisfy the declared range (the kernel `index.assume`
                      bounds are not the only check -- the program's own range is).
  R3 layer groups  -- a command body's layer groups are the lines starting with
                      `  %slot_<N> = index.constant <N> : index`; the groups tile
                      the body from the first group line to the line before `}`.
                      Only groups that contain a `kernel.launch
                      @g_ink_attention_flash2_far[...]` may be kept -- keeping the
                      first group would silently drop the far path -- and K must
                      be <= the number of far-bearing groups in every command that
                      has groups.
  R4 determinism   -- building twice returns identical bytes (checked by --selftest;
                      the manifest records the output hash).

Everything outside the selected groups (module headers, `kernel.def`s,
`template.decl`s, command preludes) is copied verbatim: the script never
synthesises Loom syntax, it only selects and deletes whole regions and rewrites
the one documented config line.
"""

import argparse
import hashlib
import json
import os
import re
import sys

ARM_F_SHA = "146a8b5418ecc65cedb4760af2e4ce04aa1e2690a273245e4c8ae77d3bb6b355"

RE_CMD = re.compile(r"^command\.def\s+(?:public\s+)?(?:target\((@\w+)\)\s+)?@(\w+)\(")
RE_SLOT = re.compile(r"^  %slot_(\w+) = index\.constant")
RE_POOL = re.compile(
    r"^config\.decl @llm\.pool : %value: index where \[range\(%value, (\d+), (\d+)\)\]$"
)
RE_POOLDEF = re.compile(r"^config\.def @llm\.pool = (\d+) : index$")
FAR_LAUNCH = "kernel.launch @g_ink_attention_flash2_far["
RE_FSLOT = re.compile(r"^  %fslot_(\w+) = index\.constant (\d+) : index$")
RE_FAR_DEF = re.compile(r'^kernel\.def(?: target\(@\w+\))? '
                        r'export\("g_ink_attention_flash2_far"\)')
RE_ARENA_VIEW = re.compile(
    r"buffer\.view %arena\[[^\]]*\] : buffer -> view<([0-9a-zA-Z]+(?:x[0-9a-zA-Z]+)*)"
    r"(?:\s*,\s*%[A-Za-z_0-9]+)?>")
ELEM_BYTES = {"f8E4M3": 1, "f8E5M2": 1, "f16": 2, "bf16": 2, "f32": 4, "i8": 1,
              "i16": 2, "i32": 4, "i64": 8}
FP8_TYPES = ("f8E4M3", "f8E5M2")


def die(msg):
    sys.stderr.write("gen_reduced: REFUSE: %s\n" % msg)
    sys.exit(1)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


class Unit(object):
    """One command and the module-level lines that precede it."""

    def __init__(self, name, pre_start, def_line, body_end, lines):
        self.name = name
        self.def_line = def_line            # 1-based line number of `command.def`
        self.pre_start = pre_start          # 1-based first line of the prelude
        self.body_end = body_end            # 1-based line of the body's closing `}`
        self.lines = lines                  # body lines (between def_line and body_end)


def split_units(lines):
    """Return the list of command units in file order plus the file header lines.

    A unit is [prelude lines] + [command.def] + [body lines] + [`}`]. The prelude
    is everything after the previous unit's `}` (module-level `config.decl`,
    `template.decl`, ... that the generator emits immediately before a command).
    """
    n = len(lines)
    cmd_idx = [i for i, l in enumerate(lines) if RE_CMD.match(l)]
    if not cmd_idx:
        die("no `command.def` in the program")
    units = []
    header_end = cmd_idx[0]
    # every `}` that closes a body is the first `}` at column 0 after its command
    for k, ci in enumerate(cmd_idx):
        pre_start = 0 if k == 0 else units[-1].body_end + 1
        body_end = None
        for j in range(ci + 1, n):
            if lines[j] == "}":
                body_end = j
                break
        if body_end is None:
            die("unterminated command body for %s (line %d)"
                % (RE_CMD.match(lines[ci]).group(2), ci + 1))
        name = RE_CMD.match(lines[ci]).group(2)
        if k + 1 < len(cmd_idx) and body_end > cmd_idx[k + 1]:
            die("command %s body end is past the next command" % name)
        units.append(Unit(name, pre_start, ci, body_end, lines[ci + 1:body_end]))
    return units, header_end


def body_parts(unit):
    """Split a command body into (head, groups, tail).

    `head` is everything before the first layer group (the `command.def` prelude: the
    `config.get`s and `buffer.alloca`s that size every buffer), `groups` is
    [(slot_name, start, end)] -- indices relative to the trimmed body -- and `tail` is
    the trailing `command.return` line. The terminator is stripped from the body before
    the groups are laid out, otherwise it would be swallowed by the last group and a
    reduced body would lose its terminator (`error [STRUCTURE/005]: block in
    'command.def' region 0 is missing a terminator`).
    """
    body = list(unit.lines)
    while body and body[-1].strip() == "":
        body.pop()
    tail = []
    if body and body[-1].strip() == "command.return":
        tail = [body[-1]]
        body = body[:-1]
        while body and body[-1].strip() == "":
            body.pop()
    starts = [i for i, l in enumerate(body) if RE_SLOT.match(l)]
    groups = []
    for i, s in enumerate(starts):
        e = starts[i + 1] - 1 if i + 1 < len(starts) else len(body) - 1
        groups.append((RE_SLOT.match(body[s]).group(1), s, e, body))
    head = body[:starts[0]] if starts else body
    return head, groups, tail


def groups_of(unit):
    """[(slot_name, start_idx, end_idx)] for a body, indices relative to the body."""
    head, groups, tail = body_parts(unit)
    return [(n, s, e) for n, s, e, _ in groups]


def reduce_body(unit, layers):
    """Return (body_lines, kept_slot_names, kept_far_layers) for one command.

    A command without layer groups is returned untouched (`kept` is None).
    """
    head, groups, tail = body_parts(unit)
    if not groups:
        return unit.lines, None, []                 # untouched (prep / dflash commands)
    body = groups[0][3]
    far = [g for g in groups
           if any(FAR_LAUNCH in body[i] for i in range(g[1], g[2] + 1))]
    if not far:
        die("command %s has %d layer groups but none contains `%s`; refusing to "
            "reduce (the far path would disappear)" % (unit.name, len(groups), FAR_LAUNCH))
    if layers > len(far):
        die("command %s has %d far-bearing groups, cannot keep %d layers"
            % (unit.name, len(far), layers))
    keep = far[:layers]
    out = list(head)
    kept_far_layers = []
    for name, s, e, _ in keep:
        out.extend(body[s:e + 1])
        kept_far_layers.extend(far_layers_of_lines(body[s:e + 1]))
    out.extend(tail)
    return out, [k[0] for k in keep], kept_far_layers


def far_layers_of(lines):
    """The far layer indices materialised by a body (`%fslot_N = index.constant L`)."""
    return far_layers_of_lines(lines)


def far_layers_of_lines(lines):
    return [int(RE_FSLOT.match(l).group(2)) for l in lines if RE_FSLOT.match(l)]


def arena_plane_bytes(lines):
    """Bytes of one (layer, K|V) arena plane, read from the program's own fp8 views.

    arm F stores the KV cache in fp8: ts2 / ts2_rdna4 view one token's K (or V) as
    `view<8x128xf8E4M3>` and the far-side views use `view<8x32x4xf8E4M3>` -- both
    1024 B -- while the far kernel itself reads 8 B rows (`view<8xf8E4M3>`, the 8
    head-bytes of one token) inside that encoding. The fp8 plane size is therefore the
    largest fp8 view of `%arena`: 1024 B per token per plane, and

        arena_bytes = (max_far_layer + 1) * 2 * pool * plane_bytes      # K plane + V plane

    which is the formula the far port's own l1-emu specs used (pool 1280 -> 2.621.440 B
    for one layer). Only fp8 views are measured: `%arena` also carries f32/f16 state for
    other kernels and those are not the KV plane. Refuses if a dimension or element width
    cannot be read.
    """
    sizes = set()
    for l in lines:
        for m in RE_ARENA_VIEW.finditer(l):
            dims = m.group(1).split("x")
            elem, nums = dims[-1], dims[:-1]
            if elem not in ELEM_BYTES:
                die("arena view element type %r has no known width (known: %s)" %
                    (elem, ",".join(sorted(ELEM_BYTES))))
            if any(not n.isdigit() for n in nums):
                die("arena view %r has a dynamic dimension -- the reduced program must "
                    "materialise static tile views" % m.group(0))
            if elem in FP8_TYPES:
                bytes_ = 1
                for n in nums:
                    bytes_ *= int(n)
                sizes.add(bytes_)
    if not sizes:
        die("no fp8 (`f8E4M3`/`f8E5M2`) `buffer.view %arena[...]` line in the program -- "
            "the KV plane size cannot be derived")
    return max(sizes)


def build(program_text, pool, layers, expect_sha):
    raw = program_text
    if expect_sha and sha256_bytes(raw.encode()) != expect_sha:
        die("input sha256 %s != expected %s" % (sha256_bytes(raw.encode()), expect_sha))
    lines = raw.split("\n")

    # R2 -- the pool declaration
    pool_lines = [i for i, l in enumerate(lines) if RE_POOL.match(l) or RE_POOLDEF.match(l)]
    if len(pool_lines) != 1:
        die("expected exactly one @llm.pool declaration, found %d (lines %s)"
            % (len(pool_lines), [i + 1 for i in pool_lines[:4]]))
    m = RE_POOL.match(lines[pool_lines[0]])
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if not (lo <= pool <= hi):
            die("pool %d outside the declared range [%s, %s] for @llm.pool"
                % (pool, lo, hi))
        lines[pool_lines[0]] = "config.def @llm.pool = %d : index" % pool
    else:                                            # already a def: parse its range
        cur = int(RE_POOLDEF.match(lines[pool_lines[0]]).group(1))
        if cur != pool:
            die("@llm.pool is already defined as %d, requested %d" % (cur, pool))

    # R3 -- layer groups; the file is re-assembled from the units so that no
    # index computed before an edit can go stale.
    units, _header = split_units(lines)
    report = []
    rebuilt = []
    kept_far_layers = []
    for u in units:
        new_body, kept, fl = reduce_body(u, layers)
        rebuilt.extend(lines[u.pre_start:u.def_line])      # prelude (module lines)
        rebuilt.append(lines[u.def_line])                  # the command.def line
        rebuilt.extend(new_body)                           # (reduced) body
        rebuilt.append("}")                                # body close
        report.append({"command": u.name,
                       "groups_before": len(groups_of(u)) if kept is not None else 0,
                       "groups_kept": kept if kept is not None else "untouched",
                       "far_layers": fl,
                       "body_lines_before": len(u.lines),
                       "body_lines_after": len(new_body)})
        kept_far_layers.extend(fl)
    last = units[-1]
    rebuilt.extend(lines[last.body_end + 1:])              # trailing module lines
    out_text = "\n".join(rebuilt)

    # The arena the reduced program needs: the highest far layer it still runs, times
    # two planes, times pool x the plane size the far kernel itself declares.
    plane_bytes = arena_plane_bytes(lines)
    if not kept_far_layers:
        die("no far layer survived the reduction")
    max_far_layer = max(kept_far_layers)
    derived = {
        "arena_plane_bytes": plane_bytes,
        "max_far_layer": max_far_layer,
        "arena_bytes": (max_far_layer + 1) * 2 * plane_bytes * pool,
    }
    return out_text, report, derived


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--program", required=True)
    ap.add_argument("--out")
    ap.add_argument("--pool", type=int, default=1280)
    ap.add_argument("--layers", type=int, default=1)
    ap.add_argument("--expect-sha256", default=ARM_F_SHA)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest(a)

    if not a.out:
        die("--out is required (or --selftest)")
    with open(a.program, "r") as f:
        text = f.read()
    out_text, report, derived = build(text, a.pool, a.layers, a.expect_sha256)
    with open(a.out, "w") as f:
        f.write(out_text)
    manifest = {
        "input": os.path.abspath(a.program),
        "input_sha256": sha256_bytes(text.encode()),
        "output": os.path.abspath(a.out),
        "output_sha256": sha256_bytes(out_text.encode()),
        "pool": a.pool,
        "layers_per_command": a.layers,
        "lines_before": len(text.split("\n")),
        "lines_after": len(out_text.split("\n")),
        "derived": derived,
        "commands": report,
    }
    if not a.quiet:
        print(json.dumps(manifest, indent=2))
    mp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "reduced_manifest.json")
    with open(mp, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return 0


def refuse(fn, label):
    """Run fn(), require SystemExit(1) with a REFUSE message; return the message."""
    err = sys.stderr
    sys.stderr = captured = __import__("io").StringIO()
    try:
        rc = fn()
    except SystemExit as e:
        msg = captured.getvalue().strip()
        sys.stderr = err
        if e.code != 1 or "REFUSE" not in msg:
            raise AssertionError("%s: exited %s with %r" % (label, e.code, msg))
        return msg
    finally:
        sys.stderr = err
    raise AssertionError("%s: expected refusal, rc=%s" % (label, rc))


def selftest(a):
    with open(a.program, "r") as f:
        text = f.read()
    good = sha256_bytes(text.encode())
    cases = []

    # 1. wrong source hash
    bad = text + "\n// mutation\n"
    cases.append(refuse(lambda: build(bad, a.pool, a.layers, good), "wrong input sha"))
    # 2. pool below the declared range
    cases.append(refuse(lambda: build(text, 15, a.layers, good), "pool < range.low"))
    # 3. pool above the declared range
    cases.append(refuse(lambda: build(text, 2147483585, a.layers, good), "pool > range.high"))
    # 4. more layers than far-bearing groups (8 per command)
    cases.append(refuse(lambda: build(text, a.pool, 9, good), "layers=9 > 8 far groups"))
    # 5. a program whose pool declaration is missing
    nobody = "\n".join(l for l in text.split("\n") if not RE_POOL.match(l))
    cases.append(refuse(lambda: build(nobody, a.pool, a.layers,
                                      sha256_bytes(nobody.encode())), "no @llm.pool decl"))
    # 6. determinism: two builds are byte-identical
    t1, _, _d1 = build(text, a.pool, a.layers, good)
    t2, _, _d2 = build(text, a.pool, a.layers, good)
    if t1 != t2:
        raise AssertionError("determinism: two builds differ")
    cases.append("determinism PASS (output sha %s)" % sha256_bytes(t1.encode())[:12])
    # 7. the rebuilt program is a subset: the pool def is present exactly once and
    #    every surviving far launch is preceded by a far_zero launch in the body.
    lines = t1.split("\n")
    if sum(1 for l in lines if RE_POOLDEF.match(l)) != 1:
        raise AssertionError("pool def count != 1")
    units, _ = split_units(t1.split("\n"))
    for u in units:
        if a.layers and groups_of(u) and u.name in ("llm_advance", "llm_verify"):
            body = u.lines
            fz = [i for i, l in enumerate(body) if "kernel.launch @g_ink_far_zero[" in l]
            fa = [i for i, l in enumerate(body) if FAR_LAUNCH in l]
            if len(fz) < len(fa):
                raise AssertionError("%s: %d far launches but %d far_zero launches"
                                     % (u.name, len(fa), len(fz)))
            for i_fa in fa:
                if not any(i_fz < i_fa for i_fz in fz):
                    raise AssertionError("%s: a far launch precedes every far_zero" % u.name)
    cases.append("order PASS (every kept far launch follows a far_zero launch)")

    print("gen_reduced: selftest PASS (%d cases)" % len(cases))
    for c in cases:
        print("  -", c if isinstance(c, str) else c.replace("\n", " ")[:120])
    return 0


if __name__ == "__main__":
    sys.exit(main())
