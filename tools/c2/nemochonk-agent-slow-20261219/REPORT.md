# Why the NemoChonk agent run took 68 minutes — decomposition, mechanism, levers, test plan

`tools/c2/nemochonk-agent-slow-20261219/`, 2026-12-19. Run host: strix-play (gfx1151, 192.168.6.143 — the `strix-*` ssh aliases point at 192.168.4.14 = `balthasar`, a different APU). No card window was executed for this report: every number is derived from the session JSONL, read from Loom source, or read from a recorded artifact.

## 1. Verdict: 99.8 % model time, and 44 % of it re-prefilled tokens already computed

The prefix cache stopped extending at turn 13 and never extended again, so for 52 turns every request re-prefilled everything past token 151,552 — up to 117,586 tokens per turn. Tools and network: 8.5 s.

| component | s | share | source |
|---|---:|---:|---|
| prefill: 3,789,626 uncached tok @ 1,910 tok/s | 1,984 | 48.9 % | fit |
| decode: 91,896 tok @ 43.6 tok/s | 2,107 | 51.9 % | fit |
| fit residual (per-turn constant) | −31 | −0.8 % | fit |
| **Σ `durationMs`, 64 turns** | **4,060** | **100 %** | JSONL |
| wall − Σ`durationMs` (tools, network, harness) | 8.5 | 0.21 % | JSONL (`tool_wall_s` 7.3 s) |

`duration_s = 0.523642 ms × uncached_input + 22.929 ms × output`, R² 0.9927, residual RMS 5.7 s, Σ residual −31 s; an intercept adds nothing (c = −1.87 s). The prefill rate is not a fit artifact: the four turns with output ≤ 80 tok are near-pure prefill and give **1,780 / 1,816 / 1,838 / 1,839 tok/s** (turns 59, 50, 51, 49), median 1,827 — bracketing the fitted 1,910.

## 2. The plateau: mechanism (source) and freeze depth (replay)

`usage.cacheRead` climbs 0 → 8,192 → 24,576 → … → 147,456, then sits at **151,552 = 37 × 4,096 for turns 13-64** while the prompt grows 152,611 → 269,138. For all 52 turns exactly: `uncached_input = prompt_total − 151,552`, max deviation **0** (`records/session-analysis.json`). Source, `/home/austinsr/prefix-src/hrx/loom/src/loom/serve/service/text/`:

1. A record is offered at most once per turn, only for a retired PREFILL epoch, only for a chunk boundary within one chunk of the prompt end (`extension_start = input_count − min(input_count, chunk_size × continuation_epochs)`, `service.c:650-655`); the final, DECODE-flipping epoch is never captured (`service.c:640-647`). With `prefill_capacity 4096` / `continuation_epochs 1`: ≤ 1 candidate per turn, always a multiple of 4,096.
2. `prefix_cache.c:131-134`: `if (ancestor && (cache->count == cache->capacity || count < extension_start || ancestor->count >= extension_start)) return iree_ok_status();` — the evict-oldest path (`:141-146`) is unreachable while an ancestor matches, and a growing conversation always has one. **A saturated record table is therefore a latch, not a slowdown.** (The repo states the `capacity = 1` case in `docs/PREFIX-CACHE-1151.md`; the general form bit here.)
3. Replay (`simulate_cache.py`, driven only by the measured prompt totals): **capacity 11 → 64/64 served depths predicted exactly**; capacity 16 → 16/64, first mismatch turn 17 (predicts extension to 159,744; the run stayed at 151,552). The capture rule is confirmed; the live table saturated at **11 records**, not the 16 the published preset asks for (`chat-1m`: `prefix_cache_capacity 16`, read from the package's `model.json` on strix-play).

Two candidates, separable by one request:
- **H1 (deck):** the definition in force had an effective prefix capacity of 11.
- **H2 (silent pin refusal):** capacity is 16 but pins were refused, so no slot ever filled — `state_row_submit_pin` returns OK with `*out_checkpoint = NULL` when the checkpoint pool is unavailable (`state.c:472-474`) or the row's reservation cannot be re-admitted (`state.c:506-517`, release `:515`); `prefix_cache_submit` then frees the copy and leaves `cache->count` unchanged (`prefix_cache.c:163-173`). No error, no log line. Plausible because every request reserves `input + max_tokens − 1` positions plus `draft_depth − 1` (`schedule.c:8-21`): at `max_tokens 65536`, ~65,541 positions per turn that this run never used.

**Discriminator (no deck change):** `text_memory.prefix_cache.{capacity,endpoints}` from `/logz/stream` — `16 + 11` ⇒ H2, `11` ⇒ H1. Names verified on the live Inkling service on the same host (read-only GET):

```
{"event":"text_memory",...,"pool":{"capacity_tokens":3195648,...},
 "prefix_cache":{"capacity":16,"endpoints":0},"cache_target_bytes":2147483648,...}
{"event":"text_work",...,"prefill_tokens":29,"decode_tokens":44,"model_ns":689338749,
 "draft":{"proposed_tokens":null,"accepted_draft_inputs":29}}
```

**Cost of raising `prefix_cache_capacity` (read, not guessed).** The KV is one arena, `capacity_tokens = (limit_bytes / page_bytes) × block_size` (`source.c:229-248`); a pin retains blocks by reference count (`loom_runtime_block_pool_retain`, `state.c:498-501`) and allocates nothing. Records of one conversation are nested prefixes, so the retained set is the **deepest** prefix, not the sum. The only per-endpoint charge in the source is host metadata, `checkpoint_stride = blocks_per_row × 4 B + sizeof(checkpoint struct)` (`source.c:283-288`) ≈ 1 KB at 256 blocks/row: 16 → 64 is tens of KB, and the real risk is H2 turning the change into a no-op. `pool.capacity_tokens` / `block_size` / `page_bytes` are observable only through that arena (no `--print_model_geometry`), and `/v1/status` — the snapshot the profile window archived — does not carry `capacity_tokens`.

**Consequence.** Uncached input per turn 1,059 (t13) → 117,586 (t64), median new content 1,627 tok/turn ⇒ **3,491,407 of 3,608,479 post-plateau prefill tokens were re-computation**. An unbounded table on the same prompt sequence needs **402,234** prefill tokens instead of 3,789,626 (−89 %) ⇒ **−3,387,392 tok ≈ −1,774 s at 1,910 tok/s = 43.7 % of the session**, i.e. 68 min → ~38 min with no other change. Floor even then: capture is chunk-granular, so each turn still re-prefills its new tokens plus up to 4,095 tail tokens — that is the 402 K.

**Drafting is configured and its kernels run; acceptance is unmeasured.** `draft_depth 7` is in the preset (card constraint `maximum: 7`), and the recorded 32K profile of this package dispatches the MTP kernels (`kernels-32k.json`: `nc_build_mtp_q1s_lazy` ×5, `nc_mtp_head_q1s_shortlist` ×15, `nc_mtp_warm_prep_panelA_f16` ×12, `nc_packet_decode_verify` ×7). The JSONL archives no server telemetry, so `text_work.draft.{proposed_tokens,accepted_draft_inputs}` for this run is **unknown** — do not claim drafting helped or hurt it.

## 3. Levers, ranked (config/agent-loop vs kernel throughput kept apart)

| # | lever | expected | risk | class |
|---|---|---|---|---|
| 1 | **Let the cache keep extending** — `prefix_cache_capacity` 16 → 64/128, verify `endpoints` rises; if H2, lower `max_tokens` first | **−1,774 s (−44 %)** est. | silent no-op under H2; smaller reusable pool; `capacity` alone does not prove it worked | config |
| 2 | **Reasoning volume** — the session ran `thinkingLevel xhigh` → `reasoning_effort "max"` (`models.json` `thinkingLevelMap`); output is 2.3 % of tokens but 52 % of time (1 output tok ≈ 44 input tok of wall) | −1,000 s est. at a 50 % output cut | answer quality; card default is `high` | agent loop |
| 3 | **Decode-rate gap** — implied 43.6 tok/s vs 55.7 @256K / 60.5 @32K / 68.1 short measured greedy; the client sends `temperature 1.0 / top_p 1.0`, so acceptance is unlikely to be greedy-grade. Unmeasured | up to +25 % decode ≈ −500 s | temp change alters behaviour | kernel + drafter |
| 4 | **`draft_depth` 7 vs 0**, paired | unknown sign | costs one window | config |
| 5 | **`max_tokens` 65,536 → 32,768** — reservation is `input + max_tokens − 1 + draft_depth − 1` positions (`schedule.c:8-21`); 65,541 positions/turn wasted on a run whose largest output was 19,324 | indirect: headroom for #1/H2 | truncation below 20 K; **16 K is not safe** | config |
| 6 | **Context hygiene** — while latched, a token added at turn *k* costs `0.524 ms × (64−k)`: a 1,000-token tool result at turn 10 ≈ 28 s; 34 `read`s drove the growth (~2.3 %/turn) | tens of s | none | agent loop |
| 7 | Client compaction — `reserveTokens 73,728` ⇒ trigger at 974,848 tok; the run peaked at 269,138, so it never fired | 0 here | — (a compaction *would* un-latch the cache: no ancestor, so `prefix_cache.c:141-146` evicts) | agent loop |
| 8 | `prefill_capacity` / `continuation_epochs` | unavailable: card pins `≤ 4096` and `[1]` | — | blocked |

Only #3/#4 are kernel throughput; the rest are deployment config or agent loop. **Nothing was lost to tooling or network** — the strongest negative result here, and it retires "make the harness faster" work.

## 4. Bounded test plan (not executed in this dispatch)

Instrument: `/logz/stream` with `X-Loom-Model: mistralai/NemoChonk-Nano-95B-A7B-Preview` — `text_memory` (`prefix_cache.{capacity,endpoints}`, `pool.capacity_tokens`, `checkpoint_host_bytes`, `cache_additional_bytes`), `text_work` (`prefill_tokens`, `decode_tokens`, `model_ns`, `draft.*`), `text_epoch` (`duration_ns`, `prefill_tokens`), field names `telemetry.c:300-360`; plus client-side `usage.prompt_tokens_details.cached_tokens`, wall, TTFT. No profiler needed.

**T0 — H1 vs H2, published preset, no deck change, ~10 min.** Serve the package exactly as the profile window did, send 6 turns with prompt totals 40 K/80 K/120 K/160 K/200 K/240 K, read `text_memory` after each. H1 predicts `capacity 11`, `endpoints` → 11 and stuck; H2 predicts `capacity 16`, `endpoints` stuck at 11. Decisive, one short window.

| arm | only change vs `chat-1m` | hypothesis |
|---|---|---|
| A | none | reproduces the freeze |
| B | `prefix_cache_capacity 64` | extension stops latching (#1) |
| C | `prefix_cache_capacity 128` | diminishing return / pool pressure |
| D | A + `draft_depth 0` | drafting pays or not (#4) |
| E | B + `max_tokens 32768` | H2: does reservation headroom move `endpoints`? (#5) |

Deck (shape from `inkling-apu-pool64-d3-rebased.json`; the `definition` block is the *complete* preset field set, so a replace-not-merge deck is still correct) → `/home/austinsr/loom-decks/nemochonk-pc64-20261219.json`:

```json
{"name":"nemochonk-pc64-20261219",
 "model":{"path":"/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom/model.json","preset":"chat-1m","programs":"text-m1-source"},
 "definition":{"kind":"text","rows":4,"context_capacity":1048576,"prefill_capacity":4096,"max_tokens":65536,
               "draft_depth":7,"continuation_epochs":1,"checkpoint_capacity":16,"prefix_cache_capacity":64,
               "options":{"notes":"arm B, tools/c2/nemochonk-agent-slow-20261219/REPORT.md section 4"}}}
```

```bash
cd /home/austinsr/loom03 && setsid nohup ./bin/loom-serve \
  --device='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295' \
  --model=/home/austinsr/loom-decks/nemochonk-pc64-20261219.json \
  --pool_backing=elastic --listen=127.0.0.1:8402 > arm.log 2>&1 &
curl -sN -H 'X-Loom-Model: mistralai/NemoChonk-Nano-95B-A7B-Preview' http://127.0.0.1:8402/logz/stream > telemetry-armB.sse &
# a bad deck exits 1 silently: gate on /v1/models '"ready"' AND a real completion, and read arm.log
```

Pre-registered ship rules: **B** if turn-6 `cached_tokens ≥ 200,000` and script wall ≤ 65 % of A; **C** only if it beats B by ≥ 5 %; **D** if it beats A on both decode tok/s and wall; **E** if `endpoints` exceeds A's ceiling. An arm whose `prefix_cache.capacity` ≠ the deck value is a **failed arm, not a result** (the deck-vs-notes trap). Record `pool.capacity_tokens` per arm; add 4 × 160 K only if B wins.

Restore: copy `tools/c2/nemochonk-profile-20261219/run_profile.sh` — snapshot `loom-serve-apu` / `loom-pool-guard-apu` state plus the three shas (`Inkling-attnv2-pool64/program/{llm,storage}.loom`, `loom-decks/inkling-apu-pool64-d3-rebased.json`), EXIT-trap restore, `systemctl start` both, wait for `"ready"`, prove with `17 × 23 = 391`, re-verify the shas. Write nothing on strix-play outside `/home/austinsr/nemochonk-agent-slow-20261219/`.

## 5. Limits

One run, one conversation, one host, one package revision: 43.6 tok/s decode and 1,910 tok/s re-prefill are that run's effective rates, not a benchmark. Timing is a 2-parameter fit on 64 points (R² 0.9927) corroborated by 4 near-pure-prefill turns, not device counters. The 11-record ceiling is a replay inference — exact for served depths, but H1 vs H2 needs §4 T0. `usage.reasoning` is 0 in all 64 turns, so "thinking ⊂ output tokens" is inferred from the 2.45 chars/token ratio. The −1,774 s assumes 1,910 tok/s holds for small chunks (2 K cold measured 2,170, so it is not optimistic).

## 6. Reproduce

```bash
cd /home/user/projects/loom-optimized/tools/c2/nemochonk-agent-slow-20261219
S=/home/austinsr/.pi/agent/sessions/subagents/2026-12-19T02-02-39-948Z_01a28c09-75cb-77ac-bff1-46d6f2fe0bee.jsonl
python3 analyze_session.py "$S" --json records/session-analysis.json
for c in 11 16 0; do python3 simulate_cache.py "$S" --capacity $c --merge records/session-analysis.json; done
```

Pasted (2026-12-19):

```
wall           4069.0 s   sum model durationMs 4060.5 s   delta 8.5 s   tool wall 7.3 s
tokens         input 3789626  cacheRead 8720384  output 91896  thinking 219710 ch  text 5581 ch
plateau        cacheRead 151552 = 37 x 4096 from turn 13 (holds)
fit (no c)     a=523.642 us/tok  b=22929.265 us/tok  => prefill 1910 tok/s, decode 43.6 tok/s  R2=0.993 rms=5.7 s
post-plateau   52 turns, input 3608479 (95.2% of all uncached input), 3829 s (94.3% of model time)
re-prefill     3491407 tokens re-prefilled past the plateau => 1828 s of prefill (45.0% of model time)
capacity 11, 64 turns, 64/64 served depths predicted exactly
capacity 16, 64 turns, 16/64 served depths predicted exactly  first mismatch turn 17: observed 151552 predicted 159744
```

## Friction

Unclear directions: the brief fixes `prefix_cache_capacity 16` and the 151,552 plateau as if 16 records were the cause; the replay says the effective ceiling was 11, so I report the mechanism (certain) and the ceiling (inference + a one-request discriminator) rather than asserting "the table was full at 16". "On strix" is ambiguous: 192.168.6.143 is `strix-play`, 192.168.4.14 is `balthasar` (where the `strix-*` aliases land), both serve :8402; I used 192.168.6.143 because `models.json`'s `strix-nemochonk` baseUrl says so and `ssh strix-play` does not resolve here.

Surprising defaults: `models.json` sends `temperature 1.0 / top_p 1.0`, so the agent's decode ran fully sampled while the perf window's decode numbers are greedy — comparing them directly is a category error I had to avoid. `max_tokens 65536` in the same file makes every request reserve ~65 K unused KV positions (`schedule.c:8-21`), a cost invisible to any client-side number. `/v1/status` has no `capacity_tokens`, so archived snapshots cannot answer the latch question. `loom-serve-apu` was `inactive` on 192.168.4.14 while a `k-r8-p4096` deck held :8402.

Missing tooling: no per-request prefill/decode split on the chat API, and the JSONL archives no server telemetry, so the decomposition had to be a 64-point fit instead of a sum of `text_epoch` records — an instrument that exists and that the harness does not record. Cost: ±5 % on 1,910 tok/s and the whole H1/H2 ambiguity; both vanish if pi logs `text_work` per turn. A `--print_model_geometry` would have replaced three source reads and a `/v1/status` archaeology.

## Pre-existing findings
`loom-serve-apu` inactive on 192.168.4.14 (balthasar) while a `k-r8-p4096` deck holds :8402 — the APU service named in `lean-kernel/AGENTS.md` §1 is not the one serving that host's port (2026-12-19).
`/v1/status` on this SDK exposes `pool.memory.retained.limit_bytes` but not `pool.capacity_tokens`, so archived status snapshots cannot answer capacity questions (`tools/c2/nemochonk-profile-20261219/status-*.json`).
The agent harness records per-turn `usage` but not the server's `text_work`/`text_memory` records, so every "why was this slow" question needs a fit on `durationMs` instead of a counter read-back.