# kv6-l2-box-extension-20261219 — the L2 capture instrument, verified with all five program files

**Status `LOCAL-PREPARATION-COMPLETE / CARD-STILL-REQUIRED`.** This lane copied the three
strix-play-only program files and `model.json` into `box/` (read-only ssh + scp pull; nothing on
strix-play was written, stopped or restarted), rebuilt the four L2 arms as five-file packages, and
re-ran the parent plan's anchor census, instrument identity, storage-constant diff, merge and
compile checks against the complete file set. No card, no serve, no emulator dispatch, no edit
outside this directory, no commit. Twin: `records/box-extension.json`; every number below is read
out of a record by `plan/summarize.py`.

## 1. What was missing, and what it cost to fetch

`kv6-l2-plan-20261219` could only cense `llm.loom` + `storage.loom`; `prepare.loom`, `control.loom`,
`service.loom` and `model.json` live only in the production APU package. They are now in `box/`,
with both shas recorded (`box/sha256sum.txt` verbatim, `box/PINS.txt` readable):

| remote (strix-play `/home/austinsr/models/Inkling-attnv2-pool64/`) | sha256 | local |
|---|---|---|
| `program/prepare.loom` (19,508 B, 343 lines) | `3450779e…08dc1cfb` | `box/program/prepare.loom` |
| `program/control.loom` (256,225 B, 4,916 lines) | `ce213311…3b3d9ebd` | `box/program/control.loom` |
| `program/service.loom` (26,042 B, 316 lines) | `5dcd083b…a0684323f7db` | `box/program/service.loom` |
| `model.json` (3,750 B) | `9d53380e…d7211411` | `box/model.json` |
| the four `vision_*` programs | `07eced7f…` `49eba21b…` `0aa46312…` `a58e5f7f…` | `box/program/` |

`program/llm.loom` `7f5aefe6…` and `storage.loom` `8d386b65…` were **not** copied: the repo copies
in `kvint8-apu-port-20261217/out/` hash to the same values (`box_read.arm_a_is_production` = true,
arm A *is* production). The vision files came along because `model.json programs.source` names
them — an arm is a copy of the whole package, so a module check that ignores them checks a subset.

## 2. Anchor census, now five files instead of two

`plan/anchor_census.py` -> `records/anchor-census-full.json`, **PASS_ALL_FIVE_FILES**.

```
A_int8so   llm.loom      TESTED hunks=3 unique=True h0=1 h1=1 h2=1 sha=7f5aefe6f9d1
A_int8so   storage.loom  TESTED hunks=2 unique=True h0=1 h1=1 sha=8d386b65e7f3
A_int8so   prepare.loom  TESTED hunks=5 unique=True h0=1 h1=1 h2=1 h3=1 h4=1 sha=3450779e6f35
   (control.loom 5 hunks, service.loom 1 hunk, same verdicts; identical rows for
    B_int6g16, B_int6opt, C_fp8 — 16 anchors per arm, all unique)
CHECK hunk_counts_as_expected PASS · shared_files_present PASS · model_json_preconditions PASS
CHECK vision_files_uninstrumented PASS — VERDICT PASS_ALL_FIVE_FILES
```

So the parent plan's **B1 anchor half is closed**: 16/16 anchors, four arms, complete file set.
`model.json` also carries every key `kl-patch-seq.py:model_json()` indexes (`services`,
`variants.gguf.services.chat`, `presets`, `programs.source.inputs`) — absent would have been a
build-time `KeyError`, not a refusal.

## 3. Identity over the whole instrument

`plan/build_arms.py` -> `records/build-arms.json` (**PASS**): the patcher's fail-closed `patch()`
applies 3/2/5/5/1 hunks to all five files in every arm, with identical deltas per arm (`llm +93
storage +18 prepare +33 control +91 service +7`) and a patched `model.json` byte-identical across
arms (`c353f156…`). `plan/check_identity.py` -> `records/instrument-identity-full.json`,
**IDENTICAL_ALL_FIVE_FILES**, 11/11 checks:

| check | measured |
|---|---|
| instrument delta identical across arms (hunk counts 3/2/5/5/1; capture blocks llm 0, storage 2, prepare 5, control 3, service 0) | llm +93/−0 `39c013ae…` · storage +19/−1 `eb1711c2…` · prepare +33/−0 `867d1aff…` · control +110/−19 `7fb1f971…` · service +7/−0 `e076e8ec…` |
| pair-diff invariance (4 pairs × 5 files) | arm pair ops == source pair ops everywhere |
| **storage format diff** | exactly **4 code lines, 4 constants**: `%kv_position_bytes` 1024→768, `%sca_pos_bytes` 64→128, `%sca_block_bytes` 1024→2048, `%block_bytes` 16384→12288 (36 comment lines ride along; B vs B′ = 0 lines, same storage) |
| tail arithmetic | storage `%hidden_row 36864`, `%residual_bytes = maximum×hidden_row`, `%feedback_bytes = maxui(residual, span_capacity×4)`; prepare's inserted tail uses the same 36864 and the same `max(...)` — cross-file equal in every arm |
| shared sources, patched model.json | prepare/control/service/model.json single-valued across arms (they are the box files); patched model.json carries `services.sequence {kind: sequence, version: 1}`, variant config `llm.capture_logits: true`, `llm.logits: false` |
| symbol ownership | `@llm.capture_logits` 1 def (llm) + 3 decls (storage/prepare/control) · `@llm.capture_tail` 1 def + 1 decl · `@prepare_request` 1 def (control) + 1 decl (service), signatures agree · `@capture_epoch` 1 def (control) + 1 decl (service), signatures agree |
| per-hunk effect | 15 additive, 1 no-op (`control.loom h2`, role `slot_layout`, old == new), 2 that drop existing lines (storage h1 re-indents one line; control h1 rewrites 19) |
| shipped epoch body preserved | 18 of the 19 dropped control lines reappear verbatim; the 19th is `func.return %storage : buffer`, replaced by the gated `scf.if`'s result |

`plan/storage_gate_variant.py` (copied unchanged, sha `be3d0b06…`) -> **PASS** 4/4: the
pre-registered unconditional fallback exists for every arm, with no dangling `%capture_cfg`.

## 4. Merge and compile with the complete set

`plan/link_compile_verify.py` -> `records/link-compile-verify.json`, **PASS**:

- **24/24 gated merges rc=0** — 5-file and 8-file (5 + `vision_prepare/control/stages`) scopes ×
  {src, patched, uncond} × 4 arms. The 8-file merge is new: the whole `programs.source` set minus one.
- **9-file merges: 12/12 rc=1**, and this is a tool limit, not the instrument:
  `loom/src/loom/rewrite/remap_payload.c:92: OUT_OF_RANGE; cannot store target value %81305 in a
  16-bit SSA encoding reference`. Bisect: `vision_encoder.loom` alone rc=0, `llm.loom` alone rc=0,
  **`llm.loom`+`vision_encoder.loom` rc=1**, and the same failure with the *unpatched* sources.
- **16/16 patched-vs-source HSACOs identical** (`g_logits_export`, `g_ink_kv_prep_store`,
  `g_ink_attn_split_span_q1`, `g_ink_attn_combine` × 4 arms) and **`g_logits_capture` compiles in
  every arm at 9,184 B, byte-identical across arms** — the parent campaign's compile claim,
  reproduced in this lane's numbers.
- **Scope of `loom-link --mode=merge` measured, not assumed**: duplicate file → `SYMBOL/005` rc=1,
  garbage → `PARSE/003` rc=1, but `storage.loom` **alone** merges rc=0 while `loom-compile` on it
  fails: a parse + duplicate-definition gate, never a resolution proof.

## 5. Blocker table (L2 plan §8), updated with evidence

| id | what | status now | evidence / what is left |
|---|---|---|---|
| B1 | three-of-five anchors, box shas | **CLOSED LOCALLY** | 16/16 × 4 arms, model.json preconditions; the box side still re-pins at run time (B7) |
| B2 | storage `config.get` trap is a serve-time property | OPEN, card-only | unchanged; fallback built and verified |
| B3 | 64-row `kind: sequence` deck never served on the APU | OPEN, card-only | unchanged; rows 48 fallback unchanged |
| B4 | no capture package exists; 18 GB behind a symlink | **LOCAL HALF CLOSED** | five files + model.json build and verify card-free; the box package copy (`copy_package`, weights symlink, vision files) is still a box action |
| B5 | numpy+tokenizers interpreter on the box | OPEN, box-only | untouched |
| B6 | restore discipline, one `loom-serve` per device | OPEN, card-only | untouched |
| B7 | unit sha + drop-in-dir emptiness re-read | OPEN, box-only | this lane read shas only; step 0 still mandatory |

New findings (full text in `records/box-extension.json` `new_findings`): **N1** the 9-file merge
limit above; **N2** the instrument is not purely additive — `control.loom` h1 replaces the body of
`@capture_epoch`, which the deployed package already defines and `service.loom` exports as
`@sequence_capture_epoch_v1` (config-gated: capture off runs the shipped body, 18/19 lines
verbatim); **N3** `control.loom` h2 (`slot_layout`) is a no-op hunk — an anchor gate that can
refuse but never change; **N4** merge's scope (above), so the parent campaign's "merge verifies the
module" overstates it; **N5** the deployed package already ships the sequence capture-epoch
surface, so "no capture package exists anywhere" is exact only for the *logits* path
(`llm.capture_logits`, `g_logits_capture`, the slot-0 extension, the capture tail).

## 6. L2 readiness verdict

`LOCAL_PREPARATION_COMPLETE_CARD_STILL_REQUIRED`. What changed: the instrument is a measured object
over all five files (16/16 anchors, 11/11 identity checks, 24/24 gated merges, 16/16 identical
HSACOs, new root identical across arms) instead of a 2/5 placeholder. What did not change: no arm
can be armed without a card — B2 (`config.get` inside `@llm_storage`) and B3 (64-row sequence deck
registration) are serve-time questions, B5/B7 are box-side preconditions, and the arm package still
has to be copied on the box (B4 remainder). Reproduce: `bash plan/run_all.sh` (~86 s, no card, no
ROCm, no strix contact; regenerates every record including the summary).

## Friction

Unclear directions:   "verify the 5/5 anchors" — the parent census reports anchors per *file hunk* (16
over 5 files), not five anchors; I read it as "all five files censused" and report both per-file
counts and the 16/16 total, so either reading is checkable.
Surprising defaults:  `scp` of the box's `program/*.loom` arrives mode `0600` — `chmod u+rw` before
`patch()` rewrites an arm copy. `loom-link --mode=merge` returns 0 on a file with unresolved symbols,
so "merges rc=0" is a weaker claim than the parent record's wording implies (N4).
Missing tooling:      no whole-package module verifier: `loom-link` cannot merge `llm.loom` with
`vision_encoder.loom` at all (16-bit SSA reference, N1), so the strongest local module check is the
8-file set. A `--require-resolved` mode on `loom-link` would make B4's local half provable.

## Pre-existing findings
1. `kl-patch-seq.py` control hunk 2 (role `slot_layout`) is a no-op replacement, old == new — `inkling:bin/kl-patch-seq.py:control_hunks` — carried in the shipped patcher, never measured before because the file was box-only.
2. `loom-link --mode=merge` passes a file with unresolved config symbols (`storage.loom` alone rc=0, `loom-compile` rc=1) — `kv6-l2-plan-20261219/records/merge-verify.json`'s "the complete module is verified" wording rests on it.
3. `kv6-l2-plan-20261219/REPORT.md:83` says the merge check "does resolve the llm.loom config definitions that storage.loom declares" — refuted here by measurement (N4).
4. The deployed APU package already ships `@capture_epoch` (control) and `@sequence_capture_epoch_v1` (service) — `box/program/{control,service}.loom` — while `kv6-l2-plan-20261219/REPORT.md` §1 reads "no capture package exists", true of the logits path only.
5. `model.json programs.source` names nine `.loom` files (4 vision) although every L2 document speaks of "the five program files" — `box/model.json` — a package-scope statement that no campaign record carries.