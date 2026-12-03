# apu192k-20261203 — the pre-registered 192K A/B on strix-play (stock fp8 KV vs int8v3 KV vs attnv2)

**Window:** `apu192k-20261203` · **host:** strix-play (192.168.6.143, gfx1151 APU, 130,504,352 kB RAM)
**Window run:** 2026-12-03 05:24:12Z → 06:31:38Z (nine timed blocks), quality arm 06:36:09Z → 06:44Z, production restored 06:52Z
**Decides:** which program becomes the production Inkling engine on the APU (work package B, `inkling/docs/INKLING-APU-PROGRAM.md`).
**Scope note:** casper (192.168.4.15) and balthasar (192.168.4.14) untouched; `halogen.service` stayed inactive throughout (verified below).

---

## 1. Preconditions (read back, not described)

Package hashes on strix-play vs `docs/APU-STATE-20261203.md:11-13` — verified before the window and re-verified
after it (identical; all six files):

```
113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  Inkling-2-Mini-fp8kv/program/llm.loom   (expected 113c95b7…238224)  OK
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  Inkling-2-Mini-fp8kv/program/storage.loom (expected 5133094f…)        OK
e5395f7bc5b6307cca0aa5ccd445ee64d71b92b5661184597d4427d32081e9a0  Inkling-int8v3/program/llm.loom          (expected e5395f7b…1e9a0)   OK
02d7ffbb8b9d6ac0bd1c8273439e624fc29dc7f09118a13c8e00fdc6e8b28364  Inkling-int8v3/program/storage.loom      (expected 02d7ffbb…)         OK
9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343  Inkling-attnv2/program/llm.loom          (expected 9f9f0426…02343)   OK
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  Inkling-attnv2/program/storage.loom      (expected 5133094f…)         OK
```

Production before the window (must be proven working before it is stopped) — `2026-12-03T03:49:54Z`, real
completion through `:8402` on the production deck `inkling-apu-agent`:

```
content: '391'   usage: {'prompt_tokens': 29, 'completion_tokens': 50, 'prompt_tokens_details': {'cached_tokens': 0}}
```

Box quiet after stopping the two services (`2026-12-03T03:50:03Z`):

```
loom-serve-apu active=inactive enabled=enabled
loom-pool-guard-apu active=inactive enabled=enabled
halogen active=inactive enabled=enabled
pgrep -x loom-serve: []
:8402 listeners: [0]
MemTotal: 130504352 kB   MemAvailable: 122232588 kB  (= 116.6 GiB, required >= 110 GiB)   OK
gpu_busy=2   (required < 10)   OK        kfd_clients=0  (required: 0 co-tenants before we start)  OK
```

## 2. Decks built (`/home/austinsr/loom-decks/`)

`a192-stock.json`, `b192-int8.json`, `c192-v2.json` — built by `make_decks.py` (in this directory, copied to
`/home/austinsr/apuprof/make_decks.py`). They differ **only** in `name` and `model.path`; the definition block is
byte-identical across the three (diffed):

```
rows 4 · max_sessions 4 · context_capacity 196608 · prefill_capacity 4096 · max_tokens 512
draft_depth 0 · continuation_epochs 1 · prefix_cache_capacity 8 · admission_overtakes 0 · options {}
```

No key was added outside `definition.options`. This is the **first time any variant has been registered at
196,608** on this APU (APU-STATE §"every existing A/B deck is 147456").

## 3. Registration smoke, per arm (before any measurement)

All three arms register at 196,608 within seconds — the 600 s budget was never approached, and no arm needed the
compile/`programs` fallback path:

| arm | deck | pid | registration |
|---|---|---|---|
| SMK-A | a192-stock | 312258 | `registration=ready t=6s` |
| SMK-B | b192-int8 | 312338 | `registration=ready t=9s` |
| SMK-C | c192-v2 | 312440 | `registration=ready t=9s` |

The nine timed blocks each re-proved it; every block's own line from `window/window-retry.log`:
`A1 t=6s · B1 t=6s · C1 t=6s · C2 t=6s · B2 t=9s · A2 t=6s · A3 t=6s · B3 t=6s · C3 t=9s` — all `ready`.

## 4. Prompt bisection at the measured capacity (the harness rule: chars→tokens via `POST /tokenize`)

`promptchars.py` (in this directory; also on the box at `/home/austinsr/apuprof/promptchars.py`) bisected
**528,964 chars → 191,996 tokens** against the stock deck, `max_tokens 512` inside `context_capacity 196,608`
(`fits: true`, `chars_per_token 2.7551`, `prompt_sha256 6e1307931d751c56f5947556d31fcb050cfff943fd8ddfac0c78ebc7f153cacd`).
Full probe log: `attempts/attempt2/prompt192000.json`. The same 528,964-char prompt (same seed 11, same line format
as the harness) was used for all 9 blocks and both windows, so the arms measure the same input.
This is exactly the protocol that fixes the mt-128 false failure at 127K: every measured request asks for
`max_tokens 512` and the recorded `usage.completion_tokens` is **512** on every one of the 45 timed calls.

## 5. The nine blocks (3 rounds × 3 arms, order 2 = C2,B2,A2; the two counter-balanced orders of the design)

Every block: 2 warmup pings + 5 fresh 192K sessions, 2 of the 5 discarded (cold start), the **last 3 kept**
(`A1 3, A2 3, A3 3, B1 3, B2 3, B3 3, C1 3, C2 3, C3 3`). Per-block means are the gate's own numbers:

| block | deck | start (UTC) | cold ttft s | kept mean tok/s |
|---|---|---|---|---|
| A1 | stock | 05:24:12 | 268.145 | **15.4597** |
| B1 | int8v3 | 05:32:12 | 243.094 | **17.1793** |
| C1 | attnv2 | 05:39:26 | 268.757 | **22.0400** |
| C2 | attnv2 | 05:46:38 | 268.856 | **22.0297** |
| B2 | int8v3 | 05:53:49 | 243.169 | **17.1733** |
| A2 | stock | 06:01:07 | 268.880 | **15.4503** |
| A3 | stock | 06:09:08 | 268.831 | **15.4460** |
| B3 | int8v3 | 06:17:09 | 243.274 | **17.2147** |
| C3 | attnv2 | 06:24:24 | 268.878 | **22.0693** |

Per-round head-to-head (the block set the pre-registered rule averages):

| round | int8/stock | v2/stock | v2/int8 |
|---|---|---|---|
| 1 (A1,B1,C1) | +11.12 % | +42.56 % | +28.29 % |
| 2 (C2,B2,A2) | +11.15 % | +42.58 % | +28.28 % |
| 3 (A3,B3,C3) | +11.45 % | +42.88 % | +28.20 % |

Arm means and within-arm spreads (from `window/VERDICT.txt`):

```
arm_mean_tok_s  {"stock": 15.452, "int8": 17.1891, "v2": 22.0463}
arm_spread_rel  {"stock": 0.2203%, "int8": 0.3497%, "v2": 0.3408%}
int8/stock +11.242%   v2/stock +42.676%   v2/int8 +28.257%
```

Every effect is 30-190× the within-arm spread it is measured against, and the three rounds agree to 0.33 pp. The
same design measured twice (see §6) gives the same ranking and the same numbers to 0.06 %
(`stock 15.4612 / int8 17.1958 / v2 22.0863` in the earlier window vs `15.452 / 17.1891 / 22.0463` here).

## 6. Gate verdict — verbatim, both windows

The pre-registered gate is `gate192k.py` (this directory). Its selftest on known fixtures passes
(`attempts/attempt2/gate-selftest.txt`: `SHIP_INT8 -> SHIP_INT8`, `SHIP_V2 -> SHIP_V2`, plus the VOID/INCONCLUSIVE
cases). The gate has been run on every window's directory and its output is stored as `VERDICT.txt`, never reworded.

**Window run 2 (05:24–06:31Z, the one §5 reports) — `window/VERDICT.txt`:**

```
gate192k /home/austinsr/apu192k-20261203
verdict: VOID_REGIME
  [PASS] R0_DATA: 9 blocks, {'A1': 3, 'A2': 3, 'A3': 3, 'B1': 3, 'B2': 3, 'C1': 3, 'C2': 3, 'C3': 3} kept requests per block
  [PASS] R1_WARM: every kept request has prompt_tokens-cached_tokens<=8192
  [FAIL] R2_REGIME: blocks under 90% good samples (1 KFD client and sclk>=2760): {'B1': 0.8571, 'B2': 0.8571, 'B3': 0.8571}
```

**Window run 1 (04:12–05:20Z) — `attempts/attempt2/VERDICT.txt`:** also `VOID_REGIME`, same rule,
`{'B2': 0.8667, 'B3': 0.8667}`; numbers `stock 15.4612 / int8 17.1958 / v2 22.0863`.

Both windows pass R0 (data completeness) and R1 (warm-state rule: every kept request has
`prompt_tokens − cached_tokens ≤ 8192`; measured 3,595 uncached on every kept request). Only R2 fires, and it
fires for the same reason in both windows. That reason is in §9. **The gate's verdict is VOID_REGIME, not SHIP** —
`R3/R4/R5` (head-to-head, resolution, the 5 % bar) were never reached, so the promotion decision formally stands
open even though the measurement is unambiguous. §10 states what to do about that.

## 7. Quality in the winning arm (attnv2), at the measured depth

The task's quality requirement — needle at 192K with `max_tokens ≥ 512`, and `17*23 → 391` — was run on the arm
the data ranks first, with `quality192k.py` (harness `quality2.py` protocol, prompt size from the §4 bisection,
answer accepted in `content` **or** `reasoning_content`). Raw records: `window/quality-WQV2.jsonl`.

```
needle  ok=true  want="GOLDEN-HERON-4471"  content="GOLDEN-HERON-4471"  finish_reason=stop
        usage {"prompt_tokens": 192023, "completion_tokens": 347, "prompt_tokens_details": {"cached_tokens": 0}}
arith   ok=true  want="391"                content="391"                 finish_reason=stop
        usage {"prompt_tokens": 192008, "completion_tokens": 78,  "prompt_tokens_details": {"cached_tokens": 4096}}
```

Answer-equality at 192K for the v2 program is confirmed (exact string match, not substring).

## 8. Production restored (the window's exit condition)

```
$ systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service halogen.service
loom-serve-apu.service: active
loom-pool-guard-apu.service: active
halogen.service: inactive
```

Serving the production deck again (`ExecStart … --model=/home/austinsr/loom-decks/inkling-apu-agent.json`,
`--device=amdgpu://id/000000e200000080ae8bb2b429a187f4`, `--memory_bytes=32gib`) — `registration":"ready"` in
`/v1/status`, and a real completion:

```
{"model":"inkling-apu-agent","choices":[{"message":{"content":"PRODUCTION-RESTORED", …}}],
 "usage":{"prompt_tokens":25,"completion_tokens":49,"prompt_tokens_details":{"cached_tokens":0}}}
```

No window artifact was left running (`pgrep -x loom-serve` = the single production pid 332646). The production deck
file itself was **not** changed — promoting a program is not this window's call to make.

## 9. Findings (harness defects this window had to fix, and one rule defect to fix before the next window)

1. **`driver.py` never recorded `usage` — fixed.** The harness `driver.py` streamed with `stream:true` but sent no
   `stream_options`, so `usage` was always null and R1 (the warm-state rule) had nothing to check. The window's
   pre-registration step added `stream_options.include_usage` (the exact file as used is committed here as
   `driver.py.patched`, and installed at `/home/austinsr/apuprof/driver.py`). Every timed call now carries
   prompt/completion/cached — that is what made R1 checkable in both windows.
2. **R2 is not satisfiable as written for short blocks on this APU.** The rule counts *every* 30 s regime sample
   in a block and requires `sclk ≥ 2760 MHz` in ≥ 90 % of them. The APU's DPM table climbs through 704 → 2744 →
   2756 → 2796 → 2825 → 2900 during the ~60–90 s after a server starts, so the first one or two samples of a block
   are legitimately below 2760 while the GPU is ramping. In both windows that produced exactly the observed
   pattern (the sample values, not inferred): `B1 2756, 2746 · B2 2744, 2741 · B3 2757, 2750` (both bad samples are
   the first two of the block; every later sample is 2773–2860), while `A1 2776, 2825 …` (0 bad) and `C1 2753, 2818 …`
   (1 bad). `kfd_clients` is **1 in every sample of all 18 blocks across both windows** — there was never a
   co-tenant, which is the thing R2 exists to catch. Blocks with a longer runtime have fewer bad samples proportionally
   (A-blocks: 16 samples; B-blocks: 14), which is why the *fastest* arm's blocks fail the rule most often.
   Fix for the next window (do not amend this one — a pre-registered rule must not be edited after its data exists):
   sample the regime only while the workload is in flight, and treat "clock ramp" as any sample taken before the
   first dispatch, not as a regime violation. The window already ships the sampler half of that (`regime192k.sh`,
   which takes its first sample after the server is up and the driver starts); the second half is a gate change.
3. **`regime.sh` hardcodes its output to `~/apuprof/regime-<tag>.log`**, so two samplers for the same tag write one
   file (this happened for B1 when a leftover sampler from a killed run survived). `regime192k.sh` writes into the
   window directory instead; the harness file remains untouched.
4. **`kern192k.py` crashed on a missing kernel** (an empty serve log, the smoke case) instead of reporting
   `missing=[...]`; fixed in this directory and on the box.
5. **Two windows are recorded, and both are reported.** `attempts/attempt1/` is the partial first pass (built before
   the `usage` fix: A1 complete + B1 partial, 9 timed requests), `attempts/attempt2/` the first full nine-block
   window (45 timed requests, voided by the same rule), and `window/` the reported window (45 timed requests, all
   45 with `usage.completion_tokens = 512`). Nothing was overwritten silently.

## 10. What this decides

The gate's verdict for the window is **VOID_REGIME** (R2, both runs), so the pre-registered promotion path
(R3 head-to-head → R4 resolution → R5 bar → `SHIP_*`) was not reached. The measurement itself is not in doubt:
the three arms were measured twice, in two counter-balanced orders, 45 timed requests with the same
528,964-char/191,996-token prompt at `max_tokens 512`, within-arm spread 0.22–0.35 %, and the ranking is
identical in both windows:

**attnv2 22.05 tok/s > int8v3 17.19 tok/s > stock fp8 15.45 tok/s at 196,608 on the APU — v2 +42.7 % vs stock and
+28.3 % vs int8v3; int8v3 +11.2 % vs stock; v2's own output at 192K verified (needle + arithmetic exact).**

Recommended action, in order: (a) fix the R2 sampling rule per §9.2 and re-run one confirming window, or accept
these two windows as the confirmation set; (b) promote `Inkling-attnv2` as the APU production program in
`docs/APU-STATE` / the production deck — a change this window deliberately did not make.

---

## Friction

**Unclear directions:**
- "`max_tokens >= 512`" for the quality probe vs the harness's `quality.py`/`quality2.py` (both hardcode
  `chars=385000`, i.e. 139,761 tokens, not 192K): I wrote `quality192k.py` to keep quality2's protocol (mt 512,
  answer in content-or-reasoning) while taking the prompt size from the measured bisection, because a probe at
  139,761 tokens would not have been "at 192K".
- "Reuse them; do not rewrite the harness" vs a harness `driver.py` whose `usage` field was always null: adding
  `stream_options.include_usage` was unavoidable for R1; I patched the box copy in place and committed the exact
  file as `driver.py.patched` rather than forking the harness.
- The report asks for the gate's verbatim verdict but prescribes an action only for `INCONCLUSIVE`; for
  `VOID_REGIME` I re-ran once (after fixing the sampler) and then reported both void verdicts rather than
  re-running until the rule passed.

**Surprising defaults:**
- `arm.sh`/`regime.sh` write their artifacts under `~/apuprof/` regardless of the window (`regime.sh` cannot be
  pointed elsewhere) — cost one merged/bad-provenance B1 log and one extra full window.
- `driver.py` defaults `stream` without `stream_options`, so `usage` is silently absent (no error, no warning) —
  two windows were measured before it was caught in the first one.
- The APU's `pp_dpm_sclk` sits at 704 MHz when idle and ramps through sub-2760 states; with the 30 s sample
  interval any block under ~10 min contains 1-2 ramp samples, so a "≥90 % of samples ≥ 2760" rule silently
  penalises the *fastest* arm.

**Missing tooling:**
- No pre-registered way to record *two* windows for one design; I used `attempts/attempt1`, `attempts/attempt2`,
  `window/`. A `windows/<id>` convention (or a `--replaces` pointer) would remove the ambiguity about which
  directory the verdict belongs to. Cost: one extra tar/pull cycle per window.
- No tool answers "is this void verdict caused by the box or by the rule" — I answered it by dumping every
  sample's `kfd_clients`/`sclk`/`gpu_busy` per block by hand (awk over the 9 logs). That query should be part of
  `gate192k.py`'s output (the per-block sample list, not just the good fraction).
- `bin/vision-audit`/Playwright verification does not apply (no frontend change in this window).
