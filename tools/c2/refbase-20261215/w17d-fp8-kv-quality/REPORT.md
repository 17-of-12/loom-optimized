# W17-D (implement-halogen) — fp8 KV quality: what the Port A device result means for our production monolith's fp8 KV reader

Date 2026-12-16. No card, no service, no deployment (pure re-analysis + document work).
Repo: `/home/user/projects/loom-optimized`.

**Records (everything in this report is produced by them; no number is typed by hand):**

| file | what |
|---|---|
| `tools/c2/refbase-20261215/w17d-fp8-kv-quality/records/w17d_rows_analysis.py` | the single analysis script (checks C1–C6) |
| `tools/c2/refbase-20261215/w17d-fp8-kv-quality/records/w17d-analysis.json` | every number printed below, keyed by check |
| `tools/c2/refbase-20261215/w17d-fp8-kv-quality/records/monolith-kv-addresser-census.txt` | fp8/f16 KV addresser census of the deployed program (25 `@g_kv_offset8` call sites enumerated, launch counts) |

**Inputs read:** `tools/c2/refbase-20261215/w16a-porta-reader-window/{REPORT.md,records/w16a-analysis.json,records/w16a-record.json,rows-fp8/,rows-f16/,rows-99/,analyze_row.py}`,
`tools/c2/refbase-20261215/w2d-porta-impl/{CHANGES.md,tmp_ref/program/storage.loom,tmp_ref_ref/program/storage.loom,tmp_ref/program/kernel/attn/attn_tile.loom}`,
`tools/c2/refbase-20261215/w15c-porta-fixed/{tree,unpatched_tree}/program/storage.loom`,
`tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom` (sha `534f6e7353c0544f…`, the program in `lean-kernel:docs/34` row 20),
`lean-kernel:docs/23-EQUIVALENCE-METRICS.md`, `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`, `lean-kernel:AGENTS.md` §4/trap 41/trap 42,
`loom-optimized:docs/FP8-RESULTS.md`, `tools/c2/kl-c1-20261211/`, `tools/c2/kl-control-20261129/`.

---

## 1. Reader comparison — Port A (reference modular r9700 tree) vs the deployed monolith 534f6e73

| aspect | Port A / reference (r9700 modular) | deployed monolith `534f6e73…` (W8-A build) | evidence |
|---|---|---|---|
| KV bytes per position, f16 | 32,768 B = **8 planes × 4,096 B**, 64-token blocks, 262,144 B page | 2 planes × 2,048 B per layer visit (f16 ring) | `w2d-porta-impl/tmp_ref_ref/program/storage.loom:31,33,34` (`%kv_token_bytes 32768`, `%planes 8`, `%plane_token_bytes 4096`); `w8a-combined/build/casper-deployed.w8a-combined.loom:14` (`@g_kv_offset %position_bytes = 2048`) |
| KV bytes per position, fp8 e4m3 | **16,384 B = 8 planes × 2,048 B** (every constant exactly halved, plane count unchanged) | 1,024 B per plane (`@g_kv_offset8 %position_bytes = 1024`), 16-token pages | `w2d-porta-impl/tmp_ref/program/storage.loom:31-34` + `CHANGES.md` storage hunk table (`:31 32768→16384`, `:32 262144→131072`, `:34 4096→2048`, `:37 171606016→87719936`); `w8a…loom:41,49,56-60`; `lean-kernel:AGENTS.md` §4 |
| **answer to the task's guess ("Port A 8 planes × 4096 B? ours 16 × 1024?")** | 4,096 B/plane is the **f16 reference** figure. Port A's fp8 figure is **8 planes × 2,048 B**. Port A changed element width, **not** plane count — the patched and unpatched `storage.loom` agree on every geometry constant. | "16 planes × 1,024 B = 16,384 B/position" is the same *byte total* the reference states as 8 × 2,048; the deployed addresser actually counts 2 planes of 1,024 B per global visit (K half `[0,pool)`, V half `[pool,2*pool)`) | `w15c-porta-fixed/tree/program/storage.loom` vs `…/unpatched_tree/program/storage.loom` (identical at :31/:33/:34/:49/:123); `lean-kernel:AGENTS.md` §4 "byte offset = `(plane * pool + slot) * 1024` … K half = slots `[0, pool)`, V half = `[pool, 2*pool)`" and trap 42 |
| page size | 131,072 B (64 tokens × 2,048 B) | 16-token pages (`slot = physical_page*16 + position%16`, i32 page table at origins record field 4, record stride 40) | `…/tmp_ref/program/storage.loom:32,28`; `w8a…loom:39-58`; `AGENTS.md` §4 (+ the `pool`-smaller-than-slot NaN trap documented there) |
| encode | `vector.extf f16→f32` then `vector.fptrunc → vector<8xf8E4M3>`, **no scale factor** (`attn_kv_append.loom:90`, `CHANGES.md` hunk) | `vector.fptrunc` (121 sites in the program — the low end of `AGENTS.md:314`'s "121-186 sites"); K is L2-clipped at **22.627416610717773** (=√512) and V is RMS-normalised (eps `9.999999974752427e-07`) before the trunc | `CHANGES.md:68`; `w8a…loom` (`QK_THR`, `INV_D`, `EPS`, softmax scale `0.08838834764831843` at `@g_ink_attn_split_span_l1`) |
| read path | `attn_tile.loom:72,:89`: `%c8 = vector.load %cache_view[%at] : view<8xf8E4M3> → vector<8xf8E4M3>` then `%c = vector.extf → vector<8xf16>`; cache view 8,192 × f8E4M3 (was 8,192 × f16) | 4 global reader kernels, all through `@g_kv_offset8`: `@g_ink_attn_split` (:24141), `@g_ink_attn_split_span` (:24750), `@g_ink_attn_split_span_l1` (:25148), `@g16_ink_attn_split_listed` (:32278), plus the prefill `flash2` twins (6 more definitions, 16 more sites); 16 step-function launches each. The 40 SWA visits and the drafter use `@g_kv_offset` (f16). | `CHANGES.md:70-80`; `w17d…/records/monolith-kv-addresser-census.txt` (25 `@g_kv_offset8` sites enumerated — the same count `AGENTS.md` §4 records for `113c95b7…`) |
| attention math | 8-wide vector arithmetic, `vector.exp` ×2, **0 × `vector.dot`**, 0 × WMMA/MFMA | `vector.dot` ×2570, `vector.fma` ×94, `scalar.exp` ×119, **0 × WMMA/MFMA in the whole program** | op census run over `attn_tile.loom` and over the full `w8a…loom` (recorded in `w17d-analysis.json`) |
| which visits are fp8 | **all of them** — `CHANGES.md` U3: "The plan's reading (fp8 everywhere, ring halved to 83886080 B) was applied", explicitly flagged against the model card's "global visits only, the 40 SWA visits use an f16 ring" | **8 global visits only**; the 40 SWA visits run f16 | `CHANGES.md:146`; `loom-optimized:docs/MODEL-CARD-INKLING2-20261206.md:37`; `AGENTS.md` §4 |

**Is the quantisation error comparable in magnitude?** Yes, and the extras the task suspected are mostly inert:

* Both use plain e4m3 **RNE** via `vector.fptrunc`, no block scale, no per-row scale. Recomputing e4m3 on the exact
  bytes the fp8 cache holds (C3): relative error **max 0.0588 = 1/17 exactly** (the value the task quotes), median
  0.021–0.023, mean 0.023–0.029 per 1,024-element K/V plane; `rel_l2(k_act)` 0.0258–0.0274, `rel_l2(v_act)`
  0.0215–0.0272. A few elements hit rel-err 1.0 — small values that round to zero (e4m3 flush), present in every
  captured row.
* **K L2 clip does not fire at the captured positions**: all 8 K head norms are 8.95–18.06, below the 22.627416610717773
  clip, so the clip factor is exactly 1.0 and `rel_l2_clip_only = 0.0` at positions 9–12 (C3). It is a real error
  source only on rows whose K norm exceeds √512. The published r9700 study already showed scaling itself buys nothing
  (`docs/FP8-RESULTS.md:282-295`: flat e4m3 rel L2 3.825e-2 vs per-row-normalised 3.828e-2 vs per-channel static scale
  3.823e-2 — "e4m3 is floating point, so its relative precision is scale-invariant").
* The one non-shared difference is the **attention accumulation** (`vector.dot` vs 8-wide vector adds). That does not
  affect an fp8-vs-f16 comparison *inside* either program (the twins differ only in cache element type), but it means
  the reference numbers are not bit-transferable to the monolith.

---

## 2. Divergence analysis — expected vs observed on the W16-A rows

**C1 — re-derivation of the published table from the raw row dumps.** `rows-fp8/` + `rows-f16/` hold 44 paired rows
(800,256 B = 200,064 f32 each): A 1, B 6, BTOK 8, CCHUNK 4, CTOK 19, D 6. Re-derived fields (`argmax`, `margin`,
`top5_overlap`, `max_abs_dlogit`, full-vocab f64 `KL(fp8‖f16)`) agree with `records/w16a-analysis.json` on **all 44
pairs, 0 field-level mismatches**.

| battery | rows on disk | flips (recomputed / published) | max KL (recomputed / published) | max \|Δlogit\| (recomputed / published) |
|---|---:|---:|---:|---:|
| A (anchor, pos 0) | 1 | 0 / 0 | 0.000000 / 0.000000 | 0.0000 / 0.0000 |
| B | 6 | 0 / 0 | 0.017515 / 0.017515 | 1.6080 / 1.6080 |
| BTOK | 8 | 0 / 0 | 0.001372 / 0.001372 | 0.8175 / 0.8175 |
| CCHUNK | 4 | 0 / 0 | 0.008202 / 0.008202 | 1.5255 / 1.5255 |
| CTOK | 19 of 256 | 11 / 11 | **0.051319 / 0.217996** | 8.3494 / 8.3494 |
| D | 6 | 0 / 0 | 0.017515 / 0.017515 | 1.6080 / 1.6080 |

The CTOK column exposes a documentation defect (see Pre-existing findings): W16-A keeps 19 of the 256 CTOK rows on
disk. The max-\|Δlogit\| row (pos 209) **is** on disk; the max-KL row (pos 16, KL 0.217996, top-1 agrees, f16 margin
1.7035 → fp8 margin 1.1962, max \|Δlogit\| 4.977) **is not**, so the headline 0.2180 exists only in the json.

**C2 — where the divergence starts and how it grows** (`rows-99/`, the visit-0 tensor captures, 19 mapped columns):

| pos | tensors bit-identical | `ab_post_attn` \|Δ\| (recomputed / published) | `ab_post_attn` rel L2 | `ob_post_out_proj` \|Δ\| | `cur_post_ffn` \|Δ\| |
|---:|---|---:|---:|---:|---:|
| 9 | all upstream of `ab` (`q/k/v/r_post_proj`, `q_post_attn_prep`, `k_act_f16`, `v_act_f16`, `xn_post_attn_norm`, `gate_post_proj`, `small_head_projections`) | 0.026164 / 0.026 | 0.02306 | 0.006107 | 0.042339 |
| 10 | same | 0.047624 / 0.048 | 0.02471 | 0.010830 | **0.619865** |
| 11 | same | 0.070997 / 0.071 | 0.02587 | 0.022432 | 0.251174 |
| 12 | same | 0.029967 / 0.030 | 0.02381 | 0.008229 | 0.087796 |

Reproduces the published `ab` numbers to the third decimal, and adds two numbers W16-A did not print: the attention
**output projection contracts** the error (`ob` max \|Δ\| 0.006–0.022 ≪ `ab` 0.026–0.071), and the pos-10 amplification
to 0.620 that the report attributes to "residual + experts" is measurable at `cur_post_ffn` exactly (0.619865). The
`ab` relative L2 (0.0231–0.0259) is *the same size* as the pure e4m3 error of the cached K/V (0.0215–0.0274, C3) and
the predicted attention-output error (0.0273, C4) — i.e. **the observed `ab` divergence is exactly the KV quantisation
and nothing else.**

**C4 — expected divergence for a 1024-token window (the production global window), computed from measured vectors.**
Keys/values drawn from the four measured (k_act, v_act) planes; queries are measured `q_post_proj` rows, 3 query heads
per KV head (the real grouping):

| window | rel L2 (both K+V quantised) | p95 | K only | V only | \|attn out\| |
|---:|---:|---:|---:|---:|---:|
| 4 keys | 0.02735 | 0.03459 | 0.00766 | 0.02526 | 14.14 |
| 64 keys | 0.02730 | 0.03495 | 0.00932 | 0.02481 | 13.37 |
| 256 keys | 0.02734 | 0.03499 | 0.00941 | 0.02479 | 13.38 |
| **1024 keys** | **0.02732** | 0.03497 | 0.00944 | 0.02478 | 13.38 |

Three usable conclusions: (a) the relative error is **window-size independent** — 4 keys and 1024 keys give the same
0.027 — which is the mechanism `docs/FP8-RESULTS.md:278` states qualitatively ("KL *falls* with depth … attention
averages over more keys as context grows, so depth does not compound the error"); (b) the error is **V-dominated**
(0.0248 from V vs 0.0094 from K — quantising K only perturbs the scores, and the softmax absorbs most of it);
(c) it agrees with the published r9700 figure for the identical geometry (8 heads × 128 dims, 1024 keys, 30 trials,
**3.825e-2**, `docs/FP8-RESULTS.md:291`) in class and order, the gap being the key population used (their synthetic
preconditioned distributions vs the four measured rows here; a wider K dynamic range sharpens the softmax and raises
the error, which is the direction of the difference).

**C5 — is the published KL "just" the published logit shift?** Yes. For close softmaxes,
`KL(p‖q) = ½·Var_p(log p − log q) + O(d³)`; computing both sides per row gives
`√(2·KL)/sd(Δlogit)` = 0.057 … 1.231 (median 0.496 over the 39 rows with KL > 0). The median < 1 is expected and is
the reason `max|Δlogit|` is a bad headline: the unweighted vocabulary variance is dominated by tail tokens. The
record's own worst case is instructive — at **CTOK pos 209** the 8.349 logit shift sits on token 93306, whose
probability is **2.8e-13** under f16 (4.8e-17 under fp8), while the top-1 token carries p = 0.9936 and its own margin
7.0438; that row's KL is only **0.003159** (recomputed, matches the json to 3e-16). Flips: 11 of 44 rows; exactly 1
unflipped row had a shift on the f16 top-1 token larger than its own margin.

---

## 3. Monolith evidence gap — explicit verdict

* **The current production program `534f6e73…` has no L2 record, and the ledger says so in the row that deployed it**
  (`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 20, 2026-12-15 20:47, casper R9700 GPU 1):
  > "**NOT run: the formal docs/23 L1/L2 ladder; the L2 KL capture was NOT run for this candidate** — equivalence
  > rests on the service-level content gates above; claim class `tested`, not `proved_symbolic`. This is a
  > **documented deviation from AGENTS §1** (deployment condition "program bundle passed docs/23's L1 and L2"),
  > authorized explicitly by the W10-A dispatch brief, which required this statement in the ledger row."
* **The previous fp8 program does have one.** `lean-kernel:docs/23-EQUIVALENCE-METRICS.md`, section "Correction,
  2026-12-10: L2 is built, has run, and is the first thing to reach for", table "Numbers already produced":
  **Inkling fp8 vs f16 KV — 184,000 positions, top-1 99.72 %, KL mean 0.00304** (same number quoted at
  `docs/FP8-RESULTS.md:273` and `inkling:STATUS.md:141`), plus Qwen3.6-35B fp8-vs-f16 rows (240 positions,
  99.17 %, 0.00680; 24 positions at ~22 K, 95.83 %, 0.00314). So the task's premise "fp8 served since 2026-11-28
  without a recorded L2 measure" is **half right**: an L2 record exists for the fp8 *format on the previous program*
  (`113c95b7…`, the package `Inkling-2-Mini-fp8kv`, deployed 2026-11-28 → 2026-12-15), and **none exists for the
  program running today**.
* The 2026-11-21 fp8 promotion itself never measured KL at all (`docs/FP8-RESULTS.md:12`: "the promotion gate in the
  plan (KL over logits) could not be run because the server exposes no logprobs"; `:145`: "KL(f16 || fp8) has **not**
  been measured. The reason is structural, not an omission").
* `tools/c2/kl-c1-20261211/` is a **strix-play APU** run sheet (arm A `c8ab834b…` vs arm B, corpus `kl-entropy.txt`
  `030644e7…`); its `records/` hold preflight + offline compile screens only (A 194/240, B 196/242 pass, identical
  fail sets) — no `window/` outputs, so those arms were never served. `tools/c2/kl-control-20261129/` is the
  control/threshold machinery (`rules.json`, `score_and_verdict.py`, `make_headscale.py`), i.e. the thing that turns
  an L2 run into a bound, not a measurement of fp8.
* **W16-A does not close the 534f6e73 gap.** It measures the reference Port A pair (all-visit fp8, reference
  geometry, `attn_tile` math), and transfers to the monolith only with the §1 caveats. Its transferable content is the
  *error model*, which is what C3/C4/C5 extract.

**What the Port A result actually licenses us to say about production.** The e4m3 global-KV reader moves the attention
output of each global visit by rel L2 ≈ 0.023–0.027 (measured `ab` 0.0231–0.0259; predicted 0.0273; published
3.825e-2 for the same geometry), independent of window size, dominated by V. Whether that becomes a *visible* output
change is decided by the softmax margins downstream: at the W16-A rows it produced 11 top-1 flips in 256 continuations
with a max KL 0.218, and 5 of those 11 flips sat on ties under 0.05 f16 margin — the majority class of "damage" is
coin-flip tokens, plus one defect-evidence row (pos 10, margin 0.7603 → 0.0804). The production claim still owed is a
number for `534f6e73` itself, not a borrow from the reference.

---

## 4. Recommendation

**R1 (recommended first, one casper card-window, ~half a day, reuses this lane's code).** Build the missing pair for
the deployed program and run the W16-A protocol on it: patch the 8 global reads of `534f6e73…` from `@g_kv_offset8`
(f8E4M3) to the f16 form — the exact edit class W2-D performed (`attn_tile.loom:72,:89`: `vector.load view<8xf8E4M3>` +
`vector.extf` → `vector.load view<8xf16>`), 4 kernel definitions, then serve the pair on the drop-in and dump 44+
paired rows. `records/w17d_rows_analysis.py` runs unchanged against the new dumps (it takes the directory as its
input root), so the fp8-vs-f16 KL/\|Δ\| table for the *current* program comes out with no new analysis code. This is
the cheapest thing that turns "claim class `tested`" into an L2 number for the running program.

**R2 (the promotion gate row 20 says was skipped).** The canonical docs/23 capture — `inkling:bin/kl-patch-seq.py`
sequence packages for `534f6e73…` + `tools/kl-depth2.py` over the pinned 184,000-token corpus + `tools/kl-stats.py`,
scored against the control-derived bound from `tools/c2/kl-control-20261129/` — and compared to the existing fp8-vs-f16
reference point **0.00304** (184,000 positions, top-1 99.72 %). One arm pair is ~10 card-minutes per docs/23:84. Do R1
first only because it also produces the f16-twin artifact R2 needs to be measured against; R2 is what closes the
AGENTS §1 deviation.

**R3 (no card, do whenever convenient).** Adopt C3/C4 as the *predicted* fp8 error baseline for the production reader
(K 0.0094 / V 0.0248 / combined 0.0273 rel L2 at any window; e4m3 element error max 1/17 = 0.0588, median 0.021), so
any future L2 result has a predicted value to be checked against instead of a post-hoc narrative. The published r9700
figure `3.825e-2` (`docs/FP8-RESULTS.md:291`) is the same quantity measured on synthetic preconditioned vectors and
should be cited alongside, not instead of.

**docs/50 row recommendation (text only — docs/50 not edited in this lane):**

> **Row candidate (category: kv/fp8, host: casper R9700 GPU 1).** *fp8 KV quality of the deployed program is
> unmeasured at L2; Port A + r9700 numbers exist but belong to other programs.* Deployed `534f6e73…` (docs/34 row 20)
> states "the L2 KL capture was NOT run for this candidate"; the previous fp8 program `113c95b7…` has KL 0.00304 @
> 184,000 positions (docs/23 "Correction 2026-12-10"); the reference r9700 e4m3 attention-output error is 3.825e-2
> (loom-optimized:docs/FP8-RESULTS.md:291) and the W16-A Port A pair measured `ab` rel L2 0.0231–0.0259 with 11/256
> top-1 flips (max KL 0.2180 @ pos 16, max \|Δlogit\| 8.349 @ pos 209 on a token with p=2.8e-13). *Next action:* R1 —
> f16-twin the 8 global reads of `534f6e73…`, capture the paired rows, publish KL/\|Δ\| for the running program, then
> R2 (docs/23 capture vs the 0.00304 reference point) to close the AGENTS §1 deviation. Evidence:
> `loom-optimized:tools/c2/refbase-20261215/w17d-fp8-kv-quality/`.

---

## Friction

**Unclear directions**
1. The brief cites `loom-optimized/docs/23-EQUIVALENCE-METRICS.md`; that file lives in `lean-kernel:docs/` (and
   `wavetheorem:docs/`), not in `loom-optimized/docs/` — the first grep in the lane missed for that reason.
2. "rows-fp8/rows-f16 … check sizes: 34 MB each, likely per-position logits" is correct in bytes but the *set* is
   44 files, not the 256 CTOK rows the same paragraph implies; the 256-row set exists only inside
   `records/w16a-analysis.json`. The brief's own numbers were only reconcilable after reading the json.
3. The brief offered two candidate answers for the geometry ("Port A 8 planes × 4096 B?" / "ours 16 planes × 1024 B")
   and both are partly wrong (§1 row 3); it did not name the file that settles it, so four files had to be read to
   establish 8 × 4096 f16 → 8 × 2048 fp8 on the reference side and 2 × 1024 fp8 per visit on the deployed side.

**Surprising defaults**
4. `pair_stats` in W16-A scores the first **200,058** columns of a 200,064-wide row (6 padding columns); that geometry
   is documented only in `w14a-nanbracket/analyze_row.py`, not in W16-A's own records, so the column map had to be
   imported from a sibling lane to reproduce the published numbers exactly.
5. W16-A keeps 19 of 256 CTOK row files on disk while its json holds all 256 entries — the default "keep the
   interesting rows" leaves the published max-KL row unverifiable from artifacts.

**Missing tooling**
6. W16-A shipped no script that recomputes its own table (the json had to be trusted); this lane added
   `w17d_rows_analysis.py`, which now re-derives all 44 pairs and reports 0 field mismatches. A one-liner
   `verify <campaign-dir>` that replays a records script and diffs against the published json would make every lane's
   table self-checking.
7. No shared reader for the 800,256 B row format: the column map lives in `w14a-nanbracket/analyze_row.py` and every
   lane re-implements it (W16-A, then W17-D here).
8. e4m3 conversion in analysis needs `ml_dtypes`; it is installed on the shared tree but not declared by any
   `requirements`/dev-dep file in the repo, so a fresh host cannot reproduce these numbers.
9. `gate/derive.py --check` passes with this campaign's records present — the gate does not index `tools/c2/*/records/`,
   so nothing binds a `tools/c2` report's numbers to its records except the lane's own script.

## Pre-existing findings (max 5)

1. **W16-A's headline max KL (0.217996, CTOK pos 16) has no row bytes on disk.** Only 19 of 256 CTOK rows were kept
   (the max-\|Δlogit\| row at pos 209 was kept, the max-KL row was not), and the two headline numbers do not co-locate:
   pos 209's KL is 0.003159, pos 16's max \|Δlogit\| is 4.977. The table in `w16a-porta-reader-window/REPORT.md` reads
   as if they were one row.
2. **CHANGES.md U3 (W2-D) is still unresolved and it changes what W16-A measures**: Port A applies "fp8 everywhere,
   ring halved to 83,886,080 B" while the model card and `AGENTS.md` §4 keep fp8 on the 8 global visits with an f16 ring
   for the 40 SWA visits. The flag says "discrepancy flagged for the architect"; no resolution exists in W15-C/W16-A.
3. **docs/34 row 20 carries an open AGENTS §1 deviation** ("L2 KL capture was NOT run for this candidate") for the
   program serving today. Nothing in `tools/c2/refbase-20261215/` closes it; W17-D recommends how (§4).
4. **Plane-vocabulary drift**: `AGENTS.md` §4 states 16 planes × 1,024 B, `w15c-porta-fixed/tree/program/storage.loom`
   states 8 planes × 2,048 B, `tmp_ref_ref` states 8 × 4,096 (f16), and the deployed `@g_kv_offset8` uses
   `%position_bytes 1024` per plane with 16-token pages while the reference uses 64-token blocks. AGENTS trap 42
   already corrected one false claim in this family ("over-allocated 2x"), and the task's own facts repeat the drift.
5. **`docs/FP8-RESULTS.md` exists twice** (`loom-optimized:docs/` and `inkling:kernel-autotune/`), with different
   headers and content scope; the r9700 numbers this lane quotes (3.825e-2 etc.) come from the `loom-optimized` copy
   named in the brief. Nothing states which copy is authoritative — the same class of problem docs/34 §1 solves for
   deployment hashes, unsolved for documents.
