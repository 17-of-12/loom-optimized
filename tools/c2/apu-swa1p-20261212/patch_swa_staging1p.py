#!/usr/bin/env python3
"""Stage KV + rel-bias through LDS in `g_ink_attn_split_swa` at the
RESIDENCY-CORRECT budget: one page slot (4,608 B) instead of eight (36,864 B).

This is the 1-page rebuild specified by
`tools/c2/swa-lds-staging-20261211/HANDOFF.md` §1 — the exact delta from the
committed 8-page patcher (`tools/c2/swa-lds-staging-20261211/patch_swa_staging.py`),
parameterised here so the two budgets are one formula rather than two files:

    PGS (page-slot count)      8                     -> 1
    workgroup buffer bytes     PGS * 4608            36,864 -> 4,608
    K/V staging view           view<8x8x32x4xf16>    -> view<1x8x32x4xf16>
    rel-bias staging view      view<8x8x16xf32>      -> view<1x8x16xf32>
    slot index expression      `mul %pg,%cP` + `rem` + `range(.., 0, PGS-1)`
                               -> the constant %c0  (rem by 1 is 0)

Everything else — the page bounds, the outer page loop carrying (m, l, acc), the
wave-0 staging predicate, the two barriers per page, the inner consume loop and
all fp text — is byte-for-byte the committed, L1-verified 8-page body.

Why 1 page and not 8 (the 8-page negative, same lane, REPORT.md §2/F5)
---------------------------------------------------------------------
36,864 B of LDS made `amdgpu.lds` the limiting resource: residency 16 -> 3
subgroups/SIMD (compile report; floor(65,536 / 36,864) = 1 WG/CU on the device)
and emulator deep ticks x11.0. The budget had been set by the LDS *ceiling* the
gdn window named, not by the residency *cliff*; the shipped S52 `span_l1` win
used 4,096 B with residency unchanged at 16 on both arms. With PGS=1:
4,608 B -> floor(65,536 / 4,608) = 14 WGs/CU, and the compile tier stays at the
base kernel's `max_waves` tier. The 8-page build's own report says the extra
32,256 B bought nothing structurally ("the loop is barrier serialized, so depth
1 never aliases"), which is what makes a 1-page rebuild strictly better.

Usage:
    patch_swa_staging1p.py SRC.loom DST.loom [--pages N] [--expect-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) unless every named site matches the
expected count, the source sha matches --expect-sha256 when given, the source
carries none of the known staging markers (no double patching), and only the
named regions change.
"""
import argparse
import hashlib
import sys

KERNEL = 'kernel.def export("g_ink_attn_split_swa") @g_ink_attn_split_swa(%tokens: index) {'

SCAL4 = '  %scale4 = vector.splat %scale : vector<4xf32>'

# Markers of every patcher generation, so a patched file is never patched twice.
MARKERS = {
    8: '  // swa-lds-staging-20261211: 36,864 B workgroup KV+rel-bias staging (8 pages x 8 positions)',
    1: '  // swa-lds-staging 1-page (bench7 apu-swa1p-20261212): 4,608 B workgroup KV+rel-bias staging (1 slot x 8 positions)',
}

FOR_OLD = ('      %mf, %lf, %af = scf.for %k = [%st to %en step %c1]'
           '(%m = %neg_inf : f32, %l = %zero_f : f32, %acc = %zero4 : vector<4xf32>)'
           ' -> (f32, f32, vector<4xf32>) {')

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

# Names the new body defines INSIDE the replaced region (so they must be absent
# outside it). Names that only exist when PGS > 1 are added in body_for().
BASE_NEW_DEFS = ['%cP', '%st_kp_v', '%st_kp', '%en_kp_v', '%en_kp', '%pg0', '%en_m1_v',
                 '%en_m1', '%pg1_0', '%pg1', '%w0f', '%pg', '%p_base', '%lo_kp', '%p_next',
                 '%hi_kp', '%n_in_pg', '%si', '%si_b', '%skp_v', '%skp', '%srp_v',
                 '%srp', '%skh16', '%svh16', '%sdb_v', '%sdb', '%sbv', '%m1', '%l1', '%a1',
                 '%i', '%i_b', '%mi', '%li', '%ai']


def lds_lines(pages: int) -> list[str]:
    """Workgroup buffer + the three staging views, derived from the slot count.

    Per slot: K = 8 positions x 32 lanes x 4 f16 = 2,048 B
              V = 2,048 B
              rel-bias = 8 rows x 16 f32 = 512 B      -> 4,608 B per slot.
    """
    off_v = pages * 2048
    off_r = pages * 2048 + pages * 2048
    return [
        MARKERS[pages] if pages in MARKERS else f'  // swa-lds-staging {pages}-page',
        f'  %cLDS = index.constant {pages * 4608} : offset',
        '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
        f'  %offV = index.constant {off_v} : offset',
        f'  %offR = index.constant {off_r} : offset',
        f'  %ldsk = buffer.view %lds[%zero] : buffer -> view<{pages}x8x32x4xf16>',
        f'  %ldsv = buffer.view %lds[%offV] : buffer -> view<{pages}x8x32x4xf16>',
        f'  %ldsr = buffer.view %lds[%offR] : buffer -> view<{pages}x8x16xf32>',
    ]


def body_new(pages: int) -> list[str]:
    """The staged structure for a given slot count (PGS).

    The page index is `%pg`; the slot it stages into is `pg % PGS`:
      * PGS == 1 -> the remainder is the constant 0, so the slot expression is
        `%c0` and the `mul`/`rem`/`range` proof trio disappears (HANDOFF §1.2).
      * PGS  > 1 -> `mul %pg, %cP` then `rem ..., %cP` with `range(x, 0, PGS-1)`
        (the 8-page form; `range`'s hi is INCLUSIVE in this IR).
    Everything else is the same text for every PGS.
    """
    assert pages >= 1
    kv_view = f'view<{pages}x8x32x4xf16>'
    rb_view = f'view<{pages}x8x16xf32>'
    preamble = [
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
    defs = [] if pages == 1 else [
        f'        %pg{pages}_v = index.rem %pg, %cP : index' if pages != 8 else
        '        %pg8_v = index.rem %pg, %cP : index',
        (f'        %pg{pages} = index.assume %pg{pages}_v [range(%pg{pages}_v, 0, {pages - 1})] : index'
         if pages != 8 else '        %pg8 = index.assume %pg8_v [range(%pg8_v, 0, 7)] : index'),
    ]
    slot = '%c0' if pages == 1 else ('%pg8' if pages == 8 else f'%pg{pages}')
    if pages != 1:
        assert slot in "".join(defs), "slot name must be defined by the emitted defs"
    body = preamble + [
        FOR_OLD.replace('%k = [%st to %en', '%pg = [%pg0 to %pg1'),
        '        %p_base = index.mul %pg, %cP : index',
        '        %lo_kp = index.max %p_base, %st_kp : index',
        '        %p_next = index.add %p_base, %cP : index',
        '        %hi_kp = index.min %p_next, %en_kp : index',
        '        %n_in_pg = index.sub %hi_kp, %lo_kp : index',
    ] + defs + [
        '        kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)',
        '        scf.if %w0f {',
        '          scf.for %si = [%c0 to %n_in_pg step %c1] {',
        '            %si_b = index.assume %si [range(%si, 0, 7)] : index',
        '            %skp_v = index.add %lo_kp, %si : index',
        '            %skp = index.assume %skp_v [range(%skp_v, 0, 1048575)] : index',
        '            %srp_v = index.rem %skp, %cRING : index',
        '            %srp = index.assume %srp_v [range(%srp_v, 0, 1039)] : index',
        f'            %skh16 = vector.load %kv_ring[%srp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
        f'            vector.store %skh16, %ldsk[{slot}, %si_b, %lane, %c0] : vector<4xf16>, {kv_view}',
        f'            %svh16 = vector.load %vv_ring[%srp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>',
        f'            vector.store %svh16, %ldsv[{slot}, %si_b, %lane, %c0] : vector<4xf16>, {kv_view}',
        '            %sdb_v = index.sub %pos, %skp : index',
        '            %sdb = index.assume %sdb_v [range(%sdb_v, 0, 1023)] : index',
        f'            %sbv = vector.load %rbv[%sdb, %c0] : view<1024x16xf32> -> vector<16xf32>',
        f'            vector.store %sbv, %ldsr[{slot}, %si_b, %c0] : vector<16xf32>, {rb_view}',
        '            scf.yield',
        '          }',
        '        }',
        '        kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)',
        ('        %m1, %l1, %a1 = scf.for %i = [%c0 to %n_in_pg step %c1]'
         '(%mi = %m : f32, %li = %l : f32, %ai = %acc : vector<4xf32>) -> (f32, f32, vector<4xf32>) {'),
        '          %kp_v = index.add %lo_kp, %i : index',
        '          %kp = index.assume %kp_v [range(%kp_v, 0, 1048575)] : index',
        '          %i_b = index.assume %i [range(%i, 0, 7)] : index',
        f'          %kh16 = vector.load %ldsk[{slot}, %i_b, %lane, %c0] : {kv_view} -> vector<4xf16>',
        '          %k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>',
        f'          %vh16 = vector.load %ldsv[{slot}, %i_b, %lane, %c0] : {kv_view} -> vector<4xf16>',
        '          %v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>',
        '          %p4 = vector.dotf<reassoc|contract> %q4, %k4, %zero_f : vector<4xf32>, vector<4xf32>, f32',
        '          %s_qk = kernel.subgroup.reduce<addf> %p4 : f32',
        '          %dist = index.sub %pos, %kp : index',
        '          %db = index.assume %dist [range(%dist, 0, 1023)] : index',
        f'          %bv = vector.load %ldsr[{slot}, %i_b, %c0] : {rb_view} -> vector<16xf32>',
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
    return body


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
    ap.add_argument("--pages", type=int, default=1, choices=sorted(MARKERS),
                    help="page-slot count (PGS) to build; 1 = the residency-correct rebuild")
    ap.add_argument("--expect-sha256", default=None, help="refuse unless SRC hashes to this")
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    args = ap.parse_args()
    pgs = args.pages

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

    present = [f"{m} (PGS={p})" for p, m in MARKERS.items() if m in region]
    if present:
        return refuse(f"{args.src} already carries a staging marker: {'; '.join(present)}; "
                      f"refusing to patch twice")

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

    body = body_new(pgs)
    new_defs = list(BASE_NEW_DEFS)
    if pgs != 1:
        new_defs += [f'%pg{pgs}_v', f'%pg{pgs}']
    outside = region[:f0] + region[f0 + len(BODY_OLD):]
    clash = [n for n in new_defs if any(tok.rstrip('(),[]') == n for line in outside
                                        for tok in line.split())]
    if clash:
        return refuse(f"new SSA names clash with existing kernel names: {clash}")

    new_region = (region[:f0] + body + region[f0 + len(BODY_OLD):])
    # LDS allocation after %scale4
    s4 = new_region.index(SCAL4)
    new_region = new_region[:s4 + 1] + lds_lines(pgs) + new_region[s4 + 1:]

    kv_view = f'view<{pgs}x8x32x4xf16>'
    rb_view = f'view<{pgs}x8x16xf32>'
    checks = [
        ("workgroup LDS buffers", 0,
         count(new_region, "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer"), 1),
        ("workgroup buffer size", 0,
         count(new_region, f'  %cLDS = index.constant {pgs * 4608} : offset'), 1),
        ("workgroup barriers", 0,
         sum(1 for line in new_region
             if line.strip() == "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)"), 2),
        ("LDS-sourced KV loads", 0,
         sum(1 for line in new_region
             if f"vector.load %ldsk[{_slot(pgs)}" in line or f"vector.load %ldsv[{_slot(pgs)}" in line), 2),
        ("LDS-sourced rel-bias loads", 0,
         sum(1 for line in new_region if f"vector.load %ldsr[{_slot(pgs)}" in line), 1),
        ("LDS stores (wave-0 staging)", 0,
         sum(1 for line in new_region
             if "vector.store" in line and (f"%ldsk[{_slot(pgs)}" in line
                                            or f"%ldsv[{_slot(pgs)}" in line
                                            or f"%ldsr[{_slot(pgs)}" in line)), 3),
        ("K/V staging views", 0,
         sum(1 for line in new_region if line.endswith(f": buffer -> {kv_view}")), 2),
        ("rel-bias staging view", 0,
         sum(1 for line in new_region if line.endswith(f": buffer -> {rb_view}")), 1),
    ]
    for name, want_before, got_after, want_after in checks:
        if got_after != want_after:
            return refuse(f"{name}: {got_after} after patching, expected {want_after}")

    out_lines = lines[:k0] + new_region + lines[k1 + 1:]
    outside_ok = (out_lines[:k0] == lines[:k0]
                  and out_lines[k0 + len(new_region):] == lines[k1 + 1:])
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
    print(f"  PGS (page slots) = {pgs}  ->  workgroup buffer {pgs * 4608} B "
          f"(K {pgs * 2048} + V {pgs * 2048} + rel-bias {pgs * 512})")
    print(f"  L{k0 + 1 + s4 + 1}: insert workgroup LDS staging buffers ({len(lds_lines(pgs))} lines)")
    print(f"  L{k0 + 1 + f0 + 1}..{k0 + 1 + f0 + len(BODY_OLD)}: {len(BODY_OLD)}-line flat key loop -> "
          f"{len(body)} lines (page bounds + outer page loop + wave-0 staging + "
          f"2 barriers/page + LDS-sourced inner loop, fp text verbatim)")
    return 0


def _slot(pgs: int) -> str:
    return "%c0" if pgs == 1 else f"%pg{pgs}"


if __name__ == "__main__":
    sys.exit(main())
