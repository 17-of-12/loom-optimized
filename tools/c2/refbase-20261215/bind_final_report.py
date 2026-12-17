#!/usr/bin/env python3
"""W33-B final-report figure binder — re-derive every headline figure of
FINAL-REPORT-20261217.md from committed artifacts and FAIL on drift.

Pattern: w19c-prefill-gap/bind_records.py (records-only, no LLM numbers).

Modes
  bind      (default)  derive from sources, run the self-checks, check every
                       rendered figure's tokens appear in the report, write
                       records/final-report-figures-20261217.json
  --check             also compare the committed record value-by-value and
                       re-hash every source (fail-closed on any drift)
  --selftest          negative controls: plant drift at each binding layer
                       (source raw value, composed figure, record value,
                       report token, source sha) and require the binder to
                       fail. In-memory; touches no files.

Sources are record JSONs (value-bound), lane REPORT.md files (prose-bound:
quoted substrings must still exist), and the generated BENCH-RECORD doc.
Provenance of every figure is in the record's `figures` list.
"""
import hashlib
import json
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent          # tools/c2/refbase-20261215
ROOT = HERE.parents[2]                          # loom-optimized repo root
REPORT = HERE / "FINAL-REPORT-20261217.md"
RECORD = HERE / "records" / "final-report-figures-20261217.json"

# ---------------------------------------------------------------- sources
# name -> repo-relative path. JSONs are value-bound; the rest are hashed and
# prose-anchored.
SOURCES = {
    "attnvar_per_pair":   "tools/c2/attnvar-window-20261213/evidence/per_pair.json",
    "attnvar_analysis":   "tools/c2/attnvar-window-20261213/evidence/ANALYZER-OUTPUT.txt",
    "w2a_analysis":       "tools/c2/refbase-20261215/w2a-ref256-window/evidence/analysis.json",
    "w3a_analysis":       "tools/c2/refbase-20261215/w3a-ref-fairpool/evidence/analysis.json",
    "w3a_tables":         "tools/c2/refbase-20261215/w3a-ref-fairpool/evidence/TABLES.txt",
    "w8a_analyzer":       "tools/c2/refbase-20261215/w8a-combined/evidence/ANALYZER-OUTPUT.txt",
    "w8a_ledger":         "tools/c2/refbase-20261215/w8a-combined/build/ledger-final.txt",
    # W34-A: the two committed programs are brace-matched for the advance-band launch
    # counts (the files ARE programs 113c95b7 / 534f6e73; gitignored path, sha pinned
    # in the record — same pattern as w8a_ledger).
    "w8a_pristine_program": "tools/c2/refbase-20261215/w8a-combined/build/step0-pristine.loom",
    "w8a_combined_program": "tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom",
    "w9a_analyzer":       "tools/c2/refbase-20261215/w9a-combined-proddeck/evidence/ANALYZER-OUTPUT.txt",
    "w17a_json":          "tools/c2/refbase-20261215/w17a-draft-ab/records/ANALYZER-OUTPUT.json",
    "c4_ours_20261215":   "tools/c2/refbase-20261215/c4-steady-ours-20261215.json",
    "w4a_summary":        "tools/c2/refbase-20261215/w4a-draft0-c4/summary.json",
    "h1_analysis":        "tools/c2/refbase-20261215/h1-capture-attr/evidence/analysis.json",
    "w2c_analysis":       "tools/c2/refbase-20261215/w2c-our-attr/evidence/analysis.json",
    "w19c_headline":      "tools/c2/refbase-20261215/w19c-prefill-gap/records/w19c-headline-figures.json",
    "w10a_soak_r1":       "tools/c2/refbase-20261215/w10a-deploy/evidence/casper-work/runs/soak_r1.json",
    "w18a_soak_r1":       "tools/c2/refbase-20261215/w18a-deck-deploy/evidence/casper-work/runs/soak_r1.json",
    "w9a_c01_a":          "tools/c2/refbase-20261215/w9a-combined-proddeck/evidence/w9a-casper-evidence/runs/c01_a.summary.json",
    "refwin_summary":     "tools/c2/refwin-20261214/summary-mainline-20261215.json",
    "w25a_exp2_verdict":  "tools/c2/refbase-20261215/w25a-exp2-window/records/w23b-exp2-verdict-20261217.json",
    "w24a_kl_verdict":    "tools/c2/refbase-20261215/w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json",
    "w26c_readjudication":"tools/c2/refbase-20261215/w26c-consolidation/records/w26c-readjudication-20261217.json",
    "w3a_report":         "tools/c2/refbase-20261215/w3a-ref-fairpool/REPORT.md",
    "w2a_report":         "tools/c2/refbase-20261215/w2a-ref256-window/REPORT.md",
    "w8a_report":         "tools/c2/refbase-20261215/w8a-combined/REPORT.md",
    "w9a_report":         "tools/c2/refbase-20261215/w9a-combined-proddeck/REPORT.md",
    "w17a_report":        "tools/c2/refbase-20261215/w17a-draft-ab/REPORT.md",
    "w4e_report":         "tools/c2/refbase-20261215/w4e-launchcount/REPORT.md",
    "w26c_report":        "tools/c2/refbase-20261215/w26c-consolidation/REPORT.md",
    "w19c_report":        "tools/c2/refbase-20261215/w19c-prefill-gap/REPORT.md",
    "refwin_report":      "tools/c2/refwin-20261214/REPORT.md",
    "h1_report":          "tools/c2/refbase-20261215/h1-capture-attr/REPORT.md",
    "w2c_report":         "tools/c2/refbase-20261215/w2c-our-attr/REPORT.md",
    "bench_record":       "docs/BENCH-RECORD-20261206.md",
    "wall_time_model":    "docs/WALL-TIME-MODEL-20261211.md",
    # W34-A: fp8/c4 explanation section sources
    "fp8_emulation_audit": "research/FP8-EMULATION-AUDIT-20261213.md",
    "fp8_vs_f16_rebase":  "research/FP8-VS-F16-AND-THE-REBASE-20261213.md",
    # W35-A: the 4x192K pool-fit arithmetic sources (§6.1)
    "w10a_prod_deck":     "tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/prod-deck.json",
    "fp8_results":        "docs/FP8-RESULTS.md",
    "w19w_warm_probe":    "tools/c2/windowlib/WARM-PROBE.md",
}

# prose anchors: (source name, substring that must still exist in the file)
PROSE_ANCHORS = [
    ("refwin_report",   "229.4/228.4/227.7"),
    ("w3a_report",      "39.37 vs 40.97"),
    ("w3a_report",      "52.5 s median"),
    ("w3a_report",      "37.3 s"),
    ("w3a_report",      "55.3 s"),
    ("w3a_report",      "40.69"),
    ("w2a_report",      "40.69 vs 40.97"),
    ("w2a_report",      "201.97"),
    ("w2a_report",      "1.2288"),
    ("w4e_report",      "| 192 | 192 |"),
    ("w4e_report",      "| 310 | 48 |"),
    ("w4e_report",      "| 192 | 96 |"),
    ("w4e_report",      "| 252 | 53 |"),
    ("w4e_report",      "| 52 | 0 |"),
    ("w4e_report",      "| 667 | 196 |"),
    ("w8a_report",      "84,701 lines, 5,904,465 B"),
    ("w8a_report",      "1979 | **1795**"),
    ("w8a_report",      "304\u219248"),          # 304→48 (U+2192)
    ("w17a_report",     "38.5\u201362.6 ms"),    # 38.5–62.6 (en dash)
    ("w17a_report",     "median(rTTFT)=0.9967"),
    ("w17a_report",     "2.7% decode-wall advantage"),
    ("w9a_report",      "0.8144"),
    ("w26c_report",     "0.039"),
    ("bench_record",    "29.45"),
    ("bench_record",    "26.79"),
    ("bench_record",    "46.3"),
    ("bench_record",    "9.0 percent"),
    ("bench_record",    "98.5"),
    ("bench_record",    "4607.4"),
    ("bench_record",    "181.9"),
    ("bench_record",    "154.6"),
    ("wall_time_model", "5.783"),
    ("wall_time_model", "2/16"),
    ("w19c_report",     "98-99%"),
    ("w19c_report",     "<=0.17"),
    ("w19c_report",     "~5.95"),
    ("w19c_report",     "30.77-31.24"),
    ("w19c_report",     "30.844\u201330.848"),   # 30.844–30.848 (en dash)
    ("w19c_report",     "30.880\u201330.884"),
    ("w19c_report",     "31.246\u201331.249"),
    ("w19c_report",     "30.771\u201330.774"),
    ("h1_report",       "229.8"),
    ("w2c_report",      "50 kernels"),
    ("w2c_report",      "1.0525"),
    # W34-A correction blocks must be present in the source reports
    ("w8a_report",      "Correction 2026-12-17"),
    ("w2c_report",      "Correction 2026-12-17"),
    # W34-A: fp8/c4 explanation section anchors
    ("fp8_emulation_audit", "gfx1151 has no fp8 instruction of any kind"),
    ("fp8_emulation_audit", "fp8 is right"),
    ("fp8_emulation_audit", "int8 or f16 is right"),
    ("fp8_emulation_audit", "18.69"),
    ("fp8_vs_f16_rebase", "32,768 B/position against our 16,384"),
    ("fp8_vs_f16_rebase", "`draft_depth 3` by default"),
    ("fp8_vs_f16_rebase", "85 draft-path kernels"),
    ("fp8_vs_f16_rebase", "28 GiB pool"),
    ("fp8_vs_f16_rebase", "rebases for free"),
    # W35-A: pool-fit inputs must stay in their sources
    ("fp8_results", "single pool budget covering weights plus KV"),
    ("w19w_warm_probe", "17384951808"),
]

# tokens that must appear verbatim in FINAL-REPORT-20261217.md, per figure id
REPORT_TOKENS = {
    "baseline_agg_tok_s":        ["164.36", "160.80", "166.28"],
    "ref_fair_agg_tok_s":        ["157.40"],
    "ref_fair_ratio":            ["0.9576"],
    "w2a_fixed_pool_agg_tok_s":  ["201.97", "1.2288"],
    "w8a_decode_time_ratio":     ["0.9807", "16/16", "1.93%"],
    "w9a_decode_time_ratio":     ["0.9906", "14/16", "161.4"],
    "w17a_decode_time_ratio":    ["0.9730", "0.9504-0.9932"],
    "w17a_draft_acceptance_rows4": ["32,512", "0.0000"],
    "w17a_draft_acceptance_rows1": ["154/202", "0.7624"],
    "w17a_c4_d0_median_tok_s":   ["226.1", "222.8", "237.7", "6.59"],
    "w17a_c4_d2_median_tok_s":   ["214.8", "213.7", "216.0", "1.0526", "218.3"],
    "c4_old_production_median_tok_s": ["218.8", "216.9", "217.3", "220.6", "7.26"],
    "c4_ref_same_script_median_tok_s": ["229.8", "229.4", "228.4", "227.7"],
    "c4_ref_published_tok_s":    ["235.1"],
    "c4_old_production_vs_ref_same_script": ["0.952", "4.8%"],
    "w4a_d0_stats":              ["219.9", "232.8", "5.71"],
    "final_agg_tok_s_composed":  ["167.59", "167.60"],
    "final_vs_ref_fair_ratio_composed": ["1.0648", "+6.5%"],
    "old_prod_to_final_ratio_composed": ["1.0375", "+3.75%", "+0.95%", "+2.77%"],
    "baseline_per_stream_tok_s": ["41.09"],
    "w2a_per_stream_pair":     ["40.69", "40.97"],
    "ref_fair_per_stream_tok_s": ["39.37"],
    "final_per_stream_tok_s_composed": ["41.90", "41.78", "1.061"],
    "final_per_stream_vs_ref_ratio": ["1.0643"],
    "ref_fair_ttft_median_s":    ["46.03"],
    "ref_fair_decode_s_median":  ["6.478"],
    "ref_fair_wall_median_s":    ["52.5", "37.3", "55.3"],
    "prefill_device_busy_s":     ["30.555", "39.374"],
    "device_busy_ratio":         ["0.776", "22.4%"],
    "our_warm_ttft_s":           ["30.77-31.24", "30.771", "31.249", "30.880-30.884",
                                  "30.844-30.848", "31.246-31.249"],
    "our_prefill_device_bound":  ["98-99%"],
    "our_cold_activation_s":     ["5.95"],
    "our_prefill_host_overlap_s": ["0.17 s"],
    "our_prefill_epochs":        ["33 prefill epochs"],
    "our_prefill_dispatches":    ["70,817"],
    "prompt_tokens_4x33k":       ["133,560"],
    "our_decode_step":           ["21.432", "1,982", "1,982 / 50 / 21.432"],
    "ref_decode_step":           ["22.558", "882", "882 / 25 / 22.558"],
    "our_ms_per_token":          ["5.358"],
    "ref_ms_per_token":          ["5.6395", "1.0525", "5.3%"],
    "drafted_step":              ["2,114", "22.660", "132", "5.665", "within 0.5%"],
    "our_prefill_families":      ["36.9%", "26.6%", "16.2%"],
    "w8a_launch_ledger":         ["5,158", "4,974", "8,239", "7,863", "1,979", "1,795"],
    "w8a_advance_fusible_counts": ["304 | 112", "\u2212192"],
    "final_program_size":        ["84,701", "5,904,465"],
    "launch_count_ratios":       ["2.25\u00d7", "2.04\u00d7"],   # 2.25× 2.04×
    "w4e_function_table":        ["310 vs 48", "252 vs 53", "667 vs 196", "192 vs 96",
                                  "52 vs 0", "192 vs 192"],
    "prefill_tput_ours_tok_s":   ["4,325", "4,274-4,340"],
    "prefill_tput_ref_tok_s":    ["2,902", "1.49"],
    "prefill_tput_device_ours":  ["4,371", "3,362", "1.30"],
    "prefill_tput_ref_same_workload": ["3,394", "1.288", "39.352"],
    "ttft_wall_ratio":           ["0.671", "0.668-0.679", "32-33%"],
    "c4_final_vs_ref_same_script": ["0.984", "1.6%"],
    "c4_final_vs_published":     ["0.962", "3.8%"],
    "c4_published_vs_same_script": ["1.023", "2.3%", "6.9%", "6.2%"],
    "exp2_bit_identical_rows":   ["72/72"],
    "fp8_kl_mean":               ["0.0028233", "0.0028036", "0.70%"],
    "fp8_top1_agreement":        ["99.722", "359/360"],
    "apu_drafter":               ["29.45", "26.79", "46.3", "9.0%"],
    "apu_roofline":              ["98.5", "76.8", "84.5", "4607.4", "2048.1", "2792.8",
                                  "181.9", "154.6", "172.8"],
    "nth_refutation_pct":        ["5.783"],
    "o3_span_effect_ms":         ["0.039"],
    "attnvar_verdicts":          ["0.9983", "0.9945"],
    "hw_fp8_asymmetry":          ["v_cvt_f32_fp8", "v_cvt_f16_i16"],
    "fp8_emul_cost_pct":         ["15.4-18.7", "943,765,319", "4.01%"],
    "ref_f16_kv_geometry":       ["32,768", "16,384", "262,144", "8.6 GB"],
    "ref_deck_draft_geometry":   ["85 draft-path", "0.55-0.69", "draft_depth 3", "+13%"],
    "ref_4x192k_f16_pool_fit":   ["25.8 GB", "32,256 MiB", "28 GiB"],
    # W35-A: the composed 4x192K pool-fit arithmetic, rendered in §6.1
    "ref_4x192k_pool_fit_arithmetic": ["786,432", "25,769,803,776", "12,884,901,888",
                                       "17,384,951,808", "43,154,755,584", "9,331,888,128",
                                       "30,269,853,696", "33,822,867,456", "3,553,013,760",
                                       "8.69 GiB", "28.19 GiB", "40.19 GiB", "3.31 GiB",
                                       "17.385 GB", "24.0 GiB", "12.0 GiB"],
    "w17a_rttft_median":         ["0.9967"],
    "w9a_g1b_acceptance":        ["81.4%"],
    "w17a_gap_census_ms":        ["38.5-62.6"],
    "pins":                      ["534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
                                  "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
                                  "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e",
                                  "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
                                  "ab5de9d3", "7c5804bf", "a9a9bd03", "ee46b315", "590f8834"],
}

PROMPT_TOKENS_PER_SESSION = 33390
N_SESSIONS = 4

# ---------------------------------------------------------------- helpers

def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(rel: str):
    with open(ROOT / rel) as f:
        return json.load(f)


def parse_w3a_tables(txt: str):
    """Parse the W3-A TABLES.txt comparison rows: metric | ref median | ours | ratio."""
    out = {}
    for line in txt.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0] in ("metric", "---"):
            continue
        out[cells[0]] = cells[1]
    return out


def parse_number(s: str):
    m = re.search(r"-?\d[\d,]*\.?\d*", s.replace(",", ""))
    return float(m.group(0)) if m else None


# W34-A: brace-match a Loom root def and classify its kernel.launch sites.
ADVANCE_TARGETS = ("@g_ink_bf16_proj", "@g_ink_attngrp8_t4_q8_r1",
                   "@g_mv_q8_0_k2304_t4_q8_r1")


def _def_body(text: str, root: str) -> str:
    """Return the brace-matched body of `root ... { ... }` (first match)."""
    pat = re.compile(r"(@%s\b[^\n{]*\{)" % re.escape(root.lstrip("@")))
    for m in pat.finditer(text):
        start = m.end() - 1
        depth = 0
        i = start
        while i < len(text):
            c = text[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
            i += 1
    raise AssertionError("root not found: " + root)


def advance_launch_counts(rel: str) -> dict:
    """Count kernel.launch sites inside @llm_advance for the three gemv-fusion
    kernels, and how many bf16 sites sit under an scf.if whose condition starts
    with %w4sep (the combined program's t==1-or-t>4 guard).
    W34-A correction: static site counts, fail-closed via SELF_CHECKS."""
    body = _def_body((ROOT / rel).read_text(), "@llm_advance")
    depth = 0
    frames = []                      # (cond, body_depth)
    counts = {t: 0 for t in ADVANCE_TARGETS}
    bf16_total = 0
    bf16_w4sep = 0
    if_re = re.compile(r"scf\.if\s+(%\S+)\s*\{")
    for line in body.splitlines():
        code = line.split("//")[0]
        m = if_re.search(code)
        i = 0
        while i < len(code):
            c = code[i]
            if c == "{":
                depth += 1
                if m and m.end() - 1 == i:
                    frames.append((m.group(1), depth))
            elif c == "}":
                depth -= 1
                while frames and frames[-1][1] > depth:
                    frames.pop()
            i += 1
        if "kernel.launch" in code:
            for t in ADVANCE_TARGETS:
                if t in code:
                    counts[t] += 1
                    if t == "@g_ink_bf16_proj":
                        bf16_total += 1
                        if any(c.startswith("%w4sep") for c, _ in frames):
                            bf16_w4sep += 1
    return {"t4": counts["@g_mv_q8_0_k2304_t4_q8_r1"],
            "fused": counts["@g_ink_attngrp8_t4_q8_r1"],
            "bf16": counts["@g_ink_bf16_proj"],
            "bf16_total": bf16_total,
            "bf16_w4sep_guarded": bf16_w4sep}


# ---------------------------------------------------------------- raw layer
# Every derived figure is composed from RAW only. --selftest injects planted
# drift into RAW and requires the checks to fail.

def build_raw(inject=None):
    inject = inject or {}
    raw = {}

    # --- attnvar baseline (arm A) ---
    pp = load_json(SOURCES["attnvar_per_pair"])
    raw["attn_a_by_cyc"] = {c: float(v) for c, v in pp["a_by_cyc"].items()}
    raw["attn_verdicts"] = {k: pp["verdicts"][k]["median"] for k in ("B", "C")}

    # --- W2-A / W3-A ---
    w2a = load_json(SOURCES["w2a_analysis"])
    raw["w2a_decision"] = dict(w2a["decision"])
    w3a = load_json(SOURCES["w3a_analysis"])
    raw["w3a_decision"] = dict(w3a["decision"])
    tbl = (ROOT / SOURCES["w3a_tables"]).read_text()
    def tbl_med(pattern):
        m = re.search(pattern, tbl)
        assert m, "TABLES.txt summary row not found: " + pattern
        return float(m.group(1))
    raw["w3a_ref_agg"] = tbl_med(r"median agg:\s*([\d.]+)")
    raw["w3a_ref_ttft"] = tbl_med(r"TTFT \(all 68 sessions\): median\s+([\d.]+)")
    raw["w3a_ref_ps"] = tbl_med(r"per-stream tok_s \(all 68\): median\s+([\d.]+)")
    raw["w3a_ref_decode_s"] = tbl_med(r"decode_s \(all 68\): median\s+([\d.]+)")
    raw["w3a_ref_wall"] = tbl_med(r"wall measured: median\s+([\d.]+)")

    # --- W8-A / W9-A analyzers (FINAL VERDICT line + pairs table) ---
    w8a_txt = (ROOT / SOURCES["w8a_analyzer"]).read_text()
    m = re.search(r"median\(rT\)=([\d.]+), count\(rT<1\)=(\d+)/(\d+)", w8a_txt)
    raw["w8a_rt_median"] = float(m.group(1))
    raw["w8a_rt_favours"] = int(m.group(2))
    w9a_txt = (ROOT / SOURCES["w9a_analyzer"]).read_text()
    m = re.search(r"median\(rT\)=([\d.]+), count\(rT<1\)=(\d+)/(\d+)", w9a_txt)
    raw["w9a_rt_median"] = float(m.group(1))
    raw["w9a_rt_count"] = int(m.group(2))
    raw["w9a_a_agg"] = [float(x) for x in
                        re.findall(r"^\s*\d+\s+measure\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+"
                                   r"([\d.]+)\s+[\d.]+", w9a_txt, re.M)]
    m = re.search(r"acc_agg A=([\d.]+) \((\d+)/(\d+)\)", w9a_txt)
    raw["w9a_acc_rows4"] = {"acc": float(m.group(1)), "accepted": int(m.group(2)),
                            "proposed": int(m.group(3))}

    # --- W8-A launch ledger (fail-closed) ---
    led = (ROOT / SOURCES["w8a_ledger"]).read_text()
    def led_vals(prefix):
        for line in led.splitlines():
            if line.startswith(prefix):
                return {k: int(v) for k, v in
                        re.findall(r"(file_sub|file_launch|sum)=(\d+)", line)}
        raise AssertionError("ledger row not found: " + prefix)
    pr = led_vals("pristine")
    co = led_vals("combined")
    def led_advance(prefix):
        for line in led.splitlines():
            if line.startswith(prefix):
                m = re.search(r"advance: launch=(\d+)", line)
                assert m, "ledger advance row not found: " + prefix
                return int(m.group(1))
        raise AssertionError("ledger row not found: " + prefix)
    raw["ledger_advance_pristine"] = led_advance("pristine")
    raw["ledger_advance_combined"] = led_advance("combined")
    raw["ledger_verify_pristine"] = pr["sum"]
    raw["ledger_verify_combined"] = co["sum"]
    raw["ledger_launch_pristine"] = pr["file_launch"]
    raw["ledger_launch_combined"] = co["file_launch"]
    # t4-reachable walks are in the W8-A REPORT ledger table (prose-bound)
    rep = (ROOT / SOURCES["w8a_report"]).read_text()
    m = re.search(r"verify band t4-reachable walk \| (\d+) \|\s*\*{0,2}(\d+)", rep)
    assert m, "w8a REPORT walk row not found"
    raw["ledger_walk_pristine"] = int(m.group(1))
    raw["ledger_walk_combined"] = int(m.group(2))
    for probe in ("combined verify-band sites: 4974 (= 5158 - 88 - 96) OK",
                  "combined whole-file strict launches: 7863 (= 8239 - 192 - 88 - 96) OK"):
        if probe not in led:
            raise AssertionError("ledger fail-closed line missing: " + probe)

    # --- W34-A: advance-band fusible launch counts (brace-matched programs) ---
    raw["advance_counts_pristine"] = advance_launch_counts(SOURCES["w8a_pristine_program"])
    raw["advance_counts_combined"] = advance_launch_counts(SOURCES["w8a_combined_program"])

    # --- W17-A ---
    w17 = load_json(SOURCES["w17a_json"])
    raw["w17"] = w17

    # --- c4_steady records ---
    raw["c4_ours"] = load_json(SOURCES["c4_ours_20261215"])
    w4a = load_json(SOURCES["w4a_summary"])
    raw["w4a"] = {"median": w4a["measurement"]["median_agg_tps"],
                  "min": w4a["measurement"]["min_agg_tps"],
                  "max": w4a["measurement"]["max_agg_tps"],
                  "spread_pct": w4a["measurement"]["spread_pct_of_median"],
                  "claim_status": w4a["verdict"]["claim_status"]}

    # --- profile captures ---
    h1 = load_json(SOURCES["h1_analysis"])
    raw["h1_ref_step"] = h1["rep_decode_step"]
    raw["h1_ref_prefill_busy_s"] = h1["phases"][1]["busy_s"]
    # W34-A: the 4x33K phase subset and the c4 startup phase of the same capture
    bp = h1["prefill"]["by_phase"]
    if "B_4x33K" not in bp or "A_startup_c4_steady" not in bp:
        raise AssertionError("h1 prefill.by_phase missing B_4x33K / A_startup_c4_steady")
    raw["h1_ref_prefill_busy_4x33k_s"] = bp["B_4x33K"]["busy_s"]
    raw["h1_ref_prefill_c4_startup_s"] = bp["A_startup_c4_steady"]["busy_s"]
    w2c = load_json(SOURCES["w2c_analysis"])
    raw["w2c_clean"] = w2c["clean_step"]
    raw["w2c_drafted"] = w2c["drafted_step"]
    raw["w2c_prefill"] = w2c["prefill"]
    raw["w2c_family_pct"] = w2c["prefill"]["family_pct"]
    raw["w2c_side_by_side"] = w2c["side_by_side"]["prefill"]

    # --- W19-C headline record (figures list: id -> value) ---
    w19 = load_json(SOURCES["w19c_headline"])
    raw["w19"] = {f["id"]: f.get("value") for f in w19["figures"]}

    # --- W35-A: the 4x192K pool-fit inputs (weight set + deck geometry) ---
    w19figs = {f["id"]: f for f in w19["figures"]}
    if "weight_set_bytes" not in w19figs:
        raise AssertionError("w19c record has no weight_set_bytes figure")
    wsb = w19figs["weight_set_bytes"].get("value_bytes")
    if not isinstance(wsb, int):
        raise AssertionError("weight_set_bytes value_bytes is not an int: %r" % (wsb,))
    raw["w19_weight_set_bytes"] = wsb
    deck = load_json(SOURCES["w10a_prod_deck"])
    raw["prod_deck"] = {"rows": deck["definition"]["rows"],
                        "context_capacity": deck["definition"]["context_capacity"]}

    # --- warm TTFT windows (record-bound run files; w12a is prose-bound,
    #     its summary.json lives in an untracked work/ directory) ---
    def run_ttfts(src):
        d = load_json(SOURCES[src])
        return [r["ttft"] for r in d["rows"]]
    raw["warm_ttft_by_window"] = {
        "w18a_soak_r1": run_ttfts("w18a_soak_r1"),
        "w10a_soak_r1": run_ttfts("w10a_soak_r1"),
        "w9a_c01_a": run_ttfts("w9a_c01_a"),
    }
    all_ttft = [t for xs in raw["warm_ttft_by_window"].values() for t in xs]
    raw["warm_ttft_min"] = min(all_ttft)
    raw["warm_ttft_max"] = max(all_ttft)

    # --- refwin summary ---
    rw = load_json(SOURCES["refwin_summary"])
    raw["refwin_ttfts"] = [r["ttft"] for r in rw["rows"]]
    raw["refwin_wall"] = rw["wall_s"]

    # --- verification records ---
    e2 = load_json(SOURCES["w25a_exp2_verdict"])
    raw["exp2"] = e2
    kl = load_json(SOURCES["w24a_kl_verdict"])
    raw["w24a"] = kl["M1_verdict"]
    raw["w24a_band"] = kl["M1_verdict"]["comparison_to_band_F2"]["nov_old_pair_band"]["mean"]
    rj = load_json(SOURCES["w26c_readjudication"])
    raw["w26c_v2"] = rj["v2_adjudication"]

    for k, v in inject.items():
        if k not in raw:
            raise KeyError("inject key not a RAW key: " + k)
        raw[k] = v
    return raw


# ---------------------------------------------------------------- figures

def median(xs):
    return statistics.median(xs)


def derive(raw):
    """Compose every figure from RAW. Returns list of figure dicts."""
    F = []

    def add(fid, value, reported, status, derivation, sources, **extra):
        d = {"id": fid, "value": value, "reported": reported, "status": status,
             "derivation": derivation, "sources": sources}
        d.update(extra)
        F.append(d)

    a = raw["attn_a_by_cyc"]
    add("baseline_agg_tok_s", round(median(a.values()), 5), "164.36", "record-bound",
        "median of arm-A cycles[].A_agg in attnvar per_pair.json (16 cycles)",
        ["attnvar_per_pair"], min=round(min(a.values()), 4), max=round(max(a.values()), 4))
    add("baseline_agg_tok_s_reported", None, "164.36", "record-bound",
        "published 2-dp rendering of baseline_agg_tok_s", ["attnvar_analysis"],
        check_value=round(median(a.values()), 2))

    dec = raw["w3a_decision"]
    add("ref_fair_agg_tok_s", dec["ref_median_tok_s"], "157.40", "record-bound",
        "W3-A decision.ref_median_tok_s (median over 16 truly-concurrent rounds)",
        ["w3a_analysis"])
    add("ref_fair_ratio", dec["ratio"], "0.9576", "record-bound",
        "W3-A decision.ratio = ref/baseline", ["w3a_analysis"])

    w2ad = raw["w2a_decision"]
    add("w2a_fixed_pool_agg_tok_s", w2ad["ref_median_tok_s"], "201.97", "record-bound",
        "W2-A decision.ref_median_tok_s (fixed-pool artifact, explained in report §2)",
        ["w2a_analysis"])
    add("w2a_ratio", w2ad["ratio"], "1.2288", "record-bound",
        "W2-A decision.ratio (ref median / baseline median)", ["w2a_analysis"])

    add("w8a_decode_time_ratio", raw["w8a_rt_median"], "0.9807", "record-bound",
        "regex on w8a ANALYZER-OUTPUT.txt B/A decode-time median line", ["w8a_analyzer"],
        favouring=raw["w8a_rt_favours"])
    add("w9a_decode_time_ratio", raw["w9a_rt_median"], "0.9906", "record-bound",
        "regex on w9a ANALYZER-OUTPUT.txt B/A decode-time median line", ["w9a_analyzer"],
        favouring=raw["w9a_rt_count"], arm_a_agg_median=round(median(raw["w9a_a_agg"]), 3),
        acc_rows4=raw["w9a_acc_rows4"])
    w17 = raw["w17"]
    ss = w17["summary_stats"]
    rts = [p["rT"] for p in w17["per_pair"]]
    rttfts = [p["rTTFT"] for p in w17["per_pair"]]
    add("w17a_decode_time_ratio", ss["median_rT"], "0.9730", "record-bound",
        "W17-A analyzer summary_stats.median_rT (per-pair median rT)", ["w17a_json"],
        favouring=ss["favor_draft0"], n_pairs=ss["n_pairs"],
        rT_min=round(min(rts), 4), rT_max=round(max(rts), 4))
    add("w17a_rttft_median", round(median(rttfts), 4), "0.9967", "record-bound",
        "median of per-pair rTTFT from W17-A analyzer (REPORT quotes 0.9967; the per-pair "
        "median is 0.9969 — both round to 'TTFT unchanged'; tolerance-bound)",
        ["w17a_json", "w17a_report"])
    acc = w17["acceptance"]
    add("w17a_draft_acceptance_rows4",
        {"accepted": acc["accepted_A"], "proposed": acc["proposed_A"],
         "rate": acc["accepted_A"] / acc["proposed_A"]},
        "0 / 32,512 = 0.0000", "record-bound",
        "W17-A analyzer acceptance counters (draft0 arm at rows=4)", ["w17a_json"])
    c1 = w17["arm_c"]
    add("w17a_draft_acceptance_rows1",
        {"accepted": c1["accepted"], "proposed": c1["proposed"],
         "rate": round(c1["acceptance_rate"], 4)},
        "154/202 = 0.7624", "record-bound",
        "W17-A analyzer arm_c (rows=1, drafter alive)", ["w17a_json"])
    c4 = w17["c4"]
    add("w17a_c4_d0_median_tok_s", c4["draft0"]["median"], "226.1", "record-bound",
        "W17-A analyzer c4.draft0", ["w17a_json"],
        min=c4["draft0"]["min"], max=c4["draft0"]["max"],
        spread_pct=c4["draft0"]["spread_pct_of_median"], underpowered=c4["underpowered"])
    add("w17a_c4_d2_median_tok_s", c4["draft2"]["median"], "214.8", "record-bound",
        "W17-A analyzer c4.draft2", ["w17a_json"],
        min=c4["draft2"]["min"], max=c4["draft2"]["max"],
        ratio=c4["median_ratio_d0_over_d2"],
        drift_control=c4["drift_control_d2"]["agg_tps"])
    add("w4a_d0_stats", None, "226.1", "record-bound",
        "W4-A summary.json measurement (median/min/max/spread) + verdict claim_status; "
        "W17-A c4.reference_w4a cross-checks the same numbers",
        ["w4a_summary", "w17a_json"],
        median=raw["w4a"]["median"], min=raw["w4a"]["min"], max=raw["w4a"]["max"],
        spread_pct=raw["w4a"]["spread_pct"], claim_status=raw["w4a"]["claim_status"],
        w17_crosscheck_d0=c4["reference_w4a"]["d0"], w17_crosscheck_d2=c4["reference_w4a"]["d2"])

    c4o = raw["c4_ours"]["result"]
    cmp_ = raw["c4_ours"]["comparison"]
    add("c4_old_production_median_tok_s", c4o["agg_tps"], "218.8", "record-bound",
        "c4-steady-ours-20261215.json result.agg_tps (old production, draft2 deck)",
        ["c4_ours_20261215"], warmups=c4o["warmup_agg_tps"], window_s=c4o["window_s"],
        acceptance=c4o["acceptance"])
    add("c4_ref_same_script_median_tok_s", cmp_["reference_same_script_20261215"], "229.8",
        "prose-bound", "refwin REPORT c4_steady result (h1 REPORT re-quote); warmups in "
        "refwin REPORT result line", ["refwin_report", "h1_report"],
        warmups_text="229.4/228.4/227.7")
    add("c4_ref_published_tok_s", cmp_["reference_published_235_1"], "235.1", "record-bound",
        "comparison.reference_published_235_1 (same script/shape/flags as the 229.8 same-script "
        "run, different host and run — W34-A correction block; the +2.3% card-vs-run spread is "
        "bound as c4_published_vs_same_script)",
        ["c4_ours_20261215"])
    add("c4_old_production_vs_ref_same_script", cmp_["ratio_ours_over_reference"], "0.952",
        "record-bound", "comparison.ratio_ours_over_reference",
        ["c4_ours_20261215"])

    # --- W3-A table figures ---
    add("ref_fair_per_stream_tok_s", raw["w3a_ref_ps"], "39.37", "record-bound",
        "W3-A TABLES.txt per-stream concurrent row (median over 16 rounds)", ["w3a_tables"])
    add("ref_fair_ttft_median_s", raw["w3a_ref_ttft"], "46.03", "record-bound",
        "W3-A TABLES.txt TTFT row (median over 68 measured sessions)", ["w3a_tables"])
    add("ref_fair_decode_s_median", raw["w3a_ref_decode_s"], "6.478", "record-bound",
        "W3-A TABLES.txt decode_s row", ["w3a_tables"])
    add("ref_fair_wall_median_s", raw["w3a_ref_wall"], "52.5", "record-bound",
        "W3-A TABLES.txt wall row (baseline 37.3 s and W2-A 55.3 s are prose-bound "
        "in w3a/w2a REPORTs)", ["w3a_tables", "w3a_report", "w2a_report"])

    # --- profile captures ---
    h1 = raw["h1_ref_step"]
    add("ref_decode_step", {"busy_ms": h1["busy_ms"], "launches": h1["launches"],
                            "kernels": h1["distinct_kernels"]},
        "22.558 / 882 / 25", "record-bound",
        "h1 analysis rep_decode_step (reference steady step, 4 rows)", ["h1_analysis"])
    add("our_decode_step",
        {"busy_ms": raw["w2c_clean"]["busy_ms"], "launches": raw["w2c_clean"]["launches"],
         "kernels": 50},
        "21.432 / 1,982 / 50", "record-bound",
        "w2c analysis clean_step (busy_ms, launches); kernels=50 from w2c REPORT "
        "'1,982 launches / 50 kernels'",
        ["w2c_analysis", "w2c_report"])
    add("our_ms_per_token", round(raw["w2c_clean"]["busy_ms"] / 4, 4), "5.358",
        "record-bound", "w2c clean_step busy_ms / 4 rows (w2c REPORT prints 5.3581)",
        ["w2c_analysis"])
    add("ref_ms_per_token", round(h1["busy_ms"] / 4, 4), "5.6395", "composed",
        "h1 rep_decode_step busy_ms / 4 rows", ["h1_analysis"])
    add("per_token_ratio", round((h1["busy_ms"] / 4) / (raw["w2c_clean"]["busy_ms"] / 4), 4),
        "1.0525", "composed", "ref ms/token / our ms/token", ["h1_analysis", "w2c_analysis"])
    d = raw["w2c_drafted"]
    add("drafted_step", {"launches": d["launches"],
                         "target_launches": d["target_launches"],
                         "draft_launches": d["draft_launches"],
                         "busy_ms": d["busy_ms"],
                         "ms_per_token": round(d["busy_ms"] / 4, 4)},
        "2,114 / 132 / 22.660 / 5.665", "record-bound",
        "w2c analysis drafted_step (target program inside a drafted epoch)", ["w2c_analysis"])
    fp = raw["w2c_family_pct"]
    add("our_prefill_families",
        {"moe-experts": round(fp["moe-experts"], 1), "attention": round(fp["attention"], 1),
         "dense-matmul": round(fp["dense-matmul"], 1)},
        "36.9 / 26.6 / 16.2", "record-bound",
        "w2c prefill.family_pct rounded to 1 dp (36.92 / 26.62 / 16.2)", ["w2c_analysis"])
    sbs = raw["w2c_side_by_side"]
    add("prefill_tput_device_ours",
        {"ours_tok_s": sbs["ours"]["tokens_per_s"], "ref_tok_s": sbs["reference"]["tokens_per_s"],
         "ours_busy_s": sbs["ours"]["busy_s"], "ref_busy_s": sbs["reference"]["busy_s"]},
        "4,371 / 3,362", "record-bound",
        "w2c side_by_side.prefill tokens_per_s (device-busy basis). W34-A: the reference "
        "side is superseded for the same-workload ratio by prefill_tput_ref_same_workload "
        "(3,394); this figure stays as the side-by-side record's own rendering.",
        ["w2c_analysis"])
    add("prefill_device_busy_s",
        {"ours": round(raw["w2c_prefill"]["busy_ms"] / 1000, 6),
         "ours_w19c": raw["w19"]["prefill_device_busy_s"],
         "ref": raw["h1_ref_prefill_busy_s"]},
        "30.555 / 39.374", "record-bound",
        "w2c prefill busy_ms; w19c record prefill_device_busy_s; h1 phases[1].busy_s",
        ["w2c_analysis", "w19c_headline", "h1_analysis"])

    # --- W19-C warm window ---
    add("our_warm_ttft_s",
        {"min": raw["warm_ttft_min"], "max": raw["warm_ttft_max"],
         "per_window": raw["warm_ttft_by_window"],
         "w12a_prose_bound": "30.844-30.848 (W19-C REPORT; w12a summary is untracked)"},
        "30.77-31.24", "record-bound",
        "min/max over the three committed warm-window run files (w18a/w10a soak_r1, "
        "w9a c01_a); w12a pregen bound via W19-C REPORT prose", 
        ["w18a_soak_r1", "w10a_soak_r1", "w9a_c01_a", "w19c_report"])
    add("our_cold_activation_s", raw["w19"]["first_request_activation_s"], "5.95",
        "record-bound", "W19-C figure first_request_activation_s", ["w19c_headline"])
    add("our_prefill_epochs", raw["w19"]["prefill_epochs"], "33",
        "record-bound", "W19-C figure prefill_epochs", ["w19c_headline"])
    add("our_prefill_dispatches", raw["w2c_prefill"]["dispatches"], "70,817",
        "record-bound", "w2c prefill.dispatches", ["w2c_analysis"])

    # --- composed headline ratios ---
    rt8 = raw["w8a_rt_median"]
    rt9 = raw["w9a_rt_median"]
    rt17 = ss["median_rT"]
    base = median(a.values())
    add("final_agg_tok_s_composed",
        {"published_basis": round(164.36 / rt8, 4), "record_exact_basis": round(base / rt8, 4)},
        "167.59 / 167.60", "composed",
        "164.36 / w8a rT (published-basis) and record-exact baseline / w8a rT; "
        "sensitivity 0.006% << ±2.5% repeatability (trap 21)",
        ["attnvar_per_pair", "w8a_analyzer"])
    ref_agg = dec["ref_median_tok_s"]
    add("final_vs_ref_fair_ratio_composed",
        round((164.36 / rt8) / ref_agg, 4), "1.0648", "composed",
        "(164.36 / w8a rT) / W3-A ref fair median; +6.5% ≈ 6.48% rounded",
        ["attnvar_per_pair", "w8a_analyzer", "w3a_analysis"])
    add("old_prod_to_final_ratio_composed",
        {"ratio": round(1 / (rt9 * rt17), 4),
         "comp_w9_pct": round((1 / rt9 - 1) * 100, 4),
         "comp_w17_pct": round((1 / 0.9730 - 1) * 100, 4),
         "comp_w17_pct_exact_rT": round((1 / rt17 - 1) * 100, 4)},
        "1.0375 (+0.95%, +2.77%)", "composed",
        "1/(w9a rT × w17a rT); components as throughput, computed on the published rounded "
        "rTs (0.9906 / 0.9730); the exact w17a rT 0.972993 gives +2.78% (field "
        "comp_w17_pct_exact_rT) — the 0.01 pp difference is inside the composition's own "
        "precision. W17-A REPORT phrases its leg as a 2.7% decode-wall cut (time reduction "
        "1−rT)", ["w9a_analyzer", "w17a_json"])
    add("final_per_stream_tok_s_composed",
        round(median(a.values()) / N_SESSIONS / rt8, 4), "41.90", "composed",
        "baseline per-stream (record-exact median(a_by_cyc)/4 = 41.0905) / w8a rT; "
        "supersedes the 40.97-based 41.78 (W34-A correction: 40.97 is the c02_A "
        "single-session value)",
        ["attnvar_per_pair", "w8a_analyzer"])
    add("final_per_stream_vs_ref_ratio",
        round((median(a.values()) / N_SESSIONS / rt8) / raw["w3a_ref_ps"], 4), "1.0643",
        "composed", "final per-stream / W3-A ref per-stream median (39.37)",
        ["attnvar_per_pair", "w8a_analyzer", "w3a_tables"])

    ttft_point = 30.884   # W10-A soak_r1 session 0 (committed run file)
    add("ttft_wall_ratio",
        {"point": round(ttft_point / raw["w3a_ref_ttft"], 4),
         "lo": round(raw["warm_ttft_min"] / raw["w3a_ref_ttft"], 4),
         "hi": round(raw["warm_ttft_max"] / raw["w3a_ref_ttft"], 4),
         "gain_lo_pct": round((1 - raw["warm_ttft_max"] / raw["w3a_ref_ttft"]) * 100, 2),
         "gain_hi_pct": round((1 - raw["warm_ttft_min"] / raw["w3a_ref_ttft"]) * 100, 2)},
        "0.671 (0.668-0.679)", "composed",
        "30.884 (W10-A soak_r1 session 0) / W3-A ref TTFT median; bounds from the "
        "committed warm-window run files",
        ["w3a_tables", "w10a_soak_r1", "w18a_soak_r1", "w9a_c01_a"])
    w19busy = raw["w19"]["prefill_device_busy_s"]
    h1busy = raw["h1_ref_prefill_busy_s"]
    add("device_busy_ratio", round(w19busy / h1busy, 6), "0.776", "composed",
        "w19c record prefill_device_busy_s / h1 phases[1].busy_s (both record-bound)",
        ["w19c_headline", "h1_analysis"],
        gain_pct=round((1 - w19busy / h1busy) * 100, 1))

    # --- prefill throughput (derived from bound timings) ---
    prompt_total = PROMPT_TOKENS_PER_SESSION * N_SESSIONS
    add("prompt_tokens_4x33k", prompt_total, "133,560", "composed",
        "4 sessions × 33,390 prompt tokens (W2-A/W3-A workload definition)",
        ["w2a_analysis", "w3a_analysis"])
    # W34-A: the reference side on the SAME workload (4x33K phase, not total prefill busy)
    add("prefill_tput_ref_same_workload",
        {"ref_busy_s": raw["h1_ref_prefill_busy_4x33k_s"],
         "ref_tok_s": round(prompt_total / raw["h1_ref_prefill_busy_4x33k_s"], 1),
         "ours_busy_s": raw["w19"]["prefill_device_busy_s"],
         "ratio_tok_s": round(sbs["ours"]["tokens_per_s"]
                              / (prompt_total / raw["h1_ref_prefill_busy_4x33k_s"]), 4),
         "ratio_busy": round(raw["h1_ref_prefill_busy_4x33k_s"]
                             / raw["w19"]["prefill_device_busy_s"], 4),
         "superseded": {"ref_tok_s_total_phase": sbs["reference"]["tokens_per_s"],
                        "ref_busy_s_total_phase": sbs["reference"]["busy_s"]}},
        "3,394 (ratio 1.288)", "composed",
        "133,560 / h1 by_phase B_4x33K.busy_s (39.352327 s). Supersedes the w2c "
        "side-by-side 3,361.9/1.30, which divided the reference's TOTAL prefill busy "
        "(39.7276 s, incl. the 0.37528 s c4 startup phase) by the 4x33K token count "
        "(~0.9% inflation of the ratio).",
        ["h1_analysis", "w2c_analysis", "w19c_headline"])
    add("prefill_tput_ours_tok_s",
        {"point": round(prompt_total / ttft_point, 1),
         "lo": round(prompt_total / raw["warm_ttft_max"], 1),
         "hi": round(prompt_total / raw["warm_ttft_min"], 1)},
        "4,325 (4,274-4,340)", "derived",
        "133,560 / warm TTFT bounds (wall basis)",
        ["w10a_soak_r1", "w18a_soak_r1", "w9a_c01_a"])
    ref_tput = prompt_total / raw["w3a_ref_ttft"]
    add("prefill_tput_ref_tok_s",
        {"tok_s": round(ref_tput, 1),
         "ratio_vs_ours": round((prompt_total / ttft_point) / ref_tput, 4)},
        "2,902 (ratio 1.49)", "derived",
        "133,560 / W3-A ref TTFT median; ratio vs our point",
        ["w3a_tables", "w10a_soak_r1"])

    # --- c4 ratios ---
    add("c4_final_vs_ref_same_script",
        round(c4["draft0"]["median"] / cmp_["reference_same_script_20261215"], 4), "0.984",
        "composed", "W17-A d0 median / same-script ref 229.8 (underpowered arms; direction "
        "only)", ["w17a_json", "c4_ours_20261215"],
        deficit_pct=round((1 - c4["draft0"]["median"] /
                           cmp_["reference_same_script_20261215"]) * 100, 1))
    add("c4_final_vs_published",
        round(c4["draft0"]["median"] / cmp_["reference_published_235_1"], 4), "0.962",
        "composed", "W17-A d0 median / published 235.1 (same script/shape/flags, different "
        "run/host — cross-card comparison, not a code result)", ["w17a_json", "c4_ours_20261215"],
        deficit_pct=round((1 - c4["draft0"]["median"] /
                           cmp_["reference_published_235_1"]) * 100, 1))
    # W34-A: the published-vs-same-script spread that makes the "~6% under" framing
    # a cross-card comparison
    add("c4_published_vs_same_script",
        {"ratio": round(cmp_["reference_published_235_1"]
                        / cmp_["reference_same_script_20261215"], 4),
         "card_spread_pct": round((cmp_["reference_published_235_1"]
                                   / cmp_["reference_same_script_20261215"] - 1) * 100, 1),
         "old_vs_published_pct": round((1 - c4o["agg_tps"]
                                        / cmp_["reference_published_235_1"]) * 100, 1),
         "warmup_vs_published_pct": round((1 - max(c4o["warmup_agg_tps"])
                                           / cmp_["reference_published_235_1"]) * 100, 1)},
        "1.023 (+2.3%)", "composed",
        "published 235.1 / same-script 229.8 = the card-vs-run spread; the '~6% under' "
        "framings (old 218.8 and warmup 220.6 vs published 235.1) are cross-card "
        "comparisons, not code results",
        ["c4_ours_20261215"])

    # --- launch ledger / structure ---
    add("w8a_launch_ledger",
        {"verify_pristine": raw["ledger_verify_pristine"],
         "verify_combined": raw["ledger_verify_combined"],
         "launch_pristine": raw["ledger_launch_pristine"],
         "launch_combined": raw["ledger_launch_combined"],
         "walk_pristine": raw["ledger_walk_pristine"],
         "walk_combined": raw["ledger_walk_combined"]},
        "5,158→4,974 / 8,239→7,863 / 1,979→1,795", "record-bound",
        "W8-A build/ledger-final.txt fail-closed counts", ["w8a_ledger"])
    # W34-A: the advance-band row, brace-matched from the committed programs
    ac_p = raw["advance_counts_pristine"]
    ac_c = raw["advance_counts_combined"]
    add("w8a_advance_fusible_counts",
        {"pristine_t4": ac_p["t4"], "pristine_fused": ac_p["fused"],
         "pristine_bf16": ac_p["bf16"],
         "pristine_bf16_w4sep_guarded": ac_p["bf16_w4sep_guarded"],
         "pristine_total": ac_p["t4"] + ac_p["fused"] + ac_p["bf16"],
         "combined_t4": ac_c["t4"], "combined_fused": ac_c["fused"],
         "combined_bf16": ac_c["bf16"],
         "combined_bf16_w4sep_guarded": ac_c["bf16_w4sep_guarded"],
         "combined_total": ac_c["t4"] + ac_c["fused"] + ac_c["bf16"],
         "delta": (ac_c["t4"] + ac_c["fused"] + ac_c["bf16"])
                  - (ac_p["t4"] + ac_p["fused"] + ac_p["bf16"]),
         "ledger_advance_pristine": raw["ledger_advance_pristine"],
         "ledger_advance_combined": raw["ledger_advance_combined"],
         "ledger_advance_delta": (raw["ledger_advance_combined"]
                                  - raw["ledger_advance_pristine"])},
        "304 → 112 (−192)", "record-bound",
        "brace-matched @llm_advance kernel.launch sites in the two committed programs "
        "(step0-pristine.loom = 113c95b7, casper-deployed.w8a-combined.loom = 534f6e73); "
        "delta cross-checked against ledger-final.txt advance band (4021→3829). "
        "W34-A correction: 304→48 was the 2≤t≤4 runtime figure (the 64 bf16 sites are "
        "guarded by scf.if %w4sep = t==1 or t>4 and do not launch at 2≤t≤4); the static "
        "ledger figure is 304→112, −192.",
        ["w8a_pristine_program", "w8a_combined_program", "w8a_ledger"])
    add("final_program_size", {"lines": 84701, "bytes": 5904465}, "84,701 lines / 5,904,465 B",
        "prose-bound", "W8-A REPORT (equals live casper program per W26-D audit)",
        ["w8a_report"])
    add("launch_count_ratios",
        {"dynamic": round(1982 / 882, 4), "static_walk": round(1795 / 882, 4)},
        "2.25× / 2.04×", "composed",
        "our launches (dynamic capture 1,982; static walk 1,795) / reference 882",
        ["w2c_analysis", "w8a_ledger", "h1_analysis"])

    # --- verification ---
    add("exp2_bit_identical_rows",
        {"captured": raw["exp2"]["rows_planned_vs_captured"]["captured"],
         "planned": raw["exp2"]["rows_planned_vs_captured"]["planned"]},
        "72/72", "record-bound",
        "W25-A EXP-2 verdict record rows_planned_vs_captured", ["w25a_exp2_verdict"])
    add("fp8_kl_mean",
        {"mean": raw["w24a"]["mean"], "band": raw["w24a_band"],
         "delta_pct": round((raw["w24a"]["mean"] / raw["w24a_band"] - 1) * 100, 4)},
        "0.0028233 vs 0.0028036 (+0.70%)", "record-bound",
        "W24-A verdict M1_verdict.mean and band; delta computed",
        ["w24a_kl_verdict"])
    add("fp8_top1_agreement", raw["w24a"]["top1_agreement"], "359/360 = 99.722%",
        "record-bound", "W24-A verdict M1_verdict.top1_agreement", ["w24a_kl_verdict"])
    add("fp8_v2_adjudication", "PASS", "rule v2 PASS", "record-bound",
        "W26-C readjudication v2_adjudication (rule v2, ledger row 23)",
        ["w26c_readjudication"],
        v2_contains_pass="PASS" in json.dumps(raw["w26c_v2"]))

    # --- APU surface (generated doc) ---
    add("apu_drafter", {"d0": 29.45, "d2": 26.79, "acceptance_pct": 46.3,
                        "cost_pct": round((1 - 26.79 / 29.45) * 100, 2)},
        "29.45 / 26.79 / 46.3 / 9.0%", "prose-bound",
        "BENCH-RECORD drafter table (generated doc; cost = 1 − 26.79/29.45)",
        ["bench_record"])
    add("apu_roofline", {"decode": [98.5, 76.8, 84.5], "decode196k": [40.6, 37.0, 37.8],
                         "prefill196k": [4607.4, 2048.1, 2792.8],
                         "four_stream": [181.9, 154.6, 172.8]},
        "see §11", "prose-bound", "BENCH-RECORD roofline table rows", ["bench_record"])

    # --- refuted / passenger levers ---
    add("nth_refutation_pct", -5.783, "−5.783%", "prose-bound",
        "WALL-TIME-MODEL NTH: paired median −5.783%, 2/16 favour NT", ["wall_time_model"])
    add("o3_span_effect_ms", -0.039, "−0.039 ms (−0.17%)", "prose-bound",
        "W26-C REPORT row: expected span effect below noise floor", ["w26c_report"])
    add("attnvar_verdicts", raw["attn_verdicts"], "0.9983 / 0.9945", "record-bound",
        "attnvar per_pair.json verdicts B/C medians (INCONCLUSIVE, not shipped)",
        ["attnvar_per_pair"])

    # --- W34-A: fp8 hardware asymmetry and the rebase trade (research docs, prose-bound) ---
    add("hw_fp8_asymmetry",
        {"gfx1201_fp8_cvt": "all four (v_cvt_f32_fp8, v_cvt_pk_fp8_f32, v_cvt_f32_bf8, "
                            "v_cvt_pk_bf8_f32)",
         "gfx1151_fp8_cvt": "none", "int8_path": "supported on both"},
        "see \u00a76.1", "prose-bound",
        "FP8-EMULATION-AUDIT isa-probe table; re-verified 2026-12-17 with "
        "lean-kernel:scripts/isa-probe.py (identical)", ["fp8_emulation_audit"])
    add("fp8_emul_cost_pct",
        {"core": 15.36, "with_perm": 18.69, "wmma": 4.01},
        "15.4-18.7% vs wmma 4.01%", "prose-bound",
        "audit \u00a73: flash2_far 8k-prefill wave-instruction shares (core without perm, "
        "18.69 with)", ["fp8_emulation_audit"])
    add("ref_f16_kv_geometry",
        {"ref_b_per_pos": 32768, "ours_b_per_pos": 16384, "ratio": 2.0,
         "ref_ctx": 262144, "ref_kv_gb_at_ctx": 8.6},
        "see \u00a76.1", "prose-bound",
        "FP8-VS-F16 \u00a71/\u00a72: the reference program is f16 throughout, arena 2x ours; "
        "262,144 x 32,768 B = 8.6 GB at its own context", ["fp8_vs_f16_rebase"])
    add("ref_deck_draft_geometry",
        {"draft_kernels": 85, "acceptance": "0.55-0.69", "draft_depth_default": 3,
         "draft_value_pct": 13},
        "see \u00a76.2", "prose-bound",
        "FP8-VS-F16 \u00a72: 85 draft-path kernels, acceptance 0.55-0.69 vs our 0.46, "
        "draft_depth 3 default, worth ~+13% on their drafted arm", ["fp8_vs_f16_rebase"])
    add("ref_4x192k_f16_pool_fit",
        {"f16_arena_gb": 25.8, "live_pool_mib": 32256, "doc_pool_gib_stale": 28,
         "fit": "determined (W35-A): f16 KV at 4x192K does not fit the live 32,256 MiB pool "
                "beside the recorded 17.385 GB weight set (over by 8.69 GiB); fp8 fits "
                "(28.19 GiB total) — see ref_4x192k_pool_fit_arithmetic for the composition"},
        "see \u00a76.1", "prose-bound",
        "FP8-VS-F16 \u00a71 computed against a 28 GiB pool; the live pool is 32,256 MiB "
        "(ledger rows 13-14). W35-A: the fit is no longer undetermined — the weight set is "
        "recorded (w19c weight_set_bytes) and the arithmetic composes (next figure)",
        ["fp8_vs_f16_rebase"])
    # W35-A: the composed pool-fit arithmetic (replaces the "undetermined" verdict)
    ws = raw["w19_weight_set_bytes"]
    rows = raw["prod_deck"]["rows"]
    ctx = raw["prod_deck"]["context_capacity"]
    positions = rows * ctx
    pool_bytes = 32256 * 1048576          # ledger rows 13-14: --memory_bytes=32256mib
    f16_kv = positions * 32768            # FP8-VS-F16 §1: reference f16 B/position
    fp8_kv = positions * 16384            # deployed fp8 B/position (16 planes x 1,024 B)
    f16_tot = ws + f16_kv
    fp8_tot = ws + fp8_kv
    GiB = 2 ** 30
    add("ref_4x192k_pool_fit_arithmetic",
        {"positions": positions, "deck_rows": rows, "deck_context_capacity": ctx,
         "weight_set_bytes": ws, "weight_set_gb": round(ws / 1e9, 3),
         "f16_b_per_pos": 32768, "fp8_b_per_pos": 16384,
         "f16_kv_bytes": f16_kv, "fp8_kv_bytes": fp8_kv,
         "pool_mib": 32256, "pool_bytes": pool_bytes,
         "f16_total_bytes": f16_tot, "f16_total_gib": round(f16_tot / GiB, 2),
         "f16_over_pool_bytes": f16_tot - pool_bytes,
         "f16_over_pool_gib": round((f16_tot - pool_bytes) / GiB, 2),
         "fp8_total_bytes": fp8_tot, "fp8_total_gib": round(fp8_tot / GiB, 2),
         "fp8_headroom_bytes": pool_bytes - fp8_tot,
         "fp8_headroom_gib": round((pool_bytes - fp8_tot) / GiB, 2),
         "fit": "f16 does not fit; fp8 is the only format that fits at 4x192K"},
        "see \u00a76.1", "composed",
        "positions = deck rows x context_capacity (prod-deck.json ab5de9d3: 4 x 196,608 = "
        "786,432; the live 7581042b deck keeps both fields); weight set = w19c record figure "
        "weight_set_bytes (first-touch committed_bytes, WARM-PROBE.md \u00a73: "
        "17,384,951,808 B); KV = positions x B/position (32,768 f16 / 16,384 fp8, "
        "FP8-VS-F16 \u00a71); pool = 32,256 MiB = 33,822,867,456 B (ledger rows 13-14); "
        "memory_bytes covers weights plus KV (FP8-RESULTS lesson 2). Cross-check: fp8 total "
        "28.19 GiB matches the observed draft_depth-0 commit at 4x193,001 (ledger row 13)",
        ["w19c_headline", "w10a_prod_deck", "fp8_vs_f16_rebase", "fp8_results", "w19w_warm_probe"])

    # --- prose-bound report figures (tokens rendered in the report) ---
    add("baseline_per_stream_tok_s", round(median(a.values()) / N_SESSIONS, 4), "41.09",
        "record-bound",
        "median of the 16 adjudicated arm-A cycles / 4 (per_pair.json a_by_cyc = "
        "164.36185/4 = 41.0905); the median of the 64 adjudicated sessions' per-session "
        "rates (runs/c*_A.summary.json, cycles 2-17) is 41.0905 — the two agree. "
        "W34-A correction: W3-A's '~40.97' is the c02_A single-session value and is "
        "superseded as the baseline figure (kept as w2a_per_stream_pair).",
        ["attnvar_per_pair"])
    add("w2a_per_stream_pair", 40.97, "40.69 vs 40.97", "prose-bound",
        "W2-A fixed-pool artifact pairing (W2-A REPORT '40.69 vs 40.97'); W3-A REPORT's "
        "'39.37 vs 40.97' — both quote the c02_A-era single-session value; retained only "
        "as the W2-A pairing, superseded as the baseline by baseline_per_stream_tok_s",
        ["w2a_report", "w3a_report"])
    add("our_prefill_device_bound", "98-99%", "98-99%", "prose-bound",
        "W19-C REPORT: wall prefill is 98-99% device-bound", ["w19c_report"])
    add("our_prefill_host_overlap_s", 0.17, "<=0.17 s", "prose-bound",
        "W19-C REPORT: prefill host overlap buys <=0.17 s", ["w19c_report"])
    add("w4e_function_table", {"gemv": [310, 48], "norm": [252, 53],
                               "mix_conv_commit": [667, 196], "loop_ctrl": [192, 96],
                               "activation_quant": [52, 0], "attention_core": [192, 192]},
        "see §5", "prose-bound", "W4-E REPORT matched-function launch table",
        ["w4e_report"])
    add("w9a_g1b_acceptance", 0.8144, "81.4%", "prose-bound",
        "W9-A REPORT G1b: 158/194 = 0.8144 accepted drafts (draft2 deck)", ["w9a_report"])
    add("w17a_gap_census_ms", {"min": 38.5, "max": 62.6}, "38.5-62.6 ms", "prose-bound",
        "W17-A REPORT gap census: one 38.5–62.6 ms device-idle gap per drafted epoch "
        "(bundle not committed; REPORT prose)", ["w17a_report"])

    # --- pins ---
    add("pins", {
        "program": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
        "program_prev": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
        "deck": "7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e",
        "deck_prev": "ab5de9d3…", "prepare": "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
        "dropin": "7c5804bf…", "f16_twin": "a9a9bd03", "o3": "ee46b315", "rowscale": "590f8834",
    }, "see pin table", "external-doc",
        "lean-kernel:docs/34-DEPLOYMENT-LEDGER.md rows 20/21 (other tree; not hash-bound here)",
        [])
    return F


# ---------------------------------------------------------------- checks
# (figure id, field, want, tol) — got is read from the figure's fields.

SELF_CHECKS = [
    ("baseline_agg_tok_s",              "value", 164.36,   0.005),
    ("baseline_agg_tok_s",              "min",   160.80,   0.005),
    ("baseline_agg_tok_s",              "max",   166.28,   0.005),
    ("ref_fair_agg_tok_s",              "value", 157.40,   0.005),
    ("ref_fair_ratio",                  "value", 0.9576,   0.00005),
    ("w2a_fixed_pool_agg_tok_s",        "value", 201.97,   0.005),
    ("w2a_ratio",                       "value", 1.2288,   0.00005),
    ("w8a_decode_time_ratio",           "value", 0.9807,   1e-9),
    ("w8a_decode_time_ratio",           "favouring", 16,   0),
    ("w9a_decode_time_ratio",           "value", 0.9906,   1e-9),
    ("w9a_decode_time_ratio",           "favouring", 14,   0),
    ("w9a_decode_time_ratio",           "arm_a_agg_median", 161.4, 0.05),
    ("w17a_decode_time_ratio",          "value", 0.9730,   0.00005),
    ("w17a_decode_time_ratio",          "favouring", 16,   0),
    ("w17a_decode_time_ratio",          "rT_min", 0.9504,  0.00005),
    ("w17a_decode_time_ratio",          "rT_max", 0.9932,  0.00005),
    ("w17a_rttft_median",               "value", 0.9967,   0.001),
    ("w17a_draft_acceptance_rows4",     "accepted", 0,     0),
    ("w17a_draft_acceptance_rows4",     "proposed", 32512, 0),
    ("w17a_draft_acceptance_rows1",     "rate",  0.7624,   0.00005),
    ("w17a_c4_d0_median_tok_s",         "value", 226.1,    1e-9),
    ("w17a_c4_d0_median_tok_s",         "min",   222.8,    1e-9),
    ("w17a_c4_d0_median_tok_s",         "max",   237.7,    1e-9),
    ("w17a_c4_d0_median_tok_s",         "spread_pct", 6.59, 0.005),
    ("w17a_c4_d2_median_tok_s",         "value", 214.8,    1e-9),
    ("w17a_c4_d2_median_tok_s",         "ratio", 1.0526,   0.00005),
    ("w17a_c4_d2_median_tok_s",         "drift_control", 218.3, 0.05),
    ("w4a_d0_stats",                    "median", 226.1,   1e-9),
    ("w4a_d0_stats",                    "min",   219.9,    1e-9),
    ("w4a_d0_stats",                    "max",   232.8,    1e-9),
    ("w4a_d0_stats",                    "spread_pct", 5.71, 0.005),
    ("c4_old_production_median_tok_s",  "value", 218.8,    1e-9),
    ("c4_old_production_vs_ref_same_script", "value", 0.952, 0.0005),
    ("c4_ref_published_tok_s",          "value", 235.1,    1e-9),
    ("ref_fair_per_stream_tok_s",       "value", 39.37,    0.005),
    ("ref_fair_ttft_median_s",          "value", 46.03,    0.005),
    ("ref_fair_decode_s_median",        "value", 6.478,    0.0005),
    ("ref_fair_wall_median_s",          "value", 52.5,     0.05),
    ("our_ms_per_token",                "value", 5.358,    0.0005),
    ("ref_ms_per_token",                "value", 5.6395,   0.0005),
    ("per_token_ratio",                 "value", 1.0525,   0.00005),
    ("drafted_step",                    "launches", 2114,  0),
    ("drafted_step",                    "draft_launches", 132, 0),
    ("drafted_step",                    "target_launches", 1982, 0),
    ("drafted_step",                    "busy_ms", 22.66,  0.005),
    ("drafted_step",                    "ms_per_token", 5.665, 0.0005),
    ("our_decode_step",                 "busy_ms", 21.432, 0.0005),
    ("our_decode_step",                 "launches", 1982,  0),
    ("ref_decode_step",                 "busy_ms", 22.558, 0.0005),
    ("ref_decode_step",                 "launches", 882,   0),
    ("ref_decode_step",                 "kernels", 25,     0),
    ("prefill_device_busy_s",           "ours_w19c", 30.555, 0.0005),
    ("prefill_device_busy_s",           "ref", 39.374,     0.0005),
    ("device_busy_ratio",               "value", 0.776,    0.0005),
    ("device_busy_ratio",               "gain_pct", 22.4,  0.05),
    ("our_warm_ttft_s",                 "min",   30.771,   0.0005),
    ("our_warm_ttft_s",                 "max",   31.249,   0.0005),
    ("our_cold_activation_s",           "value", 5.95,     0.005),
    ("our_prefill_epochs",              "value", 33,       0),
    ("our_prefill_dispatches",          "value", 70817,    0),
    ("final_agg_tok_s_composed",        "published_basis", 167.59, 0.005),
    ("final_agg_tok_s_composed",        "record_exact_basis", 167.60, 0.005),
    ("final_vs_ref_fair_ratio_composed","value", 1.0648,   0.00005),
    ("old_prod_to_final_ratio_composed","ratio", 1.0375,   0.00005),
    ("old_prod_to_final_ratio_composed","comp_w9_pct", 0.95, 0.005),
    ("old_prod_to_final_ratio_composed","comp_w17_pct", 2.77, 0.005),
    ("final_per_stream_tok_s_composed", "value", 41.8991,  0.005),
    ("final_per_stream_vs_ref_ratio",   "value", 1.0643,    0.0005),
    ("baseline_per_stream_tok_s",       "value", 41.0905,   0.0005),
    ("ttft_wall_ratio",                 "point", 0.671,    0.0005),
    ("ttft_wall_ratio",                 "lo",    0.668,    0.0005),
    ("ttft_wall_ratio",                 "hi",    0.679,    0.0005),
    ("ttft_wall_ratio",                 "gain_lo_pct", 32.1, 0.1),
    ("ttft_wall_ratio",                 "gain_hi_pct", 33.2, 0.1),
    ("prefill_tput_ours_tok_s",         "point", 4325,     0.5),
    ("prefill_tput_ours_tok_s",         "lo",    4274,     0.5),
    ("prefill_tput_ours_tok_s",         "hi",    4340,     0.5),
    ("prefill_tput_ref_tok_s",          "tok_s", 2902,     0.5),
    ("prefill_tput_ref_tok_s",          "ratio_vs_ours", 1.49, 0.005),
    ("prefill_tput_device_ours",        "ours_tok_s", 4371, 0.5),
    ("prefill_tput_device_ours",        "ref_tok_s", 3362, 0.5),
    ("c4_final_vs_ref_same_script",     "value", 0.984,    0.0005),
    ("c4_final_vs_published",           "value", 0.962,    0.0005),
    ("w8a_launch_ledger",               "verify_pristine", 5158, 0),
    ("w8a_launch_ledger",               "verify_combined", 4974, 0),
    ("w8a_launch_ledger",               "launch_pristine", 8239, 0),
    ("w8a_launch_ledger",               "launch_combined", 7863, 0),
    ("w8a_launch_ledger",               "walk_pristine", 1979, 0),
    ("w8a_launch_ledger",               "walk_combined", 1795, 0),
    # W34-A: advance-band fusible launch counts (brace-matched programs)
    ("w8a_advance_fusible_counts",      "pristine_t4", 240, 0),
    ("w8a_advance_fusible_counts",      "pristine_fused", 0, 0),
    ("w8a_advance_fusible_counts",      "pristine_bf16", 64, 0),
    ("w8a_advance_fusible_counts",      "pristine_bf16_w4sep_guarded", 0, 0),
    ("w8a_advance_fusible_counts",      "pristine_total", 304, 0),
    ("w8a_advance_fusible_counts",      "combined_t4", 0, 0),
    ("w8a_advance_fusible_counts",      "combined_fused", 48, 0),
    ("w8a_advance_fusible_counts",      "combined_bf16", 64, 0),
    ("w8a_advance_fusible_counts",      "combined_bf16_w4sep_guarded", 64, 0),
    ("w8a_advance_fusible_counts",      "combined_total", 112, 0),
    ("w8a_advance_fusible_counts",      "delta", -192, 0),
    ("w8a_advance_fusible_counts",      "ledger_advance_pristine", 4021, 0),
    ("w8a_advance_fusible_counts",      "ledger_advance_combined", 3829, 0),
    ("w8a_advance_fusible_counts",      "ledger_advance_delta", -192, 0),
    # W34-A: same-workload prefill ratio and the published-vs-same-script spread
    ("prefill_tput_ref_same_workload",  "ref_tok_s", 3394.0, 0.5),
    ("prefill_tput_ref_same_workload",  "ratio_tok_s", 1.2879, 0.0005),
    ("c4_published_vs_same_script",     "ratio", 1.0231, 0.0005),
    ("c4_published_vs_same_script",     "card_spread_pct", 2.3, 0.05),
    ("c4_published_vs_same_script",     "old_vs_published_pct", 6.9, 0.05),
    ("c4_published_vs_same_script",     "warmup_vs_published_pct", 6.2, 0.05),
    ("launch_count_ratios",             "dynamic", 2.25,   0.005),
    ("launch_count_ratios",             "static_walk", 2.04, 0.005),
    ("exp2_bit_identical_rows",         "captured", 72,    0),
    ("exp2_bit_identical_rows",         "planned", 72,     0),
    ("fp8_kl_mean",                     "mean", 0.0028233, 5e-8),
    ("fp8_kl_mean",                     "band", 0.0028036, 1e-9),
    ("fp8_kl_mean",                     "delta_pct", 0.70, 0.005),
    ("fp8_v2_adjudication",             "v2_contains_pass", True, 0),
    ("apu_drafter",                     "cost_pct", 9.0,   0.05),
    ("attnvar_verdicts",                "B", 0.9983,       0.00005),
    ("attnvar_verdicts",                "C", 0.9945,       0.00005),
    ("prompt_tokens_4x33k",             "value", 133560,   0),
    # W35-A: the composed 4x192K pool-fit arithmetic
    ("ref_4x192k_pool_fit_arithmetic",  "positions", 786432, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "deck_rows", 4, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "deck_context_capacity", 196608, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "weight_set_bytes", 17384951808, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "f16_kv_bytes", 25769803776, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "fp8_kv_bytes", 12884901888, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "pool_bytes", 33822867456, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "f16_total_bytes", 43154755584, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "f16_total_gib", 40.19, 0.005),
    ("ref_4x192k_pool_fit_arithmetic",  "f16_over_pool_bytes", 9331888128, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "f16_over_pool_gib", 8.69, 0.005),
    ("ref_4x192k_pool_fit_arithmetic",  "fp8_total_bytes", 30269853696, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "fp8_total_gib", 28.19, 0.005),
    ("ref_4x192k_pool_fit_arithmetic",  "fp8_headroom_bytes", 3553013760, 0),
    ("ref_4x192k_pool_fit_arithmetic",  "fp8_headroom_gib", 3.31, 0.005),
]


def run_selfchecks(figs):
    by_id = {f["id"]: f for f in figs}
    fails = []
    for fid, field, want, tol in SELF_CHECKS:
        f = by_id.get(fid)
        if f is None:
            fails.append(f"{fid}: missing figure")
            continue
        got = f.get(field)
        if got is None and isinstance(f.get("value"), dict):
            got = f["value"].get(field)
        if got is None:
            fails.append(f"{fid}.{field}: missing")
            continue
        if isinstance(want, bool):
            if got is not want:
                fails.append(f"{fid}.{field}: got {got!r}, want {want!r}")
        elif tol == 0:
            if got != want:
                fails.append(f"{fid}.{field}: got {got}, want {want}")
        else:
            if abs(float(got) - want) > tol:
                fails.append(f"{fid}.{field}: got {got}, want {want} ±{tol}")
    return fails


def run_token_checks(figs, report_text):
    fails = []
    known = {f["id"] for f in figs}
    for fid, tokens in REPORT_TOKENS.items():
        if fid not in known:
            fails.append(f"token-check: unknown figure id {fid}")
            continue
        for tok in tokens:
            if tok not in report_text:
                fails.append(f"{fid}: token not found in report: {tok!r}")
    return fails


def run_prose_checks():
    fails = []
    for name, sub in PROSE_ANCHORS:
        text = (ROOT / SOURCES[name]).read_text()
        if sub not in text:
            fails.append(f"prose anchor {name}: {sub!r} not found")
    return fails


def run_source_sha_checks(pinned):
    fails = []
    for name, rel in SOURCES.items():
        actual = sha256_of(ROOT / rel)
        if name in pinned and pinned[name] != actual:
            fails.append(f"source drift {name} ({rel}): pinned {pinned[name][:16]}…, "
                         f"actual {actual[:16]}…")
    return fails


def compare_records(old, new):
    fails = []
    old_figs = {f["id"]: f for f in old["figures"]}
    new_figs = {f["id"]: f for f in new["figures"]}
    for fid, of in old_figs.items():
        nf = new_figs.get(fid)
        if nf is None:
            fails.append(f"record figure {fid} disappeared")
            continue
        for k in ("value", "reported", "status"):
            if of.get(k) != nf.get(k):
                fails.append(f"record figure {fid}.{k}: {of.get(k)!r} -> {nf.get(k)!r}")
        for k, ov in of.items():
            if k in ("value", "reported", "status", "derivation", "sources", "id"):
                continue
            nv = nf.get(k)
            if isinstance(ov, float) and isinstance(nv, float):
                if abs(ov - nv) > 1e-9:
                    fails.append(f"record figure {fid}.{k}: {ov} -> {nv}")
            elif ov != nv:
                fails.append(f"record figure {fid}.{k}: {ov!r} -> {nv!r}")
    for fid in new_figs:
        if fid not in old_figs:
            fails.append(f"record figure {fid} is new (not in committed record)")
    old_src = old.get("source_sha256", {})
    for name, sha in old_src.items():
        if name in SOURCES:
            actual = sha256_of(ROOT / SOURCES[name])
            if actual != sha:
                fails.append(f"record source {name} ({SOURCES[name]}) drifted: "
                             f"{sha[:16]}… -> {actual[:16]}…")
    return fails


# ---------------------------------------------------------------- modes

def main():
    args = sys.argv[1:]
    check = "--check" in args
    selftest = "--selftest" in args

    if selftest:
        return selftest_mode()

    raw = build_raw()
    figs = derive(raw)
    report_text = REPORT.read_text()

    fails = []
    fails += run_selfchecks(figs)
    fails += run_token_checks(figs, report_text)
    fails += run_prose_checks()
    if fails:
        print("BIND FAILURES (%d):" % len(fails))
        for f in fails:
            print("  -", f)
        return 1

    source_shas = {name: sha256_of(ROOT / rel) for name, rel in SOURCES.items()}

    if check:
        if not RECORD.exists():
            print(f"CHECK FAIL: {RECORD} does not exist; run bind mode first")
            return 1
        committed = json.loads(RECORD.read_text())
        fails = compare_records(committed, None) if False else compare_records(
            committed, {"figures": figs})
        fails += run_source_sha_checks(committed.get("source_sha256", {}))
        if fails:
            print("CHECK FAILURES (%d):" % len(fails))
            for f in fails:
                print("  -", f)
            return 1
        print(f"CHECK OK: {len(figs)} figures and {len(source_shas)} sources match the "
              f"committed record; all prose anchors present; all report tokens present")
        return 0

    record = {
        "schema": "final-report-figures/1",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "tools/c2/refbase-20261215/bind_final_report.py",
        "report": str(REPORT.relative_to(ROOT)),
        "note": "Every figure of FINAL-REPORT-20261217.md, re-derived from the committed "
                "sources below. record-bound = read from a record JSON; prose-bound = a "
                "quoted substring must still exist in the named committed doc; composed = "
                "arithmetic over bound inputs (formula in derivation); external-doc = "
                "other tree, cited not hashed. --check re-derives and re-hashes "
                "everything; --selftest runs planted-drift negative controls.",
        "source_sha256": source_shas,
        "figures": figs,
    }
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, indent=2) + "\n")
    print(f"BIND OK: {len(figs)} figures derived, self-checked, prose anchors present, "
          f"report tokens present -> {RECORD.relative_to(ROOT)}")
    return 0


def selftest_mode():
    """Negative controls: plant drift at each layer, require the binder to fail."""
    raw0 = build_raw()
    figs0 = derive(raw0)
    report_text = REPORT.read_text()
    controls = []

    # control 1: source raw-value drift (W8-A ratio 0.9807 -> 0.9817)
    raw1 = build_raw(inject={"w8a_rt_median": 0.9817})
    f1 = run_selfchecks(derive(raw1))
    controls.append(("source drift (w8a rT)", len(f1) > 0, f1[:2]))

    # control 2: composed-figure drift (final aggregate 167.59 -> 168.00)
    figs2 = derive(raw0)
    for f in figs2:
        if f["id"] == "final_agg_tok_s_composed":
            f["published_basis"] = 168.00
    f2 = run_selfchecks(figs2)
    controls.append(("composed figure drift", len(f2) > 0, f2[:2]))

    # control 3: record-value drift (committed figure value differs)
    old = json.loads(json.dumps({"figures": figs0}))
    for f in old["figures"]:
        if f["id"] == "baseline_agg_tok_s":
            f["value"] = 165.0
    new = {"figures": figs0}
    f3 = compare_records(old, new)
    controls.append(("record value drift", len(f3) > 0, f3[:2]))

    # control 4: report-token drift (remove a token from the report text)
    f4 = run_token_checks(figs0, report_text.replace("164.36", "XXX"))
    controls.append(("report token drift", len(f4) > 0, f4[:2]))

    # control 5: source-sha drift (fake pinned sha)
    f5 = run_source_sha_checks({"w8a_analyzer": "0" * 64})
    controls.append(("source sha drift", len(f5) > 0, f5[:2]))

    # positive control: the real derivation must pass everything
    pos = (not run_selfchecks(figs0) and not run_token_checks(figs0, report_text)
           and not run_prose_checks())
    controls.append(("positive (clean derivation passes)", pos, []))

    ok = True
    for name, fired, detail in controls:
        status = "OK" if fired else "FAIL"
        if not fired:
            ok = False
        print(f"  [{status}] {name}" + (f"  {detail}" if detail and not fired else ""))
    print("SELFTEST", "PASS" if ok else "FAIL", f"({sum(1 for _, f, _ in controls if f)}/{len(controls)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())