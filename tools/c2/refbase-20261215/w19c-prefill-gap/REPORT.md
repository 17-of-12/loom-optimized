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
