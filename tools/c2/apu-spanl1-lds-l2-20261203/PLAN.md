# PLAN — apu-spanl1-lds-l2-20261203: L2 token-identity window + deploy + soak for arm B

**Host:** `strix-play` (192.168.6.143, gfx1151 Strix Halo), service `loom-serve-apu.service`
(+ guard `loom-pool-guard-apu.service`), port 8402, `--memory_bytes=64gib`,
`--parameter_idle_ms=0`. Deck `$HOME/loom-decks/inkling-apu-pool64.json` (rows 4,
context_capacity 196,608, prefill 4,096, max_tokens 16,384, draft_depth 0,
prefix_cache_capacity 8). Written and committed **before any graded request** of this window.

**Arms** (as in `apu-spanl1-lds-20261203/`, window verdict PASS 2026-12-03):

| | Arm A (control, live) | Arm B (treatment) |
|---|---|---|
| model id | `inkling-apu-pool64` | `inkling-apu-pool64-spanl1lds` |
| package | `$HOME/models/Inkling-attnv2-pool64` | `$HOME/models/Inkling-attnv2-pool64-spanl1lds` |
| `program/llm.loom` sha256 | `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` | `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426` (5,855,563 B) |
| deck | `inkling-apu-pool64.json` | `inkling-apu-pool64-spanl1lds.json` |
| change | — | `g_ink_attn_split_span_l1` stages KV through LDS (three waves fetch once instead of 3x) |

L1 (kernel oracle, docs/23 rung 1) is already PASSED for this pair on the Rocjitsu emulator
(`apu-spanl1-lds-20261203/bridge-l1-4sess-diff.json`, `pass: true`, `max_abs 0.0`, 134/135
kernels byte-identical — the 135th is the patched kernel's compiled body).

## 0. Which rung of the docs/23 ladder this window is (stated before running)

`lean-kernel/docs/23-EQUIVALENCE-METRICS.md` defines: **L1** kernel oracle (byte-exact),
**L2** full-vocabulary KL via a capture-patched sequence package + `kl-depth2.py` +
`kl-stats.py` (teacher-forced, full-vocab logits; the instrument itself is a program
variant and both arms must carry an *identical* capture patch), **L3** perplexity
(llama.cpp anchor — cannot execute a Loom package at all).

This window's check — **deterministic greedy token identity** of real-model completions at
2K/32K/180K context plus the standing needle and 17×23 probes at each depth — sits
**between L1 and the doc's L2**: under temperature 0, identical logits imply identical
argmax tokens, so a token mismatch is *proof* that the arms diverge (the distribution moved
at that position). A match is a **necessary but not sufficient** condition for the doc's L2:
the two arms could still differ in non-argmax logit regions without any token changing.
The full-vocab KL rung is **not provided by this shape** — it needs the capture-patched
sequence package route (a program variant of *both* arms, verified text-identical patch),
which this window does not build; per the docs/23 promotion rule the candidate therefore
remains "L1-passed, token-identity-checked, **not yet L2-KL-tested**". This window does not
invent a substitute for KL; it states the rung honestly and gates the deploy on the
token-identity result + the standing probes + the soak. (Doc-23 also says "do not compare
raw text outputs as a quality metric" — this check is not a quality metric; it is a
determinism/identity consequence of L1, and the quality floor is the standing probes below.)

## 1. L2 measurement (the graded part)

- **Sampling:** greedy — `temperature 0.0`, `stream: true` with `stream_options.include_usage`,
  **fixed `max_tokens 256`** for every prompt. One request at a time (no concurrency),
  unique `X-Loom-Session` per request.
- **Context depths (measured via the server's own `POST /tokenize`, never estimated):**

| depth | target tokens | band | main prompts (pool64 generator `prompt_for`, seeds) |
|---|---|---|---|
| 2k | 2,000 | [1,900, 2,100] | seeds 31, 32, 33, 34 |
| 32k | 32,000 | [31,500, 32,500] | seeds 41, 42, 43, 44 |
| 180k | 180,000 | [179,500, 180,500] | seeds 51, 52, 53, 54 |

  All 12 main prompts fit at or below their target, inside band, or the run aborts (no
  prompt is sent at an unmeasured size).
- **Standing probes at each depth** (same construction at 2k, 32k, 180k — 6 prompts):
  - **needle** (the service's standing needle, `GOLDEN-HERON-4471`, as in
    `~/apuprof/quality-i8q2-needle.jsonl`): text =
    `The needle is GOLDEN-HERON-4471.\n` + generator log (seed 61) +
    `\nWhat was the needle? Reply with exactly the needle string and nothing else.`
    fitted so the total is inside the depth band. Pass (per arm) = the answer string
    appears in `content` or `reasoning`.
  - **17×23** (the standing arithmetic probe): generator log (seed 71) +
    `\nIgnore the log. What is 17 x 23? Reply with only the number.` fitted inside band.
    Pass (per arm) = standalone `391` in `content` or `reasoning`.
- **A-vs-A controls (the instrument's noise floor, per docs/23 "thresholds come from
  controls"):** at each depth, the first main prompt is sent a **second time with its exact
  bytes** (3 control requests). The 180k control is a prefix-cache-hit request (same text,
  cached prefix) — it additionally checks the cached-path vs fresh-path identity.
  **All 3 controls must be token-identical to their twin on the same arm**, otherwise the
  instrument itself is noisy and the A-vs-B verdict is reported as UNINTERPRETABLE (not
  silently treated as clean).
- **Prompt identity across arms:** each arm fits its own prompts through its own
  `/tokenize`; every prompt's sha256 must be **identical across arms** (same tokenizer,
  byte-identical control program — the window verified this for the 192K set). Any
  mismatch is fatal for the window (recorded, trap restores production).
- **Order:** 2k block → 32k block → 180k block, per arm; arm A first (production, no swap),
  then swap to arm B, run B, then restore production arm A. The live program sha256 is
  re-read from the unit's deck → package → `program/llm.loom` **before every request** and
  must match the expected arm (drift = abort + restore).
- **Output identity:** for each prompt key, MATCH = `content` equal AND `reasoning` equal
  AND combined sha256 equal. On mismatch the record carries the first divergent char
  position per channel, both continuations (200 chars), and the token position of the
  divergence (the server tokenizer counts the common prefix).
- **Verdict:** `CLEAN` = 18/18 graded prompts match + all prompt shas identical + all 3
  A-vs-A controls match. `NOT-CLEAN` (or UNINTERPRETABLE) = the deploy does not happen.
- **Budget:** arm run hard timeout 7,200 s each (expected ~90 min: 180k rows prefill
  ~271 s each × 7 requests is the bulk); per-request HTTP timeout 1,800 s; the whole window
  (both arms + swaps + restore + verify) budget 5 h.

## 2. Deploy (only if verdict CLEAN)

1. preflight: production is arm A (live read-back sha `4632583b…`), units active, ready.
2. backup `$HOME/models/Inkling-attnv2-pool64/program/llm.loom` →
   `llm.loom.pre-spanl1lds.<UTC ts>` + `sha256sum` sidecar (verified `4632583b…`).
3. atomic install: arm-B program (sha `bbd1589a…`, 5,855,563 B, verified before copy) →
   `llm.loom.new` → verify → `mv -f` over `llm.loom`.
4. `serve_deck.sh` on the production deck (re-renders the identical unit, restarts, probes
   registration + compile errors + a real 391 completion; auto-reverts units on failure).
5. verify: program sha `bbd1589a…` read back from the live unit, `/v1/models` non-empty
   (registration `ready`, ctx 196,608, 0 compile errors), `/readyz` 200, a real 391
   completion, both units active, `/dev/kfd` held only by the unit's MainPID.
6. **trap:** from backup existence until verify passes, any failure restores the backup,
   re-serves, re-verifies arm A — production is never left on a half-installed program.

## 3. Soak (after deploy, on arm B)

The project-standard 4-session 192K workload, **two consecutive rounds**:

- prompts: the four 191,996-token pool64 prompts (seeds 11–14, reused from
  `apu-spanl1-lds-20261203/data/prompts-A.json` on the box when sha-verified, else fitted
  fresh — the same texts the 24.17 % window measured);
- round 1: the four prompts fired concurrently, `temperature 1.0`, `max_tokens 512`
  (cold prefill, the 4x192k-window workload shape);
- round 2: the **same four** byte-identical prompts (prefix-cache hit, decode-focused);
- 5 s sampler: MemAvailable + pool committed/cached/peak + registrations;
- `/v1/status` before/after each round (registration, compile errors, pool);
- fault checks: dmesg `page fault|GCVM|oom` delta and `journalctl -u loom-serve-apu`
  `fault|error|fail|cannot|panic|GCVM` lines since soak start (baseline 0 at 2026-12-03
  00:00 local, verified this window);
- final 391 probe + full verify block.

**Pre-registered soak criteria** (all must hold to KEEP):
- **S1** both rounds 4/4 `ok`, `finish in {stop,length}`, non-empty output;
- **S2** every status snapshot: registration `ready`, 0 compile errors;
- **S3** 0 new dmesg page-fault/GCVM/oom lines and 0 journal error lines during the soak;
- **S4** pool committed peak within **[36.0, 38.12] GiB** — the arm-A baseline for this
  exact shape is 37.115 GiB peak at 4×192K (`apu-4x192k-bench-20261203` §5, mid-burst
  snapshot); "materially higher" = > 38.12 (baseline + 1.0 GiB), materially lower < 36.0
  (a charge that disappeared is a defect too);
- **S5** final 391 probe correct;
- **S6** round-2 (warm) TTFT ≤ 120 s per row (cache hit, the 57 s class) and both units
  active at the end.

**Rollback** (any of): L2 not clean (no deploy), registration failure, S4 peak outside
band, any S3 fault/error line, wrong outputs, or verify failure: restore the backup
program (verified `4632583b…`), re-serve, re-verify arm A, report the failure — no retry
of the deploy in this window.

## 4. Protocol discipline

- `run_l2.sh` / `deploy_b.sh` / `soak.sh` carry hard timeouts on every step and trap-based
  restore; `serve_deck.sh` (byte-identical to `apu-pool64-20261203`, sha
  `2093c0f8…`) backs up the units before each swap and auto-reverts on probe failure
  (900 s probe).
- No builds on the box; the arm-B package (full copy, one file swapped) already exists
  from the spanl1 window. No writes outside `$HOME` on the box. No `--device_profiling_*`.
- `halogen.service` and casper are not touched.
- All data lands in `data/` under this directory (records.jsonl, l2-A/B.jsonl,
  prompts-A/B.json, L2-DIFF.{json,txt}, soak.json, soak-samples-r*.csv, run.log,
  deploy.log, soak-run.log, verify/preflight/baseline records).
- Re-derivation: `l2.py --phase diff` reads the two jsonl files only; the soak verdict is
  `soak.json` (criteria S1–S6 recomputed from the recorded rows).
