#!/usr/bin/env python3
"""Change-surface census of patched.loom (bad80905) for kvint8-apu-port-20261217.

Machine-readable census of every site the int8 port touches:
  - every def containing f8E4M3 (def line, body end, all f8 line numbers)
  - every @g_kv_offset8 / @g_kv_offset def and call site, with caller
  - scale-relevant constants inside the 13 KV defs
  - store/load/quant region anchors for all 13 fp8 defs (contiguous f8 clusters)
  - inline page arithmetic locations in far/q1/q2/q4 (no addresser calls there)
  - protected/guarded defs (SWA ring, drafter g_dsp_*, draft arena, combine,
    far_zero, copy_buf/slot, logits_export)
and verifies EVERY line-range claim of MASTER-PLAN.md §3.1/§3.2 against the file,
reporting mismatches instead of silently working around them.

Exit 0 = census written; exit 2 = a plan anchor claim mismatched (fail closed,
the report carries the exact lines).
"""
import hashlib
import json
import re
import sys
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
PROGRAM = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/s52-restore-20261212/programs/patched.loom")
EXPECTED_SHA = "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501"

RE_DEF = re.compile(r"^(kernel|func|config|command|low\.func)\.def\s+(?:\S+\s+)*@([\w.]+)")
RE_KERNEL_EXPORT = re.compile(r'^kernel\.def (?:target\([^)]*\)\s+)?export\("([^"]+)"\)')
RE_KV8_CALL = re.compile(r"\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset8\(")
RE_KV2_CALL = re.compile(r"\s*(%[\w.]+)\s*=\s*func\.call @g_kv_offset\(")
RE_KV8S_DEF = re.compile(r"^func\.def inline @g_kv_offset8s\(")
RE_CONST_OFFSET = re.compile(r"\s*(%[\w.]+)\s*=\s*index\.constant\s+(\d+)\s*:\s*offset")
RE_CONST_SCALAR = re.compile(r"\s*(%[\w.]+)\s*=\s*scalar\.constant\s+(\d+)\s*:\s*(i64|i32)")
RE_ARENA_VIEW = re.compile(r"buffer\.view %arena\[%([\w.]+)\]\s*:\s*buffer -> view<([^>]+)>")
RE_DEFINE = re.compile(r"\s*(%[\w.]+)\s*=\s*(index|scalar)\.\w+")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_comment(line):
    i = line.find("//")
    return line if i < 0 else line[:i]


def parse_defs(lines):
    """[(kind, name, start_1based, end_1based)] by brace matching."""
    defs = []
    i, n = 0, len(lines)
    while i < n:
        m = RE_DEF.match(lines[i])
        if not m:
            i += 1
            continue
        kind, name = m.group(1), m.group(2)
        depth = 0
        started = False
        j = i
        while j < n:
            body = strip_comment(lines[j])
            for ch in body:
                if ch == "{":
                    depth += 1
                    started = True
                elif ch == "}":
                    depth -= 1
            if started and depth == 0:
                break
            j += 1
        defs.append((kind, name, i + 1, min(j + 1, n)))
        i = j + 1
    return defs


def f8_regions(lines, a, b):
    """Contiguous clusters of f8E4M3-bearing lines within [a,b) (0-based half-open),
    gap <= 3 lines merges. Each region: {start, end (1-based incl.), kinds, lines}."""
    f8 = [li for li in range(a, b) if "f8E4M3" in lines[li]]
    regions = []
    for li in f8:
        kinds = []
        line = lines[li]
        if "vector.fptrunc" in line:
            kinds.append("encode-fptrunc")
        if "buffer.view" in line:
            kinds.append("view")
        if "vector.store" in line or "view.store" in line:
            kinds.append("store")
        if "vector.load" in line or "view.load" in line:
            kinds.append("load")
        if "vector.extf" in line:
            kinds.append("decode-extf")
        if regions and li - regions[-1]["end"] <= 3:
            regions[-1]["end"] = li + 1
            regions[-1]["lines"].append(li + 1)
            for k in kinds:
                if k not in regions[-1]["kinds"]:
                    regions[-1]["kinds"].append(k)
        else:
            regions.append({"start": li + 1, "end": li + 1,
                            "kinds": kinds, "lines": [li + 1]})
    return {"f8_lines": [li + 1 for li in f8], "f8_count": len(f8), "regions": regions}


def def_var_map(lines, a, b):
    """{var: (line_1based, text)} for every SSA definition in [a,b)."""
    out = {}
    for li in range(a, b):
        m = RE_DEFINE.match(lines[li])
        if m:
            out[m.group(1)] = (li + 1, lines[li].strip())
    return out


def chase(lines, vmap, var, depth=8):
    """Backward chain of defining lines for an offset var (inline arithmetic provenance)."""
    chain = []
    seen = set()
    cur = var
    while cur and cur not in seen and len(chain) < depth:
        seen.add(cur)
        d = vmap.get(cur)
        if not d:
            chain.append({"var": cur, "line": None, "text": "NOT-DEFINED-IN-DEF"})
            break
        chain.append({"var": cur, "line": d[0], "text": d[1]})
        m = re.search(r"(?:index|scalar)\.\w+\s+(%[\w.]+)", d[1])
        nxt = None
        for cand in re.findall(r"%[\w.]+", d[1]):
            if cand != cur:
                nxt = cand
                break
        cur = nxt
    return chain


def main():
    sha = sha256_file(PROGRAM)
    if sha != EXPECTED_SHA:
        print("census: FATAL input sha mismatch: %s != %s" % (sha, EXPECTED_SHA))
        return 2
    lines = PROGRAM.read_text().split("\n")
    n = len(lines)
    defs = parse_defs(lines)
    by_name = {name: (kind, a, b) for kind, name, a, b in defs}

    template_rodata = sum(1 for l in lines
                          if re.match(r"^(template\.def|global\.rodata\.def)\b", l))
    kinds_pre = {}
    for k, _, _, _ in defs:
        kinds_pre[k] = kinds_pre.get(k, 0) + 1
    census = {
        "program": {"path": str(PROGRAM), "sha256": sha, "lines": n,
                    "trailing_newline": PROGRAM.read_text().endswith("\n")},
        "def_counts": {
            "def_style_lines_total": sum(1 for l in lines if re.match(r"^\w[\w.]*\.def\b", l)),
            "code_defs_parsed": len(defs),
            "templates_and_rodata": template_rodata,
            "kernel_func_defs": sum(1 for k, _, _, _ in defs if k in ("kernel", "func")),
            "by_kind": kinds_pre,
            "note": "MASTER-PLAN §3.3 claims '313 total defs; 13 change, 300 byte-identical'. "
                    "Measured def-style lines: %d (%d code defs + %d template/rodata). "
                    "No reading yields 313; the 13-change set is unaffected."
                    % (sum(1 for l in lines if re.match(r"^\w[\w.]*\.def\b", l)),
                       len(defs), template_rodata),
        },
    }
    kinds = {}
    for k, _, _, _ in defs:
        kinds[k] = kinds.get(k, 0) + 1
    census["def_counts"]["by_kind"] = kinds

    # ---- addressers ----
    addr = {}
    for aname in ("g_kv_offset", "g_kv_offset8", "g_kv_offset8s"):
        if aname in by_name:
            kind, a, b = by_name[aname]
            posb = None
            for li in range(a - 1, b):
                m = RE_CONST_OFFSET.match(lines[li])
                if m and m.group(1) == "%position_bytes":
                    posb = int(m.group(2))
            addr[aname] = {"def_line": a, "end_line": b, "position_bytes": posb}
    calls8, calls2 = [], []
    for li, line in enumerate(lines):
        m = RE_KV8_CALL.search(line)
        if m:
            caller = next((nm for k, nm, a, b in defs if a <= li + 1 <= b), "?")
            calls8.append({"caller": caller, "line": li + 1, "var": m.group(1)})
        m = RE_KV2_CALL.search(line)
        if m:
            caller = next((nm for k, nm, a, b in defs if a <= li + 1 <= b), "?")
            calls2.append({"caller": caller, "line": li + 1, "var": m.group(1)})
    addr["g_kv_offset8"]["calls"] = calls8
    addr["g_kv_offset"]["calls"] = calls2
    census["addressers"] = addr

    # ---- f8 defs ----
    f8_defs = []
    for kind, name, a, b in defs:
        if any("f8E4M3" in lines[li] for li in range(a - 1, b)):
            info = f8_regions(lines, a - 1, b)
            f8_defs.append({"name": name, "kind": kind, "def_line": a, "end_line": b,
                            **info})
    f8_defs.sort(key=lambda d: d["def_line"])
    census["f8_defs"] = f8_defs

    # ---- scale-relevant constants inside the 13 KV defs ----
    KV13 = ["g_ink_sconv1_dyn_kv_prep_store", "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv",
            "g_ink_attn_split", "g_ink_attn_split_span", "g_ink_attn_direct",
            "g16_ink_attn_split_listed", "g_ink_attention_flash2_ts2",
            "g_ink_attention_flash2_partial", "g_ink_attention_flash2_far",
            "g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2",
            "g_ink_attn_split_span_q4"]
    SCALE_VALUES = {1024, 2048, 4096, 16384, 32768, 64, 4352, 128, 256}
    scale_consts = {}
    for name in KV13:
        if name not in by_name:
            scale_consts[name] = {"error": "def not found"}
            continue
        kind, a, b = by_name[name]
        found = []
        for li in range(a - 1, b):
            m = RE_CONST_OFFSET.match(lines[li]) or RE_CONST_SCALAR.match(lines[li])
            if m and int(m.group(2)) in SCALE_VALUES:
                found.append({"var": m.group(1), "value": int(m.group(2)), "line": li + 1,
                              "text": lines[li].strip()})
        scale_consts[name] = found
    census["scale_constants"] = scale_consts

    # ---- inline page arithmetic in far/q1/q2/q4 ----
    inline = {}
    for name in ("g_ink_attention_flash2_far", "g_ink_attn_split_span_q1",
                 "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4"):
        kind, a, b = by_name[name]
        vmap = def_var_map(lines, a - 1, b)
        page_consts = [{"var": m.group(1), "line": li + 1, "value": int(m.group(2)),
                        "text": lines[li].strip()}
                       for li in range(a - 1, b)
                       if (m := RE_CONST_OFFSET.match(lines[li])) and int(m.group(2)) in (16384, 1024, 64)]
        views = []
        for li in range(a - 1, b):
            m = RE_ARENA_VIEW.search(lines[li])
            if m:
                views.append({"line": li + 1, "view_var": m.group(1) if "buffer.view" in lines[li] else None,
                              "offset_var": "%" + m.group(1), "shape": m.group(2),
                              "text": lines[li].strip(),
                              "provenance": chase(lines, vmap, "%" + m.group(1))})
        # raw view var extraction fix
        for v in views:
            mv = re.search(r"(%[\w.]+)\s*=\s*buffer\.view %arena\[%([\w.]+)\]", v["text"])
            v["view_var"] = mv.group(1) if mv else None
            v["offset_var"] = "%" + mv.group(2) if mv else None
        inline[name] = {"def_line": a, "end_line": b,
                        "calls_g_kv_offset8": sum(1 for c in calls8 if c["caller"] == name),
                        "page_geometry_constants": page_consts,
                        "arena_views": views}
    census["inline_page_arith"] = inline

    # ---- protected / guarded defs ----
    protected = {"swa_ring_f16": [], "drafter_g_dsp": [], "draft_arena_users": [],
                 "combine": [], "copy": [], "far_zero": [], "logits": [], "other_kv_f16_ring": []}
    for kind, name, a, b in defs:
        if name in KV13 or name in ("g_kv_offset", "g_kv_offset8", "g_kv_offset8s"):
            continue
        body_has_f8 = any("f8E4M3" in lines[li] for li in range(a - 1, b))
        body = "\n".join(lines[a - 1:b])
        if "swa" in name:
            protected["swa_ring_f16"].append(name)
        elif name.startswith("g_dsp_"):
            protected["drafter_g_dsp"].append(name)
        elif "@g_kv_offset(" in body:
            protected["draft_arena_users"].append(name)
        elif "combine" in name:
            protected["combine"].append(name)
        elif name.startswith("g_ink_copy_"):
            protected["copy"].append(name)
        elif "far_zero" in name:
            protected["far_zero"].append(name)
        elif "logits" in name:
            protected["logits"].append(name)
        elif body_has_f8:
            protected["other_kv_f16_ring"].append(name)
    census["protected_defs"] = protected

    # ---- plan claim verification (§3.1, §3.2) ----
    mismatches = []

    def claim(desc, actual, expected):
        ok = actual == expected
        if not ok:
            mismatches.append({"claim": desc, "expected": expected, "actual": actual})
        return {"claim": desc, "expected": expected, "actual": actual, "ok": ok}

    claims = []
    claims.append(claim("@g_kv_offset def lines", (by_name["g_kv_offset"][1], by_name["g_kv_offset"][2]), (10, 35)))
    claims.append(claim("@g_kv_offset8 def lines", (by_name["g_kv_offset8"][1], by_name["g_kv_offset8"][2]), (37, 62)))
    # Q4_K comment anchor: plan says L63-64; measured position recorded below.
    q4k_line = next((li + 1 for li in range(60, 70) if lines[li].startswith("// Q4_K")), None)
    claims.append({"claim": "Q4_K comment anchor after @g_kv_offset8",
                   "expected": "plan says L63-64", "actual": "L%d-%d" % (q4k_line, q4k_line + 1)
                   if q4k_line else None,
                   "ok": q4k_line in (63, 64),
                   "note": "plan off-by-one: L63 is blank; comment is at L%d-%d" % (q4k_line, q4k_line + 1)
                   if q4k_line not in (63, 64) else None})
    if q4k_line not in (63, 64):
        mismatches.append({"claim": "Q4_K comment at L63-64 (plan §3.1)",
                           "expected": (63, 64), "actual": (q4k_line, q4k_line + 1)})
    exp_calls8 = {
        "g_ink_attention_flash2_ts2": [1946, 1970],
        "g_ink_sconv1_dyn_kv_prep_store": [42330],
        "g_ink_kv_prep_store": [44332],
        "g_ink_attn_split": [44474],
        "g_ink_attn_direct": [44770],
        "g_ink_attn_split_span": [44969],
        "g_ink_attention_flash2_partial": [53120, 53143, 53167, 53913, 53936, 53960],
        "g16_ink_attn_split_listed": [55224],
        "g_ink_kv_prep_store_lv": [107197],
    }
    act_calls8 = {}
    for c in calls8:
        act_calls8.setdefault(c["caller"], []).append(c["line"])
    claims.append(claim("@g_kv_offset8 call sites by caller", act_calls8, exp_calls8))
    exp_calls2 = {"g_dsp_kv_store_paged": [58689], "g_dsp_attn_split_full": [59733]}
    act_calls2 = {}
    for c in calls2:
        act_calls2.setdefault(c["caller"], []).append(c["line"])
    claims.append(claim("@g_kv_offset call sites by caller", act_calls2, exp_calls2))

    # Plan convention (verified): body range end = line before the NEXT def starts.
    # Brace-matched closing '}' lines are reported alongside.
    exp_bodies = {
        "g_ink_sconv1_dyn_kv_prep_store": (42289, 42475),
        "g_ink_kv_prep_store": (44294, 44364),
        "g_ink_kv_prep_store_lv": (107153, 107228),
        "g_ink_attn_split": (44365, 44560),
        "g_ink_attn_split_span": (44819, 45272),
        "g_ink_attn_direct": (44703, 44818),
        "g16_ink_attn_split_listed": (55132, 55271),
        "g_ink_attention_flash2_ts2": (1622, 2445),
        "g_ink_attention_flash2_partial": (52802, 55131),
        "g_ink_attention_flash2_far": (1031, 1621),
        "g_ink_attn_split_span_q1": (45273, 45953),
        "g_ink_attn_split_span_q2": (45954, 47032),
        "g_ink_attn_split_span_q4": (47033, 48982),
    }
    act_bodies, brace_ends = {}, {}
    for idx, (kind, name, a, b) in enumerate(defs):
        if name in KV13:
            next_start = defs[idx + 1][2] if idx + 1 < len(defs) else None
            act_bodies[name] = (a, next_start - 1 if next_start else None)
            brace_ends[name] = b
    claims.append(claim("13 def body line ranges (plan convention: end = next def start - 1)",
                        act_bodies, exp_bodies))
    census["kv13_brace_close_lines"] = brace_ends

    exp_f8sites = {
        "g_ink_sconv1_dyn_kv_prep_store": {"K": (42399, 42401), "V": (42468, 42470)},
        "g_ink_kv_prep_store": {"K": (44344, 44346), "V": (44356, 44358)},
        "g_ink_kv_prep_store_lv": {"K": (107209, 107211), "V": (107221, 107223)},
        "g_ink_attn_split": {"NEAR": (44483, 44489), "FAR": (44521, 44527)},
        "g_ink_attn_split_span": {"A": (44981, 44987), "B": (45130, 45136)},
        "g_ink_attn_direct": {"K": (44771, 44777)},
        "g16_ink_attn_split_listed": {"K": (55225, 55231)},
        "g_ink_attention_flash2_ts2": {"p0": (1948, 1953), "p1": (1972, 1977)},
        "g_ink_attention_flash2_partial": {"p0": (53122, 53127), "p1": (53145, 53150),
                                           "p2": (53169, 53174), "p0_pt": (53915, 53920),
                                           "p1_pt": (53938, 53943), "p2_pt": (53962, 53967)},
        "g_ink_attention_flash2_far": {"prologue": (1301, 1306), "in-loop": (1429, 1434)},
    }
    for name, sites in exp_f8sites.items():
        actual = f8_regions(lines, by_name[name][1] - 1, by_name[name][2])
        regs = [(r["start"], r["end"]) for r in actual["regions"]]
        exp_ranges = sorted(sites.values())
        # plan ranges may be supersets of f8 lines (they include view/store lines);
        # verify each plan range contains only expected f8 lines and every f8 line
        # of the def falls inside some plan range.
        f8set = set(actual["f8_lines"])
        covered = set()
        ok = True
        for lo, hi in exp_ranges:
            for li in range(lo, hi + 1):
                if li in f8set:
                    covered.add(li)
        if covered != f8set:
            ok = False
            mismatches.append({"claim": "%s f8 site coverage" % name,
                               "expected": "every f8 line inside %s" % exp_ranges,
                               "actual": {"uncovered_f8_lines": sorted(f8set - covered),
                                          "f8_lines": sorted(f8set)}})
        claims.append({"claim": "%s f8 sites inside plan ranges" % name,
                       "expected": exp_ranges, "actual": {"f8_lines": sorted(f8set),
                       "regions": regs}, "ok": ok})

    # far prologue/in-loop + page constant anchors called out in §3.2 R7
    far_a, far_b = by_name["g_ink_attention_flash2_far"][1], by_name["g_ink_attention_flash2_far"][2]
    claims.append(claim("far %page_bytes = index.constant 16384 line",
                        [li + 1 for li in range(far_a - 1, far_b)
                         if "page_bytes = index.constant 16384" in lines[li]], [1145]))

    census["plan_verification"] = {"claims": claims, "mismatches": mismatches,
                                   "all_ok": not mismatches}

    out = HERE / "records" / "census.json"
    out.write_text(json.dumps(census, indent=1) + "\n")
    print("census written: %s" % out)
    print("defs: %d def-style lines (%d code defs + %d template/rodata), kernel/func %d, by kind %s"
          % (census["def_counts"]["def_style_lines_total"], census["def_counts"]["code_defs_parsed"],
             census["def_counts"]["templates_and_rodata"], census["def_counts"]["kernel_func_defs"],
             kinds_pre))
    print("f8 defs: %d" % len(f8_defs))
    for d in f8_defs:
        print("  %-40s L%d-%d  f8 sites %2d  regions %s"
              % (d["name"], d["def_line"], d["end_line"], d["f8_count"],
                 [(r["start"], r["end"]) for r in d["regions"]]))
    print("@g_kv_offset8: def L%d-%d pos_bytes=%s, %d calls" %
          (addr["g_kv_offset8"]["def_line"], addr["g_kv_offset8"]["end_line"],
           addr["g_kv_offset8"]["position_bytes"], len(calls8)))
    print("@g_kv_offset:  def L%d-%d pos_bytes=%s, %d calls" %
          (addr["g_kv_offset"]["def_line"], addr["g_kv_offset"]["end_line"],
           addr["g_kv_offset"]["position_bytes"], len(calls2)))
    print("plan claims: %d, mismatches: %d" % (len(claims), len(mismatches)))
    for m in mismatches:
        print("  MISMATCH: %s\n    expected: %s\n    actual:   %s"
              % (m["claim"], m["expected"], m["actual"]))
    return 2 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())