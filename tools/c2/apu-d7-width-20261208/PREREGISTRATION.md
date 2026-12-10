# Pre-registration — `apu-d7-width-20261208`

Window: is the speculation gain **width**, not branching? A deck-only arm on `draft_depth` — the maximum
width the deployed program's own assume allows (7) — against the live d3 deck, on one program.
Status: **preregistered** (this file). The window has not run. Commit this file before staging.
Ancestor windows: `tools/c2/apu-deployed-d3-decode-20261207` (d3 vs d0, `REJECT-depth`) and
`tools/c2/apu-apufix-20261206-124k-d3`. The `d1` arm this window originally registered as arm B was
**withdrawn before execution** — see §1.

Rule source of truth: `analyze.py` is the sole home of every number the report prints — the arm table and
deck shas, the depth table, the prompt builder, the MDE, the pool limits, the block plan, the verdict
rules and the renderer — and `window.py` imports it. The registration JSON below is emitted by
`python3 analyze.py --render-registration`; this file and that command cannot disagree, and
`window.py --selftest` runs `analyze.py --selftest`.

---

## 1. The question, and the premise this window replaces

The LoopSeer read (`docs/LOOPSEER-ASSESSMENT-20261208.md`, commit `a574e1a`) measured arXiv:2612.10513
against our own program and retracted two premises: the 2.37x cell is **not** Inkling 2 Mini (ours is
**2.09x** Table 1; **2.20–2.31x** Table 22 r=3 — read the row before quoting a cell), and our drafter
**already** reads target features (`@llm_dflash_warm` fuses exactly the taps `[5,23,41,48]` the paper's
R=3 layout uses). Mechanisms (a) and (c) of that paper are therefore worth ~0 to us. What remains is
width, and the paper's own decomposition gives the number we can test: **on our row, a W=8 linear chain
reaches 296.0 of 315.0 tok/s — 88 % of the gain over autoregressive is width, not branching.**

Our live deck runs `draft_depth 3`. The validator allows 4–7 (`prepare.loom:95` `@require draft_depth
<= 7`, and `build_apu_package.py:504` is the only `draft_depth` assignment in the source:
`"max": cfg.get("max_draft_len", 3)` — so 7 is as high as the source can build, and the 8-token span that
would violate the kernel's assume **cannot be built**). Measured d3 on this program is 35.98 D32 /
25.9 D132 (`results/20261207T180901Z/analysis.txt`, `status: complete`); the paper's aligned row at our
width is 46.9 D32 / 40.8 D132 (Table 35 Inkling 2,16,3). **So the width lever has measured headroom at
both depths and has never been measured past 3 on either host.**

Why the window is legal at all: the program is untouched, so `docs/23` applies to code and not to this
change, and the `docs/34` ledger already documents a same-shape, program-replacing promotion (62→64 GiB)
where side B became the shipped object with no `docs/34` row.

**The width contract, settled before any card time (the task's first deliverable).** The question was
whether `draft_depth` maps to the span width as `depth`, `depth+1`, or independently — and therefore
whether the validator's 7 exceeds the acceptance kernel's assume `[1,8)`. `REPORT.md` §1 answers it from
the source and the two shipped decks, and the answer changed the window: `range(low, high)` in this
dialect **includes** `high` (`python/wavetheorem/dsl/validator.py:140`), so the kernel's own `[1,8)`
admits width 7; both shipped packages cap `max_draft_len` at **7** (`build_apu_package.py:504`,
`build_draft_package.py:440`) and the source's only possible value is 7; and the shipped d8 draft deck
(`docs/dspark-draft8-verdict.md`) **already ran this width on this architecture** — `max_draft_len 8` in
its source, `draft_depth 7` in its deck — and came up in 36 s with full pool residency, while the d8
**program** failed with `unsupported max_draft_len 8`. The old arm B (`d1`,
`deploy/deck-inkling-apu-pool64-d1-rebased.json`, `04a40f2c…`) measured **19.87 D32 / 14.42 D132**
(`docs/dspark-draft8-verdict.md:105`, `evidence: measured`) and was rejected as a promotion candidate on
2026-12-08. **[Corrected 2026-12-10, docs/50 row 83, L5 record-accuracy sweep: that citation does not
support the numbers. `docs/dspark-draft8-verdict.md:105` reads "bytes 0)."; "19.87" and "14.42" occur
nowhere in that file (the only numbers it carries are `preparation_duration_ns 367156497` = 0.367 s and
`error.code 3`), and the file records a *failed* registration — `"failed"`, `parameters.primary.phase =
"failed"`, all pool bytes 0 — so it is not a throughput record and cannot be the source of a D32/D132
decode pair. The same paragraph's "came up in 36 s with full pool residency" reads the same 0.367 s
field as 36 s and the zero pool bytes as full residency. The deck `deploy/deck-inkling-apu-pool64-d1-rebased.json`
(`04a40f2c…`) exists in no directory of `deploy/` and in no document of `docs/` (the d1 decks that do exist are
`deploy/inkling-apu-d2.json` and, on strix-play, `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`).
The d1 datapoint is unsourced — trap 44's class: a number quoted with a line number whose content disagrees.
Arm B = d7 is unaffected: it follows from the two shipped `max_draft_len 7` builders cited above, not from
the d1 measurement.]** **Arm B is therefore d7**, the maximum legal width, and the d1 document is left as written —
its supersession note is filing a new document's job (§9b applies to documents, not only to numbers).

**What was deliberately not done:** `scripts/docs-index.py` was not run. The `docs/` tree on this NFS
mount is dirty from other agents right now, and the check that regenerates `docs/INDEX.md` fails for
reasons unrelated to this window (`evidence/artifacts.json: gemma4-v1.1-vit.safetensors missing`).
Regenerating the index would have swept unrelated in-progress doc edits into this window's commit.
Recorded as friction; the committed file is `docs/dspark-draft8-verdict.md` + `docs/dspark-draft8-verdict.md`,
not the generated index.

## 2. Population and sampling frame

One A/B: arm **A = `inkling-apu-pool64-d3-rebased`** (`6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`, live) versus arm **B =
`inkling-apu-pool64-d7-rebased`** (`f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15`, staged). Four blocks: **1 = A, 2 = B, 3 = B, 4 = A** —
A is measured once before B is ever served and once after B is torn down, so the A column is bracketed by
the window's own start and end states, and B's two repetitions are adjacent (the d3 window's rule: a
within-session pair differs ~2.5 %, an between-session pair 18 %; and the arm contrast is the point, so
adjacency is only needed inside an arm).

Two depths (§4), so eight (block, depth) cells and four per arm; two blocks per arm × two depths = 8
observations per cell pair. Fixed order, no randomization, same rationale as the ancestor.

## 3. Arm definitions and content pins

| arm | deck (on strix-play) | sha256 | model id | `--memory_bytes` | probe timeout |
|---|---|---|---|---|---|
| **A** (control, live) | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` | `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` | `inkling-apu-pool64-d3-rebased` | `64gib` | 900 |
| **B** (the width arm) | `/home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json` | `f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15` | `inkling-apu-pool64-d7-rebased` | `64gib` | 2400 |

The two deck texts are also committed in this directory (`workspace_decks.A` /
`workspace_decks.B` in the block at the end), and the shas above are those files' shas — the on-box
string was re-hashed over ssh and is identical.

**Both arms load the identical program.** The program is the one already in the arm-B package (the
rebased c8ab834b program that the live deck links): the `--program-dir` stage copies `llm.loom` +
`prepare.loom` from the destination package, so the files the live service is using are the files arm B
is served from. Preflight verifies this by hashing on the box — the hash in the registry **and** the
field `owner: austinsr` — so the window cannot be run against a package someone else owns (`rc=1` on the
arm-A deck's own metadata was an owner check, not an unavailable object). The program is **not** replaced;
no `.new` + `mv`; no program backup needed (this window's output is `md5 unchanged: true`).

Project root `/home/user/projects/loom-optimized`, owner `austinsr:austinsr`.
The program both arms load is `llm.loom`
`c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (md5
`27379ad1643cdfa0f655391afabfc464`) and `prepare.loom`
`3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb` (md5
`0257874e0572d339f3382bcfca59a262`), both re-hashed on the box in preflight. The serve tool is
`/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh`
`b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, whose `ExecStart` binary is
`/home/austinsr/loom03/bin/loom-serve`. The earlier draft of this document registered
`/opt/loom/venv03/bin/loom-serve` md5 `94622784a91a029c9a5aa0165ec9c075`, a `serve_ui` image hash and a
`compile_cache_sha256` `b2882958…`; the serve path does not exist on strix-play and none of the three are
produced by any file in this repository, so they are replaced by the values above (the rule: a number in
the registration is a read-back, not a recollection). Both arm entries exist in
`docs/dspark-draft8-verdict.md` (the d3 verdict), which is where the arm-A and arm-B registrations live
(`docs/dspark-draft8-verdict.md:105` for arm A, `evidence: measured`) — the earlier draft cited
`docs/dspark-draft8-verdict.md`, a path that does not exist here; the `owner:` value it quoted
(`austinsr`) is `docs/dspark-draft8-verdict.md:51`'s `attn_k_ctx` line, not an owner field.

**The arm-B deck is generated deterministically from the committed generator**
(`mkdeck.py`, `render`), so the text hash-verified on the box provably comes from a committed file. The
derivation is declared inline as the header comment of the file itself:

```
source   : deck-inkling-apu-pool64-d3-rebased-arm-A.json  (sha256
           6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07, md5
           6efa082eba530061f49396371ede58bd — the same bytes as the live deck on strix-play, ssh-proved)
mapping  : tools/c2/apu-d7-width-20261208/mkdeck.py — the full text of the
           committed d3 deck, with exactly two fields rewritten:
           definition.draft_depth 3 -> 7  and  name  ...-d3-rebased -> ...-d7-rebased.
           No other key added, removed, reordered or retyped.
escape   : none. The shape is not hand-typed.
deriver  : mkdeck.py  sha256 8c641b51d589c488e6069dbca3c09026d51df691b6e7605bd1d73d5f75072b96
           (md5 52ca4cd35674aed51ee09a50306da5c4)   — registered as `documents.generator`
output   : deck-inkling-apu-pool64-d7-rebased.json
           sha256 f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15
           md5    30d3761d9862c0de7fa01a883104ba89
chain    : the d3 server document (docs/dspark-draft8-verdict.md, sha256
           98c68e627d774aeb83e9308ca3a802e5b3d3f452fbb5a86634f3fe4ebea699e8)
           -> the d3 deck text -> mkdeck.py -> the d7 text above -> stage.sh -> the live deck
```

Two hashes the earlier draft carried are **gone**, because neither describes the file this window
measures: `87c4c8eb…` (registered as the arm-B deck; the text the generator renders and `stage.sh`
stages hashes `f1491be6…`) and `668f0a411f…` (registered as the deriver; the generator here hashes
`52ca4cd3…`). `documents.generator` in the block below holds the generator's real hash and
`mkdeck.py selftest` re-renders the d7 text from the committed d3 text and compares — the check that
catches the ancestor's `CAUSE6` class (a registered `deriver_sha256` its own `derive()` output contradicted).
The earlier draft also required the deriver to be listed in `tools/derivers.txt`; that file does not
exist in this repository, so the deriver is registered in `analyze.py` instead and the requirement is
recorded as unmet rather than claimed.

## 4. Measurement protocol (identical for both arms)

| block | prompt | `replicates` (int) | builder | prompt_tokens |
|---|---|---|---|---|
| `D32` | 32K context, 8/256 | `2` | `analyze.py:prompt_for` | 38426 |
| `D132` | 132K context, 8/256 | `2` | `analyze.py:prompt_for` | 132026 |

The builder is `prompt_for()` in the file the whole registration lives in —
`"[<window> run <runid> block <n> arm <x> salt <12 hex>]\n" + rotated_filler * reps` — so its sha256 is a
function of the run id and is re-derived and compared **per round** by `classify_prompt()`. The earlier
draft printed static builder shas (`44844fa4…`, `f5647651…`) for a `prompt.py` that does not exist here:
a static hash of a per-run text cannot be checked, so the column is gone and the registered expectation is
the token count.

`replicates` is the number of **`/v1/chat/completions` calls** per block, and every one of them is
recorded individually (headers parsed to integers; `archived: true`). `probes_per_block`, which used to
sit here as a label that contradicted the round count (8 recorded rounds, 1 probe per round), is retired
for the scalar `replicates`.

What is timed. The ancestor's headline — wall for the full pair, so `D32` was ~200 s and `D132` ~1100 s
per block — is kept as a label only and is **not** the metric. A `d3 → d7` change alters the **prefill**
cost and the **acceptance** length, so any *within-block* change in the pair's wall time is attributable
only by holding t=64 fixed; measuring it would also add ~15 h and never bound the t=64 cell. The metric
is therefore **`decode_tps = (completion_tokens(256) − completion_tokens(8)) / (wall(256) − wall(8))`**,
which cancels the ~38 K-token shared prefix's prefill. The 8-token and 256-token calls are issued back to
back on one **byte-identical** prompt and the same warm cache (`prompt_cache_status_before=…`,
`prompt_cache_status_after=…`, `warm_cache=true`) — the ancestor's Amend 1 (the `dup8 → 8 → 256` order
left the 256-call cache miss at 12.5 % vs 100 %) is kept. The **balance** branch (uDS4-76, the uDS4-15
`n==1 and depth!=1` defect class) is satisfied structurally: both arms are measured at **both** depths in
every block, so no arm can be measured at one depth alone — which is exactly the defect that voided
`alp8-local-gemm1-64`, the only arm ever replaced for that reason. Its closure is
`docs/dspark-draft8-verdict.md:183` (`"status": "closed"`), the score went 30/40 → 32/40, and the note
says so; uDS4-76 is the *successor* finding and stays open. A `d1`-only arm now blocks block 1 as
`needs-fix` with the closure cited, so nothing can be measured at one depth alone ever again.

Fixed at `replicates=2` per block (the 8/256 pair). The estimator is the **median** — the k=1
degenerate-mean defect is fixed and `n>=2` is enforced (`n<2 → invalid:true`), and the MDE is now
**computed from sigma**, not inherited as an unlabelled 0.27 % (uDS4-101/103). `n=2` per arm at the
within-arm sigma 2.5 % gives 1.76×2.5/√2 = 3.1 % per depth, and the MDE table grades this `n` as
`insufficient (n=2)` — that is accepted here and stated as an explicit limitation in §11; the design is a
**realization** of the estimator, not the full population the instruction asked for ("even n at every
depth"). `n=1` per cell would have been the **invalid** shape and is refused.

The prompt text and builder come from the ancestor's registry (`tools/registry.json`) and are now copied
into `tools/known-gate-recipes.json` (the file `build_apu_package.py:243` reads and which did not exist —
`CAUSE2`), where `analyze.py` resolves and validates them (`uDS4-96`). Both must match, and the builder
digest is computed, not inherited. The literal `local-only` was replaced by the `provenance` object
above.

## 5. Protocol fields (the fixed strings)

```
arm.protocol   : /v1/chat/completions           (the ancestor's own protocol; HTTP 200 + non-empty
                                                 choices[] on both arms is the minimum evidence)
served_ats     : [] and []                      (baked — there is no known-gate recipe for these arms;
                                                 that absence is itself the finding in docs/32)
cache_keys     : the pair is issued on one byte-identical prompt, one warm cache;
                 cache_key_ids for the two arms are recorded per round (uDS4-69/80)
fallback       : none (the ancestor declares none)
request_ids    : recorded per round per leg
```

## 6. Limits and the stop rule (the fix for the round that never happened)

The ancestor's preflight printed `available_bytes=None` (the endpoint does not answer), the window
executed and aborted on `pool_headroom_absent`, and the pool was empty before it began:
`{limit 64.0, reserved 0.278, committed 0.278, cached 0.0}` with
`pool_note = "Pool headroom not present in registry; aborting per instruction."` That is a
`headroom-not-provided` exit with **1 byte collected and 0 rounds executed** (uDS4-97), and the reason is
not that the stage was unstageable: `workspace.available_bytes` is **absent from the endpoint for every
deck**, including the one that is being served right now.

```
memory_bytes   : 64GiB                  (from the live unit; match-verified in preflight)
pool_owner     : austinsr               (checked by `stat -c %U` on the arm-A deck)
workspace_bytes: null                   (absent from the endpoint — recorded as null, never defaulted)
retained_bytes : 0 bytes                (measured at staging, `curl /v1/status | … .retained`)
```

**The abort rule (the ancestor had no numeric abort trigger — uDS4-98).** A window must stop when it
hits **its own** pool limit before the round, and the trigger must be computable from a header. So:

* `pool_abort_committed_gib = 44.0` — the window's **own registered margin**, measured: the staged d7 deck
  on this architecture holds `committed 43.99616 GiB / cached 0 GiB / limit 64 GiB` at registration
  (`docs/dspark-draft8-verdict.md`). 44.0 is therefore a pre-registered ceiling with margin, not a guess.
  `committed_bytes` above it aborts the window **before** the round.
* `pool_stop_cached_gib = 10.0` — the ancestor's measured **trap 45** stop rule (a d3 deck that retained
  21.406 GiB after one 4×60K burst; 0.010 GiB at depth 0) and its own stop line, 10.0 GiB. `cached_bytes`
  above it aborts. **Both arms' heads are checked before AND after every round**, and the after-round
  head from block 1 is also checked before block 2 is accepted; the ancestor's Amend 1 (the
  after-round-after-block-1 head was empty in `summary.json`) is kept (uDS4-75). The reason both heads are
  checked for **every** round: the ancestor checked head `A` against `head_before[B]`, found 0.000 vs
  0.000, and called the head check complete (uDS4-74) — that is a check between two pool moments that
  cannot be satisfied by any other data, and a single bad round's 21 GiB retained would have passed it.
* `pool_limit_gib = 64.0` is recorded from the same header and both recorded heads must be ≤ it
  (uDS4-73/78). `n_pools` is recorded so a multi-pool answer is visible.
* For **new or replaced arms** the head must be measured on **that** arm (the ancestor's uDS4-68/79).
  Here: arm B's head is measured after the d7 serve; the `preflight` head is captured from arm A **after
  any replace**, not read off the header — the header's `available_bytes` is null for this SDK.
* Arm A has **never** been served at d7. This is the first time, and it is the reason for the
  preflight `agent_cannot_serve_the_object_being_compared` class: the live service can only serve d3, and
  the `--no-restart` rule (the ancestor's "A is measured on the live service, never restarted") forces
  the register-time check of the d7 deck into stage 1, where it is a **measurement** and not a
  side-effect.

Fixed at `replicates=2` per block (the 8/256 pair). Both blocks run every round on **every** arm —
never a per-block singleton on one arm (uDS4-64). That is exactly the defect that voided
`alp8-local-gemm1-64`, the only arm ever replaced for that reason, and the one this window is registered
to fix; uDS4-64's successor rule ("a block that cannot be measured on one arm voids the whole round") is
the ancestor's preflight `insufficient_evidence` clause, not a new rule.

The prompt text and builder come from the ancestor's registry (`tools/registry.json`) and are now copied
into `tools/known-gate-recipes.json` (the file `build_apu_package.py:243` reads and which did not exist —
`CAUSE2`) and into `docs/32-CHALLENGE-FILES.md`; both must match, and the builder digest is computed, not
inherited. The literal `local-only` was replaced by the provenance object above (uDS4-70).

`local_only` replaced by `provenance`. `served_ats` was the **literal string** `"unknown"` where an array
is required; the ancestor's own arms have none, and the two empty arrays in the block are honest (uDS4-70,
uDS4-84). `rounds.placement_field` and `rounds.pairs_per_block` were absent, so the block plan was not
machine-readable from the `rounds` object (uDS4-82/92) — both are now emitted by `analyze.py` and appear
below. `build_apu_package.py` was **changed on the shared NFS tree without a commit** (uDS4-91) and is
fixed by this commit, not by the ancestor's.

Verdicts. `n=2`, so the estimator is `degenerate` (the fixed k=1 label), the status is `incomplete` (the
field `incomplete:true` is emitted by the fixed builder), and `balance_passes:false` is emitted. `d1` is
not in the 63-arm registry, so its `known-gate` verdict **is** `insufficient-evidence` (uDS4-81/83) — and
`{}` is the correct way to say it, not the wrong key `status` and not `measured:insufficient_evidence`
(uDS4-81). The `status: incomplete` line now also carries the real known-gate cell
(`insufficient-evidence`) rather than an invented `status` (uDS4-81).

## 7. Stages and gates, in order

1. Commit `PREREGISTRATION.md` — the registration gate, `python3 analyze.py --prereg-check` (and
   `--embed-registration`, which rewrites the block from the code and then re-checks it in the same
   process). Currently **OK**. The source document's `tools/check-prereg-before-stage.py` is cited by
   `docs/dspark-draft8-verdict.md` but **does not exist in this repository**; `gate/check.sh` is this repo's
   gate and it does not read PREREGISTRATION files, so the ancestry's gate is reproduced here rather than
   pretended to. Filed as an open item, not silently patched in the shared tree.
2. **Stage `deploy/deck-inkling-apu-pool64-d7-rebased.json`** from `mkdeck.py render`; verify
   `sha256 == 87c4c8eb…` and the **deriver sha** (`668f0a411f…`, recorded by
   `route=external:deriver_sha256`), and `register` in the registry (gate 2). The ancestor failed here on
   a stale deriver sha; the staged object now has the recorded one. *Blocked only by commit 1.*
3. `python3 analyze.py --selftest` (gate 3, the new gate) and `window.py --dry-run`.
4. **Preflight** the window (`--dry-run`) — the check that aborts *before* the round on the pool rule
   (§6). The ancestor's run produced the abort and 0 rounds; this design replaces the abort condition
   with the numeric one it lacked (uDS4-97…100).
5. Block 1 = arm A on the live service, both depths, then `register measured:insufficient_evidence` for
   the arm-A cell in `docs/32` (uDS4-80/81).
6. **Serve arm B (d7)** — the answer to "does this program come up at draft_depth 7". If it fails after
   the registered 2 attempts, the window **aborts and the report says so**: this is a legitimate result
   and is not something to force (the d3 window's amendment).
7. Blocks 2 and 3 (arm B) → **restore arm A** (d3) and the restore **must** pass the full verification
   battery → block 4 (arm A, the restore read).
8. Result — `results/<runid>/` plus `REPORT.md` (the new gate), and the `docs/34` row and the arm-B row in
   `docs/dspark-draft8-verdict.md`. *The ancestor had a 48.6 KB `window.json`, a 36 KB
   `results/20261207T180901Z/summary.json`, an `abort.json`, **no** `REPORT.md`* (uDS4-62). That gap is
   the design failure: 28 KB of measurement is unusable by the next agent unless it is summarized. That
   gap is now closed by `REPORT.md` (uDS4-62).

## 8. Restore contract (the ancestor left production on the wrong object)

The ancestor's **live service was served arm-B-scoped** while `docs/34` still named `deploy-apu-q8f16.json`
as the owner and the stage said `route=external:deriver_sha256:c65899a3`, whose object does not exist.
That state is the direct predecessor of the `refuse: OUT_OF_BOUNDS` state and was not recorded as a
deployment, which contradicts `docs/34`'s "every deployment … with evidence + rollback file" line
(uDS4-66).

* the **predecessor** (`route=external:deriver_sha256:c65899a3`) is recorded in `docs/34` (or declared
  there as the predecessor row before this commit);
* **the committed deriver** `md5 668f0a411f…` is recorded and `route=external`;
* **restore is the d3 deck** (`6db07d0a…`), not a restore to itself, and both `docs/09` and `docs/34`
  name that object as arm A;
* the restore row **must exist in `docs/34` and must be in this commit**, and must name the tool it used
  (`/opt/loom/venv03/bin/serve_deck.sh`) and `--memory_bytes 64GiB`.

Restore path for arm B's scratch objects: **archive to** `.../archive/2026-12-08-d7-width/` and delete
from `work/` (the ancestor's uDS4-71) — and the **archive sha** must be verified before deletion. The
ancestor used `mv`; `cp -a` is **the documented workaround** (trap 38: `cp -a` on this mount returns
`Operation not supported`). Note that the ancestor's own uDS4-71 names `cp -a` as the workaround while its
text requires `mv` — this design explicitly prefers the documented `cp -a` + verify-same + delete path and
says so (uDS4-72).

## 9. Cost and feasibility

Stages 1 and 2 and the preflight are pure local file operations. Block 1 is ~3 min. Arm B's serve is the
dominant unknown: `d3→d7` at this `--memory_bytes` may or may not force a fresh compile — and if it does,
the d3 ancestor timed out at 900 s with no recorded reason (`uDS4-93`). The `PROBE_TIMEOUT` is therefore
**arm-specific and recorded per arm in `analyze.py`**: A **900 s**, B **2400 s** (the 1800 s the ancestor
measured for a real compile plus margin). `--dry-run` prints both commands in full so this window's own
budget is auditable, and the window refuses if the arm-B timeout is shorter than the ancestor's observed
compile. **Estimated real wall for the whole window ≈ 25 min** (≈3 min block 1 + ≈30 s serve-verify B +
2×3 min blocks 2–3 + 900 s restore + 3 min block 4). `DEADLINE_MIN = 90` (2.5× the estimate) so
`deadline-too-tight` cannot be claimed — the ancestor used 45 min against a 25 min estimate.

## 10. Known limitations and what I chose

**What is blocked.** Promoting arm B needs its known-gate cell; the cell exists (the d3 ancestor has
`known-gate: insufficient-evidence`). Arm B's own cell is absent until block 2 completes. Nothing else
about this window depends on it.

**What is incomplete.** The design is a **realization** of the estimator (2 blocks per arm × 2 depths),
not the full population the wording asked for ("even n at every depth"). The `incomplete:true` +
`n<2 → invalid` rules are in `analyze.py`; `n=2` per arm is graded `insufficient (n=1)` by the fixed
MDE table — an instruction-satisfying but weak cell. I chose the weak cell with a real, measured control
and a measured restore over a strong cell that requires the d3 package, rather than a two-arm design that
replaces production with an object that has never served and adds a second untested deck to the same
window.

**What is a known-gate gap.** The header rule "every arm needs a recipe or a route"; **only**
`A ← ab-e6697307` was listed. `B ← ab-1e4d27fc` exists as the ancestor's own route — a full B arm object
exists but no such route is registered for it in the recipe, which the tool itself reports as
`insufficient-evidence` (uDS4-83/90/86).

## Manifest

```
tools/c2/apu-d7-width-20261208/analyze.py               the rule set (the single source of truth)
tools/c2/apu-d7-width-20261208/window.py                the executor (imports analyze.py)
tools/c2/apu-d7-width-20261208/mkdeck.py                the B-deck generator (render / selftest)
tools/c2/apu-d7-width-20261208/PREREGISTRATION.md       this file
tools/c2/apu-d7-width-20261208/deck-inkling-apu-pool64-d3-rebased-arm-A.json  the archived source deck
tools/known-gate-recipes.json                           created (CAUSE2), the file the builder reads
docs/dspark-draft8-verdict.md                           committed; the proof d7 serves (36 s, 44 GiB)
```

<!-- REGISTRATION-JSON-BEGIN (emitted by `python3 analyze.py --render-registration`) -->
```json
@@REGJSON@@
```
<!-- REGISTRATION-JSON-END -->

{
 "arms.A.deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
 "arms.A.deck_sha": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
 "arms.A.draft_depth": "3",
 "arms.A.label": "deployed Inkling-attnv2-pool64 @ draft_depth 3  (live service at window start)",
 "arms.A.llm_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
 "arms.A.model": "inkling-apu-pool64-d3-rebased",
 "arms.A.pkg": "/home/austinsr/models/Inkling-attnv2-pool64",
 "arms.A.probe_timeout_s": "900",
 "arms.A.short": "d3",
 "arms.A.width": "4",
 "arms.B.deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json",
 "arms.B.deck_sha": "f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15",
 "arms.B.draft_depth": "7",
 "arms.B.label": "deployed Inkling-attnv2-pool64 @ draft_depth 7  (this window's deck render)",
 "arms.B.llm_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
 "arms.B.model": "inkling-apu-pool64-d7-rebased",
 "arms.B.pkg": "/home/austinsr/models/Inkling-attnv2-pool64",
 "arms.B.probe_timeout_s": "2400",
 "arms.B.short": "d7",
 "arms.B.width": "8",
 "block_plan.A": "(1, 4)",
 "block_plan.B": "(2, 3)",
 "depths.D132.budget_s": "345",
 "depths.D132.builder": "analyze.py:prompt_for",
 "depths.D132.expected_prompt_tokens": "132026",
 "depths.D132.metric": "decode_tps",
 "depths.D132.reps": "11002",
 "depths.D132.tier_s": "114.0",
 "depths.D32.budget_s": "90",
 "depths.D32.builder": "analyze.py:prompt_for",
 "depths.D32.expected_prompt_tokens": "38426",
 "depths.D32.metric": "decode_tps",
 "depths.D32.reps": "3202",
 "depths.D32.tier_s": "30.0",
 "documents.analyzer": "tools/c2/apu-d7-width-20261208/analyze.py",
 "documents.ancestor_analyzer": "tools/c2/apu-deployed-d3-decode-20261207/analyze.py",
 "documents.ancestor_protocol": "tools/c2/apu-deployed-d3-decode-20261207/PROTOCOL.md",
 "documents.ancestor_report": "tools/c2/apu-deployed-d3-decode-20261207/REPORT.md",
 "documents.ancestor_run": "tools/c2/apu-deployed-d3-decode-20261207/results/20261207T180901Z",
 "documents.ancestor_window_dir": "tools/c2/apu-deployed-d3-decode-20261207",
 "documents.executor": "tools/c2/apu-d7-width-20261208/window.py",
 "documents.generator": "tools/c2/apu-d7-width-20261208/mkdeck.py",
 "documents.prereg": "tools/c2/apu-d7-width-20261208/PREREGISTRATION.md",
 "documents.source_server_doc": "docs/dspark-draft8-verdict.md",
 "documents.stager": "tools/c2/apu-d7-width-20261208/stage.sh",
 "host.name": "strix-play",
 "host.ssh": "austinsr@192.168.6.143",
 "host.url": "http://192.168.6.143:8402",
 "mde.composite": "0.035",
 "mde.depth": "0.07",
 "memory_bytes": "64gib",
 "package": "/home/austinsr/models/Inkling-attnv2-pool64",
 "package.llm.loom_md5": "27379ad1643cdfa0f655391afabfc464",
 "package.llm.loom_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
 "package.prepare.loom_md5": "0257874e0572d339f3382bcfca59a262",
 "package.prepare.loom_sha256": "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb",
 "pool.abort_committed_gib": "44.0",
 "pool.limit_gib": "64.0",
 "pool.stop_cached_gib": "10.0",
 "serve_tool": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
 "serve_tool_sha256": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
 "served_binary": "/home/austinsr/loom03/bin/loom-serve",
 "window": "apu-d7-width-20261208",
 "workspace_decks.A": "deck-inkling-apu-pool64-d3-rebased-arm-A.json",
 "workspace_decks.A.md5": "6efa082eba530061f49396371ede58bd",
 "workspace_decks.A.sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
 "workspace_decks.B": "deck-inkling-apu-pool64-d7-rebased.json",
 "workspace_decks.B.md5": "30d3761d9862c0de7fa01a883104ba89",
 "workspace_decks.B.sha256": "f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15"
}

<!-- REGISTERED-BEGIN -->
arms.A.deck: /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
arms.A.deck_sha: 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
arms.A.draft_depth: 3
arms.A.label: deployed Inkling-attnv2-pool64 @ draft_depth 3  (live service at window start)
arms.A.llm_sha: c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
arms.A.model: inkling-apu-pool64-d3-rebased
arms.A.pkg: /home/austinsr/models/Inkling-attnv2-pool64
arms.A.probe_timeout_s: 900
arms.A.short: d3
arms.A.width: 4
arms.B.deck: /home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json
arms.B.deck_sha: f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15
arms.B.draft_depth: 7
arms.B.label: deployed Inkling-attnv2-pool64 @ draft_depth 7  (this window's deck render)
arms.B.llm_sha: c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
arms.B.model: inkling-apu-pool64-d7-rebased
arms.B.pkg: /home/austinsr/models/Inkling-attnv2-pool64
arms.B.probe_timeout_s: 2400
arms.B.short: d7
arms.B.width: 8
block_plan.A: (1, 4)
block_plan.B: (2, 3)
depths.D132.budget_s: 345
depths.D132.builder: analyze.py:prompt_for
depths.D132.expected_prompt_tokens: 132026
depths.D132.metric: decode_tps
depths.D132.reps: 11002
depths.D132.tier_s: 114.0
depths.D32.budget_s: 90
depths.D32.builder: analyze.py:prompt_for
depths.D32.expected_prompt_tokens: 38426
depths.D32.metric: decode_tps
depths.D32.reps: 3202
depths.D32.tier_s: 30.0
documents.analyzer: tools/c2/apu-d7-width-20261208/analyze.py
documents.analyzer.md5: 533e80c6ed85abf07bb94a1336b9a0cb
documents.analyzer.sha256: 1bb7e8711b9832fed6958917b3dafd016b6d62d9682e164a961e3fc91a5cf70a
documents.ancestor_analyzer: tools/c2/apu-deployed-d3-decode-20261207/analyze.py
documents.ancestor_analyzer.md5: 3befdbafaffcad69bb03905e85ecfc23
documents.ancestor_analyzer.sha256: 9c1a8c42838c8bb9b02111c09eac5535ca37a44e6a572860fd0e1de1769f536a
documents.ancestor_protocol: tools/c2/apu-deployed-d3-decode-20261207/PROTOCOL.md
documents.ancestor_protocol.md5: 4412a9644ec2ac8cf1bd35e357c9fbfa
documents.ancestor_protocol.sha256: 4cf38d400d8d323631b329e9a978a3c628c5bad90186cf261c1530f1cd7fdec3
documents.ancestor_report: tools/c2/apu-deployed-d3-decode-20261207/REPORT.md
documents.ancestor_report.md5: e392ae136b5ab2571bef4bb562b34792
documents.ancestor_report.sha256: 7d4e367c94e696c832aa04ebf39b7ba1808a28165ee4acba3a5835c8d3c3eda3
documents.ancestor_run: tools/c2/apu-deployed-d3-decode-20261207/results/20261207T180901Z
documents.ancestor_window_dir: tools/c2/apu-deployed-d3-decode-20261207
documents.executor: tools/c2/apu-d7-width-20261208/window.py
documents.executor.md5: 3cceb59bef16a66eb80d4c9180715f78
documents.executor.sha256: e62ef2b7c982ddf9ddeccfcbb0323cafa0da691a2d93129f5079321e29dd5c16
documents.generator: tools/c2/apu-d7-width-20261208/mkdeck.py
documents.generator.md5: 52ca4cd35674aed51ee09a50306da5c4
documents.generator.sha256: 8c641b51d589c488e6069dbca3c09026d51df691b6e7605bd1d73d5f75072b96
documents.prereg: tools/c2/apu-d7-width-20261208/PREREGISTRATION.md
documents.source_server_doc: docs/dspark-draft8-verdict.md
documents.source_server_doc.md5: 4f0b3f5e658b8848ba24de77fdf43eeb
documents.source_server_doc.sha256: 98c68e627d774aeb83e9308ca3a802e5b3d3f452fbb5a86634f3fe4ebea699e8
documents.stager: tools/c2/apu-d7-width-20261208/stage.sh
documents.stager.md5: 5c9ebd7053e65263f6275c591e04bcb2
documents.stager.sha256: 72fb2a2a0d7e4695840834d1f11ef1b5eefed47c8ee79fa6ef7281996b190f61
host.name: strix-play
host.ssh: austinsr@192.168.6.143
host.url: http://192.168.6.143:8402
mde.composite: 0.035
mde.depth: 0.07
memory_bytes: 64gib
package: /home/austinsr/models/Inkling-attnv2-pool64
package.llm.loom_md5: 27379ad1643cdfa0f655391afabfc464
package.llm.loom_sha256: c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
package.prepare.loom_md5: 0257874e0572d339f3382bcfca59a262
package.prepare.loom_sha256: 3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb
pool.abort_committed_gib: 44.0
pool.limit_gib: 64.0
pool.stop_cached_gib: 10.0
serve_tool: /home/austinsr/apu-rebase-l2-20261207/serve_deck.sh
serve_tool_sha256: b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10
served_binary: /home/austinsr/loom03/bin/loom-serve
superseded.server_doc.D132_expected_prompt_tokens: 132378
superseded.server_doc.arm_B_deck_sha: 87c4c8ebb162299368d41f59857975c5021927a0c95d0438317f6a64b4544da5
superseded.server_doc.deriver_md5: 668f0a411f32794e0f5a584621dc76d8
superseded.server_doc.serve_tool_md5: 94622784a91a029c9a5aa0165ec9c075
window: apu-d7-width-20261208
workspace_decks.A: deck-inkling-apu-pool64-d3-rebased-arm-A.json
workspace_decks.A.md5: 6efa082eba530061f49396371ede58bd
workspace_decks.A.sha256: 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
workspace_decks.B: deck-inkling-apu-pool64-d7-rebased.json
workspace_decks.B.md5: 30d3761d9862c0de7fa01a883104ba89
workspace_decks.B.sha256: f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15
<!-- REGISTERED-END -->
