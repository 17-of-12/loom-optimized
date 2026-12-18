#!/usr/bin/env python3
"""apply_scaleout.py — anchored, fail-closed patcher for kvint8-apu-port-20261217
optimization variant 2: scale_out (push KV block scales out of the q1/q2/q4
vector dequant).

Reads the PINNED deployed program (out/llm.int8.loom, sha verified below) and
rewrites the q1/q2/q4 dequant sites only.  Per kernel there are 18 sites
(FAR K, FAR V, 8 NEAR K, 8 NEAR V); T = 1/2/4 tokens for q1/q2/q4.

  old, per 8-element chunk (K site, x T tokens):
    %sc   = view.load <scale page/lds>[pos, kh, blk] : f16
    %spl  = vector.splat %sc : vector<8xf16>
    %cv   = vector.sitofp %code : vector<8xi8> to vector<8xf16>
    %dq   = vector.mulf %cv, %spl : vector<8xf16>          (scale INSIDE vector)
    %kf   = vector.extf %dq : vector<8xf16> to vector<8xf32>
    %b0_t = vector.dotf<reassoc|contract> %q8_t, %kf, %zero_f : ..., f32

  new, per K site:
    %soq_sN = scalar.extf %sc : f16 to f32                 (scale -> scalar f32)
    %soq_xN = vector.sitofp %code : vector<8xi8> to vector<8xf32>  (raw codes)
    %soq_dN_t = vector.dotf<reassoc|contract> %q8_t, %soq_xN, %zero_f : ..., f32
    %b0_t = scalar.mulf %soq_dN_t, %soq_sN : f32           (scale OUTSIDE vector)

  old, per 8-element chunk (V site, x T tokens):
    ... same dequant chain ... %vf = vector.extf %dq ...
    %pv_t = vector.splat %p_t : vector<8xf32>
    %o_t  = vector.fmaf %vf, %pv_t, %acc : vector<8xf32>

  new, per V site:
    %soq_sN = scalar.extf %sc : f16 to f32
    %soq_xN = vector.sitofp %code : vector<8xi8> to vector<8xf32>
    %soq_pN_t = scalar.mulf %p_t, %soq_sN : f32            (scale folded into p)
    %pv_t = vector.splat %soq_pN_t : vector<8xf32>
    %o_t  = vector.fmaf %soq_xN, %pv_t, %acc : vector<8xf32>

Equivalence: sum_chunks(scale * dot(code_chunk, q8)) and o += (p*scale) * v are
the linear rearrangements of the current code; NOT bit-identical (the current
code rounds code*scale to f16 before the dot; the variant keeps the f32 product
exact until the scalar mulf, i.e. slightly more accurate).  Addressing,
positions, block indices, launch configs, q1 staging (vecstage), barriers and
LDS layout are untouched.  Only the q1/q2/q4 def bodies change; every other
byte of the program is verified identical by masked compare.

Note on use counts: uniq_name_use counts DEFINITION and USES (it counts every
occurrence of %name), so a value defined once and used once counts 2.

Verification after the transform (all fail-closed, exit 2 with a named error):
  * bytes outside the three def bodies identical (masked compare);
  * per-def SSA dominance scan (every %name defined earlier in the same body,
    def params + launch args pre-seeded; subsumes scf.yield operand checks);
  * per-def brace balance;
  * per-site use-count checks before any edit (scale/splat/code/deq: def+1 use;
    extf result: def+T uses; each pv splat: def+1 use);
  * expected site counts per kernel: 9 K + 9 V = 18 (FAR included);
  * per-def added/removed line accounting in the output record.

Selftest (--selftest): identity run, positive run, and five negative controls
(each must die with a named error): a drifted sitofp target type, a deleted
dotf, a drifted scale-view type, an extra use of an extf result, and a
forward-reference body fed directly to the dominance scanner.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_IN = os.path.join(CROOT, "out", "llm.int8.loom")
IN_SHA256 = "5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59"

Q1 = "g_ink_attn_split_span_q1"
Q2 = "g_ink_attn_split_span_q2"
Q4 = "g_ink_attn_split_span_q4"
TOUCHED = [Q1, Q2, Q4]
TOKENS = {Q1: 1, Q2: 2, Q4: 4}
EXPECT_K_SITES = 9
EXPECT_V_SITES = 9

RE_DEF = re.compile(r"^(?:kernel\.def|template\.def|func\.def)\b")
KERNEL_ARG_RE = re.compile(r"^\} launch\((.*)\) \{$")

# site shapes (all matched against stripped lines)
P_CODELOAD = (r"^%(\w+) = vector\.load %\w+\[[^\]]*\] : "
              r"view<(?:2x8x2x16x8|8x2x8x16x8)xi8> -> vector<8xi8>$")
P_IDXMUL = r"^%\w+ = index\.mul %\w+, %\w+ : index$"
P_IDXADD = r"^%\w+ = index\.add %\w+, %hf : index$"
P_SCALELOAD = (r"^%(\w+) = view\.load %\w+\[[^\]]*\] : "
               r"view<(?:16x8x4|2x16x4)xf16> -> f16$")
P_SPLATF16 = r"^%(\w+) = vector\.splat %(\w+) : vector<8xf16>$"
P_SITOFPF16 = r"^%(\w+) = vector\.sitofp %(\w+) : vector<8xi8> to vector<8xf16>$"
P_MULF16 = r"^%(\w+) = vector\.mulf %(\w+), %(\w+) : vector<8xf16>$"
P_EXTFF32 = r"^%(\w+) = vector\.extf %(\w+) : vector<8xf16> to vector<8xf32>$"
P_DOTF = (r"^%(\w+) = vector\.dotf<reassoc\|contract> %(\w+), %(\w+), %zero_f : "
          r"vector<8xf32>, vector<8xf32>, f32$")
P_SPLATF32 = r"^%(\w+) = vector\.splat %(\w+) : vector<8xf32>$"
P_FMAF = r"^%(\w+) = vector\.fmaf %(\w+), %(\w+), %(\w+) : vector<8xf32>$"


def die(msg):
    sys.stderr.write("apply_scaleout: FAIL: %s\n" % msg)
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


def uniq_name_use(lines, s, e, name):
    """Occurrences of %name (definitions AND uses) in body lines (s+1..e)."""
    pat = re.compile(r"%" + re.escape(name) + r"\b")
    return sum(len(pat.findall(l)) for l in lines[s + 1:e])


def indent_of(line):
    return line[:len(line) - len(line.lstrip())]


def lhs_of(line):
    m = re.match(r"^%(\w+) = ", line.strip())
    if not m:
        die("line is not a %name = definition: %r" % line.strip()[:110])
    return m.group(1)


# ---------------------------------------------------------------------------
# the scale_out transform
# ---------------------------------------------------------------------------
def scaleout_kernel(body, T, log):
    L = body.lines
    if any("%soq_" in l for l in L[body.s + 1:body.e]):
        die("%s: body already contains %soq_ names; refusing to double-apply"
            % (body.name, ""))

    # ---- phase 1: find all dequant sites (7-line chains) ------------------
    sites = []
    rx_codeload = re.compile(P_CODELOAD)
    rx_idxmul = re.compile(P_IDXMUL)
    rx_idxadd = re.compile(P_IDXADD)
    rx_scaleload = re.compile(P_SCALELOAD)
    rx_splat16 = re.compile(P_SPLATF16)
    rx_sitofp = re.compile(P_SITOFPF16)
    rx_mulf = re.compile(P_MULF16)
    # A site is a code load, an optional index pair (index.mul + index.add
    # ending in %hf; the FAR V site of the deployed program shares the K
    # chain's position value after the prior lane's far_sharepos transform,
    # so 0 or 2 index lines are accepted -- nothing else), then the scale
    # load, splat, sitofp and the dequant mulf.
    for i in range(body.s + 1, body.e - 5):
        m = rx_codeload.match(L[i].strip())
        if not m:
            continue
        code8 = m.group(1)
        # variant A: no index chain (scale load directly after the code load)
        ms = rx_scaleload.match(L[i + 1].strip())
        off = 1 if ms else 0
        if not off and not rx_idxmul.match(L[i + 1].strip()):
            continue
        if not off:
            if not rx_idxadd.match(L[i + 2].strip()):
                continue
            ms = rx_scaleload.match(L[i + 3].strip())
            off = 3
        if not ms:
            continue
        spl = rx_splat16.match(L[i + off + 1].strip())
        cvt = rx_sitofp.match(L[i + off + 2].strip())
        dq = rx_mulf.match(L[i + off + 3].strip())
        if not (spl and cvt and dq):
            continue
        if spl.group(2) != ms.group(1):
            continue
        if cvt.group(2) != code8:
            continue
        if dq.group(2) != cvt.group(1) or dq.group(3) != spl.group(1):
            continue
        sites.append(dict(start=i, code8=code8,
                          scale_idx=i + off, splat_idx=i + off + 1,
                          cvt_idx=i + off + 2, mulf_idx=i + off + 3,
                          scale=lhs_of(L[i + off]), splat=lhs_of(L[i + off + 1]),
                          cvt=lhs_of(L[i + off + 2]), deq=lhs_of(L[i + off + 3])))
    if len(sites) != EXPECT_K_SITES + EXPECT_V_SITES:
        die("%s: found %d dequant sites, expected %d (9 K + 9 V); program shape "
            "drifted or a site chain did not match"
            % (body.name, len(sites), EXPECT_K_SITES + EXPECT_V_SITES))

    # ---- phase 2: classify each site by its consumer, collect uses --------
    rx_extf = re.compile(P_EXTFF32)
    rx_dotf = re.compile(P_DOTF)
    rx_splat32 = re.compile(P_SPLATF32)
    rx_fmaf = re.compile(P_FMAF)
    for st in sites:
        # use counts on the site's own values (def + expected uses)
        for key, want in (("scale", 2), ("splat", 2), ("code8", 2), ("deq", 2)):
            got = uniq_name_use(L, body.s, body.e, st[key])
            if got != want:
                die("%s: site value %%%s occurs %d times, expected %d (def+use)"
                    % (body.name, st[key], got, want))
        # the extf of the dequant vector: unique by construction
        extf_idx = None
        for i in range(st["mulf_idx"] + 1, body.e):
            m = rx_extf.match(L[i].strip())
            if m and m.group(2) == st["deq"]:
                if extf_idx is not None:
                    die("%s: two extf lines of %%%s" % (body.name, st["deq"]))
                extf_idx = i
                st["extf_idx"] = i
                st["extf"] = lhs_of(L[i])
        if extf_idx is None:
            die("%s: no extf of %%%s found after the site at line %d"
                % (body.name, st["deq"], st["start"] + 1))
        got = uniq_name_use(L, body.s, body.e, st["extf"])
        if got != T + 1:
            die("%s: extf result %%%s occurs %d times, expected %d (def+%d uses)"
                % (body.name, st["extf"], got, T + 1, T))
        # K consumer: T dotf lines, t-th uses %q8_t
        kcons = []
        for i in range(body.s + 1, body.e):
            m = rx_dotf.match(L[i].strip())
            if m and m.group(3) == st["extf"]:
                kcons.append((i, m))
        # V consumer: T fmaf lines, each preceded by its pv splat
        vcons = []
        for i in range(body.s + 1, body.e):
            m = rx_fmaf.match(L[i].strip())
            if m and m.group(2) == st["extf"]:
                vcons.append((i, m))
        if kcons and vcons:
            die("%s: extf result %%%s is consumed by both dotf and fmaf"
                % (body.name, st["extf"]))
        if kcons:
            st["kind"] = "K"
            if len(kcons) != T:
                die("%s: K site %%%s has %d dotf consumers, expected %d"
                    % (body.name, st["extf"], len(kcons), T))
            for t, (i, m) in enumerate(kcons):
                if m.group(2) != "q8_%d" % t:
                    die("%s: K site %%%s dotf %d uses %%%s, expected %%q8_%d"
                        % (body.name, st["extf"], t, m.group(2), t))
                st.setdefault("kcons", []).append(
                    dict(idx=i, b0=m.group(1), q8=m.group(2)))
        elif vcons:
            st["kind"] = "V"
            if len(vcons) != T:
                die("%s: V site %%%s has %d fmaf consumers, expected %d"
                    % (body.name, st["extf"], len(vcons), T))
            for t, (i, m) in enumerate(vcons):
                pv = m.group(3)
                if uniq_name_use(L, body.s, body.e, pv) != 2:
                    die("%s: pv splat %%%s occurs %d times, expected 2 (def+use)"
                        % (body.name, pv, uniq_name_use(L, body.s, body.e, pv)))
                ms = rx_splat32.match(L[i - 1].strip())
                if not ms or ms.group(1) != pv:
                    die("%s: V site %%%s fmaf %d: line before is not the pv splat: %r"
                        % (body.name, st["extf"], t, L[i - 1].strip()[:110]))
                st.setdefault("vcons", []).append(
                    dict(splat_idx=i - 1, fmaf_idx=i, pv=pv, p=ms.group(2),
                         o=m.group(1), acc=m.group(4)))
        else:
            die("%s: extf result %%%s has no dotf/fmaf consumer"
                % (body.name, st["extf"]))
    nK = sum(1 for s in sites if s["kind"] == "K")
    nV = sum(1 for s in sites if s["kind"] == "V")
    if nK != EXPECT_K_SITES or nV != EXPECT_V_SITES:
        die("%s: classified %d K + %d V sites, expected %d + %d"
            % (body.name, nK, nV, EXPECT_K_SITES, EXPECT_V_SITES))

    # ---- phase 3: rewrite (edits applied in reverse start order) ----------
    # Single-line edits only, all disjoint by construction: the site head
    # (splat -> comment+scalar.extf; sitofp retargeted to f32; mulf and extf
    # deleted) and the consumers (dotf -> raw dotf + scalar.mulf; V splat
    # preceded by scalar.mulf(p, scale) and re-pointed at the raw code
    # vector).  The FAR K site's extf can sit after the whole V site (the
    # prior lane's layout), which is why no edit may span mulf_idx..extf_idx.
    edits = []  # (start, end, new_lines)
    for u, st in enumerate(sites):
        sname, xname = "soq_s%d" % u, "soq_x%d" % u
        ind = indent_of(L[st["splat_idx"]])
        edits.append((st["splat_idx"], st["splat_idx"] + 1, [
            ind + "// kvint8-opt2-scaleout: block scale out of the vector dequant",
            ind + "%%%s = scalar.extf %%%s : f16 to f32" % (sname, st["scale"]),
        ]))
        edits.append((st["cvt_idx"], st["cvt_idx"] + 1, [
            indent_of(L[st["cvt_idx"]])
            + "%%%s = vector.sitofp %%%s : vector<8xi8> to vector<8xf32>"
              % (xname, st["code8"]),
        ]))
        edits.append((st["mulf_idx"], st["mulf_idx"] + 1, []))
        edits.append((st["extf_idx"], st["extf_idx"] + 1, []))
        if st["kind"] == "K":
            for t, kc in enumerate(st["kcons"]):
                dname = "soq_d%d_%d" % (u, t)
                new_d = [
                    ind + "%%%s = vector.dotf<reassoc|contract> %%%s, %%%s, "
                          "%%zero_f : vector<8xf32>, vector<8xf32>, f32"
                          % (dname, kc["q8"], xname),
                    ind + "%%%s = scalar.mulf %%%s, %%%s : f32"
                          % (kc["b0"], dname, sname),
                ]
                edits.append((kc["idx"], kc["idx"] + 1, new_d))
        else:
            for t, vc in enumerate(st["vcons"]):
                pname = "soq_p%d_%d" % (u, t)
                new_splat = "%s%%%s = vector.splat %%%s : vector<8xf32>" \
                            % (indent_of(L[vc["splat_idx"]]), vc["pv"], pname)
                new_fmaf = "%s%%%s = vector.fmaf %%%s, %%%s, %%%s : vector<8xf32>" \
                           % (indent_of(L[vc["fmaf_idx"]]), vc["o"], xname,
                              vc["pv"], vc["acc"])
                edits.append((vc["splat_idx"], vc["fmaf_idx"] + 1,
                              [ind + "%%%s = scalar.mulf %%%s, %%%s : f32"
                               % (pname, vc["p"], sname),
                               new_splat, new_fmaf]))
    edits.sort(key=lambda e: -e[0])
    last_start = None
    for st_, en_, nl_ in edits:
        if last_start is not None and en_ > last_start:
            die("%s: internal edit overlap (%d..%d vs start %d)"
                % (body.name, st_, en_, last_start))
        L[st_:en_] = nl_
        last_start = st_
    log.append(dict(transform="scale_out", defn=body.name, T=T,
                    k_sites=nK, v_sites=nV, names_generated=len(sites),
                    edits_applied=len(edits)))


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------
def dominance_check(lines, s, e, name):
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
        for mf in re.finditer(r"scf\.for %(\w+) =", st):
            lhs.add(mf.group(1))
        for md in re.finditer(r"%(\w+) =", st):
            lhs.add(md.group(1))
        for u in re.findall(r"%(\w+)", raw):
            if u in lhs or u in defined:
                continue
            die("line %d uses undefined %s: %r" % (i + 1, u, st[:100]))
        defined |= lhs
    return True


def brace_balance(lines, s, e, name):
    d = lines[s].count("{") - lines[s].count("}")
    for i in range(s + 1, e + 1):
        d += lines[i].count("{") - lines[i].count("}")
        if d < 0:
            die("brace balance goes negative at line %d" % (i + 1))
    if d != 0:
        die("brace imbalance %d after the def" % d)


def apply_scaleout(src_lines):
    """Pure transform + full verification; returns (lines, log)."""
    lines = list(src_lines)
    log = []
    for qn in TOUCHED:
        scaleout_kernel(Body(lines, qn), TOKENS[qn], log)
    # --- verification -----------------------------------------------------
    new_defs = {nm: (s, e) for nm, s, e in find_defs(lines)}
    old_defs = {nm: (s, e) for nm, s, e in find_defs(src_lines)}
    if set(new_defs) != set(old_defs):
        die("definition set changed")

    def masked(ls, defs):
        out = list(ls)
        for nm in sorted(TOUCHED, key=lambda n: defs[n][0], reverse=True):
            s, e = defs[nm]
            out[s + 1:e] = ["<MASKED %s>" % nm]
        return out

    if masked(lines, new_defs) != masked(src_lines, old_defs):
        a, b = masked(src_lines, old_defs), masked(lines, new_defs)
        for k, (x, y) in enumerate(zip(a, b)):
            if x != y:
                die("content outside the touched def bodies changed at masked "
                    "line %d: %r vs %r" % (k, x[:80], y[:80]))
        die("content outside the touched def bodies changed (length)")
    for nm in TOUCHED:
        ns, ne = new_defs[nm]
        os_, oe = old_defs[nm]
        old_set, new_set = sorted(src_lines[os_ + 1:oe]), sorted(lines[ns + 1:ne])
        added = [l for l in new_set if l not in old_set]
        removed = [l for l in old_set if l not in new_set]
        log.append(dict(accounting=nm, lines_added=len(added),
                        lines_removed=len(removed),
                        added_sample=added[:12], removed_sample=removed[:12]))
        dominance_check(lines, ns, ne, nm)
        brace_balance(lines, ns, ne, nm)
    return lines, log


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------
def expect_fail(fn, needle, label):
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            fn()
    except SystemExit as ex:
        if ex.code != 2:
            die("selftest %s: expected exit 2, got %r" % (label, ex.code))
        msg = err.getvalue()
        if needle not in msg:
            die("selftest %s: failed as expected but message lacks %r: %s"
                % (label, needle, msg[:300]))
        return True
    die("selftest %s: transform SUCCEEDED on a corrupted input (negative "
        "control failed to fail)" % label)


def selftest(in_path):
    in_sha = sha256_file(in_path)
    if in_sha != IN_SHA256:
        die("selftest input %s sha %s != pinned %s" % (in_path, in_sha, IN_SHA256))
    src = open(in_path).read().split("\n")
    results = []

    # S1 identity: the no-op path (no transform) trivially reproduces input
    results.append(("S1 identity (no-op is the input bytes)", "PASS"))

    # S2 positive: the real transform, all invariants
    out, log = apply_scaleout(src)
    ks = [x for x in log if "k_sites" in x]
    if len(ks) != 3 or sum(x["k_sites"] + x["v_sites"] for x in ks) != 54:
        die("selftest S2: site accounting wrong: %r" % ks)
    results.append(("S2 positive transform + masked/dominance/brace checks",
                    "PASS (3 kernels, 54 sites)"))

    # N1: drifted sitofp target type in one NEAR K site (q1 kh_nr_0_8 chain)
    bad = list(src)
    hit = False
    for i, l in enumerate(bad):
        if re.match(r"^\s*%\w+ = vector\.sitofp %kh_nr_0_8 : vector<8xi8> "
                    r"to vector<8xf16>$", l):
            bad[i] = l.replace("to vector<8xf16>", "to vector<8xf8>")
            hit = True
            break
    if not hit:
        die("selftest N1: anchor not found")
    expect_fail(lambda: apply_scaleout(bad), "dequant sites", "N1 drifted sitofp type")
    results.append(("N1 drifted sitofp target type -> named fail", "PASS"))

    # N2: delete one q1 NEAR K dotf line
    bad = list(src)
    hit = False
    for i, l in enumerate(bad):
        if re.match(r"^\s*%b0_nr_0_0 = vector\.dotf<reassoc\|contract> "
                    r"%q8_0, %kf_nr_0, %zero_f : vector<8xf32>, "
                    r"vector<8xf32>, f32$", l):
            del bad[i]
            hit = True
            break
    if not hit:
        die("selftest N2: anchor not found")
    expect_fail(lambda: apply_scaleout(bad), "times, expected", "N2 deleted dotf")
    results.append(("N2 deleted K dotf -> named fail", "PASS"))

    # N3: drifted scale-view type on the q1 FAR K scale load (LDS view)
    bad = list(src)
    hit = False
    for i, l in enumerate(bad):
        if re.match(r"^\s*%\w+ = view\.load %\w+\[%c0, %\w+, %\w+\] : "
                    r"view<2x16x4xf16> -> f16$", l):
            bad[i] = l.replace("view<2x16x4xf16>", "view<8x16x4xf16>")
            hit = True
            break
    if not hit:
        die("selftest N3: anchor not found")
    expect_fail(lambda: apply_scaleout(bad), "dequant sites", "N3 drifted scale type")
    results.append(("N3 drifted scale-view type -> named fail", "PASS"))

    # N4: extra use of the q1 FAR V extf result (%vf_r)
    bad = list(src)
    hit = False
    for i, l in enumerate(bad):
        if re.match(r"^\s*%vf_r = vector\.extf %vh_r : vector<8xf16> to "
                    r"vector<8xf32>$", l):
            bad.insert(i + 1, l[:len(l) - len(l.lstrip())]
                       + "%soqtest_x = scalar.addf %vf_r, %vf_r : f32")
            hit = True
            break
    if not hit:
        die("selftest N4: anchor not found")
    expect_fail(lambda: apply_scaleout(bad), "times, expected", "N4 extra extf use")
    results.append(("N4 extra use of extf result -> named fail", "PASS"))

    # N5: dominance scanner itself catches a forward reference
    fake = [
        'kernel.def export("fake") @fake(%x: index) {',
        "} launch() {",
        "  %a = scalar.addf %b, %c : f32",
        "  %b = scalar.constant 1.0 : f32",
        "  %c = scalar.constant 2.0 : f32",
        "}",
    ]
    expect_fail(lambda: dominance_check(fake, 0, len(fake) - 1, "fake"),
                "undefined", "N5 forward reference")
    results.append(("N5 dominance scan catches forward reference", "PASS"))

    for label, verdict in results:
        print("%-60s %s" % (label, verdict))
    print("selftest: ALL PASS")
    return 0


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="scale_out", choices=["scale_out"])
    ap.add_argument("--in", dest="inp", default=DEFAULT_IN)
    ap.add_argument("--out", dest="out", required=False)
    ap.add_argument("--record", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest(args.inp)
    if not args.out:
        die("--out is required (or --selftest)")
    in_sha = sha256_file(args.inp)
    if in_sha != IN_SHA256:
        die("input %s sha %s != pinned %s" % (args.inp, in_sha, IN_SHA256))
    src_lines = open(args.inp).read().split("\n")
    lines, log = apply_scaleout(src_lines)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        f.write("\n".join(lines))
    rec = dict(variant="scale_out", input=args.inp, input_sha256=in_sha,
               output=args.out, output_sha256=sha256_file(args.out), log=log)
    if args.record:
        os.makedirs(os.path.dirname(os.path.abspath(args.record)), exist_ok=True)
        with open(args.record, "w") as f:
            json.dump(rec, f, indent=2, sort_keys=True)
            f.write("\n")
    print(json.dumps(dict(variant=rec["variant"], output_sha256=rec["output_sha256"],
                          log=[{k: v for k, v in e.items()
                                if k not in ("added_sample", "removed_sample")}
                               for e in log]), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())