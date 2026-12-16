#!/usr/bin/env python3
"""mkw12b.py — W12-B: program-side maintenance of records[2] (cov) on the W11-A program.

Lane W12-B (halogen), 2026-12-16. Question answered by this artifact:
    "determinism fix (a): can the program maintain records[2] cov itself, or is
     host-side required?"

Reads (READ ONLY):
    /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/
        casper-deployed.w8a-combined.loom
            sha256 534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
            (the DEPLOYED llm program: w8a combined, 84,701 lines)
    /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11a-determinism-a/
        casper-deployed.w11a-det.loom
            sha256 ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b
            (W11-A's fix (a)+(b')+(c): the program that READS records[2] and never writes it)

Writes (all under this dir):
    casper-deployed.w12b-cov.loom   W11-A program + the cov STORE (deploy candidate, no card claim)
    w12b-cov.patch                  unified diff w11a-det -> w12b-cov
    artifacts.sha256                hashes of every artifact, inputs included

What this lane ships
--------------------
W11-A's contract (CONTRACT-RECORDS2.md §2) assigns the write `records[2] := S` to the HOST.
This patch performs the same write inside the program, at the one place in the llm program that
both (i) materialises the row's 40-byte record and (ii) acts on the event the marker describes:

    kernel.def export("g_ink_swa_fork_copy_all") @g_ink_swa_fork_copy_all   (w11a :21752)

The store is gated on the LEGACY fork triple `nz_start & at_fork & diff_slot` and not on
W11-A's widened `%need`:

  * `at_fork` can hold for at most ONE span of a row per epoch (records[3] holds one value), so
    the store has exactly one writer per (row, epoch) — no value race between the spans of a
    multi-span epoch, which is what gating on `%need` (at_fork | covers) would introduce;
  * it is the contract's own definition of the moment (`cov := S` for the step starting at S that
    must be seeded from the parent), so the program-side marker says what the host-side marker
    says, whenever the program can OBSERVE the event;
  * unlike `%need` it is not gated on `short_span`, so the marker is also written on long-span
    rotations (length >= 1024) where W11-A deliberately does not copy the ring.

The patched program therefore both reads and writes records[2]; it is the strongest possible
program-side variant of fix (a). REPORT.md states what it does and does not replace.

Policy (same as mkw11a.py): sha-pinned inputs, exact-once anchors, new SSA names asserted
unused, post-rewrite census asserted, fail closed (exit 1, nothing written) on any mismatch.
"""

import difflib
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215"

BASE = f"{ROOT}/w8a-combined/build/casper-deployed.w8a-combined.loom"
BASE_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
W11A = f"{ROOT}/w11a-determinism-a/casper-deployed.w11a-det.loom"
W11A_SHA = "ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b"

OUT = os.path.join(HERE, "casper-deployed.w12b-cov.loom")
PATCH = os.path.join(HERE, "w12b-cov.patch")
SUMS = os.path.join(HERE, "artifacts.sha256")

KERNEL = 'kernel.def export("g_ink_swa_fork_copy_all") @g_ink_swa_fork_copy_all(%spans: index) {'
ANCHOR = "    %need = scalar.andi %a1, %short_span : i1"

INSERT = """    // W12-B: program-side cov maintenance. CONTRACT-RECORDS2.md assigns `records[2] := S`
    // to the host; this is the same write performed by the program, gated on the legacy fork
    // triple (not on the widened %need) so that at most one span per row per epoch writes it.
    %w12b_a0 = scalar.andi %nz_start, %at_fork : i1
    %w12b_mark = scalar.andi %w12b_a0, %diff_slot : i1
    scf.if %w12b_mark {
      view.store %start64, %recs[2] : i64, view<5xi64>
    }
"""


def fail(msg: str) -> None:
    print(f"FAIL-CLOSED: {msg}", file=sys.stderr)
    sys.exit(1)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def kernel_range(lines: list[str], header: str) -> tuple[int, int]:
    """Brace-matched [start, end) line range of the kernel whose export header is `header`."""
    hits = [i for i, line in enumerate(lines) if line.rstrip("\n") == header]
    if len(hits) != 1:
        fail(f"kernel header {header!r} found {len(hits)}x, want exactly 1")
    start = hits[0]
    depth = 0
    for i in range(start, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0 and i > start:
            return start, i + 1
    fail(f"unbalanced braces in kernel {header!r}")
    return None  # unreachable


def main() -> None:
    for path, want in ((BASE, BASE_SHA), (W11A, W11A_SHA)):
        got = sha256(path)
        if got != want:
            fail(f"input pin mismatch\n  path {path}\n  want {want}\n  got  {got}")

    src = open(W11A).read()
    lines = src.splitlines(keepends=True)
    n_in = src.count("\n")
    kstart, kend = kernel_range(lines, KERNEL)

    # The anchor must sit inside the kernel body, after the gate block, before `scf.if %need`.
    hits = [i for i, line in enumerate(lines) if line.rstrip("\n") == ANCHOR]
    if len(hits) != 1:
        fail(f"anchor {ANCHOR!r} found {len(hits)}x in the file, want exactly 1")
    at = hits[0]
    if not (kstart < at < kend - 1):
        fail(f"anchor line {at} is not inside kernel range {kstart}-{kend}")
    if lines[at + 1].rstrip("\n") != "    scf.if %need {":
        fail(f"line after anchor is {lines[at + 1]!r}, want '    scf.if %need {{'")

    for name in ("%w12b_a0", "%w12b_mark"):
        if name in "".join(lines):
            fail(f"new SSA name {name} already present in the input")

    patched = lines[: at + 1] + INSERT.splitlines(keepends=True) + lines[at + 1 :]
    text = "".join(patched)

    # ---- post-rewrite census (fail closed) -------------------------------------------
    census = {
        # exactly one store to a per-row i64 record, and it is the cov field
        "view.store %start64, %recs[2] : i64, view<5xi64>": 1,
        # W11-A's two readers are preserved verbatim
        "view.load %recs[2] : view<5xi64> -> i64": 1,
        "view.load %records[2] : view<5xi64> -> i64": 1,
        # the legacy reader select is gone (W11-A replaced it) and was not resurrected
        "scf.select %at_fork, %read64, %write64 : i64": 0,
        # the widened gate and the new gate are both present once
        "scalar.ori %at_fork, %cw11a_cov_eq : i1": 1,
        "scalar.andi %nz_start, %at_fork : i1": 1,
    }
    for needle, want in census.items():
        got = text.count(needle)
        if got != want:
            fail(f"census: {needle!r} occurs {got}x, want {want}")
    # no other store to any 5xi64 record view exists anywhere in the llm program
    any_store = len(re.findall(r"view\.store [^\n]*view<5xi64>", text))
    if any_store != 1:
        fail(f"census: {any_store} stores to view<5xi64>, want 1")

    open(OUT, "w").write(text)
    diff = "".join(
        difflib.unified_diff(
            lines, patched, fromfile="casper-deployed.w11a-det.loom",
            tofile="casper-deployed.w12b-cov.loom", n=3,
        )
    )
    open(PATCH, "w").write(diff)

    with open(SUMS, "w") as fh:
        fh.write(f"{BASE_SHA}  {BASE}\n")
        fh.write(f"{W11A_SHA}  {W11A}\n")
        for rel in (
            os.path.basename(__file__),
            os.path.basename(OUT),
            os.path.basename(PATCH),
            "bin/compile-all.sh",
            "bin/parity.py",
            "build/sweep.log",
            "build/parity.txt",
            "REPORT.md",
        ):
            p = os.path.join(HERE, rel)
            if os.path.exists(p):
                fh.write(f"{sha256(p)}  {rel}\n")

    print(f"input base     {BASE_SHA[:12]}  {BASE}")
    print(f"input w11a     {W11A_SHA[:12]}  {W11A}")
    print(f"output         {sha256(OUT)}  casper-deployed.w12b-cov.loom")
    print(f"                 {text.count(chr(10))} lines (input {n_in}, +{text.count(chr(10)) - n_in})")
    print(f"patch          {sha256(PATCH)}  w12b-cov.patch ({len(diff.splitlines())} lines)")
    print(f"kernel range   {kstart + 1}-{kend} (1-indexed), anchor line {at + 1}")
    print("census         OK")


if __name__ == "__main__":
    main()
