# kv6-window-plan-20261219 — pre-registration for the kv6 optimized candidate vs deployed int8

**Status: `PUBLISHED-UNARMED`.** The pre-registration and card-window kit for one question: does the
6-bit (kv6 g16) optimized candidate beat — or at least not lose to — the deployed int8 KV program on
strix-play, at long-context decode, without changing what the model produces? **Nothing here has been
measured on a card. No serve was swapped; no strix-play state was read or written by the authoring
task.** The window becomes runnable only when every pre-arm blocker in §7 is closed.

Machine-readable twin: `records/plan.json`. Interpreter: `analyze.py` (the only thing allowed to
compute the decision). Staging: `stage/`; pre-arm status: `records/prearm-status.json`.

## 1. Arms

| arm | what | program sha256 | storage | KV bytes/position |
|---|---|---|---|---|
| **A** control | production int8 `scale_out`, what the box serves today (deck `6db07d0a…`) | `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe` | `8d386b65…1d96ce` | **17,408** (16×1024 code + 16×64 scale) |
| **B** treatment | kv6 g16 optimized candidate (q1 `safe` + q2/q4 `all`) | **`PENDING`** — placeholder, filled from the publishing lane's own record (blocker B4) | `3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb` | **14,336** (16×768 6-bit code + 16×128 f16 per-16-group scale) |

Arm A's pin reads back locally as `kvint8-apu-port-20261217/out/{llm.int8so.loom,storage.int8.loom}`
(re-hashed 2026-12-19 09:26Z). Both arms carry the identical draft region (4,096 B/position, separate
allocation) and identical deck fields (rows 4, `context_capacity` 196608, `prefill_capacity` 4096,
`max_tokens` 16384, `draft_depth` **3**, `prefix_cache_capacity` 16, `admission_overtakes` 0,
`--memory_bytes=64gib`). `draft_depth` is frozen: the verify-path writer runs on every accepted draft,
so drafting is also correctness coverage for the 6-bit writers.

Arm B's sha is **parameterised and fail-closed** — the order is `--arm-b-sha` → `$KV6_ARM_B_SHA` →
`arms.B.program_sha256` → the lane's `records/candidate-sha.txt`. Arm B refuses to serve unless the
sha resolves, the box file hashes to it, every non-program file of the package is sha-identical to
arm A (`model.json`, `tokenizer.json`, `program/prepare.loom`, `program/control.loom`), and
`records/prearm-static.json` carries PASS **for that sha**.

Observed at authoring time, deliberately **not** pinned: the combine lane's `out/llm.int6opt.loom`
`e5cd3f4b…f38350` (`records/combine.json` `all_pass=true`) and the verified `q1-safe` candidate
`688e1038…cee8c` (reader L1 bit-identical on 5 arms, 92 VGPR / 100 % occ). A plan must be armable
from a published record, not from an artifact that appeared mid-flight.

## 2. Hypotheses (each pre-registered, each falsifiable)

- **H1 (throughput, the decision).** At the deep single-row shape, arm B's decode is faster than
  arm A by at least the bar, and the direction holds across ≥ 13 of 16 adjacent pairs.
  *Model*: the only thing kv6 changes in the decode step is KV bytes read,
  17,408 → 14,336 B/position = **−17.6 %**; a purely traffic-bound step would gain exactly that, so
  **17.6 % is a hard ceiling for any bandwidth story**, not a target. Counter-force, measured on the
  emulator: the 6-bit unpack costs **+48 % wave instructions per key** in `g_ink_attn_split`
  (8,149 vs 5,493, `kv6-reader-l1-20261219`). A NULL and a LOSS are both live outcomes.
- **H2 (capacity, secondary).** At `--memory_bytes=64gib` arm B's derived pool is **3,728,256**
  positions vs arm A's **3,195,648** (`floor(limit/page_bytes) × 16`; page bytes 294,912 vs 344,064;
  host derivation replayed in `kv6-geometry-audit-20261219` §C) — **+16.7 %** admitted positions at
  identical memory, B sitting 466,048 inside the program's `range(%pool, 16, 4,194,304)` bound.
  In-window: committed(B) < committed(A) and the reduction ≤ 2× the modelled 14.286 %.
- **H3 (content).** Below 8,192 tokens, greedy arm B output is **bit-identical** to arm A on the
  quality block — and a content match is *stability, not a quality measurement* (docs/23).
- **H4 (quality — must be measured, not inherited).** The 6-bit format is expected to spend most of
  the calibrated quality budget: the synthetic prescreen puts `I6G16` at `gate_x` **0.675** of the
  fp8-vs-f16-anchored bound against the deployed `I8G32`'s **0.083** (`kv6-prescreen-20261218`),
  ~8.2× more format-induced KL — and `gate_x` for a 6-bit cell is a *ratio to a predicted* KL, never
  a measured one. **H4 is not testable inside this window** (blocker B3): it needs the docs/23 L2
  full-vocab KL arm, which has never been built for a kv6 program.

## 3. Workload

| series | role | shape | pairs | budget |
|---|---|---|---|---|
| **S1** | **decision** | single row, the pinned deep prompt at its native **191,996 tokens** (`s52-window-20261212/prompts-4x192k.json` prompt 0, sha `348e6536…1507`), `max_tokens 256`, T=1.0; one warm (cached-prefix) round + one measured round per arm per pair; strict adjacency, order A→B, 10 s gap | **≥ 16** | 130 min |
| **S2** | admission + soak (advisory) | 4 rows × the four pinned prompts, `max_tokens 64`, T=0 — the deck's real operating point | 1 per arm | 60 min |
| **S3** | content/quality (G4) | Q1 2K greedy determinism + golden A/B; Q2 12K cold golden A/B; Q2D A-vs-A control at 12K; Q3 needle at 20/50/80 %; Q4 a second, different 12K prompt | 1 block | 45 min |

A truncated 126K prompt was rejected: a shape whose token count is a guess is not a pinned shape.
Total budget **300 min** (~122 requests); a pair costs ~430 s at this depth (cold round ~200 s; the
tiers record gives 106 s at 126K and 289 s at 261K).

## 4. Decision rule (`analyze.py`, computed — never by hand)

`d_i = value(A_i) − value(B_i)` in **ms/token** (round value = median over rows of
`1000·gen_s/completion_tokens`, re-derived from `rows[]`; a record whose stored value disagrees with
its own inputs by > 0.5 % is invalid, never trusted).

- **P1 size**: `median(d) > 0` **and** `median(d)/median(value(A)) ≥ bar`, **bar = 3 %** (trap 21:
  within-session repeatability ≈ 2.5 %, so 3 % at 16 pairs is the smallest bar outside the noise
  band; the anchor's MAD escalation is applied by `resolve_bar()`, not by hand).
- **P2 sign**: `count(d_i > 0) ≥ k(n)`; **k(16) = 13**, one-sided **α = 0.011** — stated rather than
  a rounded "p ≤ 0.01", because 13/16 is exactly 0.010635 (the inherited s52 prose and its own
  k(16) = 13 disagree; this plan pins the α that reproduces the anchor, and k(24) = 19 under it).
- **band [3 %, 17.6 %]**: above the geometric ceiling is `OUT-OF-BAND` (the magnitude model is
  falsified), not a stronger confirmation.

| falsifier | condition | verdict |
|---|---|---|
| a | `|gain| < 3 %` | `NULL` — no measurable throughput change; the kv6 case then rests on capacity and quality, not speed |
| b | `gain > 17.6 %` | `OUT-OF-BAND` |
| c | `sign_pos < 13` of 16 | `NO-SIGN` |
| d | `gain ≤ −3 %` with `sign_neg ≥ 13` | **`LOSS`** — kv6 decode is slower at this shape: no speed-based adoption, and a precision drop bought for nothing is not adopted at all |
| e | any gate G0–G4/G6 not PASS | `FAIL-GATES` — no measurement verdict is issued |
| f | `sign(S2) ≠ sign(S1)` | `SIGN-DIVERGENCE` (advisory; n = 1 is a smell test, not a measurement) |

## 5. Gates, and what each one can and cannot prove

| gate | kind | condition | today |
|---|---|---|---|
| **G0** pins | in-window | every round's program/deck/storage sha + `memory_bytes` read back from the live unit equals that arm's pin; every round postdates the `PRECOMMIT` marker | PENDING (B is a placeholder) |
| **G1** static/pairing | pre-arm | `check_pairing_kv6.py` rc=0 (160 sites); A-vs-B differing defs exactly the 15 pinned format defs; 19/19 roots rc=0 with `spill_count` 0; non-program files identical; storage diff exactly 4 constant lines; two builds byte-identical | **measured for A-vs-base/storage** (`REPORT.md` §3): 15/280 defs differ, storage non-comment diff = 4 lines; candidate row PENDING |
| **G2** whole-program/emulator chain | pre-arm | every KV carrier PASS **and** one composed chain PASS. Today: writers and readers are verified **per kernel**, `g_ink_attention_flash2_far` is **BLOCKED**, and **no whole-model chain exists** | **MISSING** — blockers B1 + B2 |
| **G3** geometry/capacity | in-window + static | 64 GiB limit in every round; committed(B) ≤ committed(A); reduction ≤ 2× the 14.286 % model; `cached_bytes` ≤ 4 GiB (trap-45 signature); S2 returns 4/4 ok rows | static half PASS (`kv6-geometry-audit-20261219`: 42/43); in-window PENDING |
| **G4** card content/quality | in-window | bit-identical greedy output per arm below 8,192 tokens; A-vs-B identity below 8,192; **every depth ≥ 8,192 carries its own A-vs-A control or the depth is `UNINTERPRETABLE`** (docs/23 measured floor 2: strix-play diverges above ≈ 8,183); needle 3/3 both arms; one `draft_depth` across all rounds | PENDING |
| **G5** decision | in-window | §4 | PENDING |
| **G6** restore/soak | in-window | verified restore at/after the last round **and** after the abort test: program `7f5aefe6…`, storage `8d386b65…`, `/v1/models` non-empty, `17 × 23 → 391`, both units active, `/dev/kfd` held only by the MainPID, dmesg ≤ baseline | PENDING (script staged, not executed) |

## 6. Kill criteria (STOP, no retry) and restore

`K1` dmesg amdgpu fault/hwsan/null-pointer count rises above baseline → STOP (trap 46: a GPU fault is
a STOP, never a retry). `K2` terminal registration `failed`/`refused` (code 8, `DATA_LOSS 15`) → STOP
that arm, paste the error block. `K3` `503 waiting for capacity` > 120 s after a serve. `K4` pool
limit ≠ 64 GiB → invalid round; two → STOP. `K5` three consecutive invalid rounds on one arm → abort
(`INSUFFICIENT`). `K6` one round over `wall_max_s` → that round invalid only. `K7` a restore
verification failure → STOP, report `RESTORE-FAILED` (an unrestored card is an outage, not a
window). `K8` arm B's box program sha changes mid-window → STOP (two artifacts measured).

Restore runs **on every exit path including abort** (`serve_deck.sh`'s unit backup +
`stage/snapshot_restore.sh`'s package snapshot with sha256 sidecars); its verification list is G6's.
**This window deploys nothing**: `CONFIRMED` is not a deployment (AGENTS §1 four conditions plus
docs/23 L2, separate lane).

## 7. Pre-arm blockers — all seven must be closed, or the window is not armed

1. **B1 — far reader contract.** `g_ink_attention_flash2_far` is `blocked`/`unsupported`
   (`kv6-reader-far2-20261219`): on the emulator its K path reads **two arena heads per model KV
   head** and dequantizes the upper 64 codes against the mismatched scale groups; no pre-registered
   oracle mode matches, and no mode was invented to fit it. Acceptance: a corrected program that
   matches the documented 8-heads-per-plane layout under the existing oracle modes, **or** a
   published layout finding plus a writer-side proof that the writers store what far reads. This
   outranks throughput: a candidate that is 10 % faster because it reads the wrong KV is not a
   candidate — and G4's token identity can be blind to it, because the defect is invisible when all
   heads carry identical data (hence S3's Q4 contrast prompt).
2. **B2 — whole-model G2 chain.** One composed emulator run (writers → 6-bit arena at the deck's
   page geometry → reader family → combine) against the independent f64 oracle with per-kernel
   bounds refusal and zero poison → `records/prearm-g2.json`, `whole_model_chain.status = PASS`.
3. **B3 — format-level L2 (docs/23).** Both arms carry an identical capture patch (`kl_build.sh`
   instrument identity, with the `storage.loom` amendment this plan already records), the pinned
   184,000-token corpus (sha `030644e7…c4c3`) sha-verified, and an A-vs-A floor plus an A-vs-B
   full-vocab KL with mean/p99/max/top-1/top-5/RMS Δp and non-finite counts. Without it the window
   yields G4a/G5 evidence but **no promotion** (docs/23 §Promotion rule: a format change does not
   ship on L1 evidence), and H4's `gate_x` 0.675 vs 0.083 remains synthetic.
4. **B4 — candidate sha pin** (placeholder → 64-hex, from the lane's record; G1 re-run for it).
5. **B5 — package + deck staged** (`stage/make_package.sh --apply`, sha manifest, deck read-back).
6. **B6 — load rehearsal**: `serve_deck.sh --probe-only` on B → `OK-PROBE` +
   `records/serve-correctness-B-<sha>.json`; `run.sh --abort-test` exercises the EXIT restore path.
7. **B7 — static re-check of the exact candidate** (`stage/check_static.py --candidate …`).

## 8. Files, and how the window is armed

`analyze.py` (statistic + gates + `--selftest` 19 cases + `--plan-check` 50 checks),
`records/plan.json`, `records/prearm-status.json`, `stage/make_package.sh` (layout, dry-run by
default), `stage/deck-arm-A-int8.json`, `stage/deck-arm-B-kv6.json`,
`stage/snapshot_restore.sh` (snapshot/restore, refuses any host but strix-play),
`stage/check_static.py` (G1), `stage/collect_status.py` (derived status), `stage/make_quality_prompts.py` (S3 prompts),
`stage/package-layout.md`. `driver.py`/`run.sh` are deliberately **not** written yet: they are a copy
of `window4`'s pair loop plus this plan's series, and writing them before B1/B2 close invites early
arming. **Not claimed here:** any throughput, quality, deployment or hardware equivalence —
everything about the candidate is a pin, a byte count, host-derivation arithmetic, or a synthetic
prescreen number labelled as such.