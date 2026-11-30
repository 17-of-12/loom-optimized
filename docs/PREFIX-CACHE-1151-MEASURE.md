# PREFIX-CACHE-1151: measured failure mode + working config (balthasar, gfx1151, 2026-11-30)

Host `austinsr@192.168.4.14`, loom-serve 0.3.0 (commit e2c41a7), `Inkling-2-Mini-fp8kv` (113c95b7),
`--pool_backing=elastic --memory_bytes=28gib`, device `amdgpu://id/...80ae8bb2b429a187f4`.
Prompts: deterministic `~/pc-harness.py` (seeded LOG-line text); 24,300 chars = 8,881-8,882 tok ("8K"),
97,100 chars = 35,306 tok ("32K"), 385,000 chars = 139,781 tok ("127K"; field prompt was 126,839 tok,
different line format). Every request: `max_tokens=8`, `temperature=0`; wall = full HTTP round trip
(prefill-dominated). TTFT from streaming first-token. Raw JSONL: `~/pc-results.jsonl`, logs `~/pc-*.log`.

## Matrix (all on :8402; "prefill/pcc" = prefill_capacity/prefix_cache_capacity)

| cfg | depth (tok) | phase | cached_tokens | prefill wall s | TTFT s |
|---|---|---|---|---|---|
| 4096/4 (rung2 doc) | 8881 | cold | 0 | 8.79 | — |
| 4096/4 | 8881 | repeat x2 | **4096** | 5.13, 5.16 | — |
| 4096/4 (fresh pool) | 8881 | cold | 0 | 11.17 | — |
| 4096/4 (fresh) | 8881 | repeat x2 | **8192** | 1.38, 1.37 | — |
| 4096/4 | 35306 | cold / repeat | 0 / **32768** | 42.49 / 5.23 | — |
| 8192/4, 16384/4 | — | register | **compile-rejected** (below) | — | — |
| 7168/1 | 8882 | A cold, B cold, A rep, B rep | 0, 0, **0**, **0** | 9.51, 8.98, 8.96, 8.98 | — |
| 4096/8 | 8882 | A cold, B cold, A rep, B rep | 0, 0, **8192**, **8192** | 7.93, 5.91, 0.77, 0.75 | — |
| 4096/8 stream | 8882 | cold / repeat | — | — | **9.58 / 1.27** |
| 4096/8 | 139781 | cold / rep / rep2 | 0 / **139264** / **139264** | 285.92 / **3.19** / 3.31 | rep: **2.76** |
| 4096/4 (fresh) | 139781 | cold / repeat | 0 / **139264** | 290.97 / 3.19 | — |
| 4096/8, prompt S | 8882 | no-sess cold/rep, sess-a new/rep, sess-b new/rep | 0, **8192**, **8192**, **8192**, **8192**, **8192** | 8.67, 1.51, 1.55, 1.60, 1.57, 1.68 | — |
| 7168/1 | 8882 | sessA cold, cold B, sessA rep, B rep | 0, 0, **0**, **0** | 15.19, 15.59, 16.02, 16.54 | — |

## The relationship (what actually caps retention)

- Retained prefix = largest **4096-block-aligned** prefix: 8881 -> 8192 (or 4096), 35306 -> 32768,
  139781 -> **139264 = 34x4096**; the tail partial block is never stored. Matches source cross-check
  (PREFIX-CACHE-1151.md: "tail 3,959 never captured"; here tail 517).
- `prefill_capacity` does **not** cap retention: 32768/139264 cached with prefill=4096. The field
  "cached == prefill_capacity" was a coincidence: one 4096 block retained, == the chunk size.
- `prefix_cache_capacity` is the record-slot budget. pcc=1: single 4096 leaf, evicted by ANY other
  prefix (both repeats missed). pcc=4 fresh: full 139264 retained (2 records). pcc=8: full 139264
  plus a second 8K prefix (4 records). The field's 4096 at 127K/pcc=4 = **table-full silent skip**:
  that server had 4 stale records from earlier tests, so the deep extension capture was dropped.
- Retention is memory-pressure-sensitive: same 8K prefix retained 4096 (warm pool) vs 8192 (fresh
  pool). `pool_resident`/`elastic_state_committed_bytes` (below) confirm KV stays resident after
  record eviction (lazy reclamation).
- Sessions (`X-Loom-Session`): no bypass, no extra retention, no pin. `session_cache_endpoints` stayed
  0 in every session run; new session IDs hit the shared prefix cache identically (8192 each).

## Logs that explain it

- IREE logging is **stripped** in this build: `IREE_LOGGING_LEVEL=2` produced 0 lines
  (`pc-log2.log` = 1 line); no `IREE_LOG*` strings in the binary; no `--log*` flags in `--help=all`.
- `/logz` (128-event ring) carries server events only (stream_begin/error/counters), no cache events.
- The observability that works: `curl -s http://127.0.0.1:8402/metrics | grep loom_serve_model_observation`
  -> gauges `pool_resident` (tok), `prefix_cache_endpoints`, `session_cache_endpoints`
  (`session_capacity`), `elastic_state_committed_bytes`. Per-prefix deltas: 8K prefix = +2 endpoints,
  +8,896 resident tok, +0.47-0.62 GiB committed; 139K prefix = +2 endpoints, +139,781 tok, +2.62 GiB.
- Compile rejections (from `curl -s http://127.0.0.1:8402/v1/status` after
  `curl -s -X POST :8402/v1/models/register -d @doc`):
  - prefill=8192: `llm.loom:20752 TARGET/059 export 'g_ink_sconv1_dyn_kv_prep_store' ... predicate
    'range' on 'pool_arg' requires [16, 2097152] but known facts prove [2359296, 2359296]`
  - prefill=16384: `llm.loom:50833 SYMBOL/008 symbol '@llm.tokens' value 16384 ... violates 'range'`
  - Boundary: 7168/7281/7282/7680/8000/**8191** register **ready**; 8192/16384 rejected. Also
    prefill=8192 needs a bigger pool: at 28gib even `hi` 503s ("retained state leaves insufficient
    completion capacity"); 36gib boots but the model still fails to compile. 7168 is also SLOWER
    (8K cold 9.5-15.2 s vs 7.9-8.4 s at 4096).

## Winning configuration (retains the most) + cost

`~/pc-p4096-c8.json`, `--pool_backing=elastic --memory_bytes=28gib`: prefill_capacity=4096,
**prefix_cache_capacity=8**, max_sessions=4, rows=4, context_capacity=147456, max_tokens=2048.
Cost of full-depth retention, measured: fresh pool 0.17 GiB committed -> 2.62 GiB after one 139,264-tok
pin (pcc=4 run) / 3.58 GiB with an extra 8K prefix (pcc=8 run); first-use GTT commit ~24 GiB within
the 28gib budget, `free -g` afterwards: 60 GiB available system-wide (neighbors untouched).
Repeat of a 139,781-tok prompt: 285.9 s cold -> **3.19 s** repeat, TTFT **2.76 s** (90x).

## What could NOT be made to work

- prefill_capacity >= 8192 (8192, 16384): hard compile rejection on gfx1151 (two distinct gates);
  max usable = 8191. It was never the retention knob anyway.
- pcc=1: no usable reuse (one 4096 leaf; evicted by any other prefix; a pinned session did not
  protect it - repeats still 0).
- Session pinning: `X-Loom-Session` adds nothing (no bypass, no pin, `session_cache_endpoints`=0).
- Caching the tail partial 4096 block: cached_tokens is always a multiple of 4096 (139781 -> 139264).
- IREE/loom verbose cache logging: unavailable in this binary; only `/metrics` gauges expose it.

## Host left in

`loom-serve` pid 352443 on 0.0.0.0:8402, doc `~/pc-p4096-c8.json` (the winning config above), model id
`pc-p4096-c8`, ready, clean pool. Scratch deploy docs deleted (only `pc-p4096-c8.json` remains);
`~/pc-harness.py`, `~/pc-metrics.py`, `~/pc-restart.sh`, `~/pc-*.log`, `~/pc-results.jsonl` kept as evidence.

## Command form (numbers above come from these, run on balthasar)

```
python3 ~/pc-harness.py <tag> <chars> <seed> [session] [stream:0/1]     # harness: /v1/chat/completions,
                                                                         # usage.prompt_tokens_details.cached_tokens
python3 ~/pc-metrics.py <tag>         # curl :8402/metrics, loom_serve_model_observation gauges
./pc-restart.sh <doc> <tag>           # pkill -x loom-serve; wait pgrep empty; setsid loom-serve; wait ready
curl -s -X POST http://127.0.0.1:8402/v1/models/register -H 'Content-Type: application/json' -d @doc
curl -s http://127.0.0.1:8402/v1/status   # registration state + compile errors
```
