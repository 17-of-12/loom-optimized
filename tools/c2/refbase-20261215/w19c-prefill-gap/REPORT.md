# W19-C (deepseek-flash-investigator): prefill/TTFT host gap — headline findings

The ~6.6 s "host gap" is NOT steady-state host latency. Decomposed:
- ~5.95 s (89%) is one-time first-request work BEFORE the first dispatch record in a cold process
  (parameter activation / first touch of 17.385 GB; capture record #0 is g_prep_q8_0_q4_0). Present only in
  windows that never served a completion before measuring (max_new 16 cold profiles: profwin, W17-A phase P).
- ~0.53 s in-capture host idle, of which ~0.15-0.17 s is serialised submit->drain->publish over 33 prefill epochs
  (4.6-5.2 ms/epoch from W17-B, decode-cadence figure). Queueing: 0 (TTFT spread 1-4 ms across 4 sessions).
- Warm 4x33K runs (all windows with a completion probe): TTFT 30.77-31.24 s vs prefill device busy 30.555 s
  => wall prefill is 98-99% device-bound; profiled-vs-plain diff ~0.05 s.
- Reference comparison was apples-to-oranges: ref 29.84 s is the first 3 sessions; its 4th is 40.10 s (10.26 s
  queue component, pool serialization). Fair pool all four: 45.99 s. Fair: ours 30.884 vs ref 40.103 (0.770),
  matching device busy ratio 0.776.
- Epoch count correction: epoch row budget = token_capacity shared by 4 rows (packing.c:15) => 33 prefill epochs
  of 1,024 tokens/session, not 8-9 at 4096.
- Fix surface: warm-probe readiness (completion_check) before measuring; record warm/cold in run records;
  /v1/status parameters.primary.admission fields to attribute activation; prefill host overlap buys <=0.17 s
  (0.5%) but decode epoch overlap ~25% of epoch.
- Pre-existing findings: profwin REPORT mis-attributes 5.5 s startup into a capture that starts at first dispatch;
  corpus confounds max_new with cold/warm; h1-capture-attr row not apples-to-apples; warm-run capture never made;
  warmup.h withdrawal telemetry absent.

## Record binding (backfilled 2026-12-17)

AGENTS.md §3 requires every number another agent will act on to live in `records/*.json` before the
document that cites it. W19-C was a **derivation** window (its inputs were other windows' committed
records) and was published with only this file — no `records/` directory — so the figures above could
not be re-checked without re-running the windows. This backfill closes the gap without re-running:
`bind_records.py` re-reads every source artifact below from the committed tree, re-derives each figure,
fails on drift, and writes `records/w19c-headline-figures.json` (16 entries, schema
`w19c-headline-figures/1`; re-run it after touching any source).

| figure as published above | record entry | bound to (committed artifact(s)) |
|---|---|---|
| ~6.6 s "host gap" (title) | `host_gap_total_s` = 6.6537 | `casper-profwin-20261214/evidence/summary.json` rows[0].ttft 37.209 − `evidence/analysis.json` startup_prefill.busy_s 30.5553 |
| ~5.95 s first-request activation (89%) | `first_request_activation_s` = 5.9491 (89.4%) | profwin 37.209 − capture span 31.25992984 (`analysis.json` last/1e9) |
| 17.385 GB weight set | `weight_set_bytes` = 17384951808 B | `windowlib/WARM-PROBE.md` §3 (committed_bytes 0 → 17384951808) — prose-bound |
| capture record #0 = `g_prep_q8_0_q4_0` | `capture_record_0` | profwin REPORT.md "What the records say" row; the 8.9 MB dispatch bundle is not committed, so the name is quoted, not re-derivable — prose-bound |
| ~0.53 s in-capture host idle | `in_capture_host_idle_s` = 0.53 | profwin REPORT.md table row (31.2599 − 30.73) — prose-bound on the subtraction, record fields cited |
| 4.6–5.2 ms/epoch, ~0.15–0.17 s over 33 epochs | `serialized_publish_ms_per_epoch` | `w17b-gate-forensics/REPORT.md` (22.9–23.3 ms profiled vs 18.15 ms un-profiled) — prose-bound |
| 33 prefill epochs (token_capacity shared by 4 rows) | `prefill_epochs` = 33 | ceil(33390/1024); code fact `packing.c:15` (`remaining = token_capacity`), inkling loom tree |
| queueing 0, TTFT spread 1–4 ms | `queueing_spread_ms` | per-window spreads from refwin / w12a / w9a / w10a / w18a summaries (3–4 ms in all five) |
| warm TTFT 30.77–31.24 s | `warm_ttft_s` = 30.771–31.249 | w18a-deck-deploy soak_r1 (30.771–30.774), w12a pregen (30.844–30.848), w10a soak_r1 (30.880–30.884), w9a c01_a (31.246–31.249) |
| prefill device busy 30.555 s | `prefill_device_busy_s` = 30.55529488 | profwin `analysis.json` startup_prefill.busy_s (70,801 dispatches) |
| profiled-vs-plain diff ~0.05 s | `profiled_vs_plain_delta_s` | prose-derived (W19-C bullet, restated in the W20-B correction block of `h1-capture-attr/REPORT.md`); no standalone committed record |
| ref 29.84 s ×3 / 40.10 s ×1 | `ref_ttft_per_session_s` = 29.843/29.841/40.103/29.839 | `refwin-20261214/summary-mainline-20261215.json` rows[].ttft (wall_s 40.3); per the W20-B correction the 40.103 s session is index 2, "the fourth" is a position mislabel |
| 10.26 s queue component | `ref_queue_component_s` = 10.26 | 40.103 − 29.843 from the same refwin record |
| fair pool all four: 45.99 s | `ref_fair_pool_ttft_s` = 45.991/45.990/45.989/46.011 | `w3a-ref-fairpool/evidence/TABLES.txt` round 3 (16-measured-round reference window, `summary.json` workload shape: 4×33390, **max_new 256**). Regime note: the W20-B correction block in `h1-capture-attr/REPORT.md` first recorded this figure as "unreproduced" without acknowledging w3a — superseded by the dated correction appended to that report (2026-12-16), which binds the figure to this window; the number is not poolable with the max_new 16 records either way |
| Fair: 30.884 vs 40.103 (0.770) | `fair_ratio` = 0.7701 | 30.884 (w10a soak_r1 session 0) / 40.103 (refwin rows[2].ttft) |
| device busy ratio 0.776 | `device_busy_ratio` = 0.776 | 30.55529488 (profwin) / 39.373848 (`h1-capture-attr/evidence/analysis.json` phases[1].busy_s, phase B) |

Statuses: 10 record-bound (value computed from committed measurement records), 5 prose-bound (artifact is
a committed document, because no committed measurement record carries the figure), 1 code-fact. Forward-
looking windows bind warm/cold state via `tools/c2/windowlib/warm_probe.py` (W20-C, `WARM-PROBE.md`).

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none

---

## Correction, 2026-12-17 (added by W26-C consolidation; the text above is unchanged)

The **epoch-count correction** (headline bullet 5 and the table row "33 prefill epochs
(token_capacity shared by 4 rows)") carries a mechanism misreading of `packing.c:15`; it is
corrected here at source, per W24-B's pre-existing finding 1
(`tools/c2/refbase-20261215/w24b-determinism-boundary/REPORT.md`, Pre-existing findings §1):

- **The count survives; the mechanism text does not.** 4 × 33,390 = 133,560 tokens over a shared
  4096-token epoch budget ⇒ ceil(133560/4096) = 33 epochs, and the ~0.15–0.17 s serialised
  publish decomposition (4.6–5.2 ms/epoch) counts epochs, so it is unchanged. But
  "epoch row budget = token_capacity shared by 4 rows ⇒ 1,024 tokens/session" reads
  `token_capacity` as **divided** by `row_count`: `packing.c:15` is
  `iree_host_size_t remaining = token_capacity;` — there is **no division by `row_count` anywhere
  in `packing.c`** (`row_count` only sizes the output array). The 4096 budget is shared but not
  divided; packing fills **span 0 first**, so a row can take more than 1024 tokens in an epoch if
  capacity is left. The "1,024/session" figure is right only because 4 × 1024 = 4096 exactly —
  the coincidence is what let the misreading stand (W24-B §1.2).
- **Sharper still (W25-B):** the submitted epoch token count `t` is the **catalog capacity**
  (`@catalog(@config @llm.tokens)` — a power of two ≤ 4096, plus the special entry 1), never the
  raw row sum (`tools/c2/refbase-20261215/w25b-c1-contract/REPORT.md` §3,
  `records/w25b-contract-matrix-20261217.json` sha
  `315d3ef651cb072c4dbbc4a86c994b4dc684803752571234be20b0d06296191b`).
- **Lineage note:** the 1023/1024/1025 boundary numbers that later lanes quoted as "W22-A/W23-A"
  originate in this report's own epoch framing, not in their measurements (W24-B pre-existing
  finding 1: "W19-C's epoch figure is wrong and is the origin of the W22-A/W23-A rule"). The
  refined geometry rule — nondet iff nsess == rows ≥ 2 AND nsess·depth > 4096 under full
  occupancy; boundary = the 4096 epoch budget — is recorded in
  `tools/c2/refbase-20261215/w25a-alignment/records/w25a-alignment-verdict-20261217.json` sha
  `f972d5983f1cb018af577001e3b49c802034aa7c267b49a3b29624293973f249`
  (`verdict_on_hypotheses.H_overflow_continuation`), with the mechanism reading in W24-B §1.2.
