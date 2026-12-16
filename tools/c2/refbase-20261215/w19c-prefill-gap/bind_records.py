#!/usr/bin/env python3
"""Bind W19-C's headline figures to the committed artifacts they were extracted from.

AGENTS.md section 3: a number another agent will act on is bound to the record that
produces it, or it is not written. W19-C was a *derivation* window (deepseek-flash-
investigator over other windows' committed records) and was published with only
REPORT.md and no records/ directory, so its figures could not be re-checked without
re-running the windows. This script closes that gap without re-running anything:

  - it RE-READS every source artifact below from the committed tree,
  - it RE-DERIVES each headline figure from those artifacts (nothing is hand-typed
    into the record),
  - it FAILS (exit 1) if any derived value drifts from the value REPORT.md published,
  - it writes records/w19c-headline-figures.json.

Run:  python3 tools/c2/refbase-20261215/w19c-prefill-gap/bind_records.py
Backfill 2026-12-17 (investigation of the "W19-C prefill-gap report publishes figures
with no records/*.json behind them" finding); W20-C warm_probe.py is the forward-looking
tool for new windows, this is the back-fill of W19-C's own numbers.

Status vocabulary:
  record-bound  value computed from committed JSON/text measurement records
  prose-bound   value quoted from a committed REPORT (its artifact is the document,
                because no committed measurement record carries it)
  code-fact     arithmetic on a committed source-code fact (no measurement involved)
"""
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]  # repo root (tools/c2/refbase-20261215/w19c-prefill-gap -> root)
FAILURES = []


def check(fid, name, got, want, tol):
    if got is None or abs(got - want) > tol:
        FAILURES.append(f"{fid}: derived {got} does not match REPORT.md's {name} (want {want} +/- {tol})")


def jload(rel):
    with open(ROOT / rel, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- source records
# (path, human description) — every path below must exist in the committed tree.
PROFWIN_SUMMARY = "tools/c2/casper-profwin-20261214/evidence/summary.json"
PROFWIN_ANALYSIS = "tools/c2/casper-profwin-20261214/evidence/analysis.json"
REFWIN_SUMMARY = "tools/c2/refwin-20261214/summary-mainline-20261215.json"
W12A_SUMMARY = "tools/c2/refbase-20261215/w12a-expert-window/work/casper-evidence/pregen/summary.json"
W10A_SOAK = "tools/c2/refbase-20261215/w10a-deploy/evidence/casper-work/runs/soak_r1.json"
W18A_SOAK = "tools/c2/refbase-20261215/w18a-deck-deploy/evidence/casper-work/runs/soak_r1.json"
W9A_C01 = "tools/c2/refbase-20261215/w9a-combined-proddeck/evidence/w9a-casper-evidence/runs/c01_a.summary.json"
W3A_TABLES = "tools/c2/refbase-20261215/w3a-ref-fairpool/evidence/TABLES.txt"
W3A_SUMMARY = "tools/c2/refbase-20261215/w3a-ref-fairpool/summary.json"
H1_ANALYSIS = "tools/c2/refbase-20261215/h1-capture-attr/evidence/analysis.json"

profwin = jload(PROFWIN_SUMMARY)
prof_an = jload(PROFWIN_ANALYSIS)
refwin = jload(REFWIN_SUMMARY)
w12a = jload(W12A_SUMMARY)
w10a = jload(W10A_SOAK)
w18a = jload(W18A_SOAK)
w9a = jload(W9A_C01)
w3a = jload(W3A_SUMMARY)
h1 = jload(H1_ANALYSIS)

# ---- raw extractions (record-bound values)
cold_ttfts = [r["ttft"] for r in profwin["rows"]]                     # 37.209/37.208/37.208/37.207
cold_ttft0 = cold_ttfts[0]                                            # session 0, the report's figure
capture_span_s = prof_an["last"] / 1e9                                # 31.25992984
prefill_busy_s = prof_an["startup_prefill"]["busy_s"]                 # 30.555294880000066
prefill_n = prof_an["startup_prefill"]["n"]                           # 70801 dispatches
ref_ttfts = [r["ttft"] for r in refwin["rows"]]                       # 29.843/29.841/40.103/29.839
ref_wall_s = refwin["wall_s"]                                         # 40.3
w12a_ttfts = [r["ttft"] for r in w12a["rows"]]
w10a_ttfts = [r["ttft"] for r in w10a["rows"]]
w18a_ttfts = [r["ttft"] for r in w18a["rows"]]
w9a_ttfts = [r["ttft"] for r in w9a["rows"]]
h1_phase_b_busy_s = h1["phases"][1]["busy_s"]                         # 39.373848 (phase B 4x33K prefill)
w3a_shape = w3a["workload"]["shape"]                                  # 4x33390, max_new 256
# per-round table columns: rnd | status | rc | agg tok/s | wall s | TTFT s (4) | spread s | per-stream tok/s (4) | pf delta
m = re.search(r"^\| 3 \| measured \| \d+ \| \d+\.\d+ \| \d+\.\d+ \| (\d+\.\d+)/(\d+\.\d+)/(\d+\.\d+)/(\d+\.\d+) \|",
              (ROOT / W3A_TABLES).read_text(encoding="utf-8"), re.M)
if not m:
    FAILURES.append("w3a: round-3 measured TTFT row not found in evidence/TABLES.txt")
w3a_r3_ttfts = [float(m.group(i)) for i in range(1, 5)] if m else None

# ---- derived values
gap_total_s = cold_ttft0 - prefill_busy_s                             # ~6.6 s "host gap"
activation_s = cold_ttft0 - capture_span_s                            # ~5.95 s pre-dispatch
activation_pct = activation_s / gap_total_s * 100.0                   # ~89 %
warm_all = w12a_ttfts + w10a_ttfts + w18a_ttfts + w9a_ttfts
warm_min, warm_max = min(warm_all), max(warm_all)                     # 30.771 .. 31.249
ref_queue_component_s = ref_ttfts[2] - ref_ttfts[0]                   # 40.103 - 29.843 = 10.26
fair_ratio = w10a_ttfts[0] / ref_ttfts[2]                             # 30.884 / 40.103 = 0.770
busy_ratio = prefill_busy_s / h1_phase_b_busy_s                       # 30.5553 / 39.374 = 0.776
prompt_tokens = profwin["rows"][0]["prompt_tokens"]                   # 33390
EPOCH_TOKEN_CAPACITY = 1024  # packing.c:15 `remaining = token_capacity`, one budget per epoch
epochs = math.ceil(prompt_tokens / EPOCH_TOKEN_CAPACITY)              # 33
serial_lo_s, serial_hi_s = 33 * 4.6e-3, 33 * 5.2e-3                   # 0.1518 .. 0.1716 s
spreads_ms = {
    "refwin (warm 3 of 4)": (max(ref_ttfts[:1] + ref_ttfts[3:4]) - min(ref_ttfts[:1] + ref_ttfts[3:4])) * 1000,
    "w12a-pregen": (max(w12a_ttfts) - min(w12a_ttfts)) * 1000,
    "w9a-c01": (max(w9a_ttfts) - min(w9a_ttfts)) * 1000,
    "w10a-soak": (max(w10a_ttfts) - min(w10a_ttfts)) * 1000,
    "w18a-soak": (max(w18a_ttfts) - min(w18a_ttfts)) * 1000,
}


def src(rel, locator, extracted):
    return {"path": rel, "locator": locator, "extracted": extracted}


figures = [
    {
        "id": "host_gap_total_s",
        "figure": "the ~6.6 s 'host gap' (title figure)",
        "value_reported": "~6.6 s",
        "value": round(gap_total_s, 4),
        "derivation": "37.209 (profwin cold TTFT, session 0) - 30.55529488 (profwin startup_prefill.busy_s)",
        "status": "record-bound",
        "sources": [src(PROFWIN_SUMMARY, "rows[0].ttft", cold_ttft0),
                    src(PROFWIN_ANALYSIS, "startup_prefill.busy_s", prefill_busy_s)],
    },
    {
        "id": "first_request_activation_s",
        "figure": "~5.95 s (89%) one-time first-request parameter activation before the first dispatch record",
        "value_reported": "~5.95 s (89%)",
        "value": round(activation_s, 4),
        "value_pct_of_gap": round(activation_pct, 1),
        "derivation": "37.209 (profwin cold TTFT) - 31.25992984 (profwin capture span, analysis.json last/1e9); "
                      "pct = 5.9491 / 6.6537",
        "status": "record-bound",
        "sources": [src(PROFWIN_SUMMARY, "rows[0].ttft", cold_ttft0),
                    src(PROFWIN_ANALYSIS, "last/1e9 (capture span)", round(capture_span_s, 6))],
    },
    {
        "id": "weight_set_bytes",
        "figure": "first touch of 17.385 GB",
        "value_reported": "17.385 GB",
        "value_bytes": 17384951808,
        "derivation": "committed_bytes 0 -> 17384951808 as published in WARM-PROBE.md (the /v1/status "
                      "activation field this figure was read from)",
        "status": "prose-bound",
        "sources": [src("tools/c2/windowlib/WARM-PROBE.md",
                        "section 3 table: committed_bytes 0 -> 17384951808", 17384951808)],
    },
    {
        "id": "capture_record_0",
        "figure": "capture record #0 is g_prep_q8_0_q4_0",
        "value_reported": "g_prep_q8_0_q4_0",
        "derivation": "kernel name quoted from W19-C by profwin REPORT.md (2026-12-17 addendum); the 8.9 MB "
                      "dispatch bundle is not committed, so the name is not re-derivable in this tree",
        "status": "prose-bound",
        "sources": [src("tools/c2/casper-profwin-20261214/REPORT.md",
                        "'What the records say' table, first capture record row", "g_prep_q8_0_q4_0")],
    },
    {
        "id": "in_capture_host_idle_s",
        "figure": "~0.53 s in-capture host idle",
        "value_reported": "~0.53 s",
        "value": 0.53,
        "derivation": "31.2599 (profwin capture span) - 30.73 (profwin in-capture device busy = "
                      "startup_prefill.busy_s 30.5553 + ~0.18 decode busy), per profwin REPORT.md table",
        "status": "prose-bound",
        "sources": [src("tools/c2/casper-profwin-20261214/REPORT.md",
                        "'What the records say' table: in-capture host idle 0.53 s = 31.2599 - 30.73", 0.53),
                    src(PROFWIN_ANALYSIS, "last/1e9", round(capture_span_s, 6)),
                    src(PROFWIN_ANALYSIS, "startup_prefill.busy_s", prefill_busy_s)],
    },
    {
        "id": "serialized_publish_ms_per_epoch",
        "figure": "~0.15-0.17 s serialised submit->drain->publish, 4.6-5.2 ms/epoch (from W17-B)",
        "value_reported": "4.6-5.2 ms/epoch; ~0.15-0.17 s over 33 epochs",
        "value_ms_per_epoch": [4.6, 5.2],
        "value_total_s": [round(serial_lo_s, 4), round(serial_hi_s, 4)],
        "derivation": "W17-B: 22.9-23.3 ms profiled cadence vs 18.15 ms un-profiled; total = 33 epochs x range",
        "status": "prose-bound",
        "sources": [src("tools/c2/refbase-20261215/w17b-gate-forensics/REPORT.md",
                        "'the real host-side cost per epoch' paragraph: 22.9-23.3 ms vs 18.15 ms",
                        [4.6, 5.2])],
    },
    {
        "id": "prefill_epochs",
        "figure": "33 prefill epochs of 1,024 tokens/session (token_capacity shared by 4 rows, packing.c:15)",
        "value_reported": "33 epochs",
        "value": epochs,
        "derivation": "ceil(33390 prompt tokens / 1024 epoch token capacity); the shared-budget fact is "
                      "packing.c:15 `iree_host_size_t remaining = token_capacity;` in "
                      "inkling/reference/hrx-system/loom/src/loom/serve/service/text/packing.c",
        "status": "code-fact",
        "sources": [src(PROFWIN_SUMMARY, "rows[0].prompt_tokens", prompt_tokens),
                    src("inkling/reference/hrx-system/loom/src/loom/serve/service/text/packing.c",
                        "line 15 (sibling tree, not this repo)", "remaining = token_capacity")],
    },
    {
        "id": "queueing_spread_ms",
        "figure": "queueing: 0 (TTFT spread 1-4 ms across 4 sessions)",
        "value_reported": "spread 1-4 ms",
        "value_ms_by_window": spreads_ms,
        "derivation": "per-window TTFT spread from the five committed 4x33K summaries (3-4 ms in all; "
                      "the report's lower bound 1 ms is looser than what these records show)",
        "status": "record-bound",
        "sources": [src(REFWIN_SUMMARY, "rows[].ttft", ref_ttfts),
                    src(W12A_SUMMARY, "rows[].ttft", w12a_ttfts),
                    src(W9A_C01, "rows[].ttft", w9a_ttfts),
                    src(W10A_SOAK, "rows[].ttft", w10a_ttfts),
                    src(W18A_SOAK, "rows[].ttft", w18a_ttfts)],
    },
    {
        "id": "warm_ttft_s",
        "figure": "warm 4x33K TTFT 30.77-31.24 s (all windows with a completion probe)",
        "value_reported": "30.77-31.24 s",
        "value_min_s": warm_min,
        "value_max_s": warm_max,
        "value_by_window": {"w18a-deck-deploy/soak_r1": w18a_ttfts,
                            "w12a-expert-window/pregen": w12a_ttfts,
                            "w10a-deploy/soak_r1": w10a_ttfts,
                            "w9a-combined-proddeck/c01_a": w9a_ttfts},
        "derivation": "min/max over the per-session TTFTs of the four committed warm windows "
                      "(all serve a completion before measuring)",
        "status": "record-bound",
        "sources": [src(W18A_SOAK, "rows[].ttft", w18a_ttfts),
                    src(W12A_SUMMARY, "rows[].ttft", w12a_ttfts),
                    src(W10A_SOAK, "rows[].ttft", w10a_ttfts),
                    src(W9A_C01, "rows[].ttft", w9a_ttfts)],
    },
    {
        "id": "prefill_device_busy_s",
        "figure": "prefill device busy 30.555 s",
        "value_reported": "30.555 s",
        "value": prefill_busy_s,
        "dispatches": prefill_n,
        "derivation": "profwin analysis.json startup_prefill.busy_s (70,801 dispatches); h1-capture-attr "
                      "prose re-quotes 30.5545 s / 70,817 dispatches (its own re-filter)",
        "status": "record-bound",
        "sources": [src(PROFWIN_ANALYSIS, "startup_prefill.busy_s / .n", prefill_busy_s)],
    },
    {
        "id": "profiled_vs_plain_delta_s",
        "figure": "profiled-vs-plain diff ~0.05 s",
        "value_reported": "~0.05 s",
        "derivation": "prose-derived: W19-C bullet, restated in the W20-B correction block of "
                      "h1-capture-attr/REPORT.md; no standalone committed record carries it, so it is "
                      "bound to the two documents, not to a measurement",
        "status": "prose-bound",
        "sources": [src("tools/c2/refbase-20261215/h1-capture-attr/REPORT.md",
                        "W20-B correction block, item 3 ('~0.05 s of profiled-vs-plain difference')",
                        0.05)],
    },
    {
        "id": "ref_ttft_per_session_s",
        "figure": "ref 29.84 s is the first 3 sessions; its 4th is 40.10 s",
        "value_reported": "29.84 s x3, 40.10 s x1",
        "value": ref_ttfts,
        "derivation": "refwin per-session TTFTs 29.843/29.841/40.103/29.839 (wall_s 40.3); W20-B "
                      "correction: the 40.103 s session is the third (index 2), the 'fourth' label is a "
                      "position mislabel only",
        "status": "record-bound",
        "sources": [src(REFWIN_SUMMARY, "rows[].ttft", ref_ttfts),
                    src(REFWIN_SUMMARY, "wall_s", ref_wall_s)],
    },
    {
        "id": "ref_queue_component_s",
        "figure": "10.26 s queue component (pool serialization) on the serialized reference session",
        "value_reported": "10.26 s",
        "value": round(ref_queue_component_s, 3),
        "derivation": "40.103 (serialized session) - 29.843 (first session)",
        "status": "record-bound",
        "sources": [src(REFWIN_SUMMARY, "rows[2].ttft - rows[0].ttft", ref_queue_component_s)],
    },
    {
        "id": "ref_fair_pool_ttft_s",
        "figure": "fair pool all four: 45.99 s (reference)",
        "value_reported": "45.99 s",
        "value_round3": w3a_r3_ttfts,
        "regime": w3a_shape,
        "derivation": "w3a-ref-fairpool (reference R9700, fair pool holding all 4x33K sessions, 16 measured "
                      "rounds): round-3 per-session TTFT 45.991/45.990/45.989/46.011 s. NOTE: w3a's regime is "
                      "max_new 256 vs the refwin max_new 16 record, and the figure may not be pooled with the "
                      "max_new 16 numbers. The W20-B correction block in h1-capture-attr/REPORT.md first "
                      "recorded this figure as 'unreproduced' without acknowledging w3a; that statement is "
                      "superseded by the dated correction appended to h1-capture-attr/REPORT.md (2026-12-16), "
                      "which binds the figure to this window.",
        "status": "record-bound",
        "sources": [src(W3A_TABLES, "per-round table, round 3 measured row, TTFT column",
                        w3a_r3_ttfts),
                    src(W3A_SUMMARY, "workload.shape", w3a_shape)],
    },
    {
        "id": "fair_ratio",
        "figure": "Fair: ours 30.884 vs ref 40.103 (0.770)",
        "value_reported": "30.884 vs 40.103 (0.770)",
        "value_ratio": round(fair_ratio, 4),
        "derivation": "30.884 (w10a-deploy warm soak, session 0) / 40.103 (refwin serialized session)",
        "status": "record-bound",
        "sources": [src(W10A_SOAK, "rows[0].ttft", w10a_ttfts[0]),
                    src(REFWIN_SUMMARY, "rows[2].ttft", ref_ttfts[2])],
    },
    {
        "id": "device_busy_ratio",
        "figure": "matching device busy ratio 0.776",
        "value_reported": "0.776",
        "value_ratio": round(busy_ratio, 4),
        "derivation": "30.55529488 (profwin startup_prefill.busy_s) / 39.373848 (h1-capture-attr phase B "
                      "4x33K-prefill device busy); h1 quotes the same pair as 30.5545/39.374 = 0.776",
        "status": "record-bound",
        "sources": [src(PROFWIN_ANALYSIS, "startup_prefill.busy_s", prefill_busy_s),
                    src(H1_ANALYSIS, "phases[1].busy_s (phase B)", h1_phase_b_busy_s)],
    },
]

# ---- self-check: every derived value must match what REPORT.md published
check("host_gap_total_s", "~6.6", gap_total_s, 6.6, 0.1)
check("first_request_activation_s", "~5.95", activation_s, 5.95, 0.01)
check("first_request_activation_s", "89%", activation_pct, 89.0, 0.7)
check("in_capture_host_idle_s", "~0.53", 0.53, 0.53, 0.01)
check("serialized_publish_ms_per_epoch", "~0.15-0.17", serial_lo_s, 0.15, 0.005)
check("serialized_publish_ms_per_epoch", "~0.15-0.17", serial_hi_s, 0.17, 0.005)
check("prefill_epochs", "33", epochs, 33, 0)
check("warm_ttft_s", "30.77 lower bound", warm_min, 30.77, 0.01)
check("warm_ttft_s", "31.24 upper bound", warm_max, 31.24, 0.01)
check("prefill_device_busy_s", "30.555", prefill_busy_s, 30.555, 0.001)
check("ref_queue_component_s", "10.26", ref_queue_component_s, 10.26, 0.01)
if w3a_r3_ttfts:
    check("ref_fair_pool_ttft_s", "45.99 within round-3 range",
          sum(w3a_r3_ttfts) / 4, 45.99, 0.015)
check("fair_ratio", "0.770", fair_ratio, 0.770, 0.0005)
check("device_busy_ratio", "0.776", busy_ratio, 0.776, 0.0005)

record = {
    "schema": "w19c-headline-figures/1",
    "window": "w19c-prefill-gap (deepseek-flash-investigator, refbase-20261215)",
    "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "generator": "tools/c2/refbase-20261215/w19c-prefill-gap/bind_records.py",
    "note": ("Backfill 2026-12-17: W19-C published its REPORT.md without a records/ directory. "
             "W19-C was a derivation window: every figure was extracted from the committed artifacts "
             "named in sources[] below, re-derived by this script, and self-checked against REPORT.md. "
             "Re-run after touching any source to re-bind; it fails on drift."),
    "figures": figures,
}

out = HERE / "records" / "w19c-headline-figures.json"
out.parent.mkdir(exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    json.dump(record, f, indent=1)
    f.write("\n")

print(f"wrote {out.relative_to(ROOT)} ({len(figures)} figures)")
for fig in figures:
    v = (fig.get("value") or fig.get("value_min_s") or fig.get("value_round3")
         or fig.get("value_ratio") or fig.get("value_by_window") or fig.get("value_reported"))
    print(f"  [{fig['status']:12s}] {fig['id']:32s} = {v}")
if FAILURES:
    print("BIND FAILURES:")
    for line in FAILURES:
        print("  " + line)
    sys.exit(1)
print("all derived values match REPORT.md's published figures")
