# NemoChonk workflow gap and upstream parity (2026-12-19)

## What upstream did

Upstream `loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom` moved through Main #4 to Main #10b in
roughly 16 hours on 2026-12-19. The published commit log and card record a sequence of
independently measured, stacked optimizations:

- Main #4 (`f4be381f`, 00:08Z): +5.4% decode, +5.3-6.0% prefill, mixed ITL fix.
- Main #6 (`902eeb6b`, 05:09Z): T8-D/E3 decode, Panel-A/sw4 prefill, 2x-F16 WMMA DSA.
- Main #7 (`ee800f45`, 06:25Z): ReLU^2 sparse W2 decode, c2/c3/c4 D=1 MTP, 50%-occupancy
  GDP/MoE prefill.
- Main #9 (`fc8bee78`, 11:37Z): +5.6% decode, +8.3% four-stream, long-context decode
  +3.6-4.5%, -2.51 GiB VRAM; 2-page/WG DSA indexer, 12 KB LDS rescore, long-context greedy
  draft cap (`>=16K -> D<=3`).
- Main #10 (`7b3a3e7e`, 13:54Z): dynamic 4-row depth-first speculative tree, GDP/vision/
  draft-head fixes, c4 161.1 tok/s.
- Main #10b (`0f0e1e17`, 15:42Z): pooled prefill workspaces, `prefill_capacity=5632`,
  4K-128K prefill +1.2-2.8%, Windows 64 GiB memory fix.

The card's 128K/256K rows went from 2362.7/58.5 and 2129.3/53.6 at `f4be381f` to
2487.2/72.8 and 2259.9/65.7 at `0f0e1e17`; four-stream went 108.2 -> 161.3 greedy.

The installed `loom-optimize/SKILL.md` is byte-identical to upstream `loom-fun/loom-skills`
main (`da0683442ddd...`). `loom-kb/method/decisions.md` was stale (`12b28ef99cd4...`), and was
updated to upstream current (`de4b6d9232fa...`). The skill tree upstream uses therefore was
already in our environment; we did not lack the instructions. We did not follow them.

## What we did differently

1. **Stale baseline.** We profiled and reviewed `f4be381f` after upstream had already shipped
   Main #5/#6, and did not re-check HF before continuing. Upstream produced seven releases while
   we reasoned about one old revision.
2. **Custom harness instead of the published loop.** Our quick bench used a hand-written
   `bench.py` (and even omitted running upstream `perf.py`/`c4_steady.py`). The skill tree calls
   for `perf.py`, `c4_steady.py`, `ab_perf.py`, `gates.sh`, `loom-opt`, and bucket rooflines.
   Our numbers were diagnostics, not comparable verdicts.
3. **Low-hanging selection instead of bucket ranking.** We took prefix-cache/config and
   small static-review candidates that were easy to test, while the profile showed the large
   buckets were MoE decode/prefill, GDP decode, DSA indexer/attention, and speculative decode.
   A +3% config/micro win stacked once does not produce the 20-50% product upstream got from
   stacking many 3-6% architecture/dataflow wins.
4. **No per-round integration.** Overnight lanes produced reports and candidate patches, not
   a continuously re-measured package. Upstream landed each batch as a package update with
   full gate evidence and a fresh card.
5. **Wrong tool detour.** We spent turns trying to get hardware-counter MCPs working.
   `loom-optimize` states that hardware counters are not available on gfx11/gfx12 and that the
   workflow uses HAL dispatch profiles, ablations, and compiler reports instead.

Model capacity is a secondary factor: local models can execute the loop when given a crisp
bucket and kernel test, but the failure here is orchestration and workflow discipline. The
upstream work also benefits from dedicated Strix Halo runners, external prior art (Crucible
Strix Halo T2/T6, ProSparse, fastasfuck, Catanzaro transpose), and strong domain expertise;
we cannot copy the hardware budget or the people, but we can copy the loop and the freshness
discipline.

## Parity state at 2026-12-19 15:48Z

Installed and quick-measured on strix-play:

`/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17`
(model.json `5e47fad14bd9...`, `nc_dsa_kv.loom` still `b7625bfd4333...`, f16 KV).

Same `window` quick harness, old `f4be381f` vs `7b3a3e7e` vs `0f0e1e17`:

| test | f4be381f | 7b3a3e7e | 0f0e1e17 |
|---|---:|---:|---:|
| short decode tok/s | 68.58 | 88.01 | 88.56 |
| 1657-token prompt decode tok/s | 67.66 | 75.28 | 75.73 |
| 1657-token prompt prefill tok/s | 2117.9 | 1870.0 | 2267.8 |
| 25954-token prompt decode tok/s | 58.52 | 74.95 | 81.23 |
| 25954-token prompt prefill tok/s | 2585.8 | 2686.3 | 2730.9 |
| four-stream 6509 tok per-stream decode sum | 73.53 | 94.89 | 96.46 |

Production Inkling was restored after both windows: both units active, program `7f5aefe6...`,
storage `8d386b65...`, deck `6db07d0a...`, probe `391`.

## Workflow changes landed

- `lean-kernel/scripts/upstream-parity-check.py`: queries HF latest revision + commit title,
  reads the installed package's `model.json` revision, checks installed `loom-optimize` and
  `loom-kb/method/decisions.md` against upstream main; exit 0 CURRENT, 1 STALE, 2 UNKNOWN.
- `lean-kernel/AGENTS.md` §8b: freshness gate before every optimization lane/window; run the
  top-down bucket loop from fresh `loom-skills`; use canonical perf/gate harness; stack wins;
  re-check upstream before every window; no stale package comparisons.
- `loom-kb/method/decisions.md` synced to upstream current.

Latest source snapshot: `tools/c2/nemochonk-20261218/upstream/gguf-loom-0f0e1e17/`.
