#!/usr/bin/env python3
"""NemoChonk kernel-chain analysis — d7abdb56 capture (2026-12-20), independent re-derivation.

Reproduce (CPU host, no card, read-only on every input):

  python3 /home/user/projects/loom-optimized/tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/analyze.py

It re-dumps the per-dispatch streams from the three .irpf bundles of the d7abdb56 window with
`irpf-peek` (the documented off-card reader of the same profile-core the GUI/MCP use), then
computes: recorded sums vs the per-kernel aggregate (cross-check of the reader's two output
modes), family shares under the campaign's name rules, phase segmentation from stream markers
(nc_packet_decode opens a prefill chunk / the request; nc_head_q4_build_lazy closes a chunk and
opens a decode verify step), per-chunk prefill cost, decode step structure, wall-time
reconciliation against result-*.json, and the truncation bounds from the irpf summaries.
Output: records/analysis.json + records/dispatches-*.csv + records/kernels-*.json +
records/peek-*.txt + stdout tables.

Lineage: this is the d7abdb56 sibling of
tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/analyze.py (trap 47b: the 0f0e1e17
analysis is valid for the 0f0e1e17 artifact only). The family rules and the phase-segmentation
algorithm are that file's, unchanged, so the two bucket tables are comparable; everything that
was pinned to the old capture (prompt/completion token counts, dropped-record counts, the
command-record row count) is now read from this capture instead of hardcoded.

Inputs (local, hashed into the record):
  ../nemochonk-profile-d7abdb56-20261220/{short,2k,32k}.irpf     dispatch-events bundles
  ../nemochonk-profile-d7abdb56-20261220/result-{short,2k,32k}.json  client wall/ttft/decode
Program sources (read-only, hashed):
  ../nemochonk-d7abdb56-rebase-20261219/upstream/gguf-loom-d7abdb56/program/  (6 changed files;
  cross-checked against records/identity.json and against the hashes the window driver logged)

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

BASE = "/home/user/projects/loom-optimized/tools/c2"
CAP = f"{BASE}/nemochonk-profile-d7abdb56-20261220"
OUT = f"{BASE}/nemochonk-profile-analysis-d7abdb56-20261220"
PEEK = "/home/austinsr/irpf-peek/target/release/irpf-peek"
PROG = f"{BASE}/nemochonk-d7abdb56-rebase-20261219/upstream/gguf-loom-d7abdb56"  # keys in identity.json are program/... relative to this root
IDENTITY = f"{BASE}/nemochonk-d7abdb56-rebase-20261219/records/identity.json"
KINDS = ["short", "2k", "32k"]

# ---- family rules: first match wins (analyze.py 0f0e1e17, verbatim) ----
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

REVISION = "d7abdb56b95e6f542b46dfe6c354befefad24495"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def peek(k, args, out_path=None):
    """Run irpf-peek on the capture, return stdout, optionally also write it to out_path."""
    cmd = [PEEK, f"{CAP}/{k}.irpf"] + list(args)
    text = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=600).stdout
    if out_path:
        with open(out_path, "w") as fh:
            fh.write(text)
    return text


def aggregate_and_dump(k):
    """kernels-{k}.json (per-kernel aggregate, irpf-peek CSV mode) and
    dispatches-{k}.csv (per-dispatch rows, --dump-kernel mode) from the same bundle.
    The two irpf-peek output modes must agree on count and total duration; that is the
    cross-check the 0f0e1e17 analysis used between the rocprofgui export and the dump."""
    agg_csv = f"{OUT}/records/kernels-{k}.csv"
    peek(k, [agg_csv, "--top", "0", "--no-queues", "--no-gaps"])
    rows_agg = list(csv.DictReader(open(agg_csv)))
    entries = [{"name": r["kernel"], "count": int(r["dispatches"]),
                "total": round(float(r["total_ms"]) * 1e6, 1),
                "min": round(float(r["min_ms"]) * 1e6, 1),
                "max": round(float(r["max_ms"]) * 1e6, 1)} for r in rows_agg]
    entries.sort(key=lambda e: -e["total"])
    with open(f"{OUT}/records/kernels-{k}.json", "w") as f:
        json.dump(entries, f)
    dump = f"{OUT}/records/dispatches-{k}.csv"
    peek(k, ["--no-queues", "--no-gaps", "--top", "0",
             "--dump-kernel", ",".join(e["name"] for e in entries), "--dump-out", dump])
    rows = list(csv.DictReader(open(dump)))
    for r in rows:
        r["dur_ns"] = float(r["duration_ns"])
        r["start"] = float(r["start_ns"])
        r["end"] = float(r["end_ns"])
    rows.sort(key=lambda r: r["start"])
    agg_ms = sum(float(r["total_ms"]) for r in rows_agg)
    dump_ms = sum(r["dur_ns"] for r in rows) / 1e6
    agg_n = sum(int(r["dispatches"]) for r in rows_agg)
    if agg_n != len(rows):
        raise SystemExit(f"FAIL_CLOSED {k}: aggregate rows {agg_n} != dispatch dump rows {len(rows)}")
    if agg_ms == 0 or abs(agg_ms - dump_ms) / agg_ms > 1e-6:
        raise SystemExit(f"FAIL_CLOSED {k}: aggregate sum {agg_ms} != dump sum {dump_ms}")
    return entries, rows, agg_ms


def dropped_from_summary(k):
    """The bundle's own truncated/dropped counter (irpf-peek --summary). A missing entry
    means zero drops (AGENTS §4)."""
    txt = peek(k, ["--top", "0", "--summary", "--no-queues", "--no-gaps"])
    with open(f"{OUT}/records/peek-{k}.txt", "w") as f:
        f.write(txt)
    for line in txt.splitlines():
        s = line.strip()
        if s.startswith('"dropped"'):
            return int(s.split(":", 1)[1].strip().rstrip(","))
    if "dropped=[]" in txt or '"truncated": []' in txt:
        return 0
    raise SystemExit(f"FAIL_CLOSED {k}: no dropped count in the irpf summary")


def phase_split(rows):
    """analyze.py (0f0e1e17) phase_split, unchanged: cold = before the first
    nc_packet_decode; prefill = first packet_decode .. the head_build that opens the first
    decode step; decode = that head_build .. end. Chunk bodies are [packet_decode, closing
    head_build)."""
    pd = [i for i, r in enumerate(rows) if r["kernel"] == "nc_packet_decode"]
    hb = [i for i, r in enumerate(rows) if r["kernel"] == "nc_head_q4_build_lazy"]
    if not pd:
        raise SystemExit(f"FAIL_CLOSED: no nc_packet_decode marker in capture")
    if not any(h > pd[-1] for h in hb):
        raise SystemExit("FAIL_CLOSED: no nc_head_q4_build_lazy after the last packet_decode")
    last_pd = pd[-1]
    decode_start = next(h for h in hb if h > last_pd)
    chunks = [(s, next(h for h in hb if h > s)) for s in pd]
    return {"cold": (0, pd[0]), "prefill": (pd[0], decode_start),
            "decode": (decode_start, len(rows)), "chunks": chunks,
            "decode_start": decode_start}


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
    identity = json.load(open(IDENTITY))
    if identity["upstream"]["new_revision"] != REVISION:
        raise SystemExit(f"FAIL_CLOSED: identity revision {identity['upstream']['new_revision']}")
    rec = {"campaign": "nemochonk-profile-analysis-d7abdb56-20261220",
           "derives_from": "nemochonk-profile-d7abdb56-20261220 captures (host strix-play, gfx1151 Radeon 8060S, 40 CU)",
           "revision": REVISION,
           "host": "strix-play (gfx1151, 124.5 GiB unified)",
           "package": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56",
           "served_with": "/home/austinsr/loom03/bin/loom-serve 0.3.0 (commit e2c41a720363911c04606ce0f4417e2d55630352), --pool_backing=elastic",
           "preset": "serving preset of the materialized package (same invocation as the 0f0e1e17 A3 window)",
           "profiling": "dispatch-events,executable-metadata,queue-events; flush 200 ms",
           "family_rules": FAMILY_RULES_DOC,
           "reader": f"irpf-peek {PEEK} (profile_core; same reader the rocprofgui MCP uses)",
           "program_source_hashes": {},
           "captures": {}}

    # program-source identity: the 6 files the d7abdb56 revision changed, cross-checked
    # against the rebase record's swapped-file table.
    swapped = identity["strix_play_package"]["swapped_program_files_sha256"]
    for rel, want in sorted(swapped.items()):
        p = f"{PROG}/{rel}"
        have = sha256(p)
        if have != want:
            raise SystemExit(f"FAIL_CLOSED: {rel} snapshot sha {have} != identity {want}")
        rec["program_source_hashes"][rel] = have
    rec["programs_sha256_published_tree"] = identity["programs_sha256"]["published_tree_d7abdb56"]
    rec["programs_sha256_installed_tree"] = identity["programs_sha256"]["installed_tree_d7abdb56"]
    rec["package_model_json_sha256"] = identity["strix_play_package"]["model_json"]["sha256"]

    for k in KINDS:
        entries, rows, agg_total_ms = aggregate_and_dump(k)
        dropped = dropped_from_summary(k)
        res = json.load(open(f"{CAP}/result-{k}.json"))
        if res["kind"] != k:
            raise SystemExit(f"FAIL_CLOSED: result-{k}.json kind {res['kind']}")
        usage = res.get("usage") or {}
        if not usage.get("prompt_tokens") or not usage.get("completion_tokens"):
            raise SystemExit(f"FAIL_CLOSED: result-{k}.json has no usage counts")
        dump_total_ms = sum(r["dur_ns"] for r in rows) / 1e6
        ph = phase_split(rows)
        phases = {name: seg_stats(rows, *span) for name, span in
                  [("cold", ph["cold"]), ("prefill", ph["prefill"]), ("decode", ph["decode"])]}
        preps = [(float(r["start_ns"]) / 1e9, float(r["duration_ns"]) / 1e3)
                 for r in rows if r["kernel"] == "nc_prep_f32_bf16_kern"]
        if preps:
            gaps = [round(preps[i + 1][0] - preps[i][0], 3) for i in range(len(preps) - 1)]
            phases["cold"]["prep"] = {"n": len(preps),
                                      "span_s": round(preps[-1][0] - preps[0][0], 3),
                                      "device_ms": round(sum(d for _, d in preps), 2),
                                      "gap_s_min": min(gaps) if gaps else None,
                                      "gap_s_max": max(gaps) if gaps else None}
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
                "dsa_ms": round(dsa, 1), "dsa_pct": round(100 * dsa / st["busy_ms"], 1) if st["busy_ms"] else None,
                "topk_mean_us": round(sum(r["dur_ns"] for r in topk) / len(topk) / 1e3, 1) if topk else None,
                "idx_mean_us": round(sum(r["dur_ns"] for r in idx) / len(idx) / 1e3, 1) if idx else None,
                "dsa_kernels": {n: {"n": c, "ms": round(ms, 2)} for n, (c, ms) in sorted(dsa_k.items())}})
        hb = [i for i, r in enumerate(rows)
              if r["kernel"] == "nc_head_q4_build_lazy" and i >= ph["decode_start"]]
        steps = [b - a for a, b in zip(hb, hb[1:] + [len(rows)])]
        scan_durs = [round(float(r["duration_ns"]) / 1e3, 1) for r in rows
                     if r["kernel"] == "nc_head_q4_scan_wmma_ep"]
        build_durs = [round(float(r["duration_ns"]) / 1e3, 1) for r in rows
                      if r["kernel"] == "nc_head_q4_build_lazy"]

        def shares(seg_rows):
            fam = defaultdict(float)
            tot = 0.0
            for r in seg_rows:
                fam[family(r["kernel"])] += r["dur_ns"]
                tot += r["dur_ns"]
            return {f: round(100 * v / tot, 1) for f, v in sorted(fam.items())}, tot / 1e6

        whole_shares, whole_ms = shares([r for r in rows if family(r["kernel"]) != "command"])
        prefill_shares, prefill_ms = shares(rows[ph["prefill"][0]:ph["prefill"][1]])
        topk = []
        all_top = [r for r in entries if not r["name"].startswith("__command")]
        tot_all = sum(x["total"] for x in all_top) or 1.0
        for r in sorted(all_top, key=lambda r: -r["total"])[:10]:
            topk.append({"name": r["name"], "family": family(r["name"]), "count": r["count"],
                         "total_ms": round(r["total"] / 1e6, 2),
                         "mean_us": round(r["total"] / r["count"] / 1e3, 1),
                         "min_us": round(r["min"] / 1e3, 1), "max_us": round(r["max"] / 1e3, 1),
                         "pct": round(100 * r["total"] / tot_all, 1)})
        cmd_rows = sum(r["count"] for r in entries if r["name"].startswith("__command"))
        cmd_ms = sum(r["total"] for r in entries if r["name"].startswith("__command")) / 1e6
        rec["captures"][k] = {
            "prompt_tokens": usage["prompt_tokens"], "completion_tokens": usage["completion_tokens"],
            "prompt_chars": res.get("prompt_chars"), "http_status": res.get("status"),
            "recorded_dispatches": len(rows), "dropped": dropped,
            "dropped_fraction_pct": round(100 * dropped / (dropped + len(rows)), 1),
            "recorded_sum_ms": round(dump_total_ms, 2),
            "kernels_json_sum_ms": round(agg_total_ms, 2),
            "cross_check": "kernels-*.json aggregate == dispatch dump (sum + count), both from irpf-peek",
            "kernel_names_excl_command": len({r["kernel"] for r in rows if not r["kernel"].startswith("__command")}),
            "command_records": {"rows": cmd_rows, "total_ms": round(cmd_ms, 2),
                                "pct_of_capture": round(100 * cmd_ms / dump_total_ms, 2) if dump_total_ms else None},
            "capture_span_s": round((rows[-1]["end"] - rows[0]["start"]) / 1e9, 3),
            "phases": phases, "prefill_chunks": chunk_rows,
            "decode_steps": {"n_observed": len(hb), "records_per_step": steps,
                             "tokens_per_observed_step": round(usage["completion_tokens"] / len(hb), 2) if hb else None,
                             "head_build_us_first_then_guards": build_durs,
                             "head_scan_us": scan_durs},
            "family_shares_pct_excl_command_whole": whole_shares,
            "family_shares_pct_prefill_only": prefill_shares,
            "top_kernels": topk,
            "client": {"wall_s": res["wall_s"], "ttft_s": res["ttft_s"], "decode_s": res["decode_s"],
                       "decode_tok_s": res.get("decode_tok_s"), "prefill_tok_s": res.get("prefill_tok_s")},
            "input_hashes": {"analysis-input-capture": sha256(f"{CAP}/{k}.irpf"),
                             "result": sha256(f"{CAP}/result-{k}.json")},
        }

    c32 = rec["captures"]["32k"]
    prefill_busy_ms = c32["phases"]["prefill"]["busy_ms"]
    c2k = rec["captures"]["2k"]
    rec["derivations"] = {
        "32k_prefill_per_token_us": round(1000 * prefill_busy_ms / c32["prompt_tokens"], 1),
        "32k_prefill_throughput_tok_s": round(c32["prompt_tokens"] / (prefill_busy_ms / 1e3), 0),
        "2k_prefill_per_token_us": round(1000 * c2k["phases"]["prefill"]["busy_ms"] / c2k["prompt_tokens"], 1),
        "32k_decode_ms_per_tok_recorded": round(c32["phases"]["decode"]["busy_ms"] / c32["completion_tokens"], 4),
        "2k_decode_ms_per_tok_recorded": round(c2k["phases"]["decode"]["busy_ms"] / c2k["completion_tokens"], 4),
    }
    with open(f"{OUT}/records/analysis.json", "w") as f:
        json.dump(rec, f, indent=1)

    with open(f"{OUT}/records/analysis.txt", "w") as log:
        def emit(line=""):
            print(line)
            log.write(line + "\n")
        for k in KINDS:
            c = rec["captures"][k]
            emit(f"\n=== {k}: {c['recorded_dispatches']} recorded, {c['dropped']} dropped "
                 f"({c['dropped_fraction_pct']}%), recorded sum {c['recorded_sum_ms']} ms "
                 f"(lower bound), span {c['capture_span_s']} s")
            emit(f"    prompt/completion tokens {c['prompt_tokens']}/{c['completion_tokens']} "
                 f"(http {c['http_status']}, {c['prompt_chars']} prompt chars)")
            emit(f"    client wall {c['client']['wall_s']} s, TTFT {c['client']['ttft_s']} s, decode {c['client']['decode_s']} s"
                 f" (decode {c['client']['decode_tok_s']} tok/s, prefill {c['client']['prefill_tok_s']} tok/s)")
            for p in ["cold", "prefill", "decode"]:
                s = c["phases"][p]
                emit(f"    {p:7s} n={s['n_records']:6d} busy={s['busy_ms']:9.1f} ms span={s['span_ms']:9.1f} ms busy%={s['busy_pct_of_span']:5.1f}")
            emit(f"    family shares (whole, excl command): {c['family_shares_pct_excl_command_whole']}")
            emit("    top kernels: ")
            for t in c["top_kernels"]:
                emit(f"      {t['name'][:58]:58s} {t['family']:9s} n={t['count']:5d} {t['total_ms']:9.2f} ms "
                     f"mean={t['mean_us']:8.1f} us min={t['min_us']:8.1f} max={t['max_us']:9.1f} {t['pct']:4.1f}%")
            if c["prefill_chunks"]:
                emit("    prefill chunk bodies (tail_ms = head/MTP guard section after the body):")
                for ch in c["prefill_chunks"]:
                    emit(f"      chunk{ch['chunk']:2d} n={ch['n_records']:5d} busy={ch['busy_ms']:8.1f} ms tail={ch['tail_ms']:6.1f} ms "
                         f"dsa={ch['dsa_ms']:7.1f} ms ({ch['dsa_pct']}%) topk={ch['topk_mean_us']} us idx={ch['idx_mean_us']} us")
            d = c["decode_steps"]
            emit(f"    decode steps observed: {d['n_observed']}, records/step: {d['records_per_step']}, "
                 f"tokens/observed step: {d['tokens_per_observed_step']}")
            unc = c["client"]["wall_s"] - c["capture_span_s"]
            emit(f"    wall recon: wall {c['client']['wall_s']:.3f} = span {c['capture_span_s']:.3f} + uncovered {unc:.3f}; "
                 f"cold span {c['phases']['cold']['span_ms'] / 1e3:.3f} s ({c['phases']['cold']['busy_ms']:.1f} ms device); "
                 f"TTFT {c['client']['ttft_s']:.3f}")
        emit("\n=== derivations ===")
        for key, v in rec["derivations"].items():
            emit(f"  {key}: {v}")


if __name__ == "__main__":
    sys.exit(main())
