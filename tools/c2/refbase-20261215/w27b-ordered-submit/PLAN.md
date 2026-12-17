# PLAN — Lane W27-B (implement-qwen4): ordered-submission test for the packing race (+ optional boundary-move deck) — PRE-REGISTERED

Pre-registered 2026-12-17 on venus, **before any round ran on a card** in this window. The only
measurements that precede this file are staging/instrument facts (§2), recorded as such.
Card lane: casper GPU 1 (`loom-serve-gfx12`, :8402) — the only lane touching casper this round.
Production identity held constant: program `534f6e73…`, prepare `3a111c8a…`, model.json
`00c66e64…`, storage `5133094f…`, control `ebe653e0…`, service `a390abcf…`, live deck
`7581042b…` (draft0, rows 4, ctx 196608, max_tokens 8192, prefill 4096, cap 2,
admission_overtakes 0), drop-ins `7c5804bf…` + `4aa49897…`.

## 1. Question

W26-A (`w26a-armd/REPORT.md`) established: at 4 concurrent fresh 1025-token submissions
(t_pre = 4100 > 4096 epoch budget) the packer truncates **exactly one** session to fill the
4096 budget, and **which session is truncated varies across fresh restarts** (D 4100: r1-3
truncate s2, r4 s0; D2 4112: r1-2 s1, r3-4 s2). W22-A: text fingerprints 4 distinct in 6 rounds
at 4×1025 fresh; W25-A: the boundary is the epoch budget 4096 under full occupancy
(rows4@1023 det / @1025 nondet / @1028 nondet; rows2@2048 det / @2049 nondet). W27-A
(concurrent, no card) is analyzing what determines the truncation order.

**Causal prediction under test (H_arrival):** the truncation choice is an **arrival-order race**
between the 4 sessions. Then submitting the 4 sessions in a FIXED deterministic order should fix
the truncated span: the same session shorted every round → 1 distinct fingerprint per ordered arm
(fewer than the control's 4), with a stable per-session repertoire (one session in the truncated
family, three in the full-span family).

**Alternative (H_notarrival):** the packing/truncation order is **not** arrival-dependent (e.g. it
follows plan index order, or an engine-internal race downstream of admission). Then ordered
submission changes nothing: the ordered arms stay at ≥2 (likely 4) distinct fingerprints like the
control, and the race is elsewhere than HTTP arrival order.

**Intermediate outcomes are informative, not failures:**
- A stagger long enough that the first session's prefill completes before the next arrives can
  change the epoch **factorisation** (e.g. s0 alone in epoch 1, s1-s3 in epoch 2 → NO truncation
  at all). That is still arrival-order determinism (no race co-occurs), but it must be reported as
  "no truncation", distinguished via the family map (§4): a session whose sha equals the control
  arm's **fixed**-session sha was packed full-span; a session absent from both control families was
  factorised differently.
- Determinism at one stagger but not another maps the race window (threshold).

## 2. Staging / instrument facts (measured before this file, no card rounds)

| fact | value | how |
|---|---|---|
| casper production state | unit active, `/v1/models` = inkling-4x192k-agent, one loom-serve (PID 2806139 at probe time), llm.loom `534f6e73…`, live deck `7581042b…`, drop-ins `7c5804bf…` + `4aa49897…`, ddir = the two prod files | `ssh` probes 2026-12-17 |
| round cost anchor | ≈18 s/round (restart + registration poll + 4×1025×256 workload) | W22-A `records/casper-log/driver.log` round timestamps |
| control expectation | 4×1025 fresh concurrent = **4 distinct fingerprints in 6 rounds** | W22-A `records/w22a-fp-table-rows4.json` (1025: 6 valid, distinct_fp 4) |
| cut texts | 4×1025 prompts = W22-A pin `f76e7bf6…` (byte-identical copy); 4×2049 prompts = W23-A pin `5aba17b1…` | venus `sha256sum -c` at staging |
| arm-C deck legality | W25-B: `@llm.tokens` catalog range 1..8192; deck field validation happens **at registration** — an 8192 prefill_capacity is accepted or refused by `registration_poll`, refusal ⇒ named restore path | W25-B REPORT; this window tests it, does not assume it |
| workload tool | `w6a_workload.py` `6b142a96…` (W18-B pin) for arms A/C; fork `w27b_stagger.py` `a99c0527…` for arm B (changes pre-registered in its docstring: `--stagger-ms`, `--event-gated`, `t_send_rel`/`t_first_event_rel` receipts, `submit_mode` summary field; all w6a gates kept: prompts-sha, shape ==D, token count ==256, cached==0); selftest PASS 8 groups | venus selftest run at staging |

**Exact-depth cut method:** reuse W22-A's cut for 1025 (verified exact on the service there:
`/tokenize` == 1010 and `usage.prompt_tokens` == 1025, 4/4 prompts) and W23-A's for 2049. This
window **re-verifies on the live instance before the arms**: `cut_verify D` = `/tokenize(cut)` ==
D−15 per prompt, then one `max_tokens=1` chat probe per prompt with `usage.prompt_tokens` == D
(accept ONLY ==). 1025 failure ⇒ abort to restore (mandatory input unproven). 2049 failure ⇒
skip C2 only (named record). Rounds are additionally shape-gated `--pmin D --pmax D`.

## 3. Arms (all: fresh restart per round → registration poll → workload; temperature 0, seed 7,
max_new 256, nsess 4, prompts-sha pinned, cached_tokens==0 receipt; refused rounds do not count)

| arm | submission | depth | N | tool | role / expectation |
|---|---|---|---|---|---|
| A | concurrent (all 4 threads at once) | 1025 | 6 | w6a_workload.py | control: reproduce W22-A/W25-A → expect 4 distinct fps |
| B1 | stagger 250 ms (sends at 0/250/500/750 ms) | 1025 | 6 | w27b_stagger.py | H_arrival ⇒ deterministic within arm |
| B2 | stagger 1000 ms (0/1000/2000/3000 ms) | 1025 | 6 | w27b_stagger.py | threshold mapping vs B1 |
| B3 | event-gated: s(k+1) sent only after s(k)'s first SSE data line (gate timeout 120 s ⇒ named refusal) | 1025 | 4 | w27b_stagger.py | strongest ordering: separates client-level arrival from engine-internal race |
| C1 | concurrent, **prefill_capacity 8192 deck** | 1025 | 6 | w6a_workload.py | OPTIONAL: 4100 ≤ 8192 no overrun ⇒ expect deterministic **if** the boundary moves with prefill_capacity |
| C2 | concurrent, prefill_capacity 8192 deck | 2049 | 4 | w6a_workload.py | OPTIONAL: 8196 > 8192 overrun ⇒ expect nondet if boundary = prefill_capacity |

Arm C mechanics (W22-A window-2 pattern): new deck file
`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w27b-prefill8192.json` (byte-copy of
the live deck, exactly one field changed `prefill_capacity 4096→8192`, JSON-diff-verified,
sha-pinned `46d72f31…`); drop-in = prod `10-variant.conf` `7c5804bf…` with only `--model=` changed
(sha-pinned `94fe09b3…`); installed with sha verify, `daemon-reload`, `stop→reset-failed→start`,
bounded registration poll. **Registration refusal is a result, not a crash**: recorded in
`records/arm-c-refused.json`, production drop-in restored by the same trap path, window continues
to end-verify. Needle sanity (`17 x 23` → `391`) on the 8192 deck before its rounds. Live deck
`7581042b…` is NEVER written; program files never touched (pin re-check at the swap).
Memory bound: sessions are 1025/2049 tokens (tiny vs the deck's 196608 ctx); the risk is the
prefill arena doubling, bounded by the elastic 32256 MiB pool and the registration gate; one
install attempt only, no retries.

Skip guards (elapsed from window T0 at block start): B3 skipped if > 700 s; arm C skipped if
> 1000 s or `WITH_ARM_C=0`. A, B1, B2 are mandatory.

## 4. Fingerprint definition and decision rules (pre-registered)

Per round: per-session text sha = `sha256(content + NUL + reasoning_content)` (recorded by the
workload; the fp table recomputes and must agree or the round is invalid). Round fingerprint =
session-sorted tuple of the 4 shas. Verdict classes (W22-A §4 semantics): `nondeterministic-
observed` ⇔ ≥2 distinct fps among valid rounds; `none-observed` ⇔ 1.

- **Control check (A):** `nondeterministic-observed` expected (W22-A: 4/6 distinct). If A is
  `none-observed`, the window's premise fails on this instance → record, continue B arms (they
  would then be trivially "deterministic" and carry no information), flag the report.
- **H_arrival SUPPORTED** ⇔ A `nondeterministic-observed` AND at least one of B1/B2/B3
  `none-observed` with a stable per-session repertoire (each session one family across its rounds).
- **H_notarrival SUPPORTED** ⇔ A `nondeterministic-observed` AND B1, B2 **and** B3 all
  `nondeterministic-observed` (ordered submission changes nothing).
- **Threshold outcome:** determinism at a longer stagger than a shorter one ⇒ report the mapping
  (which stagger levels fix it) — the race window is between them; H_arrival still supported in
  the fixed sense but the client-side stagger must exceed the admission race window.
- **Factorisation-change outcome:** an ordered arm is `none-observed` but its fixed shas do NOT
  match the control's fixed-session shas (§5 family map) ⇒ ordered submission avoided truncation
  by re-batching (e.g. one session per epoch). Report as "deterministic, no truncation — different
  factorisation", distinct from "deterministic, same session truncated".
- **Truncated-session identification:** control A's per-session families split into fixed shas
  (packed full-span in every control round) and variable shas (the rotation). Which control
  session is variable is itself data (W26-A: s2 or s0 at D 4100). For each B arm: per session,
  stable sha? equal to the control fixed sha for that session? The family map (§5) answers both.
- Power note: N=6 with the W20-A empirical repertoire gives ≈99.997% power to detect
  `nondeterministic-observed` when the true repertoire is rich (W22-A §4); a `none-observed`
  verdict at N=6 for an arm whose control shows 4/6 is strong evidence of determinism, not of
  small-N luck. B3 at N=4 is the weakest arm (W21-A arithmetic: P(all same) ≈ 0.15% under a rich
  repertoire); its `none-observed` is read with that in mind.

## 5. Analysis tools

- `w6a_workload.py` `6b142a96…` (arms A, C1, C2) and `w27b_stagger.py` `a99c0527…` (arms B1-B3) —
  rounds, all gates above.
- `w22a_fp_table.py` `e82ad37c…` (W22-A pin) — per-arm fp tables: per-round fingerprint, per-session
  families, pairwise agreement (run per arm directory; round files named `x4_<depth>_<r>.json`).
- `bin/w27b-map-families.py` (new this lane; venus-side) — cross-arm per-session family map:
  control fixed/variable classification + per-arm stable sha + match-against-control-fixed +
  achieved t_send spreads. Descriptive only.

## 6. Budget

Anchors: W22-A ≈18 s/round; W26-A whole window 146 s. This window: 22 mandatory rounds
(A 6 + B1 6 + B2 6 + B3 4) ≈ 7 min + cut verifies ≈ 2 min + optional arm C (install + 10 rounds +
2049 cut verify) ≈ 6 min + restore/verify ≈ 2 min ⇒ **≈ 15-18 min card time**, inside the lane
window. Guards: §3.

## 7. Restore / verify obligations

Arms A/B1-B3: verify-only (no files swapped). Arm C: drop-in swapped and restored byte-identical
(sha `7c5804bf…` re-checked after restore); live deck `7581042b…` never written; program files
never written (pin re-check at swap). End state verified by: six package pins + live deck + both
drop-ins + ddir contents exactly `10-variant.conf 20-stop-timeout.conf` + no stray `.new` + unit
active + `/v1/models` ready + needle `17 x 23` → `391` via the pinned independent
`w20d-restore-verify.sh` (`b8a4e2a2…`) — PLUS an independent venus read-back over a separate ssh
(pins, deck, drop-ins, unit state, /v1/models) recorded in `records/venus-readback.txt`. Trap-
guarded restore on every exit path while the swap is active. Never GPU 0, never
`loom-serve-qwen35`, never `casper-gpu-api`; the only service action is `systemctl` on
`loom-serve-gfx12`; stray processes killed by PID only, never by name pattern.

## 8. Stop reasons (fail closed)

pin mismatch (six files / live deck / staged tools / cut files / arm-C deck / arm-C drop-in) at
preflight or end; registration failure after any restore restart; a second loom-serve on the
device; cut-exactness failure at 1025 (abort to restore); any sign of program/package mutation
(mid-window pin re-check at the arm-C swap); global cap breach (guards skip optional arms;
restore first). Arm-C registration refusal: recorded result + restore, not a window failure.

## 9. Staged tools and records

Staged to casper `stage/` with a `PINS` file (sha-per-line, verified at preflight):
`w6a_workload.py` `6b142a96…`, `w27b_stagger.py` `a99c0527…`, `registration_poll.py` `06a41442…`,
`w20d-restore-verify.sh` `b8a4e2a2…`, `w22a_fp_table.py` `e82ad37c…`,
`scan/pin-1025/prompts.json` `f76e7bf6…`, `scan/pin-2049/prompts.json` `5aba17b1…`,
`w27b-prefill8192-deck.json` `46d72f31…`, `w27b-prefill8192-dropin.conf` `94fe09b3…`,
`cut-shas.txt` `1350c5ca…`; driver `bin/w27b-driver.sh` `242b9316…` (sha recorded at staging;
run with `PIN_P8192_DECK`/`PIN_P8192_DROPIN`/`WITH_ARM_C` env pins).

Records (this lane, `w27b-ordered-submit/records/`): `preflight.json`, `cutverify-<D>.json/.log`,
per-round JSONs (`scanA|scanB250|scanB1000|scanBEG|scanC8192/<depth>/x4_<depth>_<r>.json`),
`w27b-fp-table-<arm>.json/.md`, `w27b-family-map.json/.md`, driver log, `pins-after.txt`,
`restore-verify.txt`, `venus-readback.txt`, `staging-shas.txt` (venus), verdict JSON.
No git commit (task instruction).