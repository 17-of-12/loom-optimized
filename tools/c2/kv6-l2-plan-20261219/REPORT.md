# kv6-l2-plan-20261219 — the docs/23 L2 KL arm for the 6-bit KV format: prepared, not armed

**Status `PLANNED-UNARMED`.** This lane was static: no card, no strix-play contact, no emulator
dispatch, no git commit, writes confined to this directory. Machine-readable twin:
`records/l2-plan.json`; tools in `plan/`.

## 1. Why this arm exists, and why it cannot be skipped

`lean-kernel:docs/23` requires an L2 full-vocabulary KL measurement for a **format change**, and
`kv6-window-plan-20261219/PLAN.md:137` already names its absence as blocker B3: "a format change does
not ship on L1 evidence". The quality figure in circulation (`I6G16` `gate_x` 0.675 vs `I8G32` 0.083,
`kv6-prescreen-20261218/REPORT.md`) is a **predicted** KL ratio, not a measurement — its own caveat
says so ("There is still no real captured KV arena"). No capture-patched kv6 package exists
(`kv6-window-plan-20261219/REPORT.md:35`). **Observed.**

So: no, L2 cannot be skipped. The only thing this lane can do is make it cheap and fail-closed.

## 2. The quantity, and the honest threshold

Measured quantity: teacher-forced full-vocab KL, arm **A** (deployed int8-g32, `7f5aefe6…`) vs arm
**B** (kv6 g16, `4dd2db53…`), same corpus, same positions.

- Gate (**measured** anchor, `records/prescreen_bits.json` `meta.anchor`): mean ≤ **0.0028**, p99 ≤
  **0.0413**, max ≤ **0.0813**; non-finite = 0. That is the accepted KV-format-change magnitude
  (Inkling fp8-vs-f16 KL 0.00304 at 184k; Qwen 0.00680 / 0.00314).
- Expected magnitude (**hypothesis**): additive σ_out model → `kl_pred`(A) 2.3146e-4 (worst corpus
  Gc5) + `kl_pred`(B) 1.88896e-3 (worst corpus Gc) = **2.1204e-3 = 0.757 × gate**.
- Consequence worth stating plainly: because arm A is *itself* quantized, the real margin is ~1.3×, not
  the ~1.5× the 0.675 figure suggests. **A FAIL is a live outcome**, and the prescreen's 0.675 is not
  a bound on it.
- Floor (**measured** rule, docs/23): A vs A twice must score KL mean = max = **0.0 exactly**, else
  `INSTRUMENT-INVALID` and no verdict is issued on B. Without this run the arm's number has no floor.

## 3. What in the instrument is format-dependent

The instrument is `inkling:bin/kl-patch-seq.py` (sha `2a7fba05…`), 16 hunks over 5 files. Census
(`records/anchor-census.json`, this lane, 4 arms): every `llm.loom` (3) and `storage.loom` (2) anchor
occurs **exactly once** in all four arms; `prepare/control/service` are `NOT_AVAILABLE_LOCALLY`.

| hunk | what it does | format-dependent? |
|---|---|---|
| llm h0/h1/h2 | capture config defs; `g_logits_capture` clone of `g_logits_export` (residual-window copy, `%region 32768`, 200064-wide f32 rows, pad `0x80644000`); the launch guard after `g_head_select` | **no** — residual/hidden arithmetic, no KV addressing |
| storage h0 | `config.decl @llm.capture_logits` (the `// logits:begin` block) | no |
| **storage h1** | extends **allocation 0** past `%feedback_bytes` by `min(span_capacity, rows) × 800256 B`, gated on `config.get` | **the only one**: the *arithmetic* is format-independent (`%hidden_row == 36864` measured in every storage file) but its context is not — it shares `@llm_storage` with the KV arena (allocation 1) and the four geometry constants |
| prepare h0–h4 | `llm.capture_tail`, per-stage `llm.logit_slots = min(spans, rows)`, tail = `max(maximum×36864, span_capacity×4)` | no (hidden-row arithmetic) |
| control h0–h4 | `@capture_epoch` residual triples `(span, tail + span×800256, 800256)`, packet flags bit 0 / bit 30 | no |
| service h0 | `@sequence_prepare_request_v1` forwarding root | no |

Consequence for the docs/23 identity amendment: `storage.loom` is the **one** file scoped out, and its
pair diff is *measured* to be exactly 4 code lines naming exactly `%kv_position_bytes` (1024→768),
`%sca_pos_bytes` (64→128), `%sca_block_bytes` (1024→2048), `%block_bytes` (16384→12288) — not asserted
(`records/instrument-identity-partial.json` `checks.storage_format_diff_is_4_constants`).

## 4. The trap that decides whether the arm captures at all

`loom-optimized:docs/KL-CAPTURE-NOTES.md` §1 (**measured**, 2026-11-23): `config.get
@llm.capture_logits` **inside `@llm_storage`** read false with the card setting it true, the residual
was never extended, and the first append failed `invalid source capture range 0`. The stock storage
hunk still gates on that read. The notes list two ways out; this plan pre-registers the first
(make the extension unconditional) as the **only** permitted fallback, with the trigger being a
failed first append in the smoke, and no third variant allowed.

The fallback is already built card-free: `plan/storage_gate_variant.py` rewrites the gated block by an
exactly-once anchored transform (4/4 arms, no stray `%capture_cfg`), and
`records/merge-verify.json` shows all 12 merges (src/patched/uncond × 4 arms) rc=0 with the fallback
instrument text identical across arms. Its cost is fixed and stated: 64 × 800,256 B = **51,216,384 B
(48.84 MiB)** on slot 0 whether or not capture runs.

## 5. Arms, deck, inputs

| arm | program | storage | role |
|---|---|---|---|
| **A** `7f5aefe6…` | deployed int8-g32 (`llm.int8so.loom`) | `8d386b65…` | mandatory control |
| **B** `4dd2db53…` | kv6 fixed base (`llm.int6g16.loom`) | `3c4ec0f6…` | mandatory treatment |
| B′ `e5cd3f4b…` | kv6 optimized (`llm.int6opt.loom`) | `3c4ec0f6…` | optional; same format — its KL **must equal** B's if the q1/q2/q4 optimizations preserve numerics |
| C `c8ab834b…` | pre-int8 fp8 KV (`s52-restore …/base.loom`) | `5133094f…` | optional, **non-decisional**: KL vs fp8, not f16; tests the additive σ_out model (predicts 3.03e-3) |

Deck: `kind: sequence`, rows **64**, `max_sessions 1`, context 196,608, prefill 4,096,
`max_tokens 16384`, `draft_depth 3`, `prefix_cache_capacity 16`, `admission_overtakes 0`,
`--memory_bytes=64gib` — the `kl-c1-20261211/records/decks-20261211.json` shape (rows ≥
context/prefill = 48, KL-CAPTURE-NOTES §3). **Blocker B3**: that deck has never *served* on strix-play
(kl-c1 was preflighted and never armed); fallback `rows: 48`.
Corpus `030644e7…` (184,000 tokens; re-hashed in this lane), tokenizer `440cd8cf…`, package siblings
(`prepare/control/service/model.json`) pinned from `kvint8-apu-port-20261217/records/g0-pins.txt:34-37`.

## 6. Cost

Mandatory = three runs (A1 capture, A2 floor, B1 capture), 300 s smoke + ≤2,400 s capture each:
**~150 min wall** (docs/23's own estimate is ~10 card minutes per arm *pair*; the per-arm
preconditions, restore and 184k appends dominate). Hard stop 240 min. B′/C only with ≥60 min spare.
Card minutes are serialized: one `loom-serve` per device, restore verified after **every** arm.

## 7. Closed locally (card-free), and what each record proves

```
plan/anchor_census.py         -> records/anchor-census.json            PASS_PARTIAL (5/5 anchors 1x, 4 arms)
plan/instrument_identity.py   -> records/instrument-identity-partial.json  IDENTICAL_PARTIAL (6/6 checks)
plan/compile_sweep.py         -> records/compile-instrument.json       PASS (16/16 HSACO identical, new root 9184 B)
plan/storage_gate_variant.py  -> records/storage-gate-variant.json     PASS (4/4 arms)
plan/merge_verify.py          -> records/merge-verify.json             PARTIAL_PASS (12/12 merges rc=0)
plan/kl_tail.py --selftest     -> 14/14 PASS (closed-form KL to 1e-15)
plan/gate_rehearsal.py        -> records/gate-rehearsal.json           PASS (SYNTHETIC: 2.11e-3 PASS, 1.12e-2 FAIL)
```

The compile sweep is the claim that matters: **the capture patch does not touch a KV kernel body** —
for `g_logits_export`, `g_ink_kv_prep_store`, `g_ink_attn_split_span_q1`, `g_ink_attn_combine` in all
four arms, patched-vs-source HSACO is byte-identical; the new `g_logits_capture` root compiles rc=0 and
is byte-identical across arms. Scope honestly stated: `loom-compile --root=` on `storage.loom` alone is
**not** a valid gate (`SYMBOL/007: config '@llm.logits' requires an exact definition`, measured), which
is why the module check uses `loom-link --mode=merge --to=bc` — and it covers 2 of 5 files only.

## 8. Blockers (all seven must close, or the lane is not armed)

B1 three-of-five anchors on the box (box shas pinned) · B2 the storage gate trap (smoke decides;
fallback built) · B3 the 64-row sequence deck unproven on the APU · B4 no capture package exists and the
base package is 18 GB behind a symlink · B5 a numpy+tokenizers interpreter on the box · B6 restore
discipline (one serve per device; kl_arm_c1.sh restore block re-pointed) · B7 unit-file sha and
drop-in-dir emptiness re-read at run time.

## 9. Not claimed

No KL number for any kv6 program (nothing captured; the rehearsal is synthetic and labelled so). No
registration, throughput or deployment verdict. No claim the five-file package builds. No prediction
that B passes.

## Friction

Unclear directions:   "which instrument/patch hooks are format-dependent (6-bit arena addressing/scale)" implied a per-hunk
                      mapping from the KV geometry to the patch; measured instead, and it turns out only **storage h1** is
                      contaminated (its arithmetic is format-free — the *function* it lives in is not). The 0.675 figure was
                      specified as the gate; it is a ratio to a *predicted* KL, so the plan gates on the 0.0028 anchor and
                      treats the additive sum (2.12e-3) as a hypothesis — gating on 0.675 directly would let a 4× overrun pass.
Surprising defaults:  `loom-compile --root=@llm_storage storage.loom` (0.3.0) reports 13 AMDGPU/034 target-fact errors that the
                      *unpatched* file reports too (same 13) — an isolated host-side module at a device target is not a gate; the
                      cost was one detour before switching to `loom-link --to=bc`. `kl-stats.py` prints p95, not the p99 the
                      prescreen gate names (no cost once measured; `plan/kl_tail.py` covers it).
Missing tooling:      no multi-file Loom module verifier that works without all five package programs: `prepare/control/service`
                      exist only on strix-play, so the anchor census, identity and merge checks are 2-of-5 (`PARTIAL` in every
                      record). A five-file mirror of the APU package in the repo (like `refbase-20261215`'s casper mirrors) would
                      have made this a full local gate; cost: B1 remains a box step.

## Pre-existing findings
1. `kl-c1-20261211` was fully preflighted (14/14 PASS) and **never armed**; its RUN-SHEET still reads as if executable — `tools/c2/kl-c1-20261211/RUN-SHEET.md` — no result record exists.
2. `kl-c1-20261211/records/decks-20261211.json` claims rows 64 "mirrors the headp40-proven spangard capture deck"; the APU 64-row sequence deck has never registered, so the claim covers a deck shape, not a host.
3. `apu-kv-fp4-l2-20261210` built and identity-checked a format-changed capture pair, then the fp4 arm hung at registration and the 184k capture never ran — `records/instrument-identity.json` has no format-arm KL behind it.
4. `inkling:bin/kl-patch-seq.py`'s storage hunk still gates the slot-0 extension on `config.get` inside `@llm_storage`, although `KL-CAPTURE-NOTES.md` §1 recorded that read as false in 2026-11-23 — the trap is documented and unfixed in the shipped patcher.
5. `kv6-window-plan-20261219/PLAN.md:54-55` labels `gate_x` 0.675 "of the fp8-vs-f16-anchored bound" but not that the L2 pair is A-vs-B with A also quantized, so the measurable quantity is expected at 0.757 × gate — the label is right, the implication for the arm is missing.