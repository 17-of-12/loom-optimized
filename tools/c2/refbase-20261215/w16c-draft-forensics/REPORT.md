# W16-C — draft-path forensics: why acceptance is 0.0000 and what the 45–67 ms actually is

**Lane:** W16-C (implement-halogen, no card, no service restart — read-only).
**Date:** 2026-12-16.
**Question (Architect D1):** draft acceptance is 0.0000 at 4×33K (W9-A: 0.0000 vs 0.0000, 0/32,512 both
arms) and at c4_steady (218.8 tok/s drafted @ 0.0 vs 226.1 undrafted), and the profiling bundle
`tools/c2/casper-profwin-20261214/` shows a 151-record `g_spec_accept`/`g_dsp_*` "draft phase" followed by a
45–67 ms device-idle gap before the target forward pass. Is the deficit in the drafter kernels or in the
verify step's batching?

**Verdict in one line:** the deficit is in neither. The profiled epochs were **gated**
(`control.loom` occupancy/context gate), so the drafter's `@llm_dflash_propose` never dispatched **once**
in 86,837 records — the drafter cannot be accepted-atoms-correct while it emits no proposals — and the
45–67 ms is **host-side submission latency**, not device work (the drafter's own device cost is 0.88 ms
per epoch, 1.3–2.0 % of the time blamed on it).

---

## 1. What I read (everything below is from these sources)

| source | what it gave |
|---|---|
| `tools/c2/casper-profwin-20261214/{REPORT.md,driver.sh,analyze.py,evidence/analysis.json,tmp/profwin-20261214/dispatches.json}` | the profiled capture: 86,837 dispatch records, 41 `@g_head_select` anchors, status `TRUNCATED` (13,478 records dropped), program `113c95b7…` |
| `tools/c2/refbase-20261215/w8a-combined/build/step0-pristine.loom` (sha256 `113c95b7…`) | the program **that was profiled** — kernel index, command bodies, branch conditions |
| `tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom` (sha256 `534f6e73…`) | the **current production** program; confirmed live on casper (`sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `534f6e7353c0544f…`) |
| `tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/control.loom` (225,076 B — byte-size match with the live `/opt/loom/…/program/control.loom`) | the gate logic (§4) |
| `tools/c2/refbase-20261215/h2-ckpt-diff/{gguf_head.py,out_casper/old_head.json}` | GGUF header reader (written in W13-A) + target-GGUF header |
| casper (192.168.4.15) `/opt/loom/Inkling-2-Mini-fp8kv/` | live file inventory; `model.json`; `parameter/dspark-Inkling-2-Mini-Q8_0.gguf` header |
| `docs/MODEL-CARD-INKLING2-20261206.md`, `docs/DRAFTING-RECORD-20261206.md` | the drafter's provenance (trap 48) and the acceptance history the lane is chasing |

No git commit by me except this report + `records/` (controller commits).

---

## 2. Draft-path kernel inventory (production program `534f6e73`) and what the profile shows

Program side (all five `command.def`s; line numbers and launch-site counts from **`534f6e73`**, the program
running today; the profiled program `113c95b7` has the same command set at different lines — its
`@g_spec_accept` def is line 40338, launch 81610):

| command | line | launch sites | drafter kernels it launches |
|---|---|---|---|
| `@llm_prep_q8_0_q4_0` | 42870 | 41 | none |
| `@llm_advance` | 51450 | 3,829 | none (tail: `@g_head_mv_t4_q8_p40` 67685, `@g_head_select` 67696, `@g_logits_export` 67701 behind `scf.if %logits_on` / `config.get @llm.logits`) |
| `@llm_verify` | 67710 | 3,822 | `@g_spec_rows` 82704, `@g_head_select` 82728, `@g_spec_accept` 82729 (**def 40951**), + `@g_ink_sconv_replay_all` 82732 behind `scf.if %not_gated` |
| `@llm_dflash_warm` | 82743 | 38 | `g_dsp_save_frnn` ×1, `g_dsp_fuse_norm` ×3, `g_dsp_kv_store_swa` ×2, `g_dsp_kv_store_paged` ×1 (+ `g_token_info`, `g_quant_q8`, `g_mv_q8_0_k2304_t4_q8` variants) |
| `@llm_dflash_propose` | 83004 | 125 | 36 unique: `g_dsp_prepare` 1, `g_dsp_embed` 1, `g_dsp_qk_rope` 3, `g_dsp_attn_split_swa` 2, `g_dsp_attn_split_full` 1, `g_dsp_attn_combine` 3, `g_dsp_add_norm` 6, `g_dsp_markov_joint/state/out` 1 each, `g_dsp_zero_state` 1, `g_dsp_step_commit` 1 (+ `g_token_info`, `g_head_select`, `g_head_mv_t4_q8_p40`, `g_row_scale_f16`, `g_mv_*`) |

Capture side (whole 86,837-record bundle, and per step):

| kernel | program launch sites | dispatches in capture | device time |
|---|---|---|---|
| `g_dsp_fuse_norm` | 3 (warm) | **123** = 3 × 41 epochs | 31.739 ms |
| `g_dsp_kv_store_swa` | 2 (warm) | **82** = 2 × 41 | 2.550 ms |
| `g_dsp_save_frnn` | 1 (warm) | **41** = 1 × 41 | 0.184 ms |
| `g_dsp_kv_store_paged` | 1 (warm) | **41** = 1 × 41 | 1.601 ms |
| `g_spec_rows` | 1 (verify) | 7 | 0.038 ms |
| `g_spec_accept` | 1 (verify) | 7 | 0.052 ms |
| `g_head_select` | 3 (adv/ver/propose) | 41 | 0.081 ms |
| `g_head_mv_t4_q8_p40` | 3 | 41 | 19.483 ms |
| **all 36 `@llm_dflash_propose`-only kernels** (`g_dsp_prepare`, `g_dsp_embed`, `g_dsp_qk_rope`, `g_dsp_attn_split_swa/_full`, `g_dsp_attn_combine`, `g_dsp_add_norm`, `g_dsp_markov_joint/state/out`, `g_dsp_zero_state`, `g_dsp_step_commit`) | 125 | **0** | **0 ms** |
| `g_ink_sconv_replay_all` (verify, `scf.if %not_gated`) | 1 | **0** | 0 ms |
| `g_logits_export` (advance, `scf.if %logits_on`; `model.json` sets `"llm.logits": false`) | 1 | 0 | 0 ms |

**The drafter's per-epoch device cost is 36.07 ms / 41 epochs = 0.88 ms.** The `@llm_dflash_warm` stage
executes *exactly* its static site count in all 41 epochs (3/2/1/1 → 123/82/41/41) — warm is not the
problem and is not miscounting. `@llm_dflash_propose` executes **nothing at all**, not in the clean epochs
and not in the three "drafted" epochs either.

Step-level table (`evidence/analysis.json`, verified by re-segmenting `dispatches.json`):

| step | first record | n | span | busy | idle | max intra-step gap |
|---|---|---|---|---|---|---|
| 0 (clean) | 72782 | 1,982 | 22.965 ms | 21.067 ms | 1.90 ms | 0.255 ms |
| 1 (drafted) | 74764 | 2,114 | 91.441 ms | 22.196 ms | **69.22 ms** | **67.252 ms at record 150** |
| 2 (clean) | 76878 | 1,982 | 23.155 ms | 21.337 ms | 1.82 ms | 0.255 ms |
| 3 (drafted) | 78860 | 2,114 | 70.547 ms | 22.902 ms | **47.65 ms** | **45.650 ms at record 150** |
| 4 (clean) | 80974 | 1,982 | 23.218 ms | 21.432 ms | 1.76 ms | 0.255 ms |
| 5 (drafted) | 82956 | 2,114 | 69.716 ms | 22.563 ms | **47.13 ms** | **45.246 ms at record 150** |
| 6 (partial) | 85070 | 1,749 | 23.103 ms | 21.119 ms | 1.98 ms | — |

---

## 3. What the "151-record draft phase" really is

In **every** decode step (clean and drafted alike) the first 151 records are the same set
(device time 1.710 / 1.721 / 1.725 ms for steps 4 / 1 / 5):

| records | content | device time |
|---|---|---|
| 2 | `g_head_select`, `g_spec_accept` — the *tail of the previous epoch's* `@llm_verify` | 0.010 ms |
| 17 | `@llm_dflash_warm` body (`g_token_info`, `g_dsp_save_frnn`, 3× `g_dsp_fuse_norm`+`g_quant_q8`+2× `g_mv_q8_0_k2304_t4_q8`, 2× `g_dsp_kv_store_swa`, `g_dsp_kv_store_paged`) | 0.036 ms |
| 132 | prologue + 4 layer visits of a **target** forward (`g_token_info`, `g_ink_swa_fork_copy_all`, `g_embed`, `g_ink_copy_buf`, `g_ink_rms_norm_q8` ×8, `g_mv_q8_0_k2304_t4_q8_r1` ×20, `g_ink_bf16_proj` ×4, `g_ink_qr_prep` ×4, sconv/attn/moe sets ×4) | 1.68 ms |

So of the 151 records **9 are drafter kernels and they cost 43 µs**; the other 142 (1.68 ms) are target
kernels. The architect's "45–67 ms draft phase" therefore cannot be the draft kernels: their entire
per-epoch cost is 0.88 ms (§2).

The 132-record block only exists in the three drafted steps (multiset-diff of the drafted vs clean step =
exactly those 132 records; the block's kernel multiset equals the multiset of the *next* 132 records after
the gap, `Counter == Counter` → **True**, while only 25/132 durations match → a second execution of the
same dispatch list, not a re-emitted record). Its 36 `@llm_verify`-body names are a 132/132 match against
`@llm_verify`'s static list and only 105/132 against `@llm_advance`'s, and 8/132 against
`@llm_dflash_propose`'s — so it is *target-forward* work, not the drafter. Two readings remain, and they
change nothing in the verdict: (a) one `@llm_verify` submission split into 132 + 1,963 dispatches by a host
stall, or (b) a duplicated short instance plus the full one. The confirm window in §6 closes it.

---

## 4. Why acceptance is 0.0000 — the occupancy/context gate (`control.loom` 4020–4090)

`control.loom` (the control pass that fills `@llm_verify`'s metadata) computes, in one place, the flag that
`@epoch` later reads:

```loom
// occupancy / context gate: all spans speculative and at least 2 of them -> verify the anchors only
%try        = first_count > 1
%nspec      = Σ over spans of (request[s,7] /* credit */ != 0)          // speculative spans
%all_spec   = nspec == first_count
%few_spans  = first_count < 32
%gate_slot  = min(first_count, 31)
%gate_raw   = control_state[1700][gate_slot]                             // 32-entry gate table
%gate_shape = few_spans ? gate_raw : 0
%flag_value = (all_spec && (occupied || ctx_over) && has_shape) ? gate_shape : 0
view.store %flag_value, control_state[1676]                              // <-- @epoch reads this slot
%length     = gate ? 1 : length_host                                     // ONE token per span when gated
```

and `@epoch` (4282–4320) consumes it:

```loom
%flag      = control_state[1676]        %gated = flag != 0        %ungated = flag == 0
%propose_on = (proposes != 0) AND %ungated
scf.if %propose_on { @execute_5(%pstage, …) }                       // propose ONLY when ungated
%vstage  = gated ? (flag >> 8) : verify_view[eff_index]             // gated -> fixed verify stage
%target  = scf.if %verify { @execute_7(%vstage, …) ; @feedback(results, 40·spans) } else { @execute_6(...) }
```

The profiled workload is exactly the condition the gate fires on: **4 spans, all of them speculative,
`first_count = 4 > 1`** ⇒ `flag = gate_table[4] ≠ 0` ⇒ `gated = true`. Consequences, each one independently
confirmed in the bundle:

1. `propose` is skipped → **0 dispatches of all 36 `@llm_dflash_propose` kernels** (§2). The drafter never
   writes a proposal, so `@g_spec_accept(%spans, %rows, %t, %metadata, %tokens, %predictions, …)` compares
   the target argmax against a `%tokens` slot the drafter never wrote → **acceptance 0 by construction**.
2. `length` is forced to 1 token per span ("verify the anchors only") → the verify body that ran is the
   rows=4 t4-variant with `g_token_info` grid `4×1×1`, exactly as recorded.
3. `@g_ink_sconv_replay_all` (launched only under `scf.if %not_gated` in `@llm_verify`) → **0 dispatches**
   in the whole capture, i.e. the *program itself* reports every profiled verify as gated.
4. `g_logits_export` is 0 because `model.json` sets `"llm.logits": false` (the launch is behind
   `scf.if %logits_on`) — unrelated to drafting, listed so the zero is not misread.

Cross-checks against the recorded history: acceptance is non-zero exactly when the gate cannot fire —
`draft_depth 2, t=1` → 0.8144 (W8-A/W16-B content-equivalence; `first_count = 1` ⇒ `%try` false ⇒ flag 0)
and the APU's 46.3 % at 32K with rows=1 — and it is 0.0000 in every rows>1 measurement (W9-A 4×33K
0.0000 vs 0.0000; c4_steady 0.0; this bundle). That is the discriminating variable, not context length:
**`rows == 1` accepts, `rows > 1` accepts nothing.**

---

## 5. What the 45–67 ms actually is

* Device busy time is the **same** in both step shapes (21.07–21.43 ms clean vs 22.20–22.90 ms drafted).
  The entire extra cost is inside `span − busy`, i.e. time in which **no kernel is resident**: 47.13–69.22 ms
  vs 1.76–1.98 ms.
* In each drafted step it is **one single gap**, at exactly record index 150, of 67.252 / 45.650 / 45.246 ms
  (steps 1/3/5). The clean steps' largest intra-step gap is 0.255 ms. A gap between two dispatch records on
  `HRX queue 0` (single queue, single agent in the capture) means the queue was drained and the host had not
  submitted the next batch — i.e. **host-side submission latency**, not kernel time and not the drafter.
* The gap sits precisely at a *command-submission boundary* (end of the 132-dispatch block, start of the
  1,963-dispatch verify body, §3). Between two `@execute_*` submissions the SDK does: the `@feedback`
  device→host readback (`40 B × span_count` results after verify / `4 B × span_count` outputs after advance),
  `buffer.alloca<global>` chains for the next command's scratch, sampling and detokenisation in the service.
  `dispatch-events` profiling records **kernels only**, so all of that appears as idle.
* Ranked candidates for that host stall, best first:
  1. **Verify-path `@feedback` readback + sampling** on the gated path (the drafted steps are the ones whose
     verify produced a results buffer to read back; 45–67 ms of host work for 4 rows is consistent with a
     blocking `hal.buffer` readback + the service's sampling/streaming path rather than with a device stall).
  2. **Profiler flush / ring-buffer stall** — the bundle is `TRUNCATED` with 13,478 dropped records; a flush
     pause has exactly this shape, though 45–67 ms is large for it. Only an A/B without profiling separates it.
  3. **Pool/arena work** (`--parameter_idle_ms=15000`, row slab churn) — plausible, but the DRAFTING-RECORD's
     retention measurement (21.4 GiB `retained.cached`) applies to `draft_depth 2` at 4×60K, and the pool was
     not the failing resource in this window.
* Rejected outright: "`g_spec_accept`/`g_dsp_*` cost 45–67 ms" — those kernels total 36 ms for the **whole
  capture** (0.88 ms per epoch).

---

## 6. Minimal confirm window (one host-session window, ~35 min, no code change)

Three arms, all with the *current* deck (`rows 4`, `context_capacity 196608`, `max_tokens 8192`,
`prefix_cache_capacity 2`, `admission_overtakes 0`) and the same prompt corpus; the ladder exists to
separate "gated" from "rows>1" from "profiling artefact":

| arm | deck knob | prompt tier | measures |
|---|---|---|---|
| A | `draft_depth 2`, **rows 4** (as today) | 2K probe (1.5 s) + 12K cold (9 s) | tok/s, `accepted/proposed`, per-step wall |
| B | `draft_depth 2`, **rows 1** (gate cannot fire: `first_count > 1` false) | same two tiers | expected: acceptance ≈ 0.81, no 45 ms stall |
| C | `draft_depth 0`, rows 4 (the pre-W16-A production config) | same two tiers | the undrafted baseline (c4_steady 226.1 tok/s reference) |

Then, in the same window, one **non-profiling** and one **profiling** capture of arm A on the current
program (`534f6e73`, not `113c95b7`) so the 45–67 ms gap is either reproduced or retired:
`driver.sh`'s recipe (`--device_profiling_mode=dispatch-events
--device_profiling_output=…/step.irpf --device_profiling_flush_interval_ms=100`, driver.sh line 68), and the
plain
`bin/acceptance.py` wall-clock run whose per-step medians A/B against it. If the gap disappears off the
profiler, candidate 2 wins and D1's cost number must be revised; if it persists at rows 4 and is absent at
rows 1 (arm B), candidate 1 wins.

To settle §4's mechanism directly, dump `control_state[1676]` and `control_state[1700][4]` after one epoch of
arm A (both are plain `view<1xi32>` / `view<32xi32>` slots, so a `hal.buffer` readback of the control buffer
suffices) — the prediction is `flag ≠ 0` at rows 4 and `flag == 0` at rows 1, with the *proposed* count
non-zero in both. That is the single measurement that converts this report's §4 from a strong inference into
a proven cause, and it also tells us whether `gate_table[4]` encodes the shape/stage the W16-A deck intends.

---

## 7. GGUF-tensor check (the W13-A failure class) — clean, no missing tensors

`model.json` → `variants.gguf.services.chat.parameters`:
`model.files = [parameter/Inkling-2-Mini-UD-Q4_K_XL.gguf]`, `draft.files = [parameter/dspark-Inkling-2-Mini-Q8_0.gguf]`.

| file | on disk (casper, 2026-12-16) | recorded | result |
|---|---|---|---|
| `dspark-Inkling-2-Mini-Q8_0.gguf` | 402,278,560 B, sha256 `2ec78510da837e8f…f674f3773`, `general.architecture = dflash` | card says 54 tensors, same sha256 | **54 tensors; 54 bound names; 0 missing, 0 unbound** |
| `Inkling-2-Mini-UD-Q4_K_XL.gguf` | 17,629,759,456 B | card `e62d463c…`, 734 tensors | `token_embd.weight`, `token_embd_norm.weight`, `output.weight` all present (what `%w_embed`/`%w_phead` bind) |

Record: `records/dspark-gguf-head-2ec78510.json` (header dump pulled from casper with
`h2-ckpt-diff/gguf_head.py`). One convention note, not a defect: the program's views for the 27 `q8_0`
drafter tensors use the **64-element / 68-byte** block geometry (`blk.0.attn_k.weight` →
`view<2506752xi8>` = 2,359,296/64 × 68) while the GGUF declares `q8_0` (32/33 → 2,432,256 B); this is the
same convention the program uses for the *target* file's 153 id-8 tensors and it works there, so it does not
explain the drafting failure. (24 f32/bf16 drafter views match their tensors exactly.)

So the W13-A class of bug (a bound-but-absent drafter tensor) is **not** present in the current deployment.

---

## 8. Recommendation (what to do with D1)

Keep D1 as the highest-expected-return lane but re-point it: the fix is **not** in `@g_dsp_*` and not in the
verify batching. It is that at `rows > 1` the gate turns the epoch into an anchor-only verify with propose
suppressed, which makes non-zero acceptance impossible while still paying warm (0.036 ms/epoch) and the
drafter's share of the pool. The next window should be §6's A/B, and the fix candidate to prepare from it is
the gate table entry for the 4-span slot (`control_state[1700][4]`) — i.e. whether a 4-row ×
`draft_depth 2` epoch *should* be gated at all, which is a program/deck question, not a kernel question.

## Friction

1. The "151-record `g_spec_accept`/`g_dsp_*` draft phase" phrasing in D1 is arithmetically 2 + 17 + 132 and
   95 % of it is target kernels; only 43 µs of it is drafter work. The number is right, the label sent the
   investigation to the wrong kernels. I only caught it by re-segmenting `dispatches.json` by hand.
2. `tools/c2/casper-profwin-20261214/evidence/` ships `analysis.json` but not the per-step record indices in
   a form you can diff; `analyze.py` recomputes them. I re-derived the step table from `dispatches.json`
   instead of trusting the summary — worth emitting `(first_record, n, span, busy)` per step in
   `analysis.json` so future lanes don't re-do it.
3. Two different hashes circulate for the drafter GGUF family (`da065f9d…` in one W10-A-era working note vs
   `2ec78510…` in the card and on disk); the card and disk agree, so nothing is broken, but a note in
   DRAFTING-RECORD saying which sha256 is authoritative per file would end the re-check every lane does.
4. The program's q8_0-vs-64/68 view convention is documented only inside `h2-ckpt-diff/gguf_head.py`'s
   docstring; it belongs in AGENTS.md §2's "already settled" table since every GGUF check has to rediscover it.
