#!/usr/bin/env python3
"""fulladv_walk.py — walk a command at a fixed operating shape and emit the launch plan.

The deployed llm.loom @llm_advance command body is straight-line at a given shape:
no scf.for/scf.while, no buffer.view, no result-bearing scf.if. Every scalar is
computable at "compile time" from the config values (tokens, spans, context, pool,
logits, logit_slots). This walker evaluates that subset and records, in order, every
kernel.launch (templates inlined, target = gfx12/rdna4) with fully-resolved static
parameters and argument kinds.

Usage:
  python3 fulladv_walk.py <llm.loom> [--command @llm_advance]
      [--tokens 4] [--spans 4] [--context 196608] [--pool 65536] [--json out.json]

Argument kinds in the plan:
  int    — static scalar (resolved value)
  weight — command.parameter view: {"kind":"weight","name":<gguf name>,"extent":N}
  scratch— buffer.alloca: {"kind":"scratch","id":<ssa>,"size":N,"align":A}
  param  — launch parameter buffer: {"kind":"param","name":...}
"""
import argparse
import json
import re

CFG_DEFAULTS = {"tokens": 4, "spans": 4, "context": 196608, "pool": 65536, "logits": 0, "logit_slots": 0}
NAME = r"%[\w.]+"


class UnknownOp(Exception):
    pass


def split_top(s):
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "([<":
            depth += 1
        elif ch in ")]>":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return [x for x in out if x != ""]


def icmp(op, a, b):
    fns = {"ult": lambda: a < b, "ugt": lambda: a > b, "ule": lambda: a <= b,
           "uge": lambda: a >= b, "eq": lambda: a == b, "ne": lambda: a != b,
           "slt": lambda: a < b, "sgt": lambda: a > b, "sle": lambda: a <= b,
           "sge": lambda: a >= b}
    if op not in fns:
        raise UnknownOp(f"cmp op {op}")
    return int(fns[op]())


class Walker:
    def __init__(self, lines, cfg, command):
        self.lines = lines
        self.cfg = cfg
        self.command = command
        self.env = {}
        self.launched = []
        self.cur = 0  # current line index (for errors)
        self.templates = self._parse_templates()

    # ---------- templates (gfx12 = rdna4 variants) ----------
    def _parse_templates(self):
        out = {}
        i, n = 0, len(self.lines)
        pat = re.compile(r"template\.def<@(\w+)>\s+target\(@rdna4\)\s+@\w+\(([^)]*)\)\s*\{\s*$")
        while i < n:
            m = pat.match(self.lines[i].strip())
            if m:
                name = m.group(1)
                params = [p.strip().split(":")[0] for p in m.group(2).split(",") if p.strip()]
                body, i = self._read_block(self.lines, i + 1)
                if name in out:
                    raise UnknownOp(f"duplicate template {name}")
                out[name] = (params, body)
                continue
            i += 1
        return out

    @staticmethod
    def _read_block(lines, i):
        """lines[i-1] opened a '{'. Return (body_lines, index_after_close)."""
        depth = 1
        body = []
        while i < len(lines):
            ln = lines[i]
            depth += ln.count("{") - ln.count("}")
            if depth == 0:
                return body, i + 1
            body.append(ln)
            i += 1
        raise UnknownOp(f"unbalanced block opened at line {lines[i - 1]!r}")

    # ---------- value model ----------
    def get(self, ref):
        ref = ref.strip()
        if ref.startswith("%"):
            if ref not in self.env:
                raise UnknownOp(f"undefined value {ref} at line {self.cur + 1}")
            return self.env[ref]
        if re.fullmatch(r"-?\d+", ref):
            return {"kind": "int", "value": int(ref)}
        raise UnknownOp(f"bad ref {ref!r} at line {self.cur + 1}")

    def val(self, ref):
        return self.get(ref)["value"]

    # ---------- statements ----------
    def do(self, line):
        s = line.strip()
        m = re.fullmatch(rf"({NAME}) = index\.constant (-?\d+) : (\w+)", s)
        if m:
            self.env[m.group(1)] = {"kind": m.group(3), "value": int(m.group(2))}
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.constant (-?\d+(?:\.\d+(?:e-?\d+)?)?) : (\w+)", s)
        if m:
            t = m.group(3)
            v = float(m.group(2)) if t == "f32" else int(m.group(2))
            self.env[m.group(1)] = {"kind": t, "value": v}
            return
        m = re.fullmatch(rf"({NAME}) = config\.get @(\w[\w.]*) : (\w+)", s)
        if m:
            key = m.group(2).split(".")[1]
            if key not in self.cfg:
                raise UnknownOp(f"config {m.group(2)} not supplied")
            self.env[m.group(1)] = {"kind": m.group(3), "value": self.cfg[key]}
            return
        m = re.fullmatch(rf"({NAME}) = index\.assume ({NAME}) \[[^\]]*\] : index", s)
        if m:
            self.env[m.group(1)] = self.get(m.group(2))
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.assume ({NAME}) \[[^\]]*\] : (\w+)", s)
        if m:
            self.env[m.group(1)] = self.get(m.group(2))
            return
        m = re.fullmatch(rf"({NAME}) = index\.cast ({NAME}) : \w+ to \w+", s)
        if m:
            self.env[m.group(1)] = self.get(m.group(2))
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.(extui|trunci|zext|sext) ({NAME}) : \w+ to \w+", s)
        if m:
            self.env[m.group(1)] = self.get(m.group(2))
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.(fptrunc|fptofp|fptosi|sitofp|uitofp) ({NAME}) : \w+ to (\w+)", s)
        if m:
            v = self.get(m.group(2))["value"]
            v = float(v) if m.group(1) in ("fptrunc", "fptofp") else int(round(v))
            t = m.group(3)
            self.env[m.group(1)] = {"kind": t, "value": float(v) if t == "f32" else v}
            return
        m = re.fullmatch(rf"({NAME}) = index\.cmp (\w+), ({NAME}), ({NAME}) : index", s)
        if m:
            self.env[m.group(1)] = {"kind": "index", "value": icmp(m.group(2), self.val(m.group(3)), self.val(m.group(4)))}
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.cmpi (\w+), ({NAME}), ({NAME}) : (\w+)", s)
        if m:
            self.env[m.group(1)] = {"kind": m.group(5), "value": icmp(m.group(2), self.val(m.group(3)), self.val(m.group(4)))}
            return
        m = re.fullmatch(rf"({NAME}) = scf\.select ({NAME}), ({NAME}), ({NAME}) : \w+", s)
        if m:
            self.env[m.group(1)] = self.get(m.group(3) if self.val(m.group(2)) else m.group(4))
            return
        m = re.fullmatch(rf"({NAME}) = index\.(add|sub|mul|div|rem|min|max) ({NAME}), ({NAME}) : \w+", s)
        if m:
            a, b = self.val(m.group(3)), self.val(m.group(4))
            r = {"add": a + b, "sub": a - b, "mul": a * b, "div": a // b,
                 "rem": a % b, "min": min(a, b), "max": max(a, b)}[m.group(2)]
            self.env[m.group(1)] = {"kind": "index", "value": int(r)}
            return
        m = re.fullmatch(rf"({NAME}) = index\.madd ({NAME}), ({NAME}), ({NAME}) : \w+", s)
        if m:
            a, b, c = self.val(m.group(2)), self.val(m.group(3)), self.val(m.group(4))
            self.env[m.group(1)] = {"kind": "index", "value": int(a * b + c)}
            return
        m = re.fullmatch(rf"({NAME}) = index\.scale ({NAME}), ({NAME}) : \w+, \w+ -> (\w+)", s)
        if m:
            self.env[m.group(1)] = {"kind": m.group(4), "value": int(self.val(m.group(2)) * self.val(m.group(3)))}
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.(addi|subi|muli|and|or|xor) ({NAME}), ({NAME}) : (\w+)", s)
        if m:
            a, b = self.val(m.group(3)), self.val(m.group(4))
            r = {"addi": a + b, "subi": a - b, "muli": a * b,
                 "and": a & b, "or": a | b, "xor": a ^ b}[m.group(2)]
            self.env[m.group(1)] = {"kind": m.group(5), "value": int(r)}
            return
        m = re.fullmatch(rf"({NAME}) = scalar\.(shlui|shli) ({NAME}), ({NAME}) : (\w+)", s)
        if m:
            a, b = self.val(m.group(3)), self.val(m.group(4))
            r = a >> b if m.group(2) == "shlui" else a << b
            self.env[m.group(1)] = {"kind": m.group(5), "value": int(r)}
            return
        m = re.fullmatch(rf"({NAME}) = buffer\.alloca<global> align\((\d+)\) ({NAME}) : buffer", s)
        if m:
            size = self.val(m.group(3))
            self.env[m.group(1)] = {"kind": "scratch", "id": m.group(1), "size": int(size), "align": int(m.group(2))}
            return
        m = re.fullmatch(rf"({NAME}) = command\.parameter %\w+, \"([\w.]+)\" : view<(\d+)x(\w+)>", s)
        if m:
            el = {"i8": 1, "i16": 2, "i32": 4, "i64": 8, "f16": 2, "bf16": 2, "f32": 4, "f64": 8}.get(m.group(4))
            if el is None:
                raise UnknownOp(f"unparsed element type {m.group(4)} in command.parameter")
            self.env[m.group(1)] = {"kind": "weight", "name": m.group(2), "count": int(m.group(3)),
                                   "elt": m.group(4), "extent": int(m.group(3)) * el}
            return
        m = re.fullmatch(rf"kernel\.launch @(\w+)\[(.*?)\]\((.*)\) : \[(.*)\]\((.*)\)\s*$", s)
        if m:
            kern = m.group(1)
            statics = [self.val(x) for x in m.group(2).split(",") if x.strip()]
            args = split_top(m.group(3))
            types = split_top(m.group(5))
            self._record_launch(kern, statics, [x.strip() for x in m.group(4).split(",") if x.strip()],
                                args, [t.strip() for t in types])
            return
        m = re.fullmatch(rf"kernel\.launch @(\w+)\((.*)\) : \((.*)\)\s*$", s)
        if m:
            args = split_top(m.group(2))
            self._record_launch(m.group(1), [], [], args, [t.strip() for t in split_top(m.group(3))])
            return
        m = re.fullmatch(rf"template\.apply<@(\w+)>\((.*)\) : \((.*)\)\s*$", s)
        if m:
            self.apply_template(m.group(1), split_top(m.group(2)))
            return
        if s in ("", "command.return", "}", "kernel.return", "template.return") or s.startswith("//"):
            return
        raise UnknownOp(f"unparsed statement at line {self.cur + 1}: {s!r}")

    def _record_launch(self, kern, statics, static_types, args, arg_types):
        argvals = [self.get(a) for a in args]
        if len(argvals) != len(arg_types):
            raise UnknownOp(f"launch {kern}: {len(argvals)} args vs {len(arg_types)} types")
        self.launched.append({
            "kernel": kern,
            "statics": statics,
            "static_types": static_types,
            "arg_types": arg_types,
            "args": argvals,
        })

    def apply_template(self, name, args):
        if name not in self.templates:
            raise UnknownOp(f"unknown template {name} at line {self.cur + 1}")
        params, body = self.templates[name]
        saved = dict(self.env)
        for p, a in zip(params, args):
            self.env[p] = self.get(a)
        self._walk_region(body)
        self.env = saved

    # ---------- driver ----------
    def _walk_region(self, body):
        i = 0
        while i < len(body):
            line = body[i]
            s = line.strip()
            m = re.fullmatch(rf"scf\.if ({NAME}) \{{\s*$", s)
            if m:
                cond = bool(self.val(m.group(1)))
                blk, nxt = self._read_block(body, i + 1)
                split = None
                depth = 0
                for j, bl in enumerate(blk):
                    if bl.strip().startswith("} else {") and depth == 0:
                        split = j
                        break
                    depth += bl.count("{") - bl.count("}")
                if split is None:
                    then_blk, else_blk = blk, None
                else:
                    then_blk, else_blk = blk[:split], blk[split + 1:]
                if cond:
                    self._walk_region(then_blk)
                elif else_blk is not None:
                    self._walk_region(else_blk)
                i = nxt
                continue
            self.cur += 1
            self.do(line)
            i += 1

    def walk(self):
        pat = re.compile(r"command\.def public target\(@device\) " + re.escape(self.command) + r"\(\) launch\(([^)]*)\)\s*\{\s*$")
        for i, ln in enumerate(self.lines):
            m = pat.match(ln.strip())
            if m:
                for p in split_top(m.group(1)):
                    name, typ = [x.strip() for x in p.split(":")]
                    self.env[name] = {"kind": "param", "name": name.lstrip("%"), "type": typ}
                body, _ = self._read_block(self.lines, i + 1)
                self._walk_region(body)
                return self.launched
        raise UnknownOp(f"command {self.command} not found")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("loom")
    ap.add_argument("--command", default="@llm_advance")
    ap.add_argument("--json", default=None)
    for k, v in CFG_DEFAULTS.items():
        ap.add_argument(f"--{k}", type=int, default=v)
    a = ap.parse_args()
    cfg = {k: getattr(a, k) for k in CFG_DEFAULTS}
    lines = open(a.loom).read().split("\n")
    w = Walker(lines, cfg, a.command)
    plan = w.walk()
    out = {
        "command": a.command,
        "cfg": cfg,
        "launch_count": len(plan),
        "distinct_kernels": sorted({p["kernel"] for p in plan}),
        "launches": plan,
    }
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)
        print(f"wrote {a.json}: {len(plan)} launches, {len(out['distinct_kernels'])} distinct kernels")
    else:
        for p in plan:
            print(p["kernel"], p["statics"])


if __name__ == "__main__":
    main()
