# Capacity window — card-exclusive, 2026-11-29

**Question.** With the card carrying no workload beyond our own service, does raising per-row
`context_capacity` and `prefix_cache_capacity` enlarge what the engine will admit? The 8-row capacity
experiment (2026-11-29, `prefix_cache_capacity` 8) had been rolled back on the belief that cap 8 could
not become resident alongside the Qwen co-tenant.

**Method.** Variant deploy docs identical to production except the two fields, installed through a
temporary systemd drop-in, service restarted, `/v1/models` polled until the model appeared, one real
completion requested, then production restored from a trap and verified by program hash.

**A methodology bug came first and produced four false negatives.** The first pass polled
`/v1/models` as soon as it answered HTTP 200, and recorded `models=0` for all four variants — read as
"every change breaks residency". It does not: the endpoint answers before the model is resident, and a
correct poll (`len(data) == 1`, up to 5 minutes) shows residency in **5 s**. Same class of error as
measuring before prefill completes; recorded here because the wrong conclusion would have been
plausible.

**Result (each variant: resident, then a real completion returned).**

| variant | context_capacity | prefix_cache | resident | completion |
|---|---:|---:|---|---|
| production | 196,608 | 2 | yes (baseline) | yes |
| ctx262k-pfx2 | 262,144 | 2 | yes, 5 s | yes |
| ctx196k-pfx8 | 196,608 | 8 | yes, ≤ 5 s | yes |
| ctx262k-pfx4 | 262,144 | 4 | yes | yes |
| ctx393k-pfx2 | **393,216** | 2 | yes, 5 s | yes |

4 × 393,216 = **1,572,864 tokens** of configured capacity, 2× the deployed per-row depth, inside the
28 GiB pool (1.57 M × 16 KiB = 24 GiB).

**What this does not establish.** Capacity is an admission ceiling, not an allocation: the pool fills
as tokens arrive, and no deep prefill was run — 393 K tokens per row would take hours, and the deepest
*served* operating point with evidence remains 4 × 124 K (soak) and the 4 × 193,140 capacity
measurement. Cap 8's earlier failure was load- or soak-dependent; residency under load is still
untested here.

**Production state after the window.** Service active, one model resident, program
`113c95b7adade76d…` (verified), original drop-in restored, variant docs left in
`[home]deploy/capwin-*` and `[home]deploy/iso-*` on the card host.
