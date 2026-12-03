# apu-concurrency-20261203 — attnv2 promoted to APU production, then the four-session concurrency milestone

**Host:** strix-play (192.168.6.143, gfx1151 Strix Halo APU, `MemTotal 130,504,352 kB`, GTT 124.46 GiB).
**Window:** 2026-12-03 06:54:32Z → 08:04:21Z.
**Scope:** casper (192.168.4.15) and balthasar (192.168.4.14) untouched; `halogen.service` on strix-play stayed inactive throughout (verified §5).
**Acts on:** `tools/c2/apu192k-20261203/REPORT.md` — at 192,000 measured tokens, one row: stock fp8 **15.452** tok/s, int8v3 **17.189** (+11.24 %), **attnv2 22.046 (+42.68 % vs stock, +28.26 % vs int8v3)**, reproduced across two counter-balanced windows; the gate's own verdict was `VOID_REGIME` (an unsatisfiable clock-ramp rule; `kfd_clients` was 1 in 100 % of samples — there was never a co-tenant). That report explicitly leaves the promotion open (§10); this window performs it.
**Decides:** the `inkling/docs/INKLING-APU-PROGRAM.md` decisive benchmark — "four sessions, shared 40–48K head plus per-agent tails to 188,000 tokens, production deck, `draft_depth 0`".

Paths are written `$HOME/...` (= `/home/austinsr` on strix-play); no absolute home directories in this file.

---

## Headline numbers

| run | deck / pool | rows × measured tokens | ok | TTFT per row | decode tok/s per row | wall s | pool committed after | MemAvail trough | registration after |
|---|---|---|---|---|---|---|---|---|---|
| `smoke` | v2 / 32 GiB | 4 × 1,196 | 4/4 | 2.999–3.036 s | 27.748–28.103 | 4.11 | 22.6285 GiB | 97,958,336 kB | ready |
| `b48` | v2 / 32 GiB | 4 × 47,996 | **4/4** | 157.814–157.959 s | 13.797–13.881 (**55.36 aggregate**) | 162.43 | 26.6285 GiB | 93,721,964 kB | ready |
| `b192` | v2 / 32 GiB | 4 × 191,996 | **0/4** | 850.12 s ×3 (0 chunks), 1 × `RemoteDisconnected` | – | 850.13 | 30.6250 GiB (peak 30.816, cached 25.9911) | 89,347,204 kB | **failed, `code 8`** |
| `b192` retry | v2 / **48 GiB** | – | **never started** | – | – | – | – | – | **compile refused `TARGET/059`** |
| `head144` r1 | v2 / 32 GiB | 4 × 143,993 | **0/4** | 736.35 s ×4 (0 chunks) | – | 736.36 | 30.6875 GiB (peak 30.8785, cached 25.9384) | 89,340,276 kB | **failed, `code 8`** |
| `head144` r2 | v2 / 32 GiB | 4 × 146,990 | 0/4 | – | – | 0.01 | (unchanged) | 89,419,220 kB | `503 model residency is waiting for capacity` |
| `head96` r1 | v2 / 32 GiB | 4 × 95,993 | **4/4** | 406.024–406.130 s | 9.201–9.256 (**36.92 aggregate**) | 412.83 | 28.1910 GiB | 92,006,812 kB | ready |
| `head96` r2 | v2 / 32 GiB | 4 × 98,990 | **4/4** | **28.410–28.414 s** | 9.048 ×4 (**36.19 aggregate**) | 35.27 | 28.8785 GiB | 91,270,032 kB | ready |
| final probe | v2 / 32 GiB | 1 × 31 | 1/1 | 2.26 s | – | 2.26 | 18.4410 GiB | 115.90 GiB | ready (`17*23 → "391"`) |

**The three answers the task asked for:**
1. **attnv2 is promoted and proven serving** (§1): deck `inkling-apu-agent-v2`, `registration ready`, `context_length 196608`, `pinned true`, `17*23 → 391`.
2. **4 × 48,000 measured** (13.8 tok/s per row, 55.36 aggregate) and **4 × 192,000 refused** — not with a slow run but with the server's registration going `failed`, `error.code 8` `"model residency is waiting for capacity"`; the pool it needed is ~34.7 GiB and **32 GiB is the ceiling this program can address** (48 GiB does not compile), so the refusal cannot be fixed by the instructed retry. **4 × 144,000 also refuses; 4 × 96,000 / 4 × 99,000 are the largest four-row configuration measured to work.**
3. **Warm turns hit the cache**: in `head96` round 2 every session reported **`cached_tokens` 94,205–94,208 against a 99,005-token prompt** (95.2 %), TTFT fell from 406.0 s (cold) to **28.41 s** (warm). The gate's "< 5 s warm TTFT" is **not met** — see §3.

---

## 1. PART 1 — the promotion

### 1a. Packages verified on the box before the deck was built

```
9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343  $HOME/models/Inkling-attnv2/program/llm.loom      (expected 9f9f0426…02343)  OK
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  $HOME/models/Inkling-attnv2/program/storage.loom  (expected 5133094f…)        OK
113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  $HOME/models/Inkling-2-Mini-fp8kv/program/llm.loom (the deck being replaced)     OK
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  $HOME/models/Inkling-2-Mini-fp8kv/program/storage.loom (unchanged by the swap)  OK
```

`storage.loom` is byte-identical across the two packages, exactly as `docs/APU-STATE-20261203.md:9-13` states. That fact is what makes the measured pool geometry comparable across the swap — and §1e uses it.

### 1b. The deck — `$HOME/loom-decks/inkling-apu-agent-v2.json`

Built from `inkling-apu-agent.json` by substituting exactly two fields, so the capacity fields are literally the old file's bytes rather than a re-typed copy:

```
sha256  new  c9c97e0b9d54c704fa2e20cfed66a4b5c567082f735f6fcd6e964376336df97c
sha256  old  c5ac5d7ee33d03ef61aa6644da706262c39f426278f5094f4b6797b3bd9db847   (kept on disk; nothing deleted)

$ diff $HOME/loom-decks/inkling-apu-agent.json $HOME/loom-decks/inkling-apu-agent-v2.json
2c2
<  "name": "inkling-apu-agent",
>  "name": "inkling-apu-agent-v2",
4c4
<   "path": "$HOME/models/Inkling-2-Mini-fp8kv/model.json",
>   "path": "$HOME/models/Inkling-attnv2/model.json",
```

`rows 4`, `max_sessions 4`, `context_capacity 196608`, `prefill_capacity 4096`, `max_tokens 16384`, `draft_depth 0`, `continuation_epochs 1`, `prefix_cache_capacity 8`, `admission_overtakes 0`, `preset chat`, `programs source`, and the whole `options.notes` rationale block are unchanged. Nothing was "improved" in the same change.

### 1c. Two units had to move; the task names one

`loom-serve-apu.service` is repointed via its `ExecStart --model=`. The **pool guard also hard-codes the model id** (`--model inkling-apu-agent`) and resolves it through `/v1/status → data[].id`; left alone it logs `state=model_absent` and stops pinning, trimming and restarting — i.e. the promotion would have silently left production unsupervised. Both units were repointed, each backed up with a sha sidecar first:

```
b3d7ee778af7347269e419e784e72584fece7d1720e041da61a46b735319aa1b  $HOME/deploy-backups/loom-serve-apu.service.pre-attnv2.20261203T065432Z
137ad277f66de8b9ac55798070830aceb3a99b6370915bff4d0dfece430a9db0  $HOME/deploy-backups/loom-pool-guard-apu.service.pre-attnv2.20261203T065432Z
1ed08a87acc507ac8c3af0da346eca2eb8ed670dbb698e463b3a4eeb6491bb75  $HOME/deploy-backups/loom-serve-apu.service.pre-48gib.20261203T072633Z
```

serve unit — 3 changed lines (`Description`, `Documentation`, `ExecStart`):

```
-Description=loom-serve 0.3.0 on gfx1151 (Inkling-2-Mini-fp8kv, deck inkling-apu-agent)
+Description=loom-serve 0.3.0 on gfx1151 (Inkling-attnv2, deck inkling-apu-agent-v2)
-Documentation=file://$HOME/loom-decks/inkling-apu-agent.json
+Documentation=file://$HOME/loom-decks/inkling-apu-agent-v2.json
-ExecStart=$HOME/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=$HOME/loom-decks/inkling-apu-agent.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=32gib --listen=0.0.0.0:8402
+ExecStart=$HOME/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=$HOME/loom-decks/inkling-apu-agent-v2.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=32gib --listen=0.0.0.0:8402
```

guard unit — 2 changed lines (`Description`, `--model`):

```
-Description=loom-serve-apu pool guard (pin/trim/restart supervisor for inkling-apu-agent)
+Description=loom-serve-apu pool guard (pin/trim/restart supervisor for inkling-apu-agent-v2)
-… loom-pool-guard.py --base http://127.0.0.1:8402 --unit loom-serve-apu --model inkling-apu-agent     --interval 20 --min-mem-available-gib 10
+… loom-pool-guard.py --base http://127.0.0.1:8402 --unit loom-serve-apu --model inkling-apu-agent-v2  --interval 20 --min-mem-available-gib 10
```

### 1d. Restart and verification (read-back, not description)

```
06:54:39Z  daemon-reload; guard stopped; loom-serve-apu restarted
06:54:48Z  GET /ready -> 200   (9 s; compilation: commands 92, kernels 1587, reused_kernels 2858, errors 0)
06:54:49Z  guard started -> journal "action=pin reason=weights_cold_start_is_6s"
06:55:09Z  guard journal "state=ready committed=0.19 cached=0.05 pinned=True active=0.0 mem_available_gib=115.95"

id                inkling-apu-agent-v2
context_length    196608
registration      ready
pinned            True                       (loom.parameters.primary.pinned, via the guard's pin)
pool limit        32.0000 GiB                committed 18.4410 GiB   cached 0.0060   peak 18.4410
```

`committed 18.4410 GiB` is the **same number the stock deck reported** (read 06:52:45Z, immediately before the swap) — the expected consequence of `storage.loom` being unchanged: the promotion changes the program, not the pool geometry.

Real completion, non-streaming, same probe string the apu192k window used:

```json
{"content": "391",
 "reasoning_content": "The user wants only the number. Compute 17*23. 17*20=340, 17*3=51, total 391. …",
 "finish_reason": "stop",
 "usage": {"prompt_tokens": 31, "completion_tokens": 49, "total_tokens": 80,
           "prompt_tokens_details": {"cached_tokens": 0}}, "wall_s": 2.33}
```

**Promotion stands.** No revert was needed. (§4 records the final state; the deck file for the old arm is still on disk and the pre-promotion units are in `$HOME/deploy-backups/`, so the rollback is two file copies plus a restart.)

---

## 2. PART 2 — N concurrent rows, every prompt measured through `POST /tokenize`

### 2a. The harness

`burstn.py` (this directory; on the box at `$HOME/apu-conc-20261203/burstn.py`, sha256 `f0e3fa9aac2ae92d8af8bec0bbb2f3daf3aa827cf709c7096dfb139aa55f8db2`). Every earlier harness in this programme (`$HOME/apuprof/driver.py`, `apu192k-20261203/driver.py.patched`) issues **one request at a time** — it measures single-session decode and cannot answer the programme's decisive question. `burstn.py`:

* **imports** `prompt_for` from `$HOME/apuprof/driver.py` (not copied — the log-shaped text is byte-identical to every previous window's, seeds included);
* sizes **every** prompt through the server's own `POST /tokenize` and records `(chars, measured tokens, sha256)`; the string that was measured is the string that is sent, so no row is ever sent at an estimated size;
* fires all N requests simultaneously (`ThreadPoolExecutor`), streaming with `stream_options.include_usage` so `usage.{prompt_tokens, completion_tokens, prompt_tokens_details.cached_tokens}` is captured per request (the fix apu192k §9.1 had to make to `driver.py`);
* samples `/proc/meminfo` **and** the pool every 5 s for the whole run (`samples-<tag>-<round>.csv`), keeping the `MemAvailable` trough and the pool `committed/cached/peak` maxima;
* records `pool_before` / `pool_after` / `registrations` after, per-request `ttft`, decode rate, `finish_reason`, and the **exact error body** for a refused request.

Proved on itself first: `smoke` (4 × 1,196 measured tokens, `max_tokens 32`, 07:01:25Z, 4/4 ok, wall 4.11 s, 27.748–28.103 tok/s per row) before any number was trusted. Cross-check on `b192-s1`: `/tokenize` measured 191,996 tokens for 528,941 chars and the server's own `usage.prompt_tokens` said 192,011 — and its sha256 `6e130793…` is the same string `apu192k-20261203` bisected (528,964 chars → 191,996), so this window sends the A/B's input.

One measurement rule worth stating, because it changes which number is meaningful: with `max_tokens 64` the rows generate 64 tokens while prefilling for 158–736 s, so **"completion tokens ÷ wall" is not the result** (b48's 1.576 tok/s is an artefact of that). The numbers to use are **per-row decode tok/s** and **their sum (the aggregate decode rate)**.

### 2b. (a) 4 concurrent × 48,000 tokens — pool 32 GiB — **measured, 4/4**

Run `b48`, 07:01:52Z → 07:04:34Z, `max_tokens 64`, served by the promoted deck:

| session | prompt chars | measured tokens | sha256 | TTFT s | decode tok/s | usage.prompt | usage.completion | usage.cached |
|---|---|---|---|---|---|---|---|---|
| b48-s1 | 132,178 | 47,996 | `34105f34` | 157.814 | 13.797 | 48,011 | 64 | 463 |
| b48-s2 | 132,178 | 47,996 | `86ee797f` | 157.959 | 13.881 | 48,011 | 64 | 0 |
| b48-s3 | 132,121 | 47,996 | `8f1d727b` | 157.958 | 13.880 | 48,011 | 64 | 0 |
| b48-s4 | 132,178 | 47,996 | `9ae3ac9d` | 157.883 | 13.806 | 48,011 | 64 | 0 |

* 4/4 ok, wall 162.43 s, **per-row decode 13.797–13.881 → 55.36 tok/s aggregate**, `usage.prompt_tokens` 192,044 (the server's count agrees with `/tokenize` to 15 tokens/row — chat-template overhead), 256 completion tokens, `cached_tokens` 463.
* **TTFT is identical across all four rows to within 0.145 s** (157.814–157.959): the four prefills are served by one shared prefill pipeline, and each row's decode begins only after the ~192,044-token batch has been consumed. That is the shape of the concurrency penalty at 48K — it is in the shared prefill and in decode rate, not in admission.
* pool before 22.6285 GiB (= 18.4410 GiB pinned parameters + the four still-resident `smoke` sessions), **after 26.6285 GiB, peak 26.6285 GiB** (limit 32.0000), cached 0.0182 GiB; `registration ready` before and after; 33 samples.
* `MemAvailable` before 97,967,300 kB (93.43 GiB), **trough 93,721,964 kB (89.38 GiB)**, after 93,724,360 kB.

Against the single-row reference at the same depth (`apu192k-20261203`, C-blocks: one 191,996-token row = 268.9 s cold TTFT, 22.04 tok/s): four rows totalling the same 192,044 tokens prefill in 158 s, but each decodes at **13.8 instead of 22.0 tok/s (−37 %)**. That is the measured four-row penalty at 48K.

### 2c. (b) 4 concurrent × 192,000 tokens — pool 32 GiB — **refused; the pool it needed is ~34.7 GiB**

Serve unit restarted clean at 07:09:24Z (`registration ready`, limit 32.0000 GiB, committed 0.1875 GiB, i.e. parameters pinned but not yet materialised), run `b192` 07:09:53Z → 07:24:03Z:

| session | prompt chars | measured tokens | outcome |
|---|---|---|---|
| b192-s1 | 528,941 | 191,996 | stream open, **closed with 0 chunks, `usage` null**, ttft 850.124 s |
| b192-s2 | 528,941 | 191,996 | same, ttft 850.123 s |
| b192-s3 | 528,884 | 191,996 | same, ttft 850.121 s |
| b192-s4 | 528,941 | 191,996 | `RemoteDisconnected: Remote end closed connection without response` |

**0 of 4 completed.** Pool at the failure: `limit 32.0000 GiB`, **committed 30.6250 GiB, cached 25.9911 GiB, peak 30.8160 GiB**, `registration → failed`. The exact error, as the guard logged it (the serve process itself answered `/v1/status` with `error.code 8` — captured in `status-after-b192.json`):

```
2026-12-03T02:24:11-05:00 strix-play python3[…]: state=failed code=8 committed=30.62 cached=25.99 mem_available_gib=85.25
2026-12-03T02:24:11-05:00 strix-play python3[…]: action=restart unit=loom-serve-apu    (07:24:11Z; state=recovered 07:24:20Z, action=pin)
```

`code 8` is the documented terminal `"model residency is waiting for capacity"`; the wording is captured verbatim from the server in §3's round-2 responses. **Every guard sample during the run reported `active=3.0` — the server held three rows and never admitted the fourth.** `MemAvailable` trough 89,347,204 kB (85.21 GiB): RAM was not the constraint, the pool was.

### 2d. The instructed 48 GiB retry — the program itself refuses it

`--memory_bytes=48gib` (everything else in the unit unchanged, `…pre-48gib.20261203T072633Z` is the revert file) comes up **`registration: failed`, `error.code 3`, `/ready` 503, 92 compile errors**:

```
$HOME/models/Inkling-attnv2/program/llm.loom:20752:3: TARGET/059: target 'amdgpu-rdna3-5' export
'g_ink_sconv1_dyn_kv_prep_store' config 'amdgpu.rdna3_5.core' rejected 'index.assume' in
'@g_ink_sconv1_dyn_kv_prep_store': predicate 'range' on 'pool_arg' requires range [16, 2097152]
but known facts prove range [3145728, 3145728]
```

(the same rejection repeats for `@g_ink_attn_split` at `:23432` and 90 more; `/ready` stayed 503 for ~90 s before the status became readable.)

`pool_arg` is the pool size in 16 KiB blocks: **2,097,152 × 16 KiB = exactly 32 GiB** is the largest value the program asserts about itself, and 48 GiB = 3,145,728 falls outside it, so the kernels refuse to compile. **So 32 GiB is not a tunable production choice for this program — it is its addressable ceiling**, and the task's fallback ("raise the pool and re-run") cannot be executed at 48 GiB. Reverted to `--memory_bytes=32gib`, restarted (`ready` in 6 s), re-verified: `id inkling-apu-agent-v2`, `ctx 196608`, `reg ready`, `pinned True`, limit 32.0000 GiB, and `17*23 → "391"`.

### 2e. What a row actually costs, and the largest four-row configuration that fits

Five runs give five direct measurements of `pool.committed_bytes` versus the rows resident (base = 18.4410 GiB of pinned parameters, identical for both programs):

| run | rows | per-row measured tokens | committed after | Δ over base | implied per-row | verdict |
|---|---|---|---|---|---|---|
| smoke | 4 | 1,260 | 22.6285 GiB | 4.1875 | 1.047 GiB (866 KiB/token — a ~1 GiB floor) | ready |
| b48 | 8 | 4×48,060 + 4×1,275 | 26.6285 GiB | 8.1875 | 1.000 GiB (21.3 KiB/token) | ready |
| head96 r1 | 4 | 96,072 | 28.1910 GiB | 9.7500 | 2.4375 GiB (26.6 KiB/token) | ready |
| head96 r2 | 4 | 99,069 | 28.8785 GiB | 10.4375 | 2.6094 GiB (27.6 KiB/token) | ready |
| head144 r1 | 4 | 144,057 | 30.6875 GiB | 12.2465 | 3.0616 GiB (21.7 KiB/token) | **failed** |
| b192 | 3 (4th refused) | 192,060 | 30.6250 GiB | 12.1840 | 4.0613 GiB (21.6 KiB/token) | **failed** |

Three things follow, all measured rather than derived:

1. **A row costs 21.3–27.6 KiB per token of context, not the 16 KiB/token the programme's capacity arithmetic uses** (`docs/APU-STATE-20261203.md` "~15 KiB/token fp8", `INKLING-APU-PROGRAM.md` "KV width ~15 KiB/token fp8 `[card]`; 16 KiB/token at 8-bit"), and small rows cost a ~1 GiB floor on top. The exact rule (slab size vs. `max_tokens` vs. per-row workspace) is not characterised here — but five independent measurements all sit above the assumed number, so the plan's "4 × 193K ≈ 11.6 GiB of KV" under-counts by ~30 %.
2. **The pool stops serving at ~30.7 GiB although `limit_bytes` reads 32.00 GiB.** The two runs that ended `failed` both left ~26 GiB of that committed total in `cached` (unretired) — the documented elastic-pool defect (`loom-pool-guard.py` docstring: "the pool's reclaim path moves parameters into the `cached` charge, which stays charged until native retirement completes… the SDK escalates the refusal into `registration: failed`"). The boundary is therefore not a clean capacity line: 4 × 99,069 was served at 28.8785 GiB while 4 × 144,057 failed at 30.6875 GiB.
3. **The answer to "what did it fit at": 4 concurrent rows are served at up to 99,069 tokens each (28.8785 GiB) and refused at 144,057 tokens each.** For the programme's target of 4 × 188,000–192,000 the requirement is 4 × 4.0613 = **16.25 GiB of row KV + 18.4410 GiB of parameters = 34.7 GiB against a 32 GiB ceiling** — arithmetically impossible with this program at any pool it can address, so the milestone as specified cannot be reached by configuration alone. Options it leaves (not taken here): fewer rows at full depth, a deck whose `max_tokens` matches the row budget, or a program compiled with a wider `pool_arg` assume.

### 2f. The intermediate run, in full (`head144`, the 4 × 143,993 attempt)

Round 1 (07:36:02Z → 07:48:18Z, 4 × 143,993, 736.36 s): 0/4 — all four streams closed after 736.348–736.355 s with **0 chunks and null `usage`**; pool committed 30.6875 GiB, cached 25.9384, peak 30.8785, `registration failed`; `MemAvailable` trough 89,340,276 kB. Round 2 (07:48:21Z, 4 × 146,990): 0/4 with **`HTTP Error 503: Service Unavailable body={"error":{"message":"model residency is waiting for capacity","type":"loom_route_error"}}`** on all four sessions — the server's own answer, captured before the guard restarted it.

---

## 3. PART 3 — warm turns on a shared head (and why it was measured at 96,000, not 188,000)

The task specifies four sessions sharing a 40–48K head with distinct tails to 188,000 tokens. That configuration needs 34.7 GiB of pool (§2e) and **cannot be admitted by this deck**, so it was run at the largest four-row size that fits, with the deviation stated rather than hidden: **head 43,996 tokens (in the specified 40–48K range), round 1 = 95,993 tokens per session (head + a distinct tail), round 2 = 98,990 tokens (the same history + 2,997 appended, inside the specified 2,000–4,000)**. Run `head96`, 07:54:31Z → 08:02:02Z, `max_tokens 64`, pool 32 GiB, server fresh from the §2d restart. Prompt provenance (`prompts-head96.json`):

```
shared head          121,090 chars  -> 43,996 tokens  sha256 b0ffb1a9068888825735a5fa2ac84eecebbe41355904e8482a7b6d33c2e93e25
head96-s1 round1  396,761 chars -> 95,993   round2 405,034 chars -> 98,990   (extra 8,151 chars -> 2,996)
head96-s2 round1  396,767 chars -> 95,993   round2 405,045 chars -> 98,990   (extra 8,151 chars -> 2,996)
head96-s3 round1  396,769 chars -> 95,993   round2 405,044 chars -> 98,990   (extra 8,151 chars -> 2,996)
head96-s4 round1  396,742 chars -> 95,993   round2 405,010 chars -> 98,990   (extra 8,141 chars -> 2,996)
```

**Round 1 — 4 concurrent, all four fired at 07:54:31Z (wall 412.83 s, 4/4):**

| session | measured tokens | TTFT s | decode tok/s | usage.prompt | usage.cached | usage.completion |
|---|---|---|---|---|---|---|
| head96-s1 | 95,993 | 406.027 | 9.201 | 96,008 | 0 | 64 |
| head96-s2 | 95,993 | 406.130 | 9.256 | 96,008 | 0 | 64 |
| head96-s3 | 95,993 | 406.024 | 9.202 | 96,008 | 0 | 64 |
| head96-s4 | 95,993 | 406.127 | 9.256 | 96,008 | 0 | 64 |

pool before 0.1875 → **after 28.1910 GiB** (peak 28.1910, cached 0.0152), `registration ready`; `MemAvailable` before 121,568,732 kB (115.94 GiB), **trough 92,006,812 kB (87.75 GiB)**, after 92,006,812 kB; 83 samples. Aggregate decode 36.92 tok/s.

**Round 2 — same four sessions, +2,997 tokens each, fired 3 s after round 1 (wall 35.27 s, 4/4):**

| session | measured tokens | **TTFT s** | decode tok/s | usage.prompt | **usage.cached_tokens** | cached % | usage.completion |
|---|---|---|---|---|---|---|---|
| head96-s1 | 98,990 | 28.414 | 9.048 | 99,005 | 94,205 | 95.2 % | 64 |
| head96-s2 | 98,990 | 28.413 | 9.048 | 99,005 | 94,207 | 95.2 % | 64 |
| head96-s3 | 98,990 | 28.411 | 9.048 | 99,005 | 94,206 | 95.2 % | 64 |
| head96-s4 | 98,990 | 28.410 | 9.048 | 99,005 | 94,208 | 95.2 % | 64 | |

pool before 28.1910 → **after 28.8785 GiB** (+0.6875 GiB for the four 2,996-token appends), `registration ready`; `MemAvailable` trough 91,270,032 kB (87.06 GiB); 8 samples.

**Cache verdict — it hits.** Round 2's `cached_tokens` is **94,205–94,208 per session against a 99,005-token prompt**, i.e. the entire prior history (the shared 43,996-token head *and* the session's own 52,000-token tail) is served from cache and only the ~4,800 uncached tokens — the 2,996 appended plus chat-template and partial-block overhead — are re-prefilled. TTFT drops 406.0 s → **28.41 s (14.3×)**. The shared head is therefore not evicted by three concurrent siblings, and `prefix_cache_capacity 8` holds the four sessions (visible in the pool: 4 sessions' KV retained at 28.19 GiB with `cached` only 0.0152 GiB, i.e. the KV is live, not spilled).
Against the programme's gate (**warm TTFT p50 < 5 s at 188K**): measured warm TTFT is **28.41 s at 99,005 tokens**. The 5 s bar was set assuming a cached turn re-prefills only the appended tail; here 4,800 uncached tokens still cost 28 s, because `prefill_capacity 4096` makes even a 4,800-token prefill a multi-chunk job shared across four rows. **Gate not met at this size — stated as a measurement, not argued away.** The uncached-token cost (≈ 5.9 ms/token at 99K, versus a 406 s / 96,008 token cold rate of 4.2 ms/token) shows the cached path is not free: the server re-reads, rather than skips, the cached prefix when other rows are in flight.

One more number the gate asks for and which this run answers: **aggregate vs single-session**. `apu192k-20261203` measured 22.046 tok/s for one row at 191,996 tokens with the same program; here 4 rows at 96,072 each deliver 36.92 aggregate (9.2 each). The gate's formula (`≥ 0.8 × 4 × single-session × 0.64`) needs a same-window single-session re-measurement, which this window did not run — so the gate's aggregate term is **not evaluated here**, only reported.

---

## 4. PART 4 — restore and record

Production is the **promoted v2 deck** (the task's instruction: it is now production). After the last measurement the serve unit was restarted once so the box is left with no stale sessions and the pool at its baseline (the same exit practice `apu192k-20261203` §8 used), then re-verified:

```
$ systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service halogen.service
loom-serve-apu.service:    active
loom-pool-guard-apu.service: active
halogen.service:           inactive

$ pgrep -a loom-serve
340492 $HOME/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=$HOME/loom-decks/inkling-apu-agent-v2.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=32gib --listen=0.0.0.0:8402

$ curl -s http://127.0.0.1:8402/v1/status | …
id inkling-apu-agent-v2  ctx 196608  reg ready  pinned True  limit 32.0000 GiB  committed 0.1875 GiB  cached 0.0465 GiB  peak 0.1875 GiB

$ POST /v1/chat/completions {"model":"inkling-apu-agent-v2","messages":[{"role":"user","content":"What is 17*23? Answer with only the number, no words."}],"max_tokens":64,"temperature":0.0}
content '391'   usage {"prompt_tokens": 31, "completion_tokens": 49, "total_tokens": 80, "prompt_tokens_details": {"cached_tokens": 0}}   wall_s 2.26

$ journalctl -u loom-pool-guard-apu.service -n 3
2026-12-03T03:04:01-05:00 python3[340529]: action=pin reason=weights_cold_start_is_6s
2026-12-03T03:04:01-05:00 python3[340529]: state=ready committed=0.19 cached=0.05 pinned=False active=0.0 mem_available_gib=115.68
2026-12-03T03:04:21-05:00 python3[340529]: state=ready committed=0.19 cached=0.05 pinned=True  active=0.0 mem_available_gib=115.90
```

One `loom-serve` process, exactly. `halogen.service` inactive. No harness process left running (each run was a short-lived python process; none survived). The pre-promotion deck file and both pre-promotion unit files are on disk (§1c) if a rollback is ever wanted, but nothing is pending: **attnv2 is production on the APU.**

---

## Friction

**Unclear directions:**
* *"byte-identical except name and model.path"* — the deck's `options.notes` documents itself as the fp8 stock deck and quotes fp8 rationale (`draft_depth 0`, `prefill_capacity 4096`, …). Honouring "byte-identical" leaves a v2 deck whose notes describe the fp8 package; the alternative is a deck that differs in three fields. I kept the bytes and did not touch the notes.
* *"Repoint the service"* — the pool guard also pins the model id in its own `ExecStart` and goes `state=model_absent` (no pin, no trim, no restart supervision) if it is not repointed too. I changed both; the instruction anticipated one.
* *"retry once with the pool raised: change `--memory_bytes` to 48gib, restart, and re-run"* — presented as configuration, but it is not available for this program: its `index.assume` caps `pool_arg` at 2,097,152 × 16 KiB = 32 GiB, so 48 GiB fails to compile (§2d). The retry produced a compile error rather than a measurement, so I reverted to 32 GiB instead of inventing a different value.
* *Part 3 prescribes 4 × 188,000 with a 40–48K head.* 188,000 per row is impossible at this pool (§2e), and the instruction also says not to reduce context silently but to state the number it did fit at. I ran 4 × 95,993 / 4 × 98,990 (head 43,996, in range; append 2,996, in range) and labelled the deviation everywhere rather than picking one convenient size — but "state the number" and "keep the prescribed size" cannot both be satisfied here, so the report says so in three places.
* *Which rate is "aggregate" for a 64-`max_tokens` burst* is undefined: completion-tokens ÷ wall (1.576 for b48) and the sum of per-row decode rates (55.36) differ by 35×. I report both and name the one to use.

**Surprising defaults:**
* `/v1/status` can report `registration: failed` while `/ready` still answers 200 **and** the in-flight SSE streams close with zero chunks and no HTTP error — three of the four `b192` rows looked like successful empty completions (`ok`, `usage: null`) to a naive reader. The apu192k fix (`stream_options.include_usage`) is the only reason this class is detectable at all; it is in `burstn.py` and in `driver.py.patched`, but **not** in the shipped `$HOME/apuprof/driver.py`, which still records `usage: null` on every request.
* `pool.retained.limit_bytes` overstates what rows can be given: 32.00 GiB nominal, ~30.7 GiB in practice, with the difference sitting in `cached` and not retiring (documented as the pool-guard's reason for existing, and now measured).
* The pool charges rows 21.3–27.6 KiB/token, not the 16 KiB/token used in `APU-STATE` / `INKLING-APU-PROGRAM` capacity arithmetic — and part of it is that a row reserves the deck's `max_tokens` 16,384 as well as its prompt, so a deck built for 16K thinking room pays 256 MiB per row of context to get it.
* A config that fails to compile costs ~90 s and a revert to discover (48 GiB), versus 6–9 s for a good one. There is no cheaper pre-flight.

**Missing tooling:**
* **No harness for N concurrent rows existed anywhere in the programme** — every driver is sequential. Cost: writing and smoke-testing `burstn.py` (~15 min) before any measurement. It should now replace `driver.py.patched` rather than sit beside it, so there is one harness with per-request `usage`.
* **No way to ask the server what a request would cost before sending it.** The only probe for "do four 192K rows fit" is to send them and wait 736–850 s for a refusal. A dry-run admission/cost endpoint, or `admission.waiting` exported per row, would have answered 4 × 192,000 in seconds instead of 14 minutes (and this window needed three such 14-minute answers).
* **Nothing validates `memory_bytes` against the program's `index.assume` before the restart.** It only appears as `TARGET/059` in 92 compile diagnostics. A `loom-serve --print-pool-bounds` (or a deploy-time check that parses the program's declared `pool_arg` range and refuses a deck/unit combination outside it) turns a 90-second failure plus a revert into a one-line answer — and would have caught the 48 GiB instruction without a restart at all.
* **No recorded home for the pool-cost rule.** Five runs measured row cost at 21.3–27.6 KiB/token with no characterised rule; nothing in `docs/` states how a row's allocation is sized. This report is now the only place the numbers exist; the sizing rule needs its own investigation/characterisation before the 4 × 188,000 milestone can be planned against anything better than a guess.

---

## Artifacts (this directory; generated on the box at `$HOME/apu-conc-20261203/`)

| file | content |
|---|---|
| `burstn.py` | the harness, sha256 `f0e3fa9aac2ae92d8af8bec0bbb2f3daf3aa827cf709c7096dfb139aa55f8db2` |
| `prompts-{smoke,b48,b192,head144,head96}.json` | every prompt with `/tokenize`-measured tokens, sha256, and the sizing probes |
| `requests-{tag}.jsonl` | one record per request (ttft, gen_s, chunks, decode rate, usage incl. cached, error body) |
| `summary-{tag}-{r1,r2}.json` | per-round: window, wall, ok/error counts, per-session maps, pool before/after, MemAvailable trough, sampler counts |
| `all-{tag}.json` | all rounds of a run concatenated |
| `samples-{tag}-{r1,r2}.csv` | the 5 s `/proc/meminfo` + pool sampler (ts, MemAvailable, MemFree, SwapFree, pool committed/cached, registrations) |
| `status-after-b192.json` | the `/v1/status` body captured while `registration: failed` (`error.code 8`) was set |
| `b48.log`, `b192.log`, `head144.log`, `head96.log` | the harness console output per run |
