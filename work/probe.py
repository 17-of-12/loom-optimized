#!/usr/bin/env python3
"""probe.py -- measure check variants on the two staged programs (scratch measurement)."""
import importlib.util, collections
from pathlib import Path

root = Path("/home/austinsr/wt/l1df/tools/c2/c1-fixtures-20261212")
spec = importlib.util.spec_from_file_location(
    "c", "/home/austinsr/wt/l1df/tools/c2/l1-dataflow-20261212/l1-dataflow-check.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

FILES = [("deployed-base", root / "programs/base.loom"),
         ("c1-arm-b", root / "programs/variant-l1.loom")]


def measure(path):
    prog = M.Program(str(path), path.read_text(errors="replace"))
    counts = prog.launch_counts()
    by_name = {s.name: s for s in prog.scopes}
    # (kernel, param) -> [(scope_name, arg, line)] from direct AND template-expanded sites
    bindings = collections.defaultdict(list)
    for sc in prog.scopes:
        for kname, args, line, via in prog.effective_sites(sc):
            K = prog.kernels.get(kname)
            if K is None or kname != K.name:
                continue
            for i, arg in enumerate(args[:len(K.abi)]):
                bindings[(kname, K.abi[i][0])].append((sc.name, arg, line))
    # provenance + local size of each (scope, arg)
    def local_size(scope_name, arg):
        sc = by_name.get(scope_name)
        return None if sc is None else sc.roots.get(arg)
    def prov(scope_name, arg):
        sc = by_name.get(scope_name)
        if sc is None:
            return "unknown"
        if arg in sc.ids and not any(n == arg and t.startswith("view<")
                                    for n, t in list(sc.params) + list(sc.abi)):
            # ids from command.parameter (symbol) or buffer.alloca (scope%name)
            return "alloca" if "%" in sc.ids[arg] else "cmd_param"
        if any(n == arg for n, _t in list(sc.params) + list(sc.abi)):
            return "scope_param"
        return "unresolvable"

    out = {"check2_strict": collections.Counter(), "check2_examples": [],
           "dead_kernels": 0, "kernels": len([k for k in prog.kernels
                                              if k == prog.kernels[k].name])}
    # ---- check 2 strict: only accesses of kernels that have real bindings
    for kname, K in sorted(prog.kernels.items()):
        if kname != K.name:
            continue
        for pname, views in sorted(K.views_by_root.items()):
            bound = bindings.get((kname, pname), [])
            if not bound:
                continue
            size = min((local_size(s, a) for s, a, _l in bound if local_size(s, a)),
                       default=None)
            if size is None:
                continue
            p = prov(*bound[0][:2])
            for v in views:
                ext = M.view_extent(v["view"], K.consts)
                off = M.Graph.offset_of(K, v["off"])
                if ext is None or off is None:
                    continue
                out["check2_strict"]["judged:" + p] += 1
                if off + ext[0] > size:
                    out["check2_strict"]["FAIL:" + p] += 1
                    if len(out["check2_examples"]) < 6:
                        out["check2_examples"].append(
                            f"@{kname}:{v['line']} {v['name']}={pname}[{off}]:{v['view']} "
                            f"-> {p} {size} B ({off}+{ext[0]}>{size})")
    for kname, K in sorted(prog.kernels.items()):
        if kname == K.name and counts.get(kname, 0) == 0:
            out["dead_kernels"] += 1
    return out


for role, path in FILES:
    r = measure(path)
    print(f"=== {role}  ({path.name})")
    print(f"    kernels={r['kernels']} unlaunched={r['dead_kernels']}")
    print(f"    check2 strict: {dict(r['check2_strict'])}")
    for e in r["check2_examples"]:
        print(f"      {e}")
