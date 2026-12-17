#!/usr/bin/env python3
"""W26-D: correct the false multiple_of(%k_arg, 256) contract in @g_row_scale_f16_tiles.

Investigation 601be3b5-b5f5-4608-9026-fafe5f4a478a (lane w25b-c1-contract).
Program: w8a-combined/build/casper-deployed.w8a-combined.loom
(sha256 534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb, the LIVE
casper :8402 program).

The kernel's k4 = k/4 column decomposition (view<[%rows]x[%k4]x4xf32>, vector<4>
loads) requires k % 4 == 0. The 256-wide lane stride loop
  scf.for %c = [%lane to %k4 step %c256]
covers [0, k/4) for ANY k/4 (each lane handles indices c == lane (mod 256)), so
k % 256 == 0 is NOT a requirement of the kernel. Every launch in @llm_advance
passes %k_arg = %nFE = index.constant 1152 (48 sites; 1152 = 4.5 x 256), so the
declared multiple_of(%k_arg, 256) is false on every launch of every t=4096/2048/
1024 epoch while the kernel is functionally correct (W25-B: the violating arms
are measured deterministic).

Fix: multiple_of(%k_arg, 256) -> multiple_of(%k_arg, 4)  (the true invariant),
plus the matching correction of the stale "(k is a multiple of 256)" comment in
the same kernel body. The range(%k_arg, 256, 65536) fact is TRUE (1152 is in
range) and is consumed by the amdgpu.address.u32 proof (w26b rs_stripallk:
removing all k facts fails the build), so it is left untouched. The two sibling
kernels g_row_scale_f16 (:17589) and g_row_scale_f16_live_lv (:84115) carry the
same fact line but are not violated (their launches pass 256-aligned k; W25-B
found row_scale_tiles the only broken fact in the program) and are left
untouched.

Compile parity evidence (w26b-rowscale-overrun/work, SDK 0.3.0, gfx1201):
base / nofact / truefact4 / truefact128 all hash
c7185a2766805a1b7858421b39ff6f40769cf8f587104a269af48a6c4f569342 — the
multiple_of fact is compiler-inert, so this contract correction is
behaviourally inert (re-verified this lane, both targets).

Style: kl-patch-seq.py / W25-C patch_abi_surface.py fail-closed hunks: pinned
source sha, exact-line anchors, byte-parity assertion on all other lines,
idempotent (refuses on already-applied), no regex-on-whole-file.
"""
import hashlib
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    "../../w8a-combined/build/casper-deployed.w8a-combined.loom"
DST = sys.argv[2] if len(sys.argv) > 2 else \
    "llm.w8a-combined.rowscale-factfix.loom"

PIN_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
PIN_NAME = "casper-deployed.w8a-combined.loom"

KERNEL_LINE = 'kernel.def export("g_row_scale_f16_tiles") @g_row_scale_f16_tiles(%rows: index) {'
FACT_OLD = '  %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 256)] : index'
FACT_NEW = '  %k = index.assume %k_arg [range(%k_arg, 256, 65536), multiple_of(%k_arg, 4)] : index'
CMT_OLD = ('  // vector<4> steps (k is a multiple of 256): each step of a scalar loop '
           'waits for its load (and in pass 2')
CMT_NEW = ('  // vector<4> steps (k is a multiple of 4; 256 lanes stride by 256 over k/4 '
           'columns, so any k/4 is covered): each step of a scalar loop waits for its load '
           '(and in pass 2')

TOPLEVEL = ('kernel.def ', 'command.def ', 'template.', 'func.def ', 'buffer.def ',
            'command.def public', 'template.decl', 'template.def')


def fail(msg):
    print(f"FAIL-CLOSED: {msg}", file=sys.stderr)
    sys.exit(1)


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    import os
    if os.path.basename(SRC) != PIN_NAME:
        fail(f"source {SRC} is not the pinned {PIN_NAME}")
    have = sha256(SRC)
    if have != PIN_SHA:
        fail(f"source sha mismatch: have {have}, want {PIN_SHA}")

    lines = open(SRC, "r", encoding="utf-8", newline="").read().split("\n")

    # 1. the kernel block (exactly one def; block ends at the next top-level def)
    defs = [i for i, l in enumerate(lines) if l == KERNEL_LINE]
    if len(defs) != 1:
        fail(f"expected exactly one {KERNEL_LINE!r}, found {len(defs)}")
    start = defs[0]
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith(TOPLEVEL):
            end = i
            break

    # 2. anchors inside the block, exactly once each
    fact = [i for i in range(start, end) if lines[i] == FACT_OLD]
    fact_new = [i for i in range(start, end) if lines[i] == FACT_NEW]
    cmt = [i for i in range(start, end) if lines[i] == CMT_OLD]
    if fact_new:
        fail("already applied: multiple_of(%k_arg, 4) present in the _tiles block")
    if len(fact) != 1:
        fail(f"expected exactly one fact line in the _tiles block, found {len(fact)}")
    if len(cmt) != 1:
        fail(f"expected exactly one stale comment line in the _tiles block, found {len(cmt)}")
    fi, ci = fact[0], cmt[0]
    if not (start < fi < ci < end):
        fail(f"anchor order wrong: fact@{fi + 1} comment@{ci + 1} block@{start + 1}..{end}")

    # 3. apply exactly the two line edits; every other line stays byte-identical
    out = lines[:]
    out[fi] = FACT_NEW
    out[ci] = CMT_NEW
    changed = [i for i in range(len(lines)) if lines[i] != out[i]]
    if sorted(changed) != sorted([fi, ci]):
        fail(f"unexpected changed-line set {sorted(i + 1 for i in changed)}")

    with open(DST, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(out))
    dst_sha = sha256(DST)
    with open(DST + ".sha256", "w", encoding="utf-8") as f:
        f.write(dst_sha + "  " + DST + "\n")
    print(f"OK: {len(lines)} lines, changed {sorted(i + 1 for i in changed)} "
          f"(1-based), out sha256 {dst_sha}")
    print(f"OK: {DST}")


if __name__ == "__main__":
    main()
