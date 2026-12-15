# W8-B equivalence statement

Lane W8-B, 2026-12-15. Patched artifact: `casper-deployed.w8b-det.loom` sha256
`dd99b0b55ebb10d4a4c3c63e935871a3c8c5cb182318e0b6acc2541eab936d14` (83,643 lines).

## What is proved here (and what is not)

**Proved: neither L1 nor L2.** No runtime execution was performed this lane (no card, no service —
task scope). What is proved:

1. **Compile-level (tested, gfx1201):** the whole patched file parses, typechecks and lowers —
   10/10 root compiles exit 0 (5 changed kernels on the patched file, the same 5 on pristine,
   canary untouched kernel `g_token_info` on the patched file). BUILD.md.
2. **Construction-level (proved_symbolic, by the generator's count-asserts + census):** the set of
   computations performed by the attention fallback path is preserved; only their representation
   (list layout) and scheduling (grid dimension, workgroup permutation) change. Argument per
   kernel below.

**Not proved:** that the output bits are in fact equal at runtime (needs the A/B below), and the
(b)-side predicate P of SOUNDNESS.md (host-side record protocol).

## Fix (c) — value-preserving in every regime (construction argument)

Old scheme: list[slot] = token via relaxed-atomic slot stealing; grid = count[0] (buffer-derived);
each workgroup s computed list[s]'s token. New scheme: dense list[t] = t+1 or 0; grid = tokens;
each workgroup t computes token t iff list[t] != 0.

- **Same computation set.** The membership predicate is identical (`g_run_qualifies` /
  `g_block_starts` / `g_tile_starts`, unchanged calls); the old list held exactly the tokens for
  which the new list holds a nonzero entry. Each surviving workgroup runs the unchanged body on
  the same token, with the same inputs (q/r/info/pool/partial buffers) and the same output
  locations (part_acc/part_ml[tokens] indexed by token, att[token] indexed by token).
- **Per-entry independence.** split_listed: each (token, kh, sp) partial is computed and written
  independently; combine_listed: each token's softmax merge reads only that token's partials;
  flash2_partial: grid is token-derived (unchanged), each listed workgroup computes one entry's
  tile independently. Permuting the list (atomic order -> token order) permutes which workgroup
  computes which entry — the set of (inputs -> output location) pairs is unchanged, so every
  output bit is unchanged. (Verified in source: flash2_partial :27166 ff. reads tiles[half] for
  the count and tiles[half+1+(tile % listed_count)] per workgroup, `scf.if %listed` guards.)
- **Sentinel semantics.** Old: non-listed tokens were never launched; their att[] entries were
  written by flash2 (long runs) or left dead (combine's else wrote zero only for listed dead
  tokens). New: sentinel workgroups (listed = 0) take `live = 0` in the split kernels (no writes,
  same as an unlaunched workgroup) and in combine the zeroing else-branch is gated on
  `listed & !live` — a sentinel writes nothing, exactly like an unlaunched old workgroup. A listed
  dead token (info[token,2] == 0) still writes zero in combine, as before.
- **count[0] / tiles[tokens/2].** Same values: the short/partial counts are the same predicates,
  now summed by prefix-sum instead of atomic accumulation (the final atomic count was already
  deterministic in value; the new sum is too). The builder's two counts are written by lane 0
  after a barrier, from scratch slots no other lane touches after the barrier.

**Consequence:** for any input, the patched program computes the same attention fallback outputs
as the pristine program, bit for bit, in every regime — with one exception, the (b) interaction
below (the fork transfer changes ring *contents* that the fallback kernels then read; that is a
(b) effect, not a (c) effect).

## Fix (b) — what changes, by regime

- **<= 1 epoch, decode/verify spans (length < 1024):** the old and new gates fire on the same
  spans *provided* read == write never occurs at a non-fork step within the epoch. If the host
  performs no slot rotation within an epoch (H-A's characterisation of the deterministic regime),
  the transfer set is unchanged and the outputs are bit-identical to pristine.
- **<= 1 epoch, spans with start != 0, read != write, length >= 1024** (mid-sequence long forks,
  e.g. chunked-prefill continuations): old gate skipped (short_span), new gate transfers. Output
  may change; whether it changes for the better is predicate P (SOUNDNESS.md §3). **This is the
  one case to watch in the A/B even inside the deterministic regime.**
- **> 1 epoch:** the transfer now fires at the rotation steps H-A identified. Outputs are expected
  to change *relative to pristine* — pristine's outputs at those steps are the stale-read outputs
  (nondeterministic across runs under H-A). The fix's claim is not "same as pristine" here; it is
  "seeded from the authoritative slot, and deterministic". Whether the seeded slot is the
  authoritative one is exactly what (a) must pin down.

## The A/B that would close it (not_attempted this lane — needs a card window)

1. Pristine vs patched, same weights, >1-epoch deep-context prompts (>= 2 x 4096 tokens), fixed
   seed/greedy: compare token sequences and logits at the first divergence. Expect: identical
   within <= 1 epoch (the case above), divergence after (the H-A steps), and patched-run-to-run
   bit-identical across repeats (the determinism claim; w6b-determinism harness).
2. The long-fork case (start != 0, length >= 1024) constructed deliberately, if the service
   admits chunked prefill — the only <= 1-epoch case where (b) can move bits.
3. L2 content-level check stays depth-capped: reasoning text is not reproducible at >= 8k context
   on this service by measurement (W6-B/W7 lane finding), so L2 applies to content structure, not
   verbatim text, beyond that depth.

## Untouched, by construction

Tile list construction (already prefix-sum), tile zero-fill, all flash2 kernels, g_gdn_slots and
every other kernel body; @llm_advance/@llm_verify launch structure (no launch added or removed;
192 annotations edited; kernel.def/kernel.launch counts asserted unchanged). The two workgroup-
local atomics at pristine :42849/:42912 (scatter/compaction kernel) are out of scope and remain.