# kv6-window-plan-20261219 — REPORT

**Deliverable:** the pre-registration and card-window kit for evaluating the kv6 g16 optimized
candidate against the deployed int8 KV program on strix-play. **No card, no serve, no strix/casper
mutation, no existing campaign edited, no commit.** Everything below is derived by a script here or
read from a named record; nothing was measured on silicon.

## 1. What is here

| file | what it is |
|---|---|
| `PLAN.md` (159 lines) | the pre-registration: arms, hypotheses, workload, decision rule, gates, blockers, kill/restore criteria |
| `records/plan.json` | the machine-readable twin (pins, series, bar, band, falsifiers, gates, blockers) |
| `records/prearm-status.json` | **derived** status: 8/8 pins re-hashed, 17 KV carriers classified from their own L1 records, geometry recomputed from the storage constants |
| `analyze.py` | the only interpreter of this window's records: gates G0–G4/G6 + the prereg-v2-kv6 decision + `--selftest` (19 cases) + `--plan-check` (50 checks) |
| `stage/check_static.py`, `stage/collect_status.py` | G1 (7 checks, read-only, writes `prearm-static.json` **only** when all seven PASS); the derived status record |
| `stage/make_quality_prompts.py`, `stage/quality/` | the deterministic S3 prompt set (seed `0x20261219`, 6 cases, sha-pinned) |
| `stage/make_package.sh` | package layout: dry-run by default, `--apply` on strix-play only, sha-verified inputs, `.new`+`mv`, manifest |
| `stage/snapshot_restore.sh` | package snapshot / restore / verify, modelled on `deploy_int8so.sh` + `serve_deck.sh`; refuses any host but strix-play |
| `stage/deck-arm-A-int8.json`, `stage/deck-arm-B-kv6.json` | the production deck (byte-identical to the live one, `6db07d0a…`) and the treatment deck template (same capacity fields, `model.path` → the kv6 package) |
| `stage/package-layout.md` | arm package layout, the storage/size difference, the staging order (and `records/kerndiff-int8so-vs-kv6.json`, G1's scope evidence) |

## 2. The candidate's verification state, as the tree records it

`stage/collect_status.py` classifies every KV carrier from its own record: **12 L1-tested, 1 blocked,
4 with no own L1** — and the blocked one is why this window cannot be armed.

| carrier | L1 | record |
|---|---|---|
| `g_ink_kv_prep_store`, `…_lv`, `g_ink_sconv1_dyn_kv_prep_store` | PASS (6 poison-twin pair arms + 3 arms) | `kv6-writer-l1-clean-20261219`, `kv6-writer-w1-20261219` |
| `g_ink_attn_split`, `span`, `swa_span`, `span_q1`, `direct`, `listed`, `flash2_partial`, `flash2_ts2` | tested (f64 oracle) | `kv6-reader-*` |
| **`g_ink_attention_flash2_far`** | **blocked / unsupported** — the K path reads **two arena heads per model KV head** and dequantizes the upper 64 codes against the mismatched scale groups; no pre-registered oracle mode matches | `kv6-reader-far2-20261219/records/l1-reader-far-6bit.json` |
| `span_q2`, `span_q4` | **no own L1** — only an A-vs-B bitwise comparison to base; base q2/q4 have no oracle L1, so "the transform preserves base" is proved and "base is right" is not | `kv6-q2q4-opt-20261219` |
| `g_ink_far_zero`, `g_ink_attn_combine` | no own L1 (zero-fill kernel / not an arena reader by design) | — |
| **whole-model chain** and **format-level L2** (docs/23) | **MISSING** — no composed writers→arena→readers run and no capture-patched kv6 sequence package exist anywhere | — |

`g_dsp_attn_split_full` is `tested` for the **f16** contract: `kv6-reader-dspfull-20261219` refuted the
premise that it is a 6-bit reader (zero 6-bit markers in its body) — not every "attention" kernel in
the kv6 program reads the 6-bit arena.

## 3. Static facts measured for this plan (commands pasted in the transcript)

- **A-vs-B definition scope** (`loom-kernel-diff.py`, `out/llm.int8so.loom` vs
  `out/llm.int6g16.loom`, 2026-12-19): `280 defs`, `shared 280 only-A 0 only-B 0`,
  **`byte-identical 265, differing 15`** — exactly the 13 KV-carrying kernels + the 2 addressers
  (`g_kv_offset8`, `g_kv_offset8s`), which is the frozen set `kerndiff_scope` enforces: a candidate
  may change q1/q2/q4 **bodies**, never the set.
- **Storage diff amendment** (docs/23 item 1: a format change *must* differ in `storage.loom`):
  non-comment changed lines = **4**, exactly
  `kv_position_bytes 1024→768`, `sca_pos_bytes 64→128`, `sca_block_bytes 1024→2048`,
  `block_bytes 16384→12288`. Nothing else changes; `%pool_bytes`, the region tuples and the
  allocation ids are derived from those constants.
- **Geometry, recomputed from the storage constants** (`collect_status.py`, independently of
  `kv6-geometry-audit-20261219`): A 17,408 B/position, page 344,064 B, pool **3,195,648**; B
  14,336 B/position, page 294,912 B, pool **3,728,256** = **+16.67 %** positions at 64 GiB
  (`floor(limit/page_bytes) × 16`). The audit reproduces exactly, from a different direction.
- **G1 on a real candidate** (`stage/check_static.py` against the combine lane's artifact
  `e5cd3f4b…f38350`, as an *exercise*, not an adoption): `pins_base`, `pairing_candidate (160 sites)`,
  `kerndiff_scope (15/280, none outside)`, `compile_matrix (19 roots)`, `storage_diff_amendment` and
  `determinism (both build orders)` PASS; `non_program_files_identical` is `DEFERRED-TO-BOX` →
  **NOT PASS**, written as `records/prearm-static.partial.json`. The fail-closed direction working: a
  six-of-seven G1 cannot arm a window.

## 4. The three things this plan refuses to pretend

1. **A whole-model G2 does not exist.** Per-kernel L1 is not a chain: nothing has run the writers and
   the readers over one arena in one composed step, so no one can say the 6-bit arena a writer
   produces is the arena a reader consumes at the deck's page geometry. Blocker **B2**.
2. **The far reader's contract is unexplained, and it is a *prefill* reader.** The two-head read is
   invisible when every head carries identical data — exactly what a degenerate golden prompt is.
   Blocker **B1**, and the reason S3 carries a second, structurally different 12K prompt.
3. **A 6-bit KV format is a quality change, and docs/23 requires an L2 measurement for one.** The
   synthetic prescreen puts `I6G16` at `gate_x` **0.675** of the calibrated bound vs the deployed
   `I8G32`'s **0.083** — ~8.2× more format-induced KL, spending ~84 % of a budget int8 barely
   touches — and `gate_x` is a *ratio to a predicted* KL. A token-identity gate cannot see it: a
   content match is stability, not a measurement (docs/23). Blocker **B3**.

## 5. What the window will decide, once armed

S1: single row at the pinned 191,996-token prompt, 16 adjacent pairs, `bar = 3 %`, band **[3 %,
17.6 %]** (17.6 % is the geometric ceiling: KV bytes/position −17.6 %, against a measured +48 %
unpack cost per key). `CONFIRMED` / `NULL` / `LOSS` / `NO-SIGN` / `OUT-OF-BAND` / `FAIL-GATES` /
`INSUFFICIENT`, computed by `analyze.py` only. **A LOSS is a published outcome** — 6-bit bought for
nothing is not adopted; even `CONFIRMED` deploys nothing.

## 6. Verification run for this deliverable

```
python3 analyze.py --selftest        -> SELFTEST PASS (19 cases, 0 failures)
python3 analyze.py --plan-check      -> PLAN-CHECK PASS (50 checks, 0 failing)
python3 stage/check_static.py        -> G1_STATIC NOT PASS (6 PASS, 1 DEFERRED-TO-BOX)  [exit 1, correct]
python3 stage/collect_status.py      -> pins 8/8, carriers 12/1/4 of 17, pools 3195648 / 3728256
python3 stage/make_quality_prompts.py --check -> PROMPTS MATCH (6 cases)
bash stage/snapshot_restore.sh verify -> REFUSE: strix-play only (exit 2); `snapshot` dry run prints the plan, writes nothing
```

`analyze.py --selftest` is the anti-inversion proof: 19 synthetic windows (CONFIRMED, **LOSS**, NULL,
OUT-OF-BAND, INSUFFICIENT, NO-SIGN, wrong-sha, no-restore, G2-MISSING, far-BLOCKED, self-inconsistent
record, pool-limit drift), each asserting the verdict it must produce — an analyzer that read a LOSS
as a win, or a MISSING gate as a PASS, fails its own first line. It also pins `k(16) = 13` and says
why: the inherited s52/window4 prose claimed "p ≤ 0.01" while 13/16 is 0.010635, so this plan states
**α = 0.011** (`k(24) = 19` under it, not the 17 a 0.05 tail gives).

## 7. What could not be done here, and what must happen first

- **No driver.** `driver.py`/`run.sh` are intentionally absent: they are a copy of `window4`'s proven
  pair loop, and shipping them before B1/B2 close would invite arming a window whose treatment
  program has an unexplained reader contract.
- **No box read-back.** The four support-file shas, the package layout and the staged deck sha are
  `DEFERRED-TO-BOX` by design (B5/B6/B7); commands are in `stage/package-layout.md` §Staging.
- **The candidate is a placeholder** (`arms.B.program_sha256 = PENDING`, resolution order declared,
  every consumer fails closed); both observed candidates (`e5cd3f4b…`, `688e1038…`) are *observed,
  not adopted*.

## Friction

Unclear directions: the task names the decision shape "S1 127K single-row?" with a question mark, and
no pinned 126K prompt exists in the tree — I used the pinned 191,996-token s52 prompt (untruncated)
and recorded the cost (~200 s cold, budget 300 min) rather than inventing a prompt whose token count
would be a guess.
Surprising defaults: (a) the reader campaigns write `"verdict": "tested"` where the writer campaigns
write `"verdict": "PASS"`, so a naive `status == PASS` classifier scored 5/13 on true passes — the
collector now normalizes both and reports the raw value; (b) `loom-kernel-diff.py --json` stores
per-def inventory from side A only and no identity flag, so the differing set must be derived as
`shared − bodies_identical` (the text output prints only counts); (c) `git status` shows the whole
`kv6-*` family untracked, so "no existing campaign edited" is trivially checkable but "exists in
history" is not.
Missing tooling: no static checker answers "does the composed program's chain hold?" — B2's
acceptance has to be built as a new lane (the `apu-l1-harness` chain of REPORT3 is the closest
precedent and does not cover kv6); and nothing in the tree can produce an L2 arm for a format change
without the `kl-patch-seq.py` lineage, which has never been pointed at a kv6 program.