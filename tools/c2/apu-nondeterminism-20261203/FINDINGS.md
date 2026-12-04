# FINDINGS — greedy (t=0) decode on the production APU program is not bit-reproducible at ≥32k

**Window:** apu-nondeterminism-20261203. **Date:** 2026-12-03. **Host:** strix-play (read-only this window;
no service command, no compile, no GPU work was issued).

**Source of the bug:** `tools/c2/apu-spanl1-lds-l2-20261203/REPORT.md` §"Why the mismatches do not gate on the
kernel", `data/L2-DIFF.{json,txt}`, `data/noise-floor.json`.

**Program examined (whole file, all 83,682 lines):**
`tools/c2/apu-spanl1-lds-20261203/base.llm` — sha256
`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 5,855,509 B, 83,682 lines. This is the
production arm-A program by identity: the 20261203 L2 window read back
`program=4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef size=5855509` from
`/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` (REPORT.md §"Final production state"). Line
numbers below are `llm.loom:LINE` in that file; the local copy is byte-identical.

**Scope limit, stated up front (Observed):** `llm.loom` contains `kernel.def` bodies, 29 `func.def` inlines and
24 `template.decl` dispatch selectors — **and no host launch schedule**. `grep -c '^template.decl'` = 24, and
they cover only `g_ink_attention_flash2_{ts2,partial,swa,partial_swa}` and the GEMM/MoE family. **No
`template.decl` exists for `g_ink_attn_split*`, `g_ink_attn_split_span*` or `g_ink_attn_combine*`** — so which
of those the host launches at 192K decode cannot be settled from this file. The task brief's statement that
decode runs `g_ink_attn_split` / `_span_l1` is taken as given; I analyse both families and say where the
analysis differs between them.

---

## 1. Provenance: this finding now lives in the project

The finding was filed in the host's investigation tracker as **`46e5626b`**. In this repository, before this
window, `46e5626b` occurred in exactly **one** file — as a sentence in
`tools/c2/apu-spanl1-lds-l2-20261203/REPORT.md` (grep over the tree, `.git` excluded: 1 hit). There was no
project-level record of the mechanism, no ranked hypothesis list, and no experiment plan. Per this project's
rule that a project finding belongs in the project, this file is that record: the observed behaviour is
restated with receipts, the mechanisms are enumerated from the program text, ranked, each paired with a
single-variable experiment and a predicted signature, and the negative results (what the program text *rules
out*) are recorded with line numbers so the next window does not re-derive them.

I did not have access to the tracker entry itself; nothing here is copied from it.

---

## 2. Ranked mechanisms

Ranking key: *depth-gated* (only bites at ≥32k) > *state-reuse-gated* (needs a restored/forged span) >
*always*.

| # | mechanism | where (llm.loom) | why it can diverge | single-variable experiment | predicted signature |
|---|---|---|---|---|---|
| **1** | Reused-prefix conv-state replay takes the 3 history taps from a **capture buffer** whose index is `length-k` and whose extent is 8 slots, with **no bound on `length`**; falls back to the arena state, or to zero when `fresh`; and does nothing at all for `row ≥ 16`. | kernel `g_ink_sconv_replay_all` `llm.loom:20932`; taps `21001`,`21021`,`21042`; row gate `20960`; sources `20996-21047` | Three *different* sources for the same three floats (capture / arena / zero) selected by data (`length`, `fresh`). The capture index is `length-3 … length-1` bounded by `range(…,0,7)` — i.e. the kernel is only well-defined for `length ≤ 8`, and nothing in the kernel enforces that; a longer replay span reads past its 8-slot window into the neighbouring layer/row of `cap[16x8x48x6656]`, which is bytes some *earlier request* left there. | Same 32k prompt, 3 replicates, sequential, `max_tokens=256`, `temperature=0`, on a freshly restarted service: **`prefix_cache_capacity=0`** vs **`8`**; metric = number of distinct `sha256(content+"\n===REASONING===\n"+reasoning)` over the 3, plus first-divergence reasoning-char index per pair. | cap=8 → ≥2 distinct hashes, divergence inside reasoning chars 126–400. cap=0 → exactly 1 distinct hash if this is the source; still ≥2 distinct if the source is *not* cache state (see #3), which is the informative outcome. |
| **2** | The two SWA attention families read **different ring bases**: the split family reads the *writer* ring; the flash2 family reads the *reader* ring. The only kernel that populates the writer ring at a fork is gated on `length < 1024`. | split: `llm.loom:22509-22513` (binds `ring_rd`, uses `ring_wr`); flash2: `llm.loom:32003`,`32153` (uses `ring_rd`); fork copy `g_ink_swa_fork_copy_all` gate `llm.loom:21107-21112`, body `21113-21142` | At a forked span with `length ≥ 1024` the fork copy is skipped **and** the writer ring is never written by `g_ink_swa_commit` (commit is a prefill kernel for the span being computed). The split family then reads ring slots that no kernel wrote this step — stale arena bytes from whoever used that 1040·2048 B region last. 40 of the 48 layer visits are SWA. | Same 32k prompt, 3 reps, `prefix_cache_capacity=0` vs `8` **and** a second pair of prompts differing *only* in length by 16 tokens so the ring lap boundary aligns vs misaligns (`len ≡ 0` vs `len ≡ 8 mod 1040`). Metric: distinct hashes, and divergence-vs-`len mod 1040` correlation. | If the ring base is the source, divergence rate depends on `len mod 1040` (flat otherwise) and is confined to the SWA layers, i.e. it survives with the full-attention path untouched. |
| **3** | The fp8 K store multiplies K by a **norm-derived factor `min(22.627416610717773/‖k‖, 1)` that is neither stored nor inverted on the read path**; the read applies only a constant `0.08838834764831843` to Q. | store `llm.loom:23395`,`23398-23400`; V `23410-23412`; read `23593-23598`; Q scale `23456` | Not a nondeterminism on its own — the factor is a pure function of k. It is the **amplifier**: K as actually used is a clamped K, so the score gap between the top-2 logits is compressed, and every *other* one-ulp perturbation upstream (any of #1, #2, #4) is more likely to flip the argmax. The number of keys that enter a full-attention score is `pos`, so the chance that some position sits within one ulp of a flip grows with context length. | Same prompt at 8k / 16k / 24k / 32k (identical prefix, only the tail truncated), 3 reps each, `max_tokens=256`, `prefix_cache_capacity=8` held fixed. Metric: first-divergence reasoning-char index and its depth profile. | Divergence probability rises monotonically with depth while the first-divergence position stays pinned to the first near-tie (~tok 37–105). This is the *statistical* reading of "2k clean, 32k/180k not" and it is the one that does **not** require any kernel defect. |
| **4** | Page-map slot arithmetic is **not bounded by `pool`**: `slot = physical_page*16 + pos%16` then `plane_slot = plane*pool + slot`, with `physical` assumed only `range(…,0,134217727)`. | `func.def @g_kv_offset8` `llm.loom:37`; `physical32` bound `53`; `slot` `58`; `plane_slot` `59`; twin f16 helper `llm.loom:10-35` | If the allocator ever hands out a physical page index ≥ `pool/16`, plane 0's K write lands inside plane 1's V region — silent cross-plane aliasing whose severity depends on the page map, i.e. on eviction/refill history. Deterministic per allocation, not per run. | A prompt whose positions land in **one page** (≤16 tokens) vs **across many** (180k), `prefix_cache_capacity=0`, 3 reps each; metric = distinct hashes and the position of the first wrong token. | This hypothesis predicts **deterministic** wrongness that changes with the allocation, i.e. cap=0 still gives 1 hash (no run-to-run variance) and the error is a discontinuity at the page where `physical` crosses `pool/16`. Distinguishes cleanly from #1–#3. |
| 5 | MoE bucket: rows are assigned to expert buckets by **relaxed workgroup-scope atomics on a cursor**. | `g_moe_bucket` `llm.loom:42949` (count), `43012` (cursor); consume `g_moe_combine_sorted` `llm.loom:43164` | **Cannot** change the result: the combine folds slots 0..7 in fixed index order through `pos[token,s]` (`llm.loom:43201`,`43271`), so the permutation is a pure relabelling of rows. Ranked here only because it is the one cross-lane RMW in the MoE path and a future split-K-over-rows or a `pos`-sorting refactor would convert it into a real order dependence. | None needed — see §7. If challenged: decode-only (`tokens=1`) 3 reps at 32k; `assignments=8`, one atomic per distinct expert, order forced. | n/a (proven neutral). |
| 6 | Fallback/listed token-list append uses relaxed atomics to choose the list slot. | `g_attention_fallback_list` `llm.loom:17979`, `17991`; consume `g16_ink_attn_combine_listed` `llm.loom:31813` | **Cannot** change the result: the combine grids over list slots and folds `part_*[token,hd,0..s_eff)` in slot order (`llm.loom:31866`,`31874`); list position never enters a sum. The in-code comment "order does not matter" (`llm.loom:17970`) is correct for the accumulator. | None needed. Discriminating check if doubted: the list is per-token, so a permuted list must produce the argmax-identical first 32 tokens. | n/a (proven neutral). |
| 7 | Sampler tie-break at t=0. | `g_head_select` `llm.loom:17655`; greedy gate `17696`; `reduce<maxnumf>` then `reduce<minsi>` `17710`,`17713`; non-greedy top-k loop `17716-17751` | **Deterministic and not memory-ordered**: the tie-break is "max value, then lowest vocab index", implemented as two commutative associative reductions — no sort, no atomic, no uninitialised read, because `partials` is fully rewritten every step (grid `chunks=1563` `llm.loom:14134`, view `[spans]x1563x2xi32` `14404`). Routing is deterministic for the same reason (`g_ink_moe_topk` `19456-19467`). | None needed. Consequence: at t=0 two different outputs *require* different `partials`, i.e. different logits — which is why #1–#4 are the only live candidates. | n/a (ruled out). |

**The most important row is what the table collectively says:** every float reduction that crosses spans, waves,
groups or experts is **fixed in order by the program** (§7). The only nondeterministic orderings in the file
are *index-allocation* atomics, and each of them feeds a gather whose sum order is index-fixed, so they are
numerically neutral. Therefore the divergence is not "the reduction reassociated"; it is "two runs read
different bytes". The bytes can differ only where state survives a step: the SWA ring (#2), the capture buffer
and conv state (#1), and the page map (#4). #3 is the amplifier that decides whether a one-ulp byte difference
becomes a different token at all.

---

## 3. The KV path: store vs read, and the quantisation step named

**Store side — `g_ink_kv_prep_store` `llm.loom:23348` (full-attention layers, 1024 B/position/plane):**

```
23371:  %qk_thr = scalar.constant 22.627416610717773 : f32      // 16*sqrt(2)
23392:    %ktot = kernel.subgroup.reduce<addf> %ksq : f32
23393:    %kn0 = scalar.sqrtf %ktot : f32
23394:    %kn = scalar.addf %kn0, %eps : f32
23395:    %kf = scalar.minnumf %kf0, %one_f : f32                 // kf0 = qk_thr / kn
23396:    %kout = vector.mulf %k0, %kfv : vector<4xf32>
23398:    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
23400:    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>
```
```
23405:    %vmn = scalar.mulf %vtot, %inv_D : f32                  // inv_D = 1/128
23406:    %vvr = scalar.addf %vmn, %eps : f32
23407:    %vir = scalar.rsqrtf %vvr : f32
23410:    %v8 = vector.fptrunc %vout : vector<4xf32> to vector<4xf8E4M3>
23411:    %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf8E4M3>
```

**The quantisation step:** round-to-nearest-even of `k · min(16√2/‖k‖, 1)` and of `v · rsqrt(mean(v²)+1e-6)` to
**fp8 e4m3** — an *absolute* fp8 conversion with **no per-position or per-page scale**. K's scale is a norm
clamp; V's is a per-position RMS normaliser.

**Read side — `g_ink_attn_split` `llm.loom:23419`, K/V loads inside the page loop:**

```
23456:  %scale = scalar.constant 0.08838834764831843 : f32      // 1/sqrt(128), applied to Q only
23593:                %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
23594:                %kh8 = vector.load %kc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
23595:                %k4 = vector.extf %kh8 : vector<4xf8E4M3> to vector<4xf32>
23597:                %vc = buffer.view %arena[%vo] : buffer -> view<8x32x4xf8E4M3>
23598:                %vh8 = vector.load %vc[%kh, %lane, %c0] : view<8x32x4xf8E4M3> -> vector<4xf8E4M3>
```

**Observed asymmetry:** the store divides K by a *per-(token,head) norm* and V by a *per-(token,head) RMS*; the
read multiplies only Q by a constant. So the KV in the pool is not a scale-and-offset quantisation of the K/V
that attention computes with — the norm factors are unrecoverable from the pool. That is deterministic and is
consistent with the model being correct (probes 12/12 at 2k), but it means **any path that recomputes a KV row
instead of copying the stored bytes cannot reproduce the stored bytes**, and it means the fp8 rounding error is
larger than a plain fp8 quantisation of the same row would be. It is the mechanism behind "a one-ulp difference
in an attention reduction lands in the first few dozen generated tokens".

**Second, larger correction to the premise (Observed):** KV is **not** fp8 everywhere. The 40 SWA layer visits
use a **f16 ring**: `g_ink_kv_prep_store_swa_ring` `llm.loom:21144` writes `view<8x32x4xf16>` at
`pos_bytes = 2048` (`llm.loom:21181`) into a **1040-position** ring (`%cWIN = 1040`,
`llm.loom:21161`, `%rp = pos % 1040`, `llm.loom:21180`), while 2 of every 3 layer visits are sliding-window.
So at 192K: 8 full-attention visits read 1024 B/position fp8 over the whole context; 40 SWA visits read
2048 B/position f16 over a 1024-position window. The 1040 ring has 16 slots of slack so that the read window
`[pos-1023, pos]` never aliases the slot being written in the same lap — that slack is deliberate, not a bug.

**Prefix-cache mechanics visible in the program (Observed):**
`func.def @g_gdn_slots` `llm.loom:18016` returns `(reader, writer, fresh)` per (row, span start):
`reader = read64 if start == fork64 else write64` (`llm.loom:18026`), `fresh = (start == 0)`
(`llm.loom:18034`). A forked row therefore reads the *parent's* state and writes its own. The only program-side
thing that makes the child's ring usable is `g_ink_swa_fork_copy_all` (`llm.loom:21075`), whose gate is
`start != 0 && start == fork && read != write && length < 1024` (`llm.loom:21107-21112`). **Long spans are
excluded from the copy by construction**, on the assumption that `g_ink_swa_commit` (`llm.loom:21270`) has
already written their last 1024 positions — true only for spans the program *computed*, not for spans the
runtime *restored*.

---

## 4. Depth dependence — what can only bite at ≥32k

| mechanism | 2k | ≥32k | why |
|---|---|---|---|
| #1 conv-state replay | no | yes | needs a span with `start != 0` (⇒ a second prefill epoch ⇒ depth > `chunk_size` = 4096, per `docs/PREFIX-CACHE-1151.md:26`) **and** a restored/forked row. At 2k the single epoch starts at 0, `fresh` is true, and `g_ink_swa_fork_copy_all`'s `nz_start` is false, so none of the fork/replay machinery runs. |
| #2 SWA ring base | no | yes | same gate: `at_fork && read != write` only exist once a prefix record exists, and a record exists only for prompts longer than one prefill chunk. |
| #3 fp8-K amplifier | weak | strong | full-attention score count = `pos`: 2048 keys at 2k, 32k at 32k, 180k at 180k. Near-tie density rises with key count. Not structural — statistical. |
| #4 page-map aliasing | no | yes | 128 pages at 2k vs 2048 at 32k vs 11,520 at 180k; the aliasing can only fire when the allocator's physical page index reaches `pool/16`. |
| #5/#6/#7 | — | — | depth-independent (and neutral, §7). |

**Which one explains "2k clean, 32k/180k not", and with what evidence.** The clean discriminator is a
*structural* one, not a statistical one: **at 2k the prompt fits in a single prefill epoch and no prefix record
can exist, so every state-reuse gate in the program is closed; at 32k and 180k there are 8 and 44 epochs, a
record exists, and every gate is open.** That makes #1 and #2 the only mechanisms whose *reachability* changes
at exactly the depth where the failure starts. #3 is the reason a one-ulp difference becomes a different token
at all, and it predicts the observed *shape* — divergence confined to the first ~35–105 reasoning tokens, then
semantically identical continuations — better than any of the others.

**Honest tension, not smoothed over.** The 32k probe was run with `cached=0` on both sides and still diverged
(`REPORT.md` control table: "32k: arm A m vs c (c fresh, cached=0) diverge @ reasoning char 207"). If both
sides really had no cache record, no fork existed and #1/#2 cannot fire — which would leave #3 (statistical,
plus an unidentified byte-level source) as the only explanation for that pair. The `prefix_cache_capacity=0`
experiment below is designed to settle exactly this ambiguity; I do not claim it is settled.

---

## 5. Experiments to run — one variable each

All requests: `temperature 0`, `max_tokens 256`, one request at a time, same prompt bytes, fresh service start
where stated; metric is `sha256(content + "\n===REASONING===\n" + reasoning)` plus the first-divergence
reasoning-char index per pair. **Run the A-vs-A repeatability pre-check first at every depth** (3 replicates,
`prefix_cache_capacity` fixed) — that is what made this window interpretable, and it must not be dropped.

1. **E1 — cache on/off (decides #1/#2 vs "not cache state").** 32k prompt, 3 reps, `prefix_cache_capacity=0`;
   then restart, 3 reps, `prefix_cache_capacity=8`. Predicted: cap=8 ≥2 distinct hashes; cap=0 → 1 hash (source
   is cache state) or ≥2 (source is not; go to E2/E4).
2. **E2 — ring lap alignment (decides #2).** Two prompts identical except length, `len ≡ 0` vs `len ≡ 8`
   mod 1040, both 32k-class, 3 reps each, cap=8. Predicted if #2: divergence rate differs between the two
   lengths; if flat, #2 is not it.
3. **E3 — replay-span length (decides #1).** A prefix restored at a point whose span length is ≤ 8 vs ≥ 64
   (choose the fork by prompt length mod chunk), 3 reps each, cap=8. Predicted if #1: the ≤8 fork is
   reproducible (taps come from `cap`), the ≥64 fork is not (taps index past the 8-slot capture).
4. **E4 — depth ladder (decides #3).** 8k/16k/24k/32k, identical prefix, 3 reps each, cap=8 fixed. Predicted if
   #3 only: divergence probability rises monotonically with depth, first-divergence position pinned near the
   first near-tie; if a depth step suddenly jumps, that step is a structural gate (#1/#2/#4).
5. **E5 — page spread (decides #4).** 16-token prompt vs 180k prompt, cap=0, 3 reps each. Predicted if #4:
   cap=0 gives 1 hash at both depths (no run-to-run variance) and the 180k output is *deterministically* wrong
   at a page boundary; if 180k shows run-to-run variance with cap=0, #4 is not the cause.
6. **E6 — occupancy (rules out scheduling-dependent shared state).** Same 32k prompt, 3 reps, with all four
   rows idle vs one row holding a resident session. Predicted: if the divergence changes with occupancy, some
   buffer is shared across rows (pool reuse); if unchanged, the source is per-request.

---

## 6. What this does to the equivalence ladder

- **L1 still stands and is untouched.** The same pair was byte-identical on the Rocjitsu oracle
  (`max_abs 0.0`, `apu-spanl1-lds-20261203/bridge-l1-4sess-diff.json`). Nothing here weakens it: L1 drives
  kernels directly with fixed inputs, so it never reaches the state-reuse machinery of §3.
- **Greedy token identity of free-running generations is not a valid rung at ≥32k on this service**, and this
  window is the evidence for that, not merely the claim: the same program, same prompt bytes, cache off,
  produced 3 distinct outputs. Before this window the ladder was read as "L1 passed, so long-context token
  identity is a weaker but usable probe". It is not: at ≥32k the instrument's own noise is the same size and in
  the same position as the signal (chars 126–568 vs 126–207).
- **A repeatability pre-check becomes a precondition, not an optional control.** At every depth, before any
  arm comparison: 3 reps of one arm. If they disagree, that depth is uninterpretable for that arm and no A-vs-B
  number may be reported there. 2k keeps token identity as a legitimate instrument until this is fixed.
- **docs/23's L2 (full-vocab KL via a capture-patched sequence package) is the rung that survives**, and it is
  the only one that can: `docs/23-EQUIVALENCE-METRICS.md:53` records "two cold deployments of the same arm
  produce **KL exactly 0.0** — bit-identical logits over 184,000 tokens", i.e. teacher-forced, single-request,
  cold-cache at 184k **is** bit-reproducible on this platform. That is strong evidence that the arithmetic is
  deterministic at depth and the nondeterminism is confined to the serving-side state path — and it means the
  KL instrument does not inherit this bug, provided both arms are measured with the same cache state and the
  patch text is verified identical (`docs/23-EQUIVALENCE-METRICS.md:28-31`).
- **Do not let this be recorded as a kernel defect.** Nothing in §7 shows a kernel computing a different value
  from the same inputs. The only defensible statement is the negative one: *this service cannot show that two
  arms are token-identical at ≥32k, so token identity cannot gate a deploy there.* The next deploy gate must be
  L2-KL, or a content-channel gate with the reasoning channel explicitly excluded and the exclusion recorded —
  not a relaxed threshold on the same proxy.

---

## 7. Ruled out, with receipts (negative results)

1. **Span partials are not combined in a scheduling-dependent order.** `g_ink_attn_combine` folds spans with a
   sequential `scf.for %s = [%c0 to %s_eff]` — `llm.loom:23787` — over `pm/pl/po[token,hd,s]`, i.e. ascending
   logical span index. `g16_ink_attn_combine_listed` does the same — `llm.loom:31866`, `31874`.
2. **The split's span partition is stable.** `s_eff = min(ceil(n_keys/8), 256)` and `chunk = ceil(n_keys/s_eff)`
   in both the split (`llm.loom:23492-23500`) and the combine (`llm.loom:23777-23778`) — same formula, derived
   only from `pos`, so the partition a reader assumes is the partition the writer produced.
3. **The head reduction is fixed-order.** `subgroup.shuffle<xor>` tree at `llm.loom:14522-14536`, then
   `reduce<maxnumf>`/`reduce<minsi>` at `17710`/`17713`. No sort, no atomic, no uninitialised read.
4. **Routing is fixed-order.** `g_ink_moe_topk` `llm.loom:19456-19467`: 8 rounds of `maxnumf`+`minsi`, ties to
   the lowest expert index, weights summed in round order.
5. **MoE combine is permutation-invariant w.r.t. the bucket atomics.** `llm.loom:43201`…`43271` fold slots 0..7
   in index order through `pos[token,s]`.
6. **Temp-0 ties are impossible from ordering**: at t=0 the sampler needs different `partials` to emit a
   different token, so any divergence is upstream (this is what makes §2 a byte problem, not an order problem).

## 8. Gaps found while looking (not claimed as mechanisms)

- `g_ink_attn_split_swa` (`llm.loom:22434`) computes `s_eff = min(ceil(n_keys/32), cS)` with `cS = 32` in the
  launch grid (`22437`) but **`cS = 256` in the body** (`22458`), while `g_ink_attn_combine` uses
  `ceil(n_keys/8)` capped at 256 (`23777`). If one combine serves both families, the combine would read spans
  32..127 that the SWA split never wrote. The 12/12 probe pass at 2k falsifies that reading, so **the SWA
  layers must consume a different combine** — but no `_swa` combine kernel exists in the file. Unresolved from
  the program text alone; needs the launch schedule.
- The comment above the SWA decode store (`llm.loom:21328`, "reading directly from writer_ring[kp & 1023]") and
  `g_ink_swa_commit`'s comment (`llm.loom:21269`, "writer_ring[pos & 1023]") both say 1023/1024 where the code
  uses `%cRING = 1040` (`llm.loom:21292`, `22520`). Code and comment disagree; the code is consistent with itself, the
  comments are stale.
- `REPORT.md` verdict line says 2k is "7/7 identical" and its table has 7 rows at 2k; the task brief says
  "8/8 rows byte-identical". One of the two counts is wrong; the table (7 rows: m2k-s31..s34, n2k, a2k, c2k) is
  the artifact, so 7 is the supported number.
- The 3-replicate diagnostic is not 3-from-scratch: `noise-floor.json` shows cached 0 / 28672 / 28672 with three
  distinct sha256 (`78bc07d6…`, `edbc02f1…`, `2c3527f7…`). That is one fresh and two cache-hit runs, not three
  fresh runs — the "3 distinct outputs" claim is sound but the cache is a confound in that specific triple.

## 9. Unknown / would need

- **Which kernels the host launches** at 192K decode (`g_ink_attn_split` vs `g_ink_attention_flash2_*`). Not in
  `llm.loom`; needs `gen_llm.py`'s schedule or a serve-side launch trace.
- **Whether `prefix_cache_capacity` is 1 or 8 in the live APU unit** — `docs/PREFIX-CACHE-1151.md` argues 1 is
  the likely effective value, and the L2 window's `cached=4096`/`cached=28672`/`cached=176128` observations are
  consistent with either. This decides whether #1/#2 are reachable at all.
- **The pool size and page-allocator policy** (`pool` and `blocks` per launch), needed to know whether #4 can
  fire — not in the program text; it is a serve-side argument.
- **Whether the runtime restores KV blocks or only checkpoints** on a prefix hit (docs/PREFIX-CACHE-1151.md
  says blocks are retained, `state.c:479-480`), which decides whether §3's fork-copy gap is reachable.
- **Not measured here:** anything about timing, the GPU, or the service. This report is a reading of one file.

## 10. 2026-12-04 update — E1 informative outcome run (tools/c2/apu-determinism-20261203)

The cache confound flagged in §3/§8 (the 3-replicate "noise floor" triple was 1 fresh + 2
cache-hits) was resolved experimentally:

- **Three FRESH 32k runs with `prefix_cache_capacity=0`** (deck-swap verified in-band: gauge
  `prefix_cache_endpoints 0.0`, `usage.cached=0` on every request) → **three distinct outputs**
  (sha `f230b443…`, `91f1e90b…`, `47c57fa0…`). Inter-request prefix-cache state is **not** the
  divergence mechanism (verdict R1 in that window's RESULTS.md).
- **The determinism flip is between 2k and 8k**, not at 32k: 2k byte-identical in all 7 rows
  (both caps); 8k/16k/32k all 3/3-pair divergent, reasoning char ~126–367. 8k is the first prompt
  needing a second 4096-token prefill epoch — the same `span start != 0` gate §4 identified for
  #1/#2. A gradual fp8 near-tie-density model (#3 alone) cannot explain 3/3 divergence at 8k.
- Batch composition, prompt identity, and cache on/off: no effect (R3/R4). Content channel stable
  in all 13/13 groups (R5) — content-only hashes remain a usable instrument at ≥8k.
- This re-frames #1/#2: the state-reuse path must fire **within a single request's multi-epoch
  prefill** (continuation epoch, `start != 0`, no inter-request record involved), or the source
  is an as-yet-unidentified kernel behind the same gate. The §9 serve-side launch trace (2k vs 8k
  kernel/span metadata diff) is now the single discriminating experiment; a 4k–7k fine depth scan
  would localize the flip to the epoch boundary.

Full data: `tools/c2/apu-determinism-20261203/RESULTS.md` + `results/` (pre-registered in that
window's PLAN.md, commit `a09bb2b…`, 2026-12-04 03:36:44Z; window 03:39–03:48Z; production
restored and verified).
