# W5-B — O1 fusion design: mix/conv/commit 667 → 243 launches (verify band)

Lane: implement-qwen4 / W5-B. Date: 2026-12-15. No card, no service, no casper writes.
Work dir: `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w5b-o1-design/`.

Program under design: `tmp/from-tmp-20261210/feat/casper-deployed.loom` (5.85 MB, 83,582 lines;
`@llm_verify` = lines 66599–81623; the 667-launch block lives in `@llm_verify` plus the
`dflash_warm` command at 81739/81809/81880). Reference program: `tmp/ref-r9700/program/kernel/`.

Claim status of this document: **design only — nothing executed, nothing patched.** All launch
counts below are static-site counts from the IR (script-verified, §2); all resource numbers are
compile reports from this session (§6) or the W4-D reference reports (§6). Gain numbers are
inferences from the controller-verified W4-E inputs (`w4e-launchcount/REPORT.md`), not measurements.

---

## 1. What we were asked

Design the O1 fusion (mix/conv/commit 667 → ~196 launches, W4-E's ranked opportunity #1) with the
rigour of W4-B: concrete fused kernels (names, grids, ABIs, what each replaces), exact sites,
arity-parameterization proposal, equivalence argument (bit-identical vs tolerance), gain class,
risks, and the L1 gate shape that must pass before a card window.

## 2. Census — the 667 launches, mapped to sites (script-verified)

Artifacts in this dir: `band_walk.py` (brace-depth control-flow walker over the command program),
`site_census.py` (per-site extraction: line, kernel, grid, args, step), `census_out.txt` (782
lines: totals, per-step shapes, full 664-site list with step attribution), `build/*.report.json`
(compile receipts, §6).

Walker result for the `@llm_verify` t≤4 regime: **664 census launches + 3 `dflash_warm` stores
= 667**, matching the W4-E ledger exactly. Kernel totals from `census_out.txt`:

| kernel | n | role(s) |
|---|---:|---|
| g_ink_mix2 | 62 | aq×8, fq×6, loop_res×24, loop_kv×24 |
| g_ink_mix3 | 36 | aq×18, fq×18 |
| g_ink_mix4 | 34 | aq×16, fq×18 |
| g_ink_mix5 | 12 | aq×5, fq×6, out_rq×1 |
| g_ink_add | 88 | attn-post residual add ×40, ffn-post add ×48 |
| g_ink_sconv_stat_c2304 | 96 | attn-post conv ×48, ffn-post conv ×48 |
| g_ink_sconv_commit_cap_c2304 | 96 | attn-post commit ×48, ffn-post commit ×48 |
| g_ink_sconv_stat_c1024 | 80 | K/V conv, 40 SWA visits ×2 |
| g_ink_sconv_dyn_c1024 | 16 | K/V conv, 8 FULL visits ×2 |
| g_ink_sconv_commit_cap_c1024 | 96 | K/V commit, 48 visits ×2 |
| g_ink_kv_prep_store_swa_ring | 40 | SWA ring store (K-clip+V-norm+f16) |
| g_ink_kv_prep_store | 8 | FULL paged-pool store |
| g_dsp_kv_store_swa / _paged | 2+1 | dflash_warm drafter stores |
| **total** | **667** | |

Notes on the count:
- `g_ink_sconv_replay_all` (line 81613, `%replay` guard) is statically reachable but did **not**
  launch in the census capture (spec-replay-only path). Out of scope; untouched.
- The 8 visits with only one `g_ink_add` (steps 0, 6, 12, 18, 24, 30, 36, 42 — phys blk 0/6/12/
  18/…/42, every 6th block) write the attn-post conv output **directly to `ffn_inp`** (no
  residual add). Verified at e.g. 71658: `stat_c2304(..., %y, %apconv_18, %ffn_inp)`.
- `@llm_advance` (t=1 band, lines 50837–66598) launches a **different** kernel set for the same
  logical block (88× `g_ink_sconvt_stat_add_c2304_lv` + 88× `g_ink_sconv1_stat_add_c2304` fused
  stat+add, 96× plain `g_ink_sconv_commit_c2304`, no `commit_cap`, no spec capture). The W4-E
  667 ledger is the verify band only; **this design patches `@llm_verify` only.** The advance
  band already has partial fusion and is not an O1 target. (The mix kernels g_ink_mix2..5 are
  shared by both bands — any change to them must keep the advance launch sites valid.)

### 2.1 Mix site taxonomy (role × arity × q_cnt)

From `census_out.txt` site list (args parsed; all 144 accounted):

| role | sites | arity by physical blk | q_cnt | cur buffer | slot | query |
|---|---:|---|---|---|---|---|
| aq (attn-residual mix) | 47 (steps 1–47) | blk0–6→2, 7–12→3, 13–18→4, 19–23→5 | 1, except **3 on FULL visits** (aq_5,11,17,23,29,35,41,47 = q3) | `%x` | 0 | `blk.N.attn_res_query.weight` (per-site) |
| fq (post-attn mix) | 48 (steps 0–47) | same fn of blk, shifted: blk0–5→2, 6–11→3, 12–17→4, 18–23→5 | 1 always | `%ffn_inp` | 0 | `blk.N.*_query.weight` (per-site) |
| loop_res | 24 (pass 1/2 visits 18–41) | 2 always | 2 | `%bank_last` | 5 | `loop_res_q` (shared, 24 rows), `lro = 2p` |
| loop_kv | 24 | 2 always | 2 | `%bank_last` | 5 | `loop_kv_q`, `lro = 2p` |
| out_rq (head) | 1 (line 81560) | 5 | 1 | `%x` | 0 | `out_rq` |

Arity = number of block slots + 1 `cur` state; the site's arity is compile-time (four exported
kernels mix2..mix5). Pass-1/2 aq arity resets per pass (aq_18/aq_30 = mix2) because the pass-
boundary glue re-rolls the bank (verified at 71362–71364: `g_ink_slot_to_slot`, `g_ink_copy_buf`,
`g_ink_slot_to_buf` immediately before aq_18).

### 2.2 Per-visit launch sequence (verify band)

SWA visit (example: step 18, lines 71367–71722):

```
[aq mix]  (pass1/2 only: [loop_res mix] [loop_kv mix])
stat_c1024 K → commit_cap_c1024 K → stat_c1024 V → commit_cap_c1024 V → kv_prep_store_swa_ring
  ... attention core (not in this block) ...
stat_c2304 (y→y2 | ffn_inp on the 8 direct-write visits) → commit_cap_c2304 → [add x+y2→ffn_inp on 40 visits]
[fq mix]
  ... FFN: router/experts/combine (not in this block) ...
stat_c2304 (y→y2) → commit_cap_c2304 → add (ffn_inp+y2→x)
```

FULL visits (steps 5,11,17,23,29,35,41,47) replace `stat_c1024`×2 with `dyn_c1024`×2 and
`kv_prep_store_swa_ring` with `kv_prep_store` (paged pool). The `commit_cap_c1024` bodies are
identical for FULL/SWA (they read `%k_raw`/`%v_raw`, never the dyn buffer — verified at 73412:
`commit_cap_c1024(..., %k_raw, %sc_cap)` with no dyn arg).

### 2.3 Kernel semantics extracted (bodies read)

- **mix2** (18227): 2-state RMS-normalized gated mix. Per state: `sq = Σ a·a`, `dt = Σ a·q`
  (3 vec4 chunks, `vector.dotf<reassoc|contract>` chained chunk0→1→2, then
  `kernel.workgroup.reduce<addf>` over 256 threads). `ir = rsqrt(sq/2304 + eps)`,
  `sc = dt·ir/48`. Gate: `pa = logisticf<afn>(sc_a − sc_b)`, `pb = 1−pa`; weights
  `w = p·ir`; output `y = w_a·a + w_b·b` (mul + fma). **Not** the reference's plain softmax mix.
- **mix5** (18682): same per-state structure for 5 states, then full softmax: sequential
  `maxnumf` chain, `expf<afn>(sc−mx)`, sequential `addf` sum chain, `divf(1,·)`,
  `w_s = ex_s·inv_sm·ir_s`, output = sequential `fmaf` chain s0→s4. mix3/mix4 interpolate.
- **stat_c1024** (19498) / **dyn_c1024** (19880): 4-tap short conv over the GDN arena conv-state
  (3 history rows via `g_gdn_slots` reader + current rows), then **residual `x3 + acc`** and
  scale: stat uses 0.4472136 (=1/√5), dyn uses 0.3333333 and modifies weights `wt = w + dw`
  with `dw` from `dyn[token, head, 3..0]`. Both write `k_conv`/`v_conv`. dyn differs from stat
  **only** by the dw load and the scale constant.
- **commit_cap_c1024/c2304** (19748/20291): span-major. `is_spec` (metadata flag bit 2) →
  capture ≤8 raw rows to `sc_cap[16,8,48,6656]`; else write 3 new history rows to the arena
  **writer** slot. The reader/writer choice is computed per lookup by `g_gdn_slots` from
  `(start, fork)` in origins — **there is no in-kernel swap**; origins are rewritten by the
  runtime each step. Therefore a kernel that writes the writer slot and a kernel that reads the
  reader slot cannot race, even concurrently (§5.3).
- **kv_prep_store_swa_ring** (21144): per token, 256 threads = 8 subgroups × 32 lanes; K-clip
  `k·min(22.627/‖k‖, 1)` (subgroup reduce per head), V-RMSnorm `v·rsqrt(‖v‖²/128+eps)`, fptrunc
  f16, write ring planes (WIN=1040, 2048 B/pos). **kv_prep_store**: same activations to the
  paged pool (different ABI: `%blocks, %pool, %fslot`, no metadata/chan_off).
- **g_ink_add** (18194): elementwise `out = a + b`, grid (t, 3), vec4.
- **sconv1_stat_add_c2304** (20497, single band): the **existing fused template** — conv +
  residual + 0.4472 scale + `res_in` add + state commit in one launch, VGPR 16, occ 100% (§6).
  This proves the FK1 fusion shape compiles and runs in production code.

## 3. Reference mapping — what maps onto the three fused kernels, what does not

Reference kernels (`tmp/ref-r9700/program/kernel/`, launch configs read):

| ref kernel | grid | what it fuses |
|---|---|---|
| `inkling_conv_res` (conv_res.loom:152) | (cap, 9, 1) | post-attn short conv + residual add |
| `inkling_conv_res_combine` (:244) | (cap, 9, 1) | post-ffn conv + residual + 8-route expert combine |
| `inkling_conv_commit` (:226) | (span_cap, 9, 1) | standalone span-major conv commit |
| `inkling_mix_states` (mix_states.loom:117) | (`%grid = madd(ncommit, 9, cap)`, 1, 1), 288 thr | N-state mix (nb∈[0,8] param, nq∈[1,4] queries) **+ commit arm** (`commit_state`, `commit_a`, `commit_site` args) |
| `inkling_attn_post` (attn_kv_append.loom:113) | (total, 1, 1), 128 thr | decode merge (24/span) + KV append (1/token) + K/V conv commit (16/span) in one launch |
| `inkling_attn_kv_append` (:98) | (cap, 1, 1) | standalone append |

Mapping of our 667:

| our launches | n | reference counterpart | maps? |
|---|---:|---|---|
| stat_c2304 + g_ink_add (attn-post) | 48+40 | `conv_res` | **yes** — FK1 |
| stat_c2304 + g_ink_add (ffn-post) | 48+48 | `conv_res_combine` (minus the expert-combine fold, which we keep separate) | **yes** — FK1 |
| commit_cap_c2304 | 96 | `mix_states` commit arm / `conv_commit` | **yes** — folded into FK1 commit arm |
| aq/fq/out_rq mixes | 96 | `mix_states` (mix part) | **structure yes, algorithm no** — our gate math (RMS-norm + sigmoid/softmax mix) differs from the reference's; we cannot adopt ref code, only ref structure |
| loop_res/loop_kv mixes | 48 | none identifiable | **no** — no reference launch accounts for them within 196 (see §3.1) |
| stat_c1024 + dyn_c1024 | 96 | **none** — ref computes K/V conv inside `attn_tile` | **no** — our structure has no ref counterpart; FK3 absorbs them |
| commit_cap_c1024 | 96 | `attn_post` commit arm | **yes** — FK3 commit arm |
| kv stores (swa_ring + paged) | 48 | `attn_post` append arm | **yes** — FK3 store arm |
| dflash stores | 3 | none | **no** — separate command (`dflash_warm`), different buffers (`carry`, `view<128xf32>`); cross-command fusion impossible |

### 3.1 The reference's 196 is not fully decomposable from static structure

48 visits × 4 launches (mix_states + conv_res + conv_res_combine + attn_post) = 192, +4 unexplained
(standalone `attn_kv_append`? a head site?). **Inference, not measured** — we have no reference
per-step census. What is certain: the reference has **no separate K/V conv launches** (K/V conv
lives in `attn_tile`) and **no launch budget left for 48 loop mixes**, so either the reference's
`mix_states` nq planes absorb the loop mixes or the reference program's loop structure differs.
Either way: **parity with 196 requires moving K/V conv into the attention tile — an attention-core
change outside this block.** Our design lands at 243 (§5.4) and states the residual 47-launch
difference honestly.

## 4. What does NOT fuse (and why)

- **dflash_warm stores (3):** separate command program; `g_dsp_kv_store_swa` writes a `carry`
  buffer with `view<128xf32>` conv state — a different mechanism (drafter KV), no shared buffers
  with the verify band.
- **g_ink_sconv_replay_all (1):** spec-replay path, not launched in the census regime; folding it
  would change spec-recovery semantics for zero census gain.
- **MoE expert combine (48+48, gemm band):** the reference folds it into `conv_res_combine`; we
  leave it separate (it reads `ys_sorted/pos/wts` — a different data layout; folding is a
  gemm-band change, not O1).
- **fq mixes (48):** positionally un-fusable — `fq_i` must run after FK1-attn-post_i (its `cur`
  is `ffn_inp`, written by that launch's add arm) and before FFN_i. A same-launch arm would read
  `ffn_inp` before it is written (intra-launch race). Same argument excludes aq_i from riding any
  launch after it.
- **loop mixes (48) in phase 1:** fusable only into the aq launch (phase 2, §5.2) — they must run
  after the pass-boundary glue (verified: glue at 71362–71364 precedes aq_18) and before the loop
  block (`loop_attn_down/gain` weights load immediately after loop_kv at 71371+). FK3 runs later
  in the visit and cannot carry them.

## 5. The fusion design

Three new kernels, all additive exports; every replaced launch site is removed (W4-B's
`scf.if %w4sep` complement-wrapper pattern is **not** needed — the fused launches run in exactly
the same control context as the sites they replace, t≤4 verify band, all 48 visits).

### 5.0 Band context (where the replacements live)

`@llm_verify` serves three bands: `%single = (t == 1)`, the **2 ≤ t ≤ 4 band** (`¬single ∧ ¬gemm`,
the census regime), and `%gemm = (t >= 64)`. All 664 census sites are in the 2≤t≤4 band (walker
output matched the census exactly). Two consequences:

- The K/V block kernels are **also launched in the gemm band** (verified at 66961–66968: inside
  `scf.if %gemm`, `stat_c1024`/`commit_cap_c1024` feed `g_ink_kv_prep_store_swa_cur` → `swa_kv_cur`
  scratch + the flash2 template). FK1/FK3 patch **only the 2≤t≤4 sites**; the gemm band keeps its
  own launches untouched.
- Every replaced site already sits in `¬single ∧ ¬gemm` context, so an in-place fused launch
  inherits the identical guard — no W4-B-style complement wrapper (`scf.if %w4sep`) is needed, and
  t=1 / t≥64 transparency is structural (the fused exports are unreachable there).

### 5.1 FK1 — `g_ink_sconv_stat_add_commit_c2304_t4` (replaces 280 launches with 96)

Per visit, two launches (attn-post site, ffn-post site) replace
{stat_c2304, commit_cap_c2304, g_ink_add(×40)}: **96 launches replace 96 stat + 96 commit + 88
add = 280. Δ = −184.**

Grid (precedent: ref `mix_states` computes `%grid = index.madd %ncommit, %nine, %cap` in the def
before `kernel.launch.config`; our arithmetic is simpler):

```
kernel.def export("g_ink_sconv_stat_add_commit_c2304_t4") @...(%tokens: index, %spans: index) {
  %grid_x = index.add %tokens, %spans            // token arm + commit arm
  kernel.launch.config workgroups(%grid_x, %c9, %c1) workgroup_size(%c256, %c1, %c1)
}
launch(%tokens_arg, %spans_arg, %layer_arg, %chan_off_arg, %add_on_arg,
       %metadata, %info, %origins, %arena, %cur, %weight, %res_in, %out, %cap)
```

Arms (workgroup-uniform select, `scf.if` on `x < t`):

- **conv+add arm** (`x < t`, token = x, cblk = y): body = `stat_c2304` verbatim (4-tap conv over
  reader-slot history + current rows, residual `x3 + acc`, ×0.4472136), then if `add_on`:
  `out = res_in[ch] + conv` (one extra scalar load + addf); else `out = conv`. The 8 direct-write
  visits pass `add_on = 0` and `%out = %ffn_inp`; the 40 add visits pass `add_on = 1`,
  `%out` = the add's output buffer (`ffn_inp` attn-post / `x` ffn-post), `%res_in` = the add's
  first input. Replaces the separate `g_ink_add` load-store round-trip: today the conv result is
  stored to `y2` and re-loaded by the add; fused, the sum is computed in-register.
- **commit arm** (`x >= t`, span = x − t, cblk = y): body = `commit_cap_c2304` verbatim
  (is_spec → sc_cap capture; else 3 new history rows → writer slot). Reads `%cur` (= the same
  conv input `y` the conv arm reads) and the reader slot; writes the writer slot + sc_cap.

Race-freedom: conv arm writes `out` only; commit arm writes writer slot + sc_cap only; both read
`cur`/reader slot/metadata/origins (read-only). Disjoint write sets within the launch. (§5.3.)

Site substitution (exact, from `census_out.txt`): for each of the 48 visits, the triple
`stat_c2304(off_ap|off_fp) ; commit_cap_c2304(off_ap|off_fp) ; [g_ink_add]` → one FK1 launch with
that site's `%slot`, `%chan_off` (`off_ap`/`off_fp` constants), `%cur` (`%y`), weight view
(`apconv_N`/`fpconv_N`), `%cap` (`%sc_cap`). 96 sites → 96 launches.

### 5.2 Phase 2 — loop-mix fold (replaces 48 launches with 0) → 243 total

The 24 pass-1/2 visits each launch loop_res + loop_kv mixes (2 launches) right after their aq
mix. Fold them into the aq launch as extra workgroup arms:

```
kernel.def export("g_ink_aq_loop_mix_t4") @...(%tokens: index) {
  %grid_x = index.madd %tokens, %c3, ... // or (t + 2t) flat: store arm... see below
  kernel.launch.config workgroups(%grid_x, %c1, %c1) workgroup_size(%c256, %c1, %c1)
}
```

- grid: flat `x ∈ [0, 3t)`: `x < t` → aq arm (token x, mix body of the site's arity);
  `t ≤ x < 2t` → loop_res arm (token x−t, slot 5, `lro`, q row 0); `2t ≤ x < 3t` → loop_kv arm
  (token x−2t, q row 1). All three arms are the **same mix2 body** for the pass-1/2 visits whose
  aq is mix2 (aq_18, aq_30) — but aq arity is 3 (aq_19–24/31–36) and 4 (aq_25–29/37–41) on the
  other 22 visits, so the aq arm must be arity-parameterized (§5.5) or triplicated.
- Arms are data-independent (verified §2.1: aq reads slots 0..arity−2 + `%x`; loop arms read slot
  5 + `%bank_last` + shared loop query weights; outputs `mix_out`/`msg_attn`/`msg_kv` disjoint;
  all inputs written before the aq launch — glue precedes it). Concurrent arms safe.
- Result: 24 launches replace 24 aq + 48 loop = 72. **Δ = −48.** Total: 667 − 184 − 192 − 48 =
  **243**.

Phase 2 is optional: phase 1 alone lands at 291 (above the 196–250 band); phase 2 is required to
reach the band. If the L1 gate shows any drift in the folded kernel, ship phase 1 (291) and keep
the 48 loop launches — the design does not depend on phase 2 for correctness.

### 5.3 FK3 — `g_ink_kv_conv_commit_store_t4` (replaces 240 launches with 48)

Per visit, one launch replaces {stat_c1024×2 (or dyn×2), commit_cap_c1024×2, kv store}:
**48 launches replace 240. Δ = −192.**

```
kernel.def export("g_ink_kv_conv_commit_store_t4") @...(%tokens: index, %spans: index) {
  %grid_x = index.add %tokens, %spans
  kernel.launch.config workgroups(%grid_x, %c4, %c1) workgroup_size(%c256, %c1, %c1)
}
launch(%tokens_arg, %spans_arg, %layer_arg, %chan_off_k_arg, %chan_off_v_arg,
       %conv_src_arg, %store_src_arg,
       %metadata, %info, %origins, %arena, %k_raw, %v_raw,
       %conv_w_k, %conv_w_v, %dyn_k, %dyn_v,
       %swa_off, %blocks, %pool, %fslot, %sc_cap)
```

Arms:

- **store arm** (`x < t`, token = x; runs at y = 0, y>0 returns): body = the inline-conv version
  of `kv_prep_store_swa_ring` / `kv_prep_store` (selected by `store_src`, W4-B selector pattern —
  both buffer sets bound, `scf.select` per workgroup):
  1. compute `k_conv[ch]` and `v_conv[ch]` inline: 4-tap conv with tap selection verbatim from
     `stat_c1024` (rel/token ≥ back_i → current row; else history row or zero when `fresh`);
     weight modify `wt = w + dw` and scale per `conv_src` (0: stat, 0.4472136; 1: dyn, 0.3333333,
     dw from `dyn[token, head, 3..0]`); residual `x3 + acc`;
  2. K-clip / V-RMSnorm / f16 / ring-or-pool store verbatim from the store kernel.
  This removes the `k_conv`/`v_conv` intermediate buffers from the visit entirely — nothing else
  reads them (verified: only the store launches consume them; commits read `k_raw`/`v_raw`).
- **commit arm** (`x >= t`, span = x − t, cblk = y ∈ 0..3): each workgroup commits K channel
  `[y·256, y·256+256)` **and** V channel `[y·256, y·256+256)` — every thread runs the
  `commit_cap_c1024` body twice, once per buffer set (same `ch`, different `chan_off` → different
  writer offset and sc_cap `ch_abs`; no cross-thread selector needed): is_spec → sc_cap capture;
  else 3 new history rows → writer slot.

Race-freedom: store arm reads `k_raw`/`v_raw` + reader slot (via `g_gdn_slots`) and writes ring/
pool; commit arm reads `k_raw`/`v_raw` + reader slot and writes writer slot + sc_cap. The
reader/writer split is structural (`g_gdn_slots`, 18016: reader/writer chosen from origins, no
in-kernel swap), so concurrent arms cannot collide. The store arm's conv reads the **reader** slot
history; the commit arm writes the **writer** slot. Disjoint.

Grid arithmetic: `t=4, spans=1` → grid (5, 4) = 20 workgroups: 4 active store (x<4, y=0) + 4
active commit (x=4, y=0..3) + 12 idle (x<4, y>0, return on first instruction). Current block: 5
launches / 44 workgroups (stat 16+16, commit 4+4, store 4) → 1 launch / 20 workgroups. Idle cost
≪ the 4 removed launches × 691 ns (to be confirmed in the window — §7).

Site substitution: 48 visits × {stat/dyn K, commit K, stat/dyn V, commit V, store} → 1 FK3 launch
each, with the site's `%slot`, `%off_k`/`%off_v`, weight views (`kconv_N`/`vconv_N` or dyn
buffers), store args (`swa_off_N` or `blocks/pool/fslot_N`). `conv_src` = 1 exactly on the 8 FULL
visits; `store_src` = paged exactly there too.

### 5.4 Launch arithmetic

| phase | removes | adds | net | block total | gap recovery @691 ns |
|---|---:|---:|---:|---:|---:|
| current | — | — | — | 667 | — |
| FK1 (5.1) | 280 (96 stat + 96 commit + 88 add) | 96 | −184 | 483 | −0.127 ms |
| FK3 (5.3) | 240 (96 stat/dyn + 96 commit + 48 store) | 48 | −192 | 291 | −0.133 ms (cum −0.260) |
| loop fold (5.2, optional) | 48 loop | 0 | −48 | **243** | −0.033 (cum **−0.293 ms**) |

Reference parity would be −471 (→196, −0.325 ms); the remaining 47 launches vs the reference's
196 are the K/V conv that the reference hides inside `attn_tile` (48) minus structural differences
— **not reachable by this block's fusion** (§3.1).

### 5.5 The arity-parameterized mix kernel (task item 3)

Phase 2 needs one kernel whose state count is a runtime parameter (the reference's `mix_states`
takes `%nb_in [0,8]`; states = nb+1). Our arity-specialized mix2..mix5 exist because each thread
holds **all** states in registers simultaneously (mix5: 5 states × 3 vec4 = 60 VGPR of state
data; measured total 86 VGPR, §6). A naive runtime-arity kernel inherits that structure and
blows up: nb=8 would need 9×3 = 108 VGPR of states alone.

**Design: two-pass streaming, order-preserving.**

- Pass 1 (scores): loop `s ∈ [0, nb]`: load state s (3 vec4 chunks), compute per-thread partial
  `sq_s`, `dt_s` with the **same** dotf chain (chunk0→chunk1→chunk2, same `reassoc|contract`
  flags), `kernel.workgroup.reduce<addf>`, then `ir_s = rsqrtf(sq_s·inv_H + eps)`,
  `sc_s = (dt_s·ir_s)·inv_sqrt_H`. Keep only `sc_s`, `ir_s` (nb+1 ≤ 5 scalars each).
- Gate: nb = 1 → the mix2 **sigmoid** path verbatim (`logisticf<afn>(sc_0 − sc_1)`) — the
  softmax path is *not* bit-identical to `logisticf` (different instruction sequence), so nb=1
  must branch to the sigmoid body; nb ≥ 2 → the mix5 softmax path verbatim (sequential maxnumf
  chain, expf, sequential addf sum, divf, `w_s = (ex_s·inv_sm)·ir_s`).
- Pass 2 (combine): loop `s ∈ [0, nb]`: reload state s (L1/L2-hot, same addresses), accumulate
  `y = fmaf(w_s, state_s, y)` in ascending s — the same fmaf chain order as mix5's
  `y0_0..y0_4`.
- Registers: live set = q (3 vec4) + current chunk (3 vec4) + y-acc (3 vec4) + ≤10 scalars +
  addressing ≈ **60–70 VGPR**, constant in nb — *below* mix5's measured 86. Expect occ 100%
  (max_waves-bound today; the rounded-VGPR tier only falls). Comparable-kernel evidence: mix5 =
  86 VGPR/100%, ref `mix_states` = 124 VGPR/62% (it streams with 288 threads = 9 waves); the
  streaming design here is strictly lighter than both.
- Cost: states loaded twice. Per (token, query) workgroup: (nb+1)×9216 B extra; worst launch
  (nb=4, t=4, q1) ≈ 184 KB from L2 (the 8-slot bank for t=4 is 288 KB — L2-resident). Across 96
  folded launches ≈ 17 MB/step ≈ ~6 µs at multi-TB/s L2 — vs 260–293 µs gap recovery. Negligible,
  but it is a real busy-side add; the window must confirm it does not eat the busy delta.
- Bit-identity: per-state arithmetic, reduction tree, gate order, and fmaf chain order are all
  preserved by construction; the only changes are load scheduling (two passes) and the runtime
  loop bound. **Expectation: bit-identical; unproven until ISA-diff + L1 (§7).**
- Fallback: if the nb-loop compiles worse than expected (spills, or the compiler re-associates
  the dotf chain across loop iterations), keep mix2..mix5 untouched and triplicate the phase-2
  fold as mix2+loop / mix3+loop / mix4+loop (three exports, same launch counts). The fold's value
  is launch count, not the parameterization per se.

## 6. Measured inputs (this session + cited)

Compile receipts from this session — `build/*.report.json` in this dir, loom-compile 0.3.0,
`--target=amdgpu:gfx1201`, root-scoped on the pristine monolith
(`/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`):

| kernel | occ % | limiting | VGPR | SGPR | LDS | note |
|---|---:|---|---:|---:|---:|---|
| g_ink_mix2 | 100 | max_waves | 42 | 22 | 128 | |
| g_ink_mix5 | 100 | max_waves | 86 | 18 | 320 | worst-case arity |
| g_ink_add | 100 | max_waves | 12 | 9 | 0 | |
| g_ink_kv_prep_store_swa_ring | 100 | max_waves | 16 | 17 | 0 | |
| g_ink_sconvt_stat_add_c2304 | 100 | max_waves | 16 | 24 | 0 | **existing fused stat+add** (advance band) |
| g_ink_sconv1_swa_kv_prep_store | 100 | max_waves | 42 | 32 | 0 | single-band store |

Reference fused kernels (W4-D reports, `w4d-apu-census/reports/*.gfx1201.report.json`, read this
session):

| kernel | occ % | VGPR (limiting) | SGPR | LDS |
|---|---:|---:|---:|---:|
| inkling_mix_states | 62 | 124* | 56 | 512 |
| inkling_conv_res | 100 | 36 | 30 | 0 |
| inkling_conv_res_combine | 100 | 30 | 34 | 0 |
| inkling_conv_commit | 100 | 17 | 20 | 0 |
| inkling_attn_post | 100 | 12 | 40 | 0 |
| inkling_attn_kv_append | 100 | 12 | 36 | 0 |

(`*` = limiting resource; VGPR pool 1536/SIMD, granularity 24.)

Predicted fused-kernel resources (to be confirmed by compile before any window): FK1 ≈ stat
(16-class, from sconvt_stat_add) + commit-arm branch ≈ 30–40 VGPR; FK3 ≈ store (16) + inline conv
(+~20) + commit arms ≈ 40–50 VGPR; all at 100% occ (max_waves-bound, far from the VGPR tier).

**Compile gotcha found this session:** root-scoped compiles of `g_ink_sconv_stat_c2304`,
`commit_cap_c2304/c1024`, `stat_c1024`, `dyn_c1024` **fail** with
`error [TARGET/005]: ... 'index.cast' operand 'input' ... constraint
'index_cast.offset_non_negative' requires range [0, 9223372036854775807]` (e.g. stat_c2304 at
:20050 `%chan_off = index.cast %chan_off_arg : index to offset`). The full-module compile infers
the range from call-site constants; root scope does not. The new FK1/FK3 kernels take the same
`%chan_off_arg` pattern and will hit this. Fix: prefix the cast with
`index.assume %chan_off_arg [range(%chan_off_arg, 0, 9223372036854775807)]` (semantics-preserving
assertion; the kernels already `index.assume` their other args). Without it the implement lane
cannot produce per-kernel compile reports for the fused kernels.

W4-E inputs (cited, `w4e-launchcount/REPORT.md`): decode step 1,982 launches; block 667 vs 196;
block busy 1.3282 ms vs 0.9495 ms; marginal launch cost 691 ns (sub-µs gap mean); O1 gap ~0.325
ms + up to 0.379 ms busy difference; 955 launches <3 µs = 1.887 ms (8.8%); g_ink_add duration
floor 0.882 µs. W2-F precedent (cited in W4-E): gemv-group fusion changed busy **not at all**
(44.71 µs/visit before and after) — but those are large launches; O1's are tiny.

## 7. Equivalence argument and the gate that must pass

Framework: W4-B `EQUIV.md` (read in full; followed here).

**Claim: bit-identical outputs, tolerance 0, for t ∈ {1..4} verify-band steps**, on every buffer
the 667 block writes: `mix_out` (all q planes), `msg_attn`, `msg_kv`, `y2`, `ffn_inp`, `x`,
`k_conv`/`v_conv` (eliminated — replaced by ring/pool contents), SWA ring planes, paged pool
rows, arena writer slots (all 4 planes × 48 layers), `sc_cap` captures.

Why bit-identity is expected (per kernel):

- **FK1**: conv arm = stat_c2304's instruction sequence (same taps, same fma chain, same scale)
  + one scalar addf in the same order the separate add performed (`res_in + conv`); commit arm =
  commit_cap_c2304 verbatim (pure loads/stores/index math, no arithmetic). The removed
  `y2` store+load round-trip is value-preserving (same f32 bits stored and re-loaded).
- **FK3**: store arm tap logic verbatim from stat/dyn_c1024 (the two kernels differ only by the
  dw add and the scale constant — both preserved under `conv_src`); K-clip/V-norm/f16/store
  verbatim from the store kernels. Commit arm verbatim. The `k_conv` intermediate is eliminated,
  but the store arm computes the identical f32 value it would have loaded (same instruction
  sequence on the same inputs).
- **Phase-2 fold**: per §5.5 — order-preserving by construction.

What is **not** proved (no execution in this lane): arm-selection correctness under all
`(t, spans, is_spec, store_src)` combinations; that the compiler keeps the dotf/fmaf sequences
unchanged in the nb-loop (reassociation flags make this a real risk — ISA-diff required); the
idle-workgroup cost; any busy-side effect.

**L1 gate (required before a card window), W4-B shape:**
1. Capture: run `@llm_verify` t=4 on the pristine monolith with fixed weights/inputs; hash
   (sha256) every buffer the block writes, per visit.
2. Run: same on the patched monolith; compare. PASS iff all hashes match. Any mismatch = wiring
   (arm select / chan_off / lro / slot), localize by bisecting visits — each visit is independent.
3. Transparency: t=1 and t=8 on both (fused kernels do not run there; the advance band and the
   t≥64 band must be byte-identical — they keep their own launches).
4. Spec scenarios: is_spec flag both states on c1024/c2304 commit arms (sc_cap capture vs writer
   slot), and a spec-replay step (replay_all path) to prove sc_cap compatibility.
5. Pre-window compile checks: root-scoped compile of all new kernels (with the `index.assume`
   fix), occupancy/spill report, and ISA-diff of the nb-loop mix against mix2/mix5 instruction
   sequences (dotf count, fma chain order).

L2 (content-level) is the wrong instrument — same reasoning as W4-B EQUIV.md §4: content-only at
depth, reasoning text not reproducible at ≥8k on the service; a compile-time wiring change is
gated by exact buffer equality at L1, full stop.

## 8. Gain class, risk, and what needs a window

**Gain class (inference from W4-E measured inputs, not measured here):**
- Gap: phase 1 −376 launches × 691 ns = **−0.260 ms**; with phase 2 −424 × 691 ns = **−0.293 ms**
  (vs O1's full −0.325 ms at reference parity). Step span 23.220 ms → ~22.93–22.96 ms
  (−1.1 to −1.3%) **if** the gap fully converts — W4-E's ceiling arithmetic says gap removal does
  not automatically become span reduction; treat as upper bound.
- Busy: upper bound 0.379 ms (block busy delta). Fusion removes 376–424 of 667 launches, most
  <3 µs; part of their busy is per-launch dispatch overhead that fusion removes — but W2-F showed
  fusion alone need not move busy at all. **Unknown until measured; do not book it.**
- No end-to-end claim.

**Risks, ranked:**
1. nb-loop re-association (phase 2): `dotf<reassoc|contract>` lets the compiler re-associate; a
   runtime loop bound may change the emitted sequence vs the arity-specialized kernels. Mitigation:
   ISA-diff gate; triplicated fallback (§5.5).
2. Arm-select wiring: 96 FK1 + 48 FK3 sites, each with chan_off/add_on/conv_src/store_src/lro/
   slot constants — a single wrong constant is a silent wrong-value bug. Mitigation: generator
   script extracts each site's args from the pristine file (W4-B `mkw4b.py` pattern — never
   hand-retype), L1 hash gate.
3. FK3 inline conv duplicates the tap logic in a second kernel (store arm): future drift risk
   between stat_c1024 and the FK3 copy. Mitigation: generator emits both from one template; the
   standalone stat/dyn kernels stay until the L1 gate passes, then are removed in the same patch.
4. Idle-workgroup dispatch (FK3 y>0 store slots, 12/launch): estimated negligible, unmeasured.
5. sc_cap/spec-path interaction: commit arms keep the is_spec branch verbatim, but replay_all
   consumes sc_cap after the fact — the L1 gate's replay scenario must pass.

**Needs an L1/emulator run before a window:** everything in §7 (no substitute). Needs a card
window: busy-side recovery (the only way to measure it), idle-workgroup cost, end-to-end span
effect. Nothing in this design may be booked as a gain before the L1 gate passes.

## 9. What I could not determine

- The reference's exact 196-launch decomposition (§3.1 — inference only; no reference per-step
  census exists in this tree).
- Root-scope occupancy of the current `stat_c1024`/`commit_cap_*`/`stat_c2304` kernels (TARGET/005
  compile failure, §6) — worked around via the sconvt_stat_add receipt + structural argument; the
  fused kernels' own compile reports will settle it in the implement lane.
- The busy-side fraction of fusion recovery (no card).

(Resolved during writing: step-30 glue verified identical to step-18's — `slot_to_slot bs_30→c5`,
`copy_buf x→bank_last`, `slot_to_buf c4→x` at 75713–75715; FULL visits confirmed as steps
5, 11, 17, 23, 29, 35, 41, 47; `kv_prep_store_swa_cur` ×40 is the gemm-band store, not a census
member.)
- Whether `@llm_advance` (t=1 band) should get the same treatment: it already fuses stat+add
  (sconvt_stat_add/sconv1_stat_add) but keeps 96 plain commits separate; folding those into its
  conv launches would mirror FK1 there — out of scope for the O1 ledger (verify band), noted for
  the implement lane.

## Friction

- **Unclear directions:** none — the task, facts, and deliverables were explicit.
- **Surprising defaults:** (1) root-scoped `loom-compile` rejects the existing sconv kernels with
  TARGET/005 (range inference on `index.cast` to offset), so per-kernel occupancy reports for the
  very kernels being fused are not obtainable without an `index.assume` patch — the fix belongs
  in the new kernels, but it is a trap for the implement lane. (2) The verify band and the advance
  band share mix kernels but use entirely different conv/commit kernel sets (fused vs unfused,
  spec-cap vs plain) — easy to patch the wrong band; the census made this explicit only after
  walking both ranges.
- **Missing tooling:** no reference per-step launch census exists in the tree (the reference's 196
  cannot be decomposed without one); no ISA dump of the verify-band kernels (only the reference
  and single-band evidence were available).