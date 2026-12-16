# PLAN — Lane W18-C: KL(fp8 || f16-twin) L2 record for the deployed monolith — PRE-REGISTERED

Pre-registered 2026-12-17 on venus. **Nothing here has been run on a card.** The venus-side
construction is DONE and receipted (records/w18c-inputs-20261217.json); this file freezes the
card window before it exists. Companion to (not a replacement for) W18-D's pre-registration,
which answers a different question (534f6e73 vs 113c95b7, expected KL 0).

## 1. Route chosen: built f16 twin (arm C), paired against the deployed fp8 program (arm B)

W17-D R1 said "f16-twin the 8 global reads of the running program". This lane proved the full
twin is constructible and compile-clean:

- revert dry run: the gen_fp8.py substitution class inverts exactly on all 12 fp8 defs of
  534f6e73; 10 of 12 reproduce their f16 ancestor (llm.spliced.loom) byte-identically or
  up to the C=64→256 span constants; 2 post-fork defs (sconvt_dyn, span_l1) revert by the same
  mechanical class with census-exact counts but have NO f16 oracle anywhere on disk.
- twin llm.loom `a9a9bd03…`; twin storage byte-equal to the f16 source `d1b75d64…`.
- capture package `build/pkg-kl-C` (twin + kl-patch): all 16 patcher anchors hit exactly once;
  support files match W18-D's identity pins; capture kernel hsaco identical to W18-D's arm B
  (`21fb8573…`) — the instrument is text-identical AND codegen-identical between the pair.
- intervention manifest: arm B vs arm C differ in exactly the 12 reverted defs + the 3 storage
  geometry substitutions. Everything else byte-identical. The pair isolates KV format.

No existing f16 twin of 534f6e73 exists (the recorded 0.00304 f16 arm `6ed9429d…` is the older
C=64 program; `3037bff8`/`113c95b7`/`8d6a44e7` are all fp8-KV). Transferability of the recorded
band is real but partial (§4) — a fresh record is cheap and closes the deviation directly.

## 2. Arms

| arm | program | llm.loom sha256 | storage.loom sha256 | where |
|---|---|---|---|---|
| **B — fp8 (deployed)** | 534f6e73 + kl patch (W18-D arm B, already built) | `9e5c760f9e3fee2a1b018844f11956528fa428823442a2e1b69c2c239792b159` | `5ca4b9c6…` (fp8 geometry, patched) | `tmp/w18d-20261217/pkg-kl-B` |
| **C — f16 twin** | twin `a9a9bd03…` + kl patch (built this lane) | `75ed0d64f74d75786434b7c7c0b06960fa70669d396f7f297dffa27dd8c1b357` | `798d36cab5ed1b23…` (f16 geometry, patched) | `tmp/w18c-fp8-twin/build/pkg-kl-C` |

Support files: prepare `aa8d5185…`, control `3d9ac16a…`, service `b1c75c8e…`, model.json
`ea19784b…` — byte-identical between arms (W18-D identity pins). **Storage is the one support
file that differs, and that difference IS the intervention** (3 geometry lines; see
`evidence/intervention-manifest.txt`). Deck: W18-D `bin/deploy-w18d-kl.json` shape (rows 4,
context_capacity 8192, prefill_capacity 512), name line changed per arm; f16 geometry doubles
per-position KV bytes (32,768 vs 16,384) — at depth 102 that is ~3.4 MB, immaterial against the
31.5 GiB pool; the November f16 arm served the same geometry at capacity_tokens 851,968.

If either package is lost: rebuild deterministically with `bin/build_twin.py` (refuses over an
existing build; re-proves every anchor and the storage byte-equality) and re-run the compile
gate (`bin/compile_gate.sh`) — every expected sha is pinned in the record.

## 3. Capture (depth-102 tier — the pre-registered primary)

The W15-A/W18-D instrument, unchanged:

- host: casper GPU 1 (`loom-serve-gfx12`, :8402). One loom-serve per device; production stopped
  first; never GPU 0, never `loom-serve-qwen35`, never `casper-gpu-api`.
- probe gate first: `kl_probe.py` (`6a743635…`) — pad sentinel `0x80644000` ×6, body finite gate.
- capture: `kl_capture.py` (`b4a003df…`), teacher-forced `POST /v1/sequences`, prompt
  `l2-ids-103.json` (`b43011dc…`, 103 ids — plain_qa), chunk 102, keep the last row per
  chunk-boundary position → **one row at position 102**, raw f32 rows (800,256 B), per-row sha.
- scoring on venus: `kl_npz.py` + pinned `inkling:tools/kl-stats.py` (`60448f59…`).

**Floor (C1 gate, before any verdict):** two independent cold-restart captures of arm C must be
byte-identical (row shas equal, KL 0.000000). The November record established the fp8 pipeline's
noise floor as exactly 0 over 72M logit columns; a broken floor voids the instrument (docs/23).

**Optional extension tier (band-scale, only if the window budget allows):** the November corpus
(`/tmp/kl-entropy.txt`, sha `030644e7…`, 184,000 tokens, chunk 512 → 360 rows, positions
512..183,999) on both arms — directly comparable to the recorded 0.00304 (Nov-22 C=64 fp8 arm)
and the 2026-11-26 reproduction 0.00280 (3037bff8 vs the same f16 arm). ~150 s capture per arm;
November window precedent ≈ 16 min per arm incl. deploy/restore.

## 4. Verdict rule (frozen now; KL = full-vocab KL(C-f16, B-fp8) at position 102)

Note the direction reversal vs W18-D: here a POSITIVE KL is the expected signal (the fp8 rounding
error is the intervention), and KL = 0 is the suspicious outcome.

1. **C1 gate first:** arm C vs arm C floor must be byte-identical. Else → UNINTERPRETABLE, stop.
2. **KL mean = 0.000000 AND row_sha(B) == row_sha(C): SUSPICIOUS — do not claim closure.** The
   twin compiles to different hsaco (12 new kernels) and its KV is arithmetically different; if
   the rows are still bit-identical at depth 102, the fp8 error does not reach the logits at this
   depth/prompt. Diagnose, then run the extension tier before any claim. (This is the documented
   failure mode of shallow fp8-vs-f16 comparison: the recorded band lives at deep positions —
   worst KL positions in the November record are 35,328 / 134,144 / 81,408.)
3. **PASS — band-consistent:** `0 < KL mean ≤ 0.00304` AND top-1 ≥ 99.000 % AND no non-finite
   in-vocabulary logits. Claim class `tested`: fp8-vs-f16 KV divergence on the deployed monolith
   at depth 102, one position, closes the docs/34 row-20 deviation ("L2 KL NOT run") at that
   scope, and licenses the recorded 0.00304 band as the working expectation for 534f6e73.
4. **FAIL — worse than the recorded program:** `KL mean > 0.00304` OR top-1 < 99.000 % OR any
   non-finite in-vocabulary logit OR (mean > 0 AND max > 10 × mean — docs/23 tail rule). The
   first suspects are the two no-oracle post-fork defs (`g_ink_sconvt_dyn_kv_prep_store`,
   `g_ink_attn_split_span_l1`) — the only revert surface without a byte-identity oracle; bisect
   by reverting one def-family at a time (writer-only twin vs reader-only twin) before any
   kernel-level debugging.
5. **Sample-size honesty:** n = 1 position, depth 102, one prompt. docs/23's own precedent
   (Qwen ~22K, n=24: "too small to claim 'no depth growth'") applies a fortiori. The extension
   tier is the band-scale evidence; without it, no depth-generalization claim.

## 5. Restore obligations (W15-A/W18-D pattern, verbatim)

Production stopped before any arm; production drop-in saved first (sha-verified at restore, then
removed); arm installed by the W10-A swap pattern (cp `.new` → sha verify → atomic `mv`,
hardlink-safe); restore = backup install + pin verify + drop-in dir diff + restart + registration
poll (≤ 840 s) + real completion. **Twin-specific:** the arm-C window mutates `storage.loom`
too — restore must reinstall production storage `5133094f…` AND program `534f6e73…`, and verify
both plus the four shared support files. Budget: ≤ 90 min card occupancy (depth-102 tier
expected ≈ 40 min; W18-D estimate), 2400 s host-driver timeout per phase, `timeout` on every
poll/capture.

## 6. What this does / does not prove

**Does:** a content-level, instrument-identical, single-variable (KV format) fp8-vs-f16 KL record
for the exact deployed program, at the depth/prompt W15-A and W18-D use; it also upgrades the
recorded 0.00304 band from "previous program" to "this program's measured expectation".

**Does not:** prove anything at other depths (n=1); prove the two post-fork defs' f16 forms
correct beyond the mechanical revert class + L0 compile (no f16 oracle exists for them — a serving
smoke on the twin would be the first content-level test they ever get); prove the twin is the
right *performance* artifact (its point is measurement, not deployment — nothing here proposes
running f16 KV in production; fp8 halves the footprint, q2-fp8kv/PLAN.md §0).