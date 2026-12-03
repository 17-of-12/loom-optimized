#!/usr/bin/env python3
"""Arm C (`apu-spanl1-wide-20261203`): start from arm B and attack **defect 3** —
fewer issued instructions per byte of KV moved — by making the workgroup buffer hold
the *converted* f32 KV instead of the raw fp8 KV.

    arm B (base for this patch, llm.loom sha256 bbd1589a3001d31d…):
        %ldsv = … -> view<2x16x32x4xf8E4M3>          4,096 B of raw fp8
        wave 0:  load vector<4xf8E4M3> (4 B/lane)  -> ds_store_b32
        all 3 waves: load vector<4xf8E4M3> (4 B/lane) -> vector.extf -> math

    arm C (this patch):
        %ldsv = … -> view<2x16x32x4xf32>            16,384 B of converted f32
        wave 0:  load vector<4xf8E4M3>, vector.extf -> ds_store_b128 (16 B/lane)
        all 3 waves: load vector<4xf32> (16 B/lane) -> math   (no extf at all)

Why this shape (the evidence is in ../apu-spanl1-lds-20261203/ and in the two
listings compared by scripts/isa.py):

* arm B's hot 4-position body is 744 instructions per wave, of which the fp8->f32
  expansion of the eight `vector<4xf8E4M3>` values is the single largest term
  (128 named `v_bfi_b32`/`v_perm_b32`/`v_pk_mad_u16` plus the `.long`-encoded
  `v_cvt_pk_*`/`v_pk_*` half of the same f16-detour sequence; the machine code for
  one conversion is dumped in REPORT.md).  The eight loads themselves are 8 of the
  744.  So "fewer instructions per byte" is dominated by the *conversion*, not by
  the load count — and the conversion is executed **three times on the same bytes**,
  once per wave, because `%kc[%kh, %lane, %c0]` has no `%wave` term (defect 2's
  finding: the three waves of a workgroup read byte-identical KV).
* converting in the staging loop and storing f32 makes the conversion 1x instead of
  3x, and the consumer's read becomes `vector<4xf32>` = 16 B/lane = a 512 B
  wavefront request instead of 128 B — candidate (a) of the dispatch, realized on
  the LDS side where the width is actually reachable (the global side cannot widen:
  a (position, plane, kh) row is 128 B = 32 lanes x 4 B, so 4 B/lane is the widest
  useful global load for this workgroup decomposition).
* numerics are untouched: `vector.extf` is a pure function of the fp8 byte, so the
  f32 value a wave would have computed is exactly the value it now loads.  No
  rounding, no reassociation, no new quantization (unlike the `vector.dot4f8` route,
  which would require fptrunc'ing Q to e4m3 — see REPORT.md §Design choice).

Sites patched (all inside `kernel.def export("g_ink_attn_split_span_l1")`, all
three named exactly; the `near` and `boundary` arms keep their direct global fp8
loads + extf exactly as arm B left them):

  1. the kernel-scope `%cLDS` / `%lds` / `%ldsv` block: 4096 -> 16384 bytes and
     `view<2x16x32x4xf8E4M3>` -> `view<2x16x32x4xf32>`;
  2. the wave-0 staging body inside `scf.if %full_pg`: two `vector.extf` added, the
     two `vector.store` operands retyped `vector<4xf32>, view<2x16x32x4xf32>`;
  3. the consumer `scf.for %j = [%c0 to %c16 step %c4]` load block: the eight fp8
     `vector.load`s and the eight `vector.extf`s collapse to eight `vector<4xf32>`
     loads with the same value names (`%k4_0..%k4_3`, `%v4_0..%v4_3`), so the four
     unrolled softmax blocks downstream are byte-for-byte untouched.

Usage:
    patch_spanl1_wide.py SRC.loom DST.loom [--expect-sha256 SHA] [--dry-run]

Fails closed (exit 2, writes nothing) unless: the source sha matches
--expect-sha256 when given; there is exactly one `g_ink_attn_split_span_l1` kernel
definition; the source is not already patched (marker present); every named site
matches with the exact expected count (see CHECKS); and the only lines that differ
in DST are the ones this script rewrote.
"""
import argparse
import hashlib
import sys

KERNEL = 'kernel.def export("g_ink_attn_split_span_l1") @g_ink_attn_split_span_l1(%spans: index) {'

MARKER = ('  // apu-spanl1-wide-20261203: workgroup buffer holds the CONVERTED f32 KV '
          '(16 KiB) so fp8->f32 runs once per workgroup, not once per wave, and the '
          'consumer reads 16 B/lane')

# ---- site 1: kernel-scope workgroup buffer -----------------------------------
LDS_OLD = [
    '  %cLDS = index.constant 4096 : offset',
    '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
    '  %ldsv = buffer.view %lds[%zero] : buffer -> view<2x16x32x4xf8E4M3>',
]
LDS_NEW = [
    '  %cLDS = index.constant 16384 : offset',
    '  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer',
    '  %ldsv = buffer.view %lds[%zero] : buffer -> view<2x16x32x4xf32>',
]

# ---- site 2: wave-0 staging of one (position, plane) -------------------------
STAGE_OLD = [
    '                  %k8_i = vector.load %kc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  vector.store %k8_i, %ldsv[%c0, %i, %lane, %c0] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>',
    '                  %vo_i = index.add %ko_i, %plane_stride : offset',
    '                  %vc_i = buffer.view %arena[%vo_i] : buffer -> view<8x32x4xf8E4M3>',
    '                  %v8_i = vector.load %vc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  vector.store %v8_i, %ldsv[%c1, %i, %lane, %c0] : vector<4xf8E4M3>, view<2x16x32x4xf8E4M3>',
]
STAGE_NEW = [
    '                  %k8_i = vector.load %kc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  %k4_i = vector.extf %k8_i : vector<4xf8E4M3> to vector<4xf32>',
    '                  vector.store %k4_i, %ldsv[%c0, %i, %lane, %c0] : vector<4xf32>, view<2x16x32x4xf32>',
    '                  %vo_i = index.add %ko_i, %plane_stride : offset',
    '                  %vc_i = buffer.view %arena[%vo_i] : buffer -> view<8x32x4xf8E4M3>',
    '                  %v8_i = vector.load %vc_i[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                  %v4_i = vector.extf %v8_i : vector<4xf8E4M3> to vector<4xf32>',
    '                  vector.store %v4_i, %ldsv[%c1, %i, %lane, %c0] : vector<4xf32>, view<2x16x32x4xf32>',
]

# ---- site 3: the 4x-unrolled consumer load block -----------------------------
CONSUMER_OLD = [
    '                %kh8_0 = vector.load %ldsv[%c0, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_1 = vector.load %ldsv[%c0, %j1, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_2 = vector.load %ldsv[%c0, %j2, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %kh8_3 = vector.load %ldsv[%c0, %j3, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_0 = vector.load %ldsv[%c1, %j, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_1 = vector.load %ldsv[%c1, %j1, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_2 = vector.load %ldsv[%c1, %j2, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %vh8_3 = vector.load %ldsv[%c1, %j3, %lane, %c0] : view<2x16x32x4xf8E4M3> -> vector<4xf8E4M3>',
    '                %k4_0 = vector.extf %kh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_1 = vector.extf %kh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_2 = vector.extf %kh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %k4_3 = vector.extf %kh8_3 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_0 = vector.extf %vh8_0 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_1 = vector.extf %vh8_1 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_2 = vector.extf %vh8_2 : vector<4xf8E4M3> to vector<4xf32>',
    '                %v4_3 = vector.extf %vh8_3 : vector<4xf8E4M3> to vector<4xf32>',
]
CONSUMER_NEW = [
    '                %k4_0 = vector.load %ldsv[%c0, %j, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %k4_1 = vector.load %ldsv[%c0, %j1, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %k4_2 = vector.load %ldsv[%c0, %j2, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %k4_3 = vector.load %ldsv[%c0, %j3, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %v4_0 = vector.load %ldsv[%c1, %j, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %v4_1 = vector.load %ldsv[%c1, %j1, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %v4_2 = vector.load %ldsv[%c1, %j2, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
    '                %v4_3 = vector.load %ldsv[%c1, %j3, %lane, %c0] : view<2x16x32x4xf32> -> vector<4xf32>',
]

SITES = [("workgroup-buffer block", LDS_OLD, LDS_NEW),
         ("wave-0 staging body (scf.if %full_pg)", STAGE_OLD, STAGE_NEW),
         ("4x-unrolled consumer load block", CONSUMER_OLD, CONSUMER_NEW)]

# (label, needle counted in the kernel region, expected before, expected after)
CHECKS = [
    ("workgroup LDS buffers", "buffer.alloca<workgroup>", 1, 1),
    ("raw-fp8 LDS view type", "view<2x16x32x4xf8E4M3>", 11, 0),
    ("f32 LDS view type", "view<2x16x32x4xf32>", 0, 11),
    ("LDS size constant 16384", "  %cLDS = index.constant 16384 : offset", 0, 1),
    ("LDS size constant 4096", "  %cLDS = index.constant 4096 : offset", 1, 0),
    ("consumer LDS reads", "vector.load %ldsv[", 8, 8),
    ("staging LDS writes", "vector.store", 4, 4),
    ("fp8->f32 conversions", "vector.extf", 12, 6),
    ("vector<4xf8E4M3> values", "vector<4xf8E4M3>", 28, 12),
    ("vector<4xf32> values", "vector<4xf32>", 78, 82),
    ("workgroup barriers", "kernel.barrier", 2, 2),
    ("QK dots", "vector.dotf", 7, 7),
    ("arena fp8 KV views", "view<8x32x4xf8E4M3>", 12, 12),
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


def count_sub(text, needle):
    return text.count(needle)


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
        return refuse(f"{args.src} already carries the apu-spanl1-wide-20261203 marker "
                      f"(line {k0 + 1 + region.index(MARKER)}); refusing to patch twice")
    if "  %cLDS = index.constant 16384 : offset" in region:
        return refuse("the kernel already allocates 16384 bytes of workgroup buffer")

    # ---- apply the three sites, in order, counting every replacement ---------
    out, done = [], []
    i = 0
    n_rep = {name: 0 for name, _, _ in SITES}
    while i < len(region):
        matched = None
        for name, old, new in SITES:
            if region[i:i + len(old)] == old:
                matched = (name, old, new)
                break
        if matched:
            name, old, new = matched
            n_rep[name] += 1
            if name == "workgroup-buffer block":
                out.append(MARKER)
                out.extend(LDS_NEW)
                done.append(f"L{k0 + i + 1}: marker + {len(old)} -> {len(new)} lines "
                            f"(4096 B f8E4M3 buffer -> 16384 B f32 buffer)")
            else:
                out.extend(new)
                rng = f"L{k0 + i + 1}..{k0 + i + len(old)}"
                if name.startswith("wave-0"):
                    done.append(f"{rng}: {len(old)} -> {len(new)} lines (two vector.extf "
                                f"moved here; both stores retyped to vector<4xf32>)")
                else:
                    done.append(f"{rng}: {len(old)} -> {len(new)} lines (8 fp8 loads + 8 "
                                f"extf collapse to 8 x vector<4xf32> LDS loads)")
            i += len(old)
            continue
        out.append(region[i])
        i += 1

    for name, _, _ in SITES:
        if n_rep[name] != 1:
            return refuse(f"site `{name}` matched {n_rep[name]} times in the "
                          f"g_ink_attn_split_span_l1 kernel, expected exactly 1")

    # ---- post-conditions on the patched text ---------------------------------
    before_txt, after_txt = "\n".join(region), "\n".join(out)
    for label, needle, want_before, want_after in CHECKS:
        gb, ga = count_sub(before_txt, needle), count_sub(after_txt, needle)
        if gb != want_before:
            return refuse(f"{label} ({needle}): found {gb} in the unpatched kernel, "
                          f"expected {want_before}")
        if ga != want_after:
            return refuse(f"{label} ({needle}): {ga} after patching, expected {want_after}")

    out_lines = lines[:k0] + out + lines[k1 + 1:]
    if out_lines[:k0] != lines[:k0] or out_lines[k0 + len(out):] != lines[k1 + 1:]:
        return refuse("lines outside the g_ink_attn_split_span_l1 kernel would change")
    if len(out_lines) != len(lines) + (len(out) - len(region)):
        return refuse(f"line count {len(lines)} -> {len(out_lines)} does not match the "
                      f"{len(out) - len(region)} inserted lines")

    text = "\n".join(out_lines)
    if not args.dry_run:
        with open(args.dst, "w") as fh:
            fh.write(text)

    print(f"# {args.src}  sha256 {src_sha}  ({len(lines)} lines)")
    print(f"# kernel: {KERNEL}")
    print(f"# region  L{k0 + 1}..L{k1 + 1} ({len(region)} lines) -> {len(out)} lines")
    if not args.dry_run:
        print(f"# {args.dst}  sha256 {sha256(args.dst)}  "
              f"({len(out_lines)} lines, {len(text.encode())} B)")
    else:
        print(f"# {args.dst}  (dry run, not written)")
    for d in done:
        print(f"  {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
