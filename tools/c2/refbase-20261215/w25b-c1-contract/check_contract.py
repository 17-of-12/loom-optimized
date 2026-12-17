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

The audit JSON may be single-command ("command": "<name>") or program-wide
("command": "all", from `audit.py <prog> <out> all`); the all-mode JSON is checked
per command and aggregates every command's launches, so a violation in any command
(e.g. the 48 @g_row_scale_f16_tiles sites in @llm_verify, invisible to the old
@llm_advance-only llm.json) is reported.
"""
import argparse
import json
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import audit  # noqa: E402

# Adjudicated per-command legal host shape sets (REPORT.md addendum 2026-12-17b, closes the
# unadjudicated draft-ABI question of the all-commands audit): a shape outside a command's
# legal set is NOT a request the host can make for that command, so checking the command's
# facts at that shape would report a violation the deployed program can never observe.
# Such (command, shape) pairs are skipped and flagged in the record.
LEGAL_SHAPES = {
    "llm_dflash_propose": (
        lambda t, spans: t >= 8 and t % 8 == 0,
        "DFlash drafter block is the trained fixed 8-token unit [anchor, mask x 7] "
        "(non-causal attention over the whole block, dflash.block_size = 8); the host "
        "launches propose with t = 8 x (draft spans in the epoch) >= 8, a multiple of 8 "
        "(prepare.loom propose stage: %block_tokens = 8 constant, %cap_tokens = %cap x 8; "
        "docs/dspark-draft8-verdict.md section 1.2). t < 8 or t % 8 != 0 is not a legal "
        "host request for this command, so the kernel facts range(8,8192)+multiple_of(8) "
        "on g_dsp_attn_split_swa/full %tokens are correct as deployed.",
    ),
}


def legal_for(name, t, spans):
    """(ok, reason) for whether (t, spans) is a legal host shape for this command."""
    pred, reason = LEGAL_SHAPES.get(name, (None, None))
    if pred is None:
        return True, None
    return pred(t, spans), reason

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


def command_sections(d, lines):
    """(name, line, body_lines, calls) per audited command — one or all, in file order."""
    if d.get("command") == "all" and isinstance(d.get("commands"), dict):
        for name, c in sorted(d["commands"].items(), key=lambda kv: kv[1]["line"]):
            yield name, c["line"], c["body_lines"], c["calls"]
    else:
        yield d["command"], d["command_line"], d["body_lines"], d[f"{d['command']}_calls"]


def events_for(calls, consts, t, spans, tmpls, target):
    """Resolved (line, callee, args, branch-chain) events for one command body."""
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
    return events


def rows_for(events, d, consts, t, spans):
    """Fact-checkable rows (with ok flag) for one command's resolved events."""
    rows = []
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
    return rows


def check_shapes(json_path, program, shapes, target, full=False):
    d = json.load(open(json_path))
    all_lines = open(program, errors="replace").read().split("\n")
    tmpls = templates(program)
    prepped = [(name, audit.conditions(all_lines[line - 1:line - 1 + body_len]), calls)
               for name, line, body_len, calls in command_sections(d, all_lines)]
    multi = len(prepped) > 1
    out = []
    for t, spans in shapes:
        if not multi:
            name, consts, calls = prepped[0]
            ok, reason = legal_for(name, t, spans)
            if not ok:
                out.append({"t": t, "spans": spans, "launches": 0, "checked": 0,
                            "violations": [], "command": name, "shape_skipped": reason,
                            "all": []})
                continue
            events = events_for(calls, consts, t, spans, tmpls, target)
            rows = rows_for(events, d, consts, t, spans)
            bad = [r for r in rows if not r["ok"]]
            out.append({"t": t, "spans": spans, "launches": len(events), "checked": len(rows),
                        "violations": bad, "all": rows if full else []})
            continue
        per, bad_all, all_all = {}, [], []
        for name, consts, calls in prepped:
            ok, reason = legal_for(name, t, spans)
            if not ok:
                per[name] = {"launches": 0, "checked": 0, "violations": [],
                             "shape_skipped": reason}
                continue
            events = events_for(calls, consts, t, spans, tmpls, target)
            rows = rows_for(events, d, consts, t, spans)
            tagged = [dict(r, command=name) for r in rows]
            bad = [r for r in tagged if not r["ok"]]
            per[name] = {"launches": len(events), "checked": len(rows), "violations": bad}
            bad_all.extend(bad)
            all_all.extend(tagged)
        out.append({"t": t, "spans": spans, "launches": sum(p["launches"] for p in per.values()),
                    "checked": sum(p["checked"] for p in per.values()),
                    "commands": per, "violations": bad_all, "all": all_all if full else []})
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
        extra = f" (across {len(r['commands'])} commands)" if "commands" in r else ""
        head = (f"shape tokens={r['t']} spans={r['spans']}: {r['launches']} launches, "
                f"{r['checked']} fact-checkable, {len(r['violations'])} violated{extra}")
        print(head)
        if "shape_skipped" in r:
            print(f"   shape skipped: not a legal host shape for @{r['command']}")
        for name, p in (r.get("commands") or {}).items():
            if "shape_skipped" in p:
                print(f"   @{name}: shape skipped (not a legal host shape for this command)")
            else:
                print(f"   @{name}: {p['launches']} launches, {p['checked']} checked, "
                      f"{len(p['violations'])} violated")
        seen = set()
        for v in r["violations"]:
            key = ((v.get("command"), v["line"]) if "commands" in r else ()) + (v["callee"], v["param"])
            if key in seen and not a.full:
                continue
            seen.add(key)
            print(f"   {v['line']:>6} @{v['callee']} %{v['param']}={v['value']} "
                  f"{json.dumps(v['facts'])} [{v['branches'][:80]}]"
                  + (f" (@{v['command']})" if v.get("command") else ""))
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
