#!/usr/bin/env python3
"""mkw13b.py — W13-B: the in-package Loom half of the host-side `records[2]` write.

    python3 mkw13b.py            # both variants + both patches + artifacts.sha256
    python3 mkw13b.py exact      # only the +2-line variant
    python3 mkw13b.py dual       # only the shape-detecting variant

Input (pinned, abort otherwise)
    /home/user/projects/loom-optimized/tmp/w10a-deploy/control.loom
        sha256 ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
    The *deployed* control program of the Inkling-2-Mini-fp8kv package: docs/
    CARD-DEPLOY-CONFIG.md:26 and programs/MANIFEST.md record control `ebe653e0…`, and it
    was re-hashed from the live package on casper on 2026-12-16 (REPORT.md §2).

The contract being implemented (W11-A CONTRACT-RECORDS2.md §2)
    records[2] = cov (i64, one field of the 40-byte origins row); HOST-written at each SWA
    ring rotation / row invalidation, cov := S. The host cannot express it today: the
    host->program channel — `TEXT_HOST_STATE_BINDINGS`, sized `4ull * row_count * 8` in
    control.c:68 and written `count++ * 32` per row in model.c:1149 — carries four fields,
    and @encode_state maps them onto rows[0]/[1]/[3], skipping [2] (W12-B REPORT.md). The
    C half adds `record + 32` (a fifth field); this file generates the Loom half that
    consumes it.

  exact — W12-B's prescription: widen the bindings view from 4 to 5 fields and add the
          cov load + the records[2] store. W12-B sized the Loom half at "2 lines"; it is
          7 touched lines — 5 modified (the `view` definition *and* all four `view.load`
          annotations, which each name their view type) plus the 2 added lines. See
          REPORT.md §4 for the correction.
          Correct only when the C half ships with it: with a 32-byte record,
          `view<[%length]x5xi64>` overflows the bindings buffer whenever
          count > 4/5 * row_count and silently aliases row i to byte 40i otherwise.

  dual  — the staging-safe form: the legacy 4-field body survives verbatim inside an
          `else` region, and a 5-field body is selected at runtime by the record width,
          which is recoverable inside the function:
              row_count     == buffer.length(%origins) / 40    (lines 2466-2468; exact —
                                 storage.loom:67-68 sizes the origins table at rows * 40)
              bytes_per_row == buffer.length(%bindings) / row_count   -> 32 or 40
          32 -> today's behaviour byte-for-byte; 40 -> the contract. Never a regression,
          which is the W11-A staging rule ("the fix is a no-op, never a regression").
          It costs one extra op, `buffer.length %bindings`; REPORT.md §5 records what that
          op does to the per-root compile result.

Every assumption is asserted before writing anything; output is byte-deterministic (no
timestamps), so re-running reproduces identical hashes.
"""

import difflib
import hashlib
import os
import re
import sys

ROOT = "/home/user/projects/loom-optimized"
BASE = os.path.join(ROOT, "tmp/w10a-deploy/control.loom")
BASE_PIN = "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633"
HERE = os.path.dirname(os.path.abspath(__file__))

FUNC_LINE = 2459          # `func.def public @encode_state(%bindings, %count, %origins) {`
PROLOGUE_END = 2470       # `  %capacity = index.cast %bounded_capacity : i64 to index`
LEGACY_FIRST = 2471       # `  %records = buffer.view %bindings[%origin] ... x4xi64`
LEGACY_LAST = 2484        # `  }` closing the legacy scf.for
FUNC_RET = 2485           # `  func.return`
FUNC_CLOSE = 2486         # `}` closing the function

EXPECTED = {
    FUNC_LINE: "func.def public @encode_state(%bindings: buffer, %count: i32, %origins: buffer) {",
    2460: "  %origin = index.constant 0 : offset",
    2461: "  %c0 = index.constant 0 : index",
    2462: "  %c1 = index.constant 1 : index",
    2463: "  %bounded_count = scalar.assume %count [range(%count, 1, 2147483647)] : i32",
    2464: "  %length = index.cast %bounded_count : i32 to index",
    2465: "  %origin_length = buffer.length %origins",
    2466: "  %origin_length64 = index.cast %origin_length : offset to i64",
    2467: "  %stride = scalar.constant 40 : i64",
    2468: "  %capacity64 = scalar.divui %origin_length64, %stride : i64",
    2469: "  %bounded_capacity = scalar.assume %capacity64 [range(%capacity64, 1, 2147483647)] : i64",
    PROLOGUE_END: "  %capacity = index.cast %bounded_capacity : i64 to index",
    LEGACY_FIRST: "  %records = buffer.view %bindings[%origin] : buffer -> view<[%length]x4xi64>",
    2472: "  %rows = buffer.view %origins[%origin] : buffer -> view<[%capacity]x5xi64>",
    2473: "  scf.for %i = [%c0 to %length step %c1] {",
    2474: "    %row64 = view.load %records[%i, 0] : view<[%length]x4xi64> -> i64",
    2475: "    %row_bound = scalar.assume %row64 [range(%row64, 0, 2147483646)] : i64",
    2476: "    %row_value = index.cast %row_bound : i64 to index",
    2477: "    %row = index.assume %row_value [lt(%row_value, %capacity)] : index",
    2478: "    %read = view.load %records[%i, 1] : view<[%length]x4xi64> -> i64",
    2479: "    %write = view.load %records[%i, 2] : view<[%length]x4xi64> -> i64",
    2480: "    %position = view.load %records[%i, 3] : view<[%length]x4xi64> -> i64",
    2481: "    view.store %read, %rows[%row, 0] : i64, view<[%capacity]x5xi64>",
    2482: "    view.store %write, %rows[%row, 1] : i64, view<[%capacity]x5xi64>",
    2483: "    view.store %position, %rows[%row, 3] : i64, view<[%capacity]x5xi64>",
    LEGACY_LAST: "  }",
    FUNC_RET: "  func.return",
    FUNC_CLOSE: "}",
}

VARIANTS = {
    "exact": ("casper-deployed.w13b-control-cov-exact.loom", "w13b-control-cov-exact.patch"),
    "dual": ("casper-deployed.w13b-control-cov-dual.loom", "w13b-control-cov-dual.patch"),
}


def die(msg: str) -> None:
    sys.stderr.write(f"mkw13b: ABORT: {msg}\n")
    sys.exit(1)


def sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def text_count(lines: list[str], probe: str) -> int:
    return sum(1 for l in lines if probe in l)


def load_base() -> list[str]:
    """Read the pinned base and assert the function is exactly as W11-A/W12-B describe."""
    if not os.path.isfile(BASE):
        die(f"base missing: {BASE}")
    got = sha256(BASE)
    if got != BASE_PIN:
        die(f"base sha {got} != pinned {BASE_PIN}")
    lines = open(BASE, "r", encoding="utf-8").read().split("\n")
    for num, want in sorted(EXPECTED.items()):
        if lines[num - 1] != want:
            die(f"line {num}: {lines[num - 1]!r} != expected {want!r}")
    if text_count(lines, "func.def public @encode_state(") != 1:
        die("@encode_state is not defined exactly once in the base")
    if text_count(lines, "buffer.view %bindings[%origin]") != 1:
        die("the bindings view is not unique in the base")
    return lines


def emit(base_lines: list[str], variant: str, body: list[str]) -> tuple[str, str]:
    """Write the artifact + its patch from a patched `body` (the function minus its
    `func.return` and closing brace, which are copied verbatim from the base)."""
    name, patch_name = VARIANTS[variant]
    out_lines = (base_lines[:FUNC_LINE - 1] + body
                 + [base_lines[FUNC_RET - 1], base_lines[FUNC_CLOSE - 1]]
                 + base_lines[FUNC_CLOSE:])
    out = "\n".join(out_lines)
    path = os.path.join(HERE, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(out)
    with open(os.path.join(HERE, patch_name), "w", encoding="utf-8") as fh:
        fh.write("\n".join(difflib.unified_diff(
            base_lines, out_lines, fromfile="control.loom (deployed, ebe653e0...)",
            tofile=name, lineterm="")) + "\n")
    return path, sha256(path)


def check_fn(fn: str, rows: list[tuple[str, int]]) -> None:
    for probe, want in rows:
        n = fn.count(probe)
        if n != want:
            die(f"census: {probe!r} occurs {n} times, want {want}")


# ---------------------------------------------------------------- variant: exact ----
def build_exact(lines: list[str]) -> tuple[str, str]:
    """W12-B verbatim: widen the bindings view 4 -> 5 and add the records[2] store."""
    base_fn = "\n".join(lines[FUNC_LINE - 1:FUNC_CLOSE])
    if "view<[%length]x5xi64>" in base_fn:
        die("exact: the base function already has a 5-field bindings view")
    if re.search(r"\b%cov\b", base_fn):
        die("exact: %cov already exists in the base function")
    body: list[str] = []
    modified = 0
    for num in range(FUNC_LINE, LEGACY_LAST + 1):
        line = lines[num - 1]
        if "view<[%length]x4xi64>" in line:   # the view + its four load annotations
            line = line.replace("view<[%length]x4xi64>", "view<[%length]x5xi64>")
            modified += 1
        body.append(line)
        if num == 2480:              # after `%position = view.load %records[%i, 3]`
            body.append("    %cov = view.load %records[%i, 4] : view<[%length]x5xi64> -> i64")
        if num == 2482:              # after `view.store %write, %rows[%row, 1]`
            body.append("    view.store %cov, %rows[%row, 2] : i64, view<[%capacity]x5xi64>")
    fn = "\n".join(body + [lines[FUNC_RET - 1], lines[FUNC_CLOSE - 1]])
    if modified != 5:
        die(f"exact: expected to re-type 5 lines (the view + 4 loads), re-typed {modified}")
    check_fn(fn, [
        ("view<[%length]x4xi64>", 0),        # no 4-field view or load survives here
        ("view<[%length]x5xi64>", 6),        # 1 view + 5 loads ([0]..[4])
        ("view<[%capacity]x5xi64>", 5),      # 1 rows view + 4 stores ([0]..[3])
        ("view.store", 4),                   # rows [0], [1], [2], [3]
        ("view.store %cov, %rows[%row, 2]", 1),   # THE contract write
        ("scf.for", 1),
        ("func.return", 1),
    ])
    if fn.count("{") != fn.count("}"):
        die(f"exact: brace imbalance {fn.count('{')} vs {fn.count('}')}")
    if len(body) != (LEGACY_LAST - FUNC_LINE + 1) + 2:
        die(f"exact: expected {LEGACY_LAST - FUNC_LINE + 3} body lines, got {len(body)}")
    return emit(lines, "exact", body)


# ---------------------------------------------------------------- variant: dual -----
DUAL_DETECT = [
    "  // W13-B: records[2] (`cov`, CONTRACT-RECORDS2.md §2) is a host-side value; the",
    "  // host publishes it in the bindings record at byte 32 once that record is 40 bytes",
    "  // wide (model.c:1149 `count++ * 32` -> `count++ * 40` plus the `record + 32`",
    "  // store; control.c:68 `4ull * state->row_count * sizeof(int64_t)` -> `5ull * ...`).",
    "  // Recover the record width instead of assuming it:",
    "  //   row_count == buffer.length(%origins) / 40   (the two lines above)",
    "  //   bytes_per_row == buffer.length(%bindings) / row_count  -> 32 or 40",
    "  // 40 -> publish cov; anything else -> publish exactly what is published today.",
    "  %w13b_bytes = buffer.length %bindings",
    "  %w13b_bytes64 = index.cast %w13b_bytes : offset to i64",
    "  %w13b_row_bytes = scalar.divui %w13b_bytes64, %capacity64 : i64",
    "  %w13b_cov_bytes = scalar.constant 40 : i64",
    "  // scalar.cmpi's type annotation is the operand type; the result is i1.",
    "  %w13b_has_cov = scalar.cmpi eq, %w13b_row_bytes, %w13b_cov_bytes : i64",
    "  scf.if %w13b_has_cov {",
    "    %w13b_records = buffer.view %bindings[%origin] : buffer -> view<[%length]x5xi64>",
    "    %w13b_rows = buffer.view %origins[%origin] : buffer -> view<[%capacity]x5xi64>",
    "    scf.for %w13b_i = [%c0 to %length step %c1] {",
    "      %w13b_row64 = view.load %w13b_records[%w13b_i, 0] : view<[%length]x5xi64> -> i64",
    "      %w13b_rowb = scalar.assume %w13b_row64 [range(%w13b_row64, 0, 2147483646)] : i64",
    "      %w13b_rowv = index.cast %w13b_rowb : i64 to index",
    "      %w13b_row = index.assume %w13b_rowv [lt(%w13b_rowv, %capacity)] : index",
    "      %w13b_read = view.load %w13b_records[%w13b_i, 1] : view<[%length]x5xi64> -> i64",
    "      %w13b_write = view.load %w13b_records[%w13b_i, 2] : view<[%length]x5xi64> -> i64",
    "      %w13b_pos = view.load %w13b_records[%w13b_i, 3] : view<[%length]x5xi64> -> i64",
    "      // records[2] := the fifth field of the bindings record, i.e. exactly the value",
    "      // the host published for this row (CONTRACT-RECORDS2.md §2, `cov := S`).",
    "      %w13b_cov = view.load %w13b_records[%w13b_i, 4] : view<[%length]x5xi64> -> i64",
    "      view.store %w13b_read, %w13b_rows[%w13b_row, 0] : i64, view<[%capacity]x5xi64>",
    "      view.store %w13b_write, %w13b_rows[%w13b_row, 1] : i64, view<[%capacity]x5xi64>",
    "      view.store %w13b_cov, %w13b_rows[%w13b_row, 2] : i64, view<[%capacity]x5xi64>",
    "      view.store %w13b_pos, %w13b_rows[%w13b_row, 3] : i64, view<[%capacity]x5xi64>",
    "    }",
    "  } else {",
]
DUAL_NEW_SSA = ["%w13b_bytes", "%w13b_bytes64", "%w13b_row_bytes", "%w13b_cov_bytes",
                "%w13b_has_cov", "%w13b_records", "%w13b_rows", "%w13b_i", "%w13b_row64",
                "%w13b_rowb", "%w13b_rowv", "%w13b_row", "%w13b_read", "%w13b_write",
                "%w13b_pos", "%w13b_cov"]


def build_dual(lines: list[str]) -> tuple[str, str]:
    """Runtime record-width detection; the legacy body survives verbatim in `else`."""
    base_text = "\n".join(lines)
    if text_count(lines, "buffer.length %bindings") != 0:
        die("dual: the base already reads buffer.length %bindings")
    if "view<[%length]x5xi64>" in "\n".join(lines[FUNC_LINE - 1:FUNC_CLOSE]):
        die("dual: the base function already has a 5-field bindings view")
    for name in DUAL_NEW_SSA:
        if re.search(rf"\b{re.escape(name)}\b", base_text):
            die(f"dual: SSA name {name} already present in the base")
    legacy = lines[LEGACY_FIRST - 1:LEGACY_LAST]
    if legacy[0] != EXPECTED[LEGACY_FIRST] or legacy[-1] != EXPECTED[LEGACY_LAST]:
        die("dual: the legacy body slice moved")
    legacy_indented = ["  " + l if l.strip() else l for l in legacy]
    body = lines[FUNC_LINE - 1:PROLOGUE_END] + DUAL_DETECT + legacy_indented + ["  }"]
    fn = "\n".join(body + [lines[FUNC_RET - 1], lines[FUNC_CLOSE - 1]])
    check_fn(fn, [
        ("buffer.view %bindings[%origin] : buffer -> view<[%length]x4xi64>", 1),
        ("buffer.view %bindings[%origin] : buffer -> view<[%length]x5xi64>", 1),
        ("buffer.length %bindings", 1),
        ("buffer.length %origins", 1),
        ("view<[%length]x4xi64>", 5),          # every base occurrence preserved
        ("view<[%length]x5xi64>", 6),          # 1 view + 5 loads
        ("view<[%capacity]x5xi64>", 9),        # 2 views + 3 legacy + 4 contract stores
        ("scf.if %w13b_has_cov {", 1),
        ("scf.for", 2),
        ("view.store", 7),                     # 3 legacy + 4 contract
        ("view.store %w13b_cov,", 1),          # THE contract write
        ("func.return", 1),
    ])
    if fn.count("{") != fn.count("}"):
        die(f"dual: brace imbalance {fn.count('{')} vs {fn.count('}')}")
    for name in DUAL_NEW_SSA:
        if fn.count(name) < 1:
            die(f"dual: SSA name {name} missing from the patched function")
    return emit(lines, "dual", body)


def main() -> None:
    argv = sys.argv[1:] or ["exact", "dual"]
    for w in argv:
        if w not in VARIANTS:
            die(f"unknown variant {w!r} (want exact|dual)")
    lines = load_base()
    made = [(w,) + (build_exact(lines) if w == "exact" else build_dual(lines)) for w in argv]

    # The second variant may not have been regenerated in this run; hash whatever exists
    # so artifacts.sha256 always covers the whole lane.
    for w, (name, patch) in VARIANTS.items():
        if w not in argv:
            for f in (name, patch):
                if not os.path.isfile(os.path.join(HERE, f)):
                    die(f"{f} missing — run `python3 mkw13b.py` without arguments")
    tracked = [
        "REPORT.md",
        "mkw13b.py",
        "bin/compile-all.sh",
        "bin/parity.py",
        VARIANTS["exact"][0], VARIANTS["exact"][1],
        VARIANTS["dual"][0], VARIANTS["dual"][1],
        "build/sweep.log",
        "build/parity.txt",
    ]
    missing = [f for f in tracked if not os.path.isfile(os.path.join(HERE, f))]
    if missing:
        die(f"missing for the manifest: {', '.join(missing)}")
    rows = [f"{sha256(BASE)}  {BASE}"]                       # the pin, by absolute path
    rows += [f"{sha256(os.path.join(HERE, f))}  {f}" for f in tracked]
    with open(os.path.join(HERE, "artifacts.sha256"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(rows) + "\n")
    print("\n".join(rows))
    for w, path, digest in made:
        print(f"built {w}: {os.path.basename(path)} {digest}")


if __name__ == "__main__":
    main()
