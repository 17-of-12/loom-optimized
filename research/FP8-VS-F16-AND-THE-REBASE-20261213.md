# fp8 vs f16 KV, and whether to rebase onto the reference program

Written 2026-12-13. **Analysis and a decision procedure, not a measurement.** Every number below is
either read by command in this document or carries the path it came from.

## 0. Host memory, verified (the 64 GiB confusion)

Run on strix-play, 2026-12-13:

    $ ssh austinsr@192.168.6.143 'grep MemTotal /proc/meminfo; tr "\0" "\n" < /proc/$(pgrep -f loom-serve|head -1)/cmdline | grep memory_bytes'
    MemTotal:       130504360 kB          # 124.5 GiB
    MemAvailable:   100848464 kB          # 100.8 GiB with the pool live
    --memory_bytes=64gib

So: **the box is 128 GB installed (124.5 GiB after the firmware carve-out), and the 64 GiB is a
program bound, not the machine.** Five `index.assume` sites gate registration at
`range(%pool_arg, 16, 4194304)`, and 4,194,304 positions x 16,384 B = exactly 64 GiB. The other ten
kernels in the same program already assume 2^31-64. This was established two months ago in
`docs/APU-POOL-CEILING-REVISIT-20261206.md:72` -- "64 GiB because the program's bound is 2^22
positions, not because the box has 64 GiB -- it does not, and it never did" -- and that document also
prices the raise: `4194304 -> 6291456` (96 GiB) compiles to **byte-identical HSACO**, and 96 GiB
carries **8 x 192K, using ~69 GiB** (`:61`).

Two consequences that have already cost reasoning in this programme:

- The 8-row concurrency direction was closed partly on "8x192K is ~69 GiB against a 64 GiB budget".
  That was the *configured* bound, not the box. The raise is a compile-time constant with an
  identical HSACO. The lever is still closed, but on its other leg only -- dormant workgroups cost
  0.026 % of wall time, 8 rows duplicates workgroups at identical per-active-WG work, and same KV
  bytes. Those stand; the capacity argument does not.
- Any "does f16 fit" question must be answered against 124.5 GiB, not 64.

## 1. Where fp8 actually pays: nowhere measured, and casper only structurally

| row (strix-play, same silicon, same SDK) | ours | reference | ratio |
|---|---|---|---|
| single-row decode at depth | -- | -- | 1.05-1.09x behind |
| single-row decode 32K | -- | 52.3 | 1.34x behind |
| four-stream 32K undrafted | 69.85-70.41 | 105.7-108.5 | 0.657 (1.52x behind) |
| prefill 12K | 1,307 | 2,693 | 2.06x behind |

The reference reads **2x** our KV bytes per token (32,768 B/position against our 16,384) and wins every
row. **fp8 KV has never been shown to pay anywhere**, and there has never been a controlled f16-vs-fp8
ablation on this box -- the one attempt faulted (section 3).

KV arithmetic at the two hosts' shapes:

| host | positions | fp8 (16,384 B/pos) | f16 (32,768 B/pos) |
|---|---|---|---|
| strix-play 4 x 192K | 786,432 | 12.9 GB | **25.8 GB** -- fits 64 GiB with 38 GiB spare, and 124.5 GiB trivially |
| strix-play 4 x 256K | 1,048,576 | 17.2 GB | **34.4 GB** -- still fits 64 GiB |
| casper 4 x 192K | 786,432 | 12.9 GB | **25.8 GB** against a 28 GiB pool that also holds weights -- **does not fit** |

So fp8's real role is **casper's 4x192K deck on a 32 GB card**, and nothing else. On strix-play it is
buying a capacity nobody has asked for, at a measured 2.06x on prefill.

Note also that "width" and "fp8" are one difference, not two: their 64-key tile is affordable because
f16 elements need no per-element dequant in the inner loop, and our 32-key tile is what fp8 forces.
Widening at fp8 has been refuted on its own (`tools/c2/flash2-tile64-20261213/`: +3.4 % instructions
because the tile's working set goes to scratch).

## 2. What the reference actually ships

`tmp/from-tmp-20261210/hf-ref/model.json`: `inkling-2-mini-swift-loom`, **NVFP4 + Q8_0**,
`context_capacity 262,144`, `draft_depth 3` by default. 262,144 positions x 32,768 B = 8.6 GB of KV at
f16 -- affordable on any host we run. Their f16 choice costs them nothing in capacity.

Their program: 326 kernels against our 248, **85 draft-path kernels we lack** with acceptance
0.55-0.69 against our 0.46, 106 shared bodies differing, zero tensor-core ops in either
(`research/REFERENCE-PROGRAM-DIFF-20261213.md`). Their drafted arm is 118.5-122.2 against 105.7-108.5
undrafted, so speculating is worth about +13 % to them, and our own drafting is currently off.

## 3. The f16 wedge: unexplained, and the named suspect is contradicted by its own record

`tools/c2/apu-f16-arena-20261206/`. Two serves faulted at first kernel use:
`DATA_LOSS(15) gpu.event_wait`, ring timeout, reset, MES teardown failure, no `/dev/kfd` opens again,
human reboot required. `devcoredump` was **0 bytes**.

The "arena geometry disagreed" explanation that travelled into `AGENTS.md` trap 46 is **wrong**:
16,384 B/position is the *fp8 pool* figure (16 planes x 1,024 B), and Stage 0 registered the variant
against a correctly built f16 `storage.loom` (`d1b75d64`, 2,048 B/plane x 16 = 32,768 B/position) with
pool arithmetic verified and dmesg-delta 0 (`REPORT.md`, `SPEC-CORRECTION.md`). The fault has **no
established cause**, and `NOTES.md` carries a triage plan -- one 2k probe on a fresh box, a BF control
run on the same box, the coredump size limit raised first -- that **was never run**.

This matters beyond the wedge: the reference program is f16 throughout and is served on gfx1151, so
"f16 is impossible on this box" was never a supported conclusion.

## 4. The rebase trade

**Gains:** the 106 better-tuned bodies; the 85 draft kernels and their +13 % drafting; a 326-kernel
build that is faster on every row measured, most of all prefill.

**Losses:** the four `_lv` fp8 kernels and the fp8 addressers (worthless on an f16 base); the staging
patch and `Lark.StagingIndex` as written (fp8-addressing-specific -- the theorem shape re-aims at
their staging); casper's 4x192K.

**Survives, and this decides it:** the measurement ladder (`docs/23`), the emulator bridge, the window
drivers and pre-registration discipline, the ledger, the proof method. None of it is attached to fp8.
That is the actual asset and it rebases for free.

**Unknown:** whether the 106 differing bodies are better for *our* purpose or merely differently
specialised (their draft path, their 262K single-session geometry rather than our four-stream one).

**The six only-ours kernels:** no card measurement in `kernel-autotune/RESULTS.md` attributes a win to
the retuned nvfp4 `gu` heads. The MoE sections that exist are `moe_pad` (§37/38), the M=16 tile (§46,
NEUTRAL) and §55 (at the memory wall). So their value is unestablished in both directions, not proven
worthless.

## 5. The experiment that decides it, and the question that gates it

**Serve the reference's published package on strix-play as-is and measure our four rows with our own
harness.** One serve, four probes, ~1 hour. It converts "they are faster" from a published claim on
unknown config into a measurement on our silicon; it triages the wedge with a package built by someone
who got the geometry right; and if it serves clean, the wedge was our variant's defect and f16 reopens.

Preconditions: the box idle, the coredump size limit raised before the run, no retry after a fault, and
a stated recovery (one human reboot, ~10 min, no data).

**Gating question:** is casper's 4 x 192K a requirement or a target we set ourselves?

- requirement -> fp8 stays on casper, strix-play rebases: two programs, one method.
- target -> both hosts go f16 onto their program, the fp8 KV branch and its maintenance cost are
  deleted, and 4x192K leaves the board.
