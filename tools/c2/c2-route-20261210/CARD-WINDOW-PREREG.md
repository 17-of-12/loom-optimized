# Card window pre-registration — merged route kernel (C2)

Date: 2026-12-10. Lane: `c2-route-20261210`. Status: **pre-registered, NOT executed — this
lane stopped before the card (task boundary: no card, no service, no deploy).**

## What this window would measure

Whether replacing the APU program's live route pair
(`g_ink_moe_topk`/`g_ink_moe_topk_lv` + `g_moe_bucket_split128i`) with the merged
`g_moe_route_bucket_split128i` (grid = tokens+1, a launch argument) is faster than the
pair on the card, at decode shapes, with the 14 dead MoE defs actually removed (the
audit's P67 bar: a merge that leaves both is not a win).

## Scope fact that bounds the window (measured 2026-12-10, read-only)

The card program is **not** the APU program. Card `llm.loom`
(`113c95b7adade76d…`, 5,849,037 B, 83,582 lines, sha per `lean-kernel:docs/34` row 17
and `docs/20`):

- route family live on the card (`docs/20-DEPLOYED-KERNEL-INDEX.md`): `g_ink_moe_topk`
  (96), `g_moe_route_tr_live` (96), `g_moe_wscale` (44), `g_moe_wscale_lv` (44),
  `g_moe_bucket` (96).
- **absent from the card index**: `g_ink_moe_topk_lv`, `g_moe_bucket_split128i` — the
  exact pair this lane merged is the APU program's pair, not the card's.
- Therefore the APU census (248 defs / 49 dead / 14 dead-MoE, `work/defs_census.json`)
  does not transfer to the card, and the merged kernel as built cannot be a drop-in for
  the card's route path.

## Arm construction (committed before any card time)

1. **Census on the card program first** (read-only fetch + `loom-kernel-diff.py` +
   `kernel.launch` census, the same two-tool method as `work/defs_census.json`):
   confirm the card's live route pair, its dead MoE defs, and which dead defs (if any)
   of the APU's 14 are also defined+dead on the card.
2. **Arm A** = the deployed card program `113c95b7…`, sha-verified from the card,
   untouched (the `docs/34` baseline).
3. **Arm B** = card program with its *own* live route pair replaced by a merged kernel
   built for the card's bucket family (`g_moe_bucket`, not `split128i`), grid =
   tokens+1, plus removal of exactly the dead defs the card census names. If the card
   census shows the pair is structurally different (e.g. `route_tr_live` already fuses
   router+topk), the merged-kernel design is re-derived for that pair and re-L1'd;
   the APU kernel is not ported blind.
4. **L1 before the card** (emulator, `gfx1201_r9700` preset): byte-identity of
   ids/wts and the split metadata at t = 1, 4, 16, 64, 130 against the staged chain,
   same gate as `records/route-l1-record.json` (all fields byte-exact; cnt_done reset
   to 0; rerun determinism).

## Gates (pre-registered; no post-hoc adjustment)

- **G1 (content)**: two consecutive production-shape rounds (4 × 192K, temp 0) after
  the arm-B measurement run, 4/4 served in both, cached content identical, the `391`
  probe present. Any content divergence → close, restore, report.
- **G2 (speed, the falsifier)**: paired decode window at the production shape,
  ≥ 16 paired ratios arm B vs arm A, **median ratio ≤ 1.0** (merged must not be
  slower than the pair; "neutral" is only reportable if it is not slower).
  Median ratio > 1.0 → **close the lever on the card**; the APU evidence stands alone.
- **G3 (pool)**: pool committed GiB at `/v1/status` during the soak identical (±0.05)
  to the arm-A baseline; the merge must be pool-neutral (no new persistent buffers —
  `cnt_done` is one i32 inside the existing workspace).
- **G4 (P67 bar)**: the dead variants named by the card census must be **gone from
  arm B's program**. A merge that leaves them is not a SHIP.

## Execution constraints (from `lean-kernel:AGENTS.md` §1)

- Paired measurement form only for this window: stop `loom-serve-gfx12`, serve the
  scratch copy with the program under test, measure, restore, verify the hash is back.
  GPU 0, `loom-serve-qwen35`, `casper-gpu-api` untouched. No builds/containers on the
  host; compile on venus with SDK 0.3.0 (the production SDK).
- A **deployment** (not just a measurement) additionally requires all four conditions:
  SHIP verdict from this pre-registered window; the arm-B bundle passes `docs/23` L1
  and L2; the current program backed up with sha256 recorded; deploy script restores
  the backup automatically on any verification failure.
- Rollback = the sha256'd backup file + `systemctl restart loom-serve-gfx12`; both
  stated in the window report.

## Stop rule

Stop before the card (done — this file is the stop). The card window is dispatched
only by a lane with card access, and only if the APU-side question ("does the pair's
separation exist for a measured reason?") has a live answer — see the lane REPORT:
the separation is a visibility dependency that the merged kernel removes, so the
question is open. The live answer is the verdict of the APU window
(`APU-WINDOW-PREREG.md`, pre-registered 2026-12-11, strix-play-only boundary): this
card window may be dispatched only once that verdict exists, and a card window is
never dispatched to a lane whose boundary forbids the machines this file names.
