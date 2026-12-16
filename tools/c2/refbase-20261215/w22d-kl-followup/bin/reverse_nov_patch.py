#!/usr/bin/env python3
"""reverse_nov_patch.py — recover the UNPATCHED 6ed9429d (old f16 arm, C=64) from the
November kl-patched 6ed9429d, so the d2edf75 patcher can re-apply the December-generation
instrument (the November capture kernel fails SDK 0.3.0 TARGET/005: unassumed index->offset
cast; measured on venus 2026-12-17, see evidence/).

Method (fail-closed at every step):
  1. load the pinned d2edf75 patcher's llm hunks (old/new pairs);
  2. hunks 0 (config.def) and 2 (launch site) are generation-invariant: the November patch
     and d2edf75 insert identical text there (verified: the Nov-vs-Dec llm delta is confined
     to hunk 1's capture-kernel region -- the 13-line diff between 28101983 and ca67f6e9);
     require each of their `new` texts to occur EXACTLY ONCE in 6ed9429d;
  3. hunk 1's `new` (December capture kernel) differs from the November one by exactly the
     13-line delta; locate the November region in 6ed9429d by anchoring on the December
     region's unique 100-byte prefix and suffix, extract it, and require the extracted text
     to differ from the December text by exactly 13 changed lines (difflib, n=0);
  4. P' = 6ed9429d with the three `new` regions replaced back by their `old` texts;
     require: no capture markers remain, each `old` text occurs exactly once, and P' size ==
     6ed9429d size - sum(len(new)-len(old)).
Writes P' next to this script's output arg; prints shas. Does NOT touch any other file.

Usage: reverse_nov_patch.py <nov-patched-6ed9429d.llm> <out-P'.loom>
"""
import difflib
import hashlib
import importlib.util
import sys

PATCHER = "/home/user/projects/inkling/bin/kl-patch-seq.py"
PATCHER_SHA = "2a7fba05039e3c5178b46a23e2d3c4c638eb5d97fef4e7ed295d28685ea83986"  # d2edf75
EXPECT_13 = 13  # changed-line count of the Nov-vs-Dec capture-kernel delta


def sha_text(t):
    return hashlib.sha256(t.encode()).hexdigest()


def die(msg):
    raise SystemExit(f"reverse_nov_patch: FAIL-CLOSED: {msg}")


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    src_path, out_path = sys.argv[1], sys.argv[2]
    h = hashlib.sha256(open(PATCHER, "rb").read()).hexdigest()
    if h != PATCHER_SHA:
        die(f"patcher moved: {h} != {PATCHER_SHA}")
    spec = importlib.util.spec_from_file_location("klps", PATCHER)
    klps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(klps)
    hunks = klps.llm_hunks()
    assert len(hunks) == 3, f"expected 3 llm hunks, got {len(hunks)}"

    src = open(src_path).read()
    src_sha = hashlib.sha256(src.encode()).hexdigest()
    print(f"input: {src_path}\n  sha256 {src_sha}  ({len(src)} B)")

    # --- hunks 0 and 2: generation-invariant; require exact single occurrence
    regions = []  # (found_text, old_text, label)
    for idx in (0, 2):
        old, new = hunks[idx]
        c = src.count(new)
        if c != 1:
            die(f"hunk {idx} December text occurs {c}x in input (want 1)")
        regions.append((new, old, f"hunk{idx}"))
        print(f"hunk {idx}: December text found exactly once ({len(new)} B, "
              f"sha {sha_text(new)[:12]})")

    # --- hunk 1: December capture kernel; extract the November variant by prefix/suffix
    old1, dec1 = hunks[1]
    pre, suf = dec1[:100], dec1[-100:]
    n_pre = src.count(pre)
    if n_pre != 1:
        die(f"hunk 1 prefix occurs {n_pre}x in input (want 1)")
    i = src.find(pre)
    j = src.find(suf, i + len(pre))
    if j < 0:
        die("hunk 1 suffix not found after prefix")
    nov1 = src[i:j + len(suf)]
    if nov1 == dec1:
        die("hunk 1 region identical to December text — input is not November-patched?")
    d = [x for x in difflib.unified_diff(dec1.splitlines(), nov1.splitlines(), n=0, lineterm="")
         if x.startswith(("+", "-")) and not x.startswith(("+++", "---"))]
    if len(d) != EXPECT_13:
        die(f"hunk 1 Nov-vs-Dec delta is {len(d)} changed lines (want {EXPECT_13}); "
            f"this input's instrument is not the known November generation")
    regions.append((nov1, old1, "hunk1"))
    print(f"hunk 1: November capture-kernel region extracted ({len(nov1)} B, sha "
          f"{sha_text(nov1)[:12]}); differs from December text by exactly {len(d)} lines")

    # --- reverse all three
    P = src
    removed = 0
    for found, old, label in regions:
        if P.count(found) != 1:
            die(f"{label}: region no longer unique after prior replacements")
        P = P.replace(found, old, 1)
        removed += len(found) - len(old)
    if len(P) != len(src) - removed:
        die("size invariant broken")
    # NOTE: @llm.logit_slots is ORIGINAL program text (it is part of hunk 0's `old`);
    # only the capture additions are instrument markers.
    for marker in ("@llm.capture_logits", "g_logits_capture", "@llm.capture_tail"):
        if marker in P:
            die(f"capture marker {marker} remains in P'")
    for idx, (old, _new) in enumerate(hunks):
        c = P.count(old)
        if c != 1:
            die(f"hunk {idx} old text occurs {c}x in P' (want 1)")
    print(f"P' size {len(P)} B (removed {removed} B of instrument text)")
    print(f"P' sha256 {sha_text(P)}")
    with open(out_path, "w") as f:
        f.write(P)
    print(f"written: {out_path}")


if __name__ == "__main__":
    main()