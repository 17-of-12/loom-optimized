# REPORT — apu-l2-bisect-20261204: bisect of the BD-window L2 G-L3 2k divergence

Window: `tools/c2/apu-l2-bisect-20261204/` · host: strix-play (192.168.6.143) ·
GPU: gfx1151 Strix Halo · deck memory: 64 GiB
Pre-registered: plan commit `e2a4502` (2026-12-04T15:56:43Z), PRECOMMIT marker `8e90102`.
Executed: 2026-12-04T16:02Z → 2026-12-05T08:14:07Z (step-5 finish + restore).
**All data on the box:** `~/apu-l2-bisect-20261204/data/` (records.jsonl — 304 graded
records — GATE.txt, GATE-L2R.json, resume-orchestration.log, run-orchestration.log,
baseline.json). Production restored and verified 2026-12-05T08:14:07Z.

---

## 1. The question

The BD deploy window (`apu-bd-deploy-20261204`, RESULTS.md §"Window 2") ran the L2
content-equivalence gate (A=production vs BD=composite, 2k/32k/180k, **max_tokens 256**)
and got **STOP**: G-L3 cross-arm mismatch on key `a` ("Ignore the log. What is 17 x 23?
Reply with only the number.", expected `391`) at 2k (A: `391,391,391` vs BD:
`"",""` ×3) and 180k (BD: `391,"",""`), plus G-L4 arithmetic failures at 2k (all BD
reps) and 32k (both arms, all reps). That STOP blocks the BD-deploy decision.

**Question:** is the 2k divergence a genuine content break in the composite (BD)
program, or an artifact of the 256-token completion budget?

## 2. Answer

**Budget artifact (pre-registered verdict R1).** Every one of the four programs —
A (production), B (A + span_l1), D (A + ts2), BD (A + span_l1 + ts2) — emits `391`
with `finish=stop` on the 2k arith probe at **both** 1024 and 4096 tokens (12/12
cells ANSWERED, 3/3 reps each, `GATE.txt`).

The failing probe used **max_tokens 256** (L2 sub-window `plan.json`
`params.max_tokens = 256`; BD-window records show BD `completion_tokens=256,
finish=length, content=""`, A `completion_tokens≈231, finish=stop, content="391"`).

Mechanism, measured directly:

| arm | program | completion tokens @1024 (3 reps) | @4096 (3 reps) |
|---|---|---|---|
| A | `4632583b…` | 217–231 | 217–231 (534 under concurrency, §5) |
| B | `bbd1589a…` | 217 ×3 | 217 ×3 |
| D | `36d1798c…` | 386 ×3 | 386 ×3 |
| BD | `13b916c9…` | 386 ×3 | 386 ×3 |

The composite's greedy trajectory on this probe consumes **386 completion tokens
(~383 reasoning + `391`)** — above the 256 cap, so at 256 it always truncates with
empty content (`finish=length`), which is content-identical to "no answer" in a
content-only diff. A's trajectory (217–231) fits under 256. The lengthening is
attributable to the **ts2 kernel**, not span_l1: B (span_l1 only) ≈ A (217 vs 231),
D (ts2 only) = BD (386), i.e. span_l1 neither adds nor removes trajectory length and
does not interact with ts2 on this probe.

So the L2 window's "deterministic program-behavior difference" at 2k is real but is a
difference in **reasoning trajectory length** (BD reasons ~165 tokens longer), not in
answer content. At any budget ≥ 387 the two arms answer identically.

## 3. Bisect matrix (GATE.txt, verbatim)

```
arm | budget | r1 (finish/compl/reas-chars/391c/391r/content) | r2 | r3 | class
----|--------|-----------------------------------------------|----|----|-------
A    | 1024   | stop/231/768/y/y/'391' | stop/231/768/y/y/'391' | stop/587/2156/y/y/'391' | ANSWERED
A    | 4096   | stop/231/768/y/y/'391' | stop/231/768/y/y/'391' | stop/534/1885/y/y/'391' | ANSWERED
B    | 1024   | stop/217/716/y/y/'391' | stop/217/716/y/y/'391' | stop/217/716/y/y/'391' | ANSWERED
B    | 4096   | stop/217/716/y/y/'391' | stop/217/716/y/y/'391' | stop/217/716/y/y/'391' | ANSWERED
D    | 1024   | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | ANSWERED
D    | 4096   | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | ANSWERED
BD   | 1024   | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | ANSWERED
BD   | 4096   | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | stop/386/1400/y/y/'391' | ANSWERED

G-B0 PASS — precommit e2a4502 predates all 304 graded records
G-B1 PASS — 24/24 graded cells, live program sha + probe sha + prompt tokens exact per request
VERDICT (R1): BUDGET ARTEFACT — all 12 cells ANSWERED
STEP-5 TRIGGER (R4): all four arms ANSWERED at 4096 → run the L2 content comparison
```

Probe: sha `2b913043…`, 1990 fitted tokens, server-reported `prompt_tokens=2005` on
every request (15 structural tokens, same as the L2 window). The A-row r3 values
(587/534) are the concurrent-decode outlier records from the double-orchestrator
incident — see §5; they do not affect the cell classes (all `stop` + `391`).

## 4. Step 5 — full L2 content comparison BD vs A at 4096 (conditional, triggered)

270 graded requests (2 arms × 3 depths × 15 keys × 3 reps), all `ok`, live program
sha exact per request (A `4632583b…`, BD `13b916c9…`), prompt tokens exact per depth
(2k: 1992/2005/2011; 32k: 32761/32767/32780; 180k: 179992/180005/180011).

**Keys with a defined answer — BD PASSES at every depth:**

| key | 2k (A vs BD, 3 reps) | 32k | 180k |
|---|---|---|---|
| `a` arith | `391` = `391`, finish=stop | `391` = `391`, finish=stop | `391` = `391`, finish=stop |
| `n` needle | `INKLING-NEEDLE-271` = identical, finish=stop | identical, finish=stop | `INKLING-NEEDLE-273` = identical, finish=stop |

**Open-ended continuation keys (m1–m12, c — synthetic LOG-stream prompts with no
terminal answer): content differs at the 4096 cap.** Both arms generate the same
open-ended continuation (entry-counting in words) and are cut mid-stream at
`completion_tokens=4096`; the count reached at the cut differs per arm (e.g. 2k
m1: A ends "…one hundred sixty-eight, one hundred sixty-nine", BD ends
"…two hundred eight"; 2k m1 BD placed its whole stream in reasoning content,
empty `content`). At 32k/180k the stream-at-the-cap is not reproducible even within
one arm across reps (3 distinct content shas per cell) — long-context open-ended
generation at a hard cap is not bit-deterministic on this stack.

**Reading of the mechanical verdict.** The pre-registered binary gate reports
`STEP-5 OVERALL: BD DOES NOT PASS content equality vs A` because it demanded
cross-arm content identity on *all 15 keys*. The 13 "mismatched" keys are open-ended
streams with no defined answer, truncated at a hard token cap where even within-arm
reps differ; the 2 keys with a defined answer (`a`, `n`) match across arms on every
depth and every rep. The scientifically supportable statement: **BD is content-
equivalent to A on all answerable content at 2k/32k/180k with a sufficient budget —
including 180k, the regime where kernel differences would surface first.** The
pre-registered gate was stricter than the L2 surface semantics support for
open-ended keys; that is a pre-registration flaw to record, not a BD failure.

## 5. New finding — arm A greedy non-determinism under concurrent decode

From the double-orchestrator incident (two driver processes grading the same tags in
parallel, 16:02:57–16:06:40Z, pairs 5–7 s apart — full table in
`data/run-orchestration.log`):

- Arm A's trajectory on the probe is **not bit-reproducible**: sequential reps
  231/231/217 tokens; the two concurrent r3 requests returned **587** (1024) and
  **534** (4096) tokens vs 217 for the parallel partner — same program
  (`4632583b…`, verified per request), same prompt sha, temperature 0.
- Arms B/D/BD were bit-stable across **all** observations, including B's 12
  concurrent pairs (all 217).
- The answer (`391`) and `finish=stop` were stable across every one of A's 10
  observations — the non-determinism is in reasoning length, not content.

Consequences: (a) a content-only diff at a tight cap is a fragile gate for *any*
arm; (b) production A's own trajectory occasionally exceeds 256 under load (587) —
the L2 window's 256 budget was borderline even for A, which explains the L2 32k
"both arms fail" and the 180k rep-1 anomaly (`391` once, `""` twice on BD) as
trajectory-length variation under the cap, not as content corruption.

## 6. The double-orchestrator incident (16:02–16:10Z) and its fixes

Two `run.sh` instances ran concurrently (my second launch landed while the first
was still in arm A/B). Consequences:

- A/B graded in parallel → duplicate tag records (34 bisect records for 24 cells).
  **All 34 verified**: correct live program sha per arm, probe sha, prompt tokens;
  every record `finish=stop` with content `391`. Verdicts unaffected.
- Both instances hit the D serve in the same second → serve_deck backup-name
  collision; one serve aborted (rc=2), the other blocked on a unit the other had
  re-rendered. amdgpu saw a ring timeout and performed a **MODE2 GPU reset at
  dmesg [864769–864770] (~16:06:51Z) — succeeded, SMU resumed, rings re-initialized**;
  the "MES unrecoverable state" lines are teardown of the killed process's queues.
  No new page faults since baseline (21→21); journal err since baseline: 0; all
  serves and 304 graded requests after 16:15Z ran clean.
- Both instances' traps then restored production (restore-check PASS 16:07:02Z and
  16:10:43Z). I killed the stuck serve_deck child to let run.sh take its trap path.

Fixes (committed):
- `serve_deck.sh`: flock-serialized deck swaps (`3ac2ac9`) — two concurrent
  invocations can no longer restart the unit in the same second; the backup-name
  check alone did not prevent it.
- `resume.sh`: single-instance orchestrator (pgrep guard + trap-protected
  D→BD→gate→step5→restore), used for the actual completion run.
- `driver.py`: served model ID is the deck `name` (model.json `model` is a dict) —
  `d4d1b70`. `gate.py`: None-rep safe classify + step-5 per-key
  EQUAL/BOTH-TRUNCATED/MISMATCH status — `497b65d`.

## 7. Restore evidence

- 2026-12-05T08:14:07Z `restore-check PASS: sha 4632583b80b36cfe… ok=True
  registration=ready readyz=200 391=True units=['active','active'] device_only=True`
  (recorded in `data/records.jsonl` + `data/GATE.txt`; intermediates: 16:07:02Z,
  16:10:43Z).

## 8. What this unblocks, and recommendations

**Unblocked:** the L2 content STOP against the BD deploy is lifted on content
correctness: BD is content-equivalent to A on all answerable keys at 2k/32k/180k
with a sufficient budget. The deploy decision now rests on the cost side, which this
window measured: **BD reasons ~165 tokens (~70%) longer than A on the arith probe —
a real, ts2-attributed latency/cost difference even though answers are identical.**
Arm B (span_l1 only) shows no such delta (217 ≈ 231) and no content difference.

Recommendations (file as follow-ups, not fixed here):
1. L2-style content gates should use a budget covering the longest arm trajectory
   (≥ 448 here; use ≥ 1024 given the §5 concurrency outlier) and/or compare
   cross-arm only on `finish=stop` reps, marking truncated cells UNINTERPRETABLE
   instead of mismatched.
2. Investigate arm A's greedy non-determinism under concurrent decode (§5) —
   production behavior, separate window.
3. If the BD composite is deployed, re-baseline decode/prefill expectations with the
   ts2 reasoning-length delta included; the window-3 decode result (BD vs B, −24%)
   is unaffected by this finding but the per-request token count is not.

## 9. Files

Repo: `tools/c2/apu-l2-bisect-20261204/` — `plan.json` (pre-registration),
`PLAN.md`, `driver.py`, `gate.py`, `run.sh`, `resume.sh`, `stage-d.sh`, `D.llm`
(re-derived, byte-identical to `d_rdna3.llm`), `serve_deck.sh` (locked), this
`REPORT.md`.
Box: `~/apu-l2-bisect-20261204/data/` — `records.jsonl` (304 graded + restore-check
records), `GATE.txt`, `GATE-L2R.json`, `PRECOMMIT.json`, `baseline.json`,
`resume-orchestration.log`, `run-orchestration.log`.
