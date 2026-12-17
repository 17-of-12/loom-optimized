# REPORT — Lane W22-A (implement-qwen4): exact-depth determinism bisect + EXP-1 rows=1

Date: 2026-12-17 (UTC 2026-12-16T23:02–23:20Z). Card: casper GPU 1 only; production identity
held throughout (`534f6e73…`, `7581042b…`, `7c5804bf…`/`4aa49897…`). Claims `tested`, one window
per arm; records + verdict JSON under `records/`.

## Pre-registration

`PLAN.md` frozen before staging and before the first round (mtime 23:00:28Z vs first round
23:03:16Z; only pre-file measurements are the instrument facts in PLAN §2). Window 1 = rows=4
exact-depth scan, production deck as-is (1024/1025/512 N=6; 640/768/896/1020/1026 N=4 with skip
guards); window 2 = EXP-1 rows=1 arms (1025 N=6, 4097 N=4, 1024 N=4) via a temp drop-in pointing
at a NEW rows=1 deck file (`41ee65fe…`, exactly two fields changed: `rows 4→1`, `max_sessions
4→1`; live deck never written). Decision rules, power notes, stop reasons: PLAN §3–§8.

**Exact-depth method (replaces W21-A's ±2 probe search):** cut each salted base prompt
(`prompts_base.json 9beebe04…`) to `ids[:D−15]` with tokenizer `a45fdc4e…` (byte-identical to the
package `tokenizer.json`, verified on casper), decode, assert re-encode round-trip == ids (4/4
prompts, all 9 depths), sha-pin. The constant **+15 chat-template overhead** was measured at two
scales pre-window (`/tokenize("hello world")=2` vs `usage=17`; `/tokenize(prompt[0])=33,375` vs
W21-A's 33,390). Per prompt, before rounds: `/tokenize == D−15` **and** a 1-token chat probe with
`usage.prompt_tokens == D`, accepted only on `==` — 9 depths × 4 prompts, all exact
(`records/casper-records/cutverify-*.json`). Rounds gated `--pmin D --pmax D`; achieved
`prompt_tokens == D` in all 52 round files (0 mismatches).

## Exact-depth rows=4 scan (window 1: 38/38 rounds, 0 refusals, 685 s)

Cold restart + registration poll per round; 4 sessions × 256 tok; T=0 seed 7; `cached_tokens==0`
gated. Companion table `records/w22a-table-rows4.md` (scan_score crosscheck `agree=true` at all
8 depths; per-session text-sha cross-check clean):

| depth | N | achieved | distinct FP | repertoire | per-session | verdict |
|---|---|---|---|---|---|---|
| 512 | 6 | 512 | 1 | [6] | 6/6 each | none-observed |
| 640 | 4 | 640 | 1 | [4] | 4/4 each | none-observed |
| 768 | 4 | 768 | 1 | [4] | 4/4 each | none-observed |
| 896 | 4 | 896 | 1 | [4] | 4/4 each | none-observed |
| 1020 | 4 | 1020 | 1 | [4] | 4/4 each | none-observed |
| **1024** | 6 | 1024 | **1** | [6] | 6/6 each | **none-observed** |
| **1025** | 6 | 1025 | **4** | [2,2,1,1] | [5,1],[5,1],[4,2],[4,2] | **nondeterministic-observed** |
| 1026 | 4 | 1026 | 3 | [2,1,1] | [3,1],[3,1],[4],[2,2] | nondeterministic-observed |

**The boundary is exactly 1024/1025.** W21-A's bracket (510, 1026] collapses to the exact
integer pair; hypothesis H (boundary at the rows=4 epoch + window integer) is supported at the
pair W21-A never hit. Power: 1024 `none-observed` at N=6 ≈ 99.997% (PLAN §4); 1025
nondeterminism is direct (4 distinct FPs); 1026 replicates W21-A (nondet both; 3 vs 4 distinct
is repertoire sampling). The 1025 fanout is biased ([5,1]-style per session), fitting W21-B's
small-perturbation-plus-tie-flip signature.

## EXP-1 rows=1 (window 2: 14/14 rounds, 0 refusals)

rows=1 deck served via temp drop-in (`01a1dba6…`, sha-verified; program anti-tamper re-checked;
needle `17 x 23 → 391` on the rows=1 deck); same cut files as window 1 at 1024/1025.

| depth | N | achieved | distinct FP | pairwise | verdict | role |
|---|---|---|---|---|---|---|
| 1024 | 4 | 1024 | 1 | 6/6 = 100% | none-observed | neg control: 1 epoch, no slide |
| **1025** | 6 | 1025 | **1** | 15/15 = 100% | **none-observed** | **decider: 1 epoch (budget 4096), window slid** |
| **4097** | 4 | 4097 | **1** | 6/6 = 100% | **none-observed** | pos control: **crosses** the single 4096 epoch |

**Verdict (PLAN §4 rule):** rows=1@1025 deterministic ⇒ **H2 (window/ring addressing) refuted as
sufficient** — window-slide alone does not produce the fanout. rows=1@4097 deterministic ⇒ **H1
(multi-epoch prefill-state assembly) refuted as sufficient** — a single-row deck crossing its
4096 epoch stays deterministic in 4 rounds (power ≈ 99.85% under the borrowed W20-A repertoire;
rows=1 repertoire unknown — caveat recorded). **The discriminator is the rows≥2 geometry**: the
minimal nondeterministic configuration is multiple active rows AND per-row depth beyond the
per-row epoch budget (1024 = 4096/4). Not separated here: "multi-row epoch split/assembly" vs
"4-concurrent-row interaction" (the arms change both together); pre-registered follow-ups in the
verdict: rows=4 @ nsess=1 depth 1025; rows=2 @ 2049-vs-2048; W21-B EXP-2 logit hashing.

**Cross-window forensics (strong):** at 1024 the rows=1 text == the rows=4 text (single sha
each). At 1025 the rows=1 deterministic text (`4628e9541f1a61af…`) appears **nowhere** in the
rows=4@1025 repertoire (24 texts; families [5,5,4,4,2,2,1,1]) nor in any of W21-A's 120 session
texts (144 texts scanned in total): the rows=4@1025 compute does not tie-break around the rows=1
answer; it produces a different output family. Sample caveat: absence from 144 observed texts is
not proof of absence from the rows=4 support.

## Restore

Window 1: verify-only. Window 2: drop-in restored byte-identical from the sha-verified backup;
live deck `7581042b…` never written (rows1 deck left at its new path, unreferenced); program
never written. **Driver defect (recorded, fail-closed):** the as-run driver called
`$W/w20d-restore-verify.sh` but the script was staged under `$W/stage/` — rc=127 at the final
verify step only, after the restore, `poll_reg`, `verify_prod` and `pins-after.txt` had passed;
`STOP_REASON` reads `RESTORE_VERIFY_FAILED` but the restore succeeded. End state verified twice:
pinned `w20d-restore-verify.sh` (`b8a4e2a2…`) re-run from its staged path → **VERIFY_FAILS=0**
(six pins + live deck + both drop-ins + ddir contents + no stray `.new` + unit active +
registration ready + needle 391; `records/restore-verify-w20d-rerun.txt`), and an independent
venus read-back (`records/venus-readback.txt`): all nine shas == production, unit active, qwen35
inactive, registration ready. GPU-1 page faults 85 == W17-A baseline. Reuse fix:
`bash "$STAGE/w20d-restore-verify.sh"`; as-run driver kept (`bin/w22a-driver.sh`, `d53364d8…`);
no git commit (lane dir untracked).

## Friction

**Unclear directions:** none — the task, PLAN and prior records named every path and pin.

**Surprising defaults:** (1) rows=1@4097 deterministic — the epoch model (W19-C `packing.c:15`)
predicted epoch-crossing to be the mechanism and a single-row epoch crossing is the cleanest test
of it; that it is deterministic is the most informative negative in the record. (2) The
chat-template overhead (+15) is constant across a 17,000× depth range, which made exact cuts
cheap; nothing in the serving docs states it. (3) `w6a_workload.py` refuses a 4-prompt file under
`--nsess 1` (PROMPTS_BAD) — correct gating, but it forces per-nsess cut files.

**Missing tooling:** (1) no `/v1/tokenize` (404) while `/tokenize` exists. (2) `scan_score.py`
hard-codes the 4-session shape; rows=1 arms need a generalized analyzer (written:
`bin/w22a_fp_table.py`, `e82ad37c…`). (3) venus had no `tokenizers` (the KL-CAPTURE-NOTES
"/usr/bin/python3" line describes casper's interpreter); a pinned 0.23.3 venv was built — the
PyPI default wheel is a reworked 1.0.0 non-release binding with a different API.

## Pre-existing findings (max 5)

1. W21-A's ±2 probe tolerance is the root cause of the 1026/1027 landings; exact-cut acceptance
   (`==` only) is now the recorded method and removes that error surface.
2. W21-B's H1/H2 ledger entries should be re-read: both survive as *loci* but are refuted as
   *sufficient* causes; the live distinction is rows≥2 geometry (verdict `exp1_verdict`).
3. The rows=1@1025 text being outside the rows=4@1025 repertoire argues the perturbation is in
   the multi-row prefill compute path, not a decode-time tie-flip — sharpening W21-B's EXP-2
   (logit hashing) as the next instrument.
4. The w20d page-fault baseline (85) held; trap-46 CARD_FAULT never came close.
5. The driver verify-path bug is a template copy error from `w21a-depth-driver.sh` (which staged
   the script at `$W/`); lanes reusing this driver must apply the one-line fix.
---

## Correction, 2026-12-17 (added by W26-C consolidation; the text above is unchanged)

The discriminator text — "the minimal nondeterministic configuration is multiple active rows AND
per-row depth beyond the **per-row epoch budget (1024 = 4096/4)**" (this report, EXP-1 verdict
paragraph, and the same sentence in
`records/w22a-exact-verdict-20261217.json` `.exp1_verdict.discriminator`, sha
`6f96a36c4db566f34e57ac2f0c8e97914906787fd1d89595ead3e7516119512d`, left byte-unchanged; see the
correction record beside it) — names a per-row budget mechanism that `packing.c` does not contain:
there is no division by `row_count` in `packing.c` (W24-B §1.2 — the 4096 budget is shared, span 0
filled first). The "1024 = 4096/4" reading is this lane's inheritance of W19-C's epoch framing
(`w19c-prefill-gap/REPORT.md` headline bullet 5 — corrected at source 2026-12-17), not a property
of the packer; W24-B pre-existing finding 1 names it as the origin of the W22-A/W23-A rule.

**Every measurement survives; the mechanism reading is refined.** W25-A re-measured the boundary
with aligned and non-aligned arms and kept all determinism labels of this report and W23-A
(`tools/c2/refbase-20261215/w25a-alignment/records/w25a-alignment-verdict-20261217.json` sha
`f972d5983f1cb018af577001e3b49c802034aa7c267b49a3b29624293973f249`):

- A1 rows=4 depth 1023 (raw sum 4092, t mod 16 = 12): deterministic 6/6 — a non-16 raw sum is
  deterministic inside budget.
- A2 rows=2 depth 2047 (raw sum 4094, t mod 16 = 14): deterministic 6/6.
- A4 rows=4 depth 1028 (raw sum 4112): **nondeterministic** (3 fp families, 3/15 pairwise) with a
  16-aligned primary epoch — alignment does not protect.

Refined rule (W25-A `verdict_on_hypotheses.H_overflow_continuation`, which this record also
reports as `geometry_rule_W23A: SURVIVES all 15 data points`): nondeterministic-observed iff
**nsess == rows ≥ 2 AND nsess·depth > 4096** — a continuation epoch exists; the boundary is the
4096 epoch budget under full occupancy. With nsess == rows this is arithmetically identical to
this report's "depth > 4096/rows", so all 8 observations of W22-A + W23-A stand under it. The
submitted epoch token count is the catalog capacity (power of two), never the raw row sum (W25-B
§3; `records/w25b-contract-matrix-20261217.json` sha
`315d3ef651cb072c4dbbc4a86c994b4dc684803752571234be20b0d06296191b`), and the mod-16 alignment
mechanism proposed later (W24-B §2 C1) is refuted by the same W25-A probes — see the correction
block in `w24b-determinism-boundary/REPORT.md`.

Machine correction record: `records/w22a-exact-verdict-20261217.CORRECTION-20261217.json`.
