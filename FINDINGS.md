### CORRECTION: the draft feature costs ~1.9 GiB, not 21.4 GiB - the 21.4 reading was deactivated weights
`correction` + `measured`, 2026-12-02. Supersedes the headline of the entry below ("draft_depth 2 retaining
21.4 GiB of pool state"). The measured draft charge, from `inkling/tools/c2/draft195b-20261130/RESULTS.md`
(2026-11-30, pre-registered, SHIPPED arm C): drafter weights **0.3635 GiB** plus a **1.50 GiB region** sized by
the 2 x 196,608 shape, pool capacity carved 1,835,008 -> 1,468,000 slots. `cached` is not a draft bucket: the
draft-0 production baseline reads `cached` 19.959 GiB with `parameters.primary.active=false` (16.19 GiB of
weights after the 15 s idle deactivation) and falls to 1.211-1.471 GiB once a burst reactivates them. The
draft-2 failure burst returned 0/4 in ~7 s, so the weights were never reactivated and the bucket read 21.406
GiB - a symptom, not the cause. Leading cause, to be confirmed: the region is sized by rows x context, so a
`rows 4` deck at 196,608 asks for ~2x the validated 1.50 GiB while four 192K sessions have committed ~26.8 GiB
of 28. The real finding is a shape mismatch: drafting was validated at **2 sessions x 196,608**, where it
measured **+49 % aggregate (67.0 -> 99.5 tok/s)**, and deployed on a **4-row** deck the window never tested.

### The card's "capacity exhaustion" was draft_depth 2 retaining 21.4 GiB of pool state — not a pool budget
`correction` + `measured`, 2026-12-02. Superseded reading: casper's code-8 refusals ("model residency is
waiting for capacity", `registration: failed`, all requests 503 until restart) were the known
elastic-pool residency defect and were chased as a pool-budget / `--parameter_idle_ms` problem; two
investigations closed neutral on that reading. They were not. `draft_depth 2` (shipped 2026-11-30 13:00,
ledger row 10) makes the model's own MTP-block drafter retain draft state in the pool: on a clean gfx1151
host a 4×60K burst leaves **21.406 GiB in the pool's `cached` bucket at depth 2 vs 0.010 GiB at depth 0**
(0.052 after the second burst), committed 26.250/26.805 GiB against the 28 GiB limit, and the SDK
escalates the refusal into a **terminal `registration: failed`, error code 8**, that only a restart
clears; the next burst is 4×503 and depth-2 requests returned 0 output tokens. Startup reservation is
nearly identical across depths (48.067 vs 47.578 GiB; the speculation booking is ~0.47 GiB), so the cost
is runtime retention, not booking. Removing `--parameter_idle_ms=15000` changed nothing — the failure
reproduces on the first burst after a clean start. `draft_depth 8` is illegal (`prepare.loom:95`
`@require draft_depth <= 7`, code 3); the valid range is 0 or 1..7, and the 0..15 printed in
`docs/PARAMETER-SPACE.md` was wrong. The published capacity numbers (772,560 resident tokens across
4×193,140 at 27.16 GiB; 121 tok/s aggregate at 4×124K) were all measured at `draft_depth 0` — which is
why they always fit. Fix: `draft_depth 0` is the validated config for 4×192K
(`deploy/deploy-fp8-4x192k-big.draft0.json`); at 192K context there is no legal depth at which the draft
path both pays and survives the pool (depth 0 keeps 18.08–18.32 tok/s at 127K, anchor-matching).
Detail: `docs/POSTMORTEM-DSPARK-POOL-20261202.md`, `docs/dspark-draft8-verdict.md`.

### Measurement host is strix-play; inference hosts are not test beds
`documented`, 2026-12-02. Clean gfx1151 numbers come from **strix-play (192.168.6.143)** - hrx-loom 0.3.0 in
`~/loom03`, the 17 GB fp8 package sha-verified, `~/apuprof/` harness, `halogen.service` left enabled/inactive.
balthasar and casper are **inference hosts**: read-only for us, no experiments, no restarts to stabilise a
measurement. balthasar's own non-ROCm co-tenant moves the iGPU power budget and made consecutive arms of the
same program differ 2x (stock 9.67 then 5.65 tok/s in one window), while strix-play reproduced the same stock
program at 18.18-18.36 tok/s across four arms. A window that needs the co-tenant gone is not a measurement
window - it is a request to break someone's inference.

### int8 KV on the clean host: +11.7 % at 127K, and it costs bytes
`measured`, 2026-12-02, strix-play, 2 interleaved ABBA pairs, `docs/APU-KVINT8-CLEAN-20261202.md`.
127K: fp8 18.173 vs int8 20.292 tok/s (**+11.7 %**, within-pair 1.114/1.119); 10K: 37.65 vs 38.21 (**+1.5 %**) -
so the "short-context cost" of int8 seen earlier (17.78 vs 25.80) does not exist on a clean box; it was the
co-tenant. `g_ink_attn_split` 31,840 -> 26,094 ms (-18.0 %), store 76.4 -> 84.1 ms (+10.1 %), prefill TTFT
165.1 -> 152.4 s. **int8 is 17,408 B/position vs fp8's 16,384 - 6.25 % larger**, so the win is cheaper
dequantisation, not capacity: at 127K resident that is 2,320 vs 2,184 MiB, irrelevant against a 28 GiB pool and
a 147,456-position ceiling. The earlier 11.44-vs-7.06 comparison is void: both absolutes and the ratio (1.62 ->
1.12) were co-tenant artifacts. Composed int8+V2 is worth at most ~+1.7 tok/s (+7 %) over V2 alone by measured
kernel time - and it does not build (see the composition entry).

# FINDINGS — an append-only ledger

Every durable finding lands here **as it is made**, newest first, one entry per fact. The detail lives in the
document named under "detail"; this file is the index that survives compaction, handoff and reorganisation.

Three rules, learned the hard way in this project:

1. **A finding is only a finding once it is written down with its provenance.** Measured / documented /
   assumed are different words and the entry says which. A number with no provenance is not a finding.
2. **Corrections are appended, never edited away.** The entry that was wrong stays, with the entry that
   supersedes it pointing at it. Three of the entries below exist only because an earlier one was wrong.
3. **Write it when you learn it, not when the work ends.** Two findings in this project were lost for hours
   because they were held for a report that compaction ate.

Status vocabulary: `measured` (a command produced it, quoted), `documented` (recorded elsewhere in the repo),
`assumed` (an input we chose, not observed), `open` (a question with a named test).

---

## 2026-11-30

### The model is gfx1151-ready as shipped — no compiler or program work
`measured`. 164 `kernel.def` = 134 target-agnostic + 15 `@rdna3` + 15 `@rdna4`. All 15 rdna3 compile for
`--target=amdgpu:gfx1151` with `.text` byte-identical to the gfx1100 build; 120 of 134 agnostic kernels compile
standalone, and the 14 failures are pre-existing properties (9 sconv `TARGET/005`, 5 `SUBRANGE/009`) that also
fail on the card. `libloomc.so` carries 22 `gfx1151` references including per-target LDS scheduling tables.
Detail: `docs/STRIX-HALO-DEPLOY.md` §1.

### fp8 is not a compute problem on RDNA 3.5 — it is a conversion problem
`measured` by disassembly. Zero fp8 MMA instructions in 135 compiled kernels; the only matrix instruction is
`v_wmma_f32_16x16x16_f16`, identical on both architectures. The single RDNA4-only feature used is
`v_cvt_pk_f32_fp8_e32`; the gfx1151 build substitutes ~96 `v_bfi_b32` + 72 `v_perm_b32` per site in the KV
store/read path. Corrected later the same day: this is cheap at 10K context and expensive at 127K (below).
Detail: `docs/STRIX-HALO-DEPLOY.md` §2.

### The rocjitsu emulator covers gfx1151 — L1 without hardware
`measured`. rocjitsu ships `configs/gfx1151.json` with a full RDNA 3.5 execution backend; a plugin preset plus
a mirrored run script ran two kernels byte-exactly, and `g_quant_q8` from the deployed program runs
byte-identically under gfx1151 and gfx1201. Caveat: Loom emits ELF MACH `0x4a`, absent from rocjitsu's tables,
which does not matter on the standalone path because ROCR enforces MACH (negative controls confirm).
Detail: `docs/STRIX-HALO.md`.

### It runs on Strix Halo: bring-up passed both rungs
`measured` on balthasar, 2026-11-30. SDK 0.3.0 installed; 17 GB package copied from casper with program
sha256 `113c95b7…` re-verified on the copy; `--list-devices` offers `amdgpu://id/<32hex>` because KFD
`unique_id` is 0. Rung 0 served a correct completion; rung 1 served a 126,849-token context and recovered a
midpoint needle exactly. Detail: `docs/STRIX-HALO-BALTHASAR.md` §2b.

### Warm decode on the APU: 25.8 tok/s at 10K, 7.06 tok/s at 127K
`measured`, streaming-derived, four runs at 10K with a 0.2 % spread. Prefill 1,050 tok/s at 10K against
633 tok/s at 127K; one 127K session holds 24.8 GiB. Four concurrent 127K sessions: 6.5-8.3 tok/s each,
**29.56 tok/s aggregate**, 27.7 GiB. Detail: `docs/STRIX-HALO-BALTHASAR.md` §2b.

### Cold start is 4x in decode and 5x in TTFT — discard the first two requests
`measured`. First request after a launch: TTFT 27 s, decode 6.59 tok/s; second 14.6; then stable at 25.8.
Two of my own earlier claims (a "14.04 tok/s baseline" and a "+55 % from `completion_spin_ns`") were this
transient compared against a warm run. Detail: `docs/STRIX-HALO-BALTHASAR.md` §2b.

### `completion_spin_ns` is worth 0.7 % here, not the 10-45 % our notes claim
`measured` warm-to-warm: flag off 25.78 / 25.78 / 25.80 / 25.82; flag on (two discarded warmups)
25.94 / 25.98 / 26.00 / 22.78. Keep the flag, do not budget it as a speedup. Supersedes the flag
recommendation in `docs/STRIX-HALO-BALTHASAR.md` §2.
Detail: `docs/STRIX-HALO-BALTHASAR.md` §2b.

### The scale arena is a 17th plane, and the geometry record only knows 16
`measured`, 2026-11-30. The 1088-stride diagnosis said the host commits only to the extent the pool geometry
record describes. The side-arena build removed the stride change (code region stays 1024 B/position, fp8 page
geometry untouched) and moved the block scales into a region *after* the 16 code planes. Result: **registration
succeeds** — the parameter phase, which is where the 1088 build died, is clean — and the fault moves to the first
real inference request (`DATA_LOSS(15)` at `gpu.event_wait`, same `GCVM_L2` signature).

The arithmetic explains it: 16 planes x 64 B of scales per position = exactly **1,024 B per position**, i.e. the
scale region is precisely one extra plane at the existing stride. It sits at byte `pool x 16384`, outside the
`geometry_view[0] = 16` planes the record describes, so the host never commits it.

So the fix is not a new layout, it is a one-value geometry agreement: describe **17 planes** (the scale region
being the 17th) and address the scales as plane 16, or find the field that currently bounds commit extent and
extend it by `pool x 1024`. `open`: test the 17-plane variant; if `geometry_view[0]` also drives kernel plane
addressing, a separate extent field is needed instead.
Detail: `tools/c2/kvint8-sidecar-20261201/`, `~/sc-load.log` on balthasar. APU restored to fp8 and verified
("hello", 3.3 s).

### int8 KV will not load on the APU, and the trigger is the 1088-byte stride
`measured`, 2026-11-30, seven attempts. The patched int8 program (store → read → storage, all fail-closed
patchers passing, 1,587 kernels compiled with 0 errors 0 warnings) dies at registration with a GPU protection
fault in the **parameter phase**: `GCVM_L2_PROTECTION_FAULT_STATUS 0x00841051`, `PERMISSION_FAULTS 0x5`,
`MAPPING_ERROR 0x0`, `RW 0x1` — the page is **mapped but not writable**, i.e. a write into pool memory the
host had not committed, not a bounds error.

The combination matrix isolates it: `fp8-llm + int8-storage` (stride 1088) **also fails**, and so does a
3-row arena that is *smaller* than the fp8 arena that works. So it is not the kernels, not the arena size, not
overcommit. The stride value itself is the trigger, and f16 (stride 2048) loads and ran the same day.

Mechanism, from strace: the host reserves 16 x 1 GiB `PROT_NONE` chunks and commits them `RW` as needed, then
a 33.97 GiB `PROT_NONE MAP_NORESERVE` window; fp8 gets a 48.3 GiB window for the same pool. First fault lands
at pool-absolute ~21.6 GiB against a committed peak of 18.4 GiB — the GPU writer ran **3.2 GiB past the commit
front**. That is host-side elastic commit scheduling in loom-serve 0.3.0 meeting an int8 geometry.

**The design fix is obvious in hindsight and it avoids the trigger entirely: do not change the position
stride.** Keep the KV data plane at 1,024 B/position (int8 fills exactly the space e4m3 used) and put the
per-32 block scales in a **separate side arena** — 8 B per plane per position, 16 planes, which at 589,824
positions is ~75 MB. Same footprint win, no stride change, and the code path the APU already runs stays intact.
`open`: re-patch on that layout and retry the APU A/B; and separately, this looks like an upstream loom-serve
defect worth a minimal report (a non-power-of-two position stride breaks elastic commit sizing).
Detail: `docs/KVINT8-APU-AB.md`, `tools/c2/kvint8-read-20261130/apu-run/NOTES.md`.

### The "34 ms is per-launch dispatch re-entry" reading was wrong — Δ is device-side
`correction` + `documented`, 2026-12-02. Superseded claim: `docs/APU-TIMING-20261202.md`
§3–§6 (original form) — at 1K, 34.2 ms of the 61.7 ms step (25.5 µs × 1,339 launches) was read
as **per-launch dispatch re-entry** (55 % of the cont-H step "is re-entry, not work"), with the
CU/wall inflation attributed to "KFD queue re-entry under co-tenancy". That reading is **wrong**.
Source audit (line numbers verified): a decode step is one Loom command, recorded once into one
reusable HAL command buffer (`text/stages.c:318-322`, `command/hal_command_buffer.c:366-446`),
submitted with one non-blocking `iree_hal_queue_execute` (`execution/execution.c:315-339`); the
host waits exactly once per step on the feedback semaphore (`execution.c:501-506`). All ~1,339
dispatches ride as blocks in one AQL submission packet (`queue/aql/queue.c:847-862`), and the
per-dispatch profile spans are stamped by GPU **firmware on the device** (`queue/aql/packet.h:101-104`).
So Δ = CU-sum − wall is device-side (firmware per-packet overhead + span overlap), not host time.
A host-block story cannot produce CU-sum > wall in any regime, yet CU-sum exceeds wall in the
solo single-request arms with no GPU co-tenant (`tools/c2/apu-profile-20261202/decomp.json`:
f10k2 31.63 vs 27.6 ms; f127k 106.72 vs 80.12 ms). `host_execution_*_total=0` is structural —
the AMD GPU profile driver supports only the QUEUE / DISPATCH / EXECUTABLE-METADATA families
(`runtime/src/iree/hal/driver/amd/gpu/profile.c:626-633`), so those counters had nothing to sum;
they were misread as missing attribution. Unaffected: the census (1,338.8/step), the microbench
(24.8/8.6/3.6/2.9 µs vs batch depth), the CU/wall table, and the fusion estimate (≈6.8 ms/step
at 1K, ≈11 %; ≈1.7 ms at 10K, ≈5 %). Detail: `docs/APU-TIMING-20261202.md` (correction block),
`docs/APU-SUBMISSION-20261202.md` (code trace).

### V2 attention (4 KB LDS page staging) halves the 127K kernel — +35.7 % end-to-end
`measured`, 2026-12-02, balthasar, contended (no quiet window; clean-box verdict INCONCLUSIVE
per the pre-registered boundary). `g_ink_attn_split` — the kernel carrying 44 % of decode time
at 127K (`docs/APU-KNOBS-20261202.md`) — with V2 (4 KB K/V page staged to LDS, wave 0,
`pipeline(16)` burst, one workgroup barrier; stock per-token compute from LDS): **−48.6 % kernel
time at 127K (3495 → 1798 µs/launch)** and **+35.7 % end-to-end (17.98 → 24.40 tok/s)**, three
interleaved pairs with per-pair kernel ratios 0.514 / 0.517 / 0.513, **bit-identical to stock in
L1 on all three cases** (cross worst 0.0 in A/B/C; negative controls v1bad/v2bad fail as
required), needle (ZQ-4417-K, 126,839-token prompt) and arithmetic (139,759-token prompt → 391)
checks passed, sibling kernels unchanged (`g_ink_attn_split_swa` 34.5 vs 34.6 µs). At 10K the
same variant is −30.8/−30.7 % kernel with +2.0/+4.6 % e2e (attn is ~4–6 % of dispatch at 10K).
The V1 fallback trigger (≥2× contended regression) did not fire; :8402 restored to stock and
re-verified. Detail: `/home/user/projects/inkling/docs/APU-ATTN-V2-20261202.md`,
`/home/user/projects/inkling/tools/c2/attnvar-20261202/`.

### KV storage is 15.78 KiB/token, measured directly — the 8.8 KiB derivation is refuted
`measured`, 2026-12-02. Committed-bytes slope on the APU: a 36,773-token prompt moved 0.54 GiB,
a 147,359-token prompt moved 2.165 GiB, so (2.165-0.54) GiB / 110,586 tokens = **15.78 KiB/token**. That is the
documented 16 KiB, it is what the engine charges at admission, and it matches the independent
arXiv:2611.29092 arithmetic (bf16 32 KiB -> fp8 16 KiB). The entry below that derived ~8.8 KiB from subtracting
components out of a pool report is therefore **wrong and superseded**; the subtraction's hidden assumption (that
nothing else was retained) was the error. Consequence: balthasar's four 127K sessions need ~8.15 GiB of slab, not
4.17, and the 28 GiB pool is tighter than the corrected model implied. Detail: this entry.

### Prefix extension reuses the prefix — deep agents on the APU are viable
`measured`, 2026-12-02. Same session, 68,924-token base: first turn **131.8 s**, then appending 3,444 tokens cost
**13.6 s with 65,536 cached**. So a growing agent conversation pays the delta prefill, not a full re-prefill, and
the 200 s cold-start cost is paid once per conversation rather than once per turn. This is the single most
important usability fact for the APU, and it was the open question after the cache fix.

### Two deep sessions exhaust the 28 GiB pool and take the model down
`measured`. After a 147K session and a 115K session, registration flipped to `failed`, `code 8, "model residency
is waiting for capacity"`, `/v1/models` empty. Not a fault, not a crash: capacity. Restart recovers. Operationally:
restart between heavy arms, and do not expect two deep rows to coexist at this pool size.
Detail: `FINDINGS.md` (this entry), `~/restored3.log` on balthasar.

### int8 KV is complete and 1.62x faster at depth — the fix was the writer, not the geometry
`measured`, 2026-12-02. The previous entry's diagnosis was right: the serving dispatch stored pool K/V through
kernels the patch chain never converted. With `g_ink_sconv1_dyn_kv_prep_store` (+`_rdna4`) and
`g_ink_sconv_commit_kv_c1024` converted to int8 + side-arena f16 block scales, the APU measures **11.44 tok/s at
127K against fp8's 7.06 (1.62x faster)**, needle recovered at 127,402 tokens, "17 x 23" -> 391, registration ready,
no `GCVM_L2` faults. Cost, reported honestly: **17.78 vs 25.80 tok/s at 10K** (1.45x slower) and prefill 462 vs
633 tok/s — int8 KV is a depth-regime format, not a universal one.
The durable fix is not the patch but `check_pairing.py`: it enumerates all 175 pool-plane views across 32 kernels
and refuses when a read and a write disagree in format. Against the pre-fix build it reports exactly the 2 broken
sites. An isolated store->reader round-trip cannot catch a dispatch pairing an old writer with a new reader; a
whole-program pairing assertion can.
`open`: the quality gate. No KL, top-1 or capability suite has been run on either arm, so "SHIP" here rests on
behaviour and on the offline 6.10x study, not on a measurement of this program.
Detail: `docs/KVINT8-COMPLETE.md`.

### The int8 readers were patched but the dispatch never calls their writer
`measured`, 2026-12-02. The sc17 build registers and runs with **no GPU faults**, and produces incoherent text:
the model re-reads the prompt and cannot terminate. Cause, from line-level audit: the patched readers dequantize K
as `int8 x f16 block scale`, but the only kernels writing side-arena scales are `g_ink_kv_prep_store` (launched
only by `@llm_verify`, which `draft_depth 0` never runs) and `g_ink_kv_prep_store_lv` (zero launch sites). The
main decode dispatch `@llm_advance` stores pool K/V via `g_ink_sconv1_dyn_kv_prep_store` /
`g_ink_sconvt_dyn_kv_prep_store`, which the patch chain **never converted** — they still write e4m3 with no
scale. So K is reinterpreted garbage at all 8 full-attention layers while V stays consistent, which matches the
symptom exactly (coherent local text, dead long-range attention). Second, smaller mismatch: the SWA pool commit
writes f16 where the patched SWA fallback reads int8.
`open`: port the proven int8+scale block into the two `*_dyn_kv_prep_store` kernels, align the SWA commit path,
and add a dispatch-level end-to-end emulator check — an isolated store->reader round-trip cannot catch a caller
pairing an old store with a new reader.
Detail: `docs/KVINT8-SIDECAR-17PLANE.md`, `docs/KVINT8-APU-AB.md`.

### A byte-accounting instrument exists and reproduces the card to 0.6 %
`measured`, 2026-12-02. `tools/c2/byte-accounting/` attributes every byte a decode step moves to dense, head,
experts, KV, recurrent state and activations, with each constant re-derived from the deployed program by
`verify_program.py` (PASS) and 17 selftest invariants. It reproduces the card's 4x124K step: 18.35 GB / 32.1 ms =
**571.5 GB/s against 575 measured, -0.6 %**. On the APU the same byte model leaves 45 % (1x10K), 78 % (1x127K) and
31 % (4x127K) of the step unexplained by bandwidth — i.e. **at depth, most of the APU step is not memory traffic**,
which is the quantitative form of the e4m3-conversion diagnosis. Two model errors were caught by verification: the
per-visit dense is 100-150 MB (visits 18-41 re-execute blocks 6-17), and there are two c2304 sconv histories, not
one.
Detail: `tools/c2/byte-accounting/README.md`.

### The APU does 100 t/s aggregate at eight short-context streams — no engine deficit
`measured`, 2026-12-01, balthasar, the deployed fp8 program, 192-token outputs, streaming:

| streams | context | per-session | aggregate |
|---|---|---|---|
| 1 | ~1K tok | 23.7 tok/s | 23.7 |
| 4 | ~1K tok | 12.2 each | 49.0 |
| 8 | ~1K tok | 12.2-12.8 each | **100.2** |
| 4 | ~8K tok | 9.3 each | 37.2 |
| 4 | ~127K tok | 6.5-8.3 each | 29.6 |

Against upstream Loom's claimed ~108 t/s four-stream on the same class of hardware, this refutes the premise that
our engine leaves a 3x engine deficit: at eight short streams we are within 10 % of their number. Per session the
cost is depth (23.7 -> 9.3 -> 6.5-8.3), which is the e4m3 conversion and KV traffic we already diagnosed — a
program property, not a scheduling one. Aggregate roughly doubles per doubling of streams up to 8, so the APU is a
capacity-and-concurrency machine and a single deep session is the worst use of it.
Consequence: an engine fork is not justified by performance. The byte-accounting instrument and persistent
sessions are; speculation for latency, not throughput.
Detail: `docs/ENGINE-FORK-ASSESSMENT.md`.

### The instrument's first live reading measures budget, not capability
`measured`, 2026-11-30, against balthasar `:8402`. 8K depth: repair 18/26 (69 %), retrieval 12/12 (100 %),
lean 22 skipped (no `lean` binary anywhere here). 32K depth: repair 19/26 (73 %), retrieval 12/12. **Every
repair failure had `finish_reason=length` at `max_tokens 2048` with the model's default `high` reasoning level —
not one wrong answer was observed; whenever the code block completed, the test passed.**

That is a finding about the deployment and about the instrument: the deployment's 2048 output cap plus a
reasoning model means a code task can be starved before it writes anything, so a pass rate under this config
measures budget exhaustion. Per-task results also flipped between depths (`repair_18`/`21` pass only at 32K,
`repair_25` only at 8K) on a single seed, so no difficulty ordering is claimable. The endpoint accepts
per-request `max_tokens` and `reasoning_effort`, which is how the next run de-confounds the two.
Detail: `instrument/runs/RESULTS-20261130.md`.

### The int8 read path exists and is emulator-verified — and my 11-site count was wrong
`measured`, 2026-11-30. The real census is **8 reader kernels** (4 split-family, 4 flash2 twins), **27 K-dequant
`extf` lines**, **20 `g_kv_offset8` call sites** and **8 `%pos_bytes 1024` stride constants** — 71 fail-closed
site operations, not 11 edits. The chain store→read patches, compiles all 10 kernels for gfx1151 and gfx1201
(gfx1250 correctly fails, so the target is real), and runs on the gfx1151 emulator with **100.0000 %
agreement** on `g_ink_attn_split` (3312/3312 pm, 3312/3312 pl, 423,936/423,936 po) and on the smallest reader
`g16_ink_attn_split_listed` (248,832/248,832), single-key tokens bit-exact, inactive slots untouched; negative
controls fail correctly (wrong scale block 78.6 %, e4m3-era interpretation distinguishable).
Not verified: silicon execution, performance, and quality — all three need a real run.
Detail: `tools/c2/kvint8-read-20261130/SPEC-READ.md`.

### The e4m3 software conversion is the depth cost — proved by making it worse and getting faster
`measured`, 2026-11-30. The A/B that settles the entry below. Same weights (**byte-identical**: both packages
carry `Inkling-2-Mini-UD-Q4_K_XL.gguf`, `parameter/` 18,032,038,016 B, shard sha256 prefix `e62d463c135ffe28`),
different KV dtype:

| program | 10K decode | 127K decode | depth ratio |
|---|---|---|---|
| deployed fp8-KV (`113c95b7…`) | 25.80 tok/s | 7.06 tok/s | 0.274 |
| f16-KV (`6ed9429d…`, 22 Nov) | 17.59 tok/s | **9.22 tok/s** | **0.524** |

f16 is **31 % faster at 127K while carrying twice the KV traffic** (32 KiB/token admitted against 16). More
bytes, less time: the step is not bandwidth-bound at depth, and the term that is left is the e4m3 read path,
whose conversion on gfx1151 is bit manipulation. The f16 program is six optimization rounds old — which makes
the result conservative, since that program is 32 % slower at 10K where the conversion is negligible.

Cost of the test, and why f16 is not the fix: a 127K f16 session plus its prefix pin does not fit a 28 GiB pool
— the second request fails `503 RESOURCE_EXHAUSTED` ("retained state leaves insufficient completion capacity").
int8 at ~1.06x fp8 bytes is the fix; f16 at 2x is not.
`open`: patch the 11 K-read sites for int8 and re-run this same pair on the APU — expected to beat e4m3 at
depth and match it at 10K.
Detail: this entry; raw logs `~/f16depth.log` on balthasar.

### The depth cost on the APU is not bandwidth — it is per-token attention work
`measured` step times imply ~250 GB/s effective at 10K (the LPDDR5X ceiling, which validates the bandwidth
model where it was built) but only ~76 GB/s at 127K, which no traffic model produces. The term that scales like
the measurement is attention work per token, and on gfx1151 the e4m3 conversion is software.
`open`: falsify with an f16-KV or int8-KV build at 127K — if the diagnosis holds both beat e4m3 at depth and are
indistinguishable from it at 10K. Detail: `docs/STRIX-HALO-DEPLOY.md` §4.

### Prefix reuse on the APU is a configuration fact, not a device bug
`measured` + `correction`. `cached_tokens` is quantised to the prefill epoch (4,096) and
`prefix_cache_capacity` is a **record-slot budget, not bytes**. At capacity 2 the **card itself** reports
exactly 4,096 (probe 1c cap2), which is what the APU reported — the APU was reproducing the card's signature on
a document that had not caught up with the card's cap-8 fix. At capacity 8 on a fresh server the APU caches
**139,264 of 139,781 tokens**: repeat 285.92 s → **3.19 s (90x)**, streaming TTFT 2.76 s, ~2.6 GiB pin; and at
34,916 tokens 58.80 s → 9.08 s with the needle still recovered. Supersedes the same-day claim that prefix reuse
was "the open problem". Detail: `docs/PREFIX-CACHE-1151.md`, `-MEASURE.md`, `-CARD-BASELINE.md`.

### Two device-specific limits worth knowing
`measured`. (a) `prefill_capacity >= 8192` does not compile for this program on gfx1151: 8192 rejected by a
`pool_arg` range check (`llm.loom:20752`, 2,359,296 outside [16, 2,097,152]), 16384 by `@llm.tokens`
(`:50833`); the boundary is 8191, which registers, and 7168 is slower than 4096. (b) `X-Loom-Session` is inert
on this build — `session_cache_endpoints` stays 0 — so multi-agent reuse rests on shared prefixes, not pinning.
Detail: `docs/PREFIX-CACHE-1151-MEASURE.md`.

### The card is currently in the same 4,096 regime as the APU was
`measured` read-only on casper. The live drop-in points at
`draft195/arm-docs/deploy-fp8-4x192k-big.draft2.json` (`prefix_cache_capacity 2`, `draft_depth 2`), not at
`/opt/loom/deploy-fp8-4x192k-big.json`. The cap-8 deep-reuse configuration was rolled back after the 28 Nov
soak, so card-side deep agent turns also pay full prefill today, except same-session repeats.
`open`: re-test cap 8 on the card with the resid-20261129 soak discipline — a rejected deep round terminally
kills registration. Detail: `docs/PREFIX-CACHE-CARD-BASELINE.md`.

---

## 2026-11-29

### Correction in progress: 16 KiB/token looks right after all, and my 8.8 KiB subtraction is suspect
`open`, 2026-12-01. An independent paper on **this model** — arXiv:2611.29092, verified against the arXiv API —
computes Inkling-2-Mini's bf16 KV at **32 KiB/token** (7.76x compression gives 4.37 GiB at 1M tokens), which is
8 global visits x 2 planes x 1,024 elements x 2 B. At fp8 that is exactly the 16 KiB/token our own docs state
(`MODEL-GEOMETRY.md:92`, `RESULTS.md:610`) and exactly what the engine charges at admission (`pool_capacity`
1,835,008 for 28 GiB; f16 917,504 = 32 KiB/token, a clean 2x).

So the entry below — which derived ~8.8 KiB/token from subtracting weights, workspace and storage out of a
24.91 GiB pool report — is most likely wrong, and the 16 KiB figure is right. The subtraction's assumption that
nothing else was retained is the weak link. It stays recorded because the arithmetic and its cap argument were
real; it is now marked as superseded pending one direct measurement: read `pool_resident` and
`elastic_state_committed_bytes` for the same session at 32K and at 124K, difference them, and divide by the token
delta. That slope settles it, costs one session on either host, and should have been the measurement in the first
place. Consequence if 16 KiB holds: balthasar's 4x124K slab is ~8.15 GiB not 4.17, and the 28 GiB pool is
tighter than the corrected model suggested — but the measured behaviour (four 127K sessions, 27.7 GiB KFD) is
unaffected either way.

### KV footprint is ~8.8 KiB/token; 16 KiB/token is the admission rate
`measured` from `docs/FP8-RESULTS.md:74-82`: 24.91 GiB retained for 772,560 tokens, less weights, workspace and
storage ⇒ 8,700-8,992 B/token. The cap argument does not depend on the weights estimate: total 27.16 GiB with
16.19 GiB of weights caps KV at 8.72 GiB = 11.8 KiB/token, so a 16 KiB footprint is excluded outright. 16 KiB
is what the pool charges at admission (28 GiB / 1,835,008 = 16,384 B), which is why four 193K rows fit with
headroom. Corrected model reproduces the card's 4x124K commit to within 4 % (24.6 vs ~25.6 GiB).
Detail: `docs/STRIX-HALO-DEPLOY.md` §5.

### int8 + block scale beats e4m3 by 6.10x on score error, and the store path is emulator-verified
`measured`. Offline study 0.01890 (e4m3) vs 0.00310 (int8+block); then on the real toolchain the patched
`g_ink_kv_prep_store` compiles from the 5.8 MB program and runs with K codes 100 % within ±1 LSB (8192/8192),
scales 100 % bit-exact (256/256), V unchanged. Two measured semantics: `vector.roundf` is half-away-from-zero,
`vector.fptosi` saturates in the f16-underflow corner.
Detail: `tools/c2/kvint8-spec-20261129/SPEC.md`.

### The outcome instrument exists, with three families and a stop rule
`measured`. 60 tasks (26 repair, 22 Lean, 12 retrieval); scorer grades by execution, requires a repair task's
buggy source to fail, and `--selftest` reports 38 pass / 22 skip (`LEAN_BINARY_MISSING`) / 0 fail. `depth.py`
builds deterministic prompts at 8K/32K/124K with placement variants; `run.py` drives an OpenAI-compatible
endpoint with the residency trap handled and rows written before scoring.
Detail: `docs/INSTRUMENT.md`, `instrument/README.md`.

### Two paths `docs/dspark-draft8-verdict.md` cites do not exist in this repository
`doc-defect` + `static`, 2026-12-08, found while registering `tools/c2/apu-d7-width-20261208`.
The verdict doc (and the earlier draft of that window's PREREGISTRATION) cite
`docs/09-BENCHMARK-RESULTS.md` (`:51`, `:105`, `:183`) and `tools/check-prereg-before-stage.py`
("gate 1 … (PASS)"). Neither path exists: `docs/` has no `09-*` file (the cited lines are in
`docs/dspark-draft8-verdict.md` itself) and `tools/` ships `commit.sh`, `fixture_program.py`,
`make-manifest.sh`, `reproduce_program.sh`, `serve-variant.sh`, `probe/`, `c2/` — no prereg checker.
So the gate that is supposed to stop staging before a PREREGISTRATION commit is not runnable, and its
"PASS" cannot be reproduced. `tools/c2/apu-d7-width-20261208/analyze.py --prereg-check` /
`--embed-registration` is the reproduction for that window (the registered block is generated from the
code, then re-read and diffed in the same process); the shared `tools/` tree was not patched because it
is dirty with other agents' in-progress work. Fix: land the real `tools/check-prereg-before-stage.py`
(generalised from `analyze.py:check_prereg`) and repoint the verdict doc's `docs/09` cites at the file
that holds the content.

### The arm-B deck artifact and its `deploy/` staging copy had been lost from the tree
`artifact-loss` + `static`, 2026-12-08. `deploy/deck-inkling-apu-pool64-d7-rebased.json`
(`f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15`) and the copy on strix-play
(`sha256sum /home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json`) both existed earlier on
2026-12-08 and are now absent, while `tools/c2/apu-d7-width-20261208/stage.sh` — the script that
registers them — was also missing from the window directory. The window directory was untracked, so
nothing was recoverable from git; the deck text was regenerated from the committed generator
(`mkdeck.py render`, hash verified against the registered value) and re-staged. Root cause not
established (untracked artifacts on a shared NFS tree). Rule this supports: stage *and commit* the
deck text in the same commit as the registration, which is what commit `1526722` now does.
