# W11-B card window — pre-registration: measure E (distinct experts per visit)

Status: **PRE-REGISTERED, NOT RUN.** No card window has been dispatched. This file is the
registration; the window executes it verbatim or stops with a named error.

Question (open, W9-B): on R9700 our MoE issues 44 × 95.55 MB = 4.2 GB per decode step in
3.74 ms = 1124 GB/s issued — 1.76× the 640 GB/s DRAM peak. Either the working set is
cache-served or fewer than 32 distinct experts are hit per visit. E = distinct expert ids
per visit per step (128 experts, top-8, 48 visits) is the discriminator.

## 0. What is already proved (prep, venus, 2026-12-16)

| claim | claim class | artifact |
|---|---|---|
| tap kernel `g_ink_expert_tap` compiles for gfx1201 | tested_symbolic→compile | `build/hsaco/tap.hsaco` sha `38caa2080fdbcbee20f5a47663f3d0601356c7a749c1f8e381fb254c54771220` |
| topk kernel untouched by the patch (byte-identical codegen) | tested | `e3f91e2d…` from base and patched file |
| untouched kernel `g_ink_sconv_stat_add_c2304_t4` byte-identical, base compile == W8-A pin | tested | `85946d2d…` == w8a pin |
| patched monolith structurally sound (unrooted: only the documented mixed-entry-category rejection, 0 STRUCTURE errors) | tested | `build/unrooted-tap.log` |
| trap-52 static invariants (no new alloca\<global\>; @allocation count unchanged; slot-0 = feedback_bytes+1 MiB ≥ max tap offset; 48 sites all dump to %features) | tested_symbolic | `bin/trap52_check.py` PASS |
| topk tie semantics under zero weights: ids = [0..7] per token; distinct-score selection exact; wts ≈ 1.0 (rel 1e-5) | tested (emulator gfx1201_r9700) | `work/emulator/topk-tie`, `topk-distinct` |
| tap copies ids to the declared row layout: header + visit offsets 0/5/12/47 + t=1/t=4 geometry + t>4 fail-closed gate + chained topk→tap | tested (emulator) | `work/emulator/tap-*`, `bin/verify_fixtures.py` all PASS |

Patched package files (venus, `work/*.expert-tap.loom`, shas in `evidence/pins.json`):
llm `af673610…` (85,059 lines), storage `c7ec05a3…`, prepare `eb8f65bc…`, control `9537d2c5…`.
Patcher: `bin/patch_expert_tap.py` sha `d3f7ff54…` (fail-closed anchors; all 15 kl-patch-seq
anchor families verified against the deployed files before reuse).

**Not proved by prep:** in-command wiring (the 48 launches firing in order inside a real
`@llm_advance`), the sequence-capture channel end-to-end on casper/gfx1201 (the -seq arm has
never run on this host — the KL seq arm ran on 192.168.6.148), routing under real weights.
The window exists to prove exactly these three.

## 1. Design facts the window relies on (measured from the 534f6e73 program)

- `g_ink_moe_topk` kernel.def at `:19862`; launch signature
  `(%tokens, %use_dn_scale: i32, %logits, %bias, %dn_scale, %ids, %wts)`;
  grid `workgroups(t,1,1) × workgroup(128,1,1)`.
- `%ids`/`%wts` = `buffer.alloca<global>` (`:51618/:51619` advance, `:67879/:67880` verify),
  size `t × 32 B`, align 256 — program scratch, reused (overwritten) by every visit.
  ids view `view<[%tokens]x8xi32>` at offset 0; wts `view<[%tokens]x8xf32>`.
- 48 launches per command: `@llm_advance` `:51926..:67644`, `@llm_verify` `:68170..:82661`.
  Visits 0..43: blk.0..19, nvfp4 experts (`%one_i32`, bias `%m_rb_N`, dn `%m_dns_N`,
  gu `g_ink_moe_gu_nvfp4_w1_k2304_r4`, view 382,205,952 B); visits 44..47: blk.20..23,
  q8_0 experts (`%zero_i32`, bias `%m_rb_N`, gu `g_moe_gu_q8_0_fused_q8_k2304_r4`,
  view 721,944,576 B). One decode step = one command = 48 topk invocations.
- Decode path = `else` of `%gemm` (`t < 64`); prefill (`t ≥ 64`) takes the gemm branch
  (`g_moe_route_tr_live` writes ids there — the tap does NOT run on prefill, by design).
- Draft0 decode step runs `@llm_advance` (W8-A advance-band gains at draft0; kl-patch-seq
  capture launch is advance-side and fired for KL sequence appends). Window deck: draft_depth 0.
- Per-expert bytes: nvfp4 gu 2,985,984 B (= 95.55 MB/visit ÷ 32 reads at t=4, W9-B figure
  reproduced exactly), dn 1,492,992 B; q8_0 fused 5,640,192 B.

## 2. Tap design (as built)

- Kernel `g_ink_expert_tap` (patched llm.loom, after `g_ink_moe_topk` def): 1 workgroup ×
  128 lanes; copies the visit's `t×8` i32 ids from `%ids` into the residual (slot 0) tap tail.
  Row = 8192 B at `llm.tap_tail` (= feedback-region size `max(maximum×36864, span_capacity×4)`,
  set per stage by prepare.loom): `[0]`=magic `0x54505845` ('EXPT'), `[1]`=t, `[2]`=48,
  `[3]`=0; visit v ids at i32 offset `4 + v*32 + tok*8 + k` (v ∈ [0,48), tok < t ≤ 4).
  `t > 4` → writes nothing (fail-closed; row stays stale, host rejects on magic).
- 48 launch sites: after every `@llm_advance` topk launch, under `scf.if %tap_on`
  (`@llm.expert_tap`, default **true** in this measurement-only package). `@llm_verify`
  untouched (draft0 window never runs it).
- Storage: slot 0 extended by 1,048,576 B **unconditionally** (128 rows × 8192 B; max named
  offset at spans_max=48 is 393,216 B past the tail — 655,360 B margin). No config gate
  (KL-CAPTURE-NOTES §1: a gate in storage.loom reads false at materialize). No new allocation
  id, no new `buffer.alloca<global>` — trap 52 structurally avoided (static check above).
- Control: `@capture_epoch` replaced — per-span residual triples `(span, tail + span×8192,
  8192)`; `@prepare_request` inserted (sequence service ABI, vocab check 200058); bind_request
  SELECT/wanted arming (kl-patch-seq h5, key renamed) so head kernels run on sequence spans.
- Host-read path: **the sequence-capture channel is the only tensor host channel in the
  installed loom-serve** (docs/FP8-RESULTS.md:148 — the service route set has no logits
  endpoint; docs/KL-CAPTURE-NOTES.md:69 — `POST /v1/sequences` SSE carries base64 residual
  rows). This is an adaptation of a proven seam (kl-patch-seq), not a new seam. Priced:
  patcher + compile + emulator verification are done (this prep); the window adds package
  assembly on casper + the capture run.

## 3. Window procedure (casper, GPU 1 / `loom-serve-gfx12` only)

Preconditions (fail closed, named error):
1. `sha256` of `/opt/loom/Inkling-2-Mini-fp8kv/program/{llm,storage,prepare,control}.loom`
   equal the four pins in §0/`evidence/pins.json`; `service.loom` + `model.json` hashes
   recorded (kl-patch-seq service/model anchors are NOT locally verified — the patcher on
   casper refuses on anchor mismatch; re-pin the records before running).
2. Production unit file hash pinned; drop-in dir empty; GPU 1 idle (`rocm-smi -d 1`);
   GPU 0 / `loom-serve-qwen35` / `casper-gpu-api` NOT touched (read-only observation ok).

Step 0 (pre-window, production service untouched): run the W8-A-style workload — 4 sessions,
33K-token prompt each, 256 completion tokens, T=0, cached_tokens=0 — record the completion
TEXTS + exact prompt bytes + response shas (`records/pregeneration-*.json`). The window's
teacher sequence = these texts re-tokenized with the package tokenizer (KL-lane pattern;
all ids must be < 200058; tokenizer hash pinned at prep). Caveat carried forward: re-encoded
completion text may differ from the decoded token sequence at BPE boundaries — E is measured
on the run's text-as-re-encoded, stated in every downstream claim.

Step 1: `systemctl stop loom-serve-gfx12`; verify the unit is down and GPU 1 memory freed.
Step 2: back up the five program files + `model.json` to
`/home/austinsr/deploy/pre-w11b.<ts>/` with `.sha256` sidecars (`sha256sum -c` must pass).
Step 3: apply `bin/patch_expert_tap.py` **on casper** against the live files (it refuses on
any pin/anchor mismatch) → `program/{llm,storage,prepare,control}.expert-tap.loom` + patched
`service.loom`/`model.json` (kl-patch-seq hunks, keys renamed; service/model anchors verified
at this step or the window stops). No builds on casper.
Step 4: new deck (kl_arm doc-json pattern): sequence service, `draft_depth 0`,
`context_capacity 196608`, `prefill_capacity 4096`, rows ≥ spans per append, max_sessions 1
(row-0 tail is shared across sessions — concurrent capture is not representable without
per-row tails; four sequential sessions instead), memory_bytes unchanged from production
(the +1 MiB slot-0 extension must fit; if the service refuses at materialize → stop, restore).
Step 5: start `loom-serve-gfx12` with the tap deck (drop-in `--model=` substitution, kl_arm
pattern); wait for `/v1/models` ready (bounded, 96×10 s).
Step 6 (bounded probe — first hard checkpoint): append 512 tokens to a fresh session via
`/v1/sequences`; expect ≥1 SSE row, base64-decode to 8192 B, magic == `0x54505845`,
t ≤ 4, visits == 48, all ids ∈ [0,128). Two failed attempts → STOP, restore, report verbatim.
Step 7 (capture): for each of the 4 sessions in turn: append the 33K prompt in 4096-token
chunks (9 appends; gemm path — rows stale, skipped on magic), then append the 256 completion
tokens **one at a time**, collecting one row per append (decode path). Expected rows:
4 × 256 = 1024 valid rows + 36 stale prompt rows. Determinism check: replay session 1's
sequence a second time; rows must be byte-identical (same magic/t/ids at every visit).
Step 8: stop the service; restore all files from the Step-2 backup; `sha256sum -c`; remove
the drop-in; `daemon-reload`; restart `loom-serve-gfx12`; verify: unit active, program sha
`534f6e73…`, prepare `3a111c8a…`, storage `5133094f…`, control `ebe653e0…`, no stray `*.new`
in `program/`, `/v1/models` + one short content-level completion (W10-A restore pattern),
`rocm-smi -d 1` fault count recorded before/after.

## 4. Analysis (harness, after the window)

Per decode step (t=1 row per session; 4 sessions pooled per visit — see caveat §3 Step 0):
- `E_v` = |distinct ids at visit v| over the 4 sessions' rows (v = 0..47); distribution over
  visits; per-visit-row E (t=1: ≤ 8 distinct of 8 draws).
- Pooled step distinct: `D_step` over nvfp4 visits (0..43) and q8_0 visits (44..47) separately.
- Estimated distinct weight bytes per step: `Σ_{v<44} E_v × 2,985,984` (nvfp4 gu) +
  `Σ_{v≥44} E_v × 5,640,192` (q8_0 fused) vs the 4.2 GB issued figure (gu-only, t=4).
  Cache-served fraction = 1 − distinct/issued. Scope: gu bytes only (dn 1,492,992 B/expert
  added separately if dn reads are not fused into the gu kernel — W9-B's 4.2 GB is gu-only).
- Caveats to carry into every claim: (a) t=1 rows, concurrent t=4 step union approximated by
  pooling 4 independent sessions (different prompts → different hidden states; the t4_r1 and
  r1 gemv kernels may differ in last-ulp rounding — E is robust except at exact ties);
  (b) re-tokenized completions (Step 0 caveat); (c) draft0 advance band only.

## 5. Acceptance / stop

Accept: 1024 valid rows; E distribution reported per visit with the histogram; estimated
distinct bytes/step vs 4.2 GB computed; restore verified (§3 Step 8). Any of: probe fails
twice, materialize refusal, restore sha mismatch, GPU 1 not idle at start → STOP + restore +
report with the verbatim error. No card-card comparison, no production change, no GPU 0.

Cost estimate: pre-generation run ≈ 4 prefills @ ~30 s + 1024 decode steps ≈ 5 min; window
run ≈ 5 min; deploy/restore/verify ≈ 15 min. Total card time ≈ 25 min (bounded by the ready
waits). Evidence goes to `records/` here (committed before any document cites it).

## 6. Pins (window must re-verify, not trust)

| file | sha256 |
|---|---|
| program/llm.loom (production) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` |
| program/storage.loom | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` |
| program/prepare.loom | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` |
| program/control.loom | `ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633` |
| patched llm (venus build) | `af67361072fcbc008492b88133846b8195b3b60cbc274c72b4d005768d571739` |
| patched storage | `c7ec05a30086f8303a7c7add4a6b9d24f20dfe069a9e1d5e5c433f1f252f9612` |
| patched prepare | `eb8f65bc272d6a304a92ce2eb8303606826e5956df0bb5ffff29107bc329d52f` |
| patched control | `9537d2c5f8c340d8b46e534f468c26f591020aba0f428f0cf0d64ab0af082eaf` |
| patcher | `d3f7ff54d3608d1556bba8997b414c4900a9692249f2334fcbb20d04ac6623f2` |