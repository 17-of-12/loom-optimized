# APU window pre-registration — merged route kernel (C2), APU side only

Date: 2026-12-11. Lane: `c2-route-20261210`. Status: **pre-registered, NOT executed —
no APU card time spent. Scope: strix-play (192.168.6.143) only — no card, no casper, no
other host.** Written 2026-12-11 after the bench3/apu-windows-20261211 dispatch (boundary:
strix-play only / no casper) found the campaign's only pre-registration to be the card
window (`CARD-WINDOW-PREREG.md`) — whose stop rule names a machine the task forbids — and
stopped correctly. This file is the missing piece the dispatch reported: the campaign's
explicit APU-side pre-registration, executable under an APU-only boundary.

## What this window measures (the APU-side question)

On the APU program, does replacing the live route pair
(`g_ink_moe_topk`/`g_ink_moe_topk_lv` + `g_moe_bucket_split128i`) with the merged
`g_moe_route_bucket_split128i` (grid = tokens+1, a launch argument) plus removal of the
14 dead MoE defs change decode speed at the production shape? The lane REPORT §2 found the
separation is the program's only cross-WG visibility mechanism (zero device-scope atomics,
zero `scf.while`, zero acquire/release program-wide; the dead `g_moe_route` documents a
measured race), so the question "does the pair's separation exist for a measured reason?"
is open, and this window is the APU-side test of it. Its verdict is the live answer that
`CARD-WINDOW-PREREG.md`'s stop rule requires before the card window may be dispatched.

## Scope facts (read-only, re-verified 2026-12-11)

- Live APU production, re-verified this date from this host:
  `http://192.168.6.143:8402/v1/models` lists exactly one model,
  `inkling-apu-pool64-d3-rebased` (registration ready, context 196608);
  `systemctl is-active loom-serve-apu loom-pool-guard-apu` → active/active;
  live program `~/models/Inkling-attnv2-pool64/program/llm.loom` sha256
  `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (= arm A base).
- APU route family (`work/defs_census.json`): `g_ink_moe_topk` **144** sites,
  `g_ink_moe_topk_lv` **96**, `g_moe_bucket_split128i` **96**; 248 defs, 49 dead,
  14 dead-MoE: `g_ink_moe_gu_nvfp4_w1_k2304_r4`, `g_moe_bucket`, `g_moe_bucket_split`,
  `g_moe_bucket_split256`, `g_moe_bucket_split3`, `g_moe_combine`, `g_moe_combine_sorted`,
  `g_moe_combine_sorted_f16`, `g_moe_dn_nvfp4_q8_k1152_r2`,
  `g_moe_gu_nvfp4_fused_sc_q8_k2304_r2`, `g_moe_route`, `g_moe_route_tr`,
  `g_moe_route_tr_live`, `g_moe_wscale` (zero launch sites each — the census justifies
  deleting them from the APU program, REPORT §6).
- Merged kernel: `work/g_moe_route_bucket_split128i.loom`, both targets, SDK 0.3.0;
  L1 **5/5 PASS** (`records/route-l1-record.json`, bridge `PRESET=gfx1151`,
  t = 1, 4, 16, 64, 130: ids, wts, tile_info, tile_info64, split_meta, cnt128, cnt64,
  rowmap, pos byte-exact vs the staged pair; `cnt_done` reset verified 0/5; rerun
  determinism green). Kernel at 1151: 40 SGPR / 16 VGPR / 787 instr, occ 100 %.
- The APU kernel is **not** portable to the card: the card program (`113c95b7…`) has its
  own route family (`g_moe_route_tr_live`, `g_moe_wscale(_lv)`, `g_moe_bucket`) and is
  missing `topk_lv`/`split128i` entirely. The card window re-derives arm B from the
  card's bucket family and re-L1s on `gfx1201_r9700` — see `CARD-WINDOW-PREREG.md`.
  An APU verdict does not transfer to the card (different program, different family).

## Arm construction (committed before any APU time; built on the repo host)

1. **Arm A** = the live production APU program `c8ab834b…` (sha pinned above), served
   under the live production deck `$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json`,
   64 GiB pool, untouched.
2. **Arm B** = the APU program `c8ab834b…` with:
   (a) the three site families (topk 144 + topk_lv 96 + bucket_split128i 96) replaced by
   the merged `g_moe_route_bucket_split128i` launch (grid = tokens+1 launch arg;
   `cnt_done` is one i32 inside the existing persistent workspace — no new buffers);
   (b) removal of **exactly** the 14 dead-MoE defs named in `work/defs_census.json`.
   The arm-B program is assembled on the repo host (no builds on the box); its sha256 is
   recorded in this file at build time, **before the first serve** — no arm-B data exists
   at pre-registration.
3. **Window scripts** (spanwin / handoff / gate, the c1 pattern:
   `tools/c2/c1-relbias-20261210/work/window/{plan.json,spanwin_c1.py,handoff.sh,gate_c1.py}`
   + gate `--selftest` run before the first request) materialize at dispatch, and the
   preflight must verify live `/v1/status` model id == arm A (`inkling-apu-pool64-d3-rebased`)
   and the live program sha == the pin above before any measurement.

## Gates (pre-registered; no post-hoc adjustment)

- **G1 (content)**: two consecutive production-shape rounds (4 × 192K, max_tokens 256,
  temperature 1.0, the pool64 prompt set per the c1 measurement block) after the arm-B
  measurement run, 4/4 served in both, cached content identical, the `391` probe present.
  Any content divergence → close, restore, report. The content gate is the full-program
  test that the visibility dependency is safely removed — the emulator L1 was
  kernel-level only.
- **G2 (speed, the falsifier)**: paired decode window at the production shape (16 valid
  adjacent rounds per arm, back-to-back with the 10 s round gap, c1 validity rules),
  ≥ 16 paired ratios arm B vs arm A, **median ratio ≤ 1.0** (merged must not be slower
  than the pair; "neutral" is only reportable if it is not slower). Median ratio > 1.0 →
  the separation exists for a measured reason → **close the lever on the APU**; the card
  window's question stays open with the APU measured cost on record.
- **G3 (pool)**: pool committed GiB at `/v1/status` during the soak identical (±0.05) to
  the arm-A baseline; the merge must be pool-neutral (no new persistent buffers).
- **G4 (P67 bar)**: the 14 dead defs named by `work/defs_census.json` must be **gone from
  arm B's program**, and the live pair's sites must no longer launch (a merge that leaves
  both the pair and the merged kernel is the failure class).
- Verdict vocabulary: PASS / FAIL (measured slower than the bar) / INSUFFICIENT
  (n < 16) / DEPLOY-FAILED (arm B never produced a valid round) — same as the c1 window.

## Execution constraints (from `lean-kernel:AGENTS.md` §1 + APU campaign pattern)

- Paired measurement form only: stop `loom-serve-apu`, serve the arm-B scratch package
  (one program file swapped in the copied package, production deck, 64 GiB pool),
  measure, restore the production program + deck, and verify the live sha is back to
  `c8ab834b…` before reporting (the c1 lane's `serve_deck.sh` restart pattern, verified
  on the box 2026-12-11).
- **Boundary: strix-play only.** No casper, no card, no other host; nothing on any other
  machine is touched by this window by construction.
- No builds/containers on the box; compile on venus with SDK 0.3.0 (the production SDK).
- No writes outside `$HOME` on strix-play; `loom-pool-guard-apu` is left alone.
- A **deployment** (not just a measurement) additionally requires all four conditions:
  SHIP verdict from this pre-registered window; the arm-B bundle passes `docs/23` L1 and
  L2; the current program backed up with sha256 recorded; deploy script restores the
  backup automatically on any verification failure.
- Rollback = the sha256'd backup file + program/deck restore + `systemctl restart
  loom-serve-apu`; both stated in the window report.

## Dispatch rule (the gap this pre-registration closes)

- This window is dispatched by a lane with an **APU-only** boundary (strix-play only /
  no casper); it needs no card access.
- `CARD-WINDOW-PREREG.md` stays dispatched **only** by a lane with card access (casper),
  and only once this window's verdict (G1 + G2 live answer) exists.
- A window is never dispatched to a lane whose boundary forbids a machine its
  pre-registration names. If that mismatch occurs, the lane stops and files an
  investigation (as the bench3 lane did, 2026-12-11) — and with this file present, an
  APU-bound dispatch has an executable APU-side plan instead of a card-only one.

## Stop rule

Stop before APU time (done — this file is the stop). No APU card time is spent until a
dispatch names this window and the preflight pins above verify live.
