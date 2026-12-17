#!/usr/bin/env python3
"""Storage fork for kvint8-apu-port-20261217 (MASTER-PLAN §5).

Forks the live fp8 storage (sha256 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f)
into an int8-storage variant with exactly two hunks:

  S1  header comment after the KV-geometry line: documents the scale side arena
      (pool x 1024 B at byte offset pool x 16384 inside allocation 1; 16 planes x 64 B
      of f16 per-32-element-block scales for K and V, same 16-position page map).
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
records [10]/[11]/[12], allocation count 11, all allocation ids, draft region (allocation 9,
%pool-derived, untouched), recurrent 174227456, logits region, private/origins/map arithmetic
(all derive from %biased_pool -> %pool_slots -> %private_origin: single-point property).
No new allocation id (trap 52): the side arena lives inside allocation 1.

Known gate limitation (recorded, not fixable here): the geometry gate models each
region as an arena starting at 0 (StorageRegion has no base offset), while the
sidecar lives at byte pool x 16384 inside allocation 1. The int8 pair's sca-region
max_offset therefore includes the side base and refuses OUT_OF_BOUNDS structurally,
next to the inherited-reach refusals of the kv/draft regions. Verdict class is
unchanged (refuse:OUT_OF_BOUNDS, as the plan's G3 expects); the per-region margin
for sca is structural. See records/g3-storage-fork.json.

Fail-closed:
  * input sha256 must equal the pin, else exit 2;
  * every anchor must match exactly once, else exit 2;
  * double-apply refusal: an input already containing %sca_pos_bytes/%pool_plus_sca is refused;
  * post-check: removing the inserted lines and reverting the changed line must reproduce the
    input byte-for-byte (proves no other line changed).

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

A1_ANCHOR = ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes "
             "(fp8 E4M3 KV heads x head_dim).")
S1_COMMENT = [
    "// int8 port (kvint8-apu-port-20261217): code elements are i8 at the same 1024 B/position",
    "// geometry, and inside this same allocation 1, at byte offset pool x 16384, sits a scale",
    "// side arena of pool x 1024 bytes: 16 planes x 64 B per position of f16 per-32-element-block",
    "// scales (8 KV heads x 4 blocks x f16 LE, K and V), walked through the same 16-position page",
    "// map. Declared below as region 'sca' (sca_pos_bytes 64 per plane x sca_planes 16, block",
    "// 1024 = 64 x 16 positions) so the geometry gate sees it; geometry records, allocation ids",
    "// and every other region are unchanged; only allocation 1's size (%biased_pool) grows by",
    "// pool x 1024 bytes.",
]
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
ALREADY = ("%sca_pos_bytes", "%pool_plus_sca")


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def patch(text):
    """Return (patched_text, report) or raise PatchError."""
    class PatchError(Exception):
        pass

    for marker in ALREADY:
        if marker in text:
            raise PatchError("double-apply refusal: input already contains %s" % marker)
    lines = text.split("\n")

    def find_once(anchor):
        hits = [i for i, l in enumerate(lines) if l == anchor]
        if len(hits) != 1:
            raise PatchError("anchor not found exactly once (%d hits): %r" % (len(hits), anchor[:60]))
        return hits[0]

    i1 = find_once(A1_ANCHOR)
    i2 = find_once(A2_ANCHOR)
    i3 = find_once(A3_OLD)
    if not (i1 < i2 < i3):
        raise PatchError("anchors out of order: %d %d %d" % (i1, i2, i3))
    if i3 != i2 + 1:
        raise PatchError("S2 anchors not adjacent (%d, %d): expected %%biased_pool right after %%pool_bytes"
                         % (i2, i3))

    out = []
    out.extend(lines[:i1 + 1])          # through the KV-geometry comment line
    out.extend(S1_COMMENT)              # S1
    out.extend(lines[i1 + 1:i2 + 1])    # up to and including %pool_bytes line
    out.extend(S2_INSERT)               # S2 insert
    out.append(A3_NEW)                  # S2 change
    out.extend(lines[i3 + 1:])
    patched = "\n".join(out)

    # post-check: reversing the patch must reproduce the input byte-for-byte
    rev = patched.split("\n")
    seg = []
    k = 0
    while k < len(rev):
        if rev[k] == A1_ANCHOR:
            seg.append(rev[k])
            k += 1 + len(S1_COMMENT)
            continue
        if rev[k] == A2_ANCHOR:
            seg.append(rev[k])
            k += 1 + len(S2_INSERT)
            if k < len(rev) and rev[k] == A3_NEW:
                seg.append(A3_OLD)
                k += 1
            continue
        seg.append(rev[k])
        k += 1
    if "\n".join(seg) != text:
        raise PatchError("post-check failed: reverse patch does not reproduce the input byte-for-byte")

    report = {"s1_line": i1 + 2, "s2_insert_after_line": i2 + 1, "s3_changed_line": i3 + 1,
              "lines_added": len(S1_COMMENT) + len(S2_INSERT)}
    return patched, report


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
    except AssertionError as e:
        print("patch_storage_int8: FATAL post-check: %s" % e, file=sys.stderr)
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
    print("anchors: S1 after line %d, S2 insert after line %d, S2 change line %d; +%d lines"
          % (report["s1_line"], report["s2_insert_after_line"], report["s3_changed_line"],
             report["lines_added"]))
    print("diff: %s" % difffile)
    print("compile check: %s" % compile_note)
    return 0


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


def selftest(args):
    """Positive + negative controls. Every control must fail closed.

    Two levels: CLI level (sha pin + end-to-end fork) and function level (patch()
    guards: anchor drift and double-apply are tested directly, because at CLI level
    they would be subsumed by the whole-file sha pin)."""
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
    # positive: pinned input forks cleanly end-to-end
    run_case("positive: pinned input -> fork", raw, "pass")
    # positive control on the fork shape: new vars exactly once, changed line present
    try:
        patched, report = patch(text)
        shape_ok = (patched.count("%sca_planes = scalar.constant 16 : i64") == 1 and
                    patched.count("%sca_pos_bytes = scalar.constant 64 : i64") == 1 and
                    patched.count("%sca_plane_bytes = scalar.muli %pool, %sca_pos_bytes : i64") == 1 and
                    patched.count("%sca_bytes = scalar.muli %sca_plane_bytes, %sca_planes : i64") == 1 and
                    patched.count("%sca_block_bytes = scalar.constant 1024 : i64") == 1 and
                    patched.count("%pool_plus_sca = scalar.addi %pool_bytes, %sca_bytes") == 1 and
                    patched.count("%biased_pool = scalar.addi %pool_plus_sca, %alignment_bias") == 1 and
                    patched.count("%biased_pool = scalar.addi %pool_bytes, %alignment_bias") == 0 and
                    "%sca_pos_bytes = scalar.constant 1024" not in patched and
                    report["lines_added"] == len(S1_COMMENT) + len(S2_INSERT))
        results.append(("fork shape: new vars exactly once each", shape_ok, "", []))
    except Exception as e:
        results.append(("fork shape: new vars exactly once each", False, "patch() raised", [str(e)]))
        patched = None
    # negative 1 (CLI): wrong input sha
    bad = bytearray(raw)
    i = bad.index(b"%plane_count")
    bad[i] = (bad[i] + 1) % 256
    run_case("negative CLI: wrong input sha", bytes(bad), "fail")
    # negative 2 (function): anchor drift — %pool_bytes anchor renamed, sha gate bypassed
    drift = text.replace("%pool_bytes = scalar.muli %plane_bytes, %plane_count : i64",
                         "%pool_bytes_renamed = scalar.muli %plane_bytes, %plane_count : i64")
    assert drift != text
    run_patch_case("negative fn: anchor drift", drift, "anchor not found exactly once")
    # negative 3 (function): S2 adjacency broken (%biased_pool moved away from %pool_bytes)
    broken_adj = text.replace(
        "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
        "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64",
        "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64\n"
        "  %injected_line = scalar.constant 0 : i64\n"
        "  %biased_pool = scalar.addi %pool_bytes, %alignment_bias : i64")
    assert broken_adj != text
    run_patch_case("negative fn: S2 anchors not adjacent", broken_adj, "not adjacent")
    # negative 4 (function): double-apply — feed the fork back into patch()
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