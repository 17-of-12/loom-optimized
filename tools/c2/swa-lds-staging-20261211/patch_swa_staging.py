#!/usr/bin/env python3
"""Stage KV + rel-bias through LDS in `g_ink_attn_split_swa` so a workgroup
fetches each KV ring line and rel-bias row once instead of three times
(L3 port of the shipped `span_l1` recipe, tools/c2/apu-spanl1-lds-20261203).

Why this shape
--------------
`g_ink_attn_split_swa` (base.loom:42873, program c8ab834b) is launched with
`workgroup_size(96)` = 3 wavefronts, and its key loop carries three loads with
**no `%wave` term**: `kv_ring[%rp, %kh, %lane, %c0]`, `vv_ring[%rp, %kh, %lane,
%c0]` (views `1040x8x32x4xf16`, 256 B per (key, kh) row) and `rbv[%db, %c0]`
(view `1024x16xf32`, 64 B per row) — `%hd = kh*3 + wave` feeds only the q/r
loads.  All three waves ask the memory system for the byte-identical 576 B per
key; 2 of the 3 requests (and their `vmcnt` stalls) fetch nothing new.  This is
the un-staged sibling of the shipped `span_l1` staging (S52: decode
189.294 -> 143.398 ms/token, -24.2 %, 16/16, deployed).

The port
--------
* `%lds` — one 36,864 B workgroup buffer at kernel scope (the ceiling the gdn
  window set; the full 1,024-key window is 512 KB and cannot be staged whole):
    offset 0      `ldsk view<8x8x32x4xf16>`  8 pages x 8 positions x 32 lanes x 4 f16 = 16,384 B
    offset 16,384 `ldsv view<8x8x32x4xf16>`  16,384 B
    offset 32,768 `ldsr view<8x8x16xf32>`    8 pages x 8 rows x 16 f32 = 4,096 B
  i.e. 8 pages x (256 B K + 256 B V) per position + 64 B rel-bias = 8 pages x 576 B/position
  x 8 positions = 36,864 B exactly.
* the flat key loop `scf.for %k = [%st to %en step %c1]` becomes the page
  structure `g_ink_attn_split` already ships in this program: outer
  `scf.for %pg` over pages aligned to 8 keys (bounds from st/en in key space),
  inner `scf.for %i` over the page's live positions, both carrying the softmax
  state (m, l, acc) — the same nested-carry pattern as that kernel's near arm.
* per page: wave 0 (index.cmp eq, %wave, %c0) stages its live positions into
  page slot `pg % 8`; `kernel.barrier<workgroup>`; all three waves consume from
  LDS; the loop-top barrier of the next page covers the trailing-barrier role
  (no wave 0 overwrite while waves 1/2 still read).  Two barriers per page, as
  the shipped recipe did.
* the consumer's fp text is carried over verbatim — same op names, same
  operand order, same recurrence; only the load sources move from
  `%kv_ring`/`%vv_ring`/`%rbv` to `%ldsk`/`%ldsv`/`%ldsr`.  The fp8/f16 values
  round-trip LDS bit-exactly (f16 in, f16 out), so L1 must be byte-identical.

Bank behaviour (gfx1151: 32 banks x 4 B, 128 B/cycle): a K/V row read is
256 B spread over 32 lanes x 8 B; the page layout [pos][lane][4xf16] puts
lanes 0-15 in bytes 0-127 and 16-31 in bytes 128-255, so the 2-cycle wave read
is conflict-free (each bank hit by exactly one lane per phase).  The rel-bias
row is a same-address 64 B read by the whole wave: LDS broadcast, 1 phase.

No launch arguments are added or reordered: the workgroup allocation is
kernel-scope, so the `launch(...)` ABI and all 80 launch sites of
`@g_ink_attn_split_swa` under `@llm_advance` are untouched (the C1 wedge,
tools/c2/apu-swastage-20261211/REPORT.md job 1, was an ABI change this patch
does not make).

Usage:
    patch_swa_staging.py SRC.loom DST.loom [--expect-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) unless every named site matches the
expected count, the source sha matches --expect-sha256 when given, the source
is not already patched, and only the named regions change.
"""
import argparse
import hashlib
import sys

KERNEL = 'kernel.def export("g_ink_attn_split_swa") @g_ink_attn_split_swa(%tokens: index) {'

MARKER = '  // swa-lds-staging-20261211: 36,864 B workgroup KV+rel-bias staging (8 pages x 8 positions)'

SCAL4 = '  %scale4 = vector.splat %scale : vector<4xf32>'

LDS_LINES = [
    MARKER,
    '  %cLDS = index.constant 36864 : offset',
    '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
    '  %offV = index.constant 16384 : offset',
    '  %offR = index.constant 32768 : offset',
    '  %ldsk = buffer.view %lds[%zero] : buffer -> view<8x8x32x4xf16>',
    '  %ldsv = buffer.view %lds[%offV] : buffer -> view<8x8x32x4xf16>',
    '  %ldsr = buffer.view %lds[%offR] : buffer -> view<8x8x16xf32>',
]

FOR_OLD = ('      %mf, %lf, %af = scf.for %k = [%st to %en step %c1]'
           '(%m = %neg_inf : f32, %l = %zero_f : f32, %acc = %zero4 : vector<4xf32>) -> (f32, f32, vector<4xf32>) {')

# the flat key loop as shipped: 29 lines, %k-driven, three no-%wave global loads.
BODY_OLD = [
    FOR_OLD,
    '        %kp_v = index.add %w_low, %k : index',
    '        %kp = index.assume %kp_v [range(%kp_v, 0, 1048575)] : index',
    '        %rp_v = index.rem %kp, %cRING : index',
    '        %rp = index.assume %rp_v [range(%rp_v, 0, 1039)] : index',
    '        %kh16 = vector.load %kv_ring[%rp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
    '        %k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>',
    '        %vh16 = vector.load %vv_ring[%rp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
    '        %v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>',
    '        %p4 = vector.dotf<reassoc|contract> %q4, %k4, %zero_f : vector<4xf32>, vector<4xf32>, f32',
    '        %s_qk = kernel.subgroup.reduce<addf> %p4 : f32',
    '        %dist = index.sub %pos, %kp : index',
    '        %db = index.assume %dist [range(%dist, 0, 1023)] : index',
    '        %bv = vector.load %rbv[%db, %c0] : view<1024x16xf32> -> vector<16xf32>',
    '        %rb = vector.dotf<reassoc|contract> %r16, %bv, %zero_f : vector<16xf32>, vector<16xf32>, f32',
    '        %s = scalar.addf %s_qk, %rb : f32',
    '        %nm = scalar.maxnumf %m, %s : f32',
    '        %ms = scalar.subf %m, %nm : f32',
    '        %al = scalar.expf<afn> %ms : f32',
    '        %ls = scalar.mulf %l, %al : f32',
    '        %alv = vector.splat %al : vector<4xf32>',
    '        %as = vector.mulf %acc, %alv : vector<4xf32>',
    '        %ds = scalar.subf %s, %nm : f32',
    '        %pv = scalar.expf<afn> %ds : f32',
    '        %nl = scalar.addf %ls, %pv : f32',
    '        %pvv = vector.splat %pv : vector<4xf32>',
    '        %na = vector.fmaf %pvv, %v4, %as : vector<4xf32>',
    '        scf.yield %nm, %nl, %na : f32, f32, vector<4xf32>',
    '      }',
]

# the staged structure: page bounds (aligned to 8 keys in key space), outer page
# loop carrying (m, l, acc), wave-0 staging into page slot pg % 8, two barriers
# per page, inner position loop over the live positions with the fp text
# verbatim (only the three load sources move to LDS).
PREAMBLE = [
    '      %cP = index.constant 8 : index',
    '      %st_kp_v = index.add %w_low, %st : index',
    '      %st_kp = index.assume %st_kp_v [range(%st_kp_v, 0, 1048575)] : index',
    '      %en_kp_v = index.add %w_low, %en : index',
    '      %en_kp = index.assume %en_kp_v [range(%en_kp_v, 1, 1048576)] : index',
    '      %pg0 = index.div %st_kp, %cP : index',
    '      %en_m1_v = index.sub %en_kp, %c1 : index',
    '      %en_m1 = index.assume %en_m1_v [range(%en_m1_v, 0, 1048575)] : index',
    '      %pg1_0 = index.div %en_m1, %cP : index',
    '      %pg1 = index.add %pg1_0, %c1 : index',
    '      %w0f = index.cmp eq, %wave, %c0 : index',
]

BODY_NEW = PREAMBLE + [
    FOR_OLD.replace('%k = [%st to %en', '%pg = [%pg0 to %pg1'),
    '        %p_base = index.mul %pg, %cP : index',
    '        %lo_kp = index.max %p_base, %st_kp : index',
    '        %p_next = index.add %p_base, %cP : index',
    '        %hi_kp = index.min %p_next, %en_kp : index',
    '        %n_in_pg = index.sub %hi_kp, %lo_kp : index',
    '        %pg8_v = index.rem %pg, %cP : index',
    '        %pg8 = index.assume %pg8_v [range(%pg8_v, 0, 7)] : index',
    '        kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)',
    '        scf.if %w0f {',
    '          scf.for %si = [%c0 to %n_in_pg step %c1] {',
    '            %si_b = index.assume %si [range(%si, 0, 7)] : index',
    '            %skp_v = index.add %lo_kp, %si : index',
    '            %skp = index.assume %skp_v [range(%skp_v, 0, 1048575)] : index',
    '            %srp_v = index.rem %skp, %cRING : index',
    '            %srp = index.assume %srp_v [range(%srp_v, 0, 1039)] : index',
    '            %skh16 = vector.load %kv_ring[%srp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
    '            vector.store %skh16, %ldsk[%pg8, %si_b, %lane, %c0] : vector<4xf16>, view<8x8x32x4xf16>',
    '            %svh16 = vector.load %vv_ring[%srp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
    '            vector.store %svh16, %ldsv[%pg8, %si_b, %lane, %c0] : vector<4xf16>, view<8x8x32x4xf16>',
    '            %sdb_v = index.sub %pos, %skp : index',
    '            %sdb = index.assume %sdb_v [range(%sdb_v, 0, 1023)] : index',
    '            %sbv = vector.load %rbv[%sdb, %c0] : view<1024x16xf32> -> vector<16xf32>',
    '            vector.store %sbv, %ldsr[%pg8, %si_b, %c0] : vector<16xf32>, view<8x8x16xf32>',
    '            scf.yield',
    '          }',
    '        }',
    '        kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)',
    '        %m1, %l1, %a1 = scf.for %i = [%c0 to %n_in_pg step %c1]'
    '(%mi = %m : f32, %li = %l : f32, %ai = %acc : vector<4xf32>) -> (f32, f32, vector<4xf32>) {',
    '          %kp_v = index.add %lo_kp, %i : index',
    '          %kp = index.assume %kp_v [range(%kp_v, 0, 1048575)] : index',
    '          %i_b = index.assume %i [range(%i, 0, 7)] : index',
    '          %kh16 = vector.load %ldsk[%pg8, %i_b, %lane, %c0] : view<8x8x32x4xf16> -> vector<4xf16>',
    '          %k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>',
    '          %vh16 = vector.load %ldsv[%pg8, %i_b, %lane, %c0] : view<8x8x32x4xf16> -> vector<4xf16>',
    '          %v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>',
    '          %p4 = vector.dotf<reassoc|contract> %q4, %k4, %zero_f : vector<4xf32>, vector<4xf32>, f32',
    '          %s_qk = kernel.subgroup.reduce<addf> %p4 : f32',
    '          %dist = index.sub %pos, %kp : index',
    '          %db = index.assume %dist [range(%dist, 0, 1023)] : index',
    '          %bv = vector.load %ldsr[%pg8, %i_b, %c0] : view<8x8x16xf32> -> vector<16xf32>',
    '          %rb = vector.dotf<reassoc|contract> %r16, %bv, %zero_f : vector<16xf32>, vector<16xf32>, f32',
    '          %s = scalar.addf %s_qk, %rb : f32',
    '          %nm = scalar.maxnumf %mi, %s : f32',
    '          %ms = scalar.subf %mi, %nm : f32',
    '          %al = scalar.expf<afn> %ms : f32',
    '          %ls = scalar.mulf %li, %al : f32',
    '          %alv = vector.splat %al : vector<4xf32>',
    '          %as = vector.mulf %ai, %alv : vector<4xf32>',
    '          %ds = scalar.subf %s, %nm : f32',
    '          %pv = scalar.expf<afn> %ds : f32',
    '          %nl = scalar.addf %ls, %pv : f32',
    '          %pvv = vector.splat %pv : vector<4xf32>',
    '          %na = vector.fmaf %pvv, %v4, %as : vector<4xf32>',
    '          scf.yield %nm, %nl, %na : f32, f32, vector<4xf32>',
    '        }',
    '        scf.yield %m1, %l1, %a1 : f32, f32, vector<4xf32>',
    '      }',
]


def refuse(msg: str) -> int:
    print(f"REFUSING: {msg}", file=sys.stderr)
    return 2


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count(lines, needle):
    return sum(1 for line in lines if line == needle)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--expect-sha256", default=None, help="refuse unless SRC hashes to this")
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    args = ap.parse_args()

    src_sha = sha256(args.src)
    if args.expect_sha256 and src_sha != args.expect_sha256:
        return refuse(f"{args.src} sha256 {src_sha} != expected {args.expect_sha256}")

    with open(args.src, "r", errors="strict") as fh:
        lines = fh.read().split("\n")

    k = [n for n, line in enumerate(lines) if line == KERNEL]
    if len(k) != 1:
        return refuse(f"{args.src} has {len(k)} lines matching the kernel definition, expected 1")
    k0 = k[0]
    closes = [n for n in range(k0 + 1, len(lines)) if lines[n] == "}"]
    if not closes:
        return refuse(f"no closing `}}` found for {KERNEL}")
    k1 = closes[0]
    region = lines[k0:k1 + 1]

    if MARKER in region:
        return refuse(f"{args.src} already carries the swa-lds-staging-20261211 marker "
                      f"(line {k0 + 1 + region.index(MARKER)}); refusing to patch twice")

    # fail-closed preconditions on the unpatched kernel
    if count(region, SCAL4) != 1:
        return refuse(f"found {count(region, SCAL4)} `%scale4` lines in the kernel, expected 1")
    if count(region, FOR_OLD) != 1:
        return refuse(f"found {count(region, FOR_OLD)} flat-key-loop headers, expected 1")
    if count(region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer") != 0:
        return refuse("kernel already has a workgroup allocation")
    for line in region:
        if line.strip() == "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)":
            return refuse("kernel already carries a workgroup barrier")

    f0 = region.index(FOR_OLD)
    if region[f0:f0 + len(BODY_OLD)] != BODY_OLD:
        first = next(i for i in range(len(BODY_OLD)) if region[f0 + i] != BODY_OLD[i])
        return refuse(f"flat-key-loop body diverges from the 29 shipped lines at "
                      f"L{k0 + 1 + f0 + first + 1}: {region[f0 + first][:70]!r}")

    # every name the patch DEFINES must be absent from the kernel outside the loop we
    # replace (names the new body re-binds inside the loop, e.g. %kp, are scoped there)
    new_defs = ['%cP', '%st_kp_v', '%st_kp', '%en_kp_v', '%en_kp', '%pg0', '%en_m1_v',
                '%en_m1', '%pg1_0', '%pg1', '%w0f', '%pg', '%p_base', '%lo_kp', '%p_next',
                '%hi_kp', '%n_in_pg', '%pg8_v', '%pg8', '%si', '%si_b', '%skp_v', '%skp', '%srp_v',
                '%srp', '%skh16', '%svh16', '%sdb_v', '%sdb', '%sbv', '%m1', '%l1', '%a1',
                '%i', '%i_b', '%mi', '%li', '%ai']
    outside = region[:f0] + region[f0 + len(BODY_OLD):]
    clash = [n for n in new_defs if any(tok.rstrip('(),[]') == n for line in outside
                                        for tok in line.split())]
    if clash:
        return refuse(f"new SSA names clash with existing kernel names: {clash}")

    new_region = (region[:f0] + BODY_NEW
                  + region[f0 + len(BODY_OLD):])
    # LDS allocation after %scale4
    s4 = new_region.index(SCAL4)
    new_region = new_region[:s4 + 1] + LDS_LINES + new_region[s4 + 1:]

    checks = [
        ("workgroup LDS buffers", 0,
         count(new_region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer"), 1),
        ("workgroup barriers", 0,
         sum(1 for line in new_region if line.strip() == "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)"), 2),
        ("LDS-sourced KV loads", 0,
         sum(1 for line in new_region if "vector.load %ldsk[" in line or "vector.load %ldsv[" in line), 2),
        ("LDS-sourced rel-bias loads", 0,
         sum(1 for line in new_region if "vector.load %ldsr[" in line), 1),
        ("LDS stores (wave-0 staging)", 0,
         sum(1 for line in new_region if "vector.store" in line and ("%ldsk[" in line or "%ldsv[" in line or "%ldsr[" in line)), 3),
    ]
    for name, want_before, got_after, want_after in checks:
        if got_after != want_after:
            return refuse(f"{name}: {got_after} after patching, expected {want_after}")

    out_lines = lines[:k0] + new_region + lines[k1 + 1:]
    outside_ok = out_lines[:k0] == lines[:k0] and out_lines[k0 + len(new_region):] == lines[k1 + 1:]
    if not outside_ok:
        return refuse("lines outside the g_ink_attn_split_swa kernel would change")

    text = "\n".join(out_lines)
    if not args.dry_run:
        with open(args.dst, "w") as fh:
            fh.write(text)

    print(f"# {args.src}  sha256 {src_sha}  ({len(lines)} lines)")
    print(f"# kernel: {KERNEL}  region L{k0 + 1}..L{k1 + 1} ({len(region)} lines)")
    if not args.dry_run:
        print(f"# {args.dst}  sha256 {sha256(args.dst)}  ({len(out_lines)} lines)")
    else:
        print(f"# {args.dst}  (dry run, not written)")
    print(f"  L{k0 + 1 + s4 + 1}: insert workgroup LDS staging buffers ({len(LDS_LINES)} lines)")
    print(f"  L{k0 + 1 + f0 + 1}..{k0 + 1 + f0 + len(BODY_OLD)}: {len(BODY_OLD)}-line flat key loop -> "
          f"{len(PREAMBLE) + len(BODY_NEW)} lines (page bounds + outer page loop + wave-0 staging + "
          f"2 barriers/page + LDS-sourced inner loop, fp text verbatim)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
