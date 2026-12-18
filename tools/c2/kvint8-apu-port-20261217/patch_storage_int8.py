#!/usr/bin/env python3
"""Storage fork for kvint8-apu-port-20261217 (MASTER-PLAN §5 + review B1 fix).

Forks the live fp8 storage (sha256 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f)
into an int8-storage variant. Independent-review blocking finding B1: the first revision of this
fork (sha 92a2783c412cc40f50c2909ac7e5e288d08c74baece08b17cd48778025c8017a) grew %biased_pool but
left the geometry records unchanged. The old branch (tools/c2/kvint8-sidecar-20261201/
patch_sidecar.py:727-768, storage-sc17.loom sha 02d7ffbb) proves that a side arena must also be
DECLARED as a cache-region tuple inside the %geometry record: "The host parses this record's cache
regions -- one (allocation, origin, plane count, plane stride, per-page bytes) tuple each -- and
builds its demand-backing, eviction, fork and snapshot ranges from them. The side arena must be one
of those regions or its scale pages are never demand-committed and the first store faults."
(Trap 52-style first-store fault). This revision adds the geometry changes:

  S1  header comment after the KV-geometry line: documents the scale side arena
      (pool x 1024 B at byte offset pool x 16384 inside allocation 1; 16 planes x 64 B
      of f16 per-32-element-block scales for K and V, same 16-position page map) AND the
      second cache-region tuple now written into the geometry record (review B1).
  S2  after  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64
      insert
        %sca_planes = scalar.constant 16 : i64
        %sca_pos_bytes = scalar.constant 64 : i64
        %sca_plane_bytes = scalar.muli %pool, %sca_pos_bytes : i64
        %sca_bytes = scalar.muli %sca_plane_bytes, %sca_planes : i64
        %sca_block_bytes = scalar.constant 1024 : i64
        %pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64
      and change
        %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64
      to
        %biased_pool = scalar.addi %pool_plus_sca, %alignment_bias : i64
  S3  (B1) %geometry_one = index.constant 104 -> 144 : offset
           %geometry_two  = index.constant 144 -> 184 : offset
      (the geometry record grows by one 40 B cache-region tuple).
  S4  (B1) after  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>
      write the side-region tuple at geometry byte offset 104 (5 i64 slots):
        allocation 1 (%c1_i64) | origin %pool_bytes | planes %sca_planes
        plane_bytes %sca_plane_bytes | per-page bytes %sca_block_bytes (1024)
      via  %side_at = index.constant 104 : offset
           %side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>
      (mirrors patch_sidecar.py:747-768 exactly in shape; uses this fork's own
      %sca_* names instead of the old branch's %plane_count/%c64_i64/%sca_pos_bytes).
  S5  (B1) inside the drafter scf.if: %region_at = index.constant 104 -> 144 : offset
      (the draft region tuple moves to the new %geometry_two offset).

DEVIATION from MASTER-PLAN §5's literal S2 text, measured 2026-12-17 (see
records/g3-storage-fork.json). The plan specified `%sca_pos_bytes = scalar.constant 1024`
(total per position) with no plane constant. That literal is (a) UNPARSABLE by the
project's own geometry gate -- arena-geometry-check.py convention 2 reads any
`<prefix>_pos_bytes` constant as a region declaration and refuses
"sca_pos_bytes declares a region called 'sca' but no sca_planes / sca_plane_count"
-- and (b) even if parsed, a region at 1024 B/pos x 16 planes misrepresents the
sidecar by 16x (it is 64 B/plane x 16 planes = 1024 B/pos TOTAL). The plan's own
G3 requires stride_agreement to PASS on the int8 pair: the int8 program's scale
addressing goes through @g_kv_offset8s, whose body
(`scale(madd(%plane, %pool, %slot), %position_bytes)` with %position_bytes = 64,
kvint8v2/llm-sc17.loom:70-91) is exactly the form arena-geometry-check.py's
find_strides() claims as a 64-B/plane space -- so the storage MUST declare a
64-B/plane region or the gate refuses STRIDE_MISMATCH. This fork therefore
declares the sidecar as a proper gate region: 64 B/plane x 16 planes, block
1024 B (= 64 x 16-position page), mirroring the draft region's naming
(%draft_planes/%draft_pos_bytes/%draft_plane_bytes/%draft_bytes). The allocation
arithmetic is value-identical to the plan's spec: %sca_bytes = pool x 64 x 16 =
pool x 1024, %biased_pool grows by exactly pool x 1024.

Everything else is byte-identical: %kv_position_bytes 1024, %plane_count 16, geometry
records [10]/[11]/[12] and the 13-slot %geometry_view layout, allocation count 11, all
allocation ids, draft region content (allocation 9, %pool-derived, only its %region_at
offset moves), recurrent 174227456, logits region, private/origins/map arithmetic
(all derive from %biased_pool -> %pool_slots -> %private_origin: single-point property).
No new allocation id (trap 52): the side arena lives inside allocation 1; the side-region
tuple names allocation 1 with origin %pool_bytes, exactly as the old sidecar did.

Known gate limitation (recorded, not fixable here): the geometry gate models each
region as an arena starting at 0 (StorageRegion has no base offset), while the
sidecar lives at byte pool x 16384 inside allocation 1. The int8 pair's sca-region
max_offset therefore includes the side base and refuses OUT_OF_BOUNDS structurally,
next to the inherited-reach refusals of the kv/draft regions. Verdict class is
unchanged (refuse:OUT_OF_BOUNDS, as the plan's G3 expects); the per-region margin
for sca is structural. See records/g3-storage-fork.json.

Fail-closed:
  * input sha256 must equal the pin, else exit 2;
  * every anchor must match exactly once (and paired anchors must be adjacent), else exit 2;
  * double-apply refusal: an input already containing %sca_pos_bytes/%pool_plus_sca/%side_view
    is refused;
  * post-check: the reverse patch (structure-aware, checks every inserted block and every
    changed line explicitly) must reproduce the input byte-for-byte — proves no other line
    changed and pins the exact hunk shapes.

Usage:
  patch_storage_int8.py                       # pinned input -> out/storage.int8.loom
  patch_storage_int8.py --selftest            # positive + negative controls, exits 0 iff all pass
  patch_storage_int8.py --in FILE --out FILE  # explicit paths (selftest uses this internally)
"""
import argparse
import difflib
import hashlib
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_IN = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom")
DEFAULT_OUT = HERE / "out" / "storage.int8.loom"
EXPECTED_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"

# ---- S1: header comment (anchor = the KV-geometry comment line) ----
A1_ANCHOR = ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes "
             "(fp8 E4M3 KV heads x head_dim).")
S1_COMMENT = [
    "// int8 port (kvint8-apu-port-20261217): code elements are i8 at the same 1024 B/position",
    "// geometry, and inside this same allocation 1, at byte offset pool x 16384, sits a scale",
    "// side arena of pool x 1024 bytes: 16 planes x 64 B per position of f16 per-32-element-block",
    "// scales (8 KV heads x 4 blocks x f16 LE, K and V), walked through the same 16-position page",
    "// map. Declared below as region 'sca' (sca_pos_bytes 64 per plane x sca_planes 16, block",
    "// 1024 = 64 x 16 positions) so the geometry gate sees it, AND declared inside the geometry",
    "// record as a second cache-region tuple at byte offset 104 of %geometry ([allocation 1,",
    "// origin %pool_bytes, planes 16, plane_bytes pool x 64, per-page bytes 1024]) so the host",
    "// demand-backs the scale pages -- without that tuple the side arena's pages are never",
    "// demand-committed and the first store faults (independent review B1; proven by the old",
    "// sidecar patch_sidecar.py:727-768). %geometry_one/%geometry_two grow 104/144 -> 144/184",
    "// and the drafter's region tuple moves from offset 104 to 144. Allocation ids, the",
    "// 13-slot %geometry_view and every other region are unchanged; allocation 1's size",
    "// (%biased_pool) grows by pool x 1024 bytes.",
]

# ---- S2: %biased_pool growth (anchors = %pool_bytes / %biased_pool lines) ----
A2_ANCHOR = "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64"
S2_INSERT = [
    "  %sca_planes = scalar.constant 16 : i64",
    "  %sca_pos_bytes = scalar.constant 64 : i64",
    "  %sca_plane_bytes = scalar.muli %pool, %sca_pos_bytes : i64",
    "  %sca_bytes = scalar.muli %sca_plane_bytes, %sca_planes : i64",
    "  %sca_block_bytes = scalar.constant 1024 : i64",
    "  %pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes : i64",
]
A3_OLD = "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64"
A3_NEW = "  %biased_pool = scalar.addi %pool_plus_sca, %alignment_bias : i64"

# ---- S3 (review B1): geometry record size 104/144 -> 144/184 ----
A4_OLD = "  %geometry_one = index.constant 104 : offset"
A4_NEW = "  %geometry_one = index.constant 144 : offset"
A5_OLD = "  %geometry_two = index.constant 144 : offset"
A5_NEW = "  %geometry_two = index.constant 184 : offset"

# ---- S4 (review B1): side-region tuple written at geometry byte offset 104 ----
A6_ANCHOR = "  %block_bytes = scalar.constant 16384 : i64"
A7_ANCHOR = "  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>"
SIDE_INSERT = [
    "  // second cache region: the int8 scale side arena inside allocation 1, at byte offset",
    "  // %pool_bytes (immediately after the 16-plane code region; base pool x 16384). The",
    "  // host parses this record's cache regions -- one (allocation, origin, plane count,",
    "  // plane stride, per-page bytes) tuple each -- and builds its demand-backing, eviction,",
    "  // fork and snapshot ranges from them. The side arena must be one of those regions or",
    "  // its scale pages are never demand-committed and the first store faults (review B1;",
    "  // precedent kvint8-sidecar-20261201/patch_sidecar.py:727-768). The drafter's region",
    "  // tuple moves from geometry offset 104 to 144.",
    "  %side_at = index.constant 104 : offset",
    "  %side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>",
    "  view.store %c1_i64, %side_view[0] : i64, view<5xi64>",
    "  view.store %pool_bytes, %side_view[1] : i64, view<5xi64>",
    "  view.store %sca_planes, %side_view[2] : i64, view<5xi64>",
    "  view.store %sca_plane_bytes, %side_view[3] : i64, view<5xi64>",
    "  view.store %sca_block_bytes, %side_view[4] : i64, view<5xi64>",
]

# ---- S5 (review B1): draft region offset 104 -> 144 (inside the drafter scf.if) ----
DRAFT_OLD = "    %region_at = index.constant 104 : offset"
DRAFT_NEW = "    %region_at = index.constant 144 : offset"

ALREADY = ("%sca_pos_bytes", "%pool_plus_sca", "%side_view")


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


class PatchError(Exception):
    pass


def _find_once(lines, anchor):
    hits = [i for i, l in enumerate(lines) if l == anchor]
    if len(hits) != 1:
        raise PatchError("anchor not found exactly once (%d hits): %r" % (len(hits), anchor[:70]))
    return hits[0]


def reverse(patched_text, original_text):
    """Structure-aware inverse: drop each inserted block and revert each changed line,
    verifying explicitly that every expected pattern is present at every hunk. Raises
    PatchError if the patched text is not exactly `original_text` plus this patch's
    known hunks (this is the byte-identity post-check and doubles as a corruption
    detector for any edit outside the declared hunks)."""
    rev = patched_text.split("\n")
    seg = []
    k = 0
    while k < len(rev):
        line = rev[k]
        if line == A1_ANCHOR and rev[k + 1:k + 1 + len(S1_COMMENT)] == S1_COMMENT:
            seg.append(line)
            k += 1 + len(S1_COMMENT)
            continue
        if line == A2_ANCHOR and rev[k + 1:k + 1 + len(S2_INSERT)] == S2_INSERT \
                and k + 1 + len(S2_INSERT) < len(rev) and rev[k + 1 + len(S2_INSERT)] == A3_NEW:
            seg.append(line)
            seg.append(A3_OLD)
            k += 2 + len(S2_INSERT)
            continue
        if line == A4_NEW and k + 1 < len(rev) and rev[k + 1] == A5_NEW:
            seg.append(A4_OLD)
            seg.append(A5_OLD)
            k += 2
            continue
        if line == A6_ANCHOR and k + 1 < len(rev) and rev[k + 1] == A7_ANCHOR \
                and rev[k + 2:k + 2 + len(SIDE_INSERT)] == SIDE_INSERT:
            seg.append(A6_ANCHOR)
            seg.append(A7_ANCHOR)
            k += 2 + len(SIDE_INSERT)
            continue
        if line == DRAFT_NEW:
            seg.append(DRAFT_OLD)
            k += 1
            continue
        seg.append(line)
        k += 1
    reversed_text = "\n".join(seg)
    if reversed_text != original_text:
        raise PatchError("post-check failed: reverse patch does not reproduce the input "
                         "byte-for-byte (content changed outside the declared hunks)")
    return reversed_text


def patch(text):
    """Return (patched_text, report) or raise PatchError."""
    for marker in ALREADY:
        if marker in text:
            raise PatchError("double-apply refusal: input already contains %s" % marker)
    lines = text.split("\n")

    i1 = _find_once(lines, A1_ANCHOR)
    i2 = _find_once(lines, A2_ANCHOR)
    if i2 + 1 >= len(lines) or lines[i2 + 1] != A3_OLD:
        i3 = _find_once(lines, A3_OLD)
        raise PatchError("S2 anchors not adjacent (%d, %d): expected %%biased_pool right after "
                         "%%pool_bytes" % (i2, i3))
    i3 = i2 + 1
    i4 = _find_once(lines, A4_OLD)
    if i4 + 1 >= len(lines) or lines[i4 + 1] != A5_OLD:
        raise PatchError("S3 anchors not adjacent (%d): expected %%geometry_two right after "
                         "%%geometry_one" % i4)
    i6 = _find_once(lines, A6_ANCHOR)
    if i6 + 1 >= len(lines) or lines[i6 + 1] != A7_ANCHOR:
        raise PatchError("S4 anchors not adjacent (%d): expected the geometry_view[12] store "
                         "right after %%block_bytes" % i6)
    i8 = _find_once(lines, DRAFT_OLD)
    if not (i1 < i2 < i3 < i4 < i6 < i8):
        raise PatchError("anchors out of order: %d %d %d %d %d %d" % (i1, i2, i3, i4, i6, i8))

    out = (lines[:i1 + 1] + S1_COMMENT + lines[i1 + 1:i2 + 1] + S2_INSERT + [A3_NEW]
           + lines[i3 + 1:i4] + [A4_NEW, A5_NEW]
           + lines[i4 + 2:i6 + 2] + SIDE_INSERT
           + lines[i6 + 2:i8] + [DRAFT_NEW] + lines[i8 + 1:])
    patched = "\n".join(out)

    # post-check: reversing the patch must reproduce the input byte-for-byte
    reverse(patched, text)

    report = {"s1_line": i1 + 2, "s2_insert_after_line": i2 + 1, "s3_changed_line": i3 + 1,
              "s4_geometry_line": i4 + 1, "s5_side_region_line": i6 + 3, "s6_draft_line": i8 + 1,
              "lines_added": len(S1_COMMENT) + len(S2_INSERT) + len(SIDE_INSERT)}
    return patched, report


def compile_check(inp, outp):
    """Standalone elaboration check: storage modules compile as --format=vm with the
    config decl materialized. Records rc + artifact sha for both files; never fakes a
    full package build (that is the L3 compile matrix)."""
    import subprocess
    res = []
    ok = True
    for label, path in (("input", inp), ("fork", outp)):
        art = HERE / "tmp" / ("storage-compile-%s.vmfb" % label)
        art.parent.mkdir(parents=True, exist_ok=True)
        try:
            r = subprocess.run(
                ["/home/austinsr/loom-0.3.0/.venv/bin/loom-compile", str(path),
                 "--format=vm", "--config=llm.logits=false", "--output=%s" % art],
                capture_output=True, text=True, timeout=120)
            ash = sha256_bytes(art.read_bytes()) if art.exists() else None
            res.append("%s rc=%d artifact=%s" % (label, r.returncode, ash))
            ok = ok and r.returncode == 0
        except subprocess.TimeoutExpired:
            res.append("%s timeout" % label)
            ok = False
    return ("; ".join(res) + ("; PASS" if ok else "; FAIL")).replace("\n", " ")[:400]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default=str(DEFAULT_IN))
    ap.add_argument("--out", dest="out", default=str(DEFAULT_OUT))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--no-compile-check", action="store_true")
    args = ap.parse_args()

    raw = pathlib.Path(args.inp).read_bytes()
    sha = sha256_bytes(raw)
    if sha != EXPECTED_SHA:
        print("patch_storage_int8: FATAL input sha mismatch\n  expected %s\n  actual   %s\n  (%s)"
              % (EXPECTED_SHA, sha, args.inp), file=sys.stderr)
        return 2
    text = raw.decode()
    try:
        patched, report = patch(text)
    except PatchError as e:
        print("patch_storage_int8: FATAL %s" % e, file=sys.stderr)
        return 2
    except Exception as e:
        print("patch_storage_int8: FATAL %s" % e, file=sys.stderr)
        return 2

    if args.selftest:
        return selftest(args)

    outp = pathlib.Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(patched)
    out_sha = sha256_bytes(patched.encode())
    diff = "".join(difflib.unified_diff(text.splitlines(keepends=True),
                                        patched.splitlines(keepends=True),
                                        fromfile="storage.rebase-fp8.loom (5133094f)",
                                        tofile="storage.int8.loom"))
    difffile = HERE / "records" / "storage-diff.txt"
    difffile.write_text(diff if diff.endswith("\n") else diff + "\n")

    compile_note = "not run (--no-compile-check)"
    if not args.no_compile_check:
        compile_note = compile_check(pathlib.Path(args.inp), outp)

    print("input  sha256 %s (%s)" % (sha, args.inp))
    print("output sha256 %s (%s)" % (out_sha, outp))
    print("anchors: S1 comment after line %d; S2 insert after line %d, S2 change line %d; "
          "S3 geometry line %d (104/144 -> 144/184); S4 side-region tuple after line %d; "
          "S5 draft region_at line %d; +%d lines"
          % (report["s1_line"], report["s2_insert_after_line"], report["s3_changed_line"],
             report["s4_geometry_line"], report["s5_side_region_line"], report["s6_draft_line"],
             report["lines_added"]))
    print("diff: %s" % difffile)
    print("compile check: %s" % compile_note)
    return 0


def selftest(args):
    """Positive + negative controls. Every control must fail closed.

    Two levels: CLI level (sha pin + end-to-end fork) and function level (patch()/reverse()
    guards: anchor drift on two independent anchors, S2/S3/S4 adjacency, double-apply and
    reverse-patch corruption are tested directly, because at CLI level they would be
    subsumed by the whole-file sha pin)."""
    import subprocess
    import tempfile
    results = []

    def run_case(name, in_bytes, expect):
        with tempfile.TemporaryDirectory(dir=str(HERE / "tmp")) as td:
            p = pathlib.Path(td) / "storage.loom"
            p.write_bytes(in_bytes)
            o = pathlib.Path(td) / "out.loom"
            r = subprocess.run([sys.executable, str(pathlib.Path(__file__)),
                                "--in", str(p), "--out", str(o), "--no-compile-check"],
                               capture_output=True, text=True, timeout=60)
            got = "rc=%d" % r.returncode
            ok = (expect == "pass" and r.returncode == 0 and o.exists()) or \
                 (expect != "pass" and r.returncode != 0)
            detail = (r.stderr or r.stdout).strip().splitlines()
            results.append((name, ok, got, detail[-1:] or [""]))

    def run_patch_case(name, text, expect_msg):
        try:
            out, _ = patch(text)
            results.append((name, False, "patch() accepted", [expect_msg]))
        except Exception as e:
            msg = str(e)
            ok = expect_msg in msg
            results.append((name, ok, "patch() refused", [msg]))

    raw = DEFAULT_IN.read_bytes()
    text = raw.decode()
    patched = None
    # positive: pinned input forks cleanly end-to-end (CLI also re-verifies the sha pin)
    run_case("positive: pinned input -> fork", raw, "pass")
    # positive: patch() + reverse() byte-identity (the embedded post-check ran and passed)
    try:
        patched, report = patch(text)
        identical = reverse(patched, text) == text
        results.append(("positive fn: reverse-patch byte-identity", identical,
                        "reverse(patch(input)) == input", []))
    except Exception as e:
        results.append(("positive fn: reverse-patch byte-identity", False, "patch() raised", [str(e)]))
    # fork shape: every inserted/changed line present exactly as declared, exactly once
    if patched is not None:
        plines = patched.split("\n")
        checks = {
            "S1 comment lines": all(plines.count(l) == 1 for l in S1_COMMENT),
            "S2 insert lines": all(plines.count(l) == 1 for l in S2_INSERT),
            "S2 %biased_pool changed": (plines.count(A3_NEW) == 1 and plines.count(A3_OLD) == 0),
            "S3 geometry 144/184": (plines.count(A4_NEW) == 1 and plines.count(A5_NEW) == 1 and
                                    plines.count(A4_OLD) == 0 and plines.count(A5_OLD) == 0),
            "S4 side tuple at 104": all(plines.count(l) == 1 for l in SIDE_INSERT),
            "S5 draft region_at 144": (plines.count(DRAFT_NEW) == 1 and plines.count(DRAFT_OLD) == 0),
            "kv/draft facts unchanged": (plines.count("  %kv_position_bytes = scalar.constant 1024 : i64") == 1 and
                                         plines.count("  %plane_count = scalar.constant 16 : i64") == 1 and
                                         plines.count("  %block_bytes = scalar.constant 16384 : i64") == 1),
            "lines_added": report["lines_added"] == len(S1_COMMENT) + len(S2_INSERT) + len(SIDE_INSERT),
        }
        for name, ok in checks.items():
            results.append(("fork shape: " + name, ok, "", []))
        # legacy compatibility checks from the pre-B1 selftest
        legacy = (patched.count("%sca_pos_bytes = scalar.constant 1024") == 0)
        results.append(("fork shape: no plan-literal 1024 constant", legacy, "", []))
        # negative fn: reverse-patch corruption — an edit outside the hunks is caught
        corrupt_lines = patched.split("\n")
        for idx, ln in enumerate(corrupt_lines):
            if ln.strip().startswith("func.def public @llm_storage"):
                corrupt_lines[idx] = ln + " "
                break
        corrupt = "\n".join(corrupt_lines)
        try:
            reverse(corrupt, text)
            results.append(("negative fn: reverse-patch corruption", False,
                            "reverse() accepted corrupted fork", ["expected PatchError"]))
        except Exception as e:
            results.append(("negative fn: reverse-patch corruption",
                            "post-check failed" in str(e), "reverse() refused", [str(e)]))
    # negative 1 (CLI): wrong input sha
    bad = bytearray(raw)
    i = bad.index(b"%plane_count")
    bad[i] = (bad[i] + 1) % 256
    run_case("negative CLI: wrong input sha", bytes(bad), "fail")
    # negative 2 (function): anchor drift — %pool_bytes anchor renamed, sha gate bypassed
    drift = text.replace("%pool_bytes = scalar.muli %plane_bytes, %plane_count : i64",
                         "%pool_bytes_renamed = scalar.muli %plane_bytes, %plane_count : i64")
    assert drift != text
    run_patch_case("negative fn: anchor drift (pool_bytes)", drift, "anchor not found exactly once")
    # negative 3 (function, B1): anchor drift on the NEW hunk — %geometry_one renamed
    geo_drift = text.replace("  %geometry_one = index.constant 104 : offset",
                             "  %geometry_one_x = index.constant 104 : offset")
    assert geo_drift != text
    run_patch_case("negative fn: anchor drift (geometry_one)", geo_drift, "anchor not found exactly once")
    # negative 4 (function): S2 adjacency broken (%biased_pool moved away from %pool_bytes)
    broken_adj = text.replace(
        "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
        "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64",
        "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
        "  %injected_line = scalar.constant 0 : i64\n"
        "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64")
    assert broken_adj != text
    run_patch_case("negative fn: S2 anchors not adjacent", broken_adj, "not adjacent")
    # negative 5 (function, B1): S3 adjacency broken (%geometry_two line deleted)
    geo_pair = text.replace("  %geometry_two = index.constant 144 : offset\n", "")
    assert geo_pair != text
    run_patch_case("negative fn: S3 geometry pair not adjacent", geo_pair, "not adjacent")
    # negative 6 (function, B1): S4 adjacency broken (geometry_view[12] store deleted)
    store_del = text.replace("  view.store %block_bytes, %geometry_view[12] : i64, view<13xi64>\n", "")
    assert store_del != text
    run_patch_case("negative fn: S4 block/store not adjacent", store_del, "not adjacent")
    # negative 7 (function): double-apply — feed the fork back into patch()
    if patched is not None:
        run_patch_case("negative fn: double-apply", patched, "double-apply refusal")

    n_fail = sum(1 for _, ok, _, _ in results if not ok)
    for name, ok, got, detail in results:
        print("[%s] %-45s %s %s" % ("ok" if ok else "FAIL", name, got, detail[0] if detail else ""))
    print("SELFTEST %s (%d controls, %d failures)" % ("PASS" if n_fail == 0 else "FAIL",
                                                        len(results), n_fail))
    return 0 if n_fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
