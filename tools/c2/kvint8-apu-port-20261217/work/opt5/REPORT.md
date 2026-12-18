# opt5 — q1 NEAR-path LDS-staged KV block scales (CPU/emulator only)

Scope: q1 only, this directory. No card, no service, no git. Input pin verified at start:
`variants/base.loom` = `out/llm.int8so.loom` sha256 `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe`;
base recompile reproduces opt4's `5a417466b92fb5ea…` HSACO; base emulator run reproduces
2,656,560 wave instructions exactly (fixture `../opt2/runs/q1/scaleout`, expected.npz `69052b29…`).

## Headline

| arm | source sha (12) | hsaco sha (16) | wave instr | Δ% | VGPR raw/rounded | L1 | vs base outputs |
|---|---|---|---|---|---|---|---|
| base | 7f5aefe6f9d1 | 5a417466b92fb5ea | 2,656,560 | — | 88 / 96 | PASS | — |
| **n** (scales-only) | c1d008d8e0bb | ae3dbf56c137deb7 | **2,303,120** | **−13.30%** | 74 / 96 | PASS | bit-identical |
| **nc** (scales+codes) | bc158bb3d6d6 | 30b015a8e2929127 | **2,123,744** | **−20.06%** | 66 / **72** | PASS | bit-identical |

All arms: occupancy 100%, tier 16/16, spill 0, LDS **4,352 B unchanged** (rounded 5,120, tier 16),
limiting `max_waves`. nc recompile-deterministic; q2 HSACO from base and nc byte-identical
(`5c507b0e…`) — scoping proof. Gates: `compile-table.json`.

## Design and barrier reasoning

The NEAR loop read its 16 block scales (8 K + 8 V, `view<16x8x4xf16>` at `[2j+hf, kh, c/4]`) from
the arena global view; opt4 priced the per-site 64-bit vaddr chains at 400,720 `v_add_co` pairs
(15.1%). The FAR path already stages the per-page K/V scale slab into the workgroup's **existing**
LDS region `%kv8_2` (view<2x16x4xf16>, 256 B at offset 4096). opt5 mirrors it — wave-0 lanes 0-15
stage K, 16-31 stage V, barrier, consumers read `%kv8_2[plane, 2j+hf, c/4]` — and **reuses the
slab, so LDS does not grow** (opt4's 4,352→5,376 B tier risk does not arise). 2 barriers/NEAR
iteration (the count the FAR loop already pays): (1) stage barrier after the wave-0 stores, outside
the `scf.if %w0n`, all 3 waves reach it — legal because loop bounds, `%do_work` and `%run` are
workgroup-uniform (the invariant the FAR barriers already rely on); (2) end-of-body barrier before
the loop's `scf.yield` — iteration i+1 must not overwrite the slab while any wave still reads
iteration i's cells. The FAR loop's own end barrier separates the last FAR read from the first
NEAR staging; NEAR running 0 iterations executes neither barrier. `nc` additionally stages the
4,096 B code slab (`%ldsv`, FAR si-loop pattern) in the same wave-0 block, rewriting the 16 code
sites to `ds_load_b64`. Static equivalence: each consumer reads the bit-identical f16/i8 cell the
staging copied (kh dim collapsed per workgroup, as in FAR); confirmed dynamically by bit-identical
outputs. Transform: `apply_opt5.py` sha256 `5e5d61eca3f2…`, selftest 9/9 (identity, 2 positives,
6 negative controls incl. scope guard and barrier count); 18 ops (n) / 34 ops (nc); fail-closed
site counts, collision guard, brace balance.

## Emulator mix deltas (q1 dispatch, gfx1151 preset; full: `records/mix_table.json`)

| mnemonic | base | n | nc |
|---|---|---|---|
| v_add_co_u32 + v_add_co_ci_u32 | 400,720 | 206,240 | **89,760** |
| global_load_d16_b16 (scale sites) | 24,960 | 0 | 0 |
| global_load_b64 (code sites + staging) | 25,104 | 26,144 | 9,504 |
| ds_load_u16 / ds_load_b64 | 384 / 384 | 25,344 / 384 | 25,344 / 25,344 |
| s_add_u32 / s_addc_u32 | 274,632 | 171,952 | 88,752 |
| v_mov_b32_e32 | 201,616 | 173,616 | 164,776 |
| s_barrier | 48 | 3,168 | 3,168 |

All 32 staged sites became single LDS reads (16 sites × 1,560 wave-iterations = 24,960 each);
nc accounting reconciles exactly. Remaining 89,760 add_co pairs in nc are non-staged addressing,
not source-reachable per opt4.

## L1 result

`compare_q1.py` on both arms: verdict **PASS**, sentinel clean, inactive splits exact, n_active 33,
oracle deltas identical to base (pm 1.7494e-08 / pl 4.5187e-06 / po 1.6654e-07, 0 over tolerance),
and **pm/pl/po bit-identical to the base run** (`cmp` on all three .raw). Claim class: `tested`
(emulator, this fixture, scope q1 only) — not a card result.

## Risk assessment

1. **Barrier cost in a formerly barrier-free loop.** 2 barriers/iteration serialize waves 1-2
   behind wave-0 staging (18 global loads in nc, 4 in n). The emulator's coarse tick model does
   NOT corroborate the win: tick-span base 3,074 / n 2,050 / **nc 3,074 (== base)** despite nc's
   −20% instructions. Tick-span is not cycles (docs/45) and cannot rank these arms, but it is a
   visible red flag: on a real card, barrier + staging latency could eat part of the win. A
   double-buffered prefetch (1 barrier/iter) was rejected as too invasive for this lane; it is the
   fallback if the card window shows serialization.
2. **Real-card effect may be small at long context.** At 127K the NEAR path is the last ~64 pages
   (last split only); the win is largest where NEAR dominates (short/medium context; this fixture
   is ~99.8% NEAR page iterations). Do not quote −20% end-to-end. Occupancy/residency carries no
   risk: LDS/tier unchanged, VGPR headroom improved (nc rounds 96→72).

## Recommendation for a card window

Worth one paired window: **nc** as candidate, **base** as control, per AGENTS §1 paired-measurement
discipline (scratch package, restore + hash verify). Pre-register: q1-only per-dispatch timing via
the casper dispatch-events capture (docs/45 flags) at a SHORT-context shape (where NEAR dominates)
plus one long-context sanity shape; success = q1 device-busy reduction consistent in sign across
shapes with outputs unchanged. If the window shows barrier serialization (nc ≈ base despite the
instruction delta), the follow-up is the double-buffered single-barrier variant. n is the
lower-risk fallback (smaller staging, same barriers).

Dead ends: full-program compile without `--root` fails on base too (`unrooted module has mixed
default entry categories`) — pre-existing; scoping proven per-kernel instead. Records:
`apply_opt5.py` `5e5d61eca3f2…` + `records/apply_{n,nc}.json`; `variants/*.loom`;
`compile/{base,n,nc}.{hsaco,report.json}` (+`nc-recompile`, `q2-{base,nc}`); `runs/{base,n,nc}/`;
`records/compare_*.json`, `records/mix_*.json`, `records/mix_table.json`, `compile-table.json`.

## Friction

Unclear directions: the task's "<100 lines" and the addendum's "Under 120 lines" conflict;
this report keeps every required section and both result tables at 113 lines (addendum cap).
Everything else: none — the brief's pins (wave 2,656,560, mix counts, gate values, opt4's
priced design) all reproduced exactly on first attempt.
Surprising defaults: the emulator tick-span plugin silently disagrees with instruction counts
(nc identical to base); documented as non-cyclical, but nothing flags a contradictory record.
Missing tooling: no Loom IR lint for "barrier inserted inside a loop"; barrier correctness rests
on the uniformity invariant argued in prose + the FAR precedent, not a tool.

## Pre-existing findings

- `work/opt4/apply_opt4.py:488` uses `args.no-pin` (Python parses as subtraction) — main path
  raises AttributeError; only `--selftest` runs; my `apply_opt5.py` carries the fix. Out of scope.
- Full-program `loom-compile` without `--root` fails (`COMPILE/REQUEST: unrooted module has mixed
  default entry categories`) on the deployed program itself — pre-existing; whole-program gates
  must name roots.
- `compare_q1.py` hardcodes `START = 1040` geometry as default; nothing in the run dir records
  the geometry the compare assumed.
- The q1 tick-span record's coarse model ranks arms opposite to the instruction mix (nc == base);
  downstream readers could mistake it for a latency signal.
