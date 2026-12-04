# PLAN — arm BD (span-L1 LDS + flash2-ts2 port) on strix-play: equivalence, prefill, decode, deploy

Window: **2026-12-04**, host **strix-play** (`ssh austinsr@192.168.6.143`), service
`loom-serve-apu.service` + `loom-pool-guard-apu.service`, port 8402, pool `--memory_bytes=64gib`,
context 196,608, rows 4, `draft_depth 0`, production deck
`$HOME/loom-decks/inkling-apu-pool64.json` (model id `inkling-apu-pool64`).

**Everything below is pre-registered.** The gate scripts and plan JSONs are committed **before the
first graded request is sent** (the drivers stamp the pre-registration commit into their data
stream at launch; the gates verify ordering). The only post-data decisions are the keep/rollback
call after the deploy soak and the choice of which evidence goes into the ledger line.

## 1. The candidate

Arm **BD** = the production program (A, `4632583b80b36cfe…fb315ef`) with both shipped kernel
patches composed:

| step | patcher | region | result |
|---|---|---|---|
| A → AB | `apu-spanl1-lds-20261203/patch_spanl1_lds.py` | `g_ink_attn_split_span_l1` (L24541–24842) | `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426` — **byte-identical to the deployed arm B program** (re-derived, sha matches) |
| AB → BD | `apu-prefill-port-20261203/work/patch_arm_d.py --target rdna3 --adapt all` | `g_ink_attention_flash2_ts2` (L25210–26251) | **`13b916c90e2dd05f299fefa032a02b9b8283dd7853e0747264752ddcdf0f1cd5`** (83,417 lines, 5,839,480 B) |

The regions are disjoint (span_l1 ends at L24842, ts2 starts at L25210 in the AB line numbering),
and both patchers are fail-closed: each verifies the source sha, the kernel-region sha, and that
no line outside its kernel region changes.

**ELF verification (done, recorded in `compile/all-compare.txt` + `work-shas.txt`):**

| artifact | sha256 |
|---|---|
| BD `g_ink_attention_flash2_ts2` hsaco (standalone, `--root` only) | `5b9df44f88e05b806c62704f89316bd351ffc72cadd73dc1eadf28a786f76df2` — **byte-identical to arm D's ts2 ELF** |
| BD `g_ink_attn_split_span_l1` hsaco (standalone) | `bb12903e51b9bb9e3cbc2bbfadb1f6416386f11080ae4b66cc882f71a8fbf73a` — **byte-identical to arm B's span_l1 ELF** (`patched_a.hsa`; the method was re-validated by recompiling arm B's own program's span_l1 and reproducing that sha) |
| BD full program, 135 roots, 14 standard exclusions, 0 compile errors, first attempt | combined 717,976 B, sha `14ed9c45b7941314367c110e731d454ca5403355b4827a1116c1c3489fa5e435` |
| A full program (recompiled in the same run) | 730,264 B, sha `3259a4828d02402da83a30d50531cf8359963d461fe98b41d8d830c7baf8f776` — identical to the A base in both prior windows |

Size accounting: BD − A = 717,976 − 730,264 = **−12,288 B = (+4,096 B, span_l1) + (−16,384 B, ts2)**
— exactly the sum of the two arms' standalone combined-ELF deltas (734,360 − 730,264 and
713,880 − 730,264). The composed program changes precisely the two intended kernels.

**Composition verdict: COMPOSES.**

### Package and decks on the box

- package `$HOME/models/Inkling-attnv2-pool64-bd` — full copy of
  `$HOME/models/Inkling-attnv2-pool64` with `program/llm.loom` = BD (sha above); every other file
  byte-identical (verified by directory diff excluding the program file).
- deck `$HOME/loom-decks/inkling-apu-pool64-bd.json` — production deck, only `name` →
  `inkling-apu-pool64-bd` and `model.path` → the new package (absolute path — the server does not
  expand `$HOME`; the spanl1 window's deployment failure #1 was exactly this).
- deck `$HOME/loom-decks/inkling-apu-pool64-bd-cap0.json` — same, plus
  `prefix_cache_capacity: 8 → 0` (prefill window only; the arm-A cap0 deck
  `inkling-apu-pool64-cap0.json` from the determinism window is reused as-is).

The BD package is served under model id `inkling-apu-pool64-bd`; the production model id
`inkling-apu-pool64` always points at the production package. **No production file is modified in
windows 2–4; production is re-verified after every swap and restored before each window starts
and ends.**

## 2. Window 2 — L2 content-only equivalence (A vs BD), cap8 decks

The equivalence instrument (determinism window 2026-12-03): **content-only sha256** (non-whitespace,
lowercased output) is the usable channel at depth; full-output hashes are only meaningful at ≤2k.
Reasoning-channel hashes are recorded for the report but are **not** gated (known-unstable at ≥8k).

- Arms: A = production deck (model `inkling-apu-pool64`), B = BD deck (model `inkling-apu-pool64-bd`),
  both `--memory_bytes=64gib`. Order: all of arm A, then all of arm B, then restore A.
- Depths / bands (fit through each arm's own `POST /tokenize`, largest value ≤ target;
  band floor = target − 100 at 32k/180k, established [1900, 2100] at 2k — see the
  2026-12-04 band-correction addendum below):
  - 2k: `[1900, 2100]` — 12 main prompts (seeds 211–222), 1 control (seed 223), 1 needle (filler seed 271), 1 arithmetic (filler seed 281)
  - 32k: `[32668, 32900]` — main seeds 231–242, control 243, needle 272, arithmetic 282
  - 180k: `[179900, 181000]` — main seeds 251–262, control 263, needle 273, arithmetic 283
  All seeds are new (no overlap with the determinism window's 20–60 or L2 window's 31–71).
  Prompt text = `prompt_for(chars, seed)` from `/home/austinsr/apuprof/driver.py` (the established
  log-shaped generator), 192K-scale sizing. Needle prompt = `The secret needle is
  INKLING-NEEDLE-<seed>.` followed by filler to the band; arithmetic = filler followed by
  `Solve 17 x 23. Reply with only the number.`
- Parameters (greedy recipe): `temperature 0`, `top_p 1.0`, `top_k 20`, `min_p 0.0`,
  **`max_tokens 256`** — the established L2 instrument (spanl1 L2 window). At each depth every
  request still runs a full fresh (or prefix-cached) prefill of the whole prompt (ts2 executes
  once per fresh request) and 256 greedy decode steps at full context (span_l1 executes 256×).
  A 16,384-token output budget was ruled out on cost grounds before the window: ≈30 h for the
  180k depth alone. `stream true`, 10 s between requests, hard per-request timeout 1800 s.
- **Reps: 3 per prompt per arm, interleaved** — for rep r in 1..3: send [m1..m12, control, needle,
  arithmetic] in that order. Reps of different prompts are thus separated from each other (the
  eviction-safe ordering of the determinism recipe). 45 requests per arm per depth, 270 total.
  Same fitted text for all 3 reps of a prompt (sha256 re-verified per send).
- Recorded per request: full text, reasoning text, `content_sha` (content-only sha256), full-sha,
  reasoning-sha, `usage.prompt/cached/completion`, `ttft_ms`, `elapsed_ms`, `ok`, utc, and a
  read-back of the live unit's program sha256 (what the box actually serves).

### Gate (gate_bd.py l2; pre-registered)

- **G-L1 completeness**: 45/45 ok per arm per depth, prompt tokens inside the band, read-back
  program sha == the arm's expected sha on every request. Else INSUFFICIENT.
- **G-L2 within-arm control (the "A-vs-A" requirement, plus its BD mirror)**: at each depth, for
  each of the 13 main+control prompts, the arm's 3 reps must be content-identical (39 pairs per
  arm per depth; both arms gated — a BD-arm instability at a depth makes that depth
  UNINTERPRETABLE too, and the cross-arm comparison there is not read as a regression).
- **G-L3 cross-arm content**: at each interpretable depth, for each of the 15 prompts, all 3 arm-A
  reps' content_sha == all 3 arm-B reps' content_sha. Any mismatch at an interpretable depth →
  **STOP: BD does not ship; production stays at A; the mismatch is recorded in full**.
- **G-L4 probes**: needle string found in the content of all 9 needle sends (3 reps × 2 arms) per
  depth; `391` found in the content of all 9 arithmetic sends per depth.
- Verdict: **CLEAN** iff G-L1, all G-L2, all G-L3, all G-L4 pass. Otherwise STOP or
  INSUFFICIENT (no deploy either way; a re-run is not pre-registered — the window stands as run).

## 3. Window 3 — prefill A/B (the headline), cap0 decks, 4,096-token pairs

With `prefix_cache_capacity 0` on both arms, every request pays a full fresh prefill — the
measurement the task wants: 1,209 s of a 1,250 s four-row 192K round is prefill, so the ts2 port
matters more than the decode win in wall-clock terms.

- Arms: A = `inkling-apu-pool64-cap0.json` (model `inkling-apu-pool64`), B =
  `inkling-apu-pool64-bd-cap0.json` (model `inkling-apu-pool64-bd`), both 64gib.
- **The 4k prompt**: one fixed prompt, seed 311, fit through `POST /tokenize` to the largest value
  ≤ **4,096** (band floor 4,048; if it lands below 4,048 the window is INSUFFICIENT as designed).
  Both arms get the identical bytes (sha256 recorded; re-verified per send). `max_tokens 4` (the
  2026-12-04 correction, §9),
  `temperature 0`, `top_p 1.0`, `top_k 20`, `min_p 0.0`, `stream true`. Hard timeout 60 s.
- **Metric: TTFT** (request issued → first non-empty content-or-reasoning chunk), ms. With
  `max_tokens 4` (see the 2026-12-04 max_tokens correction in §9) this is prefill + one decode
  step before the first measured chunk, identical in shape for both arms.
- **Warms**: after every serve, two non-graded 4k requests (same bytes, `max_tokens 4`) —
  recorded as `rec=warm` and excluded from statistics. The serve tool's own 391 probe is likewise
  non-graded.
- **Pairs**: i = 1..16, order A,B,A,B,… — i.e. pair i is (arm A request i, arm BD request i) with
  the arm of the first request alternating AB, BA, AB, BA (a swap between the two requests of a
  pair, none between consecutive pairs' boundary). 10 s between graded requests. 32 graded + 32
  warm requests + 32 serves.
- `d_i = TTFT_A,i − TTFT_BD,i` (ms); **statistic = median(d)**; **bar = 0.05 × median(TTFT_BD)**
  (pre-registered 5%, same as the decode windows); **sign rule** = count of `d_i > 0` ≥ k(n),
  where k(n) is the smallest k with P(X ≥ k | n, 0.5) ≤ 0.0106 (the spanl1 window's exact
  one-sided binomial threshold: k(16)=13, k(15)=13, k(14)=12; exactly, the smallest k
  with P(X ≥ k | n, 0.5) ≤ 697/65536, the tail that makes k(16)=13).
- **Suspect rule** (pre-registered; the prompt-term was corrected per §10 before the gate ran):
  a graded request is a suspect if its TTFT deviates > 25 % from its own arm's median TTFT,
  or its `usage.cached != 0` (cap0 — any cached prefix means the measurement is void), or
  `usage.prompt_tokens` is not the fitted value plus the window's constant chat-template
  overhead (observed +15 on every record of this window, both arms). A pair is clean iff both
  requests are clean. **PASS requires ≥ 14 clean pairs** (n = 12..13 → INSUFFICIENT: no deploy).
- **126k confirmation**: after the pairs, one request per arm, fresh (cap0), prompt seed 321 fit to
  `[125500, 126500]`, `max_tokens 4`, timeout 900 s; each arm's 126k request is the first 126k
  request on its serve (one-time 126k-class costs included equally in both). Order A then BD.
  Recorded: TTFT, tok/s = prompt_tokens / TTFT. **Not gated** (confirmation), but both must be ok
  for the prefill window to be reported PASS-complete.

### Gate (gate_bd.py prefill)

- **G-P1**: 32 graded requests ok, bands/identities as above, no cached tokens, read-back shas.
- **G-P2**: suspect rule applied; clean-pair count n.
- **G-P3**: PASS iff n ≥ 14 and median(d) > 5 % of median(TTFT_BD) and sign count ≥ k(n).
  Else FAIL (bar not cleared) or INSUFFICIENT (n < 14). Either non-PASS → **no deploy**.

## 4. Window 4 — decode confirmation (A vs BD), cap8 decks, 16 × 4-row 192K rounds

The arm-B win (decode 189.294 → 143.398 ms/token at 4×192K, 16/16, p = 1.5e-5) must be confirmed
to survive in the composed program. Protocol = the spanl1 window's, unchanged: `plan.json` in
`decode/` is a clone of `apu-spanl1-lds-20261203/plan.json` (plan_version 2, decode-only) with arm
B → BD (package/deck/model as in §1, label `bdwin-*`, tag prefix `bd`). Driver `decodebd.py` is a
copy of `spanwin.py` (labels retagged); gate = `gate_spanl1.py` unmodified, run on
`decode/data/rounds.jsonl` with `decode/plan.json`.

- 16 rounds per arm, 4 concurrent rows × ~192K prompt tokens (seeds 11–14, the pool64 set, fitted
  once per arm through the arm's own `/tokenize` and required to match across arms), `max_tokens
  256`, temperature 1.0, 10 s round gap, per-round hard timeout 300 s, 2 rejections per arm, 1
  re-warm per arm, 240 min budget stamped at the first fit-warm.
- Per-round value = median over rows of `1000 × gen_s / completion` (decode ms/token); validity per
  the plan (per-row ok/finish/cached≥0.99×prompt/ttft≤10s, round wall ≤ 1080 s).
- After arm A's block: `bar-decision` (arm-A MAD rule: bar stays 0.05 unless MAD ratio > 0.025,
  then min(0.10, max(0.05, 2×ratio))) — exactly as spanl1.
- Statistic median(`d_i = A_i − B_i`) vs the bar; sign count vs k(n) (k(16)=13).
- **Task-level confirmation rule (pre-registered)**: gate PASS at n = 16 → **CONFIRMED**. If the
  budget exhausts at n ≥ 8 and the gate says INSUFFICIENT, the decode win is still **CONFIRMED
  (PARTIAL)** iff median(d) > bar, sign count ≥ k(n), and median(BD) ≤ 1.05 × 143.398 ms/token.
  Any other outcome → decode unconfirmed → **no deploy**.

## 5. Window 5 — deploy (only if windows 2–4 all green)

**Deploy gate (pre-registered):** window 2 verdict CLEAN, window 3 verdict PASS, window 4
confirmed (PASS or CONFIRMED-PARTIAL). Otherwise production stays at A and the negative result is
recorded (the window 2 STOP rule fires first if it applies).

Steps (all on the box, scripted by `deploybd.py`, every step recorded):

1. **Backup**: `cp -a $HOME/models/Inkling-attnv2-pool64/program` →
   `$HOME/deploy-backups/program-pre-bd.<UTC-ts>/`; sha256 sidecar listing the current `llm.loom`
   (must be `4632583b…`) and the target (must be `13b916c9…`); the two unit files + production
   deck copied to `deploy/data/restore/` as in the spanl1 window.
2. **Install**: write `BD.llm` to `<pkg>/program/llm.loom.new`, `mv -f` over `llm.loom`, read back
   sha256 (must be `13b916c9…`).
3. **Restart**: `systemctl restart loom-serve-apu` (unit and deck untouched — the deck still points
   at the production package, which now holds BD). Wait for `/readyz` 200 + registration `ready`.
4. **Verify**: `/v1/status` (context 196,608, 0 compile errors, pool limit 68,719,476,736),
   `/v1/models` (model listed, registration ready), 391 probe, program sha read-back
   `13b916c9…`, both units active, `/dev/kfd` held only by the unit's MainPID.
5. **Soak — two consecutive 4-session 192K rounds** (the task's reference workload): round 1 cold
   (4 × ~192K, distinct seeds 11–14, `max_tokens 512`, temperature 1.0, fired concurrently via
   burstn.py), round 2 the same four byte-identical prompts (prefix hits expected). Pass: 4/4 ok
   both rounds, registration stays ready, pool within 64gib, no OOM/mallocc/guard-restart in
   journal+dmesg across the soak.
6. **Keep/rollback** (the one post-data decision, pre-registered rule): soak pass → **keep** (BD is
   production). Any soak failure → **rollback**: `mv` the backed-up program back, restart, verify A
   (sha `4632583b…`, 391, registration ready), record.

**Post-deploy verification reads** (pasted verbatim into the report and the ledger line): program
sha256 read-back, `/v1/models`, 391, both soak rounds' per-row TTFT/cached/decode numbers + the
mid-round pool snapshot, units active, guard interval log clean.

## 6. Reporting

- `RESULTS.md` here: full window report (equivalence, prefill, decode, deploy), every number with
  its record provenance.
- `inkling:kernel-autotune/RESULTS.md` §52: the two windows' results (L2 equivalence + prefill
  pair), numbers + provenance.
- `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`: new live row (strix-play program swap A → BD,
  backup + sidecar path, soak evidence) and the LEDGER-SERVING anchor + "Live serving
  configuration" section updated to the new live production. (The check script
  `scripts/deploy-ledger-check.sh` validates only the LEDGER-LIVE/casper anchor, which is
  untouched.)
- The ledger row is added **only** for a kept deploy; a rolled-back deploy is recorded in the
  window's REPORT instead (ledger rows are live deployments only).

## 7. Budgets and ordering

| window | pre-registered budget | order |
|---|---|---|
| 2 L2 equivalence | ~3.5 h (180k dominates: 15 fresh ~180k sends per arm) | first |
| 3 prefill | ~45 min (32 serves × ~10 s + 32 × ~3 s + 2 × ~3 min 126k) | second |
| 4 decode | 240 min (spanl1 protocol) | third |
| 5 deploy + soak | ~60 min (2 × ~21 min rounds + overhead) | last, only if 2–4 green |

Production is served at A at the start and end of every window; each window's first action is a
preflight that refuses to run unless the box is exactly in the expected state (units active,
registration ready, 0 compile errors, program sha == A, device held only by the unit, both arms
assembled on the box with shas verified — the spanl1 lesson).

## 8. Addendum — L2 band correction (2026-12-04, 04:42Z, before any graded request)

The originally pre-registered L2 bands (`[1995, 2010]`, `[32768, 32900]`, `[180000, 181000]`) were
**infeasible by construction for the fixed-overhead probe prompts**: the fit drives the *total*
text to the largest token count ≤ target, and the convergence step is `max(64 chars, ~gap)` ≈
23 tokens, so best-fits land in `[target − ~24, target]` — the 2k needle landed at 1977 on its
first (pre-graded) fit attempt, below `[1995, 2010]`. The spanl1 L2 window (the established L2
instrument) used `±100/±1000/±500` bands for exactly this reason, and its 2k prompts landed at
1976/1990/1996.

**Correction (applied before any graded request, after zero data):** 2k band → `[1900, 2100]`
(the established band), 32k band → `[32668, 32900]`, 180k band → `[179900, 181000]`. Targets, reps, parameters, and all gate rules are unchanged. One count correction in the same
pass: the per-depth key count is 15 (12 main + 1 control + 1 needle + 1 arithmetic), so 45
requests per arm per depth and 270 total (the earlier "14 / 42 / 252" arithmetic in §2 and the
gate text was wrong against its own seed lists; the gate code counts keys from the fitted prompt
files and was always consistent with 15). This is a defect correction in the
pre-registration (the same class as the driver `log`-alias bugfix of 04:41Z), not a
data-informed adjustment: no prompt has been sent for grading, and the fit attempt that exposed
the infeasibility used only non-graded `/tokenize` calls on the arm-A serve.

## 9. Addendum — prefill max_tokens correction (2026-12-04, 12:37Z, before any graded request)

The pre-registered prefill design used `max_tokens 1` for the graded, warm, and confirmation
requests (TTFT = request → first non-empty content-or-reasoning chunk). The first (non-graded)
warm request exposed a server streaming quirk: with `max_tokens 1` the single generated token is
**never emitted as a delta chunk** — the stream is role-chunk, `finish_reason: "length"` with an
empty delta, then the usage chunk (`completion_tokens: 1`, `cached_tokens: 0`), and no chunk
contains content or reasoning_content, so TTFT is unmeasurable on every such request. With
`max_tokens 64` the same prompt streams normally (first delta = the model's first reasoning
token, ~2.5 s after issue).

**Correction (applied before any graded request, after zero graded data):** `max_tokens 1 → 4`
for the 4k graded/warm requests and the 126k confirmation request. The measured TTFT is
unchanged in meaning — the first content-or-reasoning chunk still arrives after prefill plus one
decode step — and the two arms remain identical in shape (same budget, same temperature, same
cap0 decks). The failed warm (`rec=warm`, `ok=false`, 12:35:06Z, arm A) is retained in
`prefill/data/records.jsonl` as the discovery record; it is non-graded and ignored by the gate.

## 10. Addendum — prefill G-P1 prompt-token check correction (2026-12-04, 12:55Z, after the
prefill pair collection, before the gate verdict; data files untouched)

The pre-registered G-P1 / suspect rule compared `usage.prompt_tokens` against the `/tokenize`
fit value ("not the fitted value" → suspect). The collected data show that the chat template
adds a **deterministic +15 tokens** between the fit and the reported usage on every record of
this window (32 graded + 35 warm, both arms, 4,111 reported vs 4,096 fitted) — and the same
+15 appears in the L2 window (2,011 reported vs 1,996 fitted at 2k). The rule as pre-registered
was therefore structurally infeasible: it would have flagged 100 % of records of any window and
returned INSUFFICIENT regardless of the data. (The L2 gate never made this comparison, so the
flaw existed only in the new prefill gate.)

**Correction (mechanical, applied before the first gate run on this data):**
- the template overhead is derived from the window's own records (median of
  `usage.prompt − fitted` over graded + warm; constant check ±0.5)
- the band [4,048, 4,096] applies to the **fitted** value (4,096 ✓), which is the quantity we
  control
- the per-record identity check becomes `usage.prompt == fitted + overhead` (4,096 + 15 =
  4,111 ✓ on all 32 records); any record deviating from that is still an issue/suspect, which
  preserves the rule's actual intent (catch an anomalous prompt size)
- the overhead and the expected reported value are printed in the G-P1 gate output for
  transparency.

No gate thresholds, bands, seeds, pair counts, or statistics changed; the pair data were not
modified.

## 11. Addendum — decode window driver defects and record cleanup (2026-12-04, 13:24–13:29Z,
before any valid decode round was lost)

Three driver/tool defects were found and fixed in the decode window before its measurement
phase completed. None of them touched a graded round that had actually run; every valid round
in `decode/data/rounds.jsonl` was produced by the fixed driver.

1. **Missing `serve_deck.sh`** (commits d06eb9e): the window's serve script existed on the box
   only under `l2/` and `prefill/`; `decode/` and `deploy/` lacked it, and the repo lacked it
   for all four subwindows. The decode chain died at `serve --what A` with "serve_deck.sh
   missing". The identical script was staged in all four subwindow dirs (repo + box).
2. **Stale self-reference** (commit ac50aa8): `decodebd.py` is a relabeled clone of the
   spanl1 window's `spanwin.py`, but its block / re-warm subprocess calls still targeted
   `spanwin.py`. Every round attempt therefore exited rc=2 (file not found) without running;
   two phantom A01 rejections exhausted the 2/arm rejection cap, and the cap-reached exit
   wrote 16 "not run: rejection cap reached" refusal records (A01..A16, 13:21:28Z). The
   fit, the warmup round (wall 1256.1 s), and the budget epoch (13:00:21Z) were all valid
   and untouched.
3. **Record cleanup**: the 16 stale refusal records were removed from `decode/data/rounds.jsonl`
   (exact match: rec=refusal, reason="not run: rejection cap reached", utc=13:21:28Z; backup at
   `decode/data/rounds.jsonl.pre-refusal-cleanup`) and `block --arm A` was re-run with the fixed
   driver. Result: 16/16 valid rounds A01..A16 (13:28–14:07Z), all under the fixed code, within
   the pre-registered budget (deadline 17:00:21Z). The bar decision then ran on the 16 valid
   rounds (A median 189.049 ms/tok, MAD ratio 0.00209 <= 0.025 → bar stays 0.05).
