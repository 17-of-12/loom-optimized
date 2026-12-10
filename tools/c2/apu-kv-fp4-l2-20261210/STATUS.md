# apu-kv-fp4-l2-20261210 — fp4 KV served package + KL capture arms — STATUS (stopped at SMOKE)

**2026-12-10.** Dispatched to build a SERVED fp4 KV package and both KL capture arms and prove
them with a reduced-shape card smoke (with the 184k arm explicitly out of scope). The lane
stopped at step 1 on the pre-registered stop condition.

## Result: named refusal at SMOKE — the lane's completed result

`inkling/bin/kl-patch-seq.py` (sha `0057f48b`, last touched 2026-11-25) **refuses the APU bench
package**:

```
patching programs
  patched .../arm-fp8/program/llm.loom (3 hunks)
  patched .../arm-fp8/program/storage.loom (2 hunks)
  patched .../arm-fp8/program/prepare.loom (5 hunks)
.../arm-fp8/program/control.loom: hunk 3 anchor occurs 0x (want 1)
```

Task step 1: *"If the patcher refuses on this package, STOP and paste the refusal -- that is the
result."* Stopped. Full evidence and characterization in `records/smoke-refusal.json`.

## The refusal, in one line

The patcher's `@prepare_request` insertion anchor expects the comment
`// Sampling records follow the 640-byte control header, one per resident row.` before
`@bind_request`; the APU package (draft-capable Inkling-attnv2 set, deck runs draft_depth 3) has
`// Sampling + draft_depth records follow ...` instead. One comment line of drift between a
2026-11-25 tool and a December draft-3 program. Everything else is green:

| file | anchors | |
|---|---|---|
| program/llm.loom | 3/3 | OK |
| program/storage.loom | 2/2 | OK |
| program/prepare.loom | 5/5 | OK |
| program/control.loom | 4/5 | hunk 3 (0-based) fails |
| program/service.loom | 1/1 | OK |

The copy is not the cause (control.loom sha `ce213311...` local == remote readback). The fix
path is a one-line anchor adaptation; its prerequisites were verified (all 10 other anchors
unique; the inserted function's call target `@request_options` exists at control.loom:298; the
service.loom anchor exists). It was **not applied**: the patch text is the object of the
instrument-identity pre-registration (kl_build.sh verifies "identical patch text both arms"), and
the task pre-registers refusal as the completed outcome.

## State of the world at stop

- **Nothing was served, compiled, deployed, or staged.** No drop-in was created on strix-play
  (its `.d` dir is empty); the bench unit `loom-serve-apu` is `active` with program sha
  `c8ab834b...` re-read, `/v1/models` non-empty on :8402, :8405 not responding. The restore
  obligation is satisfied trivially: the host was read-only.
- No 184k corpus run (corpus not staged; local sha `030644e7...` verified against the pinned
  corpus). No deck change. No casper/R9700 involvement.
- Scratch: `work/pkg-fp8` (full package copy, 18 GB weights included), `work/arm-fp8` (half-
  patched artifact of the refused run — scratch only, rebuild attempts fail-closed on it).

## For the follow-up lane

1. Land the one-line patcher fix in inkling (anchor comment → `Sampling + draft_depth records`,
   kept in the replacement text) and re-pin it here with a sha.
2. Re-run this lane unchanged; every later step (pkg-fp4, preflight, arms, identity, compile,
   card smoke) was pre-validated for this package:
   - fp4 program+storage pair's static gate: `tools/c2/apu-kv-fp4-deck-20261209/records/gate-fp4v-own-vs-pair-storage.json`
     (program `54d9c836...`, storage `697d1256...`, deck rows 4 / 196,608 / pool 4,194,304 → **pass**).
   - fp4 arena arithmetic for the record: 1104 B/record = 528 B K half + 576 B V half; 8
     pair-records/position (one per layer) vs fp8's 16 planes × 1024 B = 16,384 B/position;
     the deck's 4 rows × 196,608 positions need 4 × 196,608 × 8,832 = 6,945,767,424 B
     (6.46875 GiB) in fp4 vs 4 × 196,608 × 16,384 = 12,884,901,888 B (exactly 12 GiB) in fp8;
     the pool arena at 64 GiB (pool = 68,719,476,736 / 16,384 = 4,194,304 positions, which is
     what fills the 64 GiB in fp8 — the "pool64" of the package name) is 4,194,304 × 8 × 1104 =
     37,044,092,928 B (exactly 34.5 GiB) in fp4, declared by `storage.f4e2m1-pair.loom`.
   - fp4 program compiled for gfx1151 under SDK 0.3.0: `tools/c2/apu-kv-fp4v-20261209/records/compile-fp4v.md`.
   - capture row size 800,256 B = 200,064 f32 logits (VOCAB 200,058 + 6 padding written -inf),
     from the patcher's own constants — the row the step-5 probe must return.

## Friction

- `kl-patch-seq.py`'s hunk indices in its refusal message are 0-based while the failure is in a
  hunk named `h4` in source — the first read-back of "hunk 3" pointed at the wrong anchor until
  the list order was checked. Refusal messages should name the hunk's role.
- The patcher crashes in `copy_package` (IsADirectoryError) on a `parameter` entry that is a
  directory-within-a-directory rather than refusing cleanly; a symlink-to-dir in the source
  package is unsupported by `copy_package` in either direction (dangling symlink →
  FileNotFoundError on `getsize`).
- The APU package's `parameter` symlink targets an 18 GB directory that model.json does not
  reference — copying the "package" faithfully means copying 36 GB for a 1 KB of card-relevant
  content.

## Pre-existing findings

- The 2026-11-25 capture patcher predates the December attnv2/d3 program line; any future
  capture lane on a draft-capable APU package hits the same one-line anchor refusal. The Qwen
  port (KL-CAPTURE-NOTES.md) has the same class of tooling drift risk on program renames.
- `work/arm-fp8` (half-patched) is left in scratch by the fail-closed refusal; the patcher gives
  no guidance that the dst of a refused build is to be removed before re-running (it will refuse
  on the existing dst).
