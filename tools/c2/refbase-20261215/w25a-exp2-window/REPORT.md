# REPORT — Lane W25-A: alignment probes (Window 1) + EXP-2 logit-hash window (Window 2)

Date: 2026-12-17. Card: casper GPU 1 only (`loom-serve-gfx12`, :8402). Both windows completed;
production restored and verified after each (VERIFY_FAILS=0 + independent venus read-back,
`w25a-alignment/records/venus-readback.txt`, `records/venus-readback.txt`). No git commit.
Every number below is bound to a record in `w25a-alignment/records/` or `records/` (this dir).

## Window 1 — alignment probes (pre-registered: `../w25a-alignment/PLAN.md`)

Protocol: W22-A/W23-A exact cuts (tokenizer `a45fdc4e…`, base `9beebe04…`, ids[:D−15],
round-trip asserted; venv tokenizers 0.23.3 at `w22a-exact-bisect/work/venv`); per-text service
receipts `/tokenize == D−15` and `usage.prompt_tokens == D` — all exact (28/28 rounds at target);
fresh restart per round; T=0 seed 7; 256 tokens; fingerprint = session-sorted
sha256(content+NUL+reason) (`w22a_fp_table.py e82ad37c…`); verdict ≥2 distinct in N =
nondeterministic-observed. Driver `81a50cbf…` (template `w23a-driver.sh 20b9fd69…`), A4 extension
driver `6dd1e9f5…`; window dir `/home/austinsr/w25a-20261217T014817Z`; 405 s + 111 s (A4).

| arm | deck | D | t=nsess·D | t mod16 | nsess | N | distinct FP | verdict | G predicts | C1-A predicts | result vs predictions |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 | rows4 live `7581042b` as-is | 1023 | 4092 | 12 | 4 | 6 | 1 | none-observed | det ✓ | **nondet ✗** | C1-A REFUTED at this cut |
| A2 | rows2 `18c0c02b` (swap, restored) | 2047 | 4094 | 14 | 2 | 6 | 1 | none-observed | det ✓ | **nondet ✗** | C1-A REFUTED at this cut |
| A3a | rows4 as-is | 1024 | 4096 | 0 | 4 | 6 | 1 | none-observed | det ✓ | det ✓ | control as predicted |
| A3b | rows4 as-is | 1023 | 2046 | 14 | 2 | 4 | 1 | none-observed | det ✓ | det ✓ | both readings hit |
| A4† | rows4 as-is | **1028** | **4112** | **0** (c=16) | 4 | 6 | **3** [2,2,2] | **nondeterministic-observed** (pairwise 3/15=20%) | **nondet ✓** | det ✗ | G hit; C1-A and "aligned-continuation-safe" REFUTED |

† A4 appended to PLAN §5 at 01:57Z **after** A1–A3b completed and **before** A4 ran (timestamped
in PLAN.md). Round fps (in order): aeeb9413…, 62a8395a…, 5185aac2…, 62a8395a…, aeeb9413…,
5185aac2… — each family exactly 2×, no temporal ordering.

**Verdict on the C1 lead:** the `multiple_of(t,16)`-contract hypothesis is **refuted as stated**.
Unaligned multi-span epochs *within* the 4096 budget (A1 t=4092, A2 t=4094) are deterministic;
an **aligned** overrun epoch (A4 t=4112, continuation length 16) fans out. The mod-16 pattern of
the earlier observed set {4098, 4100, 4104} was a coincidence of the tested depths (c ∈ {2,4,8}).
The W23-A joint geometry rule survives all 15 data points; with nsess==rows, "depth > 4096/rows"
is arithmetically identical to "nsess·depth > 4096" — i.e. **an epoch-budget overrun (a
continuation epoch exists) under full row occupancy is the boundary**. Known counter-set:
rows1@4097 overruns but rows=1 → det (single-row path differs; W22-A).
Records: `w25a-alignment/records/w25a-alignment-verdict-20261217.json`,
`w25a-fp-table-{a1,a2,a3a,a3b,a4}.json`, `w25a-table-*.md`, `w25a-round-fingerprints.json`.

## Window 2 — EXP-2 logit-hash window (fixed W24-C driver)

Executed per RUN-SHEET-AUDIT §4 with the fixed driver (staged sha `2b8a2357…`, source
`ee134407…`); stage-check re-run this lane before staging: PASS (both negative tests fail
closed). Chain script `497b231e…` (per-phase timeouts 600/1800/6600/6600/11400/1800). Window
dir `/home/austinsr/w23b-20261217T015922Z`; wall 01:59:27→02:02:44Z
= **197 s** (preflight 0 s, install 2 s, arm-a 50 s, arm-b 65 s, arm-c 67 s, restore 13 s), far
inside the ≤90 min budget. **72/72 rows captured** (A 24 = 4×2×3 chunk-rows — the engine chunked
the 1025/1026-id fresh submissions 512/512/1 and 512/512/2 with full `n_ids_sent`; B 32 = 4 reps
× (4 fresh-1024 + 4 cont-1025); C 16 = 4 reps × 4 depths).

Scoring (`w23b-dedupe.py` → `w23b-meta-convert.py` → `w22b-rowdiff.py`, 52 pairs, 80
position-comparisons; outputs `records/w22b-row-dedupe.json`, `records/rowdiff/*.json|txt`,
`records/w25a-rep-pairing.json`):

- **Per-position logit-row sha equality across reps: 100%.** Every one of the 14 cells
  (A-s1, A-s2, B-r{1,2}-s{0..3}, C-d{512,1024,1025,1026}) is bit-identical across the 4 fresh
  restarts. S-sets: all single-session cells |S|=1; B cells |S|=4 = exactly the 4 salted texts
  (per-(session,rep) pairing: 14/14 cells identical — the "4" is text identity, not variation).
- **First differing position: none.** max|Δv| = max|Δx| = 0.0 at all 80 comparisons; ULP histogram
  =0 for all 200,058 columns in every comparison; 0 columns >1 ULP.
- **Margin bound non-vacuous:** capped margins 5.68–6.74, raw 17.79–42.17; rule-4 sound check
  OK 80/80, IMPOSSIBLE 0, literal-zone deviations 0 (no §9.1 deviation note needed).
- **W22-B §4.5 verdicts:** rules 1–3 do not fire (no rep-level variation in any cell, including
  the 1-token-span continuation epoch, t=4); rule 4 instrument PASS; rule 5: zero refusals, zero
  zero-row stops, probe OK on all three arms; rule 6 intra-process control (A s1-vs-s2 at
  512/1024, same process): 4/4 bit-identical, reported separately.
- **Overall (claim class `tested`, scope = captured cells only):** no sub-ULP compute variation
  detected in any captured cell; the KL arm is bit-reproducible at every depth tested.

**Coverage caveat (recorded, not hidden):** no arm captured the known-nondeterministic cell
itself — fresh multi-row *overrun* submissions (rows4/nsess4 fresh depth 1025/1028; the
text-fanout cells of W22-A/W25-A, which under W24-B M1 pack as unequal spans). Arm B's explicit
1024+1 continuation decomposition is a different epoch factorisation and is bit-reproducible.
Whether the fresh >share submission decomposition is the nondet locus is **not_attempted** here;
the direct follow-up is arm D = `w22b-kl-multi.py fresh ids4-1025` (`a17e6ee2…`, already staged)
on deck B, 4 concurrent sessions × 4 reps — one more pkg-kl-B install window.

## Restore

Window 1: drop-in restored byte-identical from sha-verified backup (trap-guarded); A2's rows=2
deck swap touched only the drop-in + the unreferenced deck path. Window 2: driver restore phase
reinstalled all six package files from preflight backups (pin-verified), ddir diff clean,
registration + 8-token completion ok, `w20d-restore-verify.sh b8a4e2a2` → **VERIFY_FAILS=0**
(needle `17x23→391`, completion tokens=50 finish=stop, qwen35 inactive). Independent venus
read-backs (separate ssh, after each window): 9/9 pins == production (`534f6e73 3a111c8a
ebe653e0 a390abcf 5133094f 00c66e64 / 7581042b 7c5804bf 4aa49897`), unit active, ddir exactly
`10-variant.conf 20-stop-timeout.conf`, no stray `.new`, `/v1/models` ready. D8 pre-emption:
each arm phase ended in `stop_arm` (unit inactive, drop-in purged) before restore, so restore's
`systemctl start` was never a no-op on an active unit; no registration refusal occurred.

## Friction

**Unclear directions:** (1) The task's A3 note ("alignment predicts nondet even at nsess=2 …
hmm include if useful") left A3's predictive content underspecified; resolved by pre-registering
both readings in PLAN §2 and adding A4 (§5) as the arm that actually discriminates. (2) W22-B
§4.5 rules 2/3 are written as if each cell held one text family; arm B's 4-salted-text design
makes the literal `|S|>1` fire without any variation — the pairing check (`w25a-rep-pairing.json`)
is the honest reading and is recorded as an interpretation deviation.

**Surprising defaults:** (1) The whole EXP-2 window ran in 197 s, not the 25–35 min estimate —
registration after restart is ~3 s on the kl arm and captures ~1–6 s each. (2) The engine chunks
a 1025-id fresh submission 512/512/1 on the p512 deck (arm A) — the W23-B fallback concern about
>prefill submissions was moot: it chunks, with full depth preserved. (3) `ssh` behind
`setsid nohup … &` still hangs to timeout even with all redirections (rc=124 on the A4 launch) —
third lane to hit this; harmless but always costs a wait.

**Missing tooling:** (1) No scorer that consumes `w22b-kl-multi.py` metas directly — the
`w23b-meta-convert.py` bridge works but multi-row-per-chunk keying is refused until a window
shows the layout (never hit: every chunk returned exactly 1 row here). (2) The EXP-2 run-sheet
has no arm for the fresh-overrun cell; adding one needs a hand-built phase (the fixed driver's
arms are frozen). (3) `gate/derive.py` was not run — this lane wrote no rendered document, only
lane records (task says no git commit).

## Pre-existing findings (max 5)

1. **C1 (multiple_of-16 contract) is dead as the nondet mechanism; the boundary is the 4096 epoch
   budget under full row occupancy.** New data: A1/A2 (unaligned, in-budget) det; A4 (aligned
   overrun, c=16) nondet. W24-B §2 C1 and the task's "t>2048 ∧ mod16≠0" formulation should be
   retired; the geometry rule + continuation-overrun reading is the current best fit (15/15 data
   points).
2. **EXP-2's clean result and W22-A's text fanout are only in tension if the fresh-1025 epoch
   factorisation equals arm B's 1024+cont.** Arm D (fresh `ids4-1025` on deck B) is the direct
   test and is artifact-ready (`a17e6ee2…` staged); it is the single highest-value next window.
3. **W24-B's §1.4 table is internally inconsistent** (rows2@2049 listed as t=4098 while its own
   note computes spans [2049,2047] = 4096) — flagged there, still uncorrected; any lane quoting
   "t=4098" as a measured epoch total should re-derive it from the host packer first.
4. **The F1 pin typo (pins-index `…6c74129…` vs bytes `…6c75129…`) is still unpatched upstream**;
   this window used only the audited-correct literals (driver/stage-check verified, 25/25
   pin-literal parity).
5. **Evidence accumulation in `/home/austinsr/draft195/arm-docs/`** (now: rows1 deck W22-A, rows2
   deck W23-A + this window's reuse) — production-adjacent directory with no cleanup rule.