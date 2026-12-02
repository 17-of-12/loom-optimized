#!/usr/bin/env python3
"""Fail-closed patcher: V2-SWA (LDS page staging) for g_ink_attn_split_swa.

Same technique as attnvar V2 for g_ink_attn_split (inkling/tools/c2/
attnvar-20261202), extended to the SWA sibling, which the launch census
(tools/c2/apu-profile-20261202/attn-census.json) shows is the only
attention sibling running on the measured decode path besides
g_ink_attn_split itself: 40 launches/decode step at every depth.

Structural differences handled:
  * KV is fp16 in a 1040-slot ring (view<1040x8x32x4xf16>, plane stride
    2129920 B), addressed by rp = kp % 1040 (dynamic origin per token,
    same pattern as stock). 1040 % 8 == 0, so an 8-token page wraps the
    ring at most once and the per-token rem covers it.
  * window <= 1024 keys, s_eff = ceil(n_keys/32) spans, chunk = floor
    ((n_keys + s_eff - 1)/s_eff) <= 32; the fast path is per-span length
    == 32 (full 1024-window cases and the head spans of the 1000-key case).
  * every key is inside the 1024 rel-bias range: the stock loop has NO
    near/far branch (bias is unconditional), so there is one loop body.
  * LDS budget: page 8 (4096 B) keeps occupancy 100% (same as attnvar
    V2); page 16 (8192 B) is the deeper-burst variant that the compile
    table shows LDS-limits to 12/16 subgroups (75%).

Transform (fast path, per active span with en - st == 32):
  scf.for %pg in [0, 32/P)  (m/l/acc carried, stock init neg_inf/0/0):
    phase 1  wave 0 only (scf.if %wave == 0): scf.for %i in [0,P)
      pipeline(P): kp = w_low + st + pg*P + i, rp = kp % 1040;
      load K[16] (4xf16, stock byte pattern) -> LDS[0][i][lane];
      load V[16] -> LDS[1][i][lane]   (P*16 B per plane, drained at
      the barrier; wave 0's staging serves the whole WG because all
      three waves share K head %kh)
    kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
    phase 2  scf.for %j in [0,P): stock per-token op order with K/V
      read from LDS
  else path (partial span, length < 32): stock loop, byte-identical
  (modulo result-binding rename %sibem/%sibl/%sibe to avoid shadowing
  the outer scf.if bindings, plus the required explicit region yield)

Corruption mode (negative control, must FAIL L1):
  --corrupt SWABAD : phase-2 V load reads LDS plane 0 (the K plane) ->
                     po grossly wrong on the fast-path cases.

Self-test (--selftest): sha pin, site counts (kernel-region scoped),
re-patch refusal, corrupted inputs each failing with a named error,
post-patch invariants, SWABAD differs from good only at the V-load
plane.
"""
import hashlib
import sys
import os

SHA_STOCK = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"

KERNEL_START = 'kernel.def export("g_ink_attn_split_swa") @g_ink_attn_split_swa'
KERNEL_END = 'kernel.def export("g_ink_moe_gu_nvfp4_w1_k2304_r4")'

LAUNCH_HDR = ("} launch(%tokens_arg: index, %spans_arg: index, %swa_off_arg: index, "
              "%metadata: buffer, %info: buffer, %origins: buffer, %q_in: buffer, "
              "%r_in: buffer, %rel_bias: buffer, %arena: buffer, "
              "%pm: buffer, %pl: buffer, %po: buffer) {\n")
LOOP_HDR = ("      %mf, %lf, %af = scf.for %k = [%st to %en step %c1]"
            "(%m = %neg_inf : f32, %l = %zero_f : f32, %acc = %zero4 : vector<4xf32>) "
            "-> (f32, f32, vector<4xf32>) {\n")
LOOP_END = "        scf.yield %nm, %nl, %na : f32, f32, vector<4xf32>\n      }\n"
REDUCE = "%s_qk = kernel.subgroup.reduce<addf> %p4 : f32"

BARRIER = "kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)"
MARKER = "%sibfull = index.cmp eq, %siblen, %c32f : index"


class PatchError(Exception):
    pass


def die(name, detail):
    raise PatchError(f"{name}: {detail}")


def lv(p):
    return f"view<2x{p}x32x4xf16>"


def gen_allocas(p):
    pp = 32 // p
    b = p * 2 * 32 * 4 * 2
    return (
        f"  %c{p}f = index.constant {p} : index\n"
        f"  %c{pp}f = index.constant {pp} : index\n"
        "  %c32f = index.constant 32 : index\n"
        "  %c1f = index.constant 1 : index\n"
        "  %sibzero = index.constant 0 : offset\n"
        f"  %cLDS = index.constant {b} : offset\n"
        "  %lds = buffer.alloca<workgroup> align(16) %cLDS : buffer\n"
        f"  %ldsv = buffer.view %lds[%sibzero] : buffer -> {lv(p)}\n"
    )


def kernel_region(src):
    k0 = src.find(KERNEL_START)
    if k0 < 0:
        die("region_missing", "g_ink_attn_split_swa kernel def not found")
    k1 = src.find(KERNEL_END, k0)
    if k1 < 0:
        die("region_missing", "kernel end marker not found")
    return k0, k1


def extract_loop(src):
    k0, k1 = kernel_region(src)
    kernel = src[k0:k1]
    if kernel.count(LOOP_HDR) != 1:
        die("region_duplicate" if kernel.count(LOOP_HDR) > 1 else "region_missing",
            f"loop header count {kernel.count(LOOP_HDR)} != 1")
    if kernel.count(LOOP_END) != 1:
        die("region_duplicate" if kernel.count(LOOP_END) > 1 else "region_missing",
            f"loop end count {kernel.count(LOOP_END)} != 1")
    hi = kernel.index(LOOP_HDR)
    hj = kernel.index(LOOP_END, hi) + len(LOOP_END)
    if kernel.count(REDUCE) != 1:
        die("site_count_mismatch", f"scalar reduce count {kernel.count(REDUCE)} != 1")
    if src.count(LAUNCH_HDR) != 1:
        die("site_count_mismatch", f"launch header count {src.count(LAUNCH_HDR)} != 1")
    return k0 + hi, k0 + hj


def reindent(block, n=2):
    pad = " " * n
    return "".join(pad + line if line.strip() else line for line in block.splitlines(keepends=True))


def gen_fast(p, bad):
    """Replacement for the stock per-span loop block (V2-SWA, page size p)."""
    V = lv(p)
    pp = 32 // p
    cpage = f"%c{p}f"
    cpages = f"%c{pp}f"
    vplane = "%c0" if bad else "%c1f"   # SWABAD: read V from the K plane
    out = []
    out.append("      %siblen = index.sub %en, %st : index\n")
    out.append(f"      {MARKER}\n")
    out.append("      %mf, %lf, %af = scf.if %sibfull -> (f32, f32, vector<4xf32>) {\n")
    out.append(f"        %sibm, %sibl, %siba = scf.for %pg = [%c0 to {cpages} step %c1]"
               "(%m = %neg_inf : f32, %l = %zero_f : f32, %acc = %zero4 : vector<4xf32>) "
               "-> (f32, f32, vector<4xf32>) {\n")
    out.append(f"          %sibpgo = index.mul %pg, {cpage} : index\n")
    out.append("          %sibki = index.add %st, %sibpgo : index\n")
    out.append("          %sibw0 = index.cmp eq, %wave, %c0 : index\n")
    out.append("          scf.if %sibw0 {\n")
    out.append(f"            scf.for %i = [%c0 to {cpage} step %c1] pipeline({cpage}) {{\n")
    out.append("              %kpi_v = index.add %sibki, %i : index\n")
    out.append("              %kp_v = index.add %w_low, %kpi_v : index\n")
    out.append("              %kp = index.assume %kp_v [range(%kp_v, 0, 1048575)] : index\n")
    out.append("              %rp_v = index.rem %kp, %cRING : index\n")
    out.append("              %rp = index.assume %rp_v [range(%rp_v, 0, 1039)] : index\n")
    out.append("              %kh16 = vector.load %kv_ring[%rp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>\n")
    out.append(f"              vector.store %kh16, %ldsv[%c0, %i, %lane, %c0] : vector<4xf16>, {V}\n")
    out.append("              %vh16 = vector.load %vv_ring[%rp, %kh, %lane, %c0] : view<1040x8x32x4xf16> -> vector<4xf16>\n")
    out.append(f"              vector.store %vh16, %ldsv[%c1f, %i, %lane, %c0] : vector<4xf16>, {V}\n")
    out.append("              scf.yield\n")
    out.append("            }\n")
    out.append("          }\n")
    out.append(f"          {BARRIER}\n")
    out.append(f"          %sibm1, %sibl1, %siba1 = scf.for %j = [%c0 to {cpage} step %c1]"
               "(%mi = %m : f32, %li = %l : f32, %ai = %acc : vector<4xf32>) "
               "-> (f32, f32, vector<4xf32>) {\n")
    out.append(f"            %kh16 = vector.load %ldsv[%c0, %j, %lane, %c0] : {V} -> vector<4xf16>\n")
    out.append("            %k4 = vector.extf %kh16 : vector<4xf16> to vector<4xf32>\n")
    out.append("            %p4 = vector.dotf<reassoc|contract> %q4, %k4, %zero_f : vector<4xf32>, vector<4xf32>, f32\n")
    out.append(f"            {REDUCE}\n")
    out.append("            %sibjki_v = index.add %sibki, %j : index\n")
    out.append("            %kp_v = index.add %w_low, %sibjki_v : index\n")
    out.append("            %kp = index.assume %kp_v [range(%kp_v, 0, 1048575)] : index\n")
    out.append("            %dist = index.sub %pos, %kp : index\n")
    out.append("            %db = index.assume %dist [range(%dist, 0, 1023)] : index\n")
    out.append("            %bv = vector.load %rbv[%db, %c0] : view<1024x16xf32> -> vector<16xf32>\n")
    out.append("            %rb = vector.dotf<reassoc|contract> %r16, %bv, %zero_f : vector<16xf32>, vector<16xf32>, f32\n")
    out.append("            %s = scalar.addf %s_qk, %rb : f32\n")
    out.append("            %nm = scalar.maxnumf %mi, %s : f32\n")
    out.append("            %ms = scalar.subf %mi, %nm : f32\n")
    out.append("            %al = scalar.expf<afn> %ms : f32\n")
    out.append("            %ls = scalar.mulf %li, %al : f32\n")
    out.append("            %alv = vector.splat %al : vector<4xf32>\n")
    out.append("            %as = vector.mulf %ai, %alv : vector<4xf32>\n")
    out.append("            %ds = scalar.subf %s, %nm : f32\n")
    out.append("            %pv = scalar.expf<afn> %ds : f32\n")
    out.append("            %nl = scalar.addf %ls, %pv : f32\n")
    out.append(f"            %vh16 = vector.load %ldsv[{vplane}, %j, %lane, %c0] : {V} -> vector<4xf16>\n")
    out.append("            %v4 = vector.extf %vh16 : vector<4xf16> to vector<4xf32>\n")
    out.append("            %pvv = vector.splat %pv : vector<4xf32>\n")
    out.append("            %na = vector.fmaf %pvv, %v4, %as : vector<4xf32>\n")
    out.append("            scf.yield %nm, %nl, %na : f32, f32, vector<4xf32>\n")
    out.append("          }\n")
    out.append("          scf.yield %sibm1, %sibl1, %siba1 : f32, f32, vector<4xf32>\n")
    out.append("        }\n")
    out.append("        scf.yield %sibm, %sibl, %siba : f32, f32, vector<4xf32>\n")
    out.append("      } else {\n")
    out.append("      }\n")
    return "".join(out)


def patch(src, bad=False, page=8):
    if MARKER in src:
        die("already_patched", "swa v2 marker present")
    li, lj = extract_loop(src)
    stock_loop = src[li:lj]
    k0, k1 = kernel_region(src)
    kernel = src[k0:k1]
    pp = 32 // page
    for name in (f"%c{page}f", f"%c{pp}f", "%c32f", "%c1f", "%sibzero", "%cLDS",
                 "%lds", "%ldsv", "%siblen", "%sibm", "%sibl", "%siba",
                 "%sibw0", "%sibpgo", "%sibki", "%sibjki_v", "%sibem", "%sibe"):
        if name in kernel:
            die("name_collision", f"{name} already used in g_ink_attn_split_swa")
    if kernel.count("buffer.alloca") or kernel.count("kernel.barrier"):
        die("name_collision", "kernel already has workgroup allocas or barriers")
    fast = gen_fast(page, bad)
    # the stock loop's result bindings (%mf/%lf/%af) would shadow the outer
    # scf.if bindings; rename to %sibem/%sibl/%sibe (body never references
    # them). loom requires explicit region yields on both branches.
    else_body = reindent(stock_loop).replace(
        "%mf, %lf, %af = scf.for %k = ", "%sibem, %sibl, %sibe = scf.for %k = ", 1)
    if "%sibem" not in else_body:
        die("post_invariant_failed", "else-body rename of stock loop failed")
    fast = fast.replace("      } else {\n      }\n",
                        "      } else {\n" + else_body +
                        "        scf.yield %sibem, %sibl, %sibe : f32, f32, vector<4xf32>\n"
                        "      }\n")
    # post invariants on the generated block
    if fast.count(BARRIER) != 1:
        die("post_invariant_failed", "fast path barrier count != 1")
    if fast.count("vector.store %") != 2:
        die("post_invariant_failed", f"fast path LDS store count {fast.count('vector.store %')} != 2")
    if fast.count(f"{lv(page)} -> vector<4xf16>") != 2:
        die("post_invariant_failed", "fast path LDS load count != 2")
    if fast.count("kernel.subgroup.reduce") != 2:
        die("post_invariant_failed", "fast path reduce count != 2 (phase 2 + stock else)")
    # apply: allocas after the launch header, then the loop block
    hi = src.index(LAUNCH_HDR) + len(LAUNCH_HDR)
    d1 = len(gen_allocas(page))
    out = src[:hi] + gen_allocas(page) + src[hi:]
    out = out[:li + d1] + fast + out[lj + d1:]
    # whole-file deltas
    for probe, dlt in (("buffer.alloca<workgroup> align(16) %cLDS : buffer", 1),
                       (BARRIER, 1),
                       ("vector.store %kh16, %ldsv", 1),
                       ("vector.store %vh16, %ldsv", 1),
                       (MARKER, 1)):
        if out.count(probe) - src.count(probe) != dlt:
            die("post_invariant_failed", f"delta for {probe[:30]!r} != {dlt}")
    return out


def apply(data, bad=False, page=8):
    sha = hashlib.sha256(data).hexdigest()
    if sha != SHA_STOCK:
        die("sha_mismatch", f"{hashlib.sha256(data).hexdigest()[:16]} != {SHA_STOCK[:16]}")
    return patch(data.decode(), bad=bad, page=page)


# ---------------------------------------------------------------- self-test

def run_selftest():
    here = os.path.dirname(os.path.abspath(__file__))
    stock = open(os.path.join(here, "stock.loom"), "rb").read()
    src = stock.decode()
    li, lj = extract_loop(src)
    stock_loop = src[li:lj]

    def expect_fail(label, data, want, use_sha=True):
        try:
            if use_sha:
                apply(data, bad=False, page=8)
            else:
                patch(data.decode(), bad=False, page=8)
        except PatchError as e:
            name = str(e).split(":", 1)[0]
            if name == want:
                print(f"  PASS {label} -> {name}")
                return
            print(f"  FAIL {label} -> wrong error {name} (want {want})")
            sys.exit(1)
        print(f"  FAIL {label} -> patched (want refusal)")
        sys.exit(1)

    for page in (8, 16):
        print(f"selftest: positive (page {page})")
        good = apply(stock, bad=False, page=page)
        V = lv(page)
        for probe in (f"{MARKER}",
                      "%sibw0 = index.cmp eq, %wave, %c0 : index",
                      f"scf.for %i = [%c0 to %c{page}f step %c1] pipeline(%c{page}f)",
                      f"scf.for %j = [%c0 to %c{page}f step %c1]",
                      "buffer.alloca<workgroup> align(16) %cLDS : buffer",
                      f"buffer.view %lds[%sibzero] : buffer -> {V}",
                      f"scf.for %pg = [%c0 to %c{32 // page}f step %c1]",
                      f"%cLDS = index.constant {page * 2 * 32 * 4 * 2} : offset"):
            if probe not in good:
                print(f"  FAIL positive: missing {probe!r}")
                sys.exit(1)
        else_body = reindent(stock_loop).replace(
            "%mf, %lf, %af = scf.for %k = ", "%sibem, %sibl, %sibe = scf.for %k = ", 1)
        if else_body not in good:
            print("  FAIL positive: stock else loop not byte-identical (modulo rename)")
            sys.exit(1)
        if "scf.yield %sibem, %sibl, %sibe : f32, f32, vector<4xf32>\n" not in good:
            print("  FAIL positive: else region missing explicit yield")
            sys.exit(1)
        if good.count("%ldsv[%c1f, %j, %lane, %c0]") != 1:
            print("  FAIL positive: V LDS load plane != 1")
            sys.exit(1)
        print("  PASS positive (invariants, else loop byte-identical)")

    print("selftest: negative")
    b = bytearray(stock)
    b[100000] ^= 1
    expect_fail("corrupt sha", bytes(b), "sha_mismatch")
    expect_fail("region missing", (src[:li] + src[lj:]).encode(), "region_missing",
                use_sha=False)
    expect_fail("region duplicate", (src[:li] + stock_loop + src[li:]).encode(),
                "region_duplicate", use_sha=False)
    extra = stock_loop[:-len(LOOP_END)] + "        " + REDUCE + "\n" + LOOP_END
    expect_fail("reduce extra", (src[:li] + extra + src[lj:]).encode(),
                "site_count_mismatch", use_sha=False)
    mangled = stock_loop.replace(REDUCE, "", 1)
    expect_fail("reduce removed", (src[:li] + mangled + src[lj:]).encode(),
                "site_count_mismatch", use_sha=False)
    expect_fail("already patched", apply(stock, page=8).encode(), "already_patched",
                use_sha=False)

    print("selftest: corruption mode (SWABAD)")
    for page in (8, 16):
        good = apply(stock, bad=False, page=page)
        badv = apply(stock, bad=True, page=page)
        if badv.count(f"%ldsv[%c0, %j, %lane, %c0]") != 2:
            print(f"  FAIL SWABAD p{page}: V-from-K-plane sites != 2")
            sys.exit(1)
        norm = badv.replace("%vh16 = vector.load %ldsv[%c0, %j, %lane, %c0]",
                            "%vh16 = vector.load %ldsv[%c1f, %j, %lane, %c0]")
        if norm != good:
            print(f"  FAIL SWABAD p{page}: differs from good beyond the V-load plane")
            sys.exit(1)
        print(f"  PASS SWABAD p{page} (exactly one V load hits the K plane)")
    print("selftest: OK")


def main():
    if "--selftest" in sys.argv:
        run_selftest()
        return
    argv = sys.argv[1:]
    corrupt = None
    page = 8
    rest = []
    for a in argv:
        if a.startswith("--corrupt"):
            corrupt = a.split("=", 1)[1] if "=" in a else "SWABAD"
        elif a.startswith("--page="):
            page = int(a.split("=", 1)[1])
            if page not in (8, 16):
                print("page must be 8 or 16", file=sys.stderr)
                sys.exit(2)
        else:
            rest.append(a)
    if len(rest) != 2:
        print(__doc__)
        sys.exit(2)
    src_path, dst_path = rest
    out = apply(open(src_path, "rb").read(), bad=(corrupt == "SWABAD"), page=page)
    with open(dst_path, "w") as f:
        f.write(out)
    print(f"wrote {dst_path} ({len(out)} bytes, page {page}, "
          f"{'SWABAD' if corrupt else 'good'})")


if __name__ == "__main__":
    try:
        main()
    except PatchError as e:
        print(f"PATCH REFUSED: {e}", file=sys.stderr)
        sys.exit(1)
