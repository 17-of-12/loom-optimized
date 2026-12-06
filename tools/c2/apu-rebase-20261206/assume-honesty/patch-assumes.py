#!/usr/bin/env python3
"""patch-assumes.py - narrow a program's KV plane/pool `index.assume`s to its storage's geometry.

Why. The arena gate bounds every KV address by the assumes that feed its index expression,
`scale(madd(plane, pool, slot), position_bytes)` (AGENTS.md trap 46: a `kernel.def` parameter with
no honest `index.assume` is a defect class; a range looser than the arena the service hands out
makes the program claim more arena than it is billed). The rebased program carries the
*reference's* ranges - `layer 0..47` (so `plane = layer * 2` reaches plane 94) and
`pool 1..2147483584` - while its own storage declares 16 planes of pool 4,194,304 at
1,024 B/plane. The gate reports max_offset 408,223,235,072 against a 68,719,476,736-byte arena and
refuses the triple with OUT_OF_BOUNDS.

Two rules, and nothing else (every emitted line is justified in the JSON report it writes):

  PLANE  An assume whose value is *used as a KV plane index* is narrowed to the highest index the
         region can hold. The use is recognized only in the three forms the fleet writes:
             %k_plane = index.mul %layer, %c2          (2 planes per layer, layer-major K then V)
             %k_plane = index.madd %layer, %pool, ...  (plane * pool + slot)
             func.call @g_kv_offset8(..., %plane, %pool)   (the callee's `plane` parameter)
         With `planes` planes and `k` planes per layer the ceiling is `(planes - 1) // k`; for the
         1,024 B/plane region (16 planes, k = 2) that is `0..7`. `range(v, lo, hi)` is inclusive on
         both ends (tmp/lark/lark_kernels/loom.py:505), so `0..7` means the eight layers the region
         holds. The lower bound is never moved: only an upper bound the region cannot address.
         An assume on a value that is NOT a plane index (`%rows`, `%tokens`, `%blocks_arg`, a query
         head, a channel, a byte offset) is left exactly as the reference wrote it.

  POOL   An assume on a pool-named value (`_is_pool_name`: pool / pool_arg / kv_pool / pool_size)
         is narrowed to the pool the storage passes for the region the kernel addresses:
         `min(current_hi, region.pool)`. 4,194,304 = 2^22 for every 1,024 B/plane (kv) kernel -
         the deck's own arithmetic: 4 rows x 196,608 context = 786,432 slots <= 2^22, and
         2^22 slots x 16 planes x 1,024 B = 68,719,476,736 B = the serve-time memory_bytes.
         For a 2,048 B/plane x 2-plane (draft) region the storage passes 16,777,216 = 2^24, so a
         drafter kernel gets 2^24: narrowing it to 2^22 would be a false contract the gate refuses
         with POOL_NOT_ADMITTED, because 2^22 is the *kv* pool, not the drafter's.

Usage: patch-assumes.py SOURCE.loom STORAGE.loom [OUT.loom] [--rows N] [--context N]
                                                  [--memory-bytes N] [--dry-run]
"""
import argparse
import importlib.util
import json
import os
import re

GATE = "/home/user/projects/lean-kernel/scripts/arena-geometry-check.py"
_spec = importlib.util.spec_from_file_location("arena_geometry_check", GATE)
agc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agc)

RE_ASSUME = re.compile(r"^\s*(%[A-Za-z0-9_]+)\s*=\s*(?:index|scalar)\.assume\s+(%[A-Za-z0-9_]+)"
                       r"\s*(\[[^\]]*\])")
RE_RANGE = re.compile(r"range\(\s*(%[A-Za-z0-9_]+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
RE_MUL_PLANE = re.compile(r"^\s*(%[A-Za-z0-9_]*plane[A-Za-z0-9_]*)\s*=\s*index\.mul\s+"
                          r"(%[A-Za-z0-9_]+)\s*,\s*(%c?(\d+)|\d+)\b", re.I)
RE_MADD_PLANE = re.compile(r"^\s*(%[A-Za-z0-9_]*plane[A-Za-z0-9_]*)\s*=\s*index\.maddi?\s+"
                           r"(%[A-Za-z0-9_]+)\s*,\s*(%[A-Za-z0-9_]+)\s*,")
RE_CALL = re.compile(r"=\s*func\.call\s+(@[A-Za-z0-9_.]+)\(([^)]*)\)")
# names that could plausibly be a KV plane or pool: reported when we leave them alone
NV_LIKE = re.compile(r"(?i)^(layer|layer_id|layers|plane|planes|kv_slot|slot|pool|pool_arg|"
                     r"kv_pool|position|pos|row|rows|token|tokens|block|blocks|page|pages|head|"
                     r"heads|channel|ch)$")


def _first_use(defn, value, assume_line):
    """The first non-assume line that reads `%value`, quoted as the reason it is not a plane."""
    for offset, raw in enumerate(defn.body):
        line_no = defn.line + offset + 1
        if line_no <= assume_line:
            continue
        if re.search(r"(?<![\w])" + re.escape(value) + r"(?![\w])", raw):
            return "first use %d: `%s`" % (line_no, raw.strip()[:90])
    return "no further use in the body"


def assumes(defn):
    """`[(value, subject, lo, hi, line, raw, range_text)]` for every `range(...)` clause in a body.

    `subject` is the value the clause constrains (`range(%pool_arg, ...)`) and `value` the name it
    binds (`%pool`); a body can carry several clauses on one line, so `range_text` is kept to make
    the replacement exact rather than "the first range on that line".
    """
    out = []
    for offset, raw in enumerate(defn.body):
        head = RE_ASSUME.match(raw)
        if not head:
            continue
        for m in RE_RANGE.finditer(head.group(3)):
            out.append((head.group(1), m.group(1), int(m.group(2)), int(m.group(3)),
                        defn.line + offset + 1, raw, m.group(0)))
    return out


def plane_uses(defn, program):
    """`{assumed_value: [(line, planes_per_layer, evidence)]}` for every KV plane index in a body.

    Only the three forms the fleet actually writes count (see the module docstring), so a `%row`,
    `%token`, `%block` or channel assume is never mistaken for a plane.
    """
    uses = {}
    for offset, raw in enumerate(defn.body):
        line = raw.strip()
        line_no = defn.line + offset + 1
        if "index.assume" in line:
            continue
        m = RE_MUL_PLANE.match(line)
        if m:                                              # %k_plane = index.mul %layer, %c2
            uses.setdefault(m.group(2), []).append((line_no, int(m.group(4)), line[:100]))
            continue
        m = RE_MADD_PLANE.match(line)                      # %k_plane = index.madd %layer, %pool, %slot
        if m:
            uses.setdefault(m.group(2), []).append((line_no, 1, line[:100]))
            continue
        m = RE_CALL.search(line)                           # func.call @g_kv_offset8(..., %plane, %pool)
        if m and m.group(1) in program.by_name:
            params = program.by_name[m.group(1)].params
            args = [a.strip().split(":")[0].strip() for a in m.group(2).split(",")]
            for i, p in enumerate(params):
                if p.lstrip("%").lower() == "plane" and i + 1 < len(args):
                    uses.setdefault(args[i + 1], []).append((line_no, 1, line[:100]))
    return uses


def plan(source, storage, rows, context, memory_bytes):
    st = agc.parse_storage(storage)
    regions = {r.pos_bytes: r for r in st.regions}
    deck = agc.Deck(rows=rows, context=context, memory_bytes=memory_bytes, source="cli")
    agc.derive_pools(st, dict(deck.pools), memory_bytes)
    program = agc.parse_program(source)

    patches = []
    left = []
    for defn in program.defs:
        if defn.kind != "kernel":
            continue
        declared = {pos for pos, _n in agc.declared_strides(defn)}
        regions_of = sorted(declared & set(regions))
        planes = plane_uses(defn, program)
        for value, subject, lo, hi, line_no, raw, range_text in assumes(defn):
            # ---- PLANE: the value is used as a KV plane index                              ----
            matches = []
            for pos in regions_of:
                for use_line, per_layer, evidence in planes.get(value, []):
                    matches.append((pos, per_layer, use_line, evidence))
            if matches:
                pos, per_layer, use_line, evidence = min(matches, key=lambda m: regions[m[0]].planes)
                ceiling = (regions[pos].planes - 1) // per_layer
                if ceiling >= hi:
                    continue
                patches.append(_patch(defn, line_no, range_text, subject,
                                      "range(%s, %d, %d)" % (subject, lo, ceiling),
                                      "%d B/plane x %d planes (%s)"
                                      % (pos, regions[pos].planes, regions[pos].name),
                                      "plane index: %d: `%s` -> the region holds %d planes and %d "
                                      "planes per layer, so the highest value is (%d-1)//%d = %d"
                                      % (use_line, evidence, regions[pos].planes, per_layer,
                                         regions[pos].planes, per_layer, ceiling)))
                continue
            if value in planes:
                # a plane index in a kernel that declares no region of this storage (the sconv
                # family reads %layer as a 48-entry tensor dimension, not as a KV plane)
                left.append({"kernel": defn.label, "line": line_no, "subject": subject,
                             "range": range_text,
                             "why": "%s builds a plane index here, but the kernel declares no "
                                    "region of this storage, so no plane ceiling can be derived "
                                    "from it (%s)" % (subject, _first_use(defn, value, line_no))})
                continue
            # ---- POOL: the value is the pool of a declared region                           ----
            pool_regions = [pos for pos in regions_of if _uses_as_pool(defn, value, program, pos)]
            if pool_regions:
                pos = min(pool_regions, key=lambda p: regions[p].pool)
                ceiling = min(hi, regions[pos].pool)
                if ceiling == hi:
                    continue
                patches.append(_patch(defn, line_no, range_text, subject,
                                      "range(%s, %d, %d)" % (subject, lo, ceiling),
                                      "%d B/plane x %d planes (%s)"
                                      % (pos, regions[pos].planes, regions[pos].name),
                                      "pool argument: the storage passes pool %s for this region "
                                      "(arena %s = %d planes x %s x %d B/pos); the declared %s "
                                      "claims %s slots, more than the deck bills"
                                      % (agc.fmt(regions[pos].pool),
                                         agc.fmt(regions[pos].arena_bytes), regions[pos].planes,
                                         agc.fmt(regions[pos].pool), pos, agc.fmt(hi),
                                         agc.fmt(regions[pos].pool))))
                continue
            # ---- neither a plane nor a pool: this assume does not bound a KV address -------
            if NV_LIKE.match(subject.lstrip('%')):
                left.append({"kernel": defn.label, "line": line_no, "subject": subject,
                             "range": range_text,
                             "why": "%s is neither a plane index nor a pool in this kernel "
                                    "(%s); the gate bounds the addresses it does reach with the "
                                    "deck caps, so the reference range is left as written"
                                    % (subject, _first_use(defn, value, line_no))})
    return st, program, patches, left


def _uses_as_pool(defn, value, program, pos_bytes):
    """Does `%value` serve as the pool of the region with `pos_bytes` per position?"""
    for line in defn.body:
        if "index.assume" in line:
            continue
        if re.search(r"index\.(?:mul|muli|scale)\s+" + re.escape(value) + r"\b", line) and \
                _line_matches_region(line, defn, program, pos_bytes):
            return True
        if re.search(r"index\.maddi?\s+\S+\s*,\s*" + re.escape(value) + r"\s*,", line):
            return True
        m = RE_CALL.search(line)
        if m and m.group(1) in program.by_name and \
                value in [a.strip().split(":")[0].strip() for a in m.group(2).split(",")] and \
                _line_matches_region(line, defn, program, pos_bytes):
            return True
    return False


def _line_matches_region(line, defn, program, pos_bytes):
    """True when the line addresses the region: its own constants or the callee's stride say so."""
    if _line_stride(line, defn) in (pos_bytes, None):
        return True
    return False


def _line_stride(line, defn):
    """The per-position byte count a line uses, when the line names one directly."""
    m = re.search(r"index\.(?:mul|muli|scale)\s+%[A-Za-z0-9_]+\s*,\s*(%[A-Za-z0-9_]+|\d+)", line)
    if not m:
        return None
    token = m.group(1)
    if re.fullmatch(r"\d+", token):
        return int(token)
    for offset, raw in enumerate(defn.body):               # resolve the constant in the same body
        c = re.match(r"^\s*(%[A-Za-z0-9_]+)\s*=\s*index\.constant\s+(\d+)\b", raw)
        if c and c.group(1) == token:
            return int(c.group(2))
    return None


def _patch(defn, line_no, range_text, subject, new_range, region, why):
    """One `(file line, old range -> new range)` record, plus the reason it is justified."""
    return {"kernel": defn.label, "line": line_no, "subject": subject, "old": range_text,
            "new": new_range, "region": region, "why": why}


def apply_patches(source, patches, out_path):
    lines = agc.read_program_lines(source)
    for p in patches:
        if p["old"] not in lines[p["line"] - 1]:
            raise SystemExit("PATCH TARGET MOVED: %s line %d does not contain %r"
                             % (p["kernel"], p["line"], p["old"]))
    for p in patches:
        lines[p["line"] - 1] = lines[p["line"] - 1].replace(p["old"], p["new"], 1)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return agc.sha256_file(out_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source")
    ap.add_argument("storage")
    ap.add_argument("out", nargs="?", default="-")
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--context", type=int, default=196608)
    ap.add_argument("--memory-bytes", type=int, default=68719476736)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=("all", "plane", "pool"), default="all",
                    help="apply only the plane (layer) or only the pool patches - used by the "
                         "single-variable controls in ../records")
    args = ap.parse_args()

    st, program, patches, left = plan(args.source, args.storage, args.rows, args.context,
                                      args.memory_bytes)
    if args.only != "all":
        kind = "plane index" if args.only == "plane" else "pool argument"
        patches = [p for p in patches if p["why"].startswith(kind)]
    print("source   %s\n           sha256 %s  (%d definitions, %d kernel.def)"
          % (args.source, agc.sha256_file(args.source), len(program.defs), len(program.kernels)))
    print("storage  %s\n           sha256 %s  regions %s"
          % (args.storage, st.sha256, "; ".join(
              "%s %d B/plane x %d planes pool %s arena %s"
              % (r.name, r.pos_bytes, r.planes, agc.fmt(r.pool), agc.fmt(r.arena_bytes))
              for r in st.regions)))
    print("deck     rows=%d context=%d memory_bytes=%s"
          % (args.rows, args.context, agc.fmt(args.memory_bytes)))
    print("patches  %d assume clause(s); %d other plane/pool-named clauses left as written"
          % (len(patches), len(left)))
    for p in patches:
        print("  %-46s :%-7d %-26s -> %-26s  [%s]"
              % (p["kernel"], p["line"], p["old"], p["new"], p["region"]))
    for e in left:
        print("  %-46s :%-7d %-26s  kept  [%s]"
              % (e["kernel"], e["line"], e["range"], e["why"][:70]))
    if args.dry_run:
        return
    if args.out == "-":
        raise SystemExit("OUT is required unless --dry-run")
    sha = apply_patches(args.source, patches, args.out)
    record = {"schema": "assume-patch/1", "source": os.path.abspath(args.source),
              "source_sha256": agc.sha256_file(args.source), "out": os.path.abspath(args.out),
              "out_sha256": sha, "storage": os.path.abspath(args.storage),
              "storage_sha256": st.sha256,
              "deck": {"rows": args.rows, "context": args.context,
                       "memory_bytes": args.memory_bytes},
              "patches": patches, "left_as_written": left}
    with open(os.path.join(os.path.dirname(os.path.abspath(args.out)), "assumes-patch.json"),
              "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print("wrote    %s\n           sha256 %s  (record %s)"
          % (args.out, sha, os.path.join(os.path.dirname(os.path.abspath(args.out)),
                                         "assumes-patch.json")))


if __name__ == "__main__":
    main()
