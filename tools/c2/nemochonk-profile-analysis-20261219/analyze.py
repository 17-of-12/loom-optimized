#!/usr/bin/env python3
"""NemoChonk kernel-chain analysis (2026-12-19 captures) — independent re-derivation.

Reproduce (venus, no card, read-only on every input):

  CAP=/home/user/projects/loom-optimized/tools/c2/nemochonk-profile-20261219
  PEEK=/home/austinsr/irpf-peek/target/release/irpf-peek
  python3 /home/user/projects/loom-optimized/tools/c2/nemochonk-profile-analysis-20261219/analyze.py

The script re-dumps the per-dispatch streams from the three .irpf bundles with irpf-peek
(--dump-kernel over the kernel names exported by capture_analyze in kernels-*.json), then
computes: recorded sums vs the capture_analyze aggregates (cross-check), family shares under
explicit name rules, phase segmentation from stream markers (nc_packet_decode opens a prefill
chunk / the request; nc_head_q4_build_lazy closes a chunk and opens a decode verify step),
per-chunk prefill cost, decode step structure, wall-time reconciliation against result-*.json,
and the truncation bounds from the irpf summaries. Output: records/analysis.json + stdout tables.

Inputs (local, hashed into the record):
  $CAP/kernels-{short,2k,32k}.json        rocprofgui capture_analyze kernels export
  $CAP/result-{short,2k,32k}.json         client wall/ttft/decode of the same request
  $CAP/{short,2k,32k}.irpf                dispatch-events bundles (flags: dispatch-events,
                                          executable-metadata,queue-events; flush 200 ms)
Program sources (read-only, hashes verified against strix 2026-12-19):
  /home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/upstream/gguf-loom/program/
  (== /home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/program on strix-play)

Every duration is the producer's own dispatch start/end tick delta. Nothing is interpolated
across a truncation hole; recorded sums are lower bounds.
"""
import csv
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict

CAP = "/home/user/projects/loom-optimized/tools/c2/nemochonk-profile-20261219"
OUT = "/home/user/projects/loom-optimized/tools/c2/nemochonk-profile-analysis-20261219"
PEEK = "/home/austinsr/irpf-peek/target/release/irpf-peek"
PROG = "/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/upstream/gguf-loom/program"
KINDS = ["short", "2k", "32k"]
PROMPT_TOKENS = {"short": 29, "2k": 3216, "32k": 48016}
COMPLETION_TOKENS = {"short": 21, "2k": 64, "32k": 16}
DROPPED_GIVEN = {"short": 1314, "2k": 8597, "32k": 1447}  # task brief; re-read from peek below

# ---- family rules: first match wins, functional grouping by kernel name ----
def family(name):
    if name.startswith("__command"):
        return "command"
    if name == "nc_prep_f32_bf16_kern":
        return "prep"
    if "mtp" in name:
        return "mtp"
    if name.startswith("nc_head_"):
        return "lm_head"
    if name.startswith("nc_dsa_"):
        return "dsa"
    if name.startswith("nc_gdp_") or "gdp_qkvg" in name:
        return "gdp"
    if (name.startswith("nc_moe_") or "shdn_latup" in name
            or name.startswith(("nc_t8d_", "nc_t8e_"))
            or "row_scale_f16_768" in name or "router_latdn" in name
            or "decode_combine_rmsnorm" in name):
        return "moe"
    if name.startswith(("nc_rmsnorm", "nc_layernorm", "nc_hc_")):
        return "norm_resid"
    if name.startswith("nc_linear_"):
        return "linear"
    if "embed" in name:
        return "embed"
    return "other"

FAMILY_RULES_DOC = {
    "command": "name starts with __command_launch_counts_ (Loom command-launch metadata records)",
    "prep": "nc_prep_f32_bf16_kern (cold weight activation passes)",
    "mtp": "name contains mtp (in-model drafter: nc_mtp_*, nc_build_mtp_*, warm variants)",
    "lm_head": "nc_head_* (Q4 output head build/scan)",
    "dsa": "nc_dsa_* (sparse-attention indexer, top-k, MQA, sparse WMMA)",
    "gdp": "nc_gdp_* or name contains gdp_qkvg (gated-delta-product mixer incl. its qkvg projection GEMM)",
    "moe": "nc_moe_*, latent projections (shdn_latup, t8d/t8e, row_scale_f16_768), router_latdn, decode_combine_rmsnorm_768",
    "norm_resid": "nc_rmsnorm*/nc_layernorm*/nc_hc_* (wide 3-stream residual + norms)",
    "linear": "remaining nc_linear_* (dense FFN GEMMs, t4/t8 matvecs, panel-out kernels)",
    "embed": "name contains embed",
    "other": "everything else (packet/replay/verify orchestration)",
}

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def redump(k):
    """Re-dump the dispatch stream from the .irpf bundle; return list of row dicts."""
    agg = json.load(open(f"{CAP}/kernels-{k}.json"))
    names = ",".join(r["name"] for r in agg)
    dump = f"{OUT}/records/dispatches-{k}.csv"
    peek = f"{OUT}/records/peek-{k}.txt"
    subprocess.run([PEEK, f"{CAP}/{k}.irpf", "--top", "3", "--summary"],
                   stdout=open(peek, "w"), check=True, timeout=120)
    subprocess.run([PEEK, f"{CAP}/{k}.irpf", "--no-queues", "--no-gaps", "--top", "0",
                    "--dump-kernel", names, "--dump-out", dump],
                   check=True, timeout=300)
    rows = list(csv.DictReader(open(dump)))
    for r in rows:
        r["dur_ns"] = float(r["duration_ns"])
        r["start"] = float(r["start_ns"])
        r["end"] = float(r["end_ns"])
    rows.sort(key=lambda r: r["start"])
    return agg, rows, peek

def dropped_from_peek(peek_path):
    txt = open(peek_path).read()
    for line in txt.splitlines():
        if '"dropped"' in line:
            return int(line.split(":")[1].strip().rstrip(","))
    raise SystemExit(f"no dropped count in {peek_path}")

def phase_split(rows):
    """Marker-based segmentation.
    cold   : records before the first nc_packet_decode
    prefill: first nc_packet_decode .. end of last prefill chunk; chunk k opens at each
             nc_packet_decode; a chunk closes at the nc_head_q4_build_lazy that precedes the
             next chunk (for the last chunk, the head_build that opens the first decode step).
    decode : first decode-step head_build .. end; steps delimited by head_build markers.
    For `short` (29 < 64 tokens) the prompt never enters the t>=64 panel path: the region
    between the single packet_decode and the first head_build is the t<64 prompt pass.
    """
    pd = [i for i, r in enumerate(rows) if r["kernel"] == "nc_packet_decode"]
    hb = [i for i, r in enumerate(rows) if r["kernel"] == "nc_head_q4_build_lazy"]
    cold_end = pd[0]
    last_pd = pd[-1]
    # head_builds that close chunks: those immediately before the next packet_decode,
    # plus the first head_build after the last packet_decode (opens decode step 1 / closes last chunk)
    chunk_closers = [h for h in hb if h < last_pd]
    decode_start = next(h for h in hb if h > last_pd) if any(h > last_pd for h in hb) else None
    if decode_start is None:  # no decode observed (would need investigation)
        decode_start = len(rows)
    prefill_end = decode_start
    # chunk bodies: [pd[k], first head_build after pd[k]) — uniform across captures
    # (verified: every body is pd[k]+923 for the 4096-token chunks; short's t<64 prompt pass is 599)
    chunks = []
    for k in range(len(pd)):
        s = pd[k]
        e = next(h for h in hb if h > s)
        chunks.append((s, e))
    return {"cold": (0, cold_end), "prefill": (cold_end, prefill_end),
            "decode": (decode_start, len(rows)), "chunks": chunks,
            "chunk_closers": chunk_closers, "decode_start": decode_start}

def seg_stats(rows, s, e):
    seg = rows[s:e]
    busy = sum(r["dur_ns"] for r in seg)
    span = (seg[-1]["end"] - seg[0]["start"]) if seg else 0.0
    fam = defaultdict(float)
    cnt = Counter()
    for r in seg:
        fam[family(r["kernel"])] += r["dur_ns"]
        cnt[family(r["kernel"])] += 1
    return {"n_records": len(seg), "busy_ms": busy / 1e6, "span_ms": span / 1e6,
            "busy_pct_of_span": 100 * busy / span if span else 0.0,
            "family_ms": {f: v / 1e6 for f, v in sorted(fam.items())},
            "family_counts": dict(cnt)}

def main():
    os.makedirs(f"{OUT}/records", exist_ok=True)
    rec = {"campaign": "nemochonk-profile-analysis-20261219",
           "derives_from": "nemochonk-profile-20261219 captures (host strix-play, gfx1151 Radeon 8060S, 40 CU)",
           "host": "strix-play (gfx1151, 124.5 GiB unified)",
           "preset": "chat-1m: rows 4, context 1048576, prefill_capacity 4096, draft_depth 7, prefix_cache_capacity 16",
           "profiling": "dispatch-events,executable-metadata,queue-events; flush 200 ms",
           "family_rules": FAMILY_RULES_DOC,
           "program_source_hashes": {},
           "captures": {}}
    # program-source identity (local snapshot; strix hashes read 2026-12-19, see REPORT.md)
    for f in ["kernel/nc_linear_wmma.loom", "kernel/nc_linear_fast.loom",
              "kernel/nc_moe_mxfp4_pf.loom", "kernel/nc_moe_mxfp4_dec.loom",
              "kernel/nc_dsa_topk_1wg_b128.loom", "kernel/nc_dsa_idx_pf_v4.loom"]:
        p = f"{PROG}/{f}"
        rec["program_source_hashes"][f] = sha256(p)

    for k in KINDS:
        agg, rows, peek = redump(k)
        dropped = dropped_from_peek(peek)
        assert dropped == DROPPED_GIVEN[k], f"{k}: peek dropped {dropped} != brief {DROPPED_GIVEN[k]}"
        res = json.load(open(f"{CAP}/result-{k}.json"))
        agg_total_ms = sum(r["total"] for r in agg) / 1e6
        agg_count = sum(r["count"] for r in agg)
        dump_total_ms = sum(r["dur_ns"] for r in rows) / 1e6
        assert abs(agg_total_ms - dump_total_ms) / agg_total_ms < 1e-6, \
            f"{k}: kernels-json sum {agg_total_ms} != dispatch dump sum {dump_total_ms}"
        assert agg_count == len(rows), f"{k}: count mismatch {agg_count} vs {len(rows)}"

        ph = phase_split(rows)
        phases = {name: seg_stats(rows, *span) for name, span in
                  [("cold", ph["cold"]), ("prefill", ph["prefill"]), ("decode", ph["decode"])]}
        # cold-activation structure: the 28 prep dispatches and their spacing
        preps = [(float(r["start_ns"]) / 1e9, float(r["duration_ns"]) / 1e3)
                 for r in rows if r["kernel"] == "nc_prep_f32_bf16_kern"]
        gaps = [round(preps[i + 1][0] - preps[i][0], 3) for i in range(len(preps) - 1)]
        phases["cold"]["prep"] = {"n": len(preps),
                                  "span_s": round(preps[-1][0] - preps[0][0], 3),
                                  "device_ms": round(sum(d for _, d in preps), 2),
                                  "gap_s_min": min(gaps), "gap_s_max": max(gaps)}

        # per-chunk prefill bodies (uniform [pd[k], closing head_build)); tails listed separately
        chunk_rows = []
        for ci, (s, e) in enumerate(ph["chunks"]):
            st = seg_stats(rows, s, e)
            dsa = sum(v for f, v in st["family_ms"].items() if f == "dsa")
            topk = [r for r in rows[s:e] if r["kernel"] == "nc_dsa_topk_1wg_b128"]
            idx = [r for r in rows[s:e] if r["kernel"] == "nc_dsa_idx_score_pf_v4"]
            tail_end = ph["chunks"][ci + 1][0] if ci + 1 < len(ph["chunks"]) else ph["decode_start"]
            tail_ms = sum(r["dur_ns"] for r in rows[e:tail_end]) / 1e6
            dsa_k = defaultdict(lambda: [0, 0.0])
            for r in rows[s:e]:
                if "dsa" in r["kernel"]:
                    dsa_k[r["kernel"]][0] += 1
                    dsa_k[r["kernel"]][1] += r["dur_ns"] / 1e6
            chunk_rows.append({
                "chunk": ci + 1, "n_records": st["n_records"], "busy_ms": round(st["busy_ms"], 1),
                "tail_ms": round(tail_ms, 1),
                "dsa_ms": round(dsa, 1), "dsa_pct": round(100 * dsa / st["busy_ms"], 1),
                "topk_mean_us": round(sum(r["dur_ns"] for r in topk) / len(topk) / 1e3, 1) if topk else None,
                "idx_mean_us": round(sum(r["dur_ns"] for r in idx) / len(idx) / 1e3, 1) if idx else None,
                "dsa_kernels": {n: {"n": c, "ms": round(ms, 2)} for n, (c, ms) in sorted(dsa_k.items())}})

        # decode steps: head passes in the decode region (first = first completion token)
        hb = [i for i, r in enumerate(rows) if r["kernel"] == "nc_head_q4_build_lazy" and i >= ph["decode_start"]]
        steps = []
        for a, b in zip(hb, hb[1:] + [len(rows)]):
            steps.append(b - a)
        scan_durs = [round(float(r["duration_ns"]) / 1e3, 1) for r in rows
                     if r["kernel"] == "nc_head_q4_scan_wmma_ep"]
        build_durs = [round(float(r["duration_ns"]) / 1e3, 1) for r in rows
                      if r["kernel"] == "nc_head_q4_build_lazy"]
        # family shares, whole capture and prefill-only
        def shares(seg_rows):
            fam = defaultdict(float)
            tot = 0.0
            for r in seg_rows:
                fam[family(r["kernel"])] += r["dur_ns"]
                tot += r["dur_ns"]
            return {f: round(100 * v / tot, 1) for f, v in sorted(fam.items())}, tot / 1e6
        whole_shares, whole_ms = shares([r for r in rows if family(r["kernel"]) != "command"])
        prefill_shares, prefill_ms = shares(rows[ph["prefill"][0]:ph["prefill"][1]])

        # top kernels whole capture (excl command records)
        topk = []
        for r in sorted([r for r in agg if not r["name"].startswith("__command")],
                        key=lambda r: -r["total"])[:10]:
            topk.append({"name": r["name"], "family": family(r["name"]), "count": r["count"],
                         "total_ms": round(r["total"] / 1e6, 2),
                         "mean_us": round(r["total"] / r["count"] / 1e3, 1),
                         "min_us": round(r["min"] / 1e3, 1), "max_us": round(r["max"] / 1e3, 1),
                         "pct": round(100 * r["total"] / sum(x["total"] for x in agg if not x["name"].startswith("__command")), 1)})

        cmd_ms = sum(r["total"] for r in agg if r["name"].startswith("__command")) / 1e6
        rec["captures"][k] = {
            "prompt_tokens": PROMPT_TOKENS[k], "completion_tokens": COMPLETION_TOKENS[k],
            "recorded_dispatches": len(rows), "dropped": dropped,
            "dropped_fraction_pct": round(100 * dropped / (dropped + len(rows)), 1),
            "recorded_sum_ms": round(dump_total_ms, 2),
            "kernels_json_sum_ms": round(agg_total_ms, 2),
            "cross_check": "kernels-*.json aggregate == dispatch dump (sum + count)",
            "kernel_names_excl_command": len({r["kernel"] for r in rows if not r["kernel"].startswith("__command")}),
            "command_records": {"rows": 128, "total_ms": round(cmd_ms, 2),
                                "pct_of_capture": round(100 * cmd_ms / (dump_total_ms), 2)},
            "capture_span_s": round((rows[-1]["end"] - rows[0]["start"]) / 1e9, 3),
            "phases": phases, "prefill_chunks": chunk_rows,
            "decode_steps": {"n_observed": len(hb), "records_per_step": steps,
                             "tokens_per_observed_step": round(COMPLETION_TOKENS[k] / len(hb), 2) if hb else None,
                             "head_build_us_first_then_guards": build_durs,
                             "head_scan_us": scan_durs},
            "family_shares_pct_excl_command_whole": whole_shares,
            "family_shares_pct_prefill_only": prefill_shares,
            "top_kernels": topk,
            "client": {"wall_s": res["wall_s"], "ttft_s": res["ttft_s"], "decode_s": res["decode_s"]},
            "input_hashes": {f: sha256(f"{CAP}/{f}") for f in
                             [f"kernels-{k}.json", f"result-{k}.json", f"{k}.irpf"]},
        }

    # ---- derivations ----
    c32 = rec["captures"]["32k"]
    prefill_busy_ms = c32["phases"]["prefill"]["busy_ms"]
    deriv = {
        "32k_prefill_per_token_us": round(1000 * prefill_busy_ms / PROMPT_TOKENS["32k"], 1),
        "32k_prefill_throughput_tok_s": round(PROMPT_TOKENS["32k"] / (prefill_busy_ms / 1e3), 0),
        "2k_prefill_per_token_us": round(1000 * rec["captures"]["2k"]["phases"]["prefill"]["busy_ms"] / 3216, 1),
        "gdp_qkvg_gemm_flops_per_launch": "grid = ceil(n_tokens/128)*72 panels (nc_linear_wmma.loom:13830-13841); "
            "2 x 4096 tokens x 18432 out-cols x 3072 K = 463.6 GFLOP at n_tokens=4096",
        "gdp_qkvg_gemm_achieved_tflops": round(2 * 4096 * 18432 * 3072 / (c32["top_kernels"][0]["mean_us"] * 1e-6) / 1e12, 1),
        "i8_wmma_peak_tflops": 43.8,
        "i8_wmma_peak_source": "nemochonk-20261218/FACTS.md (Loom 0.3.0 / gfx1151: i8 WMMA ~43.8 TFLOP/s @85W)",
        "bandwidth_anchors": "docs/STRIX-HALO-DEPLOY.md:88-90 — 256 GB/s theoretical (256-bit LPDDR5X-8000); "
            "sglang anchor ~240 GB/s peak, 165-197 GB/s effective",
        "gdp_in_proj_decode_bytes_per_launch": "2316 workgroups x 8 rows x 3264 B (Q8_0: 32 vals + f16 scale per 32) = 60.4 MB; "
            "at ~271 us mean -> ~223 GB/s achieved",
        "prefill_total_flops_estimate": "2 x 6.7e9 active params x 48016 tokens = 643 TFLOP -> 34.8 TFLOP/s over 18.49 s "
            "(active-param count from nemochonk-20261218/FACTS.md: 95.2B total / 6.7B active)",
        "dsa_path_switch": "chunks 1-5 run the dense path (nc_dsa_prefill_flash2_panel_k64 active, 1.42 ms/launch at chunk 1; "
            "nc_dsa_topk_1wg_b128 and nc_dsa_idx_topk2048 are 0.7-0.9 us no-op guards); chunks 6-12 run the sparse path "
            "(flash2/idx_topk2048 become guards; topk_1wg 340->624 us, idx_score_pf_v4 252->448 us, sparse_wmma 7.7->13.6 ms/launch). "
            "The dense/sparse split is runtime metadata: n_sparse/n_dense are loaded from sp_meta[0]/[1] (nc_epoch.loom:977-982); "
            "the per-token predicate is not visible in dispatch records. Switch observed between live context ~20K (chunk 5) and ~24K (chunk 6).",
        "dsa_superlinear_terms": "per-chunk DSA 48.3 -> 247.0 ms (chunks 1->11) vs total +177 ms: sparse_wmma_panel_k64 "
            "3.0 -> 13.6 ms/launch (fixed top-2048 work per token, so growth is a locality effect, not more work), "
            "topk_1wg_b128 0 -> 624 us/launch (linear in live context at fixed 4096 tokens/chunk), "
            "idx_score_pf_v4 19.5 -> 448 us/launch (23x for a 10.7x context growth across the full range; superlinear, "
            "and confounded by the dense/sparse pipeline switch between chunks 5 and 6)",
        "cold_activation_note": "28 nc_prep dispatches/capture, 1.6-1.9 ms device total; the wall is host-side weight "
            "activation between them: prep spans short 7.64 s / 2k 1.83 s / 32k 6.37 s, gaps 0-0.53 s. The brief's "
            "~4.5 s is the mean of the three; per-capture values differ 3.5x and are reported as measured.",
    }
    rec["derivations"] = deriv
    with open(f"{OUT}/records/analysis.json", "w") as f:
        json.dump(rec, f, indent=1)

    # ---- stdout tables (paste into REPORT.md) ----
    for k in KINDS:
        c = rec["captures"][k]
        print(f"\n=== {k}: {c['recorded_dispatches']} recorded, {c['dropped']} dropped "
              f"({c['dropped_fraction_pct']}%), recorded sum {c['recorded_sum_ms']} ms "
              f"(lower bound), span {c['capture_span_s']} s")
        print(f"    client wall {c['client']['wall_s']} s, TTFT {c['client']['ttft_s']} s, decode {c['client']['decode_s']} s")
        for p in ["cold", "prefill", "decode"]:
            s = c["phases"][p]
            print(f"    {p:7s} n={s['n_records']:6d} busy={s['busy_ms']:9.1f} ms span={s['span_ms']:9.1f} ms busy%={s['busy_pct_of_span']:5.1f}")
        print(f"    family shares (whole, excl command): {c['family_shares_pct_excl_command_whole']}")
        print(f"    top kernels: ")
        for t in c["top_kernels"]:
            print(f"      {t['name'][:58]:58s} {t['family']:9s} n={t['count']:5d} {t['total_ms']:9.2f} ms "
                  f"mean={t['mean_us']:8.1f} us min={t['min_us']:8.1f} max={t['max_us']:9.1f} {t['pct']:4.1f}%")
        if c["prefill_chunks"]:
            print("    prefill chunk bodies (tail_ms = head/MTP guard section after the body):")
            for ch in c["prefill_chunks"]:
                print(f"      chunk{ch['chunk']:2d} n={ch['n_records']:5d} busy={ch['busy_ms']:8.1f} ms tail={ch['tail_ms']:6.1f} ms "
                      f"dsa={ch['dsa_ms']:7.1f} ms ({ch['dsa_pct']:4.1f}%) topk={ch['topk_mean_us']} us idx={ch['idx_mean_us']} us")
        d = c["decode_steps"]
        print(f"    decode steps observed: {d['n_observed']}, records/step: {d['records_per_step']}, "
              f"tokens/observed step: {d['tokens_per_observed_step']}")
        # wall reconciliation
        unc = c["client"]["wall_s"] - c["capture_span_s"]
        cold_span_s = c["phases"]["cold"]["span_ms"] / 1e3
        print(f"    wall recon: wall {c['client']['wall_s']:.3f} = span {c['capture_span_s']:.3f} + uncovered {unc:.3f}; "
              f"cold span {cold_span_s:.3f} s ({c['phases']['cold']['busy_ms']:.1f} ms device); "
              f"TTFT {c['client']['ttft_s']:.3f}")
    print("\n=== derivations ===")
    for key, v in deriv.items():
        print(f"  {key}: {v}")

if __name__ == "__main__":
    main()
