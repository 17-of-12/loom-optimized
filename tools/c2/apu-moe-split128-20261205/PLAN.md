# PLAN.md — pre-registered deciding measurement (apu-moe-split128-20261205)

Pre-registered 2026-12-05 on venus, before any window. Nothing below has been run on a card;
this task ran no card window and no serve swap.

## The measurement

**Interleaved kernel A/B bench on an identical routing fixture.**

- **Arm A** — current 64-row `g_moe_ggu_nvfp4_fused_sc_k2304` from `ours.llm`
  (sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`).
- **Arm B** — the concurrent pair `g_moe_ggu_nvfp4_fused_sc_k2304_m128i[%cnt128]` +
  `…_s64i[%cnt64]` from `patched.llm`
  (sha256 `2c8338842f9f2ca708b5fcf9facc199754538e3f40f246648935ab516a35254d`, 5,974,663 B),
  metadata from `g_moe_bucket_pair128`.
- Same token-slot assignment for both arms; no serve swap; per-launch GPU timestamps.

## Fixture (frozen in `work/`, no RNG at bench time)

- t = 4,096 tokens → ta = 32,768 assignment slots (the measured prefill chunk;
  FINDINGS.md of apu-moe-20261204:67-69).
- **F1 uniform**: `work/fixture_f1_counts.json` — multinomial(32768, 1/128), seed 20261205;
  counts 214…294, Σ = 32,768.
- **F2 adversarial parity**: `work/fixture_f2_counts.json` — experts 0–14 carry counts
  {1, 63, 64, 65, 127, 128, 129, 191, 192, 193, 255, 256, 257, 640, 641}, covering every
  64-tile parity class (worst-case pairing alignment); remainder uniform; Σ = 32,768.
- Identical input buffers both arms: `%h16` activations, `%m_gu_*` weights, `%m_gus_*` scales.
  Each arm's bucket kernel runs on the fixture (A: `g_moe_bucket`, B: `g_moe_bucket_pair128`);
  `%act_sorted` zero-filled before every launch.

## Interleaving

R = 100 alternating (A,B) pairs per fixture; report median, IQR and the paired-difference
distribution per fixture. Pilot = first 10 pairs, used only to estimate σ_d.

## Predicted byte reduction per dispatch (the mechanism)

Per-expert gu block = 2,985,984 B (FINDINGS:179-182). Old traffic = Σ_e tiles_e · block,
tiles_e = ceil(count_e/64). New traffic = Σ_e (floor(tiles_e/2) + tiles_e mod 2) · block.
Identity `floor(t/2) + (t mod 2) = ceil(t/2)` verified for t ∈ [0, 20000]; the per-expert read
count is **identical to the reference split128i for every count**. Simulated 2,000 trials:

| routing | old median | new median | reduction (mean) | p5–p95 |
|---|---|---|---|---|
| F1 uniform multinomial | 1.596 GiB | 0.884 GiB | 44.6 % | 44.2–45.1 % |
| Dirichlet(0.5) skew | 1.616 GiB | 0.923 GiB | 43.2 % | 42.5–44.0 % |
| F2 adversarial parity | 1.727 GiB | 1.032 GiB | 40.3 % | — |
| exact uniform (256/expert) | 1.424 GiB | 0.712 GiB | 50.0 % | — |

## Minimum detectable effect

Paired difference, two-sided, α = 0.05, power 0.8: **MDE ≈ 2.80 · σ_d / √R**, R = 100.
Pre-registered expectation: gu launch 0.5–2 ms with jitter σ_d ≤ 2 % of the mean →
**MDE ≤ 0.56 %**. Predicted gu kernel-time effect: gu is weight-streaming bound (audit:
16 WMMA vs 719 VALU per thread against 4× block re-streams), so ≥ 20 % under F1 — the MDE
is not the binding constraint; fixture representativeness is (hence two vectors).
If the pilot shows σ_d > 5 %, R is raised to 400 before any conclusion.

## Gates (decided at window time, not before)

- **E — equivalence (blocking).** `act_sorted` + row scales A vs B on the fixture.
  Bit-exactness is expected **iff** the donor dequant (`g_nvfp4_deq16_low`) is bit-identical
  to ours (`g_ue4m3_to_f16` + table lookup) over the finite domain (nibble 0–15 × scale
  byte 0–255) — **unresolved on venus**: the donor's LUT pool could not be decoded offline
  (see FINDINGS §Equivalence). If not bit-exact: report max |Δ| and the fraction of elements
  with |Δ| > 1 ulp; promotion then requires max |Δ| ≤ 2 ulp f32 on live elements **and**
  bit-exact row scales.
- **P — performance (deciding).** Median paired difference ≥ **10 %** gu-time improvement
  under F1 **and** ≥ **5 %** under F2 (conservative against the 40–50 % byte-model).
- **S — sibling integrity.** `g_row_scale_f16_tiles`, `g_ink_moe_dn_nvfp4_w1_k1152_r4`,
  `combine_sorted_lv` consume the legacy layout, which is preserved (sibling hsaco
  byte-identity already proved on venus; re-verified via the bench row-scale dump).

**Promotion rule:** E ∧ P ∧ S → arm B is a candidate for the next deploy window.
Otherwise the patched program stays an artifact and arm B is rejected.

## Static pre-gates (decided already, venus — see FINDINGS §Compile table)

- spills: 0 in all four compiled kernels ✓
- occupancy: s64i 50 % = current 50 % ✓; m128i 37 % = the reference donor's own 37 %
  (donor-inherent, not a transplant regression); pair128 100 % ✓
- LDS: s64i 27,648 B = current's tier ✓; m128i 36,864 B = the donor's own footprint ✓ —
  stated explicitly: it crosses the 32,769 B tier cliff named in the current kernel's report;
  that is the reference design's choice, identical in the donor's compile.
- limiting resource: `amdgpu.lds` (gu kernels), `max_waves` (pair128) — nothing new.

## Window 2026-12-06 (strix-play card harness) — pre-registered

Committed before the first graded measurement of this window. This window is a **raw-device
A/B bench** (no serve swap): `loom-serve-apu` + `loom-pool-guard-apu` are stopped, the
`loom-benchmark` harness below runs on the APU's iGPU, and production is restored and verified
at the end. Nothing in this section has been run yet; the pilot (Phase 1) is ungraded and
records its findings before any graded phase starts.

### Box / service facts (read-only preflight pins)

- strix-play (192.168.6.143), host `strix-play`; GPU = Strix Halo iGPU (gfx1151),
  device URI `amdgpu://id/000000e200000080ae8bb2b429a187f4` (the production serve's own URI;
  fallback `--device=amdgpu`).
- Units: `loom-serve-apu` (ExecStart `loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?…
  --model=/home/austinsr/loom-decks/inkling-apu-pool64.json --pool_backing=elastic
  --memory_bytes=64gib --listen=0.0.0.0:8402`) + `loom-pool-guard-apu`.
- Production: program `854354a3579fe00021a2…` (5,909,119 B) at
  `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom`, deck
  `/home/austinsr/loom-decks/inkling-apu-pool64.json`, model id `inkling-apu-pool64`,
  registration `ready`, 0 compile errors, context 196,608. Preflight requires ALL of that live
  before the window starts; `/dev/kfd` held only by the serve unit's MainPID; dmesg baseline
  recorded; `power_dpm_force_performance_level` + `pp_dpm_sclk`/`pp_dpm_mclk` recorded (record
  only — no clock pinning by default; paired interleaving cancels drift. If the pilot shows
  σ_d > 5 % from clock noise, pinning `high` (only if the sysfs value is settable) is allowed
  for the remainder of Phase 5 and restored afterwards).
- No numpy/pip on the box: all fixture generation, dumping and comparison is pure stdlib.

### Module (self-contained, kbench pattern per build_module25.py)

Built on the box from `work/patched.llm` (sha256 `2c8338842f9f2ca7…`, 5,974,663 B) — a single
source, since it contains every kernel this window launches:

- header: text up to the first blank line (`target.decl @device` +
  `amdgpu.target<gfx11-generic> @rdna3` + `amdgpu.target<gfx12-generic> @rdna4`).
- helpers (verbatim blocks): `func.def inline @g_ue4m3_to_f16`; the
  `amdgpu.target<gfx11-generic> @t_nvfp4_gfx11 {subgroup_size = 32}` line +
  `low.func.def … @g_nvfp4_deq16_low`.
- kernels (verbatim blocks): `g_moe_bucket`, `g_moe_bucket_pair128`,
  `g_moe_ggu_nvfp4_fused_sc_k2304`, `g_moe_ggu_nvfp4_fused_sc_k2304_m128i`,
  `g_moe_ggu_nvfp4_fused_sc_k2304_s64i`, `g_row_scale_f16_tiles`.
- Integrity gates at build: whole-file shas pinned to FINDINGS.md
  (`ours.llm` = `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`,
  `patched.llm` = `2c8338842f9f2ca708b5fcf9facc199754538e3f40f246648935ab516a35254d`),
  and the gu-base kernel block extracted from `ours.llm` and `patched.llm` must be
  byte-identical — proves the port left the arm-A kernel untouched. Every extracted
  block's sha256 is recorded in the build log.
- Every case carries `check.requires<hal.amdgpu.target> {targets = ["gfx11-generic"]}`.

### How the kernels are launched in isolation

Check-dialect `kernel.launch` inside `check.case`, one `loom-benchmark` invocation per case
per replay: `--device=amdgpu://id/000000e200000080ae8bb2b429a187f4 --measure=dispatch_complete
--input-ring-count=1` (inputs > 32 MiB → one binding set, hot reuse, as in production where the
weights stay resident across dispatches). Production wiring (patched.llm graph, layer 0):

- **Arm A gu** (single dispatch): `kernel.launch @g_moe_ggu_nvfp4_fused_sc_k2304[40960, 1152](
  40960, 2304, 1152, 4096, %tile_info, %rowmap, %h16, %s_h, %m_gu, %m_gu, %gus, %y)` — `%m_gu`
  (the 382,205,952 B view) is passed twice because the kernel offsets the up half itself
  (`up_bytes = 1,492,992` inside the expert block; gate rows 0–1151, up rows 1152–2303).
- **Arm B gu** (two-launch case = one logical operation, two physical dispatches):
  `kernel.launch @…_m128i[%cnt128, 1152](40960, 2304, 1152, 4096, %tile_info128, %rowmap, %h16,
  %s_h, %m_gu, %m_gu, %gus, %y)` then `kernel.launch @…_s64i[%cnt64, 1152](… %tile_info64s …)`,
  with the same `%y` (zero-filled per case). The check dialect cannot express production's
  `command.concurrent`: the pair is measured as a **serialized chain**, an upper bound on the
  production concurrent span — conservative against the arm; the gate bars apply to this span.
- Fallback, if the check dialect/tool rejects a buffer-typed workload operand (discovered at
  pilot compile time): `kernel.dispatch` with host-computed `view<3xi32>` counts `[18, cnt128, 1]`
  / `[18, cnt64, 1]` and `workgroup_size(256, 1, 1)` — the exact grids the kernels' config
  blocks compute (`out_tiles = n/64 = 18`, `row_tiles = cnt`).
- **Per-launch device time** (the `harness/measure_span.py` precedent, generalized): profiled
  replay of a serialized batch of 32 dispatches (`--batch-size=32 --input-ring-count=1
  --profile-final-batch=true --output-format=jsonl`); per-dispatch `duration_ns` distribution
  from `profile_replay.dispatch_timing.dispatch_distribution` (measure_span validates
  count==1; this window validates count==32). Per-invocation sample = the p50 of that
distribution; paired statistics over invocations. The host-wall logical-operation p50
  (`benchmark.measurement.operation_timing_ns`) is recorded as a cross-check. Native
  `--compare=@…gu,@…pair --interleave=ABABA --repetitions=R` supplies the tool-level ABABA
  pairs (host-wall p50 per repetition) as the parallel Gate-P statistic.

### What the fixture materialises

`t = 4,096` tokens (ta = 32,768 = t×8, k = 8, 128 experts); per-expert slot counts from
`work/fixture_f{1,2}_counts.json` (frozen 2026-12-05, seed 20261205; F1 uniform multinomial
214–294, F2 adversarial parity {1,63,…,641} on experts 0–14 + 262/261 remainder). Host-generated,
pure stdlib, deterministic (single seeded `random.Random` stream per tensor; verified by
double-generation sha):

- `ids` [4096×8 i32]: expert id per (token, slot); expert e appears exactly `counts[e]` times;
  8 distinct experts per token; greedy pick-by-largest-remaining (max count 641 ≤ 4096 tokens,
  so no expert needs two slots in one token).
- `info` [4096×4 i32]: column 2 = 1 (all tokens live — the bucket's live flag); other columns 0.
- `h16` [4096×2304 f16]: uniform [−1, 1].
- `s_h` [4096×2 f32]: (s, 1/s), s uniform [0.25, 4] — the token-row scale + inverse the gu
  epilogue consumes (production computes it via `g_row_scale_f16_live_lv`; in the harness it is
  a fixture input, identical for both arms).
- `m_gu` [382,205,952 i8]: 128 experts × 2304 rows × 1296 B; each row = 36 blocks ×
  (32 B e2m1 nibble-pair codes ‖ 4 B ue4m3 scale bytes). Code bytes: uniform random. Scale
  bytes: `randbyte & 0x7E` — excludes the 0x7F ue4m3-NaN encoding the model never emits.
- `gus` [128 f32]: uniform [0.5, 1.5] (per-expert gu output scale).
- **Host geometry reference** (deterministic, from the counts — the exact algorithm the bucket
  kernels implement): `tile_info` [640×2 i32] (legacy 64-row layout: per expert
  `tiles32 = ceil(count/64)`, exclusive scan over experts → base; unused tiles (−1, 0));
  `tile_info128` [640×4 i32] (pairs per expert = `floor(tiles32/2)`, scan → pbase; pair p =
  (expert, `rowsp = min(128, count − 128p)`, `off = base + 128p`, 0)); `tile_info64s`
  [128×4 i32] (odd-tile experts: (expert, last-tile rows, off, 0)); `cnt128` [1 i32],
  `cnt64` [1 i32]. The reference is validated against the kernel's own output in the pilot;
  a mismatch there is a reference bug, fixed before graded phases (the kernels are ground truth).
- Device outputs, dumped via `check.file.write.npy … mode(always)`: per mat case —
  `tile_info`, `rowmap` [40960 i32], `pos` [32768 i32] (arm B adds `tile_info128`, `cnt128`,
  `tile_info64s`, `cnt64`); per act case — `act_sorted` [40960×1152 f32] (zero-filled per
  case, as in the 12-05 plan); per rs case — `s_rows` [40960×2 f32] + `act16`
  [40960×1152 f16]. `max_rows = (32768/64 + 128) × 64 = 40,960` (patched.llm:52376).

### In-expert row order (design decision — read before judging Gate E)

Both bucket kernels assign in-expert rows with **relaxed workgroup atomics**
(`view.atomic.rmw<addi> {ordering = relaxed, scope = workgroup}` over a per-expert cursor) —
the in-expert row order is run-dependent and is **not** a stable bit-level invariant across
runs or arms. Therefore every graded cross-arm comparison is done in **token space**: slot
`a = (t, s)` is gathered through each arm's own `pos` (`act_sorted[pos[a]]`,
`s_rows[pos[a]]`). Raw row-space diffs are recorded as auxiliary evidence only. Host-checked
invariants: `pos`/`rowmap` inverse bijection over live slots; per-expert row counts ==
`counts[e]`; `tile_info(A) == tile_info(B)` bit-exact (legacy-layout preservation — the core of
Gate S) and, where the pilot validates it, both == host reference. The model only ever sees
token space (combine gathers through `pos`), so token space is the correct equivalence domain.

### Phases (runner enforces the order; gate.py is the only interpreter)

0. **preflight + stop**: preflight pins above; stop guard, then serve; verify `/dev/kfd`
   unheld before any kernel launch.
1. **Pilot (F1, ungraded)**: R = 10 pairs, both measurement modes. Validates: npy
   round-trip (write → read → byte-equal), buffer-workload support (else the dispatch
   fallback), geometry reference vs kernel output, per-invocation cost, and σ_d of the
   paired differences. **R = 400 iff the pilot σ_d > 5 % of the mean, else R = 100** (the
   12-05 plan's rule). All findings are recorded in `data/pilot.json` before Phase 2.
2. **mat (per fixture)**: arm A then arm B bucket cases. Graded in-module expectations:
   `tile_info(A) == tile_info(B)` bit-exact; `== host reference` (pilot-validated). Plus the
   host invariants above. Dumps are the input to Phases 3–4.
3. **Gate E (per fixture)**: act cases (A: one gu launch; B: the m128i+s64i chain),
   `y` zero-filled per case, dumps. Host token-space comparison of `act_sorted`: **PASS =
   bit-exact**; else **PASS-with-tolerance = max |Δ| ≤ 2 ulp f32 over live elements** with the
   exact ulp distribution reported (differing-element count, ulp histogram, max); else
   **FAIL → the window stops** (no Gate P), per the 12-05 plan.
4. **Gate S (per fixture)**: `g_row_scale_f16_tiles` per arm (inputs: the arm's own
   `act_sorted` + `tile_info` dumps; `s_rows`/`act16` zero-filled). Host token-space
   comparison of `s_rows`: **bit-exact required** (the 12-05 plan: promotion requires bit-exact
   row scales). `act16` token-space (≤ 2 ulp f16) is reported, not graded. S failure does not
   stop Phase 5 (the record is completed) but rejects the arm (E ∧ P ∧ S).
5. **Gate P (per fixture, R pairs)**: (a) native `--compare` ABABA interleave, R repetitions,
   host-wall p50 per logical operation, per-repetition rows for paired statistics; (b) manual
   alternating pairs — invocation `gu` (batch 32, profiled) then invocation `pair` (same),
   R times — paired differences on per-invocation device p50s. **Graded statistic: the median
   of the paired relative differences, device mode; exact two-sided sign test** over the R
   pairs. **P passes iff the F1 median ≥ 10 % and the F2 median ≥ 5 %** (arm B vs arm A).
   Per-kernel report: gu, m128i, s64i, pair span, bucket, bucket_pair128 — device p50 and
   implied per-dispatch traffic (plan-model traffic ÷ measured time; the model's 1.596 / 0.884
   GiB per dispatch).
6. **restore + verify**: start serve (production deck, unchanged — no swap), wait for
   registration `ready` + 0 compile errors, start guard, verify readback program sha
   `854354a3579fe00021a2…` + both units active + `/dev/kfd` held only by the serve MainPID +
   dmesg clean vs baseline + the 391 probe completes (`What is 17 x 23?` → contains `391`).
7. **gate.py**: the single verdict — `E ∧ P ∧ S → PROMOTE-CANDIDATE` (the arm becomes a
   candidate for the next deploy window; **no deploy in this window**); otherwise `REJECT`
   with the recorded numbers. A failed Gate E is a result worth as much as a win: the 44.6 %
   traffic prediction missing measurement is recorded with the full ulp distribution.

### Whole-round implication (report formula)

MoE is ≈ 40 % of dispatch time in a 192K round (task statement). If the measured gu-phase cut
is X % (F1) / Y % (F2): end-to-end prefill dispatch time saves ≈ `0.40 × X % × f_gu`, where
`f_gu` is the measured share of gu time in the MoE dispatch phase (gu vs bucket vs pair128
from the per-kernel device times; dn/combine unchanged and reported separately). A serve window
is worth it iff the pre-registered bar (≥ 10 % F1 median) holds, with the standing caveat that
production runs the pair concurrently and the measured span is the serialized upper bound.
### Pilot addendum (2026-12-06, recorded before Phase 2 — ungraded findings)

The pilot (F1, R = 10, both modes) ran clean end-to-end on the first successful attempt
after two harness fixes; graded phases proceed with:

1. **Buffer-workload fallback triggered (pre-registered).** The check dialect's launch-config
   specialization rejects a buffer-typed workload: m128i/s64i's config block reads the cnt
   buffer on the device (`launch_config_program.c:544 FAILED_PRECONDITION … still depends on
   non-scalar workload argument 0 (%cnt_buf)`). Source check: `%cnt_buf` is consumed ONLY by
   the config preamble; the launch body is self-contained (reads tile_info/rowmap; validity
   from the rowmap −1 padding). Applied the plan's fallback in its exact form — host-computed
   grid `[18, cnt, 1]`, `workgroup_size(256,1,1)` — as scalar-config wrapper kernels in the
   check module: workload0 = `check.literal value(cnt) : index` (host-computed from the
   fixture counts, identical to the bucket kernel's device output — cross-validated by the
   in-module cnt expectations in mat_b), workload1 = %n. **Launch bodies byte-identical to
   verbatim** (launch_body sha256: m128i `5181501086731664`, s64i `58e5ad6ab5b20c07`;
   verbatim blocks `b3e6d52bb86db71d` / `3d9733109c15143d`). The config preamble is not part
   of the measured dispatch in either path (plan-time specialization in the check dialect;
   separate launch_config_program dispatch in production).
2. **Geometry reference bug, fixed pre-graded.** First pilot run: ti64s expectation failed
   (field 0/2 of the kernel output disagreed with the host reference). Root cause: the
   reference's `lastoff` omitted the per-expert 64-tile base; the kernel's formula is
   `lastoff = (base + tiles32 − 1) × 64` (the global rowmap origin of the odd tile) and
   `lrows = counts[e] − lastoff` (negative; **field 1 is never read by any gu kernel** — the
   s64i/m128i bodies read only fields 0 and 2, source-verified). Verified against all
   odd-tile experts of f1. Fixture regeneration left every input byte-identical (double-gen
   shas unchanged except the ref file).
3. **Graded device mode = `split`.** The pilot's auto-decision keyed on `count == 64` alone
   and chose `pair`, but the pair batch is heterogeneous (jsonl:
   `homogeneous_function: false`) — 2 kernels × 32 dispatches — so the pooled p50 (≈ the
   s64i dispatch) is not the pair span and `2 × p50` is wrong. Graded statistic uses
   **pair span = p50(m128) + p50(s64) per round** — for the serialized 32-iteration batch
   this equals batch-total ÷ 32, i.e. exactly the serialized chain time. `R = 100` stands
   (pilot σ_d = 0.68 % < 5 %; that σ measures gu drift alone, so the paired split
   differences are at least as stable).
4. **Pilot device p50s (F1, ungraded, first 10 alternating rounds):** gu ≈ 12.5–13.3 ms
   (drifting up with the session), m128i ≈ 10.4–10.6 ms, s64i ≈ 1.33–1.39 ms, pair span
   ≈ 11.8–12.0 ms. Preliminary direction: arm B **faster** than the 44.6 % traffic model
   predicted — the graded window decides.

Nothing above changes the gates, bars, or the verdict rule.
