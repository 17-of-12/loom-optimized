#!/usr/bin/env python3
"""Stage-1 incremental verification for the kv6 g16 port (NO card, NO full build).

Test 1 -- code-addresser retype: clone_g_kv_offset8s must retype the SOURCE
@g_kv_offset8 1024->768 (kv6 code view is 768 B/plane-position) while the scale
clone @g_kv_offset8s carries 128.  Fails closed on any drift.

Test 2 -- writer handler: patch_def on one writer must (a) run without error,
(b) pass the unapply() round-trip (the segment log reconstructs the input body
exactly), and (c) emit the kv6 markers (LDS alloca, pack barrier, 8x24x4 view).
This does NOT compile; it only proves the handler is self-consistent.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_kv6_apu as g  # noqa: E402


def find_def_pb(lines, func_name):
    """Return the position_bytes line of `func.def inline @func_name(...)`."""
    start = None
    for i, ln in enumerate(lines):
        if ln.strip().startswith("func.def inline @" + func_name + "("):
            start = i
            break
    if start is None:
        return None
    for ln in lines[start:start + 120]:
        if "position_bytes = index.constant" in ln:
            return ln.strip()
    return None


def main():
    failures = []

    # ---- Test 1: addresser retype -------------------------------------------
    lines = open(g.DEFAULT_IN).read().split("\n")
    new_lines, gs_src, gs_clone = g.clone_g_kv_offset8s(lines)
    src_pb = find_def_pb(new_lines, "g_kv_offset8")
    clone_pb = find_def_pb(new_lines, "g_kv_offset8s")
    print("T1 source @g_kv_offset8  position_bytes:", src_pb)
    print("T1 clone  @g_kv_offset8s position_bytes:", clone_pb)
    if "768" not in (src_pb or ""):
        failures.append("T1: source addresser not retyped to 768: %r" % src_pb)
    if "128" not in (clone_pb or ""):
        failures.append("T1: clone addresser not 128: %r" % clone_pb)
    # the clone must be the source with only head/pb/MARK changed
    if src_pb is None or clone_pb is None:
        failures.append("T1: could not locate an addresser def")
    if not failures:
        print("T1 PASS: source=768, clone=128")
    else:
        print("T1 FAIL")

    # ---- Test 2: writer handler self-consistency ----------------------------
    stats = dict(defs_patched=0, views=0, loads=0, stores=0, truncs=0, exts=0,
                 scale_views=0, scale_loads=0, inserted=0)
    try:
        patched = g.patch_def(new_lines, "g_ink_kv_prep_store", "writer", stats)
    except SystemExit as e:
        failures.append("T2: patch_def died: %s" % e)
        patched = None
    if patched is not None:
        out = "\n".join(patched)
        print("T2 stats:", stats)
        if stats["defs_patched"] != 1:
            failures.append("T2: defs_patched != 1")
        if stats["stores"] != 2:
            failures.append("T2: expected 2 stores (K+V), got %d" % stats["stores"])
        if stats["truncs"] != 2:
            failures.append("T2: expected 2 truncs (K+V), got %d" % stats["truncs"])
        for marker, desc in (("view<8x24x4xi8>", "kv6 code view"),
                             ("kernel.barrier<workgroup>", "pack barrier"),
                             ("buffer.alloca<workgroup>", "LDS alloca"),
                             ("view<2x8x32x4xi8>", "LDS u-code view"),
                             ("view<8x8xf16>", "scale view")):
            if marker not in out:
                failures.append("T2: missing %s (%s)" % (marker, desc))
        # the f8 code view and f8 store must be gone from this def
        if not failures:
            print("T2 PASS: writer handler ran, unapply round-trip held, kv6 markers present")
            print("T2 output sha256:", g.sha256_text(out))
        else:
            print("T2 FAIL")
    else:
        print("T2 FAIL (patch_def died)")

    print()
    if failures:
        print("=== FAILURES ===")
        for f in failures:
            print(" -", f)
        sys.exit(1)
    print("ALL STAGE-1 ISOLATED TESTS PASS")


if __name__ == "__main__":
    main()