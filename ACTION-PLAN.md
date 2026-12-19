# ACTION PLAN — 2026-12-02, waiting on the operator

> Superseded for active optimization planning by `/home/user/projects/loom-optimized/TODO_CAMPAIGN.md`.
> Historical record only.

Written overnight. Everything below is either measured or explicitly marked as a decision needed from you.
Ledger: `FINDINGS.md`. Nothing here requires a card window except where it says so.

## Where the APU stands

`balthasar` is running the deployed fp8 package (`pc-p4096-c8`: 4 rows, context 147456, `prefill_capacity 4096`,
`prefix_cache_capacity 8`, 28 GiB elastic pool) and I verified it just now: `registration: ready`,
`"hello"` in 5.1 s, `finish_reason: stop`. Program sha `113c95b7…`. Nothing else on that host was touched.

Measured facts to plan against:

| | value |
|---|---|
| decode, 1 session @1K / @10K / @127K | 23.7 / 25.8 / 7.06 tok/s |
| decode, 4 sessions @127K | 29.56 tok/s aggregate |
| decode, 8 sessions @1K | **100.2 tok/s aggregate** |
| prefill | ~1,050 tok/s @10K, 633 @127K |
| cold 127K session | ~200 s; four cold sessions ~20 min |
| **prefix extension** | 68,924-token base: 131.8 s first turn, then **+3,444 tokens in 13.6 s** (65,536 cached) |
| committed KV | **15.78 KiB/token** measured, i.e. the documented 16 KiB |
| two deep sessions | pool exhausted, `code 8 residency is waiting for capacity`, restart recovers |
| depth cost | 78 % of a 1x127K step is **not** bandwidth (byte-accounting instrument) |

## What I got wrong, corrected in the ledger

- **8.8 KiB/token was wrong.** Direct slope measurement gives 15.78 KiB. The subtraction that produced 8.8
  assumed nothing else was retained. Sizing consequences everywhere: four 127K sessions need ~8.15 GiB of slab.
- **"Prefix reuse is the blocker" was wrong** — it was `prefix_cache_capacity`. Fixed and verified.
- **"The engine leaves 3x on the table" was wrong** — 8 streams hit 100.2 t/s against upstream's ~108 claim.
- **`completion_spin_ns` was worth 0.7 %, not 55 %.** My +55 % was cold start.

## Three decisions for you

1. **int8 KV: keep going or park it?** The work is further along than expected and the failure is now a *known,
   localized* one, not a mystery. The remaining change is mechanical: port the proven int8+scale block into
   `g_ink_sconv1_dyn_kv_prep_store` and `g_ink_sconvt_dyn_kv_prep_store` (the kernels `@llm_advance` actually
   calls), and align the SWA f16 commit with the int8 fallback read. Two motives: quality 6.10x on score error,
   and the depth cost is conversion — int8 converts with a plain `cvt`. My recommendation: **finish it**, one more
   round, because the alternative (f16 KV) does not fit the pool at 127K and e4m3 stays slow.
2. **Card config — determined, `docs/CARD-DEPLOY-CONFIG.md`.** Current loaded doc is `draft2` (cap 2,
`draft_depth 2`, `continuation_epochs 1`); every field is now either measured or named undetermined.
Recommendation: **no functional change today** — keep cap 2 until a pre-registered cap-8 re-test under the
resid-20261129 discipline, keep `draft_depth 2` (the draft195b window measured it live; the older "leave at 0"
verdict was a different shape), never raise `continuation_epochs` to 2 (crashes), and rewrite the stale
`options.notes` claim. Two values are undetermined and stay as inherited: `max_tokens 32768`, and
`prefill_capacity > 4096` (only measured on gfx1151, where it does not compile).
Original question, retained: **re-test `prefix_cache_capacity 8`?** Your production card is currently on `draft2` with cap 2 — the
   same 4,096-token regime the APU was stuck in. The APU measured 285.92 s → 3.19 s at cap 8. This needs a
   window, and the resid-20261129 discipline (a rejected deep round terminally kills registration).
3. **Publish v0.4.0?** `loom-optimized` has gained, since v0.3.2: gfx1151 readiness, the balthasar bring-up,
   prefix-cache findings, the instrument, the int8 spec chain, the byte-accounting tool and the research watch.
   That is a coherent release. Your call; I would not cut it before item 1 resolves, so the release does not ship
   a half-finished KV format.

## Ordered work, if you just say "go"

**A. ~~Finish int8 KV~~ — DONE 2026-12-02.** Serving-path store kernels converted; whole-program pairing assertion
(175 pool views, 32 kernels) passes and catches the old build; 14/14 compile roots on both targets; dispatch check
PASS; APU measures **11.44 tok/s at 127K vs fp8 7.06 (1.62x)** with the needle recovered, at a cost of 17.78 vs
25.80 at 10K. Detail `docs/KVINT8-COMPLETE.md`. **Remaining decision**: whether to keep two deployment docs (int8
for depth, fp8 for short context) or one — the numbers say two, because the crossover is real.
**Next for this lane**: the quality gate. Run the instrument on both arms at 32K, with the per-request
`max_tokens` raised above the default 2048 so the run measures capability rather than budget exhaustion.

**B. Two things the byte instrument now says are worth trying (cheap, APU).** It names dense weights (1.66 GiB per
step, session-shared) and experts (1.85 GiB per session) as the two large non-KV terms. Two experiments:
- **BF16 layer 0 / BF16 sink tokens**, from arXiv:2611.30027's accuracy recipe, as a KL-gate row (quality, not
  speed).
- **Prefill-vs-decode weight layout**: SGLang gets −24 % TTFT by padding experts to a 256 block for prefill only.
  Our `moe_pad` removed padding for decode; a phase-specific layout is a different question and is untested.

**C. Speculation, only as a latency tool, and only coupled with expert dedupe.** Our own data (inline drafter
+5 % at depth 1, regression at 4) plus Strata and upstream Loom all say speculation does not raise aggregate
throughput. Expert dedupe saves ~11 % at four sessions decoding one token, but 37 % at four drafted tokens — so if
speculation is tried, measure them together or the dedupe number will be meaningless.

**D. Instrument at depth (any host).** 60 tasks exist, 38 gradeable (Lean has no binary here). The last run
measured the deployment's `max_tokens 2048` cap, not capability: every repair failure was `finish_reason=length`.
Re-run with a larger per-request budget or `reasoning_effort` lowered, at 8K and 32K, to get a real capability
baseline before any change is graded.

## Things I would not do

- **Fork the compiler.** `docs/ENGINE-FORK-ASSESSMENT.md` has the arithmetic: at depth the card is at 100 % of its
  measured bandwidth, so scheduling cannot buy the roadmap's 160-195 t/s; only fewer bytes can. Forking is a
  response to the wrong constraint.
- **2-bit / sub-4-bit KV on the APU.** Fewer bits with software decode is slower, not faster — our own f16-vs-e4m3
  A/B showed the direction, and arXiv:2611.30027 says why. Capacity work waits until the conversion cost is gone.
- **Trust the 4.3x combined figure in the Hibana summary** — the abstract supports 3.9x; the component table is
  unverified.

## Open questions I could not close overnight

- Upstream Loom's "~108 t/s four-stream on Strix Halo": we hit 100.2 at **eight** streams. Whether their number is
  four streams at short context (in which case we are ~2x behind at that shape) or a different measurement is
  unresolved, and it is worth one careful comparison before any claim about being at parity.
- The APU has never had a **quality** gate (KL, top-1) — only spot checks. Everything called "it works" is
  behavioural, not numerical.
- Co-tenancy: the embedding work on that host shares memory and bandwidth, so any figure quoted from the APU
  carries that caveat.

## Files worth opening first tomorrow

- `FINDINGS.md` — every entry above, newest first, with provenance.
- `docs/KVINT8-SIDECAR-17PLANE.md` — the diagnosis and the exact fix, with line numbers.
- `tools/c2/byte-accounting/README.md` — what moves, in bytes, at three operating points.
- `docs/ENGINE-FORK-ASSESSMENT.md` — why no fork, with the bandwidth arithmetic.
- `docs/RESEARCH-WATCH.md` — eight verified papers, each routed to the project that should own it.
