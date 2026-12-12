# C2 re-dispatch handoff — arm-B v2 (probe-only rehearsal, then the window)

For: the bench lane with APU card time (the c2-window dispatching pattern).
From: `c2-counter-20261212` (no card spent; all verification static + read-only box readback).
Pre-registration: `tools/c2/c2-register-20261211/APU-WINDOW-PREREG-v2.md` (committed, e8cd317) —
it supersedes the arm-B pin of `APU-WINDOW-PREREG.md`; everything else (G1–G4, 16 paired rounds,
median ratio ≤ 1.0, suspect exclusion, DEPLOY-FAILED semantics, restore protocol) is unchanged.

## The pin (recorded in the pre-registration)

- **arm-B program sha256: `3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc`**
  (`tools/c2/c2-register-20261211/work/armB/llm.armB.v2.loom`, 107,477 lines; deterministic build
  `build_armb_v2.py` — re-run reproduced this sha byte-for-byte in this lane)
- v1 `b3690433` is SUPERSEDED; on the box it is backed up in place as
  `$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom.pre-v2.20261212T025448Z` (verified
  sha b3690433 by readback).
- G4 census for `plan.json` arms.B (updated, per the pre-registration):
  program `3e9165f7…`, 107,477 lines; launch counts `g_moe_route_bucket_split128i` 96,
  `g_moe_bucket_split128i` 0, `g_ink_moe_topk_lv` 48, `g_ink_moe_topk` 96, **`g_cnt256_zero` 2**;
  def counts: merged 1, bucket 1, **`g_cnt256_zero` 1**; dead defs: the same 14 census names;
  merged kernel `g_moe_route_bucket_split128i.loom` sha `8b9a7cba…` embedded verbatim.

## Step 0 — probe-only rehearsal (the load proof; ~5 min, do it BEFORE any measurement round)

The rehearsal protocol is the window's own serve/restore protocol. It was already run once on
2026-12-12 (registration ready in 12 s, 0 compile errors, completion probe 391, one 192k+64
burst round, restore verified — receipts in `records/box-rehearsal-readback-20261212.txt`), so this
step is a re-confirmation, not a first exposure:

1. Read-only pre-checks: `systemctl is-active loom-serve-apu loom-pool-guard-apu` (active/active);
   `$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom` sha == `3e9165f7…` (it should
   already be in place — re-verify, do not re-copy blindly); production model
   `inkling-apu-pool64-d3-rebased` registration ready.
2. `systemctl stop loom-pool-guard-apu`;
   `serve_deck.sh $HOME/loom-decks/inkling-apu-pool64-c2route.json inkling-apu-pool64-c2route 64gib c2v2-probe`
   (the same script the window used; units auto-backed up, auto-restore on any failure).
3. Read `/v1/status`: expect `registration == "ready"` and `compilation.errors == 0`
   (v1 failed here in ~4.6 s with code 12; v2 registered in 12 s). **If `registration ==
   "failed"`, stop — restore, record the status object verbatim, and do not run the window.**
   (Driver note: the current 900 s poll treats "failed" as "not yet ready"; watch the status
   yourself at ~15 s and kill the poll early on `failed`.)
4. Completion probe `17 x 23` → expect `391` (the rehearsal's probe; it exercises the merged
   kernel with the zero-init launch on the `@llm_verify` path).
5. Restore: `serve_deck.sh` with the production deck (`inkling-apu-pool64-d3-rebased.json`, 64gib);
   restore-check: production program sha back to `c8ab834b…`, model ready, both units active,
   probe `391` again.
6. Record the rehearsal (status object, probe, shas) as a round-0 artifact of the window.

## Step 1 — the window (only if Step 0 passes)

Materialize the window exactly as the c2-window lane did (scripts in
`tools/c2/apu-c2-20261211/work/window/`), with `plan.json` arms.B updated per the census above.
Arm A is unchanged (c1 program `c8ab834b…`, deck `6db07d0a…`). 16 paired rounds, G1 content →
G3 pool → G2 speed (median ratio ≤ 1.0) → G4 audit, restore + verify on every exit path.

## Why v2 is the right program (one paragraph)

The counter the merged kernel needs (`cnt_done`, in the pre-existing dead `%cnt256` 256-byte
command scratch) must read 0 at the first merged dispatch of every command execution or the
aggregator spins forever. v1 expressed that as `buffer.alloca.init<global>` — not representable in
the portable command schedule (no op-table case; the cmd pipeline never materializes it). v2 keeps
the allocation plain (byte-identical to base — the G3 allocation set is unchanged, not just
unchanged in size) and inserts one `kernel.launch @g_cnt256_zero` (1 WG × 64 threads, 256 B of
zeros, no workgroup scratch) immediately after each `%cnt256` allocation in `@llm_advance` and
`@llm_verify`: a representable op, program-ordered before the first merged launch, made visible
by the same dispatch boundary the merged kernel's own end-of-run self-reset relies on. It runs
unconditionally on every execution, so it also covers the first execution after registration
(where the self-reset has had no prior run to lean on). No kernel semantics changed — the merged
kernel is byte-identical (8b9a7cba), and the zero kernel writes only the counter buffer.
