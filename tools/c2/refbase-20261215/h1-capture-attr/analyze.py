#!/usr/bin/env python3
"""analyze.py <dispatches.json> --sha <sha256> — H1: dispatch attribution of the reference
R9700 capture ref-step.irpf (refwin-20261214, reference program 540ca170, casper GPU 1).

Input format is the one tools/c2/casper-profwin-20261214/analyze.py consumes: a JSON list of
{kernel, start, end, grid, ...} records in ns, paged out of the opened IRPF bundle by
pager.py (this directory).

The prior lane's one-function classifier is NOT reused: its rules key on substrings that only
exist in *our* kernel names ('moe', 'g_mv_', 'g_gemm', 'g_head', 'kv_', 'swa_'). The reference
exports a different name space (inkling_attn_*, inkling_experts_*, inkling_ctrl_*, ...), so
FAMILIES maps every observed kernel name explicitly and the mapping is printed. Two bucket
sets are produced: the detailed reference families, and a prior-parity bucket set
(attention / moe / dense-mv / norm-other / kv-store-commit) so the tables sit side by side
with the casper-profwin numbers.

Output: evidence/analysis.json + every table printed as markdown.
"""
import collections
import json
import os
import re
import statistics
import sys

BUNDLE = "ref-step.irpf"

# --------------------------------------------------------------------------- families
# Detailed reference families, keyed by exact kernel name. All 35 names present in this
# capture are listed, plus the four names the program exports that never ran in this window
# (marked in the comment) so the map covers the exported kernel set too.
FAMILIES = {
    # attention
    "inkling_attn_prep": "attention",
    "inkling_attn_tile": "attention",
    "inkling_attn_post": "attention",
    "inkling_gemv_attn_group": "attention",        # grouped KV-read gemv of the attention block
    "inkling_attn_conv_commit": "attention",       # exported, no records in this capture
    "inkling_attn_kv_append": "attention",         # exported, no records in this capture
    "inkling_attn_merge": "attention",             # exported, no records in this capture
    # moe — experts
    "inkling_experts_gate_up": "moe-experts",
    "inkling_experts_gate_up_wmma": "moe-experts",
    "inkling_experts_gate_up_w64": "moe-experts",  # exported, no records in this capture
    "inkling_experts_down": "moe-experts",
    "inkling_experts_down_wmma": "moe-experts",
    "inkling_experts_down_w64": "moe-experts",     # exported, no records in this capture
    "inkling_experts_combine": "moe-experts",
    "inkling_experts_routes": "moe-experts",
    # moe — router
    "inkling_router_logits": "moe-router",
    "inkling_router_decode": "moe-router",
    "inkling_router_select": "moe-router",
    # dense (non-MoE) matmul
    "inkling_gemm_q8_0": "dense-matmul",
    "inkling_gemm_bf16": "dense-matmul",
    "inkling_gemv_q8_0": "dense-matmul",
    "inkling_gemv_split": "dense-matmul",          # exported, no records in this capture
    # loop controller / conv-residual / state mixing
    "inkling_ctrl_apply": "loop-ctrl",
    "inkling_ctrl_apply_z": "loop-ctrl",
    "inkling_ctrl_down": "loop-ctrl",
    "inkling_ctrl_down_msg": "loop-ctrl",
    "inkling_ctrl_z": "loop-ctrl",
    "inkling_mix_norm": "mix-conv",                # exported, no records in this capture
    "inkling_mix_states": "mix-conv",
    "inkling_conv_res": "mix-conv",
    "inkling_conv_res_combine": "mix-conv",
    "inkling_conv_commit": "kv-commit",
    # rms norm / lm head / sampling / embedding / program prologue
    "inkling_rms_norm": "norm",
    "inkling_rms_norm_cols": "norm",
    "inkling_head_norm": "head-sample-embed",
    "inkling_head_select": "head-sample-embed",
    "inkling_sample_stats": "head-sample-embed",
    "inkling_sample_rows": "head-sample-embed",
    "inkling_sample_draw": "head-sample-embed",
    "inkling_embed_q8_0": "head-sample-embed",
    "inkling_prep_spans": "prologue",
    "inkling_fork_state": "prologue",
}

# The same families expressed in the five buckets the prior lane's classifier produces
# (tools/c2/casper-profwin-20261214/analyze.py: attention / moe / dense-mv / norm-other /
# kv-store-commit), so the two captures can be compared. Deviations from a literal re-run of
# the old rules are documented in REPORT.md.
PRIOR = {
    "attention": "attention",            # old rule: 'attn' in name -> attention
    "moe-experts": "moe",                # old rule: 'moe' in name -> moe (no ref name has it)
    "moe-router": "moe",                 # ours/g_ink_moe_topk -> moe
    "dense-matmul": "dense/mv",          # old rule: g_mv_/g_gemm/g_head/g_quant -> dense/mv
    "head-sample-embed": "dense/mv",     # g_head_mv_t4_q8_p40 -> dense/mv; sample/embed -> there too
    "loop-ctrl": "norm/other",           # g_ink_ctrl_apply -> norm/other
    "mix-conv": "norm/other",            # g_ink_mix2..5, g_ink_sconv_* -> norm/other
    "kv-commit": "kv-store/commit",      # g_ink_kv_prep_store_swa_ring -> kv-store/commit
    "norm": "norm/other",                # g_ink_rms_norm_q8 -> norm/other
    "prologue": "norm/other",            # g_token_info -> norm/other
}


def fam(k):
    return FAMILIES.get(k, "UNCLASSIFIED")


def prior_bucket(k):
    return PRIOR.get(FAMILIES.get(k, "UNCLASSIFIED"), "UNCLASSIFIED")


def by_family(seg, key=fam):
    t = collections.defaultdict(int)
    n = collections.Counter()
    for r in seg:
        t[key(r["kernel"])] += int(r["end"] - r["start"])
        n[key(r["kernel"])] += 1
    return t, n


def table(rows_md, header):
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|"]
    lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows_md]
    return "\n".join(lines)


def per_kernel(seg, k=None):
    d = collections.defaultdict(lambda: [0, 0])
    for r in seg:
        d[r["kernel"]][0] += 1
        d[r["kernel"]][1] += int(r["end"] - r["start"])
    items = sorted(d.items(), key=lambda kv: -kv[1][1])
    if k is not None:
        items = items[:k]
    return [{"kernel": kk, "launches": c, "busy_ms": round(t / 1e6, 4),
             "us_per_call": round(t / c / 1e3, 3), "family": fam(kk)} for kk, (c, t) in items]


def fam_tables(seg):
    """(detailed-family markdown, prior-parity markdown, dicts for the JSON)."""
    t, n = by_family(seg)
    tot = sum(t.values())
    md = table([(f, round(t[f] / 1e6, 3), round(100.0 * t[f] / tot, 2), n[f])
                for f in sorted(t, key=lambda f: -t[f])], ["family", "busy ms", "%", "launches"])
    t2, n2 = by_family(seg, key=prior_bucket)
    tot2 = sum(t2.values())
    md2 = table([(b, round(t2[b] / 1e6, 3), round(100.0 * t2[b] / tot2, 2), n2[b])
                 for b in sorted(t2, key=lambda b: -t2[b])],
                ["prior-parity bucket", "busy ms", "%", "launches"])
    d = {"family_ms": {f: round(t[f] / 1e6, 3) for f in t},
         "family_pct": {f: round(100.0 * t[f] / tot, 2) for f in t},
         "family_launches": dict(n),
         "prior_bucket_ms": {b: round(t2[b] / 1e6, 3) for b in t2},
         "prior_bucket_pct": {b: round(100.0 * t2[b] / tot2, 2) for b in t2},
         "prior_bucket_launches": dict(n2)}
    return md, md2, d


# --------------------------------------------------------------------------- programs
ANCHOR = "inkling_embed_q8_0"   # exactly one per executed program (== prep_spans/fork_state)
HOLE_NS = 1_000_000             # a >1 ms hole between two launches of one program = lost records


def programs_of(rows):
    """Segment the stream into program instances (forward passes).

    Every forward pass of the reference program starts with prep_spans + fork_state +
    embed_q8_0 and then launches the fixed body of that program, so the embed anchor set gives
    exact boundaries. Each block is labelled
      shape    'prefill' (gemm/gemm_bf16/wmma body, multi-token) | 'decode' (gemv body)
      variant  (shape, embed grid) — the embed/rms_norm grid is proportional to the number of
               activation rows the launch covers, so it identifies the program variant
      n        retained launches; canonical_n  the launch count of the intact instances of
               that variant; missing_n = canonical_n - n (lost records inside this program)
      intact   no >1 ms hole between two consecutive launches
    """
    anch = [i for i, r in enumerate(rows) if r["kernel"] == ANCHOR]
    raw = []
    for k, a in enumerate(anch):
        b = anch[k + 1] if k + 1 < len(anch) else len(rows)
        seg = rows[a:b]
        names = set(r["kernel"] for r in seg)
        if "inkling_gemm_q8_0" in names:
            shape = "prefill"
        elif "inkling_gemv_attn_group" in names:
            shape = "decode"
        else:
            shape = "fragment"
        gaps = [int(seg[i + 1]["start"] - seg[i]["end"]) for i in range(len(seg) - 1)]
        raw.append({"a": a, "b": b, "n": b - a, "shape": shape, "grid": seg[0]["grid"],
                    "start": seg[0]["start"], "end": seg[-1]["end"],
                    "busy_ns": int(sum(r["end"] - r["start"] for r in seg)),
                    "maxgap_ns": max(gaps) if gaps else 0,
                    "intact": (max(gaps) if gaps else 0) < HOLE_NS,
                    "head": int("inkling_head_select" in names),
                    "kernels": len(names)})
    # canonical launch count of a variant = the modal launch count of its INTACT instances
    canon = {}
    for p in raw:
        if p["intact"]:
            c = collections.Counter(x["n"] for x in raw
                                    if (x["shape"], x["grid"]) == (p["shape"], p["grid"]) and x["intact"])
            canon[(p["shape"], p["grid"])] = c.most_common(1)[0][0]
    for p in raw:
        # a variant seen only in holey form takes the largest instance as its canonical size
        key = (p["shape"], p["grid"])
        p["canonical_n"] = canon.get(key, max(x["n"] for x in raw if (x["shape"], x["grid"]) == key))
        p["missing_n"] = max(0, p["canonical_n"] - p["n"])
    return raw, anch


def main(path, sha=None):
    rows = json.load(open(path))
    here = os.path.dirname(os.path.abspath(path))
    openpath = os.path.join(here, "evidence", "open.json")
    reader = json.load(open(openpath)) if os.path.exists(openpath) else {}
    dropped = None
    for w in reader.get("warnings", []):
        m = re.search(r"dropped (\d+) record", w)
        if m:
            dropped = int(m.group(1))
    total_busy = sum(int(r["end"] - r["start"]) for r in rows)
    out = {"capture": {"dir": "tools/c2/refbase-20261215/h1-capture-attr",
                       "bundle": BUNDLE, "sha256": sha or "",
                       "bytes": os.path.getsize(os.path.join(here, BUNDLE)) if os.path.exists(
                           os.path.join(here, BUNDLE)) else None,
                       "reader": {"tool": "ROCprofGUI MCP (http 127.0.0.1:8765/mcp) via mcp_http.py",
                                  "capture_id": reader.get("id"), "format": reader.get("format"),
                                  "declared_dispatches": reader.get("dispatches"),
                                  "records_paged": len(rows),
                                  "dropped_records_reported": dropped},
                       "span_s": round(rows[-1]["end"] / 1e9, 6),
                       "device_busy_s": round(total_busy / 1e9, 6),
                       "device_busy_pct_of_span": round(100.0 * total_busy / rows[-1]["end"], 2),
                       "idle_s": round((rows[-1]["end"] - total_busy) / 1e9, 6)}}
    print("# H1 — dispatch attribution of the reference R9700 capture (%s, sha256 %s)"
          % (BUNDLE, (sha or "?")[:16] + "..."))
    print("reader: capture id %s, %s, %s format; %d records paged%s; span %.3f s, device busy "
          "%.3f s (%.1f%%)\n"
          % (reader.get("id"), reader.get("name"), reader.get("format"), len(rows),
             (", %s records reported dropped (TRUNCATED)" % f"{dropped:,}") if dropped else "",
             rows[-1]["end"] / 1e9, total_busy / 1e9, 100.0 * total_busy / rows[-1]["end"]))

    # ---- kernel inventory + family map ----------------------------------------
    cnt = collections.Counter(r["kernel"] for r in rows)
    tot = collections.defaultdict(int)
    for r in rows:
        tot[r["kernel"]] += int(r["end"] - r["start"])
    out["unclassified_kernels"] = [k for k in cnt if k not in FAMILIES]
    grouped = collections.defaultdict(list)
    for k in cnt:
        grouped[fam(k)].append(k)
    print("## Kernel -> family mapping (%d distinct kernel names; %d exported names absent from "
          "this capture are still listed in the map)\n" % (len(cnt), len(FAMILIES) - len(cnt)))
    print(table([(f, ", ".join(sorted(v)), sum(cnt[k] for k in v), round(sum(tot[k] for k in v) / 1e6, 3),
                  PRIOR[f]) for f, v in sorted(grouped.items(),
                                               key=lambda kv: -sum(tot[k] for k in kv[1]))],
                ["family", "kernels", "launches", "busy ms", "prior-parity bucket"]) + "\n")
    out["family_map"] = {f: sorted(v) for f, v in grouped.items()}
    out["kernels"] = per_kernel(rows)

    # ---- program inventory -----------------------------------------------------
    progs, anch = programs_of(rows)
    byvar = collections.defaultdict(list)
    for p in progs:
        byvar[(p["shape"], p["grid"])].append(p)
    print("## Segmentation — %d program instances (%d embed anchors)\n" % (len(progs), len(anch)))
    prog_rows = []
    for (shape, grid), v in sorted(byvar.items(), key=lambda kv: -len(kv[1])):
        sizes = collections.Counter(x["n"] for x in v)
        prog_rows.append([shape, grid, len(v), sum(1 for x in v if x["intact"]),
                          ",".join(str(s) for s, _ in sorted(sizes.items(), key=lambda kv: -kv[1])[:3]),
                          round(statistics.median([x["busy_ns"] for x in v]) / 1e6, 3),
                          "%.0f-%.0f" % (min(x["start"] for x in v) / 1e6, max(x["start"] for x in v) / 1e6),
                          sum(x["missing_n"] for x in v),
                          max(x["kernels"] for x in v)])
    print(table(prog_rows, ["program", "embed/rms_norm grid", "instances", "intact",
                            "launch counts seen", "median busy ms", "window ms", "launches lost",
                            "distinct kernels"]) + "\n")
    out["programs"] = [{"shape": r[0], "grid": r[1], "instances": r[2], "intact": r[3],
                        "launch_counts_seen": r[4], "median_busy_ms": r[5], "window_ms": r[6],
                        "launches_lost": r[7], "distinct_kernels": r[8]} for r in prog_rows]

    # ---- row proxy (activation rows per program) --------------------------------
    # embed grid == rms_norm grid in every instance (checked below), and rms_norm normalises one
    # vector per activation row, so the grid is the program's row count. The reference launches
    # 256 workgroups per row: taking rows = grid/256, the captured prefill programs cover
    # 135,136 rows against the 133,560 prompt tokens the window measured (4 sessions x 33,390,
    # refwin-20261214/REPORT.md) — +1.2%, the surplus being the c4_steady prompts — and the
    # captured decode programs cover 5,654 rows against the 6,464 tokens measured (6,400
    # c4_steady + 64 x 4 max_new), 87%, which is exactly the reader's own retention rate. The
    # alternative reading (1,024 workgroups per row) would put 1,413 decode tokens in a window
    # that measured 6,464 (22%), i.e. it contradicts the capture's own completeness.
    def gridn(g):
        try:
            return int(g.split()[0])
        except ValueError:
            return None
    eq = sum(1 for p in progs if any(r["kernel"] == "inkling_rms_norm" and r["grid"] == p["grid"]
                                    for r in rows[p["a"]:p["b"]]))
    rows_by_shape = collections.defaultdict(int)
    for p in progs:
        g = gridn(p["grid"])
        if g:
            rows_by_shape[p["shape"]] += g // 256
    print("\n### Activation-row proxy\n")
    print("embed grid == rms_norm grid in %d/%d program instances; rows = grid/256 → %s\n"
          % (eq, len(progs), ", ".join("%s %s" % (s, f"{v:,}") for s, v in sorted(rows_by_shape.items()))))
    out["row_proxy"] = {"grid_rule": "rows = embed/rms_norm grid / 256 (see comment in analyze.py)",
                        "embed_eq_rmsnorm_instances": "%d/%d" % (eq, len(progs)),
                        "rows_by_shape": dict(rows_by_shape),
                        "expected_prompt_rows_4x33K": 4 * 33390,
                        "expected_decode_tokens_window": 4 * 400 * 4 + 4 * 16,
                        "note": "prefill rows 135,136 vs 133,560 measured prompt tokens (+1.2%); "
                                "decode rows 5,654 vs 6,464 measured tokens (87% = the reader's "
                                "retention rate)"}

    # ---- phases ----------------------------------------------------------------
    pref = [p for p in progs if p["shape"] == "prefill"]
    dec = [p for p in progs if p["shape"] == "decode"]
    p33 = [p for p in pref if p["grid"] == "524288 × 1 × 1"]
    a_end = min(p["start"] for p in p33)
    b_end = max(p["end"] for p in p33)
    phases = []
    for name, lo, hi in [("A  startup + c4_steady (4 streams x 400 tokens)", rows[0]["start"], a_end),
                         ("B  4x33K chunked prefill + its decode burst", a_end, b_end),
                         ("C  tail (post-prefill single-row decodes)", b_end, rows[-1]["end"])]:
        ps = [p for p in progs if lo <= p["start"] <= hi]
        busy = sum(p["busy_ns"] for p in ps)
        phases.append({"phase": name, "start_ms": round(lo / 1e6, 3), "end_ms": round(hi / 1e6, 3),
                       "wall_s": round((hi - lo) / 1e9, 6), "programs": len(ps),
                       "prefill_programs": sum(1 for p in ps if p["shape"] == "prefill"),
                       "decode_programs": sum(1 for p in ps if p["shape"] == "decode"),
                       "dispatches": sum(p["n"] for p in ps),
                       "busy_s": round(busy / 1e9, 6),
                       "busy_pct_of_wall": round(100.0 * busy / (hi - lo), 2) if hi > lo else 0.0})
    print("## Phases\n")
    print(table([(p["phase"], "%.3f s" % (p["start_ms"] / 1e3), "%.3f s" % (p["end_ms"] / 1e3),
                  p["programs"], "%d prefill / %d decode" % (p["prefill_programs"], p["decode_programs"]),
                  p["dispatches"], "%.3f" % p["busy_s"], "%.1f%%" % p["busy_pct_of_wall"])
                 for p in phases],
                ["phase", "start", "end", "programs", "shape mix", "dispatches", "device busy s",
                 "% of window"]) + "\n")
    out["phases"] = phases

    # ---- (a) prefill -----------------------------------------------------------
    pre_intact = [p for p in pref if p["intact"]]
    seg = [r for p in pre_intact for r in rows[p["a"]:p["b"]]]
    md1, md2, d = fam_tables(seg)
    print("## (a) Prefill family table — %d intact prefill programs (of %d), %d dispatches, "
          "%.3f s busy\n" % (len(pre_intact), len(pref), len(seg), sum(int(r["end"] - r["start"]) for r in seg) / 1e9))
    print(md1 + "\n\n" + md2 + "\n")
    print("### Top 15 prefill kernels\n")
    print(table([(r["kernel"], r["launches"], r["busy_ms"], r["us_per_call"], r["family"])
                 for r in per_kernel(seg, 15)], ["kernel", "launches", "busy ms", "us/call", "family"]) + "\n")
    out["prefill"] = dict(d)
    out["prefill"].update({"programs_intact": len(pre_intact), "programs_total": len(pref),
                           "dispatches": len(seg),
                           "busy_s": round(sum(int(r["end"] - r["start"]) for r in seg) / 1e9, 6),
                           "top15": per_kernel(seg, 15)})
    for label, sel in [("A_startup_c4_steady", [p for p in pre_intact if p["start"] < a_end]),
                       ("B_4x33K", [p for p in pre_intact if p["start"] >= a_end])]:
        s = [r for p in sel for r in rows[p["a"]:p["b"]]]
        out["prefill"]["by_phase"] = out["prefill"].get("by_phase", {})
        out["prefill"]["by_phase"][label] = {
            "programs": len(sel), "dispatches": len(s),
            "busy_s": round(sum(int(r["end"] - r["start"]) for r in s) / 1e9, 6),
            "families": fam_tables(s)[2] if s else {}}

    # ---- (b) decode steps ------------------------------------------------------
    print("## (b) Decode steps\n")
    dg = collections.defaultdict(list)
    for p in dec:
        dg[(p["shape"], p["grid"], p["n"])].append(p)
    rows_md = []
    for (shape, grid, n), v in sorted(dg.items(), key=lambda kv: -len(kv[1])):
        b = [x["busy_ns"] for x in v]
        sp = [x["end"] - x["start"] for x in v]
        rows_md.append([n, grid, len(v), sum(1 for x in v if x["intact"]),
                        round(min(b) / 1e6, 3), round(statistics.median(b) / 1e6, 3),
                        round(max(b) / 1e6, 3), round(statistics.median(sp) / 1e6, 3),
                        max(x["kernels"] for x in v)])
    print(table(rows_md, ["launches", "embed/rms grid", "instances", "intact", "min busy ms",
                          "median busy ms", "max busy ms", "median span ms", "distinct kernels"]) + "\n")
    out["decode_shapes"] = [{"launches": r[0], "grid": r[1], "instances": r[2], "intact": r[3],
                             "min_busy_ms": r[4], "median_busy_ms": r[5], "max_busy_ms": r[6],
                             "median_span_ms": r[7], "distinct_kernels": r[8]} for r in rows_md]

    # representative: the 4x33K-context decode burst (the first tokens of the 4x33K sessions),
    # median device busy of its intact 882-launch instances.
    burst = [p for p in dec if p["start"] > a_end and p["intact"]]
    burst.sort(key=lambda p: -p["n"])
    nmax = burst[0]["n"]
    burst = [p for p in burst if p["n"] == nmax]
    rep = burst[len(burst) // 2]
    seg = rows[rep["a"]:rep["b"]]
    gaps = [int(seg[i + 1]["start"] - seg[i]["end"]) for i in range(len(seg) - 1)]
    md1, md2, d = fam_tables(seg)
    print("### Representative decode step — %d launches, start %.3f ms (the 4x33K decode burst), "
          "median of its %d-instance group\n" % (rep["n"], rep["start"] / 1e6, len(burst)))
    print("launches %d · distinct kernels %d · device busy %.3f ms · span %.3f ms (%.1f%% busy) · "
          "median gap %s ns · max gap %s ns\n"
          % (len(seg), rep["kernels"], rep["busy_ns"] / 1e6, (rep["end"] - rep["start"]) / 1e6,
             100.0 * rep["busy_ns"] / (rep["end"] - rep["start"]),
             f"{int(statistics.median(gaps)):,}", f"{max(gaps):,}"))
    print(md1 + "\n\n" + md2 + "\n")
    print("### Top 15 kernels of the representative decode step\n")
    print(table([(r["kernel"], r["launches"], r["busy_ms"], r["us_per_call"], r["family"])
                 for r in per_kernel(seg, 15)], ["kernel", "launches", "busy ms", "us/call", "family"]) + "\n")
    out["rep_decode_step"] = dict(d, idx=[rep["a"], rep["b"]], start_ms=round(rep["start"] / 1e6, 3),
                                  launches=len(seg), distinct_kernels=rep["kernels"],
                                  busy_ms=round(rep["busy_ns"] / 1e6, 3),
                                  span_ms=round((rep["end"] - rep["start"]) / 1e6, 3),
                                  busy_pct_of_span=round(100.0 * rep["busy_ns"] / (rep["end"] - rep["start"]), 2),
                                  median_gap_ns=int(statistics.median(gaps)), max_gap_ns=max(gaps),
                                  top15=per_kernel(seg, 15), context="4x33K (33,390 tokens x 4 sessions)")

    # every other decode shape, compactly (the 1-row program and the truncated instances)
    out["other_decode_shapes"] = []
    for (shape, grid, n), v in sorted(dg.items(), key=lambda kv: -len(kv[1])):
        if (shape, grid, n) == (rep["shape"], rep["grid"], rep["n"]):
            continue
        best = sorted(v, key=lambda x: -x["n"])[0]
        s = rows[best["a"]:best["b"]]
        out["other_decode_shapes"].append({"launches": n, "grid": grid, "instances": len(v),
                                           "intact": sum(1 for x in v if x["intact"]),
                                           "sample_idx": [best["a"], best["b"]],
                                           "sample_start_ms": round(best["start"] / 1e6, 3),
                                           "sample_busy_ms": round(best["busy_ns"] / 1e6, 3),
                                           "distinct_kernels": best["kernels"],
                                           "top": per_kernel(s, 15)})
    o = out["other_decode_shapes"][0]
    print("### Second decode shape — %d launches / grid %s (%d instances, %d intact), sample idx "
          "%d:%d at %.3f ms, busy %.3f ms\n"
          % (o["launches"], o["grid"], o["instances"], o["intact"], o["sample_idx"][0],
             o["sample_idx"][1], o["sample_start_ms"], o["sample_busy_ms"]))
    print(table([(r["kernel"], r["launches"], r["busy_ms"], r["us_per_call"], r["family"])
                 for r in o["top"]], ["kernel", "launches", "busy ms", "us/call", "family"]) + "\n")

    # ---- (c) prefill wall vs device busy / TTFT --------------------------------
    out["ttft"] = {"reported_reference_ttft_s": {"three_sessions": 29.84, "fourth_session": 40.10},
                   "reported_source": "tools/c2/refwin-20261214/REPORT.md (same window)",
                   "phase_B_wall_s": phases[1]["wall_s"], "phase_B_busy_s": phases[1]["busy_s"],
                   "phase_B_busy_pct": phases[1]["busy_pct_of_wall"],
                   "phase_A_wall_s": phases[0]["wall_s"], "phase_A_busy_s": phases[0]["busy_s"],
                   "capture_span_s": out["capture"]["span_s"],
                   "capture_busy_s": out["capture"]["device_busy_s"],
                   "capture_idle_s": out["capture"]["idle_s"],
                   "capture_busy_pct": out["capture"]["device_busy_pct_of_span"]}
    print("## (c) TTFT / prefill wall vs device busy\n")
    print("capture span %.3f s · device busy %.3f s (%.1f%%) · idle %.3f s; phase B (the 4x33K "
          "prefill) wall %.3f s, busy %.3f s (%.1f%%); reported TTFT for the same window: 29.84 s "
          "(3 sessions) and 40.10 s (4th) — refwin-20261214/REPORT.md\n"
          % (out["capture"]["span_s"], out["capture"]["device_busy_s"],
             out["capture"]["device_busy_pct_of_span"], out["capture"]["idle_s"],
             out["ttft"]["phase_B_wall_s"], out["ttft"]["phase_B_busy_s"], out["ttft"]["phase_B_busy_pct"]))

    # ---- truncation accounting --------------------------------------------------
    # Two kinds of loss in a TRUNCATED ring capture:
    #  (1) holes INSIDE a program — recoverable: canonical launch count of the variant minus the
    #      launches actually retained (per-program detail in `programs` above).
    #  (2) whole programs lost between flushes — not localisable, but countable: the workloads
    #      dispatched a known number of programs (c4_steady: 4 runs x 400 batched 4-row steps =
    #      1,600; 4x33K: 16 batched 4-row steps + 66 batched prefill rounds; plus 6 single-row
    #      programs observed at the run boundaries and the 4th session's 16 solo steps).
    lost = sum(p["missing_n"] for p in progs)
    exp_decode = 4 * 400 + 16 + 6 + 16          # 1,638
    exp_prefill = 66 + 6                        # 4x33K rounds + the c4_steady prompt programs
    obs_decode = len(dec)
    obs_prefill = len(pref)
    miss_dec_progs = max(0, exp_decode - obs_decode)
    miss_pre_progs = max(0, exp_prefill - obs_prefill)
    canon_dec = max(x["n"] for x in byvar[("decode", "1024 × 1 × 1")])
    canon_pre = max(x["n"] for x in byvar[("prefill", "524288 × 1 × 1")])
    est_whole = miss_dec_progs * canon_dec + miss_pre_progs * canon_pre
    accounted = lost + est_whole
    out["truncation"] = {
        "reader_reported_dropped": dropped,
        "a_lost_inside_partial_programs": lost,
        "b_programs_missing_whole": {"expected_decode": exp_decode, "observed_decode": obs_decode,
                                     "expected_prefill": exp_prefill, "observed_prefill": obs_prefill,
                                     "missing_decode_programs": miss_dec_progs,
                                     "missing_prefill_programs": miss_pre_progs,
                                     "records": est_whole,
                                     "basis": "missing programs x canonical launch count of their "
                                              "variant (%d decode / %d prefill)" % (canon_dec, canon_pre)},
        "total_accounted": accounted,
        "pct_of_reported": round(100.0 * accounted / dropped, 1) if dropped else None,
        "per_variant": [{"shape": r[0], "grid": r[1], "instances": r[2],
                         "canonical_launches": max(x["n"] for x in byvar[(r[0], r[1])]),
                         "launches_lost": r[7]} for r in prog_rows]}
    print("## Truncation — where the %s dropped records went\n" % f"{dropped:,}")
    print(table([("(1) holes inside partially-retained programs", f"{lost:,}",
                  "%.1f%%" % (100.0 * lost / dropped), "measured per program, table above"),
                 ("(2) programs lost whole (between flushes)", f"{est_whole:,}",
                  "%.1f%%" % (100.0 * est_whole / dropped),
                  "%d decode + %d prefill programs x their canonical launch count" %
                  (miss_dec_progs, miss_pre_progs)),
                 ("accounted", f"{accounted:,}", "%.1f%%" % (100.0 * accounted / dropped), "")],
                ["loss class", "records", "% of reported", "basis"]) + "\n")
    return out


if __name__ == "__main__":
    sha = sys.argv[sys.argv.index("--sha") + 1] if "--sha" in sys.argv else None
    res = main(sys.argv[1], sha)
    dst = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "evidence", "analysis.json")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    json.dump(res, open(dst, "w"), indent=1)
    print("wrote", dst)
