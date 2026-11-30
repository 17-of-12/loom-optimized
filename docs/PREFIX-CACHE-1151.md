# Why APU (gfx1151) repeats report cached_tokens=4096 while the card (gfx1201) reuses deep prefixes

Source: /home/user/projects/inkling/reference/hrx-system @ 54b42d1d (0.3.1-dev; deployed APU runtime is 0.3.0).
Absolute paths; line numbers refer to that tree.

## Conclusion
The 4096 is not a gfx1151 defect: it is the first prefill chunk (chunk_size == prefill_capacity), the only
frontier the shared prefix cache can retain when prefix_cache_capacity=1. Extending a record to the full
prompt is a SEPARATE later capture that needs a free record slot at that epoch — with a full table the
capture is silently skipped (prefix_cache.c:138-140). The card's production doc pins prefix_cache_capacity=8;
the APU deploy doc (deploy-apu.json, STRIX-HALO-BALTHASAR.md) said 1 then 4. Leading suspect is deployment
config, not silicon. If telemetry proves 4 is in effect and the deep pin is still missing, the remaining
suspect is rejection of the deep checkpoint pin under elastic pool admission (state.c:508-521) — a path the
APU alone exercises (--pool_backing=elastic).

## cached_tokens trace (every hop)
1. /home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/chat.c:1753-1762 — usage.cached_tokens formatted into prompt_tokens_details.
2. .../session.c:119-126 — usage.cached_tokens = session->request.retained_count.
3. .../pending_queue.c:185-188, 238-241 — retained_count = pending.retained_count + input_origin; input_origin = prefix ? prefix->count : 0.
4. .../request_admission.c:441-449 -> prefix_cache.c:52-66 — prefix = longest retained record with EXACT ordered int32 token-ID prefix (memcmp, prefix_cache.c:63) plus full ordered media identity (prefix_cache.c:61-62). Entries are per-model: restore rejects a foreign model (row.c:141-144). Match granularity = the record's full token count (captures happen at epoch boundaries only).
5. .../pending_continuation.c:21-23 -> reservation.c:92-158 -> state.c:723 — the row restores the record's checkpoint and resumes at checkpoint->position (the device-side skip).
6. .../service.c:460-470; epoch.c:195-196; packing.c:41 — per-epoch prefill span = tokens + origin + offset, capped at chunk_size; epoch->prefill[i] = input_count != 0.
A prefix hit shortens prefill but not the reservation: extent = input + max_tokens - 1, block-rounded (schedule.c:8-21, pending_request.c:36-44).

## Why 4096 is the floor, and what gates deep extension
- chunk_size = prefill_capacity: model_registration.c:759, model.c:159, service.c:902-905. APU first non-final epoch = 4,096.
- Capture runs AFTER publish (service.c:705-708); publish flips the final epoch's phase to DECODE (service.c:529-535); capture requires phase==PREFILL (service.c:641) -> the tail epoch is never captured.
- Extension rule: extension_start = input_count - min(input_count, chunk_size * continuation_epochs) (service.c:650-655); submit skips if an ancestor exists AND (table full OR count < extension_start OR ancestor already >= extension_start) (prefix_cache.c:135-140). "Table full" = count == prefix_cache_capacity: at capacity 1, extension can NEVER fire.
- Record slots = explicit prefix_cache_capacity; AUTO resolves to min(2, ...) (cache_policy.c:46-47; configuration.c:272 default AUTO). The APU's "1" is only reachable via the explicit definition field (the card's probe used exactly this path, probe1c-NOTES.md).
- Deep pin cost: retains ceil(position/block_size) KV blocks (state.c:479-480, 498); pool token capacity = floor(pool_limit_bytes/page_bytes)*block_size (source.c:236-247); page_bytes = sum(planes*block_bytes) (storage.c:185-200); block_size from program geometry (storage.c:88-100); pool limit = min(--memory_bytes, physical_capacity) (memory.c:344-353 per STRIX-HALO-DEPLOY.md §3). Card pool = 1,835,008 tokens (28 GiB / 16,384 B).
- A pin can fail SILENTLY: checkpoint slot pool exhausted (state.c:472-476) or re-admission of the row's reservation rejecting retained blocks (state.c:508-521) -> entry dropped, no error, no log.
Cross-check (the formula reproduces the measured card depths): 61,480-token head, ce=1 -> extension_start 57,384 -> first non-final epoch >= that = 15*4096 = 61,440 (probe1c); 122,926-token head -> 30*4096 = 122,880 (cap8-deploy K2); APU 126,839-token prompt -> deep entry would be 122,880 (tail 3,959 never captured).

## Device-dependency enumeration (could it produce "always exactly 4096"?)
- prefill_capacity=4096 (both boxes; config -> chunk): defines the 4096 value itself (first epoch). Not the extension failure.
- continuation_epochs (1..2; service.c:650): shifts extension_start by at most one chunk.
- prefix_cache_capacity (config): at 1, YES, deterministically (prefix_cache.c:138-140).
- block_size/page_bytes (program geometry, storage.c:88/185-200; same program sha 113c95b7 on both): only rescales the pool budget.
- pool limit/capacity_tokens (min(--memory_bytes, MemTotal), memory.c:344-353): a smaller APU pool makes deep-pin admission fail.
- --pool_backing=elastic (APU only): residency.c:884/1128, state.c:508-521 — on-demand physical pages vs budget; the deep pin retains ~2 GiB physical, the 4,096 pin ~64 MiB. Yes, if the deep re-admission is rejected.
- checkpoint slots (state.c:472-476; slots = explicit + prefix + (session+1), cache_policy.c:32-36, model.c:169-170): possible, unlikely for single-session traffic.
- wave size 32 (both), 64KB LDS, 40 vs 64 CUs: no bookkeeping dependency in the cache path; affects speed only.
- 0.3.0 vs 0.3.1-dev: not verifiable (shallow single-commit clone, no 0.3.0 source).

## Ranked hypotheses
H1 (top): the APU is effectively running prefix_cache_capacity=1 (doc says 1; the "4" was never in effect / not restarted).
   Predicts: telemetry prefix_cache.capacity=1, endpoints=1, cached=4096 every repeat, cold=0.
   Fix: set definition.prefix_cache_capacity=8 (card production value, cap8-deploy K4) and restart.
   Post-fix prediction: the first repeat reports 122,880 directly (the deep entry is captured by the cold run's own epoch 30).
H2: capacity=4 in effect; the deep pin is rejected on the APU (elastic physical budget, or slot exhaustion).
   Predicts: capacity=4, endpoints=1, 4096 every repeat. A 25K A/B prompt reports 24,576 if budget-limited
   (24,576*16,384 B ~ 400 MiB) but still 4,096 if structurally rejected. pool.capacity_tokens may be < 1,835,008.
H3: the 4096 observation predates the healthy capacity=4 state (stale measurement / restart cleared the cache).
   Predicts: capacity=4 AND endpoints=2 now; the next repeat reports 122,880.
H4: 0.3.0 <-> 0.3.1 divergence in the pin/capture path. Unverifiable from this tree; noted, not ranked.

## Cheapest discriminating checks (running APU server, http://192.168.4.14:8402)
1. Sample the model-scoped telemetry ring (same mechanism as probe1c, tools/c2/engine-probes/probe_prefix_reuse_cap.py:291-330):
     curl -sN -H 'X-Loom-Model: <slug>' http://192.168.4.14:8402/logz/stream | grep -m1 text_memory
   Read: prefix_cache.capacity (1 vs 4 separates H1/H3 from H2), prefix_cache.endpoints (1 vs 2 separates H2 from H3), pool.capacity_tokens (vs card 1,835,008).
2. One 127K cold + immediate repeat while sampling: ADMIT record retained_tokens (pending_queue.c:252-270), endpoints after the cold, cached_tokens on the repeat.
3. If H1: deploy the card values (prefix_cache_capacity=8), retest; expect 0 -> 122,880.

## What would falsify this
- capacity=1 in effect with endpoints>1, or a repeat reporting >4096 under capacity=1 -> the model is wrong.
- capacity=4 in effect with endpoints=2 after a cold, yet the repeat still reports 4096 -> the hit path (request_admission.c:441-449) is not consuming the record: suspect token/media key mismatch (prefix_cache.c:57-62) or a 0.3.0 divergence.
- H2 falsified by a successful deep pin under capacity=4 (endpoints=2, repeat=122,880): the APU then behaves like the card and the original 4096 was a configuration artifact.

## Divergences / caveats
- /home/user/projects/loom-optimized/evidence/deploy-fp8-4x192k-big.json is stale (prefix_cache_capacity=2, pre-K2, sha 2b6c4886); the live card doc is 8 (sha 2521af2f, tools/c2/cap8-deploy-20261128/RESULTS.md). Do not diff the APU doc against the repo copy.
- APU max_tokens not in the brief; brief's context_capacity=147,456 constrains input+max_tokens-1 (input.c:63-73). The deep-entry depth (122,880) is independent of max_tokens; continuation_epochs only shifts extension_start by <=4,096.
- Card ExecStart (pool_backing, memory_bytes) is not visible from this tree (no ssh to casper); card pool telemetry implies a 28 GiB limit at 16,384 B/token.
- /home/user/projects/inkling/reference/hrx-system/loom/src/loom/ops/cache.c is MLIR dialect code, not the runtime prefix cache; the runtime cache is loom/src/loom/serve/service/text/prefix_cache.c.

## Files examined
- /home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/service/text/: chat.c, session.c, pending_queue.c, request_admission.c, prefix_cache.c, service.c, epoch.c, packing.c, schedule.c, reservation.c, pending_continuation.c, state.c, row.c, storage.c, source.c, model.c, cache_policy.c, configuration.c, telemetry.c, input.c, pending_request.c
- /home/user/projects/inkling/reference/hrx-system/loom/src/loom/serve/server/: model_registration.c, configuration.c
- /home/user/projects/inkling/reference/hrx-system/loom/src/loom/runtime/memory/: memory.c, residency.c
- /home/user/projects/loom-optimized/: tools/c2/engine-probes/{probe1c-NOTES.md,probe_prefix_reuse_cap.py}, tools/c2/cap8-deploy-20261128/RESULTS.md, evidence/deploy-fp8-4x192k-big.json, docs/{STRIX-HALO-BALTHASAR.md,STRIX-HALO-DEPLOY.md}
