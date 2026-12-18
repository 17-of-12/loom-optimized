# DSpark speculator on Inkling-2-Mini: draft_depth 8 legality, pool state, and speed at depth

> **POST-RUN CORRECTION (restated 2026-12-18): the measurements stand; the 21.4 GiB attribution does not.**
> The 21.406 GiB in the pool's `cached` bucket after the d2 burst was **deactivated primary weights**,
> left cached because the burst produced zero tokens and never reactivated the target -- not drafter
> state. The in-model MTP head costs ~0.36 GiB of weights plus roughly 0.7-1.7 GiB of draft
> region/state; the "21 GiB draft state" claim is retracted (`docs/POSTMORTEM-DSPARK-POOL-20261202.md`,
> both Correction sections). Depth 8 illegality (code 3) and the d2 0-token burst are real. The
> `draft_depth 0` recommendation below is for the old 28 GiB pre-rebase package; the current APU
> package runs `draft_depth 3` since ledger row 18 (rebased-program d3: +19.8 % at 32K, +35.4 % at
> 132K, `docs/DRAFTING-RECORD-20261206.md`).

**Date:** 2026-12-02 · **Host:** strix-play (192.168.6.143), AMD 8060S (Strix Halo), clean box
(measured pre-run: 0 kfd clients, 5 % gpu_busy, 44 MB GTT used, 124 GB RAM available,
`halogen.service` inactive, no game — `strix-watch` fail-closed screen probe is a headless artifact)
**Served package:** `/home/austinsr/models/Inkling-2-Mini-fp8kv` (`Inkling-2-Mini-UD-Q4_K_XL.gguf`
17.6 GB weights + `dspark-Inkling-2-Mini-Q8_0.gguf` 402 MB drafter), hrx-loom 0.3.0 venv,
`apuproc` (renamed `loom-serve`), `--device=amdgpu://id/000000e200000080ae8bb2b429a187f4`,
`--pool_backing=elastic --memory_bytes=28gib`.

**Question.** The deployed config used `draft_depth 2` against a drafter whose block size is 8, which
pays full state cost for a quarter of the draft. Does `draft_depth 8` (a) register and serve,
(b) retain less/more pool state than 2, (c) beat 0 and 2 on speed at depth?

**Bottom line.** (a) **No** — 8 is rejected at registration by the program's own `draft_depth <= 7`
guard before any weight is loaded. (b) At depth 2 a 4×60 K concurrent burst left **21.406 GiB** in
pool `cached` (vs 0.010–0.052 GiB at depth 0) and took the pool to
26.805 / 28 GiB committed — the model goes non-resident with **code 8** and the second burst is
4×503. Depth 8 could not be measured (illegal); structurally the drafter's per-span state does not
shrink with depth (the full 8-slot block is what is trained and proposed), so 8 would retain *at
least* as much as 2 per concurrent span, plus the width-9 packed verify the program refuses to build.
(c) Depth 8 is not measurable. Depth 2 is not faster than 0 — under the 4-way 60 K burst it produced
**zero output tokens** on every request and then killed the pool; depth 0 serves 8/8 and decodes at
**18.08–18.32 tok/s** single-session at 127 K, identical to the stock anchor (18.18–18.36). The
correct setting for this card remains **`draft_depth 0`**.

---

## 1. The drafter's contract

### 1.1 GGUF metadata (`dspark-Inkling-2-Mini-Q8_0.gguf`, parsed: GGUF v3, 54 tensors, 41 KV)

| key | value | note |
|---|---|---|
| `general.architecture` | `dflash` | |
| `dflash.block_size` | **8** | anchor + 7 draft slots |
| `dflash.block_count` | **3** | 3 drafter layers |
| `dflash.context_length` | 1048576 | drafter's own ctx |
| `dflash.embedding_length` / `feed_forward_length` | 2304 / 9216 | |
| `dflash.attention.head_count` / `head_count_kv` | 24 / 8 (×128) | `attn_q [2304,3072]`, `attn_k/v [2304,1024]` |
| `dflash.attention.causal` | **false** | non-causal attention over the whole 8-slot block |
| `dflash.attention.sliding_window` / `sliding_window_pattern` | 1024 / **[1, 0, 1]** | per-layer: SWA(1024) / full / SWA(1024) — the "3-slot hybrid KV" |
| `dflash.rope.freq_base` / `rope.dimension_count` | 1e6 / 128 | |
| `dflash.vocab_size(_unpadded)` | 201024 (200058) | |
| `dflash.final_logit_softcapping` | 30.0 | |
| `dflash.target_layers` | **[5, 23, 41, 48]** | main-model layers tapped for ctx K/V |
| `dflash.dspark.markov_rank` | **256** | Markov RNN state rank |
| `dflash.sample_from_anchor` / `has_confidence_head` | false / false | |

Per-block tensors (×3): `attn_q [2304,3072]`, `attn_k [2304,1024]`, `attn_v [2304,1024]`,
**`attn_k_ctx [2304,1024]`, `attn_v_ctx [2304,1024]`, `attn_k_ctx_norm [128]`** (ctx taps into the
main model's K/V at the target layers), `attn_output [3072,2304]`, q/k norms `[128]`,
`attn_norm` / `dflare_norm` / `ffn_norm` `[2304]` (`dflare_norm` taps the main model's hidden state),
`ffn_gate/up [2304,9216]`, `ffn_down [9216,2304]`. Shared: `mask_embd [2304]` (one mask embedding for
all 7 draft positions), `output_norm [2304]`, `dspark_norm [2304]`, **Markov RNN**:
`markov_w1 [256,201024]`, `dspark_hidden_out [256,2304]`, `joint_proj [5120,768]`, `dspark_fuse [4,4]`.

Quantization (per unsloth README, matching the tensor types): the 27 attention/MLP projections are
Q8_0; the Markov head is BF16; norms/biases/mask embedding are F32. **Token embeddings and the LM
head are not in the file — the drafter borrows the target's** (the program binds `%w_embed`/`%w_phead`).

**Block semantics.** The drafter is the model's own MTP block drafter exported standalone: one
non-causal pass of 3 layers over the block `[anchor, mask × 7]` (anchor = last accepted token), then
`draft_depth` Markov-RNN steps over the rank-256 state (1024 B per span in the serve program). The
unsloth README for this exact file states it plainly:

> `--spec-draft-n-max` is clamped to 7: the trained block size is 8 …, and the first slot of each
> block is the last accepted token.

So the maximum number of *draftable* tokens per block is **7**.

### 1.2 Program-side limits (`Inkling-2-Mini-fp8kv/program/`)

- `prepare.loom:95` — `%depth_ok = scalar.cmpi ule, %draft_depth, %c7_i32` (i.e. `draft_depth <= 7`),
  conjuncted into `%supported` and enforced at `prepare.loom:101` via `@require` with the message
  `"llm requires pooled epochs without MTP, at most 128 shapes and a context of at most 1048576"`
  (`prepare.loom:71`).
- `llm.loom:66595` — `config.decl @llm.width : %value: index where [range(%value, 2, 8)]` — the
  speculative width (depth + 1) is declared 2..8, i.e. depth 1..7.
- `llm.loom:50719` — "Decode and verify spans are at most 8 tokens (draft depth <= 7)".
- `g_spec_rows` (`llm.loom:40266`) / `g_spec_accept` (`llm.loom:40338`) — spec span lengths and
  draft counts assumed `[0,8)` (i.e. ≤ 7 drafts + anchor); the per-span acceptance record is a
  `{consumed, output_count, token[…]}` word record (`llm.loom` view `[spans]x9xi32` at a 16-byte
  offset; `control.loom:4180` describes it as `{consumed, output_count, token[8]}`).
- `control.loom:4010` — "Speculative spans reserve draft_depth + 1 packed inputs but the host
  supplies only the anchor"; `control.loom:4187` — "This program's drafter presents exactly
  draft_depth candidates to the verifier on every speculative span (the Markov steps run unrolled and
  the target scores the full width)".
- `@llm_dflash_propose` (`llm.loom:81885`) — the propose stage: 3 non-causal drafter layers over the
  8-slot block, then depth Markov steps; the stage shape is reserved for the full 8-token block
  (prepare: `cap × 8` tokens) regardless of depth.

**Legal depth is therefore 0 (off) or 1..7.** `PARAMETER-SPACE.md`'s stated range "0..15" is wrong
for this card; the program caps at 7. The serve-text protocol facts (registration states,
`/v1/status` pool accounting, admission) come from the `loom-serve --agents_md` manual.

## 2. (a) Does `draft_depth 8` register and serve? — **No**

Deck `k-draft8` — identical to the deployed base except `draft_depth 8` (rows 4,
`context_capacity` 196608, `prefill_capacity` 4096, `max_tokens` 32768, `prefix_cache_capacity` 2,
`continuation_epochs` 1, `max_sessions` 4):

- Registration outcome: **`"failed"`**, in **0.37 s** (`preparation_duration_ns` 367156497) — i.e.
  rejected in `prepare`, before any weight load (`parameters.primary.phase = "failed"`, all pool
  bytes 0).
- Exact error from `/v1/status`:

  ```json
  "error": { "code": 3,
             "message": "llm requires pooled epochs without MTP, at most 128 shapes and a context of at most 1048576" }
  ```

  This is the `@require` above; the failing conjunct is `depth_ok` (ctx 196608 ≤ 1048576 ✓, pooled
  epochs ✓ — only `8 <= 7` fails).
- No pool state, no serving: the model never becomes ready; there is nothing to serve.
- The server process itself stays up with the model failed (registration is per-model, not fatal to
  the server).

**8 does not register and cannot serve. It is not a pool problem — it is refused at the contract
level.** (The unsloth llama.cpp path enforces the same cap: `--spec-draft-n-max` clamped to 7.)

## 3. (b) Pool state at depth 0 vs 2

Protocol (per the task; my scripts in `dspark-draft8-verdict/`): per arm, start server → await
`registration=ready` → record startup reservation → **burst 1** = 4 concurrent fresh sessions at
~60 K prompt tokens (seeds 0–3, distinct prompts, 256 max tokens) → record committed/cached/peak +
registration → **burst 2** = 4 more concurrent fresh sessions (seeds 4–7) → record. Pool numbers are
`/v1/status → server.resources.pools[0].memory.retained` (GiB); `reserved` under elastic backing is
the virtual reservation, `committed` the physical state, `cached` retained-but-reusable state.

| arm | stage | reserved | committed | cached | peak | requests |
|---|---|---|---|---|---|---|
| d0 | start | 47.578 | 0.188 | 0.047 | 0.188 | — |
| d0 | after burst 1 | 52.092 | 25.503 | **0.010** | 25.503 | 4/4 served, 254 tok each (~11.7 tok/s × 4 streams) |
| d0 | after burst 2 | 52.862 | 26.316 | **0.052** | 26.316 | 4/4 served, 254 tok each; registration still `ready` |
| d2 | start | 48.067 | 0.312 | 0.046 | 0.312 | — |
| d2 | after burst 1 | 4.844 | 26.250 | **21.406** | **26.805** | 4/4 accepted, **0 tokens each** (~3.9 s) |
| d2 | after burst 2 | 4.844 | 26.250 | **21.406** | 26.805 | **4×503**, registration → `failed` |

Findings:

1. **Startup reservation barely differs** — 48.067 (d2) vs 47.578 (d0) GiB virtual reservation,
   the same pattern as casper's 48.06 vs 47.58. The cost is not booking; it is runtime retention.
2. **[Attribution retracted — see top banner: this was deactivated primary weights, not draft state.]
   The d2 burst left ~21.4 GiB more cached state than depth 0.** After the first burst the
   pool's `cached` bucket holds 21.406 GiB (d2) vs 0.010 GiB (d0). That retained state is never
   released — the burst 2 snapshot is byte-identical to burst 1's — and committed state sits at
   26.250 / 26.805 peak against the 28 GiB elastic limit.
3. **The retention is what kills the pool.** After burst 1, the model can no longer admit work:
   burst 2 gets HTTP 503 `{"error":{"message":"model residency is waiting for capacity",
   "type":"loom_route_error"}}` on all four requests, and `/v1/status` shows
   `registration: "failed"` with **`error.code 8`, same message** — the exact "code 8" from the
   casper measurement. **The casper result reproduces on this card, to the same 21.4 GiB.**
4. **Depth 2 produced no output at all under the burst.** All four burst-1 requests closed with 0
   delta chunks after ~3.9 s (empty completions, HTTP 200). The serve log's dispatch statistics
   confirm the drafter machinery ran — `g_dfl_tap ×4` (one per target layer [5,23,41,48]),
   `g_dsp_fuse_norm ×3` (one per drafter layer), `g_dsp_kv_store_swa ×2`, `g_dsp_kv_store_paged ×1`,
   `g_dsp_save_frnn` — but only ~2.4 s of total device work: the 60 K prompts were never prefilled
   and no decode token was published.
5. Committed-state context: 17.6 GB weights + active session state ≈ 25.5 GiB at depth 0 (4×60 K KV
   resident) — the pool is *already* ~26 GiB committed at depth 0 with 4×60 K; the depth-2 draft
   state (21.4 GiB `cached`) is layered on top of that and is what pushes peak to 26.8 and keeps it
   pinned (the `cached` bucket is retained, not released, so the residency wait never clears).
   The pool exposes one `cached` bucket, so the byte composition of the 21.406 GiB (drafter hybrid
   KV vs ctx-tap copies vs spec-span packed reservations, `control.loom:4010`) is not itemized here.

**Answer to (b) [attribution retracted: the 21.4 GiB was deactivated primary weights, see banner]:**
depth 2 left **~21.4 GiB more** cached state than depth 0 at equal load; depth 8
could not be measured (illegal) but per the contract the per-span drafter state is the full trained
8-slot block (its own 3-slot hybrid KV + Markov state + depth+1 packed verify reservation), so a
legal depth-7 setting would retain *at least* the per-span state depth 2 pays — the "paying full
state cost for a quarter of the draft" critique applies to every legal depth on this card, and depth
2 specifically also broke token generation.

## 4. (c) Speed at depth

Protocol: surviving arms run 127 K single-session warm — 2 pings + 5 fresh 385000-char requests
(≈139.8 K prompt tokens each, separate sessions, identical prompt text so requests 3–6 are
prefix-cache hits), **first 2 fresh requests discarded, last 3 kept** — same harness invocation as
the clean-host anchors (`runarm.sh` / `driver.py --mode run --chars 385000`).

| arm | kept tok/s (req4/5/6) | discarded fresh | note |
|---|---|---|---|
| d0 | **18.316 / 18.146 / 18.076** (mean 18.18) | req2 18.333 (ttft 164.6 s = full 140 K prefill), req3 18.321 | anchor deck measured 18.18–18.36 — deck change (rows 4/ctx 196608/prefix 2) has no effect on single-session decode |
| d2 | *not run* | — | pool exhausted after burst 1 (code 8, registration `failed`) → not a surviving arm; per protocol no speed run |
| d8 | *not run* | — | never registered |

Depth 2 is **not** faster than 0: it cannot complete a single 60 K burst request with any output
tokens, and the retained state makes the server unusable for subsequent work. There is no legal
depth at which speculation currently pays on this card at this pool size.

## 5. Verdict

- **(a) `draft_depth 8`: does not register, does not serve.** The serve program refuses it at
  prepare (`draft_depth <= 7`, `prepare.loom:95/101`; `@llm.width` range 2..8, `llm.loom:66595`):
  error code 3, "llm requires pooled epochs without MTP, at most 128 shapes and a context of at most
  1048576", 0.37 s, zero pool bytes. The drafter's trained block is anchor + 7 — you cannot draft 8.
- **(b) Pool state:** depth 0 retains ~0 (0.010–0.052 GiB `cached`) at 4×60 K; depth 2 left
  **21.406 GiB** `cached` and held the pool at 26.8 / 28 GiB committed → code 8, non-resident,
  next burst 4×503. Startup virtual reservation was near-identical (48.07 vs 47.58). **Later
  correction: that 21.406 GiB was deactivated primary weights left cached after the 0-token burst,
  not draft state** (`docs/POSTMORTEM-DSPARK-POOL-20261202.md` Correction sections); actual head
  cost is ~0.36 GiB weights + ~0.7-1.7 GiB draft region/state. Depth 8's state
  is unmeasurable; structurally it would be ≥ depth 2's per-span state.
- **(c) Speed:** depth 0 = 18.08–18.32 tok/s at 127 K (anchor-matching). Depth 2 produced **0
  tokens** on all burst requests and then took the pool down; no speed comparison exists, and none
  can be favorable. **Keep that old 28 GiB pre-rebase deployment at `draft_depth 0`** (the current
  APU 64 GiB package runs `draft_depth 3`, ledger row 18). The original "21.4 GiB retention" reason
  above is retracted: that cache was deactivated primary weights, not draft state. The real reasons
  to test carefully are the empty-completion/verification behavior at a burst shape and the much
  smaller ~1-2 GiB draft region/state (`docs/POSTMORTEM-DSPARK-POOL-20261202.md` corrections).
- **Cross-check:** the llama.cpp ecosystem ships the same drafter with `--spec-draft-n-max` default
  3 (Unsloth Studio uses 2, "measured fastest at its default sampling", "values up to 7 are
  accepted: longer drafts land more tokens per step but spend more draft compute on tokens the
  target rejects") — i.e. even where it works, the ecosystem runs these drafters at depths 2–3,
  and on this card even depth 2 breaks the pool at 192 K context. `PARAMETER-SPACE.md`'s
  "draft_depth 0..15" should read **0..7**, and its rank-7 lever "costs KV memory this card does
  not have at 192K" was measured as a dead draft path and 21.4 GiB of cached deactivated weights
  (later attributed correctly; not draft state — see the top banner).

## 6. Protocol, artifacts, and reproduction

- Decks: `dspark-draft8-verdict/k-draft{0,2,8}.json` (built by `tools/c2/mkdecks.py`) — the deployed base
  (rows 4, ctx 196608, prefill 4096, max_tokens 32768, prefix 2, epochs 1, max_sessions 4) with
  `draft_depth` 0 / 2 / 8.
- `tools/c2/burst4.py` — 4 concurrent fresh sessions, distinct ~60 K prompts (165000 chars ≈ 59.9 K tokens
  at the measured 2.755 chars/token), 256 max tokens, per-request JSON (ok/status/ttft/gen_s/
  chunks/tok_s/usage or error body).
- `dspark_arm.sh` — the arm: start → await registration (ready/failed) → pool dump → burst 1 →
  pool dump → burst 2 → pool dump → (if survived: registration still `ready` and ≥2/8 ok) 2 pings +
  5 fresh 127 K via the existing `~/apuprof/driver.py` → stop. `speedonly.sh` — registration + speed
  only (used for the d0 speed re-run after the arm's initial driver-arg miss).
- Raw outputs in `dspark-draft8-verdict/`: `arm-d0.out`, `arm-d2.out`, `speed-d0.out` (arm logs
  with inline pool dumps), `burst{1,2}-d{0,2}.jsonl`, `speed-d0spd.jsonl`, `status-probe.json`
  (draft8 failure), `status-{start,b1,b2}.json` (d2 final states; `status-b2.json` carries the code-8
  error), `status-spd-d0spd.json`, `serve-d0.log` / `serve-d2.log` (serve logs incl. device-dispatch
  statistics; `serve-d2.log` shows the drafter kernels `g_dfl_tap`, `g_dsp_*`).
- Arms ran sequentially on port 8402, each arm its own server instance, host verified clean between
  arms (no GPU tenants, 0 kfd clients). d8 probe first, then d0 burst arm, then d2 burst arm, then
  the d0 speed run. The one aborted d0 run (a quoting bug in the first arm-script draft killed the
  registration poll, not the server) left no data and no state.
- Reasoning-model handling per the facts: 256 max tokens (> 40 truncation trap); the speed run
  discards its first two fresh requests as the warm-up.
