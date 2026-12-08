#!/usr/bin/env python3
"""Peel probe: what does the Reader say about @g_kv_offset8's body, inlined?

Each variant is the deployed body (apu/llm.loom:37-62, program sha256
c8ab834b...) with the minimal edit that answers the PREVIOUS variant's first
refusal, so the sequence of refusals is the construct list of the body, each
step carrying the Reader's own words.  Scaffold edits (constant offsets,
assume-renames, a constant physical page) are marked in each file and are
analysis scaffolding, not claims that the edited form is what production runs.

Run:  python3 peel_probe.py            (needs the lark checkout; bounded, no card)
"""
import json
import os
import sys

sys.path.insert(0, "/home/user/projects/lean-kernel/tmp/lark")
from lark_kernels.ir import Task, Refusal  # noqa: E402
from lark_kernels import loom  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

# Task pins: the five index launch arguments specialised the way a caller's
# own index.assume contracts would specialise them (see NOTES.md "peel" table).
PINS = {"row": 1, "position": 17, "blocks": 4, "plane": 0, "pool": 64}

HEAD = """kernel.def export("k_kv_offset8_probe") @k_kv_offset8_probe(%origins: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) {
  %c1 = index.constant 1 : index
  %c32 = index.constant 32 : index
  kernel.launch.config workgroups(%c1, %c1, %c1) workgroup_size(%c32, %c1, %c1) : index
} launch(%origins: buffer, %out: buffer, %row: index, %position: index, %blocks: index, %plane: index, %pool: index) {
"""

# The deployed body verbatim (llm.loom:38-61), func.return included.
BODY_VERBATIM = """  %c1 = index.constant 1 : index
  %c16 = index.constant 16 : index
  %record_stride = index.constant 40 : offset
  %position_bytes = index.constant 1024 : offset
  %bounded_row = index.assume %row [range(%row, 0, 2147483646)] : index
  %bounded_position = index.assume %position [range(%position, 0, 1048575)] : index
  %record_offset = index.scale %bounded_row, %record_stride : index, offset -> offset
  %records = buffer.view %origins[%record_offset] : buffer -> view<5xi64>
  %map64 = view.load %records[4] : view<5xi64> -> i64
  %map_bound = scalar.assume %map64 [range(%map64, 0, 9223372036854775807)] : i64
  %map_origin = index.cast %map_bound : i64 to offset
  %page_value = index.div %bounded_position, %c16 : index
  %last = index.sub %blocks, %c1 : index
  %page = index.assume %page_value [range(%page_value, 0, %last), lt(%page_value, %blocks)] : index
  %map = buffer.view %origins[%map_origin] : buffer -> view<[%blocks]xi32>
  %physical32 = view.load %map[%page] : view<[%blocks]xi32> -> i32
  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32
  %physical = index.cast %bounded_physical : i32 to index
  %page_base = index.mul %physical, %c16 : index
  %within = index.rem %bounded_position, %c16 : index
  %slot = index.add %page_base, %within : index
  %plane_slot = index.madd %plane, %pool, %slot : index
  %bytes = index.scale %plane_slot, %position_bytes : index, offset -> offset
  func.return %bytes : offset
}"""


def task(buf_dtype="int32", buf_shape=(5,)):
    return Task.parse(json.dumps({
        "name": "kv_offset8_probe", "entry": "k_kv_offset8_probe", "language": "loom",
        "buffers": [{"name": "origins", "role": "input", "shape": list(buf_shape),
                     "dtype": buf_dtype},
                    # The task schema requires at least one output; the probe
                    # body reads only, so this buffer is never touched.
                    {"name": "out", "role": "output", "shape": [1], "dtype": "float32"}],
        "launch": {"grid": 1, "block": 32, "warp": 32},
        "fuel": [128, 16, 16, 16],
        "pins": PINS,
    }))


VARIANTS = {}

# P0: verbatim body.  Expected: the first buffer.view's data-dependent offset.
VARIANTS["P0_verbatim"] = (HEAD + BODY_VERBATIM, task())

# P1: answer P0 -- the record view's offset becomes the pinned constant 0.
#     SCAFFOLD: %record_offset replaced by %zero; everything else verbatim.
VARIANTS["P1_offset0"] = (HEAD + BODY_VERBATIM.replace(
    "  %records = buffer.view %origins[%record_offset] : buffer -> view<5xi64>",
    "  %zero = index.constant 0 : offset\n"
    "  %records = buffer.view %origins[%zero] : buffer -> view<5xi64>",
), task())

# P2: answer P1 -- the record view's element type becomes i32 (the task cannot
#     declare i64 at all; DTYPES has no i64).  SCAFFOLD: view<5xi64> -> view<5xi32>
#     on both the view and the load, task buffer int32.
p2 = BODY_VERBATIM.replace(
    "  %records = buffer.view %origins[%record_offset] : buffer -> view<5xi64>",
    "  %zero = index.constant 0 : offset\n"
    "  %records = buffer.view %origins[%zero] : buffer -> view<5xi32>",
).replace(
    "  %map64 = view.load %records[4] : view<5xi64> -> i64",
    "  %map64 = view.load %records[4] : view<5xi32> -> i32",
)
VARIANTS["P2_i32view"] = (HEAD + p2, task())

# P3: answer P2 -- the scalar.assume lines go (their only purpose is to feed
#     the casts below; see NOTES).  SCAFFOLD: both scalar.assume lines deleted,
#     the casts point at the load results directly, and the i64 cast keeps its
#     deployed spelling (i64 to offset) against an i32-named value.
p3 = (BODY_VERBATIM
      .replace("  %records = buffer.view %origins[%record_offset] : buffer -> view<5xi64>",
               "  %zero = index.constant 0 : offset\n"
               "  %records = buffer.view %origins[%zero] : buffer -> view<5xi32>")
      .replace("  %map64 = view.load %records[4] : view<5xi64> -> i64",
               "  %map64 = view.load %records[4] : view<5xi32> -> i32")
      .replace("  %map_bound = scalar.assume %map64 [range(%map64, 0, 9223372036854775807)] : i64\n", "")
      .replace("  %map_origin = index.cast %map_bound : i64 to offset",
               "  %map_origin = index.cast %map64 : i64 to offset")
      .replace("  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32\n", "")
      .replace("  %physical = index.cast %bounded_physical : i32 to index",
               "  %physical = index.cast %physical32 : i32 to index"))
VARIANTS["P3_no_scalar_assume"] = (HEAD + p3, task())

# P4: the map half alone (the records half is dead once %map_origin is
#     scaffolded to 0): %map_origin -> %zero, %blocks specialised by an
#     assume-rename as a caller's contract would, task buffer [4] int32.
#     SCAFFOLD: offset 0, assume-renames, view shape [%blocks4].
P4 = HEAD + """  %c1 = index.constant 1 : index
  %c16 = index.constant 16 : index
  %zero = index.constant 0 : offset
  %position_bytes = index.constant 1024 : offset
  %bounded_position = index.assume %position [range(%position, 0, 1048575)] : index
  %blocks4 = index.assume %blocks [range(%blocks, 4, 4)] : index
  %plane0 = index.assume %plane [range(%plane, 0, 1)] : index
  %pool64 = index.assume %pool [range(%pool, 0, 64)] : index
  %page_value = index.div %bounded_position, %c16 : index
  %last = index.sub %blocks4, %c1 : index
  %page = index.assume %page_value [range(%page_value, 0, %last), lt(%page_value, %blocks4)] : index
  %map = buffer.view %origins[%zero] : buffer -> view<[%blocks4]xi32>
  %physical32 = view.load %map[%page] : view<[%blocks4]xi32> -> i32
  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32
  %physical = index.cast %bounded_physical : i32 to index
  %page_base = index.mul %physical, %c16 : index
  %within = index.rem %bounded_position, %c16 : index
  %slot = index.add %page_base, %within : index
  %plane_slot = index.madd %plane0, %pool64, %slot : index
  %bytes = index.scale %plane_slot, %position_bytes : index, offset -> offset
  kernel.return
}"""
# (assume-renames stand in for the caller's own index.assume contracts on
# %blocks/%plane/%pool -- a bare task pin does not bind an index value; only
# an assume does.  P4's interest is the scalar.assume + cast wall, which fires
# before any of them matters.)
VARIANTS["P4_map_half"] = (P4, task(buf_shape=(4,)))

# P5: answer P4 -- the scalar.assume on the loaded page entry goes; the cast
#     of the loaded value to an index is the wall the model names.
P5 = P4.replace(
    "  %bounded_physical = scalar.assume %physical32 [range(%physical32, 0, 134217727)] : i32\n", "")
P5 = P5.replace("  %physical = index.cast %bounded_physical : i32 to index",
                "  %physical = index.cast %physical32 : i32 to index")
VARIANTS["P5_loaded_cast"] = (P5, task(buf_shape=(4,)))

# P6: answer P5 -- SCAFFOLD: the loaded physical page is replaced by a pinned
#     constant (what a task that knows the page table could do).  Everything
#     left is existing Index algebra; func.return is the inlining artefact.
P6 = P5.replace("  %physical = index.cast %physical32 : i32 to index",
                "  %physical = index.cast %phys_const : i32 to index\n"
                "  %phys_const = scalar.constant 2 : i32")
# scalar.constant must precede the cast that names it
P6 = (P6.replace("  %physical = index.cast %phys_const : i32 to index\n"
                 "  %phys_const = scalar.constant 2 : i32",
                 "  %phys_const = scalar.constant 2 : i32\n"
                 "  %physical = index.cast %phys_const : i32 to index"))
VARIANTS["P6_const_physical"] = (P6, task(buf_shape=(4,)))


def main():
    npass = 0
    for name in sorted(VARIANTS):
        src, t = VARIANTS[name]
        path = os.path.join(HERE, f"{name}.loom")
        with open(path, "w") as fh:
            fh.write(src + "\n")
        try:
            loom.Reader(src, t).read()
            verdict = "ACCEPTED"
        except Refusal as e:
            verdict = f"REFUSED {e.code}: {e.detail}"
        except Exception as e:
            verdict = f"ERROR {type(e).__name__}: {e}"
        print(f"{name}: {verdict}")
        npass += 1
    return 0 if npass == len(VARIANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
