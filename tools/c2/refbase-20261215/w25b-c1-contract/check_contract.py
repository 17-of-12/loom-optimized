#!/usr/bin/env python3
"""W25-B contract check: run the program's own index.assume facts on a given epoch shape.

Given the audit JSON (audit.py) plus the program text, this resolves a launch site to the
kernel it really executes — including `template.apply<@X>(...)`, which the live program
uses for the flash2 family — and then evaluates every fact the kernel asserts about the
values it is handed (%t = config.get @llm.tokens, %spans, the %n block counts, ...).

For a command body the set of executing launches depends on the branch conditions, which
are all derived from %t/%spans with index.cmp (%single, %gemm, %big, %huge, %le4_pN ...),
so the shape (t, spans) fully determines the executed set.

Usage: check_contract.py <audit.json> <program.loom> <t> <spans> [--target rdna3] [--full]
"""
import argparse
import json
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import audit  # noqa: E402

RE_TMPL_DECL = re.compile(r"^template\.decl\s+@(?P<name>[\w.]+)\s*\((?P<sig>[^)]*)\)")
RE_TMPL_DEF = re.compile(
    r"^template\.def<@(?P<tmpl>[\w.]+)>\s+target\((?P<target>[^)]*)\)\s+@(?P<name>[\w.]+)"
    r"\s*\((?P<sig>[^)]*)\)\s*(\{)?$")


def templates(path):
    """template name -> {params, targets: {target: [(inner_kernel, [inner_args])]}}"""
    out = {}
    lines = open(path, errors="replace").read().split("\n")
    cur_tmpl, cur_target = None, None
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        m = RE_TMPL_DECL.match(s)
        if m:
            entry = out.setdefault(m.group("name"), {"line": i, "params": [], "targets": {}})
            entry["decl"] = i
            entry["params"] = audit.params(m.group("sig"))
            cur_tmpl, cur_target = entry, None
            continue
        m = RE_TMPL_DEF.match(s)
        if m:
            cur_tmpl = out.setdefault(m.group("tmpl"), {"line": i, "params": [], "targets": {}})
            cur_target = m.group("target")
            cur_tmpl["targets"].setdefault(cur_target, {"line": i, "launches": []})
            continue
        m = audit.RE_CALL.match(s)
        if m and cur_tmpl is not None and cur_target is not None:
            cur_tmpl["targets"][cur_target]["launches"].append(
                (i, m.group("callee"), audit.params(m.group("args"))))
    return out


def check_shapes(json_path, program, shapes, target, full=False):
    d = json.load(open(json_path))
    body_lines = open(program, errors="replace").read().split("\n")[
        d["command_line"] - 1:d["command_line"] - 1 + d["body_lines"]]
    consts = audit.conditions(body_lines)
    tmpls = templates(program)
    calls = d[f"{d['command']}_calls"]
    out = []
    for t, spans in shapes:
        events = []
        for c in calls:
            if not active(c, consts, t, spans):
                continue
            args = audit.params(c["args"]) if c["args"] else []
            if c["form"] == "template":
                tm = tmpls.get(c["callee"])
                if not tm:
                    continue
                for tgt, body in tm["targets"].items():
                    if target and not tgt.endswith(target):
                        continue
                    binds = dict(zip(tm["params"], args))          # %g0,%a0,... -> %t,...
                    for line, inner, inner_args in body["launches"]:
                        sub = [binds.get(a, a) for a in inner_args]
                        events.append((line, inner, sub, "/".join(c["branches"])))
            else:
                events.append((c["line"], c["callee"], args, "/".join(c["branches"])))
        rows = []
        values = {"t": t, "spans": spans}
        for line, callee, args, chain in events:
            k = d["kernels"].get(callee)
            if not k or k.get("kind") != "kernel":
                continue
            for pname, arg in zip(k.get("launch_params") or [], args):
                v = audit.value(arg, consts, t, spans)
                f = (k.get("facts") or {}).get(pname, {})
                if v is None or not f:
                    continue
                ok = satisfied(f, v, consts, t, spans)
                rows.append({"line": line, "callee": callee, "param": pname, "value": v,
                             "facts": f, "ok": ok, "branches": chain})
        bad = [r for r in rows if not r["ok"]]
        out.append({"t": t, "spans": spans, "launches": len(events), "checked": len(rows),
                    "violations": bad, "all": rows if full else []})
    return out


def active(call, consts, t, spans):
    """A launch executes iff every enclosing condition holds for this shape."""
    for br in call["branches"]:
        negate = False
        if br.startswith("else_of[") and br.endswith("]"):
            inner = br[len("else_of["):-1]          # 'scf.if %gemm'  (the false arm)
            head, _, cond = inner.partition(" ")
            cond, negate = cond.strip(), True
        else:
            head, _, cond = br.partition(" ")
            cond = cond.strip()
        if head != "scf.if" or cond.startswith("@"):
            continue                      # loops/blocks/template defs: always executed
        if not cond:
            continue
        v = audit.value(cond.lstrip("%"), consts, t, spans)
        if v is None:
            continue                      # unknown condition -> assume it can run
        if not (bool(v) ^ negate):
            return False
    return True


def satisfied(facts, v, consts, t, spans):
    """Evaluate an index.assume fact set against a concrete value."""
    # `audit.value` returns index.constant operands as strings ("1152"). Coerce once here so
    # `v % m` is integer modulo and not str%-formatting (which silently returned a truthy string
    # and marked every const-valued param violated).
    if isinstance(v, str):
        if not re.fullmatch(r"-?\d+", v.strip()):
            return True            # non-numeric operand (e.g. an f16 value): nothing to check
        v = int(v)
    if "multiple_of" in facts and v % facts["multiple_of"] != 0:
        return False
    if "range" in facts and not (facts["range"][0] <= v <= facts["range"][1]):
        return False
    if "lt" in facts:
        ref = audit.value(str(facts["lt"]).lstrip("%"), consts, t, spans)
        if isinstance(ref, str):
            ref = int(ref) if re.fullmatch(r"-?\d+", ref.strip()) else None
        if ref is not None and v >= ref:
            return False
    return True


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("json")
    ap.add_argument("program")
    ap.add_argument("shapes", help="comma separated t:spans pairs, e.g. 4096:4,4:1")
    ap.add_argument("--target", default="rdna3")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args(argv[1:])
    shapes = [tuple(int(x) for x in p.split(":")) for p in a.shapes.split(",")]
    out = check_shapes(a.json, a.program, shapes, a.target, a.full)
    for r in out:
        head = (f"shape tokens={r['t']} spans={r['spans']}: {r['launches']} launches, "
                f"{r['checked']} fact-checkable, {len(r['violations'])} violated")
        print(head)
        seen = set()
        for v in r["violations"]:
            key = (v["callee"], v["param"])
            if key in seen and not a.full:
                continue
            seen.add(key)
            print(f"   {v['line']:>6} @{v['callee']} %{v['param']}={v['value']} "
                  f"{json.dumps(v['facts'])} [{v['branches'][:80]}]")
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
