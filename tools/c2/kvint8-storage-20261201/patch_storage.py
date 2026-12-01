#!/usr/bin/env python3
"""Fail-closed text patcher: size the KV arena for the int8+block-scale global-attention
planes (1088 B/position) instead of fp8 e4m3 (1024 B/position).

Target file: program/storage.loom of the Inkling-2-Mini fp8kv package on the APU
(sha256 5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f, 216 lines).

Why this file: the store/read halves of the KVINT8 chain retarget the global-attention
K store and all 8 dense-arena K readers to the new g_kv_offset8i (1088 B/position) in
llm.loom. The arena itself, however, is declared here:

    line 51:  %kv_position_bytes = scalar.constant 1024 : i64
    line 52:  %plane_count       = scalar.constant 16   : i64
    line 53:  %plane_bytes       = scalar.muli %pool, %kv_position_bytes : i64
    line 54:  %pool_bytes        = scalar.muli %plane_bytes, %plane_count : i64

With the kernels indexing at 1088, an arena still sized at 1024 is short by 6.25 %:
every position beyond the first ~ would (for pool p) index up to p*1088-1 while the
buffer only holds p*1024-1. That is exactly the fixture-bounds class of bug that
caused a GPU page fault before (AGENTS trap 30/34): the kernel walks 64 B per position
past the end of the mapping. This patch sets the constant to 1088 so the arena
allocation matches the kernels.

Sites (2 named; the input must match the target sha256 byte-for-byte or the patcher
refuses before touching anything):
  1. header_comment      line 1: "pool x 1024 bytes (fp8 E4M3 KV heads x head_dim)"
                         -> documents the 1088-B int8+block-scale geometry
  2. kv_position_bytes   %kv_position_bytes 1024 -> 1088

Structural guards (refuse if not true):
  - line 53/54 usage: %plane_bytes = scalar.muli %pool, %kv_position_bytes and
    %pool_bytes = scalar.muli %plane_bytes, %plane_count must each occur exactly once,
    proving the patched constant is the one that sizes the pool.
  - Post-patch: no `scalar.constant 1024` and no "pool x 1024" may survive anywhere in
    the file (in the target, "1024" occurs only at the two sites above; the updated
    comment deliberately keeps the words "1024 int8 codes / 1024-elem position", so the
    check is on the old geometry texts, not on the bare substring).

The draft planes (%draft_pos_bytes, lines 115-116) are deliberately untouched:
drafting = 0 at serve time ("no drafter allocation", line 22) and the draft store
kernels are out of scope for the KVINT8 chain, exactly as the SWA ring is.

Usage:
    python3 patch_storage.py INPUT.loom OUTPUT.loom   # refuses (exit 1) unless every site hits
    python3 patch_storage.py --selftest               # fixture + negative cases, no files touched
"""
import hashlib
import sys

STORAGE_SHA256 = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"  # APU fp8kv package

COMMENT_OLD = ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes "
               "(fp8 E4M3 KV heads x head_dim).")
COMMENT_NEW = ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1088 bytes "
               "(int8+block-scale global-attention KV: 1024 int8 codes + 64 f16 scales per "
               "1024-elem position; V planes ride the same stride, e4m3, with a 64 B pad).")

CONST_OLD = "  %kv_position_bytes = scalar.constant 1024 : i64"
CONST_NEW = "  %kv_position_bytes = scalar.constant 1088 : i64"

USAGE_PLANE = "  %plane_bytes = scalar.muli %pool, %kv_position_bytes : i64"
USAGE_POOL = "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64"


class PatchError(Exception):
    def __init__(self, name, detail):
        super().__init__(f"{name}: {detail}")
        self.name = name
        self.detail = detail


def count(text, needle):
    return text.count(needle)


def patch(text, sha_check=True):
    """Apply both sites. Returns (new_text, [(site_name, hits), ...]). Refuses on any drift."""
    if sha_check:
        digest = hashlib.sha256(text.encode()).hexdigest()
        if digest != STORAGE_SHA256:
            raise PatchError("SHA_MISMATCH",
                             f"input sha256 {digest} != target {STORAGE_SHA256}; "
                             "refusing to patch a drifted storage.loom")
    out = text
    hits = []
    for name, old, new in [("header_comment", COMMENT_OLD, COMMENT_NEW),
                           ("kv_position_bytes", CONST_OLD, CONST_NEW)]:
        n = count(out, old)
        if n != 1:
            raise PatchError("SITE_COUNT_MISMATCH",
                             f"{name}: expected exactly 1 occurrence of the 1024 text, got {n}")
        out = out.replace(old, new)
        hits.append((name, 1))
    # structural guards: the constant must be the one feeding plane/pool bytes
    for name, needle in [("usage.plane_bytes", USAGE_PLANE), ("usage.pool_bytes", USAGE_POOL)]:
        if count(out, needle) != 1:
            raise PatchError("STRUCTURE_DRIFT", f"{name}: {needle!r} not found exactly once")
    # post-patch invariant: the old geometry texts must be gone (the new comment keeps
    # the words "1024 int8 codes" / "1024-elem position", so a bare "1024" substring is
    # NOT the invariant; a stray scalar.constant 1024 or the old comment line would be)
    for name, needle in [("residual.constant1024", "scalar.constant 1024"),
                         ("residual.old_comment", "pool x 1024")]:
        n_left = out.count(needle)
        if n_left != 0:
            raise PatchError("RESIDUAL_1024", f"{name}: {n_left} occurrence(s) of {needle!r} remain")
    return out, hits


# ---------------------------------------------------------------- selftest

FIXTURE = ("\n".join([
    "// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes (fp8 E4M3 KV heads x head_dim).",
    "func.def public @llm_storage(%pool: i64) -> (buffer) {",
    "  %plane_count = scalar.constant 16 : i64",
    "  %kv_position_bytes = scalar.constant 1024 : i64",
    "  %plane_bytes = scalar.muli %pool, %kv_position_bytes : i64",
    "  %pool_bytes = scalar.muli %plane_bytes, %plane_count : i64",
    "  func.return",
    "}",
]) + "\n")

# A fixture with the right SHA is impossible to build (the sha gate is on the real file),
# so selftests call patch(text, sha_check=False) and exercise the SHA gate separately.


def selftest():
    fails = []

    def check(name, ok, extra=""):
        print(f"selftest: {'PASS' if ok else 'FAIL'} {name}{(' (' + extra + ')') if extra and not ok else ''}")
        if not ok:
            fails.append(name)

    # --- positive: patch the fixture, verify invariants independently
    out, hits = patch(FIXTURE, sha_check=False)
    L = out.split("\n")
    check("2 sites reported", len(hits) == 2 and all(h == 1 for _, h in hits))
    check("constant now 1088", CONST_NEW in L and CONST_OLD not in L)
    check("comment updated", COMMENT_NEW in L and COMMENT_OLD not in L)
    check("no old geometry text survives", out.count("scalar.constant 1024") == 0 and out.count("pool x 1024") == 0)
    check("1088 constant appears exactly once (comment mentions the stride too)",
          out.count("scalar.constant 1088") == 1)
    check("plane/pool usage lines intact",
          USAGE_PLANE in L and USAGE_POOL in L
          and any(l.strip() == "%plane_count = scalar.constant 16 : i64" for l in L))
    check("file otherwise byte-identical",
          [l for l in L if "1088" not in l and "int8+block-scale" not in l] ==
          [l for l in FIXTURE.split("\n") if "1024" not in l])

    # --- negative 1: sha gate bites on a wrong file (even with the sites present)
    try:
        patch(FIXTURE, sha_check=True)
        check("negative sha-mismatch refused", False, "patch() accepted a non-target file")
    except PatchError as e:
        check("negative sha-mismatch refused", e.name == "SHA_MISMATCH", e.name)

    # --- negative 2: already-patched input (1088 in place) must be refused
    already, _ = patch(FIXTURE, sha_check=False)
    try:
        patch(already, sha_check=False)
        check("negative already-patched refused", False, "patch() re-patched a 1088 file")
    except PatchError as e:
        check("negative already-patched refused", e.name == "SITE_COUNT_MISMATCH", e.name)

    # --- negative 3: constant drifted (e.g. 1025) must be refused
    drifted = FIXTURE.replace(CONST_OLD, "  %kv_position_bytes = scalar.constant 1025 : i64")
    try:
        patch(drifted, sha_check=False)
        check("negative drifted-constant refused", False, "patch() accepted a 1025 constant")
    except PatchError as e:
        check("negative drifted-constant refused", e.name == "SITE_COUNT_MISMATCH", e.name)

    # --- negative 4: usage line missing (constant would be dead) must be refused
    dead = FIXTURE.replace(USAGE_PLANE, "  %plane_bytes = scalar.muli %pool, %plane_count : i64")
    try:
        patch(dead, sha_check=False)
        check("negative dead-constant refused", False, "patch() accepted a dead constant")
    except PatchError as e:
        check("negative dead-constant refused", e.name == "STRUCTURE_DRIFT", e.name)

    # --- negative 5: a second stray constant-1024 elsewhere must be refused after patching
    stray = FIXTURE + "\n  %other = scalar.constant 1024 : i64\n"
    try:
        patch(stray, sha_check=False)
        check("negative stray-1024 refused", False, "patch() left a residual 1024")
    except PatchError as e:
        check("negative stray-1024 refused", e.name in ("SITE_COUNT_MISMATCH", "RESIDUAL_1024"), e.name)

    if fails:
        print(f"selftest: FAIL ({len(fails)} failure(s): {fails})")
        return 1
    print("selftest: PASS (fixture: 2/2 sites; 5/5 negative cases rejected with named errors)")
    return 0


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} INPUT.loom OUTPUT.loom | --selftest", file=sys.stderr)
        return 2
    src, dst = sys.argv[1], sys.argv[2]
    text = open(src).read()
    try:
        out, hits = patch(text)
    except PatchError as e:
        print(f"REFUSED {e.name}: {e.detail}", file=sys.stderr)
        return 1
    with open(dst, "w") as f:
        f.write(out)
    for name, n in hits:
        print(f"site {name}: {n} hit(s)")
    print(f"patched {src} -> {dst} (2/2 sites, input sha256 verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
