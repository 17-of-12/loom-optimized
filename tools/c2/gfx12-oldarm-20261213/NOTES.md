# The pre-patch program, measured: our patching is worth +24 %, the generation gap another 1.43x

2026-12-13, on casper's R9700. The control arm is the program our deployed build descends from —
`10d92c99`, the local RDNA4 retarget (`work/llm.new.loom`) of upstream `edab6e69` — served from
`/opt/loom/Inkling-2-Mini-gfx12`. Same prompts, same `workload.py`, same 4 x 33,390-token four-stream shape,
`draft_depth 0` on both sides, fresh restart before every round.

| arm | program | aggregate decode tok/s | vs base |
|---|---|---|---|
| **pre-patch** (this measurement) | `10d92c99` | **132.06 / 131.49 / 133.80** (median 132.06) | — |
| **deployed, undrafted** | `113c95b7` | 164.36 (median of 16 adjacent pairs) | **+24.4 %** |
| deployed, drafted d2 | `113c95b7` | 161.54 / 161.90 / 164.08 | +22.3 % |
| reference R9700, undrafted | `540ca170` | 235.1 | +78 % over base |

## What this settles

1. **Our patching is real and measurable: +24 %** (164.36 against 132.06) on the workload we care about. Two
   years of claim-free work now has a control arm.
2. **It is not the gap.** The reference is still 1.43x above our patched build and 1.78x above the base we
   inherited. Roughly: 24 % from our work, 43 % still in the generation gap, and the remaining variance in
   shape/context differences.
3. **The inherited base was slow.** Upstream's own report at the revision we forked said 84.6 tok/s four-stream
   on Strix Halo; their next build said 124.3 and their RDNA4 one 235.1. We started from the slow end and
   recovered a quarter of it ourselves.

## How the arm was made servable (three defects, all pre-existing)

The package would not register on the current SDK as found. Each failure was a real, nameable defect:

| failure | cause | fix applied to the scratch copy |
|---|---|---|
| `SYMBOL/014: '@publish_epoch' has 14 args, but the selected symbol has 13` | the package ships the **fixed** `service.loom` (`a390abcf`, ledger row 11) paired with the **old** `control.loom` (`7a1f2079`) — a half-applied publisher fix | copied the paired `control.loom` `ebe653e0` from the fp8kv package |
| `unable to open weights.loom` | scratch copy omitted the typed parameter descriptor | copied it |
| `unable to open tokenizer.json` | same | copied it |

Scratch package: `/home/austinsr/deploy/oldgfx12-scratch` (program files copied, `parameter/` symlinked to the
17 GB checkpoint — no weight duplication). Deck: `/home/austinsr/draft195/arm-docs/deploy-gfx12-old-d0.json`.

## Restore

Drop-in restored from `/home/austinsr/deploy/10-variant.conf.pre-oldarm.20261213T231157Z` (sha `7c5804bf…`),
unit restarted, ready in 15 s, model `inkling-4x192k-agent` serving, program `113c95b7`, probe `RESTORED` /
`stop`. Production is on the deployed program.
