#!/usr/bin/env python3
"""emit_expected_moves.py — the W25-C golden-suite expected-moves file, derived, never typed.

Lane W32-A (implement-qwen4), 2026-12-17. Architect handoff ask (2): the golden re-derivation
existed only as W28-C REPORT §8 prose, so running the W25-C suite against fair-share patch A
reads a correct patch as a regression. This script emits the machine-readable expected-delta
file beside SPEC §7:

    expected-moves-w25c-golden.json

It is derivable **offline** from the two suite outputs W28-C already captured:

    ../w28c-fair-share/tests/w25c-suite-with-reference-packing.txt   (0 FAIL lines, rc 0)
    ../w28c-fair-share/tests/w25c-suite-with-proposed-packing.txt    (8 FAIL lines, rc 1)

Fail-closed rules (a named error, exit 2, never a plausible artifact):
  * the reference capture must contain exactly 0 `FAIL` lines;
  * the proposed capture must contain exactly 8;
  * every proposed FAIL line must classify as one of three known checks
    (T1 shape x4 + T1 next_row x3 + T4 x1 = 8; the classification counts are asserted);
  * the 8 lines must be byte-identical to the verbatim block W28-C REPORT §8 prints
    (cross-check against the committed report, parsed from its fenced block);
  * every line outside the FAIL lines must be identical except the property-sweep padding
    count and the verdict line (line-by-line, both deltas must be of the two known kinds);
  * `--check` re-derives and byte-compares the committed JSON; any drift fails.

The re-derived post-patch expectations are computed arithmetically from patch A's rule
(W28-C REPORT §6: equal shares, base = token_capacity / n_active, rem = token_capacity % n_active,
first `rem` rows take base+1, each capped at min(ready, chunk_size); canonical visit order makes
next_row = first active row + 1), not copied from prose.

The selftest mutates the inputs **in memory only** — it never writes to a committed capture.

Usage:
    python3 emit_expected_moves.py            # emit (write) the golden file
    python3 emit_expected_moves.py --check    # re-derive and compare; exit 0 iff identical
    python3 emit_expected_moves.py --selftest # negative controls; exit 0 iff all fail closed
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import NoReturn

HERE = Path(__file__).resolve().parent
FAIRSHARE = HERE.parent / "w28c-fair-share"
REF_TXT = FAIRSHARE / "tests" / "w25c-suite-with-reference-packing.txt"
PROP_TXT = FAIRSHARE / "tests" / "w25c-suite-with-proposed-packing.txt"
VARB_TXT = FAIRSHARE / "tests" / "w25c-suite-with-variant-b-packing.txt"
W28C_REPORT = FAIRSHARE / "REPORT.md"
SUITE_CC = FAIRSHARE / "build" / "suite.cc"
OUT = HERE / "expected-moves-w25c-golden.json"
ROOT = HERE.parent.parent.parent.parent  # loom-optimized/

# The three checks the suite runs that patch A moves (W28-C REPORT §8; suite.cc lines read
# back 2026-12-17: :109-110 T1 shape, :112 T1 next_row, :150 T4 s3).
CLASSIFIERS = [
    (re.compile(r"^FAIL build/suite\.cc:109: T1 c(\d) shape: (\d+) x 1025 \+ (\d+) x 1021"),
     "T1_shape"),
    (re.compile(r"^FAIL build/suite\.cc:112: T1 c(\d) next_row (\d+)"),
     "T1_next_row"),
    (re.compile(r"^FAIL build/suite\.cc:150: T4 s3 (\d+)"),
     "T4_s3"),
]
EXPECTED_COUNTS = {"T1_shape": 4, "T1_next_row": 3, "T4_s3": 1}
LOC_OF = {"T1_shape": "build/suite.cc:109", "T1_next_row": "build/suite.cc:112",
          "T4_s3": "build/suite.cc:150"}


def die(msg: str) -> NoReturn:
    print(f"emit_expected_moves: ERROR: {msg}", file=sys.stderr)
    raise SystemExit(2)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fail_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith("FAIL ")]


def rederive_patch_a() -> dict:
    """Patch A's plan shape for the two moving tests, computed from its rule (not prose).

    T1: 4 active rows x 1025 ready, token_capacity 4096, chunk_size 4096 (the deployed path
    makes chunk_size == token_capacity), minimum 1. base = 4096 // 4 = 1024, rem = 0, every row
    takes min(1024, 1025) = 1024 -> (1024,1024,1024,1024), token_count 4096, no deferral;
    canonical visit order -> next_row = first active row + 1 = 1 at every cursor.
    T4: 4 active rows x 1028 ready, same caps -> base = 1024, rem = 0, each row min(1024, 1028)
    = 1024 -> (1024,1024,1024,1024), token_count 4096; the continuation is (16,4) (W28-C §8).
    """
    def shares(n_active: int, cap: int, ready_len: int, chunk: int) -> list[int]:
        base, rem = divmod(cap, n_active)
        return [min(base + (1 if i < rem else 0), ready_len, chunk) for i in range(n_active)]

    t1 = shares(4, 4096, 1025, 4096)
    t4 = shares(4, 4096, 1028, 4096)
    if t1 != [1024] * 4 or sum(t1) != 4096:
        die(f"internal: T1 re-derivation {t1} is not 4x1024")
    if t4 != [1024] * 4 or sum(t4) != 4096:
        die(f"internal: T4 re-derivation {t4} is not 4x1024")
    return {"T1": t1, "T4": t4}


def w28c_verbatim_block(report_text: str) -> list[str]:
    """The 8 (A) lines W28-C REPORT §8 prints verbatim, parsed from its fenced block."""
    marker = "The 8 (A) are, verbatim:"
    if marker not in report_text:
        die(f"the W28-C REPORT no longer carries the §8 marker {marker!r}")
    tail = report_text.split(marker, 1)[1]
    m = re.search(r"```\n(.*?)\n```", tail, re.S)
    if not m:
        die("§8 marker found but no fenced block after it")
    return [ln for ln in m.group(1).splitlines() if ln.strip()]


def check_source_lines() -> dict:
    """The suite.cc source line each FAIL names, read back (binds line numbers to content)."""
    lines = SUITE_CC.read_text().splitlines()
    out = {}
    for loc in LOC_OF.values():
        n = int(loc.split(":")[1])
        src = lines[n - 1].strip()
        if "CHECK(" not in src:
            die(f"{loc} is not a CHECK line any more: {src!r}")
        out[loc] = src
    return out


def derive(ref_text: str | None = None, prop_text: str | None = None,
           varb_text: str | None = None) -> dict:
    for p in (REF_TXT, PROP_TXT, VARB_TXT, W28C_REPORT, SUITE_CC):
        if not p.is_file():
            die(f"missing input {p}")
    ref_b, prop_b, varb_b = REF_TXT.read_bytes(), PROP_TXT.read_bytes(), VARB_TXT.read_bytes()
    ref = ref_text if ref_text is not None else ref_b.decode()
    prop = prop_text if prop_text is not None else prop_b.decode()
    varb = varb_text if varb_text is not None else varb_b.decode()
    report = W28C_REPORT.read_text()

    ref_fails = fail_lines(ref)
    prop_fails = fail_lines(prop)
    varb_fails = fail_lines(varb)
    if len(ref_fails) != 0:
        die(f"reference capture carries {len(ref_fails)} FAIL lines, expected 0")
    if len(prop_fails) != 8:
        die(f"proposed capture carries {len(prop_fails)} FAIL lines, expected 8")
    if len(varb_fails) != 5:
        die(f"variant-b capture carries {len(varb_fails)} FAIL lines, expected 5 (context only)")

    counts: dict[str, int] = {}
    entries = []
    for i, line in enumerate(prop_fails, 1):
        cls = None
        for rx, c in CLASSIFIERS:
            if rx.match(line):
                cls = c
                break
        if cls is None:
            die(f"unclassifiable FAIL line: {line!r}")
        counts[cls] = counts.get(cls, 0) + 1
        entries.append({"order": i, "line": line, "classification": cls})
    if counts != EXPECTED_COUNTS:
        die(f"classification counts {counts} != expected {EXPECTED_COUNTS}")
    if prop_fails != w28c_verbatim_block(report):
        die("the 8 captured FAIL lines are not byte-identical to the W28-C REPORT §8 verbatim block")

    # Non-FAIL deltas: every other line must be identical except the padding count and verdict.
    ref_rest = [ln for ln in ref.splitlines() if not ln.startswith("FAIL ")]
    prop_rest = [ln for ln in prop.splitlines() if not ln.startswith("FAIL ")]
    if len(ref_rest) != len(prop_rest):
        die("line-count mismatch outside the FAIL lines")
    other_deltas = []
    for a, b in zip(ref_rest, prop_rest):
        if a != b:
            if "plans carried positive implicit padding" in a and "plans carried positive implicit padding" in b:
                other_deltas.append({
                    "kind": "property_sweep_padding_count",
                    "reference_line": a.strip(),
                    "proposed_line": b.strip(),
                    "note": "expected delta, not a golden-row failure. SPEC §7 flags the direction "
                            "claim: W28-C §7 prose says the padded-plan count 'falls 391 -> 573', "
                            "but these captured outputs show it rising; the maintainer adjudicates "
                            "(the invariants and the zero catalog misses are the load-bearing facts).",
                })
            elif a.startswith("PACKING TEST:") and b.startswith("PACKING TEST:"):
                other_deltas.append({
                    "kind": "verdict_line",
                    "reference_line": a.strip(),
                    "proposed_line": b.strip(),
                    "note": "rc 1 is the intended-fix signal for patch A; the suite's rc is a "
                            "regression signal only for lines outside this file's set "
                            "(SPEC §7 ship-together caveat).",
                })
            else:
                die(f"unexpected non-FAIL delta: {a!r} -> {b!r}")
    kinds = {d["kind"] for d in other_deltas}
    if kinds != {"property_sweep_padding_count", "verdict_line"}:
        die(f"non-FAIL delta kinds {kinds} are not the two expected")

    # Enrich the 8 entries: suite location, check source, per-class re-derivation.
    src = check_source_lines()
    _pa = rederive_patch_a()
    t1, t4 = _pa["T1"], _pa["T4"]
    rederivation = {
        "T1_shape": f"patch A gives spans {tuple(t1)} (token_count {sum(t1)}) at every cursor: "
                    "base = 4096//4 = 1024, rem = 0; each row min(1024, ready 1025) = 1024; "
                    "canonical visit order. The check's 3x1025 + 1x1021 shape is the reference "
                    "packer's sequential pour; the deployed shape is retired by design "
                    "(SPEC §7: truncated-family shas expected to change).",
        "T1_next_row": "patch A gives next_row = 1 at every cursor (canonical visit order; "
                       "first active row + 1). The check's (cursor + 1) % 4 is the reference "
                       "packer's rotation; SPEC §2's item is subsumed by patch A.",
        "T4_s3": f"patch A gives the last span {t4[3]} (equal shares: 4096//4 = 1024 each, capped "
                 f"at min(1024, ready 1028)); the reference pour's 1012 is retired. Continuation "
                 "epoch (16,4): requires control.loom patch #2 (encoder-side derived-span "
                 "acceptance, SPEC §7 dependency note).",
    }
    for e in entries:
        e["suite_location"] = LOC_OF[e["classification"]]
        e["check_source"] = src[e["suite_location"]]
        e["expected_reference_status"] = (
            "PASS — no FAIL line for this check in the reference capture "
            "(reference run: 0 FAIL lines, rc 0, 'PACKING TEST: all checks passed')")
        e["expected_proposed_status"] = e["line"]
        e["rederivation_under_patch_A"] = rederivation[e["classification"]]

    def rel(p: Path) -> str:
        return str(p.relative_to(ROOT))

    return {
        "schema": "w29-expected-moves-w25c/v1",
        "date": "2026-12-17",
        "lane": "W32-A (implement-qwen4), architect handoff ask (2)",
        "generated_by": "emit_expected_moves.py (deterministic from the captured suite outputs; "
                        "no hand-typed number)",
        "purpose": "The machine-readable expected-delta file for the W25-C golden packing suite "
                   "run against fair-share patch A (SPEC §7). Every line the suite moves on the "
                   "intended fix is listed here with its classification; the suite's rc is a "
                   "regression signal only for lines OUTSIDE this set. Previously the "
                   "re-derivation existed only as W28-C REPORT §8 prose.",
        "inputs": {
            "reference_capture": {
                "path": rel(REF_TXT),
                "sha256": sha256_bytes(ref_b),
                "fail_lines": 0,
                "rc": 0,
            },
            "proposed_capture": {
                "path": rel(PROP_TXT),
                "sha256": sha256_bytes(prop_b),
                "fail_lines": 8,
                "rc": 1,
            },
            "variant_b_capture_context": {
                "path": rel(VARB_TXT),
                "sha256": sha256_bytes(varb_b),
                "fail_lines": 5,
                "rc": 1,
                "note": "context only: variant B (expansion-only, cursor kept) fails the same set "
                        "minus the three next_row lines (W28-C §8); patch A is the shipped "
                        "candidate.",
            },
            "suite_source": {
                "path": rel(SUITE_CC),
                "sha256": sha256_bytes(SUITE_CC.read_bytes()),
            },
            "rederivation_prose_crosscheck": {
                "path": rel(W28C_REPORT),
                "sha256": sha256_bytes(W28C_REPORT.read_bytes()),
                "note": "the 8 lines are asserted byte-identical to this report's §8 verbatim "
                        "block on every emit/--check run",
            },
        },
        "classification_counts": {**EXPECTED_COUNTS, "total": sum(EXPECTED_COUNTS.values())},
        "expected_failures": entries,
        "other_deltas": other_deltas,
        "unchanged": "T2, T3, T5, T6 golden lines, the 15-row campaign arm triples and every "
                     "property-sweep invariant are byte-identical between the two captures "
                     "(the diff carries only the 8 FAIL lines, the padding-count line and the "
                     "verdict line — asserted line-by-line on every run). W26-A's arm triples "
                     "survive the patch untouched (W28-C §8).",
        "derivation": {
            "emit": "python3 tools/c2/refbase-20261215/w29-maintainer-spec/emit_expected_moves.py",
            "check": "python3 tools/c2/refbase-20261215/w29-maintainer-spec/emit_expected_moves.py --check",
            "selftest": "python3 tools/c2/refbase-20261215/w29-maintainer-spec/emit_expected_moves.py --selftest",
            "offline": True,
            "note": "derived from the two captured suite outputs committed by W28-C; no card, no "
                    "service, no rebuild. The captures themselves are bound by their sha256 above "
                    "and by SHA256SUMS.",
        },
    }


def selftest() -> int:
    """Negative controls — in-memory only; a committed capture is never written."""
    ok = True
    ref_b, prop_b = REF_TXT.read_bytes(), PROP_TXT.read_bytes()
    ref, prop = ref_b.decode(), prop_b.decode()

    # (1) a reference capture with one extra FAIL line must be refused.
    try:
        derive(ref_text=ref + "FAIL build/suite.cc:1: synthetic\n")
        print("selftest (1) FAILED: tampered reference capture accepted", file=sys.stderr)
        ok = False
    except SystemExit as e:
        print(f"selftest (1) ok: tampered reference capture refused (rc {e.code})")

    # (2) a proposed capture missing all FAIL lines must be refused.
    try:
        derive(prop_text="\n".join(ln for ln in prop.splitlines()
                                   if not ln.startswith("FAIL ")) + "\n")
        print("selftest (2) FAILED: 0-FAIL proposed capture accepted", file=sys.stderr)
        ok = False
    except SystemExit as e:
        print(f"selftest (2) ok: 0-FAIL proposed capture refused (rc {e.code})")

    # (3) an unclassifiable FAIL line must be refused even at count 8.
    lines = prop.splitlines(keepends=True)
    out, swapped = [], False
    for ln in lines:
        if ln.startswith("FAIL ") and not swapped:
            out.append("FAIL build/suite.cc:999: T9 unknown check\n")
            swapped = True
        else:
            out.append(ln)
    try:
        derive(prop_text="".join(out))
        print("selftest (3) FAILED: unclassifiable FAIL line accepted", file=sys.stderr)
        ok = False
    except SystemExit as e:
        print(f"selftest (3) ok: unclassifiable FAIL line refused (rc {e.code})")

    # (4) a moved non-FAIL golden line must be refused.
    lines = prop.splitlines(keepends=True)
    out = [ln.replace("spans (100,10) tokens 110", "spans (101,10) tokens 111") for ln in lines]
    try:
        derive(prop_text="".join(out))
        print("selftest (4) FAILED: moved T6 line accepted", file=sys.stderr)
        ok = False
    except SystemExit as e:
        print(f"selftest (4) ok: moved non-FAIL line refused (rc {e.code})")

    # (5) the real inputs derive clean and the committed file verifies.
    try:
        derive()
        text = json.dumps(derive(), indent=2, ensure_ascii=False) + "\n"
        if not OUT.is_file() or OUT.read_text() != text:
            print("selftest (5) FAILED: committed golden file does not match the derivation",
                  file=sys.stderr)
            ok = False
        else:
            print("selftest (5) ok: clean inputs derive and the committed file verifies")
    except SystemExit as e:
        print(f"selftest (5) FAILED: clean inputs refused (rc {e.code})", file=sys.stderr)
        ok = False

    # (6) the inputs on disk are untouched by the selftest.
    if REF_TXT.read_bytes() != ref_b or PROP_TXT.read_bytes() != prop_b:
        print("selftest (6) FAILED: a committed capture was modified", file=sys.stderr)
        ok = False
    else:
        print("selftest (6) ok: committed captures byte-identical after the run")

    print(f"selftest: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        return selftest()
    doc = derive()
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if args and args[0] == "--check":
        if not OUT.is_file():
            die(f"{OUT} does not exist; run the emitter")
        if OUT.read_text() != text:
            die(f"{OUT.name} differs from the fresh derivation (inputs moved or the file was "
                f"hand-edited); re-run the emitter")
        print(f"check: {OUT.name} matches the fresh derivation "
              f"(8 expected failures, counts {EXPECTED_COUNTS}, inputs bound by sha256)")
        return 0
    if args:
        die(f"unknown argument {args[0]!r}")
    OUT.write_text(text)
    print(f"wrote {OUT} ({len(doc['expected_failures'])} expected failures; "
          f"sha256 {sha256_bytes(text.encode())[:16]}…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
