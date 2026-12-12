# APU window pre-registration — merged route kernel (C2), re-registered for the APU

Date: 2026-12-11. Lane: `c2-register-20261211`. Status: **re-registered, built,
statically verified — NOT executed; no APU card time spent.** Supersedes
`tools/c2/c2-route-20261210/APU-WINDOW-PREREG.md` for the APU side: the original
pre-registration's Arm-B construction was over-broad in one place (site families)
and unbuildable in another (the `cnt_done` buffer), both resolved here. The card
window (`CARD-WINDOW-PREREG.md`) is untouched and still requires a casper-bound lane
and this window's live verdict.

## Why the re-registration

The C2 window was previously reachable only through a pre-registration whose
execution constraints named the card host (casper), so an APU-bound lane (strix-play
only, no casper) could not dispatch it and stopped correctly (bench3, 2026-12-11).
This file re-registers the APU-side window: same question, same gates, APU host only.

## What this window measures (unchanged from the original)

On the APU program, does replacing the live route pair
(`g_ink_moe_topk_lv` + `g_moe_bucket_split128i`, the 48 gemm-branch sites per
command; `g_ink_moe_topk` + `g_moe_bucket_split128i`, the 48 verify-family sites per
command) with the merged `g_moe_route_bucket_split128i` (grid = tokens+1, a launch
argument) plus removal of the 14 dead-MoE defs change decode speed at the production
shape? The lane REPORT §2 (c2-route) found the dispatch boundary to be the program's
only cross-WG visibility mechanism (zero device-scope atomics, zero `scf.while`,
zero acquire/release program-wide; the dead `g_moe_route` documents a measured race),
so "does the pair's separation exist for a measured reason?" is open. Its verdict is
the live answer `CARD-WINDOW-PREREG.md`'s stop rule requires before the card window
may be dispatched.

## Scope facts (re-verified live 2026-12-11 from the repo host, read-only)

- `systemctl is-active loom-serve-apu loom-pool-guard-apu` → **active / active** (SSH, read-only).
- `http://192.168.6.143:8402/v1/models` lists exactly one model,
  `inkling-apu-pool64-d3-rebased`, registration **ready**, context_length 196608,
  phase idle, admission open, 0 active / 0 queued.
- Live program `~/models/Inkling-attnv2-pool64/program/llm.loom` sha256
  `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (= arm A base) —
  re-read from the box this date.
- Live storage `~/models/Inkling-attnv2-pool64/program/storage.loom` sha256
  `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` (stock fp8kv) —
  byte-identical to the committed copy `work/box/storage.loom`.
- Live deck `~/loom-decks/inkling-apu-pool64-d3-rebased.json` sha256
  `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` (rows 4,
  context 196608, prefill 4096, max_tokens 16384, draft_depth 3, prefix_cache 16) —
  byte-identical to the committed copy `work/box/deck-d3.json`.
- `ExecMainStartTimestamp=Fri 2026-12-11 18:04:25 EST`. Idle baseline at that moment
  (`/v1/status`): retained limit 68,719,476,736 (64 GiB), retained committed
  21,511,946,240 (20.034 GiB), retained cached 26,488,832, storage committed
  412,647,424. **The G3 comparison uses the arm-A baseline measured at dispatch time
  (same soak conditions), not this snapshot.**
- APU route family (`c2-route-20261210/work/defs_census.json`): `g_ink_moe_topk`
  144 sites, `g_ink_moe_topk_lv` 96, `g_moe_bucket_split128i` 96; 14 dead-MoE defs
  with zero launch sites each (the census justifies deleting them).
- Merged kernel: `c2-route-20261210/work/g_moe_route_bucket_split128i.loom`
  (sha256 `8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2`),
  L1 **5/5 PASS** both targets, SDK 0.3.0
  (`c2-route-20261210/records/route-l1-record.json`); 40 SGPR / 16 VGPR / 787 instr
  at 1151, occ 100 %.

## Arm construction (committed; built on the repo host 2026-12-11)

1. **Arm A** = the live production APU program `c8ab834b…` (sha pinned above), served
   under the live production deck, 64 GiB pool, untouched.
2. **Arm B** = the APU program `c8ab834b…` with:
   (a) the **96 live gemm-branch pair sites** (48 in `@llm_advance`: topk_lv then
       bucket_split128i; 48 in `@llm_verify`: topk then bucket_split128i) replaced by
       one `g_moe_route_bucket_split128i` launch each (grid = `%t`, the tokens launch
       argument; 17 launch args; per-site bias/dn_scale SSA names preserved, blocks
       44-47 aliasing included). **Correction to the original pre-registration:**
       its "three site families (topk 144 + topk_lv 96 + bucket 96)" phrasing was
       over-broad. The measured structure is: 96 of the 144 topk sites and 48 of the
       96 topk_lv sites are the live pairs (merged here); the other 96 topk sites are
       the non-gemm-branch solo route (no bucket partner — the merged kernel needs
       `%max_tiles`/`%tile_info` which that branch does not allocate, and merging
       them would add allocations, violating pool neutrality); the remaining 48
       topk_lv sites are statically dead (inside the `else` of a `%gemm` guard whose
       enclosing branch is already the `%gemm` else). The binding gate G4 is
       satisfied exactly as worded: the 14 dead defs are gone and the live pair sites
       no longer launch.
   (b) removal of **exactly** the 14 dead-MoE defs named in
       `c2-route-20261210/work/defs_census.json` (consequence noted: `g_moe_bucket_
       split128i`'s def also drops to zero launch sites as a result of (a); it was
       not named in the census, so per the spec it stays as dead code).
   (c) the merged kernel def added verbatim (byte-identical to the L1-verified file).
   (d) **`cnt_done` initialization — correction to the original pre-registration.**
       The original said `cnt_done` is "one i32 inside the existing persistent
       workspace — no new buffers." Measured structure: there is no such workspace in
       scope; the program does contain a pre-existing, allocated-but-never-used
       `%cnt256` command-scratch allocation (`buffer.alloca<global> align(256)` of
       `%count_size` = 256 B) in both `@llm_advance` and `@llm_verify` — verified
       dead: its SSA value is passed to zero `kernel.launch` sites (grep: only the
       two alloca lines; the other two `%cnt256` occurrences in the base are a
       kernel parameter of the removed dead def `g_moe_bucket_split256`). Arm B
       re-purposes exactly these two allocations, converting each from plain
       `buffer.alloca` to `buffer.alloca.init<global>` with a 256-byte zero payload:
       same SSA id, same size (256 B), same alignment (256), no new buffer. SDK 0.3.0
       semantics ("other spaces initialize independently per invocation") give a
       guaranteed-zero `cnt_done` at the first dispatch of every command execution;
       the kernel also self-resets `cnt_done` to 0 at the end of every run, so the
       invariant holds under either buffer-lifetime interpretation. The op itself is
       proven parseable and codegen-able on the production SDK by
       `work/armB/test_alloca_init.loom`.
   - **Arm-B program sha256: `b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36`**
     (`work/armB/llm.armB.loom`, 107,461 lines; build script `work/armB/build_armb.py`
     is deterministic and re-running it reproduces this sha). Recorded here at build
     time, before the first serve, per the original pre-registration's rule.
   - Static verification (all on the repo host, SDK 0.3.0 wheel, no box involvement):
     36/36 post-build content checks; full-module compile
     `loom-compile --target=amdgpu:gfx1151 --root=@g_moe_route_bucket_split128i`
     RC=0 with zero diagnostics (base control RC=0); **negative control:** one
     merged-launch annotation deliberately broken → `error [TYPE/001]` at the launch
     line, proving the kernel-root compile type-checks the commands (the clean RC=0
     is a real full-module type check, not parse-only). Details:
     `records/armB-build.json`.
3. **Allocation / pool neutrality (G3 precondition, proven statically):**
   per-execution command-scratch allocation sets identical in count, sizes and
   alignments for all six commands, the sole delta being the plain→init conversion of
   the two pre-existing dead `%cnt256` allocations; per-launch workgroup scratch of
   the merged kernel (5,120 B, align 16) identical to the bucket kernel it replaces
   and less than the pair's; `storage.loom` byte-identical; the 4,194,304
   assume-range lines byte-identical between base and arm-B (13/13). Conclusion:
   the materializer computes the same pool arg for arm-B (production cell p8-64
   proven 3,355,440 at 64gib by the partA TARGET/059 probe,
   `tools/c2/apu-bench-20261210/records/partA-divisor.json`). Details:
   `records/allocation-check.json`, `records/pool-arithmetic.json`.
4. **Window scripts** (spanwin / handoff / gate, the c1 pattern:
   `tools/c2/c1-relbias-20261210/work/window/{plan.json,spanwin_c1.py,handoff.sh,gate_c1.py}`
   + gate `--selftest` run before the first request) materialize at dispatch, and the
   preflight must verify live `/v1/status` model id == arm A
   (`inkling-apu-pool64-d3-rebased`) and the live program sha == the pin above before
   any measurement.

## Gates (pre-registered by `c2-route-20261210`; carried over unchanged — no post-hoc adjustment)

- **G1 (content)**: two consecutive production-shape rounds (4 × 192K, max_tokens
  256, temperature 1.0, the pool64 prompt set per the c1 measurement block) after the
  arm-B measurement run, 4/4 served in both, cached content identical, the `391`
  probe present. Any content divergence → close, restore, report.
- **G2 (speed, the falsifier)**: paired decode window at the production shape (16
  valid adjacent rounds per arm, back-to-back with the 10 s round gap, c1 validity
  rules), ≥ 16 paired ratios arm B vs arm A, **median ratio ≤ 1.0**. Median ratio >
  1.0 → the separation exists for a measured reason → **close the lever on the
  APU**; the card window's question stays open with the APU measured cost on record.
- **G3 (pool)**: pool committed GiB at `/v1/status` during the soak identical
  (±0.05) to the arm-A baseline; the merge must be pool-neutral.
- **G4 (P67 bar)**: the 14 dead defs named by `c2-route-20261210/work/defs_census.json`
  must be **gone from arm B's program**, and the live pair's sites must no longer
  launch (a merge that leaves both the pair and the merged kernel is the failure
  class).
- Verdict vocabulary: PASS / FAIL (measured slower than the bar) / INSUFFICIENT
  (n < 16) / DEPLOY-FAILED (arm B never produced a valid round) — same as the c1 window.

## Execution constraints (unchanged from the original)

- Paired measurement form only: stop `loom-serve-apu`, serve the arm-B scratch
  package (one program file swapped in the copied package — `work/armB/llm.armB.loom`,
  sha pinned above — production deck `6db07d0a…`, 64 GiB pool), measure, restore the
  production program + deck, and verify the live sha is back to `c8ab834b…` before
  reporting (the c1 lane's `serve_deck.sh` restart pattern).
- **Boundary: strix-play only.** No casper, no card, no other host.
- No builds/containers on the box; no compiles of any kind on the box (the arm-B
  program was compiled/checked on the repo host with the hrx-loom 0.3.0 wheel — the
  production APU SDK per `tools/c2/apu-bench-20261210/records/partA-divisor.json` —
  so the registration-time compile on the box uses the same SDK).
- No writes outside `$HOME` on strix-play; `loom-pool-guard-apu` is left alone.
- A **deployment** (not just a measurement) additionally requires all four conditions
  (lean-kernel:AGENTS.md §1): SHIP verdict from this pre-registered window; the
  arm-B bundle passes `docs/23` L1 and L2; the current program backed up with sha256
  recorded; deploy script restores the backup automatically on any verification
  failure.
- Rollback = the sha256'd backup file + program/deck restore +
  `systemctl restart loom-serve-apu`; both stated in the window report.

## Dispatch rule

- This window is dispatched by a lane with an **APU-only** boundary (strix-play
  only / no casper); it needs no card access.
- `CARD-WINDOW-PREREG.md` stays dispatched **only** by a lane with card access
  (casper), and only once this window's verdict (G1 + G2 live answer) exists.
- A window is never dispatched to a lane whose boundary forbids a machine its
  pre-registration names.

## Stop rule

Stop before APU time (done — this file is the stop). No APU card time is spent until
a dispatch names this window and the preflight pins above verify live.
