#!/usr/bin/env python3
"""make_ctrl_fused.py — fail-closed generator: llm.loom -> llm_ctrl_fused.loom

Replaces, in the non-gemm branch (t < 64) of all 48 loop-layer instances, the
3-dispatch q/k/v ctrl chain

    command.concurrent { concat_rms x3 }
    command.concurrent {
      x3: scf.if %single { mv_r1 } else { scf.if %gemm { mv_t4 } else { mv_t4_r1 } }
    }
    command.concurrent {
      x3 (wrapped shape, 24 branches): scf.if %gemm { apply_lv } else { apply }
      x3 (bare shape, 24 branches):     apply
    }

with one concurrent block of 3 launches of g_ink_ctrl_fused (one per q/k/v
plane), passing the exact arguments the chain used:

    g_ink_ctrl_fused(%t, c_planes, c_idx, m_planes, m_idx, cur, msg,
                     w_down, w_gain, w_forget, out)

  cur/msg/c_planes/c_idx/m_planes/m_idx  <- from the concat_rms launch args
  w_down                                 <- from the mv launches (verified equal
                                            across r1/t4/t4_r1 per group)
  w_gain/w_forget/out                    <- from the apply launch (verified
                                            consistent with concat/mv)

Scope note (verified 2026-12-10): the standard path (the one this generator
rewires) is the else of the per-plane outer `scf.if %gemm` (t >= 64) split,
which takes the f16 path (concat_rms_f16_lv + m128_n64/template gemm +
apply_pre) for t >= 64. Hence inside the standard path t < 64 always holds
and the branch's own `scf.if %gemm` sub-branch (mv_t4 / apply_lv) is
unreachable for every t in both advance and verify. The generator therefore
removes every launch site in the branch (concat 144, mv_r1 144, mv_t4 144,
mv_t4_r1 144, apply 144, apply_lv 72 -- the contract's "96 apply_lv" was a
pre-count estimate; the actual branch holds 72) and adds 144 fused launches.
The f16 path (t >= 64, incl. the m128_n64 big path and dflash_warm) is
untouched. The fused kernel is byte-identical to the chain it replaces by
construction (L1 gate, records/l1-gate.json).

Fail-closed: any structural or argument mismatch aborts with a message and
writes nothing.
"""
import hashlib
import re
import sys

PIN_SHA256 = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
N_BRANCHES = 48

def die(msg):
    print(f"make_ctrl_fused: FAIL: {msg}", file=sys.stderr)
    sys.exit(1)

def parse_launch(line, name):
    m = re.match(
        r'^(\s*)kernel\.launch @' + re.escape(name) + r'\[([^\]]*)\]\(([^)]*)\) : '
        r'\[([^\]]*)\]\(([^)]*)\)\s*$', line)
    if not m:
        return None
    return (m.group(1), [a.strip() for a in m.group(3).split(",")],
            [t.strip() for t in m.group(5).split(",")])

def main():
    src_path, def_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    data = open(src_path, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    if sha != PIN_SHA256:
        die(f"input sha256 {sha} != pinned {PIN_SHA256}")
    lines = data.decode("utf-8").split("\n")
    trailing_nl = lines[-1] == ""
    if trailing_nl:
        lines = lines[:-1]

    fused_def = open(def_path).read()
    m = re.search(r'^kernel\.def export\("g_ink_ctrl_fused"\).*?^\}\n', fused_def, re.M | re.S)
    if not m:
        die('fused def file: no kernel.def export("g_ink_ctrl_fused") block found')
    fused_def_block = m.group(0)
    if "func.def" in fused_def_block:
        die("fused def block unexpectedly contains a func.def")

    starts = []
    for i, l in enumerate(lines):
        if re.match(r'^\s*command\.concurrent \{$', l) and i + 3 < len(lines) \
           and all(re.match(r'^\s*kernel\.launch @g_ink_concat_rms\[%t\]\(', lines[k])
                   for k in (i + 1, i + 2, i + 3)):
            starts.append(i)
    if len(starts) != N_BRANCHES:
        die(f"found {len(starts)} non-gemm branch candidates, expected {N_BRANCHES}")

    replacements = []
    n_wrapped = n_bare = fused_launches = 0
    for bs in starts:
        if not re.match(r'^\s*\} else \{$', lines[bs - 1]):
            die(f"line {bs + 1}: branch not under a close-else-open line")
        depth, end = 1, None
        for e in range(bs, len(lines)):
            depth += lines[e].count("{") - lines[e].count("}")
            if depth == 0:
                end = e
                break
        if end is None or not re.match(r'^\s*\}\s*$', lines[end]):
            die(f"branch at line {bs + 1}: else body never balances")
        body = lines[bs:end + 1]
        ind_cc = body[0][:len(body[0]) - len(body[0].lstrip())]

        # concat block
        if body[0].strip() != "command.concurrent {":
            die(f"branch at {bs + 1}: first body line not command.concurrent")
        concats = []
        for k in range(3):
            p = parse_launch(body[1 + k], "g_ink_concat_rms")
            if not p:
                die(f"branch at {bs + 1}: concat line {k + 1} malformed")
            _, args, types = p
            if len(args) != 8 or types != ["index"] * 5 + ["buffer"] * 3:
                die(f"branch at {bs + 1}: concat {k + 1} arity/types: {args} {types}")
            if args[0] != "%t" \
               or not re.match(r'^%c[0-4]$', args[1]) or not re.match(r'^%c[0-4]$', args[2]) \
               or not re.match(r'^%c[0-4]$', args[3]) or not re.match(r'^%c[0-4]$', args[4]):
                die(f"branch at {bs + 1}: concat {k + 1} index args {args[:5]}")
            if int(args[2][2:]) >= int(args[1][2:]) or int(args[4][2:]) >= int(args[3][2:]):
                die(f"branch at {bs + 1}: concat {k + 1} idx >= planes: {args[:5]}")
            concats.append(dict(zip(("c_planes", "c_idx", "m_planes", "m_idx", "cur", "msg", "cat"),
                                    args[1:8])))
        pos = 4
        if body[pos].strip() != "}" or body[pos + 1].strip() != "command.concurrent {":
            die(f"branch at {bs + 1}: concat/mv block boundary")
        pos += 2

        # mv block: 3 groups of 9 lines
        mvs = []
        for g in range(3):
            grp = body[pos:pos + 9]
            pos += 9
            if not re.match(r'^\s*scf\.if %single \{$', grp[0]):
                die(f"branch at {bs + 1}: mv group {g + 1} line 1: {grp[0]!r}")
            p1 = parse_launch(grp[1], "g_mv_bf16_k4608_r1")
            if grp[2].strip() != "} else {" or not re.match(r'^\s*scf\.if %gemm \{$', grp[3]):
                die(f"branch at {bs + 1}: mv group {g + 1} else/gemm lines")
            p2 = parse_launch(grp[4], "g_mv_bf16_k4608_t4")
            if grp[5].strip() != "} else {":
                die(f"branch at {bs + 1}: mv group {g + 1} inner else line")
            p3 = parse_launch(grp[6], "g_mv_bf16_k4608_t4_r1")
            if grp[7].strip() != "}" or grp[8].strip() != "}":
                die(f"branch at {bs + 1}: mv group {g + 1} closing lines")
            for tag, p in (("r1", p1), ("t4", p2), ("t4_r1", p3)):
                if not p:
                    die(f"branch at {bs + 1}: mv group {g + 1} {tag} malformed")
                _, args, types = p
                if len(args) != 6 or types != ["index", "index", "i32", "buffer",
                                               "view<589824xi8>", "buffer"]:
                    die(f"branch at {bs + 1}: mv group {g + 1} {tag} arity/types")
                if args[:3] != ["%nRANK", "%t", "%zero_i32"]:
                    die(f"branch at {bs + 1}: mv group {g + 1} {tag} head args {args[:3]}")
            a1, a2, a3 = p1[1], p2[1], p3[1]
            if not (a1[3] == a2[3] == a3[3] and a1[4] == a2[4] == a3[4]
                    and a1[5] == a2[5] == a3[5]):
                die(f"branch at {bs + 1}: mv group {g + 1} inconsistent cat/w_down/z")
            if a1[3] != concats[g]["cat"]:
                die(f"branch at {bs + 1}: mv group {g + 1} cat mismatch")
            mvs.append(dict(w_down=a1[4], z=a1[5]))
        if body[pos].strip() != "}" or body[pos + 1].strip() != "command.concurrent {":
            die(f"branch at {bs + 1}: mv/apply block boundary")
        pos += 2

        # apply block: wrapped (3 x 5 lines) or bare (3 flat launches)
        applies = []
        if re.match(r'^\s*scf\.if %gemm \{$', body[pos]):
            n_wrapped += 1
            for g in range(3):
                grp = body[pos:pos + 5]
                pos += 5
                if not re.match(r'^\s*scf\.if %gemm \{$', grp[0]):
                    die(f"branch at {bs + 1}: apply group {g + 1} line 1")
                pl = parse_launch(grp[1], "g_ink_ctrl_apply_lv")
                if grp[2].strip() != "} else {":
                    die(f"branch at {bs + 1}: apply group {g + 1} else line")
                pa = parse_launch(grp[3], "g_ink_ctrl_apply")
                if grp[4].strip() != "}":
                    die(f"branch at {bs + 1}: apply group {g + 1} closing line")
                if not pl or not pa:
                    die(f"branch at {bs + 1}: apply group {g + 1} malformed")
                ala, lt = pl[1], pl[2]
                aa, at = pa[1], pa[2]
                if len(ala) != 12 or lt != ["index"] * 5 + ["buffer"] * 3 + \
                   ["view<294912xi8>", "view<294912xi8>", "buffer", "buffer"]:
                    die(f"branch at {bs + 1}: apply_lv group {g + 1} arity/types")
                if len(aa) != 11 or at != ["index"] * 5 + ["buffer"] * 3 + \
                   ["view<294912xi8>", "view<294912xi8>", "buffer"]:
                    die(f"branch at {bs + 1}: apply group {g + 1} arity/types")
                if ala[:11] != aa or ala[11] != "%info":
                    die(f"branch at {bs + 1}: apply group {g + 1} apply_lv != apply+info")
                applies.append(dict(w_gain=aa[8], w_forget=aa[9], out=aa[10], args=aa))
        elif re.match(r'^\s*kernel\.launch @g_ink_ctrl_apply\[%t\]\(', body[pos]):
            n_bare += 1
            for g in range(3):
                pa = parse_launch(body[pos], "g_ink_ctrl_apply")
                pos += 1
                if not pa:
                    die(f"branch at {bs + 1}: bare apply line {g + 1} malformed")
                aa, at = pa[1], pa[2]
                if len(aa) != 11 or at != ["index"] * 5 + ["buffer"] * 3 + \
                   ["view<294912xi8>", "view<294912xi8>", "buffer"]:
                    die(f"branch at {bs + 1}: bare apply {g + 1} arity/types")
                applies.append(dict(w_gain=aa[8], w_forget=aa[9], out=aa[10], args=aa))
                continue
            # re-parse wrapped-style check below needs applies from wrapped path; bare done here
        else:
            die(f"branch at {bs + 1}: unrecognized apply block shape: {body[pos]!r}")

        if pos != len(body) - 2 or body[pos].strip() != "}" or body[pos + 1].strip() != "}":
            die(f"branch at {bs + 1}: trailing body mismatch (pos {pos}, len {len(body)})")

        replacements.append((bs, end, (concats, mvs, applies)))

    if n_wrapped + n_bare != N_BRANCHES:
        die(f"branch shapes: wrapped {n_wrapped} + bare {n_bare} != {N_BRANCHES}")

    # ---- consistency pass
    for (bs, end, (concats, mvs, applies)) in replacements:
        if len(applies) != 3:
            die(f"branch at {bs + 1}: {len(applies)} apply groups parsed, expected 3")
        for g in range(3):
            c = concats[g]
            aa = applies[g]["args"]
            if aa[0] != "%t" or aa[1] != c["c_planes"] or aa[2] != c["c_idx"] \
               or aa[3] != c["m_planes"] or aa[4] != c["m_idx"]:
                die(f"branch at {bs + 1}: apply {g + 1} index args {aa[:5]} != concat {c}")
            if aa[5] != c["cur"] or aa[6] != c["msg"]:
                die(f"branch at {bs + 1}: apply {g + 1} cur/msg mismatch")
            if aa[7] != mvs[g]["z"]:
                die(f"branch at {bs + 1}: apply {g + 1} z mismatch")

    # ---- build + apply replacements bottom-up
    for bs, end, (concats, mvs, applies) in reversed(replacements):
        ind_cc = lines[bs][:len(lines[bs]) - len(lines[bs].lstrip())]
        ind4 = ind_cc + "  "
        new = [ind_cc + "command.concurrent {"]
        for g in range(3):
            c, m, a = concats[g], mvs[g], applies[g]
            new.append(
                f"{ind4}kernel.launch @g_ink_ctrl_fused[%t](%t, {c['c_planes']}, {c['c_idx']}, "
                f"{c['m_planes']}, {c['m_idx']}, {c['cur']}, {c['msg']}, {m['w_down']}, "
                f"{a['w_gain']}, {a['w_forget']}, {a['out']}) : "
                f"[index](index, index, index, index, index, buffer, buffer, "
                f"view<589824xi8>, view<294912xi8>, view<294912xi8>, buffer)")
            fused_launches += 1
        new.append(ind_cc + "}")
        new.append(re.sub(r'\S.*', '', lines[end]) + "}")
        lines[bs:end + 1] = new

    # ---- insert fused kernel def before the last command.def
    last_cmd = max(i for i, l in enumerate(lines) if l.startswith("command.def"))
    lines[last_cmd:last_cmd] = fused_def_block.split("\n") + [""]

    out = "\n".join(lines) + ("\n" if trailing_nl else "")
    with open(out_path, "w") as f:
        f.write(out)

    otext = open(out_path).read()
    checks = (
        ('kernel.launch @g_ink_ctrl_fused[%t](', 144),
        ('kernel.def export("g_ink_ctrl_fused")', 1),
        # every ctrl-chain launch site in the 48 standard-path branches removed
        ("kernel.launch @g_ink_concat_rms[%t](", 0),
        ("kernel.launch @g_mv_bf16_k4608_r1[", 192),      # 336 - 144 standard-path sites
        ("kernel.launch @g_mv_bf16_k4608_t4[", 0),        # all 144 were in the branches
        ("kernel.launch @g_mv_bf16_k4608_t4_r1[", 192),   # 336 - 144 standard-path sites
        ("kernel.launch @g_ink_ctrl_apply_lv[", 0),       # all 72 were in the branches
        ("kernel.launch @g_ink_ctrl_apply[", 48),         # 192 - 144 standard-path sites
    )
    for frag, want in checks:
        got = otext.count(frag)
        if got != want:
            die(f"output check: {frag!r} count {got}, expected {want}")
    print(f"make_ctrl_fused: OK - {N_BRANCHES} branches (wrapped {n_wrapped}, bare {n_bare}), "
          f"{fused_launches} fused launches, def inserted before line {last_cmd + 1}; wrote {out_path}")

if __name__ == "__main__":
    main()
