#!/usr/bin/env python3
"""W25-B C1 audit — the multiple_of(t,16) contract, checked against the live program.

Two jobs, both derived from files rather than from prose:

  1. stage table (ABI v1): every legal (tokens, spans) pair the host may submit for a
     given prefill_capacity, using the formulas in
     inkling/reference/hrx-system/loom/src/loom/serve/service/text/abi_v1.loom
     (@level / @row_begin / @capacity / @catalog / @packet). This answers "what is t"
     for an epoch: t is the *stage's* llm.tokens, i.e. min(2^ceil(log2(sum)),limit),
     never the raw sum of the span lengths.

  2. contract table: every kernel.def in a program file, its launch parameters and the
     index.assume facts attached to each of them (range / multiple_of / lt), plus every
     call inside a chosen command body (@llm_advance) with the arguments passed and the
     enclosing scf.if conditions — so a launch can be checked against the facts the
     kernel asserts about the value it is given.
     `command=all` audits every command in the file (program-wide coverage; the 2026-12-17
     investigation b01648d4 showed a single-command JSON silently under-counts launches,
     e.g. @g_row_scale_f16_tiles has 48 sites in @llm_advance AND 48 in @llm_verify).

Usage:
  audit.py <program.loom> <out.json> [command=llm_advance|all]
  audit.py --stages <prefill_capacity>
"""
import json
import math
import re
import sys

# ---------------------------------------------------------------- ABI v1 formulas
RE = {
    "level": re.compile(r"func\.def @level\(%count: i32\)"),
    "row_begin": re.compile(r"func\.def @row_begin\(%level: i32\)"),
    "capacity": re.compile(r"func\.def @capacity\(%level: i32, %limit: i32\)"),
}


def level(count: int) -> int:
    """@level: 32 - ctlz(count-1) — i.e. bit_width(count-1)."""
    return 0 if count <= 1 else count.bit_length() - 1 if (count & (count - 1)) == 0 \
        else count.bit_length()


def row_begin(level_value: int) -> int:
    """@row_begin(level) = level * (level+1) / 2."""
    return level_value * (level_value + 1) // 2


def capacity(level_value: int, limit: int) -> int:
    """@capacity(level, limit) = min(2**level, limit)."""
    return min(1 << level_value, limit)


def stage_table(limit: int):
    """@catalog(limit): rows k = 0..level(limit), columns j = 0..k.

    Returns [{ordinal, tokens, spans}] in the order @catalog lays them out.
    """
    rows = []
    top = level(limit)
    for k in range(top + 1):
        tokens = capacity(k, limit)
        for j in range(k + 1):
            spans = capacity(j, tokens)
            rows.append({"ordinal": row_begin(k) + j, "tokens": tokens, "spans": spans,
                         "row_level": k, "col_level": j})
    return rows


def packet(limit: int, tokens: int, spans: int):
    """@packet(limit, tokens, spans) -> (ordinal, records)."""
    k, j = level(tokens), level(spans)
    return row_begin(k) + j, capacity(k, limit)


# ------------------------------------------------------------------ program parse
RE_KERNEL = re.compile(
    r"^kernel\.def\s+(?:target\((?P<target>[^)]*)\)\s+)?(?:export\(\"(?P<exp>[^\"]*)\"\)\s+)?"
    r"@(?P<name>[\w.]+)\s*\((?P<hdr>[^)]*)\)")
RE_CMD = re.compile(
    r"^command\.def\s+(?:public\s+)?target\((?P<target>[^)]*)\)\s+@(?P<name>[\w.]+)\s*\((?P<spec>[^)]*)\)")
RE_FUNC = re.compile(r"^func\.def\s+(?:public\s+|inline\s+)?@(?P<name>[\w.]+)\s*\((?P<sig>[^)]*)\)")
RE_LAUNCHSIGN = re.compile(r"^\}\s*launch\((?P<sig>[^)]*)\)\s*\{")
RE_CONFIG = re.compile(
    r"^config\.(?P<kind>decl|def)\s+@(?P<name>[\w.]+)\s*(?::\s*%?(?P<params>[\w.]+)\s*:\s*\w+\s+where\s+\[(?P<facts>[^\]]*)\])?")
RE_ANYASSUME = re.compile(r"index\.assume\s+%(\w+)\s+\[([^\]]*)\]")
RE_CALL = re.compile(r"^(?:kernel\.launch\s+)?(?:%\w+\s*=\s*)?@?(?P<callee>[\w.]+)\s*\[(?P<grid>[^\]]*)\]\s*\((?P<args>[^)]*)\)")
RE_TEMPLATE = re.compile(r"^template\.apply\s*<\s*@?(?P<callee>[\w.]+)\s*>\s*\((?P<args>[^)]*)\)")
RE_CALL_PLAIN = re.compile(r"^(?:%[\w., ]*=\s*)?(?P<callee>@[\w.]+)\s*\((?P<args>[^)]*)\)(?:\s*:.*)?$")
RE_OPEN = re.compile(r"\b(scf\.if|scf\.for|scf\.while|scf\.select|kernel\.launch\.config|template\.apply)\b")
RE_FACT = re.compile(r"\b(multiple_of|range|lt)\(\s*%(\w+)\s*((?:,\s*[^)]*)?)\)")


def parse_facts(text):
    out = {}
    for m in RE_FACT.finditer(text):
        kind, var, rest = m.group(1), m.group(2), m.group(3).strip().lstrip(",").strip()
        entry = out.setdefault(var, {})
        if kind == "multiple_of":
            entry["multiple_of"] = int(rest)
        elif kind == "range":
            lo, hi = rest.split(",")
            entry["range"] = [int(lo), int(hi)]
        else:
            entry["lt"] = rest
    return out


def params(sig):
    return [p.split(":")[0].strip().lstrip("%") for p in sig.split(",") if p.strip()]


# ----------------------------------------------------- symbolic index-value evaluation
RE_CONST = re.compile(r"^%(?P<n>[\w.]+)\s*=\s*index\.constant\s+(?P<v>-?\d+)\s*:\s*index")
RE_CMP = re.compile(r"^%(?P<n>[\w.]+)\s*=\s*index\.cmp\s+(?P<op>\w+)\s*,\s*(?P<a>[%\w.]+)"
                    r"(?:\s*,\s*(?P<b>[%\w.]+))?\s*:\s*index")
RE_BIN = re.compile(r"^%(?P<n>[\w.]+)\s*=\s*index\.(?P<op>min|max|add|sub|mul|div|rem|shl|shr)"
                    r"\s+(?P<a>[%\w.]+)\s*,\s*(?P<b>[%\w.]+)\s*(?::\s*\w+)?$")
OPS = {"eq": lambda x, y: x == y, "ne": lambda x, y: x != y,
       "uge": lambda x, y: x >= y, "ugt": lambda x, y: x > y,
       "ule": lambda x, y: x <= y, "ult": lambda x, y: x < y}
ARITH = {"min": min, "max": max, "add": lambda a, b: a + b, "sub": lambda a, b: a - b,
         "mul": lambda a, b: a * b, "div": lambda a, b: a // b if b else None,
         "rem": lambda a, b: a % b if b else None,
         "shl": lambda a, b: a << b, "shr": lambda a, b: a >> b}


def conditions(body_lines):
    """SSA name -> ('const', v) | ('cmp', op, a, b) | ('bin', op, a, b) for the body.

    The bin entry keeps the OPcode ('bin', 'mul', a, b), never the operand text:
    the 2026-12-17 W26-B fix (investigation e564c2b3, w26b-rowscale-overrun/
    work/values_fix.py) - the old code stored m.group('rest') (the operand text)
    where value() read the operator, so every index value derived from
    index.add/sub/mul/div (and index.rem, absent from the old regex) resolved to
    None and its facts were silently skipped by check_contract.check_shapes."""
    out = {}
    for line in body_lines:
        s = line.strip()
        m = RE_CONST.match(s)
        if m:
            out.setdefault(m.group("n"), ("const", int(m.group("v"))))
            continue
        m = RE_CMP.match(s)
        if m and m.group("op") in OPS:
            out.setdefault(m.group("n"),
                           ("cmp", m.group("op"), m.group("a").lstrip("%"), m.group("b").lstrip("%")))
            continue
        m = RE_BIN.match(s)
        if m and m.group("op") in ARITH:
            out.setdefault(m.group("n"),
                           ("bin", m.group("op"), m.group("a").lstrip("%"), m.group("b").lstrip("%")))
    return out


def value(name, consts, t, spans, depth=0):
    """Symbolic value of an SSA name, given the epoch shape (t = tokens, spans).

    Follows index.constant / index.cmp / index arithmetic chains to a concrete
    int, or None when any link is not statically resolvable. (W26-B fix,
    investigation e564c2b3: dispatches on the stored opcode via ARITH/OPS.)"""
    if name in ("t", "tokens_arg") and "t" not in consts:
        return t
    if name in ("spans", "epoch_spans", "spans_arg") and name not in consts:
        return spans
    if depth > 16:
        return None
    d = consts.get(name)
    if d is None:
        return None
    if d[0] == "const":
        return d[1]
    a = value(d[2], consts, t, spans, depth + 1)
    b = value(d[3], consts, t, spans, depth + 1)
    if a is None or b is None:
        return None
    if d[0] == "cmp":
        return int(OPS[d[1]](a, b))
    return ARITH[d[1]](a, b)


def parse_program(path):
    """→ (kernels, commands, configs, lines). facts are keyed by launch-parameter name."""
    lines = open(path, "r", errors="replace").read().split("\n")
    kernels, commands, configs = {}, {}, {}
    scope = None
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        m = RE_CONFIG.match(s)
        if m and not s.startswith("kernel.def"):
            configs.setdefault(m.group("name"), {
                "line": i, "kind": m.group("kind"), "params": m.group("params"),
                "facts": parse_facts(m.group("facts") or "")})
            continue
        m = RE_KERNEL.match(s)
        if m:
            scope = m.group("name")
            k = kernels.setdefault(scope, {"line": i, "kind": "kernel"})
            k["header_params"] = params(m.group("hdr"))
            continue
        m = RE_CMD.match(s)
        if m:
            scope = m.group("name")
            c = commands.setdefault(scope, {"line": i, "kind": "command"})
            c["spec"] = params(m.group("spec"))
            continue
        m = RE_FUNC.match(s)
        if m:
            scope = m.group("name")
            if scope in kernels:
                kernels[scope]["kind"] = "func"
            continue
        m = RE_LAUNCHSIGN.match(s)
        if m and scope in kernels:
            kernels[scope]["launch_params"] = params(m.group("sig"))
            continue
        # index.assume facts: attach the parsed facts to the *source* name they constrain
        facts_by_target = None
        if scope in kernels:
            facts_by_target = kernels[scope]
        elif scope in commands:
            facts_by_target = commands[scope]
        if facts_by_target is not None:
            for am in RE_ANYASSUME.finditer(s):
                var, f = am.group(1), parse_facts(am.group(2)).get(am.group(1), {})
                merged = dict(facts_by_target.setdefault("facts", {}).get(var, {}))
                merged.update(f)
                facts_by_target["facts"][var] = merged
                facts_by_target.setdefault("fact_lines", []).append((i, s[:160]))
            if "index.assume" in s:
                continue
    return kernels, commands, configs, lines


def command_body(commands, kernels, lines, name):
    """The text of a command's body: from its def line to the next def of any kind."""
    start = commands[name]["line"]
    nxt = min([c["line"] for c in commands.values() if c["line"] > start]
              + [k["line"] for k in kernels.values() if k["line"] > start]
              + [len(lines) + 1])
    return start, lines[start - 1:nxt - 1]


def walk(body, head_line):
    """Brace-walk: every call → {line, callee, grid, args, branches=[...]}.

    Loom writes openers as '... {' and closers as a bare '}' or '} else {'; the walker
    records the enclosing condition text for each call, so 'scf.if %gemm' tells us the
    launch only executes when %gemm holds.
    """
    rows, stack = [], []
    for off, raw in enumerate(body):
        line = raw.strip()
        if off == 0:
            continue                      # the command.def header itself
        # ---- closers: '}', '} else {', '} <opener… {'
        while line.startswith("}"):
            rest = line.lstrip("}").strip()
            popped = stack.pop() if stack else None
            if not rest:
                line = ""
                break                    # plain closer
            if rest.startswith("else"):
                head, sep, tail = rest.partition("{")
                if not sep:              # 'else' without a brace on this line
                    line = tail.strip()
                    continue
                stack.append(f"else_of[{popped}]")   # false arm of the popped if
                line = tail.strip()
                if not line:
                    break
            else:
                line = rest              # e.g. '} launch(...) {' — body opener follows
                break
        if not line:
            continue
        # ---- calls
        entry = None
        m = RE_CALL.match(line)
        if m:
            entry = {"line": head_line + off, "callee": m.group("callee"),
                     "grid": m.group("grid"), "args": m.group("args"), "form": "launch"}
        else:
            m = RE_TEMPLATE.match(line)
            if m:
                entry = {"line": head_line + off, "callee": m.group("callee"),
                         "grid": None, "args": m.group("args"), "form": "template"}
            else:
                m = RE_CALL_PLAIN.match(line)
                if m:
                    entry = {"line": head_line + off, "callee": m.group("callee").lstrip("@"),
                             "grid": None, "args": m.group("args"), "form": "call"}
        if entry:
            entry["branches"] = list(stack)
            rows.append(entry)
        # ---- openers
        if line.endswith("{"):
            mo = RE_OPEN.search(line)
            stack.append((mo.group(1) + " " + line.split(mo.group(1), 1)[1]).rstrip(" {").strip()
                         if mo else "block " + line[:-1].strip())
    return rows


def facts_for(kernels, callee, arglist, arg_index=0):
    """Facts the callee asserts about the value passed in position `arg_index`."""
    k = kernels.get(callee)
    if not k:
        return None
    pname = (k.get("launch_params") or [None] * (arg_index + 1))[arg_index]
    return {"param": pname, "facts": (k.get("facts") or {}).get(pname, {}),
            "decl_line": k["line"],
            "value": arglist[arg_index] if len(arglist) > arg_index else None}


def check(kernels, calls, values):
    """For each call, evaluate the callee's facts against the symbolic values passed."""
    out = []
    for c in calls:
        args = [a.strip() for a in c["args"].split(",")] if c["args"] else []
        f = facts_for(kernels, c["callee"], args)
        if not f or not f["facts"]:
            continue
        v = values.get(f["value"])
        row = {"line": c["line"], "callee": c["callee"], "branches": c["branches"],
               "param": f["param"], "value": f["value"], "facts": f["facts"],
               "value_known": v}
        if isinstance(v, int):
            ok = True
            if "multiple_of" in f["facts"]:
                ok = ok and v % f["facts"]["multiple_of"] == 0
            if "range" in f["facts"]:
                lo, hi = f["facts"]["range"]
                ok = ok and lo <= v <= hi
            row["satisfied"] = ok
        out.append(row)
    return out


def main(argv):
    if argv[1] == "--stages":
        limit = int(argv[2])
        rows = stage_table(limit)
        print(f"prefill_capacity (limit) = {limit}: {len(rows)} stages "
              f"(= @catalog_size {row_begin(level(limit) + 1)})")
        for r in rows:
            if r["tokens"] >= 1024:
                aligned = "aligned16" if r["tokens"] % 16 == 0 else "NOT-16"
                print(f"  ordinal {r['ordinal']:>3}  tokens {r['tokens']:>6}  spans {r['spans']:>6}"
                      f"   {aligned}")
        return 0
    path, out = argv[1], argv[2]
    cmd = argv[3] if len(argv) > 3 else "llm_advance"
    kernels, commands, configs, lines = parse_program(path)
    if cmd == "all":
        cmds = {}
        for name, c in sorted(commands.items(), key=lambda kv: kv[1]["line"]):
            start, body = command_body(commands, kernels, lines, name)
            cmds[name] = {"line": start, "body_lines": len(body), "calls": walk(body, start)}
        json.dump({"program": path, "command": "all", "kernel_count": len(kernels),
                   "configs": configs, "kernels": kernels, "commands": cmds},
                  open(out, "w"), indent=1)
        print(f"{path}\n  kernels={len(kernels)} commands={len(commands)} "
              f"configs={len(configs)}\n  all {len(cmds)} commands audited "
              f"({sum(len(c['calls']) for c in cmds.values())} calls total) -> {out}")
        return 0
    start, body = command_body(commands, kernels, lines, cmd)
    calls = walk(body, start)
    json.dump({"program": path, "command": cmd, "command_line": start,
               "body_lines": len(body), "kernel_count": len(kernels),
               "configs": configs, "kernels": kernels,
               f"{cmd}_calls": calls}, open(out, "w"), indent=1)
    print(f"{path}\n  kernels={len(kernels)} commands={len(commands)} "
          f"configs={len(configs)}\n  @{cmd} line {start}: {len(body)} body lines, "
          f"{len(calls)} calls -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
