# W8-B REPORT — determinism fix (b)+(c) on a monolith copy

Lane W8-B (implement-qwen4), 2026-12-15, host venus. No card, no service, no casper writes, no
commit (task scope). Work dir `tools/c2/refbase-20261215/w8b-det-fix-impl/`.

## What I was asked

1. Soundness note: are (b)+(c) alone sufficient to remove the H-A variability, or does the
   stale-read require (a)? Check the gate/fork logic source myself, cite lines, before building.
2. Implement (b)+(c) as a count-asserted deterministic patch on a monolith copy (generator
   script); compile the whole file for gfx1201; report VGPR/SGPR/occ/LDS/spills for changed kernels.
3. Equivalence: what is bit-identical in the deterministic regime (<=1 epoch), what changes
   for >1 epoch, what equivalence is proved and what remains unproven.

## What I did

- Read W7-D REPORT.md + evidence/sites.txt fully; re-verified every site in the pristine monolith
  (sha256 `113c95b7...`, 83,582 lines) myself before building: `@g_gdn_slots` :18016-18035,
  fork gate :21106-21112, builder :17876-18011, the three consumer kernels and their 192 launch
  sites (16+80+96), flash2_partial's list consumption :27166 ff.
- Wrote `mkw8b.py` (sha `c801ebbc...`): pin sha256+md5, every anchor exact-once inside its
  brace-matched kernel range, substitutions count-asserted, new SSA names asserted unused,
  post-rewrite census asserted. It failed closed twice (see BUILD.md §"What did not work") before
  producing `casper-deployed.w8b-det.loom` (sha `dd99b0b5...`, 83,643 lines) and the 1,404-line /
  110-hunk `w8b-det.patch`.
- Compiled 11 roots for gfx1201 with loom-compile 0.3.0 (5 changed kernels on patched + same 5 on
  pristine + canary untouched `g_token_info`): **all exit 0, 0 errors**. Whole-file parse+typecheck
  is implied by each root compile.
- Wrote records-w8b-det.json, SOUNDNESS.md, EQUIV.md, BUILD.md, metrics_out.txt; all hashed in
  artifacts.sha256.

## What I measured

Metrics (BUILD.md table; base = pristine root, w8b = patched root; gfx1201, occ/limit/spill from
target_resources, counts from static_instruction_mix):

| kernel | VGPR | SGPR | occ | LDS | spill | icount base->w8b |
|---|---|---|---|---|---|---|
| g_attention_fallback_list | 13->16 | 32->34 | 100->100 | 1040->2080 B | 0->0 | 526->803 |
| g_ink_swa_fork_copy_all | 4->4 | 20->20 | 100->100 | 0->0 | 0->0 | 109->89 |
| g16_ink_attn_split_listed | 56->56 | 34->34 | 100->100 | 0->0 | 0->0 | 324->338 |
| g16_ink_attn_split_listed_swa | 56->56 | 44->44 | 100->100 | 0->0 | 0->0 | 305->317 |
| g16_ink_attn_combine_listed | 16->16 | 20->24 | 100->100 | 0->0 | 0->0 | 203->223 |

No spills, occupancy 100% everywhere, before and after. Builder grows as designed (two extra
256-lane prefix loops + dense writes replace the atomic loop; LDS = doubled scratch). fork_copy
shrinks 18% (gate lost three predicates). Consumers +4..10% icount.

Census (verified by re-read, not only by the generator's asserts): `[%fallback_count]` 192->0,
` : [buffer](` 192->0, `workgroups(%count,` 3->0, `view.atomic.rmw` 4->2 (remaining two are
pristine :42849/:42912, a workgroup-local scatter kernel outside this lane), `view<260xi32>`
13->0, `view<520xi32>` 0->20, kernel.def export 134->134, kernel.launch 8239->8239.

## What I conclude

**(1) Soundness — pushback on the premise that (b)+(c) alone suffices for H-A.**
(c) removes H-B unconditionally and IR-provably: both relaxed atomics gone, the list is a pure
function of the info packet (dense, token order), the launch dimension is an index expression.
(b) removes the gate-skip mechanism — the transfer now fires on every active span with
start != 0 & read != write (monotone superset of the old gate). But its *sufficiency* reduces to
one host-side predicate P: "at transfer time the read slot holds the row's authoritative state".
P is not observable in this tree: no kernel stores into the origins records (all five view sites
are loads; records[2] read by nobody — confirmed by census), `@g_gdn_publish` :18039 has zero
callers, and the hrx_loom 0.3.0 tree contains no record writer. Under a rotating host model
(read := old write at epoch boundaries) P holds and (b)+(c) suffices — and H-A's own stale-read
observation is consistent only with that model. Under a fixed-slot host model the old gate was
correct and **(b) is a regression**: fork_copy (:51048) runs before the row's ring writes each
step, so re-transferring every step overwrites the row's intermediate positions with the
parent's fork-time ring (EQUIV/SOUNDNESS §3 traces it). Therefore: **(b)+(c) cannot be certified
sufficient for H-A from kernel source; (a) — the records[2] contract — is required to close the
proof.** The patched file is a determinism *candidate* gated on (a) + a >1-epoch A/B.

**(2) Equivalence (EQUIV.md).** Proved: neither L1 nor L2 — no runtime ran this lane. Proved:
compile-level (11/11 exit 0) and construction-level (same computation set, same output locations,
per-entry independence verified in flash2_partial/split/combine source; sentinel workgroups write
nothing, matching unlaunched old workgroups; combine's dead-listed-token zeroing preserved via
`listed & !live`). Bit-identical expected: all regimes for (c); for (b), <=1 epoch *provided* no
rotation step and no long-fork span (start != 0, length >= 1024) occurs — the latter is the one
<=1-epoch case where (b) can move bits. >1 epoch: outputs are expected to differ from pristine
(pristine's are the stale-read outputs); the claim there is determinism + correct seeding, not
sameness. Claim vocabulary: (c) value-preservation = proved_symbolic (construction argument,
compile-tested); (b) sufficiency = unsupported pending (a); runtime determinism = not_attempted.

**(3) The patch itself.** 110 hunks, all inside the declared edit regions (builder 17890-18011,
fork gate 21104-21112, three consumers 31569-31800 / 40036-40095, launch band 51209-81461).
Tile list, zero-fill, flash2, g_gdn_slots and all other kernels untouched; @llm_advance/@llm_verify
structure unchanged (no launch added/removed).

## What I could not determine

- The host-side record protocol (who writes/rotates read/write/fork, and when) — the runtime is
  compiled and absent from this tree; this is exactly predicate P / fix (a). **not_attempted**.
- Runtime bit-equality and run-to-run determinism — needs a card window (A/B recipe in EQUIV.md;
  w6b determinism harness). **not_attempted** (no card/service this lane).
- Whether a long-fork span (start != 0, length >= 1024) occurs in the <=1-epoch test workload —
  determines whether (b) can move bits inside the deterministic regime. **not_attempted**.
- The two remaining workgroup-local atomics (:42849/:42912) were not analyzed for determinism —
  out of W8-B scope, noted for a later lane.

## Friction

- Unclear directions: none — the task was precise. The one place the task's framing needed
  pushback is the (b)+(c)-sufficiency premise, addressed above with the fixed-model regression
  scenario.
- Surprising defaults: (1) a value-producing `scf.for` whose result is not captured fails to parse
  ("expects 1 results, got 0") — no in-file precedent for the shape, so idiom-matching could not
  catch it; isolated repro in BUILD.md. (2) `scalar.cmpi` annotates the operand type, not the
  result type. (3) The monolith carries 4 relaxed atomics, not 2 — two belong to an out-of-scope
  kernel; the first generator run died on exactly this wrong assumption (fail-closed as designed).
- Missing tooling: no machine-readable statement of the origins-record contract anywhere in the
  trees (kernel IR, SDK python, library) — fix (a) has nothing to attach to until the host-side
  protocol is written down; suggested home: a contract doc next to the W7-D record + a records[2]
  reader in @g_gdn_slots once defined.