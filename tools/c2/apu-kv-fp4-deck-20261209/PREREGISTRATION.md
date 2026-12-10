# PRE-REGISTRATION — `apu-kv-fp4-deck-20261209`: the fp4 pair's 4x192K measurement

Registered **before any card window touches the box**, in one commit, not edited afterwards except
through `## Amendments`. `analyze.py` parses the JSON block below and applies exactly what it says;
`driver.py` imports `analyze.py` and carries no second copy of a threshold, a prompt builder or a
verdict rule. Every figure quoted about another window is a registered input below with its record
path, printed by the scripts, never typed into prose at run time.

**The question, in one line.** The fp4 pair program (`llm.fp4v-own.loom`, sha `54d9c836…`) halves
KV bytes per token — 8,832 B against 16,384 (record 1,104 = K 528 + V 576, 8 planes, page 17,664;
`apu-kv-fp4b-patch-20261208/REPORT.md` §3, −46.09 %) — but no 4x192K run of **any** fp4 program has
ever happened, on any box. This window makes the next card window a run: serve each arm on
strix-play, fill the 4-row deck (786,432-token shape) with four sequential ~192K sessions per
block, and measure committed-pool accumulation against the deployed fp8 program **in the same
window, same regime** — because a ratio whose denominator is a different measurement regime is the
exact failure this repository withdrew two claims over on 2026-12-06 (`loom-optimized/AGENTS.md`
§1), and the fp8 4x192K figure that exists is an extrapolation from 4x60K rounds
(`lean-kernel:docs/52-POOL-ACCOUNTING-MODEL.md` §5: "an extrapolation at a per-token rate, not a
measurement").

**Null.** H0: the fp4 pair's committed accumulation at the 4x192K fill is **not** measurably below
the deployed fp8 program's in the same regime — either the KV halving does not reach the pool's
committed accounting (pool overhead dominates the marginal rate), or the pair program fails before
the measurement (serve, compile, pool). H0 is what a pre-window reads by default; the window exists
to move off it in one direction or the other.

<!-- REGISTRATION-JSON-BEGIN -->
```json
{
 "schema": 1,
 "window": "apu-kv-fp4-deck-20261209",
 "title": "fp4 pair 4x192K: does the KV-byte halving reach committed pool accumulation, and does the pair fill the deck inside the abort margin (strix-play, arms A=deployed fp8 / B=fp4 pair)",
 "registered_utc": "2026-12-09T23:47:27Z",
 "repo_path": "tools/c2/apu-kv-fp4-deck-20261209",
 "lane_mode": "registered-then-executed",
 "artifact_paths": {
  "repo_dir": "tools/c2/apu-kv-fp4-deck-20261209",
  "results_dir_rel": "results",
  "host_dir": "/home/austinsr/apu-kv-fp4-deck-20261209",
  "host_dir_note": "the window runs ON strix-play (the ggu/refprofile pattern): driver.py, analyze.py and this document are copied to host_dir, the staged arm-B package and deck live there, results/ on the box holds rounds.jsonl + per-block status + summary; the repo-side results/ is committed after the run (loom-optimized AGENTS.md §3)."
 },

 "lineage": {
  "program_lane": { "window": "tools/c2/apu-kv-fp4v-20261209", "commit": "eab5271", "what": "llm.fp4v-own.loom — the fp4 pair-record value path: writer arena BYTE-EXACT 11,305,408/11,305,408 (sha 31c746bd), far max_abs 9.77e-4 within class, chain record records/chain-fp4v-own.json (run sha 498e2244…)" },
  "storage_lane": { "window": "tools/c2/apu-kv-fp4b-patch-20261208", "what": "storage.f4e2m1-pair.loom sha 697d1256… — kv region 1,104 B/plane x 8 planes, block 17,664; generated from the registered fp8 storage 5133094f… by work/gen_f4e2m1_pair_storage.py" },
  "pool_model": { "doc": "lean-kernel:docs/52-POOL-ACCOUNTING-MODEL.md", "what": "cold 23.5 KB/token (24,044 B/token, §2.2 arm-A1 fit); plateau 11.5 KB/token; fresh baseline 19.5-19.7 GiB; 4x192K = 786,432 tokens; cold-rate projection ~50.0 GiB (§4); the 44 GiB abort trips at round 5-6, not round 4 (§4); the corrected 60 GiB threshold is the operative guard (§4); cross-window cold-round spread 9.125 vs 9.3125 GiB = 2.0% (§2.3)" },
  "window_mechanics": { "windows": ["tools/c2/apu-ggu-decode-interleave-20261209", "tools/c2/apu-d3-accounting-20261208"], "what": "salt-leading prompts (ggu v2), per-request pool abort + cache abort (ggu), block pattern A B B A with one serve session per block and the guard stopped for the block (ggu §2/§3b), settle = both active sources 0 + 25 s grace (d3), post_restore pending-before-first-touch (d3)" },
  "gate_receipts": {
   "pairs_run": { "path": "records/gate-pairs-20261209.txt", "sha256": "dfaf956392db41ce911f4b1b403ed30d79ed4e92e8f640d9c13e06bba6944b41", "result": "all 11 registered pairs at their registered expectations: apu-kv-fp4b3-far2v pass, apu-kv-fp4b3-pair-assume-honest pass, apu-deployed-vs-fp4b3-pair-storage refuse:STRIDE_MISMATCH (the deployed program against the pair storage), + 8 others" },
   "explicit_pair_run": { "path": "records/gate-fp4v-own-vs-pair-storage.json", "sha256": "ec25bc3c5ac4cbbb807733c2632f34dfdeb4ad64fa85656acbe8786cabd2710d", "result": "PASS: stride [1,104 / 2,048] agrees; kv region arena 37,044,092,928 max offset 32,630,655,183 margin 4,413,437,745; draft region margin 33,957,052,417; deck rows 4 x context 196,608, memory 68,719,476,736, pools kv=4,194,304 draft=16,777,216 (the registered entries' pool rule)", "script_sha256": "599c1f4d07609e3535f894773ca1e6239f962c7639129213a4b6baf20b24fe1a", "registry_sha256": "0053b351d861f518692561fbe83043381f4096df40e9e1bfe78242fd8d15cc97" },
   "note": "llm.fp4v-own.loom is NOT a registry entry; the registered pass entries over the pair storage are apu-kv-fp4b3-far2v and apu-kv-fp4b3-pair-assume-honest. The explicit invocation above is the smoke receipt for the program this window stages. Registering fp4v-own in lean-kernel:scripts/arena-pairs.json is a sibling-lane action, not this window's."
  }
 },

 "question": {
  "asked": "At the 4x192K fill (786,432-token shape), does the fp4 pair program's committed pool accumulation come in at least MDE below the deployed fp8 program's, measured in the same window and regime — and does the fill complete inside the 64 GiB limit with the registered abort margin?",
  "answer_format": "one of the verdicts below by analyze.decide, plus the per-block fill-rate table and the per-round marginal-rate table.",
  "why_two_arms_same_window": "the only fp8 4x192K figure in the record is the docs/52 extrapolation (~50.0 GiB) from 4x60K rounds; comparing a measured fp4 number against it is a cross-regime denominator — the withdrawn-claim pattern of loom-optimized/AGENTS.md §1. Both arms run here, same deck fields, same weights, same prompts, adjacent blocks."
 },

 "host": {
  "name": "strix-play", "ssh": "austinsr@192.168.6.143", "url": "http://127.0.0.1:8402", "port": 8402,
  "device": "gfx1151 (Strix Halo iGPU), the APU test bench; loom-serve-apu is the only loom service",
  "units": ["loom-serve-apu", "loom-pool-guard-apu"],
  "allowed_peers": ["127.0.0.1", "::1", "0.0.0.0", "192.168.6.143"],
  "lease_rule": "the driver REFUSES to start (exit 2, no state change) if `sudo -n ss -tn state established '( sport = :8402 )'` shows an established peer whose address is not in allowed_peers — checked at preflight and again before every block's stop_units. A refusal is never overridden. The guard's own loopback connections are allowed peers; the driver runs on-box, so it has no ssh control peer.",
  "ss_probe": "sudo -n ss -tn state established '( sport = :8402 )'",
  "serve_unit_probe": "systemctl show loom-serve-apu -p MainPID,NRestarts,ExecMainStartTimestamp,ExecStart --no-pager",
  "dmesg_probe": "sudo -n dmesg | grep -cE 'page fault|GCVM|gpu reset'",
  "metrics_probe": "curl -sS -m 10 http://127.0.0.1:8402/metrics (loom_serve_model_active_requests, the settle condition)",
  "bench_state_at_registration": { "record": "records/bench-state-20261209.json", "sha256": "e7121282c2bb5d6fab1164b071dd6e21cf6a763c79ad629c591ed39312c57b27",
   "read": "both units active (MainPID 836304, NRestarts 0, since 2026-12-09 03:30:23 EST); committed 19.7221 GiB, cached 0.0376, limit 64.0, reserved 89.0365, workspace 2.1879/10 slabs; NO established peers on :8402; model inkling-apu-pool64-d3-rebased registration ready, context 196,608" }
 },

 "subject": {
  "arm_a": {
   "name": "deployed fp8 (the live arm, control)",
   "program": "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom",
   "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
   "storage": "/home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom",
   "storage_sha256": "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f",
   "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
   "deck_sha256": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
   "tokenizer": "/home/austinsr/models/Inkling-attnv2-pool64/tokenizer.json",
   "tokenizer_sha256": "440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be",
   "model_id": "inkling-apu-pool64-d3-rebased",
   "kv_geometry": "16,384 B/token (1,024 B/plane x 16 planes + 2,048 B/plane x 2 draft); the registered deployed geometry"
  },
  "arm_b": {
   "name": "fp4 pair (the treatment)",
   "program_source": "loom-optimized:tools/c2/apu-kv-fp4v-20261209/work/out/llm.fp4v-own.loom (commit eab5271)",
   "program_sha256": "54d9c8366011fa5fb7d8ac8691222bb16f2466cf83eab8bf3b96aaab858b4ec3",
   "storage_source": "loom-optimized:tools/c2/apu-kv-fp4b-patch-20261208/work/storage.f4e2m1-pair.loom",
   "storage_sha256": "697d1256462277e3168c04eb46e214070fe129d43b206b21f2b3b36bbfb899aa",
   "staged_package": "/home/austinsr/models/Inkling-attnv2-pool64-fp4pair",
   "staged_deck": "/home/austinsr/loom-decks/inkling-apu-pool64-fp4pair.json",
   "model_id": "inkling-apu-pool64-fp4pair",
   "staging": "full copy of the live package (cp -r semantics, trap 38: not -a), then program/llm.loom replaced by the arm-B program and program/storage.loom replaced by the pair storage — the storage binding is the package's own program/storage.loom (verified in the live package layout at registration); tokenizer.json must hash equal to the live one (440cd8cf…). Deck rendered from the live deck: name -> inkling-apu-pool64-fp4pair, model.path -> the staged package's model.json, every other field byte-identical (draft_depth 3, context 196,608, memory_bytes 64gib, pool_backing elastic, prefix_cache 16). Staging is idempotent across restarts: staged artifacts are REUSED only if their shas equal the pins; anything else aborts (the ggu pattern).",
   "kv_geometry": "8,832 B/token (1,104 B/plane x 8 planes, K at +0 / V at +528 inside the record; page 17,664); −46.09 % vs fp8 (REPORT §3)"
  },
  "same_weights": "both arms read the same weights/tokenizer from the same package content; the ONLY differences are program/llm.loom and program/storage.loom (and the deck's name/model.path). Registered as the task's 'same weights, same deck otherwise'."
 },

 "run": {
  "blocks": ["A1", "B1", "B2", "A2"],
  "block_rule": "forced order, one serve session per block, no swap inside a block; the guard (loom-pool-guard-apu) is STOPPED for the block by design — its trim releases committed (docs/52 §3) and would contaminate the growth measurement; with it stopped, the per-request pool check is the protection, and a committed DROP > 0.25 GiB between round reads is recorded as POOL_RELEASE_EVENT (the pool released without the guard — itself a finding, never smoothed).",
  "fill": {
   "shape": "4x192K = the 4-row deck shape, 4 sequential sessions per block, each targeting 196,500 served prompt tokens (docs/52 §4's 786,432-token shape; 4 x 196,500 = 786,000 = 99.95 % of it)",
   "regime": "SEQUENTIAL by design: one session in flight at a time. Trap 26's pool-death mode is a multi-session concurrent load (docs/CARD-DEPLOY-CONFIG.md §4: 'Nothing at 84k×4 (trap 26)'); the concurrent 4-stream regime is a different question and out of scope. The recorded sequential rounds (interleave: dec132 grew committed in every one of 6 rounds) are the evidence this regime accumulates.",
   "rounds": 4,
   "target_tokens": 196500,
   "fit_tol": 128,
   "fit_method": "the ggu fit_shape method against the arm's own /tokenize plus a measured per-arm template overhead: n fox-repeats so served prompt_tokens lands on target; 4 refinement rounds; the SERVED count is recorded regardless of the fit. Fitting is PER-BLOCK, run after that block's serve is ready: an arm's model_id is only served during that arm's block, so arm B's prompts cannot be fitted against the live service before B1 (ggu fits both arms against the live tokenizer because it verifies the two tokenizers byte-identical; this window re-measures each arm's own overhead per block anyway, which costs only tokenizes plus one small uncounted chat that lands inside the block baseline). The fit fails closed — it aborts the block before any scored session if it cannot land the served estimate inside the band.",
   "max_tokens": 8,
   "temperature": 1.0,
   "finish_reasons": ["stop", "length"],
   "seed": "1000*block_index + round (the official protocol's temperature/seed convention)",
   "band_lo": 196372,
   "band_hi": 196600,
   "band_note": "admissible served-prompt-tokens band: target ±128, capped at 196,600 = context_length 196,608 − max_tokens 8 so prompt+output never exceeds the deck context.",
   "fill_floor_tokens": 785600,
   "prompt_rule": "PROMPT(block, r) = salt + FOX x n + TAIL; salt = 'Fill marker <block> r<r> fp4deck qz7x4m. ' IN FRONT (ggu v2: a trailing salt produced 99.8 %-cached scored rounds); FOX = 'The quick brown fox jumps over the lazy dog. ' (45 B); TAIL = '\\n\\nReply with a short sentence about the content above.'; all 16 prompts distinct by construction, printed by analyze.py's no-arg mode and its selftest.",
   "cold_evidence": "per session the driver records the whole usage object; a scored round is admissible iff cached_tokens == 0 EXACTLY (d3-accounting's cold rule — with the salt in front the correct value is 0; ggu attempt 3 measured 0 on every scored round). Any nonzero cached_tokens makes the round inadmissible (CACHE_DEFECT) and aborts the block: a cache hit at 192K scale would change what the round measures, and the salt rule makes any hit a harness defect.",
   "warmup": "one short warm-up per block (uncounted, 'Reply with the single word: ok'); the block baseline is read AFTER the warm-up and its settle, so the warm-up's KV is inside both arms' baselines identically."
  },
  "per_round_statistic": {
   "definition": "marginal_rate(block, r) = (committed_bytes_after_settle(r) − committed_bytes_before(r)) / served_prompt_tokens(r), B/token — the committed readings are bytes, so no unit conversion enters; before(1) = the block baseline (post-warmup settle), before(r>1) = committed_after_settle(r−1). committed_after_settle is the /v1/status retained.committed_bytes read after the round's settle closes (both active sources 0, then 25 s grace — the d3 settle definition).",
   "block_statistic": "fill_rate(block) = (final_committed_bytes − baseline_committed_bytes) / Σ served_prompt_tokens, B/token; final = after round 4's settle.",
   "no_means_of_means": "every multi-round quantity is a difference of two recorded readings divided by a recorded served count (the d3 rule; analyze.py's selftest asserts the arithmetic)."
  },
  "checkpoints": "/v1/status read at: preflight (M-pre), every block's ready, every block's baseline (post-warmup settle), after every round's settle, and the end state. The full raw status document is kept per block (status-<block>.json) and a trimmed moment (committed/cached/limit/reserved bytes, workspace committed/slabs, active_requests from both sources, registration, compile_errors, ts) per read. rounds.jsonl carries one row per scored request (ggu pattern).",
  "settle": { "poll_interval_s": 5, "poll_max_s": 240, "grace_s": 25,
   "definition": "after the session returns, poll every 5 s (max 240 s) until BOTH active sources read 0 — data[0].loom.status.active_requests (/v1/status) and loom_serve_model_active_requests (/metrics) — then hold 25 s and read the round's committed. Failure to settle within 240 s: the round is inadmissible (INCOMPLETE path), the read is taken anyway and recorded." },
  "pool_abort_gib": 60.0,
  "abort_margins": {
   "limit_gib": 64.0,
   "headroom_to_limit_gib": 4.0,
   "basis": "60.0 GiB is the corrected threshold the recorded cold trajectories justify (interleave v3 amendment: 44 GiB was sized from a wrong growth basis and would have aborted inside round 4; docs/52 §4: 'the corrected 60 GiB threshold is the operative guard'; the recorded plateau ceiling is 44.97-47.66 GiB, never near 60).",
   "vs_fp8_projection": "the fp8 cold-rate projection for the same fill is ~50.0 GiB (docs/52 §4, registered input); the abort sits 10.0 GiB above it. A block that aborts at 60 GiB means that arm grew > 20 % above the pessimistic registered model — itself a reported finding, with the trajectory pasted.",
   "vs_fp8_optimistic": "the optimistic fp8 reading of the same fill (cold-fit 24,044 B/token x 786,000 + ~19.7 GiB baseline ≈ 37.3 GiB, derived from registered inputs, not measured) sits 22.7 GiB below the abort.",
   "per_request": "after EVERY scored round the driver reads /v1/status; committed > 60.0 GiB -> abort the block (ABORTED_POOL): stop serve, restore units, mark the block, continue with the next block (the ggu pattern). A request that fails near the cap (503 / 'waiting for capacity') is a FAILURE signature, not an abort — the distinction is registered, not improvised."
  },
  "wall_budget": {
   "estimate": "per block: serve+ready 15-900 s (the fp4 arm's full-program compile has NEVER run on any box — see not_established; the budget assumes the worst 900 s) + warm-up ~30 s + 4 x (session <= 900 s + settle <= 265 s) + restore+verify <= 300 s ≈ 25-45 min; four blocks ≈ 1.5-3 h.",
   "per_block_ceiling_s": 2700,
   "session_timeout_s": 900,
   "ready_timeout_s": 900,
   "deadline_min": 240,
   "rule": "wall > deadline -> INCOMPLETE (a hang is not a result). Every subprocess and every HTTP call is bounded."
  }
 },

 "decision_rule": {
  "mde_base": 0.05,
  "mde_basis": "5 % relative reduction in fill_rate. Grounding: the best noise estimate in the record is the cross-window cold-round agreement, 9.125 vs 9.3125 GiB = 2.0 % (docs/52 §2.3); 2 x that ≈ 4 %, rounded up to 5 %. The registered DERIVED prediction band for the halving is −18.2 % (on the 40.6 KB/token 4x60K-round basis: 41,574 − 16,384 + 8,832 = 34,022 B/token) to −31.4 % (on the 24,044 B/token cold-fit basis: − 16,384 + 8,832 = 16,492 B/token) — derived arithmetic on registered inputs, NOT measured, and ≥ 3.6 x the MDE at its lower end. The prediction is registered so the run can be compared against it afterwards; the verdict acts only on measured numbers.",
  "mde_raise_trigger": 0.02,
  "mde_cap": 0.10,
  "mde_raise_rule": "one-time, raise-only, after block A1 only, before the first B block (the ggu bar pattern): with A1's 4 per-round marginal rates, mad_ratio = median(|x − median x|)/median x; if mad_ratio > 0.02 then MDE = min(0.10, 2·mad_ratio), else the base 0.05 stands. Written to results/mde-decision.json before the first B block. Never lowered.",
  "verdicts": ["FAILURE", "INCOMPLETE", "ABORTED_POOL", "PASS", "REFUTED", "INCONCLUSIVE"],
  "precedence": [
   "FAILURE — any failure signature at any block/round (failure_signatures). The run is withdrawn; the report names the signature and where it appeared.",
   "INCOMPLETE (deadline) — the wall exceeded the registered deadline_min; a hang is not a result. This clause keeps its registered top position.",
   "ABORTED_POOL — any block aborted on committed > 60.0 GiB. This takes precedence over the INCOMPLETE count clause below: a pool-aborted block is inadmissible BY CONSTRUCTION, and each arm has exactly two blocks, so the count clause would make this verdict unreachable — the abort is itself the finding, not a harness gap. The report names the arm(s), the trajectory, and the margin arithmetic; if the fp8 arm completes while the fp4 arm aborts, the report says so in those words (the pair does not fit 4x192K where fp8 does — the deployment-critical negative).",
   "INCOMPLETE (count) — fewer than 2 admissible blocks per arm (a block is inadmissible on: abort, a round outside the served band, a nonzero cached_tokens, a settle failure, or a wrong round count). Never reported as a pass, never as FAILURE.",
   "PASS — >= 2 admissible blocks per arm, no pool abort, and median(fill_rate B) <= median(fill_rate A) x (1 − MDE): the KV halving shows up in committed at the 4x192K shape.",
   "REFUTED — >= 2 admissible blocks per arm, no pool abort, and median(fill_rate B) >= median(fill_rate A): the halving does not show up in committed (point estimate; the window's power is 2 fills per arm — stated, not hidden).",
   "INCONCLUSIVE — a positive reduction below the MDE; reported as such with the rates, the MDE and the per-round table."
  ],
  "supporting_numbers_always_printed": "per-block fill rates and fill totals vs 786,432; per-round marginal rates; both arms' baselines; max committed over the window; the cached_tokens series; slab counters; the MDE decision; the abort-margin arithmetic; per-block admissibility reasons.",
  "secondary_recorded_not_gating": "ttft_s/wall_s per session (timings are recorded for the record; a speed claim is out of scope and no verdict reads them); the completion text sha per session (arm B's text is EXPECTED to differ from arm A's — ts2 is OPEN, see not_established — so text equality is not a gate here, unlike the ggu window); workspace slab/fresh/reuse counters per read."
 },

 "failure_signatures": {
  "serve": "registration not 'ready' within 900 s, compile_errors > 0, the program sha on the box != the arm's pin, the deck sha != the rendered deck's, probe391 ('What is 17 x 23?' -> 391) fails on a block that reached ready, or the serve process exits early. A serve failure in arm B is a FINDING (the pair program does not serve) and halts the window; a serve failure in arm A halts the window too (the bench itself is broken). Either way the trap restores.",
  "session": "any session with http 503 or a body matching 'waiting for capacity' while the service reads ready — a refusal is a RESULT (the resid-20261129 mode), not a harness problem.",
  "gpu": "the dmesg 'page fault|GCVM|gpu reset' count (the registered host.dmesg_probe pattern) rising above the PREFLIGHT baseline (the count captured at window start, before any block) in any scored round: hard stop, no retry, restore (the reboot-only case). The window halts on the first such fault, so a preflight baseline is sufficient; a failed dmesg read is logged and not treated as a fault.",
  "guard": "any loom-pool-guard-apu restart inside a block (the guard is stopped for blocks by design; a restart is a supervised failure), or a guard journal action=restart during the run.",
  "lease": "a foreign peer on :8402 at preflight or before a block: refuse to start, exit 2, no state change (the host block's lease_rule).",
  "process": "the driver's own restore path failing to bring both units active and the live model back — reported as the end state, loudly, with the commands and their logs."
 },

 "restore": {
  "registered_before_first_touch": true,
  "order": "the driver writes results/<run>/post_restore.json = {\"pending\": true} and installs SIGINT/SIGTERM handlers + atexit BEFORE the first stop_units, then upgrades the file at every transition. Any exit path — normal, aborted, signalled — ends with: serve handle stopped, loom-serve-apu + loom-pool-guard-apu started, and the end state VERIFIED: both units active, /v1/models containing inkling-apu-pool64-d3-rebased, probe391 ok, live program sha == c8ab834b…, live deck sha == 6db07d0a…. The staged arm-B deck is never the unit's ExecStart, so restoring the units restores the live arm by construction; the bench cannot be left on the fp4 program, and cannot be left stopped.",
  "action_values": ["live-verified", "pending", "restore-failed"],
  "never": "no systemctl outside the registered start/stop of the two units, no other unit touched, no deck field changed on the live deck, nothing on casper, never a stop left behind (trap 29)."
 },

 "not_established": [
  "ts2: the fp4v program's ts2 leg does not meet the inherited chain-gate thresholds on the calibrated draw (ts2.out max 156.16 vs <= 5e-3); the lane decomposed it as a reference-model artifact (device vs pipeline-exact f64 model: 0.1492; the residual sits on 11 near-degenerate (t,qh) pairs) but the adjudication — re-calibrate THRESH vs accept — is OPEN in a sibling lane. This window measures pool behaviour, not attention quality: a block is admissible on serve + completion + cold + geometry grounds only. Nothing here establishes output equivalence between the arms.",
  "no 4x192K run of ANY fp4 program has happened, on any box. The fill numbers this window would produce are the first.",
  "the full-program serve compile of llm.fp4v-own.loom has never run: only the four lane kernels compiled, gfx1151, hrx_loom 0.3.0, status OK (apu-kv-fp4v-20261209 records/compile-fp4v.md). If the program does not serve, that is the window's answer, not a defect to work around.",
  "the fp8 4x192K projection (~50.0 GiB) is an extrapolation from 4x60K rounds (docs/52 §5); arm A exists in this window precisely to measure the same-regime fp8 number.",
  "the concurrent 4-stream regime (trap 26) is not measured here; the fill is sequential by design and the verdict says nothing about 4 concurrent 192K streams.",
  "llm.fp4v-own.loom is not a registry pair; its gate receipt is the explicit invocation (lineage.gate_receipts.explicit_pair_run), not --pairs."
 ],

 "out_of_scope": [
  "speed: decode/prefill tok/s claims and ratios (timings recorded, never judged)",
  "numerics beyond the per-block serve probe (the chain record's scope is L7-identity, emulator, layer 7)",
  "deployment or promotion (a SHIP verdict is a separate gate; nothing here writes /opt or the unit's ExecStart)",
  "the casper card, the qwen service, any other host",
  "the ts2 adjudication itself (sibling lane)"
 ]
}
```
<!-- REGISTRATION-JSON-END -->

## 1. What the run produces

On the box: `results/<run>/rounds.jsonl` (one row per scored request), `status-<block>.json` (the raw
status per block), `mde-decision.json` (written before the first B block), `summary.json` +
`analysis.txt` (written by the ONE write path, `analyze.write_summary`, after `analyze.decide`).
Repo-side: the same summary + analysis + the failure/lease/post-restore records are committed under
`results/<run>/` before any document cites them (loom-optimized AGENTS.md §3).

## 2. The smoke that gates this registration (run before committing, CPU only)

`lean-kernel:scripts/arena-geometry-check.py --pairs` at sha `599c1f4d…`: all 11 registered pairs at
their registered expectations (`records/gate-pairs-20261209.txt`, sha `dfaf9563…`) — including
`apu-kv-fp4b3-far2v` pass, `apu-kv-fp4b3-pair-assume-honest` pass, and the deployed program against
the pair storage refusing `STRIDE_MISMATCH`. The explicit invocation of the staged pair
(`records/gate-fp4v-own-vs-pair-storage.json`, sha `ec25bc3c…`): PASS, margins 4,413,437,745 B (kv)
/ 33,957,052,417 B (draft). If either direction had moved, this registration would not exist.

## 3. Amendments

None yet. An amendment edits only this section and the JSON block, records the superseded document
sha, and re-runs `analyze.py --selftest` (which carries the negative controls: one fixture per
verdict, the prompt-builder collision check, the statistic-arithmetic check, and the MDE raise-only
check).
