# REPORT — Lane W4-A: c4_steady on the undrafted deck (draft_depth 0), casper GPU 1

**What I was asked:** test whether the 218.8 (ours, draft_depth 2) vs 229.8 (reference) c4_steady
gap is drafting overhead, by serving program `113c95b7…` with the undrafted deck
(`50b7453c…`, model `inkling-fp8-4x192k`) via the attnvar drop-in recipe, ≥3 c4_steady passes,
then restore and verify production (`ab5de9d3…` deck, `inkling-4x192k-agent`).

**What I did:** pre-registered `PLAN.md` (mtime 08:24:18 -0500, before any swap); fetched both
decks and diffed them; swap via drop-in only (backup + sha-verified retarget of the single
`--model=` line, device/pool flags preserved); 5 c4_steady passes (pre-registered rule frozen;
passes 4–5 added before any verdict, all kept, none excluded); restore byte-identical;
ready-check + drift pass. Scripts: `bin/swap_draft0.sh`, `bin/restore_prod.sh`; receipts in
`casper-receipts/`. No git commit, per dispatch.

## Deck diff (exact; full sorted-key diff of the two JSON decks, both sha-verified on casper)

draft0 `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` vs
prod `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed`:

```
2a3
>   "admission_overtakes": 0,          (prod only)
5c6
<   "draft_depth": 0,                  ---  "draft_depth": 2,
8c9
<   "max_tokens": 32768,               ---  "max_tokens": 8192,
21c22
<   "name": "inkling-fp8-4x192k"       ---  "name": "inkling-4x192k-agent"
```

Identical otherwise: same `model.path` `/opt/loom/Inkling-2-Mini-fp8kv/model.json`, preset
`chat`, `programs source`, `rows 4`, `max_sessions 4`, `context_capacity 196608`,
`prefill_capacity 4096`, `continuation_epochs 1`, `prefix_cache_capacity 2`, same `options.notes`.

## Passes (c4_steady, 4 streams × 400 tok, same script as both references; acceptance field ABSENT in all 5 = undrafted confirmed)

```
P1 2026-12-15 08:25:44  agg 231.3  window 6.88s  warmup [231.7, 220.7, 221.1]  (no acceptance)
P2 2026-12-15 08:25:44  agg 219.9  window 7.23s  warmup [230.4, 228.6, 225.4]  (no acceptance)
P3 2026-12-15 08:26:13  agg 232.8  window 6.82s  warmup [229.7, 219.4, 222.4]  (no acceptance)
P4 2026-12-15 08:27:01  agg 226.1  window 7.03s  warmup [224.5, 224.7, 226.7]  (no acceptance)
P5 2026-12-15 08:27:30  agg 223.4  window 7.10s  warmup [224.5, 227.6, 221.0]  (no acceptance)
```

**median 226.1 · min 219.9 · max 232.8** (spread 12.9 = 5.71 % of median).
Per-pass band membership: P1/P3/P4 in the reference band [224.06, 235.55]; P2/P5 in ours'
band [213.33, 224.27].

## Verdict

**Formal verdict (pre-registered rule, applied literally): INCONCLUSIVE — UNDERPOWERED.**
The band test points one way: median 226.1 sits in the reference band only (+3.3 % over ours'
218.8, −1.6 % under reference 229.8) → "GAP WAS DRAFTING" by band membership. But the
pre-registered spread clause (min–max > 5 % of median → flag UNDERPOWERED + one-level downgrade)
fires at 5.71 %, so the formal claim status is `inconclusive_underpowered`, direction: drafting
overhead. The bimodality (3 fast passes 226–233, 2 slow passes 220–223) is the discount reason.

Drift control (informational): post-restore draft2 pass **218.3** vs baseline 218.8 (−0.23 %) —
no card drift; the draft0 distribution is not a slow-card artifact. Supporting mechanism note:
the drafted deck's acceptance is 0.002 here (0.0 in the baseline record) — the in-model drafter
proposes at ~0 % acceptance on this workload, i.e. it pays full drafting cost for ~no benefit,
consistent with the gap being drafting overhead. What I could not determine: why two of five
draft0 passes ran ~4 % slow (no per-pass GPU state captured in this window); the spread clause
exists precisely for that, and a tighter window (fresh restart per pass, or ≥8 passes) would
settle it.

## Restore receipt (verified)

```
[restore] 2026-12-15T13:28:11Z drop-in restored byte-identical: 7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
[restore] 2026-12-15T13:28:21Z registration ready after 20s
[restore] program sha ok: 113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
[restore] prepare sha ok: 3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
[restore] model id ok: inkling-4x192k-agent
[restore] completion ok: 'The user asks: "Reply with the single wo'
casper-serve-ready.sh (venus side): READY: models=1 probe=READY   (exit 0)
post-window read-back: 7c5804bf… 10-variant.conf / 113c95b7… llm.loom / model: inkling-4x192k-agent
```

## Friction

- **Unclear directions:** none. (The ±2.5 % noise band and the spread clause were mine to set;
  both were frozen in PLAN.md before the first swap.)
- **Surprising defaults:** the 5-pass sample is bimodal (219.9/223.4 vs 226.1/231.3/232.8) while
  the same-day draft2 baseline warmups were tight (216.9/217.3/220.6); the undrafted deck is not
  uniformly faster per-pass, only in median.
- **Missing tooling:** no per-pass GPU state (clocks/temp/page-faults) was captured in this
  window — the attnvar `gpu_state` helper exists but I ran passes standalone; adding it to a
  future c4_steady window would let slow passes be attributed instead of merely flagged.

## Pre-existing findings (max 5)

1. Deployed decks (both) carry `options.notes` claiming the drop-in "keeps 28gib and adds
   `--parameter_idle_ms=15000`"; the live drop-in is `--memory_bytes=32256mib` and
   `--parameter_idle_ms=0`. Stale note inside a deployed artifact.
2. Drafted-deck acceptance on c4_steady is 0.0–0.002 (baseline record; drift pass 0.002): the
   in-model drafter contributes ~nothing on this workload while costing draft_depth-2 overhead —
   campaign-relevant independent of this window's verdict.
3. The recorded reference command passes `--log …/perf_log.jsonl` without `--label`, which
   writes nothing (c4_steady only logs with a label) — the flag is inert in the receipt.
4. c4_steady reports 400 tokens/stream but 394–398 events/stream on both decks (undrafted
   included): per-event token weighting absorbs it, but tokens ≠ events even without drafting.
5. The drop-in retarget recipe asserts exactly one `--model=` line; a future drop-in with two
   would fail closed (good), but the check lives in ad-hoc scripts, not a shared tool.