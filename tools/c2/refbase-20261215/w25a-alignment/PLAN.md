# PLAN — Lane W25-A Window 1: alignment probes (C1 lead) — PRE-REGISTERED

Lane W25-A (implement-qwen4), 2026-12-17. Card: casper GPU 1 only (`loom-serve-gfx12`, :8402).
Frozen before any cut generation, staging, or round. This is the pre-registration the task
requires ("pre-register your predictions table before running").

## 1. Question

W24-B (`../w24b-determinism-boundary/REPORT.md` §2 C1): the observed nondeterministic multi-span
epochs are exactly {t=4100 (rows4/nsess4/D1025), 4104 (rows4/D1026), 4098 (rows2/nsess2/D2049)} —
every one with t = nsess×depth > 2048 and t mod 16 ≠ 0. The program's flash2 family promises
`multiple_of(%tokens_arg, 16)` (8 kernels; `index.assume` is not an executable check → silent UB
on violation). Two competing models:

- **G — W23-A joint geometry rule** (fit, not theorem): nondet iff `depth > 4096/rows ∧ rows ≥ 2 ∧
  nsess == rows`. Under G, depth 1023 (rows4) and 2047 (rows2) are **deterministic**.
- **C1-A — task alignment hypothesis**: multi-span epoch with `t > 2048 ∧ t mod 16 ≠ 0` is
  **nondeterministic** (broken 16-alignment contract), regardless of the depth boundary.

Known data that stresses C1-A (recorded here so the verdict cannot be fitted afterwards):
W23-A B2 (rows4, nsess=2, D=1025 → t=2050 > 2048, mod16=2) measured **det 4/4**. So C1-A's
`t>2048` threshold already has one counterexample; A1/A2 test it at two more points. Also
recorded: all three observed nondet products exceed the 4096 epoch budget (host splits them into
epoch1=4096 + continuation t∈{2,4,8}); A1 (t=4092) and A2 (t=4094) do **not** — they are single
epochs under the budget, so they also separate "unaligned t anywhere" from
"unaligned continuation only".

- **C2 — unfair/unequal span fill**: only unequal span lengths fan out. A1 spans are symmetric
  [1023×4], A2 [2047,2047] (assumption: packing is symmetric for equal depths; flagged, not
  measured) → C2 predicts **det** for both.

## 2. Arms and pre-registered predictions

Exact-cut method = W22-A/W23-A (tokenizer `a45fdc4e…`, base prompts `9beebe04…`, ids[:D−15],
round-trip asserted; per-text service receipts `/tokenize == D−15` and `usage.prompt_tokens == D`,
accept `==` only). Fingerprint = per-session sha256(content+NUL+reason), session-sorted tuple
(`w22a_fp_table.py e82ad37c…`). Fresh restart per round; T=0, seed 7, 256 max tokens; verdict:
≥2 distinct fingerprints in N rounds = **nondeterministic-observed**, 1 = **none-observed**
(power caveats as W23-A §Interpretation.4: N=6 ≈ 99.997% at the W20-A repertoire rate; a
none-observed arm cannot exclude a low-rate deviation).

| arm | deck | rows | nsess | D | t=nsess·D | t mod 16 | N | G predicts | C1-A predicts | C2 predicts |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | live rows4 `7581042b…` (as-is) | 4 | 4 | **1023** | **4092** | 12 | 6 | det | **nondet** | det |
| A2 | rows2 `18c0c02b…` (drop-in swap) | 2 | 2 | **2047** | **4094** | 14 | 6 | det | **nondet** | det |
| A3a | live rows4 as-is | 4 | 4 | 1024 | 4096 | 0 | 6 | det | det (aligned control) | det |
| A3b | live rows4 as-is | 4 | 2 | 1023 | 2046 | 14 | 4 | det | det (t<2048) | det |

A3a is the known-det control at t=4096 (W22-A measured 6/6 det; re-run in-window as the
instrument control). A3b tests the t-threshold itself below 2048: if A3b is nondet, the threshold
is not 2048 — but then W23-A B2 (t=2050, det) becomes the anomaly instead; either way A3b is
reported against both readings. A3 arms are budget-optional (skipped with a record if the global
cap fires).

Execution order (minimizes deck swaps): A1 → A2 (swap in rows2 deck; trap-guarded restore on any
exit path) → A3a → A3b → restore → pinned verify. Global cap 2100 s checked at each block start;
the cap may only skip A3 arms, never A1/A2 (if A1 finishes and the cap has fired before A2 can
start safely, the window records `not_attempted` for A2 rather than starting a swap near the cap).

## 3. Stop reasons

Any of: production pin mismatch; staged pin mismatch; cut_verify not `exact`; registration
timeout; refusal on any round; second loom-serve on the device; needle failure on the rows=2
deck; restore-verify rc ≠ 0. On any stop: restore the production drop-in (trap-guarded), verify,
report verbatim. Never GPU 0, never `loom-serve-qwen35`, never `casper-gpu-api`.

## 4. Instrument pins (frozen at plan time; re-verified at staging)

| file | sha256 |
|---|---|
| tokenizer.json | `a45fdc4e7e66a035de236d2694742fed5645327051caace5f8312013a879f9b1` |
| prompts_base.json | `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` |
| w6a_workload.py | `6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d` |
| registration_poll.py | `06a414420630c85e107a93d70e890531fbefdc2f85c8ef6952ffbde51d307725` |
| w20d-restore-verify.sh | `b8a4e2a2c0dc15bad626f78be6f715e6be697838d2891f123e655b7901384a25` |
| rows2 deck (casper-side evidence copy) | `18c0c02bc2f9b494ea828162fa2fd92be97fd0fccc2118349fa23a5c1c552d30` |
| rows2 drop-in | `183974f5b0efe7116ae662b7517aec21d7565bfc878b74b254aaedc48b05bc02` |
| live deck | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` |
| prod drop-in | `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` |
| program pins | llm `534f6e73…`, prepare `3a111c8a…`, control `ebe653e0…`, service `a390abcf…`, storage `5133094f…`, model.json `00c66e64…` (full literals in driver) |
| driver template | `w23a-driver.sh 20b9fd69d28a0655bcf5ce72fca26e6917aea999b82d64779699a5490e4b3498` |
| fingerprint scorer | `w22a_fp_table.py e82ad37c60183b3d29c021ba8f9f557cd1c70d0eb627ec8aadfef14561c8af02` |
| cut generator | `w23a-cut.py` (reused unmodified; sha recorded in records/) |
| tokenizer venv | `w22a-exact-bisect/work/venv` (tokenizers 0.23.3) |
## 5. Extension A4 — appended 2026-12-17T01:57Z, AFTER A1/A2/A3a/A3b completed (all
none-observed) and BEFORE A4 runs. Motivation: A1/A2 refuted C1-A; the surviving pattern in all
prior data is that every observed nondet product exceeds the 4096 epoch budget (continuation
epoch exists, length c = t − 4096 ∈ {2,4,8}, all unaligned). Depth 1028 rows4/nsess4 is the
cheapest cut that separates the two survivors:

| arm | rows | nsess | D | t | c=t−4096 | t mod 16 | geometry rule G | C1-A (task) | H-cont (overflow+alignment) |
|---|---|---|---|---|---|---|---|---|---|
| A4 | 4 (as-is) | 4 | **1028** | **4112** | **16** | **0** | **nondet** (1028>1024) | det (mod16=0) | det (aligned continuation) |

N=6, same protocol. As-is deck only, no swap. If A4 = none-observed, G is refuted at its own
boundary and the continuation family survives; if A4 = nondeterministic-observed, G survives and
the mod-16 coincidence deepens.
