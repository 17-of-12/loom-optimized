#!/usr/bin/env python3
"""analyze.py <dispatches.json> — derive the decode/prefill tables of the casper
per-dispatch capture (casper-profwin-20261214). dispatches.json is paged out of
the opened IRPF bundle with mcp_http.py (capture_query dataset=dispatches)."""
import json, sys, statistics, collections

def fam(k):
    if ('attn' in k) or ('attention' in k): return 'attention'
    if 'moe' in k: return 'moe'
    if k.startswith(('g_mv_', 'g_gemm', 'g_head', 'g_quant', 'g_embed', 'g_token')): return 'dense/mv'
    if ('kv_' in k) or ('swa_' in k): return 'kv-store/commit'
    return 'norm/other'

def byfam(seg):
    t = collections.defaultdict(float); n = collections.Counter()
    for r in seg:
        f = fam(r['kernel']); t[f] += r['end'] - r['start']; n[f] += 1
    return t, n

def main(path):
    rows = json.load(open(path))
    out = {"records": len(rows), "first": rows[0]['start'], "last": rows[-1]['end']}
    anchors = [i for i, r in enumerate(rows) if r['kernel'] == 'g_head_select']
    out["head_select_anchors"] = len(anchors)
    dec0 = anchors[-9]            # first anchor of the final decode tail
    pre = rows[:dec0]
    tp, np_ = byfam(pre); tottp = sum(tp.values())
    out["startup_prefill"] = {"n": len(pre), "busy_s": tottp / 1e9,
                              "family_s": {f: tp[f] / 1e9 for f in tp},
                              "family_pct": {f: 100 * tp[f] / tottp for f in tp}}
    steps = []
    for k in range(len(anchors) - 8, len(anchors) - 1):
        a, b = anchors[k], anchors[k + 1]
        seg = rows[a:b]; busy = sum(r['end'] - r['start'] for r in seg)
        steps.append({"idx": a, "n": b - a, "span_ms": (rows[b]['start'] - rows[a]['start']) / 1e6,
                      "busy_ms": busy / 1e6, "span_s": (rows[b]['start'] - rows[a]['start']) / 1e9})
    out["decode_steps"] = steps
    # representative clean step: 80974:82956 (1,982 dispatches) and drafted 82956:85070
    for label, (a, b) in [("clean", (80974, 82956)), ("drafted", (82956, 85070))]:
        seg = rows[a:b]
        busy = sum(r['end'] - r['start'] for r in seg)
        d = collections.defaultdict(lambda: [0, 0.0])
        for r in seg:
            d[r['kernel']][0] += 1; d[r['kernel']][1] += r['end'] - r['start']
        tf, nf = byfam(seg)
        out[label] = {"n": len(seg), "kernels": len(d), "busy_ms": busy / 1e6,
                      "span_ms": (seg[-1]['end'] - seg[0]['start']) / 1e6,
                      "family_ms": {f: tf[f] / 1e6 for f in tf},
                      "family_pct": {f: 100 * tf[f] / busy for f in tf},
                      "top": [{"kernel": kk, "count": c, "ms": t / 1e6}
                              for kk, (c, t) in sorted(d.items(), key=lambda kv: -kv[1][1])[:30]]}
    import os
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'evidence', 'analysis.json'), 'w'), indent=1)
    print("records", out["records"], "startup+prefill busy_s", round(out["startup_prefill"]["busy_s"], 2))
    for s in steps: print("  step idx=%d n=%d span=%.1fms busy=%.1fms" % (s['idx'], s['n'], s['span_ms'], s['busy_ms']))
    for lab in ("clean", "drafted"):
        o = out[lab]
        print(lab, "n=%d busy=%.2fms span=%.2fms" % (o['n'], o['busy_ms'], o['span_ms']),
              {f: round(v, 1) for f, v in sorted(o['family_pct'].items(), key=lambda kv: -kv[1])})

if __name__ == "__main__":
    main(sys.argv[1])
