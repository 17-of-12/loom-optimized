# W11-B report — expert-id tap built + card window pre-registered

Date 2026-12-16. Host venus (build/compile/emulator). **No card window dispatched, no service
touched.** Lane: `tools/c2/refbase-20261215/w11b-expert-tap/`.

## What I was asked

Locate `g_ink_moe_topk` in the deployed 534f6e73 program; design the minimal ids tap (host-read
path + pricing if a new seam); build it on a copy (scripted patcher), handle trap 52 (storage.loom
declaration), compile for gfx1201, emulator-verify the dumped ids against topk expectations;
pre-register the card window (E measurement) in PLAN.md.

## What I did

1. **Located the kernel** in `work/base.llm.loom` (sha `534f6e73…`, the deployed w8a-combined file):
   - kernel.def `:19862`; launch `(%tokens, %use_dn_scale: i32, %logits, %bias, %dn_scale, %ids, %wts)`,
     grid `workgroups(t,1,1) × workgroup(128,1,1)`.
   - `%ids`/`%wts` = `buffer.alloca<global>` `:51618/:51619` (advance), `:67879/:67880` (verify),
     size `t × 32 B` (`ids_bytes=32`), align 256; ids viewed `view<[%tokens]x8xi32>` at offset 0.
     Program scratch — **overwritten by every visit** (hence per-visit taps, not one end-of-command read).
   - **48 invocations per command**: advance `:51926..:67644`, verify `:68170..:82661`. Visits 0..43 =
     blk.0..19 nvfp4 (`%one_i32`, gu view 382,205,952 B); visits 44..47 = blk.20..23 q8_0 (`%zero_i32`,
     gu view 721,944,576 B). A decode step = one command = 48 topk calls. Draft0 runs `@llm_advance`
     (W8-A advance-band draft0 gains; kl-patch-seq capture is advance-side).
   - W9-B's 95.55 MB/visit reproduced exactly: 4 tokens × 8 experts × 2,985,984 B/expert = 95,551,488 B.
2. **Designed the tap** (`bin/patch_expert_tap.py`, sha `d3f7ff54…`, fail-closed anchors; all 15
   kl-patch-seq anchor families verified against the deployed files first):
   - `g_ink_expert_tap`: 1×128 kernel copying the visit's `t×8` i32 ids from `%ids` into residual
     (slot 0) at `llm.tap_tail`; row 8192 B = header (magic `0x54505845`, t, 48) + 48 visit slots of
     `4×8` i32; `t>4` writes nothing (fail-closed). 48 launch sites after each advance-band topk
     launch under `scf.if %tap_on` (`@llm.expert_tap`, default true — measurement-only package);
     `@llm_verify` untouched (0 sites, verified).
   - **Trap 52**: slot 0 extended by 1,048,576 B **unconditionally** (128 rows; KL-CAPTURE-NOTES §1 —
     a config gate in storage reads false at materialize). No new allocation id, no new
     `buffer.alloca<global>`: `bin/trap52_check.py` PASS — max named offset 7,248,150,528 ≤ declared
     7,248,805,888 (margin 655,360 B), 48 sites all dump to `%features`.
   - **Host-read path — answer**: the sequence-capture channel (`POST /v1/sequences` SSE, base64
     residual rows) is the only tensor host channel in the installed loom-serve
     (docs/FP8-RESULTS.md:148: no logits endpoint; docs/KL-CAPTURE-NOTES.md:69). **Not a new seam** —
     a kl-patch-seq adaptation (capture_epoch triples at 8192 B rows, `@prepare_request` vocab check,
     SELECT/wanted arming). Priced: patcher+compile+emulator done here; window adds casper package
     assembly + capture run ≈ 25 min card time. The chat path cannot carry 6 KB/step dumps (1 token/step).
3. **Built + compiled** (gfx1201, SDK 0.3.0, `bin/compile_tap.sh`): patched llm `af673610…`
   (85,059 lines), storage `c7ec05a3…`, prepare `eb8f65bc…`, control `9537d2c5…`.
   - tap.hsaco `38caa208…` exit 0.
   - topk root: pristine `e3f91e2d…` == patched `e3f91e2d…` (patch doesn't touch its codegen).
   - untouched `g_ink_sconv_stat_add_c2304_t4`: base == tap == `85946d2d…` == **W8-A pin** (base integrity).
   - unrooted patched file: only the documented "mixed default entry categories" rejection,
     **0 STRUCTURE errors** (`build/unrooted-tap.log`).
4. **Emulator-verified** (bridge `run_bridge.sh`, preset gfx1201_r9700, 7/7 rc=0;
   `bin/verify_fixtures.py` all PASS; record `records/emulator-verification-20261216.json`):
   - **topk ties (zero weights)**: t=4, logits/bias 0 → ids `[0,1,2,3,4,5,6,7]` per token (every round's
     winner = smallest remaining id), wts ≈ 1.0 (rel 1e-5). This is what "zero weights → deterministic
     ties" can prove: the tie semantics the tap relies on. It cannot prove real-weight routing.
   - **topk distinct**: boosted bias → ids `[3,7,11,15,19,23,27,31]` exactly, score order.
   - **tap**: header + visit offsets 0/5/12/47 + t=1/t=4 slot geometry + t>4 gate (all 8192 bytes stay
     init 0xAB) + chained topk→tap on device data.
5. **Pre-registered the window** in `PLAN.md` (+ `records/pre-registration-20261216.json`): casper
   GPU 1 / `loom-serve-gfx12` only; stop → backup → patch on casper → tap deck (draft0, sequence
   service, max_sessions 1 — the row-0 tail is shared, concurrent capture not representable) →
   bounded 512-token probe (2 fails → stop) → 4 sessions × (33K prompt in 4096-chunks + 256 single-token
   appends, 1024 valid rows expected) + determinism replay → restore + sha verify. Analysis: E_v per
   visit, distinct bytes/step = Σ E_v × per-expert bytes vs 4.2 GB (gu-only scope), caveats listed.

## What I measured (pasted)

```
$ python3 bin/trap52_check.py
OK llm: buffer.alloca<global> count unchanged (193)
OK storage: @allocation count unchanged (13)
OK storage: slot-0 = feedback_bytes + 1048576
OK geometry: tail=7247757312, spans_max=48, max_offset=7248150528 <= declared=7248805888 (margin 655360 B)
OK llm: 48 tap launch sites, all dump to %features (slot 0)
trap52_check: PASS

[tap-kernel] exit=0 hsaco=38caa2080fdbcbee20f5a47663f3d0601356c7a749c1f8e381fb254c54771220
[topk-pristine] exit=0 hsaco=e3f91e2d1a481c94edc50af9443a149f688c41fd8b488152fcf1e06f836ee2b3
[topk-patched]  exit=0 hsaco=e3f91e2d1a481c94edc50af9443a149f688c41fd8b488152fcf1e06f836ee2b3
[fk1lite base/tap] 85946d2df41e255917288d6b7d0e13dab7772883e37b38155810f684c552eec6 (== w8a pin)
unrooted errors: 1; STRUCTURE: 0   (mixed default entry categories — the documented rejection)

topk-distinct device ids (row0): [3, 7, 11, 15, 19, 23, 27, 31]
emulator runs: 7/7 rc=0; verify: all fixture checks PASS
```

First-attempt failures retained (pins.json `first_attempt_failures_retained`): `view<[2048]xi32>`
parse rejection (1-D static shape is `view<2048xi32>`); missing +4 header offset in the first tap
kernel (ids overwrote the header — caught by the fixture, recompiled to `38caa208`); a verifier
signed/unsigned bug; and `g_ink_sconv_stat_c1024` root-compile failing TARGET/005 **on the base
file** (unassumed `index.cast` to offset — pre-existing, not caused by the tap; proof kernel switched).

## What I conclude

- **tested (symbolic/compile/emulator)**: the tap kernel, its row layout, the trap-52-clean storage
  declaration, and the topk semantics it copies are all correct in isolation at gfx1201. The patch
  leaves every existing kernel's codegen byte-identical.
- **unsupported (pending window)**: in-command wiring of the 48 launches, the capture channel on
  casper/gfx1201 (never run here before — the window's bounded probe is the checkpoint), and E
  itself. The window is pre-registered, not run.
- **The E question stays open** until the window runs; the 4.2 GB / 1124 GB/s anomaly is not resolved
  by this prep — only instrumented.

## What I could not determine

- Whether the sequence service accepts a 33K-token append in one POST or requires ≤4096-chunk
  appends (PLAN uses 4096-chunks — the safe shape; not verified against the service).
- Whether `service.loom`/`model.json` anchors of the deployed package match kl-patch-seq's (no local
  copy of either; the casper patcher run verifies or refuses — PLAN §3 precondition 1).
- Re-tokenization fidelity of the pre-generated completions (BPE boundaries) — caveat carried in PLAN §4.
- Whether the t4_r1 and r1 router-gemv kernels differ in last-ulp rounding (could flip exact ties in E);
  not measurable off-card.

## Friction

- Unclear directions: none.
- Surprising defaults: (1) a 1-D static view shape is `view<NxT>`, not `view<[N]xT>` — the bracketed
  form is dynamic-only, and the parse error names only the integer; (2) `g_ink_sconv_stat_c1024`
  cannot be root-compiled standalone at gfx1201 (TARGET/005 on the *base* file) — any future
  untouched-kernel proof must pick a kernel that actually compiles (w8a's pinned set works);
  (3) the harness i32-arg path works via the 8-byte slot (low 4 bytes) — undocumented in the bridge
  README but exercised here.
- Missing tooling: (1) no local copy of the deployed `service.loom`/`model.json` — the -seq
  adaptation cannot be anchor-verified off casper; (2) no emulator preset that runs the *command*
  (only single kernels) — in-command wiring remains card-only provable; (3) `gate/derive.py` was not
  run: this lane produces no registry numbers (no measured E yet), so nothing here enters a
  derived table — flagged per loom-optimized/AGENTS.md §1.