# L3 — split-K / K-slice decode MoE: the occupancy case, measured

Campaign: `apu-splitk-20261210` · date 2026-12-10 · program `c8ab834b` (APU live program,
`/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`, sha256 verified against the kernel
index header) · record: `records/fill-census.json`

## Question

Decode MoE (`g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4`, `g_ink_moe_dn_nvfp4_w1_k1152_r4`) runs a grid
over **live (token, slot) pairs** — `ta = tokens × 8` (cKU=8, topk=8, no dead slots, AGENTS S4) —
not over experts. At 4 sessions × 1 token that is 32 live pairs. Is the kernel **occupancy-starved**
at that shape, and would a K-slice / split-K decomposition fill the machine? This is the claim to
test (not assume) behind research B item 3 (`lean-kernel:research/KERNEL-RESEARCH-B-20261210.md`,
"small-M/large-K regime; M16 bounded tile shapes, not K-splitting"), which M16's on-card neutrality
(~2 %, below the −5 % bar, because gu/dn are not wave-issue-bound) already implied.

Gate from the task: **build only if fill < 1.5 waves/CU and the chain is issue-limited.**

## Method

1. **SMOKE** — compiled both kernels from `c8ab834b` for the APU:
   `loom-compile program.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<kernel>
   --output=k.hsaco --compile-report=details --compile-report-output=k.report.json` — both rc=0.
2. **Fill census** — ran the bridge
   (`QUAL=/home/austinsr/rocjitsu-venus PRESET=gfx1151 HARNESS=$QUAL/guest/harness-gfx1151
   run_bridge.sh <workdir> <spec.json>`, all rc=0, no exit-75 retries needed) for both kernels at
   t = 1, 2, 4, 8, 16 sessions (ta = 8, 16, 32, 64, 128), with the kernels' own launch configs
   (gu grid `(ta,36,1)@256`, dn grid `(ta,576,1)@32`) and deterministic synthetic inputs
   (`work/gen_inputs.py`; weight buffers 382.2 MB gu / 191.1 MB dn, byte-patterned).
3. Extracted per-dispatch counters (`extract_counters.py`) and tick spans (`plugin-out/tick-span.log`),
   saved per run under `work/run/<shape>/plugin-out`.

Grid/shape derivation (from the program text, not assumed):
gu `launch.config workgroups(%tokens, 1152/32, 1)` — 1152 gate-rows × K=2304 per expert, 8 waves/WG,
2,985,984 B expert; dn `workgroups(%tokens, 2304/4, 1)` — 2304 rows × K=1152, 1 wave/WG, 1,492,992 B
expert. 48 `m_gu_*` / `m_dn_*` weight views → 48 MoE layer-visits per token step. Per pair the kernel
streams the **entire expert**: 2.986 MB (gu) + 1.493 MB (dn) = **4.479 MB of weight bytes**.

## Results

### SMOKE (gfx1151)

| kernel | SGPR | VGPR | occupancy | limiting | WG | waves/WG |
|---|---|---|---|---|---|---|
| gu | 28 | 88 | 100 % | max_waves | 256 | 8 |
| dn | 22 | 51 | 100 % | max_waves | 32 | 1 |

### Emulator fill table (10 shapes)

| shape | WGs | waves | instr/wave | tick span | batches (span/wg-span) | wg-span min=max=mean |
|---|---:|---:|---:|---:|---:|---|
| gu-t1  | 288   | 2,304  | 2956.0 | 6,147  | 3  | 2049 |
| gu-t2  | 576   | 4,608  | 2956.0 | 10,245 | 5  | 2049 |
| gu-t4  | 1,152 | 9,216  | 2956.0 | 18,441 | 9  | 2049 |
| gu-t8  | 2,304 | 18,432 | 2956.0 | 36,882 | 18 | 2049 |
| gu-t16 | 4,608 | 36,864 | 2956.0 | 73,764 | 36 | 2049 |
| dn-t1  | 4,608 | 4,608  | 1048.0 | 5,125  | 5  | 1025 |
| dn-t2  | 9,216 | 9,216  | 1048.0 | 9,225  | 9  | 1025 |
| dn-t4  | 18,432 | 18,432 | 1048.0 | 18,450 | 18 | 1025 |
| dn-t8  | 36,864 | 36,864 | 1048.0 | 36,900 | 36 | 1025 |
| dn-t16 | 73,728 | 73,728 | 1048.0 | 73,800 | 72 | 1025 |

Per-wave mix — gu: vector 2409, scalar 241, control 206, global 95, LDS 4 (74 mnemonics);
dn: vector 747, scalar 158, control 106, global 37, LDS 0 (48 mnemonics). No matrix units, no
spills. These are pure streaming ALU kernels.

**The tick model is exact:** `span = ceil(waves/1024) × wg-span` on all 10 shapes, with the per-WG
span **identical (min=max=mean) at every grid size** — the machine runs 1024-wave batches back-to-back
with zero contention and zero tail skew. Per-wave time does not depend on how many other waves are in
flight (a WG in a 25 %-filled tail batch takes the same 2049/1025 ticks as one in a full batch).

### Fill on the real APU (40 CU × 32 slots = 1280 waves/machine-round)

The task's "64 CUs" is the R9700 card (gfx1201); the APU is the 8060S with **40 CUs** (KFD record in
`docs/STRIX-HALO-BALTHASAR.md`). Fills below for 40 CU; the 64-CU column shows the conclusion is
CU-count-insensitive.

| t (sessions) | ta | gu waves | gu rounds (40/64 CU) | dn waves | dn rounds (40/64 CU) |
|---|---:|---:|---|---:|---|
| 1  | 8   | 2,304  | 1.80 / 1.125 | 4,608  | 3.60 / 2.25 |
| 2  | 16  | 4,608  | 3.60 / 2.25  | 9,216  | 7.20 / 4.50 |
| **4** | **32** | **9,216** | **7.20 / 4.50** | **18,432** | **14.40 / 9.00** |
| 8  | 64  | 18,432 | 14.40 / 9.00 | 36,864 | 28.80 / 18.00 |
| 16 | 128 | 36,864 | 28.80 / 18.00 | 73,728 | 57.60 / 36.00 |

Minimum fill anywhere in the table: **57.6 waves/CU** (gu, t=1) — 38.4× the 1.5 waves/CU gate.
At the deck shape (4 sessions) the dispatch runs **7.2 (gu) and 14.4 (dn) full machine-rounds**.

## Verdict

**The occupancy case is refuted; the build gate is not met. Do not build split-K.**

1. **Not starved at any decode shape.** Every live pair fans out to 288 gu waves (36 WGs × 8) and 576
   dn waves — "32 pairs vs 40 CUs" is never the parallelism unit; the grid is pairs × row-groups. Even
   a 1-session decode (8 pairs) fills 1.8 machine-rounds of gu work. The gate (fill < 1.5 waves/CU) is
   missed by a factor of 38.
2. **The dispatch is work-queue-bound, not latency-exposed.** Span is exactly linear in wave count with
   a constant per-wave time and zero tail skew at all 10 shapes. There is no exposed critical path for
   split-K to shorten: the machine already overlaps a full batch of waves in every quantum.
3. **Split-K is arithmetically neutral-to-negative in this regime.** With T = W + L per wave,
   `span_s/span ≈ (W + sL)/(W + L) ≥ 1` for s ≥ 2 — equal only if L = 0 (then the partials still cost
   traffic: ~1.2 MB per gu dispatch at s=2, t=4, against 95.5 MB of weight traffic), worse if L > 0.
   The only win regime (fewer than one quantum of work, latency-dominated per-wave time) does not occur
   at any decode shape (Q ≥ 2.25 quantums everywhere).
4. **The wall is expert weight bytes, not parallelism.** 4.479 MB of weights per pair per visit;
   6.88 GB worst-case per token step at t=4, vs the 228 GB/s roof (30.2 ms) while the measured MoE
   share is 10.05 ms/step — so per-dispatch traffic is ~94 % L2-served (95.5 MB in ~25 µs = 3.8 TB/s).
   Split-K cannot reduce expert bytes; only fewer bytes (lower-precision/expert-shared weights) or
   better L2 residency could. This is consistent with the on-card M16 result (neutral: gu/dn are not
   wave-issue-bound) and **supports research B item 3** — the measured fill is the missing number for
   that objection.

**Honest boundary of the evidence.** The venus tick model is a work-proportional quantum, not cycles,
and its 16-CU device is not silicon-true (docs/19 §4); the fill conclusion therefore rests on the
*wave counts* (shape arithmetic on the real 40-CU APU) plus the *structure* the ticks show (linear,
contention-free, occupancy-invariant per-wave time). What the emulator cannot see: silicon per-dispatch
fixed costs (launch, expert-miss L2 ramp). If L4's on-silicon IRPF pair (charter: per-dispatch mean
18.8→32.0 µs at 4 rows) shows the per-dispatch cost is dominated by a *fixed* latency rather than wave
work, the t=1 corner (1.125 rounds at 64 CU) would be the only place a K-slice idea deserves a
re-examination — and even there the first machine-round is still full.

## Research B addendum (proposed, for `lean-kernel:research/KERNEL-RESEARCH-B-20261210.md` item 3)

> Measured (apu-splitk-20261210, emulator census of c8ab834b gu/dn r4, 10 shapes t=1..16): decode MoE is
> never occupancy-starved — min fill 57.6 waves/CU (gu, 8 pairs, 40-CU APU) = 38× the 1.5 waves/CU gate;
> deck shape (32 pairs) = 7.2/14.4 full machine-rounds (gu/dn). Dispatch span exactly linear in waves,
> per-wave time occupancy-invariant. Split-K is neutral-to-negative in this regime (span ratio
> (W+sL)/(W+L) ≥ 1; win regime Q<1 not reached); the per-pair cost is 4.479 MB of expert weight bytes
> (94 % L2-served per dispatch), which K-splitting cannot reduce. Confirmed: M16 bounded tile shapes,
> not K-splitting.

## Artifacts

- `records/fill-census.json` — all numbers above, bound to this file
- `work/compile/{gu,dn}.{hsaco,report.json,log}` — SMOKE compiles (rc=0)
- `work/gen_inputs.py` — deterministic input/spec generator (layouts derived from the kernel bodies)
- `work/run/<shape>/{spec.json,plugin-out,counters.json}` — the 10 bridge runs

## Friction

- The task's "64 CUs" is the R9700 (gfx1201); the APU is 40 CUs. Cheap to fix, but it would have
  flipped the t=1 fill from 1.125 to 1.80 rounds — worth pinning per-host CU counts into the task
  statement (or having agents pull them from `STRIX-HALO-BALTHASAR.md`).
- `run_bridge.sh` resolves spec paths relative to the workdir, but the failure message
  (`error=hsaco_missing path=…`) points at the *input* path, not the resolution rule — one extra
  round-trip to find that the bridge chdir's into the workdir.
- The kernel-index "88 launches" count is launch *references* in the program text (89 = 88 + the
  definition line), not per-step dispatches; the program has 48 MoE layer-visits (weight views), which
  is the number the traffic math needs. The index should carry the weight-view count.
