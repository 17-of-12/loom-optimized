#!/usr/bin/env python3
"""apply_variant.py — anchored, fail-closed optimization-variant patcher for the
kvint8-apu-port-20261217 candidate lane (task kvint8-apu-port-20261217 opt).

Reads the PINNED current int8 program (out/llm.int8.loom, sha verified below) and
applies one named optimization variant to the q1/q2/q4 definition bodies only.
The pinned generator (gen_kvint8_apu.py, copy here as gen_kvint8_apu_reference.py)
and out/llm.int8.loom are never modified; this script only reads them.

Every transform is anchored on exact line patterns with expected match counts;
any drift dies (exit 2).  After each transform the script verifies:
  * bytes outside the touched def bodies are identical to the input,
  * a dominance scan: every %name referenced is defined earlier in the same body
    (def parameters + launch args pre-seeded), which subsumes "every scf.yield
    operand is still defined",
  * brace balance per touched body,
  * per-def added/removed line accounting is recorded in the output JSON.

Variants (measurement table in REPORT.md):
  q1_vecstage          plan §4.2 one-shot 32-lane vector<4xf16> scale staging in
                       q1 (replaces the scalar scale load/store chains inside the
                       %si loop; codes loop kept; barriers unchanged; LDS layout
                       unchanged: codes 0..4096, scales 4096..4352, %cLDS 4352)
  q1_near_interleave   q1 NEAR: interleave each K site's dequant with its
                       extf+dot (the f16 intermediate dies immediately) and move
                       each V site's load+dequant next to its extf+fmaf
                       consumption.  Pure reordering of pure ops inside one
                       basic block; no arithmetic change.
  q1_far_sharepos      q1 FAR consumer: share 2*rb_i+hf between the K and V
                       scale loads (delete the duplicate mul/add, re-point the
                       single V use).  Value-identical.
  q1_fallback          MASTER-PLAN §4.5 fallback: stage codes only (LDS 4096),
                       consumer loads scales straight from the arena sidecar.
  q24_near_interleave  the NEAR reordering for q2 (T=2) and q4 (T=4)
  q24_far_sharepos     the FAR pos-sharing for q2 and q4
  q1_all               q1_vecstage + q1_near_interleave + q1_far_sharepos
  q24_all              q24_near_interleave + q24_far_sharepos
  all                  everything above
  current              no-op (identity; re-verifies the pinned baseline)
"""
import argparse
import kvint8_scaleout
import kvint8_opt5
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_IN = os.path.join(CROOT, "out", "llm.int8.loom")
IN_SHA256 = "adf6f0d0c40d737715011d25c8fa4cd7153b4e2778a5988dc87d9b77deb89748"
GEN_REF = os.path.join(HERE, "gen_kvint8_apu_reference.py")
GEN_SHA256 = "e2ff8293168d42674ba337a2f649c66edf7a5b2535e868da0ddd43205542d647"

Q1 = "g_ink_attn_split_span_q1"
Q2 = "g_ink_attn_split_span_q2"
Q4 = "g_ink_attn_split_span_q4"

RE_DEF = re.compile(r"^(?:kernel\.def|template\.def|func\.def)\b")


def die(msg):
    sys.stderr.write("apply_variant: FAIL: %s\n" % msg)
    sys.exit(2)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_defs(lines):
    out, i, n = [], 0, len(lines)
    while i < n:
        s = lines[i].strip()
        if not RE_DEF.match(s):
            i += 1
            continue
        m = re.findall(r"@([A-Za-z_][\w]*)\(", s)
        if len(m) != 1:
            die("definition line does not declare exactly one @name: %r" % s[:120])
        depth, j = 0, i
        while j < n:
            depth += lines[j].count("{") - lines[j].count("}")
            if depth == 0 and j > i:
                break
            j += 1
        if j >= n:
            die("unterminated definition %s" % m[0])
        out.append((m[0], i, j))
        i = j + 1
    return out


def def_span(lines, name):
    for nm, s, e in find_defs(lines):
        if nm == name:
            return s, e
    die("definition not found: %s" % name)


class Body(object):
    """Line window [s+1, e) of one def with global-index helpers."""

    def __init__(self, lines, name):
        self.name = name
        self.s, self.e = def_span(lines, name)
        self.lines = lines

    def find(self, pat, want):
        rx = re.compile(pat)
        hits = [i for i in range(self.s + 1, self.e) if rx.match(self.lines[i].strip())]
        if len(hits) != want:
            die("%s: pattern %r matched %d lines, expected %d"
                % (self.name, pat[:110], len(hits), want))
        return hits

    def find0(self, pat):
        rx = re.compile(pat)
        hits = [i for i in range(self.s + 1, self.e) if rx.match(self.lines[i].strip())]
        if not hits:
            die("%s: pattern %r matched no lines" % (self.name, pat[:110]))
        return hits

    def replace(self, start, end, new_lines):
        self.lines[start:end] = new_lines

    def delete(self, idxs):
        for i in sorted(idxs, reverse=True):
            del self.lines[i]

    def insert_after(self, idx, new_lines):
        self.lines[idx + 1:idx + 1] = new_lines


def uniq_name_use(lines, s, e, name):
    pat = re.compile(r"%" + re.escape(name) + r"\b")
    return sum(len(pat.findall(l)) for l in lines[s + 1:e])


def lhs_name(line):
    m = re.match(r"^%(\w+) = ", line.strip())
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# NEAR interleave (q1/q2/q4)
# ---------------------------------------------------------------------------
def near_interleave(body, T, log):
    """Reorder the NEAR page body.

    Current:  [Ksite0..7][Vsite0..7][Kcons0..7][middle][Vcons0..7][yield]
    New:      [Ksite0,Kcons0 ... Ksite7,Kcons7][middle]
              [Vsite0,Vcons0 ... Vsite7,Vcons7][yield]

    Ksite N = 7 lines ending in `%kh_nr_N = vector.mulf ... : vector<8xf16>`
    (code load, pos mul, pos add, arena scale view.load, splat, sitofp, mulf).
    Kcons  N = 1 extf (%kf_nr_N) + T dotf (%b0_nr_t_N).
    Vsite N = 7 lines ending in `%vh_nr_N = vector.mulf ...`.
    Vcons  N = 1 extf (%vf_nr_N) + T*(pv splat + fmaf).
    `middle` (shuffle trees, causal mask, rel_bias, softmax) stays in place.
    All moved lines are pure ops on values defined before the NEAR loop or in
    `middle`; the dominance scan verifies no forward reference was created.
    """
    L = body.lines

    def site_blocks(plane):
        pre = "k" if plane == "k" else "v"          # kh_/vh_ code vector prefix
        pg = "kpg_nr" if plane == "k" else "vpg_nr"
        blocks = []
        for n in range(8):
            pat = (f"^%[kv]h_nr_{n}_8 = vector\\.load %{pg}\\[%cr{n},"
                   f" %hf, %kh, %c, %c0\\] : view<8x2x8x16x8xi8> -> vector<8xi8>$")
            st = body.find(pat, want=1)[0]
            exp = [
                pat,
                f"^%\\w+ = index\\.mul %cr{n}, %\\w+ : index$",
                r"^%\w+ = index\.add %\w+, %hf : index$",
                r"^%\w+ = view\.load %\w+\[%\w+, %kh, %\w+\] : view<16x8x4xf16> -> f16$",
                r"^%\w+ = vector\.splat %\w+ : vector<8xf16>$",
                f"^%\\w+ = vector\\.sitofp %{pre}h_nr_{n}_8 : vector<8xi8> "
                f"to vector<8xf16>$",
                f"^%[kv]h_nr_{n} = vector\\.mulf %\\w+, %\\w+ : vector<8xf16>$",
            ]
            for off, epat in enumerate(exp):
                if not re.match(epat, L[st + off].strip()):
                    die("%s: %s site %d line +%d mismatch, expected %r got %r"
                        % (body.name, plane, n, off, epat[:90],
                           L[st + off].strip()[:110]))
            blocks.append((st, st + 7))
        return blocks

    ksites = site_blocks("k")
    vsites = site_blocks("v")

    def cons_blocks(kind):
        blocks = []
        for n in range(8):
            if kind == "k":
                pat = f"^%kf_nr_{n} = vector\\.extf %kh_nr_{n} :"
            else:
                pat = f"^%vf_nr_{n} = vector\\.extf %vh_nr_{n} :"
            st = body.find(pat, want=1)[0]
            ln = 1
            if kind == "k":
                for t in range(T):
                    dpat = (f"^%b0_nr_{t}_{n} = vector\\.dotf<reassoc\\|contract> "
                            f"%q8_{t}, %kf_nr_{n}, %zero_f : vector<8xf32>, "
                            f"vector<8xf32>, f32$")
                    if not re.match(dpat, L[st + ln].strip()):
                        die("%s: K cons %d token %d mismatch: %r"
                            % (body.name, n, t, L[st + ln].strip()[:110]))
                    ln += 1
            else:
                for t in range(T):
                    spat = (f"^%pv_nr_{t}_{n} = vector\\.splat %p_nr_{t}_{n} : "
                            f"vector<8xf32>$")
                    fpat = (f"^%o_nr_{t}_{n} = vector\\.fmaf %vf_nr_{n}, "
                            f"%pv_nr_{t}_{n}, %\\w+ : vector<8xf32>$")
                    if not re.match(spat, L[st + ln].strip()):
                        die("%s: V cons %d token %d splat mismatch: %r"
                            % (body.name, n, t, L[st + ln].strip()[:110]))
                    if not re.match(fpat, L[st + ln + 1].strip()):
                        die("%s: V cons %d token %d fmaf mismatch: %r"
                            % (body.name, n, t, L[st + ln + 1].strip()[:110]))
                    ln += 2
            blocks.append((st, st + ln))
        return blocks

    kcons = cons_blocks("k")
    vcons = cons_blocks("v")

    # contiguity: ksites, vsites, kcons strictly back-to-back; then `middle`;
    # then vcons strictly back-to-back.
    seq = ksites + vsites + kcons
    for a, b in zip(seq, seq[1:]):
        if b[0] != a[1]:
            die("%s: NEAR blocks not contiguous between (%d,%d) and (%d,%d)"
                % (body.name, a[0], a[1], b[0], b[1]))
    for a, b in zip(vcons, vcons[1:]):
        if b[0] != a[1]:
            die("%s: V cons blocks not contiguous between (%d,%d) and (%d,%d)"
                % (body.name, a[0], a[1], b[0], b[1]))
    yield_line = L[vcons[-1][1]]
    if not yield_line.strip().startswith("scf.yield"):
        die("%s: expected scf.yield directly after the V consumption block"
            % body.name)

    ksite_lines = [L[a:b] for a, b in ksites]
    vsite_lines = [L[a:b] for a, b in vsites]
    kcons_lines = [L[a:b] for a, b in kcons]
    vcons_lines = [L[a:b] for a, b in vcons]
    middle = L[kcons[-1][1]:vcons[0][0]]
    if not middle:
        die("%s: empty middle region" % body.name)

    new = []
    for n in range(8):
        new.extend(ksite_lines[n])
        new.extend(kcons_lines[n])
    new.extend(middle)
    for n in range(8):
        new.extend(vsite_lines[n])
        new.extend(vcons_lines[n])
    new.append(yield_line)

    body.replace(ksites[0][0], vcons[-1][1] + 1, new)
    log.append(dict(transform="near_interleave", defn=body.name, T=T,
                    middle_lines=len(middle), region_lines=len(new)))


# ---------------------------------------------------------------------------
# FAR pos-share (q1/q2/q4)
# ---------------------------------------------------------------------------
def far_sharepos(body, log):
    """Delete the duplicate 2*rb_i+hf chain behind the V scale load in the FAR
    consumer and re-point its single use at the K chain's result."""
    L = body.lines
    hits = body.find0(r"^%\w+ = index\.mul %rb_i, %\w+ : index$")
    pairs = []
    for st in hits:
        if not re.match(r"^%\w+ = index\.add %\w+, %hf : index$", L[st + 1].strip()):
            continue
        for st2 in range(st + 2, min(st + 13, body.e)):
            if (re.match(r"^%\w+ = index\.mul %rb_i, %\w+ : index$", L[st2].strip())
                    and re.match(r"^%\w+ = index\.add %\w+, %hf : index$",
                                 L[st2 + 1].strip())):
                pairs.append((st, st + 1, st2, st2 + 1))
                break
    if len(pairs) != 1:
        die("%s: expected exactly 1 duplicate 2*rb_i+hf chain pair, got %d"
            % (body.name, len(pairs)))
    mul1, add1, mul2, add2 = pairs[0]
    n1 = lhs_name(L[add1])
    n2 = lhs_name(L[add2])
    if uniq_name_use(L, body.s, body.e, n2) != 2:
        die("%s: V-chain result %s is used more than once; not safe"
            % (body.name, n2))
    re_pointed = 0
    for i in range(add2 + 1, body.e):
        if re.search(r"%" + n2 + r"(?=[\s,\]])", L[i]):
            L[i] = re.sub(r"%" + n2 + r"(?=[\s,\]])", "%" + n1, L[i])
            re_pointed += 1
    if re_pointed != 1:
        die("%s: expected exactly 1 re-pointed use of %s, got %d"
            % (body.name, n2, re_pointed))
    body.delete([mul2, add2])
    log.append(dict(transform="far_sharepos", defn=body.name,
                    kept=n1, deleted_chain=[n2]))


# ---------------------------------------------------------------------------
# q1 scalar-scale-chain helpers (vecstage / fallback share them)
# ---------------------------------------------------------------------------
def _staging_chains(body):
    """Locate the %si staging loop and its 8 scalar scale chain lines.

    Returns (loop_close, sorted del indices, kpage, vpage, ldss).  The K/V page
    views are identified from the chains themselves: the scale value stored with
    LDS plane %c0 comes from the K page view, %c1 from the V page view.
    """
    L = body.lines
    lds_hits = body.find(r"^%\w+ = buffer\.view %lds\[%\w+\] : buffer -> "
                         r"view<2x16x4xf16>$", want=1)
    ldss = lhs_name(L[lds_hits[0]])
    for_start = body.find(r"^scf\.for %si = \[%c0 to %c8 step %c1\] \{$", want=1)[0]
    depth, close = 0, None
    for i in range(for_start, body.e):
        depth += L[i].count("{") - L[i].count("}")
        if depth == 0:
            close = i
            break
    if close is None or L[close].strip() != "}":
        die("staging loop not cleanly closed")

    def hits_in_loop(pat):
        return [i for i in range(for_start, close) if re.match(pat, L[i].strip())]

    mul_hits = hits_in_loop(r"^%\w+ = index\.mul %si, %\w+ : index$")
    add_hits = hits_in_loop(r"^%\w+ = index\.add %\w+, %hf : index$")
    load_hits = hits_in_loop(r"^%\w+ = view\.load %\w+\[%\w+, %kh, %\w+\] : "
                             r"view<16x8x4xf16> -> f16$")
    for name, hits in (("mul", mul_hits), ("add", add_hits), ("load", load_hits)):
        if len(hits) != 2:
            die("staging %s chain lines: %d found, expected 2" % (name, len(hits)))
    # plane-tagged LDS stores identify K vs V
    store_hits = hits_in_loop(
        r"^view\.store %\w+, %" + ldss + r"\[%(c\d), %\w+, %\w+\] : f16, "
        r"view<2x16x4xf16>$")
    if len(store_hits) != 2:
        die("staging LDS scale stores: %d found, expected 2" % len(store_hits))
    planes = {}
    for i in store_hits:
        val = re.match(r"^view\.store %(\w+), ", L[i].strip()).group(1)
        plane = re.search(r"\[(%\w+), ", L[i].strip()).group(1)
        planes.setdefault(plane, val)
    if sorted(planes) != ["%c0", "%c1"]:
        die("staging stores are not one per plane: %r" % planes)
    kval, vval = planes["%c0"], planes["%c1"]
    kpage = vpage = None
    for i in load_hits:
        vname = lhs_name(L[i])
        if vname == kval:
            kpage = re.search(r"view\.load %(\w+)\[", L[i].strip()).group(1)
        elif vname == vval:
            vpage = re.search(r"view\.load %(\w+)\[", L[i].strip()).group(1)
    if not kpage or not vpage or kpage == vpage:
        die("could not resolve distinct K/V scale page views from the chains")
    # the mul/add chains feed the loads; collect all chain lines
    chain_set = set(mul_hits + add_hits + load_hits + store_hits)
    for nm in (mul_hits + add_hits + load_hits):
        v = lhs_name(L[nm])
        if not v:
            continue
        pat = re.compile(r"%" + re.escape(v) + r"\b")
        for i in range(body.s + 1, body.e):
            if i in chain_set:
                continue
            if pat.search(L[i]):
                die("staging chain value %s escapes the loop (line %d)"
                    % (v, i + 1))
    del_idx = sorted(chain_set)
    return close, del_idx, kpage, vpage, ldss


def _si_loop_close(body):
    L = body.lines
    for_start = body.find(r"^scf\.for %si = \[%c0 to %c8 step %c1\] \{$", want=1)[0]
    depth = 0
    for i in range(for_start, body.e):
        depth += L[i].count("{") - L[i].count("}")
        if depth == 0:
            return i
    die("si loop unterminated")


# ---------------------------------------------------------------------------
# q1 vectorized scale staging (plan §4.2)
# ---------------------------------------------------------------------------
def q1_vecstage(body, log):
    """One-shot 32-lane vector<4xf16> scale staging replaces the scalar chains.

    Old: inside scf.if %w0f, the %si loop (8 iters) also staged scales with
    scalar arena view.load + LDS view.store per (si, hf, c) -- 16 loads + 16
    stores per lane per page, every (plane,pos,block) value written 4x.
    New: codes-only %si loop; then, inside scf.if %w0f and before the existing
    barrier, lanes 0..15 stage plane 0 from the K scale page and lanes 16..31
    stage plane 1 from the V scale page, one vector<4xf16> load+store per lane
    (32 x 8 B = 256 B exactly).  Same arena addresses, same LDS layout
    (view<2x16x4xf16> at 4096), %cLDS 4352 and both barriers unchanged.
    """
    L = body.lines
    close, del_idx, kpage, vpage, ldss = _staging_chains(body)
    body.delete(del_idx)
    close2 = _si_loop_close(body)
    ins = "            "
    block = [
        ins + "// kvint8-opt-20261217: plan section 4.2 one-shot scale staging:",
        ins + "// 32 wave-0 lanes x vector<4xf16> = 256 B; lane l -> plane l/16,",
        ins + "// position l%16; replaces the per-si scalar scale chains (same",
        ins + "// arena addresses, same LDS layout, barriers unchanged).",
        ins + "%vst_l16 = index.cmp ult, %lane, %c16 : index",
        ins + "scf.if %vst_l16 {",
        ins + "  %vst_u0 = index.assume %lane [range(%lane, 0, 15)] : index",
        ins + f"  %vst_ka = vector.load %{kpage}[%vst_u0, %kh, %c0] : "
              f"view<16x8x4xf16> -> vector<4xf16>",
        ins + f"  view.store %vst_ka, %{ldss}[%c0, %vst_u0, %c0] : vector<4xf16>, "
              f"view<2x16x4xf16>",
        ins + "}",
        ins + "%vst_g16 = index.cmp uge, %lane, %c16 : index",
        ins + "scf.if %vst_g16 {",
        ins + "  %vst_s1 = index.sub %lane, %c16 : index",
        ins + "  %vst_u1 = index.assume %vst_s1 [range(%vst_s1, 0, 15)] : index",
        ins + f"  %vst_va = vector.load %{vpage}[%vst_u1, %kh, %c0] : "
              f"view<16x8x4xf16> -> vector<4xf16>",
        ins + f"  view.store %vst_va, %{ldss}[%c1, %vst_u1, %c0] : vector<4xf16>, "
              f"view<2x16x4xf16>",
        ins + "}",
    ]
    body.insert_after(close2, block)
    log.append(dict(transform="q1_vecstage", defn=body.name,
                    deleted_scalar_lines=len(del_idx), inserted_lines=len(block),
                    k_page=kpage, v_page=vpage, lds_scale_view=ldss))


# ---------------------------------------------------------------------------
# q1 fallback (plan §4.5): codes-only staging, scales from global
# ---------------------------------------------------------------------------
def q1_pdepth1(body, log):
    """opt4 isolated change: q1 FAR loop pipeline depth 3 -> 1 (anchored, exactly one site)."""
    lines = body.lines
    hits = [i for i in range(body.s, body.e + 1)
            if lines[i].strip() == "%sp_pdepth = index.constant 3 : index"]
    if len(hits) != 1:
        die("q1_pdepth1: expected exactly one %sp_pdepth constant 3, found %d" % len(hits))
    indent = lines[hits[0]][:len(lines[hits[0]]) - len(lines[hits[0]].lstrip())]
    lines[hits[0]] = indent + "%sp_pdepth = index.constant 1 : index"
    log.append(dict(transform="q1_pdepth1", defn=body.name, site=hits[0], lines_changed=1))


def q1_fallback(body, log):
    L = body.lines
    # resolve the LDS scale view and its offset constant FIRST (before %cLDS is
    # rewritten 4352->4096, which would collide with the constant search)
    lds_hits = body.find(r"^%(\w+) = buffer\.view %lds\[%((\w+))\] : buffer -> "
                         r"view<2x16x4xf16>$", want=1)
    ldss = re.match(r"^%(\w+) = ", L[lds_hits[0]].strip()).group(1)
    coff = re.match(r"^%\w+ = buffer\.view %lds\[%((\w+))\] :", 
                    L[lds_hits[0]].strip()).group(1)
    c4096_hits = body.find(r"^%" + coff + r" = index\.constant 4096 : offset$",
                           want=1)
    if uniq_name_use(L, body.s, body.e, coff) != 2:
        die("scale-view offset constant escapes the scale view")
    clds = body.find(r"^%cLDS = index\.constant 4352 : offset$", want=1)[0]
    L[clds] = L[clds].replace("4352", "4096")
    _, del_idx, kpage, vpage, ldss2 = _staging_chains(body)
    if ldss2 != ldss:
        die("scale view resolved differently in the two paths: %s vs %s" % (ldss, ldss2))
    body.delete(del_idx)
    # drop the LDS scale view and its offset constant
    body.delete([lds_hits[0], c4096_hits[0]])
    # consumer: re-point the two LDS scale loads at the arena page views
    cons = [i for i in range(body.s + 1, body.e)
            if re.match(r"^%\w+ = view\.load %" + ldss +
                        r"\[%c\d, %\w+, %\w+\] : view<2x16x4xf16> -> f16$",
                        L[i].strip())]
    if len(cons) != 2:
        die("expected 2 consumer scale loads from the LDS scale view, got %d"
            % len(cons))

    def plane_of(i):
        return re.search(r"\[(%\w+), ", L[i].strip()).group(1)

    kline, vline = (cons[0], cons[1]) if plane_of(cons[0]) == "%c0" \
        else (cons[1], cons[0])
    if plane_of(kline) == plane_of(vline):
        die("consumer loads are not one-K one-V")
    for i, page in ((kline, kpage), (vline, vpage)):
        m = re.match(r"^%\w+ = view\.load %" + ldss +
                     r"\[%c\d, (%\w+), (%\w+)\] : view<2x16x4xf16> -> f16$",
                     L[i].strip())
        if not m:
            die("consumer load shape drift: %r" % L[i].strip()[:120])
        posv, blk = m.group(1), m.group(2)
        ind = L[i][:len(L[i]) - len(L[i].lstrip())]
        L[i] = (f"{ind}%{lhs_name(L[i])} = view.load %{page}[{posv}, %kh, {blk}] : "
                f"view<16x8x4xf16> -> f16")
    log.append(dict(transform="q1_fallback", defn=body.name,
                    deleted_lines=len(del_idx) + 2, lds_bytes=4096,
                    k_page=kpage, v_page=vpage))


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------
KERNEL_ARG_RE = re.compile(r"^\} launch\((.*)\) \{$")


def dominance_check(lines, s, e, name):
    """Every %name used after the launch line must be defined earlier in the
    same body or be a def parameter.  Comments are ignored."""
    header = lines[s]
    params = set(re.findall(r"%(\w+)", header.split(") {")[0]))
    defined = set(params)
    arg_line = None
    for i in range(s + 1, e):
        if KERNEL_ARG_RE.match(lines[i].strip()):
            arg_line = i
            break
    if arg_line is None:
        die("no launch line found for the dominance scan")
    for m in re.findall(r"%(\w+)", lines[arg_line]):
        defined.add(m)
    def_re = re.compile(r"^\s*((?:%\w+)(?:\s*,\s*%\w+)*)\s*=")
    for i in range(arg_line + 1, e):
        raw = lines[i]
        st = raw.strip()
        if not st or st.startswith("//"):
            continue
        lhs = set()
        mdef = def_re.match(raw)
        if mdef:
            lhs = set(re.findall(r"%(\w+)", mdef.group(1)))
        # scf.for induction variables, anywhere on the line (LHS or RHS)
        for mf in re.finditer(r"scf\.for %(\w+) =", st):
            lhs.add(mf.group(1))
        # scf.for named init bindings and any other `%name =` definition on the
        # line (in this IR a `%name =` token is always a definition, never a use)
        for md in re.finditer(r"%(\w+) =", st):
            lhs.add(md.group(1))
        for u in re.findall(r"%(\w+)", raw):
            if u in lhs or u in defined:
                continue
            die("line %d uses undefined %s: %r" % (i + 1, u, st[:100]))
        defined |= lhs
    return True


def brace_balance(lines, s, e, name):
    # same convention as find_defs: count every line (comments included) so the
    # cumulative depth seeded by the header line reaches 0 exactly at e.
    d = lines[s].count("{") - lines[s].count("}")
    for i in range(s + 1, e + 1):
        d += lines[i].count("{") - lines[i].count("}")
        if d < 0:
            die("brace balance goes negative at line %d" % (i + 1))
    if d != 0:
        die("brace imbalance %d after the def" % d)


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------
VARIANTS = {
    "current": [],
    "q1_vecstage": ["q1_vecstage"],
    "q1_near_interleave": ["q1_near_interleave"],
    "q1_far_sharepos": ["q1_far_sharepos"],
    "q1_fallback": ["q1_fallback"],
    "q24_near_interleave": ["q24_near_interleave"],
    "q24_far_sharepos": ["q24_far_sharepos"],
    "q1_all": ["q1_vecstage", "q1_near_interleave", "q1_far_sharepos"],
    "q24_all": ["q24_near_interleave", "q24_far_sharepos"],
    "all_scaleout": ["q1_vecstage", "q1_near_interleave", "q1_far_sharepos",
                     "q24_near_interleave", "q24_far_sharepos", "scale_out"],
    "all_scaleout_p1": ["q1_vecstage", "q1_near_interleave", "q1_far_sharepos",
                        "q24_near_interleave", "q24_far_sharepos", "scale_out", "q1_pdepth1"],
    "all_scaleout_nc": ["q1_vecstage", "q1_near_interleave", "q1_far_sharepos",
                        "q24_near_interleave", "q24_far_sharepos", "scale_out", "q1_near_lds_nc"],
    "all": ["q1_vecstage", "q1_near_interleave", "q1_far_sharepos",
            "q24_near_interleave", "q24_far_sharepos"],
}

TOUCHED = {
    "q1_vecstage": [Q1], "q1_near_interleave": [Q1], "q1_far_sharepos": [Q1],
    "q1_fallback": [Q1], "q24_near_interleave": [Q2, Q4],
    "q24_far_sharepos": [Q2, Q4],
    "q1_all": [Q1], "q24_all": [Q2, Q4],
    "all": [Q1, Q2, Q4], "all_scaleout": [Q1, Q2, Q4], "all_scaleout_p1": [Q1, Q2, Q4], "all_scaleout_nc": [Q1, Q2, Q4], "current": [],
}


def apply_variant(name, in_path, out_path):
    if name not in VARIANTS:
        die("unknown variant %r (known: %s)" % (name, ", ".join(sorted(VARIANTS))))
    in_sha = sha256_file(in_path)
    if in_sha != IN_SHA256:
        die("input %s sha %s != pinned %s" % (in_path, in_sha, IN_SHA256))
    if not os.path.exists(GEN_REF) or sha256_file(GEN_REF) != GEN_SHA256:
        die("reference generator copy missing or drifted: %s" % GEN_REF)
    with open(in_path) as f:
        src_lines = f.read().split("\n")
    lines = list(src_lines)
    log = []

    plan = VARIANTS[name]
    for step in plan:
        if step == "q1_vecstage":
            q1_vecstage(Body(lines, Q1), log)
        elif step == "q1_fallback":
            q1_fallback(Body(lines, Q1), log)
        elif step == "q1_near_interleave":
            near_interleave(Body(lines, Q1), 1, log)
        elif step == "q1_far_sharepos":
            far_sharepos(Body(lines, Q1), log)
        elif step == "q24_near_interleave":
            near_interleave(Body(lines, Q2), 2, log)
            near_interleave(Body(lines, Q4), 4, log)
        elif step == "q24_far_sharepos":
            far_sharepos(Body(lines, Q2), log)
            far_sharepos(Body(lines, Q4), log)
        elif step == "scale_out":
            lines, slog = kvint8_scaleout.apply_scaleout(lines)
            log.extend(slog)
        elif step == "q1_pdepth1":
            q1_pdepth1(Body(lines, Q1), log)
        elif step == "q1_near_lds_nc":
            lines, rep = kvint8_opt5.apply_steps(lines, ["nc"])
            log.append(dict(transform="q1_near_lds_nc", report=rep))

    # --- verification -----------------------------------------------------
    new_defs = {nm: (s, e) for nm, s, e in find_defs(lines)}
    old_defs = {nm: (s, e) for nm, s, e in find_defs(src_lines)}
    touched = TOUCHED[name]
    if set(new_defs) != set(old_defs):
        die("definition set changed")

    def masked(ls, defs):
        out = list(ls)
        # mask in reverse order of span start so earlier replacements do not
        # shift the indices of later defs
        for nm in sorted(touched, key=lambda n: defs[n][0], reverse=True):
            s, e = defs[nm]
            out[s + 1:e] = ["<MASKED %s>" % nm]
        return out

    if masked(lines, new_defs) != masked(src_lines, old_defs):
        # locate the first differing region for a named error
        a, b = masked(src_lines, old_defs), masked(lines, new_defs)
        for k, (x, y) in enumerate(zip(a, b)):
            if x != y:
                die("content outside the touched def bodies changed at masked "
                    "line %d: %r vs %r" % (k, x[:80], y[:80]))
        die("content outside the touched def bodies changed (length)")
    for nm in touched:
        ns, ne = new_defs[nm]
        os_, oe = old_defs[nm]
        old_set, new_set = sorted(src_lines[os_ + 1:oe]), sorted(lines[ns + 1:ne])
        added = [l for l in new_set if l not in old_set]
        removed = [l for l in old_set if l not in new_set]
        log.append(dict(accounting=nm, lines_added=len(added),
                        lines_removed=len(removed),
                        added_sample=added[:30], removed_sample=removed[:30]))
        dominance_check(lines, ns, ne, nm)
        brace_balance(lines, ns, ne, nm)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        f.write("\n".join(lines))
    return dict(variant=name, input=in_path, input_sha256=in_sha,
                output=out_path, output_sha256=sha256_file(out_path),
                generator_reference=GEN_REF, generator_sha256=GEN_SHA256,
                transforms=plan, log=log)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True, choices=sorted(VARIANTS))
    ap.add_argument("--in", dest="inp", default=DEFAULT_IN)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--record", default=None)
    args = ap.parse_args()
    rec = apply_variant(args.variant, args.inp, args.out)
    if args.record:
        os.makedirs(os.path.dirname(args.record), exist_ok=True)
        with open(args.record, "w") as f:
            json.dump(rec, f, indent=2, sort_keys=True)
            f.write("\n")
    print(json.dumps(dict(variant=rec["variant"],
                          output_sha256=rec["output_sha256"],
                          transforms=rec["transforms"]), indent=2))


if __name__ == "__main__":
    main()

def optimize_text(text, variant="all"):
    """In-memory entry for gen_kvint8_apu.py: apply a variant to full text and verify.

    Returns (new_text, log).  Fail-closed: any anchor drift, undefined SSA use,
    brace imbalance, or change outside the touched q1/q2/q4 def bodies raises.
    """
    src_lines = text.split("\n")
    lines = list(src_lines)
    log = []
    for step in VARIANTS[variant]:
        if step == "q1_vecstage":
            q1_vecstage(Body(lines, Q1), log)
        elif step == "q1_fallback":
            q1_fallback(Body(lines, Q1), log)
        elif step == "q1_near_interleave":
            near_interleave(Body(lines, Q1), 1, log)
        elif step == "q1_far_sharepos":
            far_sharepos(Body(lines, Q1), log)
        elif step == "q24_near_interleave":
            near_interleave(Body(lines, Q2), 2, log)
            near_interleave(Body(lines, Q4), 4, log)
        elif step == "q24_far_sharepos":
            far_sharepos(Body(lines, Q2), log)
            far_sharepos(Body(lines, Q4), log)
        elif step == "scale_out":
            lines, slog = kvint8_scaleout.apply_scaleout(lines)
            log.extend(slog)
        elif step == "q1_pdepth1":
            q1_pdepth1(Body(lines, Q1), log)
        elif step == "q1_near_lds_nc":
            lines, rep = kvint8_opt5.apply_steps(lines, ["nc"])
            log.append(dict(transform="q1_near_lds_nc", report=rep))
    new_defs = {nm: (s, e) for nm, s, e in find_defs(lines)}
    old_defs = {nm: (s, e) for nm, s, e in find_defs(src_lines)}
    touched = TOUCHED[variant]
    if set(new_defs) != set(old_defs):
        die("optimize_text: definition set changed")
    def masked(ls, defs):
        out = list(ls)
        for nm in sorted(touched, key=lambda n: defs[n][0], reverse=True):
            s, e = defs[nm]
            out[s + 1:e] = ["<MASKED %s>" % nm]
        return out
    if masked(lines, new_defs) != masked(src_lines, old_defs):
        die("optimize_text: content outside the touched def bodies changed")
    for nm in touched:
        ns, ne = new_defs[nm]
        dominance_check(lines, ns, ne, nm)
        brace_balance(lines, ns, ne, nm)
    return "\n".join(lines), log
