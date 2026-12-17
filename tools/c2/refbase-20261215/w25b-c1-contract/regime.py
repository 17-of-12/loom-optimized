#!/usr/bin/env python3
"""W25-B: which kernels run at a given %t, and which index.assume facts they violate.

The live @llm_advance body derives every path condition from %t (the epoch token count)
with plain index.cmp ops:

    %t      = config.get @llm.tokens            (line 51451)
    %single = index.cmp eq,  %t, %c1            -> t == 1
    %gemm   = index.cmp uge, %t, %c64           -> t >= 64
    %big    = index.cmp uge, %t, %c128          -> t >= 128
    %huge   = index.cmp uge, %t, %c256          -> t >= 256
    %le4_p1 / %le8_p1 ...                       -> t <= 4 / t <= 8   (the t<64 family)

This script rebuilds that condition table from the body text, then evaluates it for a
requested t so a launch can be checked against the facts the callee asserts about the
value it receives (audit.py collects the facts). It answers, per arm: does a violated
assume actually get executed, or is the violated kernel guarded off by a branch?

Usage: regime.py <llm.json> <t> [t2 ...]
"""
import json
import re
import sys

RE_CONST = re.compile(r"^%(?P<n>[\w.]+)\s*=\s*index\.constant\s+(?P<v>\d+)\s*:\s*index")
RE_CMP = re.compile(r"^%(?P<n>[\w.]+)\s*=\s*index\.cmp\s+(?P<op>\w+)\s*,\s*%(?P<a>[\w.]+)"
                    r"(?:\s*,\s*%(?P<b>[\w.]+))?\s*:\s*index")
OPS = {"eq": lambda x, y: x == y, "ne": lambda x, y: x != y,
       "uge": lambda x, y: x >= y, "ugt": lambda x, y: x > y,
       "ule": lambda x, y: x <= y, "ult": lambda x, y: x < y}


def conditions(body_lines):
    """name -> ('const', value) or ('cmp', op, a, b) for every index.constant/index.cmp."""
    out = {}
    for line in body_lines:
        s = line.strip()
        m = RE_CONST.match(s)
        if m:
            out.setdefault(m.group("n"), ("const", int(m.group("v"))))
            continue
        m = RE_CMP.match(s)
        if m and m.group("op") in OPS:
            out.setdefault(m.group("n"), ("cmp", m.group("op"), m.group("a"), m.group("b")))
    return out


def value(name, consts, t, spans, depth=0):
    """Symbolic value of an SSA name: constants and index.cmp on %t/%spans resolve."""
    if depth > 6:
        return None
    d = consts.get(name)
    if d is None:
        return t if name == "t" else (spans if name == "spans" else None)
    if d[0] == "const":
        return d[1]
    _, op, a, b = d
    va, vb = value(a, consts, t, spans, depth + 1), value(b, consts, t, spans, depth + 1)
    if va is None or vb is None:
        return None
    return int(OPS[op](va, vb))


def regime(json_path, t, spans=None):
    d = json.load(open(json_path))
    calls = d[f"{d['command']}_calls"]
    body = open(d["program"]).read().split("\n")[d["command_line"] - 1:d["command_line"] - 1 + d["body_lines"]]
    consts = conditions(body)
    rows = []
    for c in calls:
        # a call runs iff every enclosing condition is true
        active, why = True, []
        for br in c["branches"]:
            head, _, cond = br.partition(" ")
            cond = cond.strip()
            negate = False
            if head.startswith("else_of["):
                # 'else_of[scf.if %gemm]' -> the false arm of %gemm
                inner = head[len("else_of["):].rstrip("]")
                _, _, cond = inner.partition(" ")
                cond, negate = cond.strip(), True
            elif head != "scf.if" or cond.startswith("@"):
                why.append(f"unresolved:{cond or head}")
                continue
            v = value(cond.lstrip("%"), consts, t, spans)
            if v is None:
                why.append(f"unresolved:{cond}")
            elif not (bool(v) ^ negate):
                active = False
                why.append(f"false:{'!' if negate else ''}{cond}")
        if not active:
            continue
        args = [a.strip().lstrip("%") for a in c["args"].split(",")] if c["args"] else []
        k = d["kernels"].get(c["callee"])
        if not k or k.get("kind") != "kernel":
            continue
        lp = k.get("launch_params") or []
        # the kernel param bound to the epoch token count, plus its facts
        tk = next((i for i, a in enumerate(args) if a == "t"), None)
        facts = {}
        param = None
        if tk is not None and tk < len(lp):
            param = lp[tk]
            facts = (k.get("facts") or {}).get(param, {})
        verdict = None
        if facts:
            verdict = all([
                ("multiple_of" not in facts) or t % facts["multiple_of"] == 0,
                ("range" not in facts) or facts["range"][0] <= t <= facts["range"][1]])
        rows.append({"line": c["line"], "callee": c["callee"], "param": param,
                     "facts": facts, "ok": verdict,
                     "branches": "/".join(c["branches"])[:120]})
    return rows


def main(argv):
    path = argv[1]
    for arg in argv[2:]:
        t = int(arg)
        rows = regime(path, t)
        bad = [r for r in rows if r["ok"] is False]
        facted = [r for r in rows if r["facts"]]
        print(f"\n=== %t = {t}: {len(rows)} kernel launches, "
              f"{len(facted)} with index.assume facts on the param fed by %t, "
              f"{len(bad)} VIOLATE them")
        for r in bad:
            print(f"   VIOLATION {r['line']:>6} @{r['callee']}  %${r['param']}="
                  f"{json.dumps(r['facts'])}  [{r['branches']}]")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
