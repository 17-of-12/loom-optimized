# kv6 L1 audit — claims, comparator hygiene and coverage (2026-12-19)

Independent audit of the 16 kv6 L1 campaigns named in the task. Read-only: no card, no strix/casper,
no service, no edit to any existing campaign, no commit. Everything here was produced inside
`tools/c2/kv6-l1-audit-20261219/`.

Machine-readable: `records/audit.json` (matrix, pins, comparator facts, 13 findings) and
`records/sanity.json` (independent re-runs).

## 1. Headline
* **Every pinned artifact is real.** 63/63 claimed shas re-hash to the claimed value; of 183
  `*.hsaco`, 146 bind to the fixed program's 19-root table, **0 is a pre-patch code object**, 37 are
  the expected candidate/variant objects.
* **The L1 verdicts stand, and none is NaN-contaminated.** The four NaN-blind comparators (§4) were
  re-run on their own artifacts: 0 non-finite cells exist in any of them — the blindness changed no
  published result, but it is a latent hole in a template.
* **The defects are comparator/control defects, not measurement defects:** 2 high (the reader-l1
  lineage: no non-finite guard + no negative control; `pl` bound ≠ documented), 5 medium, 6 low.
* **Coverage gap that matters for a card window:** q2/q4 have no numeric oracle anywhere (bitwise
  A/B only) and the f16 variant the program actually launches (`g_dsp_attn_split_full_v2`) is unL1'd.

## 2. Pins — 63/63 verified (excerpt; full list in `audit.json → campaigns.*.pins`)

| campaign | artifact | sha256 (first 16) | match |
|---|---|---|---|
| 15 campaigns pin it | `kv6-apu-port-fix-20261219/out/llm.int6g16.loom` | `4dd2db5336557a10` | ✓ |
| reader-l1 / chain prefix program | `kv6-apu-port-20261218/out/llm.int6g16.loom` | `87abb5f9c89bdc70` | ✓ |
| 8 campaigns pin it | `…/out/storage.int6g16.loom` | `3c4ec0f62a46cd41` | ✓ |
| q1-safe / combine | `llm.int6q1safe.loom` / `llm.int6opt.loom` | `688e1038…` / `e5cd3f4b…` | ✓ |
| writers | `g_ink_kv_prep_store{,_lv}` / `g_ink_sconv1_dyn_kv_prep_store` HSACOs | `d48b39c7…` / `3dfad043…` / `7762ed14…` | ✓ |

HSACO ↔ root binding is against `kv6-apu-port-fix-20261219/records/l1-compile.json`
(sha `22e59e93…`, 19 roots; `input:` = pre-patch, `output:` = fixed). Candidate HSACOs and their
parents were re-hashed as sets (`sanity.json → parent_hsacos`, **7/7 identical**), which makes
"the candidate equals its verified parent" a checked fact rather than a claim.

## 3. Coverage matrix — fixed-program defs

| root | role | status | campaign | hsaco = pin |
|---|---|---|---|---|
| `g_ink_kv_prep_store` | writer | **tested PASS** (6 arms, 3 poison pairs) | writer-l1-clean | ✓ |
| `g_ink_kv_prep_store_lv` | writer | **tested PASS** | writer-l1-clean | ✓ |
| `g_ink_sconv1_dyn_kv_prep_store` | writer | **tested PASS** (3 arms, 0 byte diff) | writer-w1 | ✓ |
| `g_ink_attn_split` | reader | **tested PASS** (⚠ comparator, §5) | reader-l1 | ✓ |
| `g_ink_attn_split` | reader, chain | **tested PASS** (reads the writer's own arena) | chain | ✓ |
| `g_ink_attn_split_span` | reader | **tested PASS** (⚠ F4) | span | ✓ |
| `g_ink_attn_split_span_q1` | reader | **tested PASS** (5 arms + 6 controls) | reader-q1 | ✓ |
| `g16_ink_attn_split_listed` | reader | **tested PASS** (best control mechanism) | listed | ✓ |
| `g_ink_attn_direct` | reader | **tested PASS** (2 plane arms) | direct | ✓ |
| `g_ink_attention_flash2_partial` | reader | **tested PASS** (3 arms, 3.73 M cells) | partial | ✓ |
| `g_ink_attention_flash2_ts2` | reader | **tested PASS** (3 arms) | ts2 | ✓ |
| `…_span_q2`, `…_span_q4` | reader | **bitwise equivalence only — no numeric oracle** | q2q4-opt | ✓ |
| `g_ink_attention_flash2_far` | reader | **blocked** (claim `unsupported`: two-head K read) | far2 | ✓ |
| `g_ink_attn_split_swa_span` | reader, f16 ring | tested PASS, **non-arena** | span | ✓ |
| `g_dsp_attn_split_full` | reader, f16, **never launched** | tested PASS, non-arena | dspfull | ✓ |
| `g_dsp_attn_split_full_v2` | reader, f16, **the launched one** | **not_attempted** | — | n/a |
| `g_ink_attn_combine`, `g16_ink_attn_combine_listed` | partials+Q8, non-arena | **not_attempted** | direct (contract only) | ✓ (combine) |
| `g_ink_attn_split_swa`, `g_ink_far_zero`, `g_dsp_kv_store_paged` | f16 SWA / state / drafter | **not_attempted** | — | n/a |

Variants: q1 `safe` and q1+q2+q4 `int6opt` are `candidate_ready_for_window` (emulator + compile only);
q2 `all` / q4 `all` are equivalence-tested against base. The int8 source comparator is also
guard-free; its `pl` form is the correct one.

## 4. Comparator hygiene (source + live probe)

`guard` = does the failure condition catch a non-finite value on the kernel side / in the *oracle
expectation*; live probe = one NaN in an active expected cell, then +1.0 there (`records/sanity.json`).

| comparator | guard | NaN probe | +1.0 probe | poison gate | `pl`-class form vs doc | neg-control mechanism |
|---|---|---|---|---|---|---|
| reader-l1 `compare_l1.py` | **none** | **PASS (blind)** | FAIL ✓ | enforced | **mismatch** | **absent** |
| chain `work/compare_l1.py` (same sha `567ad7ce`) | **none** | (inherited) | — | inherited | **mismatch** | precomputed `controls.json` |
| q1 `compare_q1.py` | **none** | **PASS (blind)** | FAIL ✓ | enforced | correct | `rc!=0` only |
| partial `compare_partial.py` | delta/both | FAIL ✓ | FAIL ✓ | enforced | correct | `rc==1`+JSON |
| ts2 `compare_ts2.py` | delta/both | FAIL ✓ | FAIL ✓ | enforced | correct | `rc!=0` only |
| span `compare.py` | **kernel only** | **PASS (blind)** | FAIL ✓ | **recorded only** | correct | **absent** |
| listed `compare_listed.py` | delta/both | FAIL ✓ | FAIL ✓ | enforced | correct | `rc==1`+JSON+`n_over>0` |
| direct `compare_direct.py` | delta/both | FAIL ✓ | FAIL ✓ | enforced | correct | `rc!=0` only |
| far2 `compare_far.py` | delta/both | — | — | enforced | correct | `rc!=0` (records JSON) |
| dspfull `compare_dspfull.py` | **kernel only** | **PASS (blind)** | FAIL ✓ | enforced | correct | `rc==1`+JSON |

Static reading and live probe agree on 8/8 (`sanity.json → all_agree: true`). The `pl` mismatch is
bidirectional: code `1e-3+1e-3` vs doc `1e-3·max(1,|ref|)` is **looser for |ref|<2** and tighter
above — so "2e-3 is tighter" (listed REPORT, Friction) is only true for part of the range.

listed is the one arm of the eight whose oracle *deliberately* fills 3120 sentinel cells with NaN:
its comparator masks them by written-mask **and** guards non-finite — the pattern the blind four lack.

Negative controls, read from the control *artifacts* not the driver's summary: q1 6/6, ts2 6/6,
direct 6/6, listed 8/8, dspfull 5/5, partial 6/6 (min `n_over` **1** — the `rb` control that campaign
discloses), combine 12/12, far2 36/36 (from its recorded results; that campaign embeds the compare
JSONs in `logs/neg_controls.json` instead of writing them) — every case carries a real tolerance
violation and a FAIL verdict.

## 5. Findings (full text + evidence in `records/audit.json → findings`)

| id | sev | defect | exact fix |
|---|---|---|---|
| F1 | **high** | reader-l1 comparator scores `bad = delta > bound`; NaN expectation passes. Campaign has **no negative control at all**, so nothing in it could have caught this. Reproduced: NaN → rc=0 PASS, +1.0 → rc=1. | add `| ~np.isfinite(delta) | ~np.isfinite(ref)` (as `compare_direct.py:76`); port direct's `neg_controls.py`; re-run `r1`. |
| F2 | **high** | reader-l1 `pl` bound is flat `2e-3`, not the documented `1e-3·max(1,|ref|)`; the record and the chain REPORT quote the documented form. | use `1e-3*np.maximum(1.0, np.abs(epl_t))` (int8 file, lines 91-93); regenerate both records. |
| F3 | medium | q1/direct/ts2 neg drivers treat any `rc!=0` as "failed as designed" (a crash counts as a pass). Latent, not realised: all recorded cases carry `n_over>0`. | require `rc==1` **and** `n_over>0` from the JSON, as `neg_controls.sh:59-64`; add a deliberate crash case that must report BROKEN. |
| F4 | medium | span `compare.py` records `unwritten_cells_poison` but never gates on it, though its docstring says such an arm "did not write what it should have". | `fail |= any(poison.values())`; re-run (counts are 0 today). |
| F5 | medium | span and dspfull guard non-finite kernel output but **not** the oracle expectation. Reproduced: NaN expectation → rc=0 PASS; +1.0 → rc=1. | add the expected side to the mask (`~np.isfinite(ref)`), as listed/direct/far2 already do. |
| F6 | medium | q2/q4 have **no numeric oracle**; the only L1 is a bitwise A/B whose degeneracy test is `written>0` per file, weaker than the "all cells written" in the report. | add a q2/q4 numeric oracle (q1's generalises), or tighten `compare_ab.py` to `written == n` and label the claim "equivalence to base". |
| F7 | low | writer-census REPORT says "11 defs, 332 six-bit load sites"; the record has **10** defs / 332 sites. | say 10, or name the missing def. |
| F8 | low | q1 record/REPORT cite `compare_q1.py` sha `ae5e3bd3…` (the int8 original; only the docstring differs) while the artifact is `9f43c537…`. | carry `upstream_sha` and `artifact_sha` as separate fields. |
| F10 | low | `blocked` and `candidate_ready_for_window` are verdict labels outside the §7 vocabulary. | keep the label, add `claim: unsupported|tested` (far2 already does). |
| F11 | low | reader-l1's record states the documented `pl` bound its code does not implement. | regenerate the record after F2. |
| F12 | low | reader-l1's poison counter catches an unwritten active cell but not a written non-finite one. | fold `nonfinite == 0` into the PASS predicate with F1. |
| F9 | medium | the launched f16 attention kernel `g_dsp_attn_split_full_v2` (program line 109484) has no L1; the L1'd `_full` (line 63155) is never launched. | run the dspfull harness against `_v2`, or record the gap as a serving-relevant unknown. |
| F13 | low | 6/16 records carry no §7 claim word; for 5 of them the REPORT never states one either (bare `PASS`): writer-w1, span, chain, combine, writer-census (q2q4-opt states `tested` in prose only). | add `claim` + `scope` + `artifact_sha256` to those records. |

## 6. Top fixes, in order, before any card window

1. **F1+F2+F12** — one edit to `kv6-reader-l1-20261219/compare_l1.py` (guard + correct `pl` form),
   mirrored into `kv6-chain-writer-reader-20261219/work/compare_l1.py` (byte-identical today), then
   re-run `r1` and regenerate both records — the comparator the chain PASS rests on.
2. **F6** — give q2/q4 a numeric oracle (or downgrade their record to equivalence-only): the two
   hottest span readers have no correctness evidence and the `int6opt` candidate changes them.
3. **F5** (+F4) — expected-side non-finite guard and a real poison gate in span and dspfull (cheap,
   no verdict changes).
4. **F9** — an L1 for `g_dsp_attn_split_full_v2`, the f16 path the program actually launches.
5. **F3** — tighten the three rc-only control drivers before they are copied into a next campaign.

Not required before a window: F7, F8, F10, F11, F13 (documentation/provenance only).

Reproduce: `python3 audit.py && python3 sanity.py` (~4 s / ~2 min; originals re-hashed after each
probe); `python3 scope_check.py` reports **0 writes outside this campaign** (`records/scope-check.json`).

## Friction

Unclear directions: "verify … verdict/claim status" never says which field counts as the claim, and
the §7 word sometimes lives only in prose; I recorded both and reported the gap, not a picked definition.

Surprising defaults: HSACOs sit in three layouts (`work/compile-reports/<variant>__<kernel>.hsaco`,
`<base|candidate>/compile-reports/<root>.hsaco`, `compile/q1_fixed.hsaco`), so no single glob binds
them; the audit walks each campaign recursively.

Missing tooling: no "does this gate fail-closed" test existed for any comparator, so NaN behaviour
could only be checked by corrupting an expected array and re-running the campaign's own comparator
(8 staged copies). A 20-line shared comparator selftest would have caught F1/F5 on day one.

## Pre-existing findings

1. `kv6-reader-l1-20261219` has no negative controls at all — the campaign siblings cite as the
   tolerance authority has no discrimination evidence of its own.
2. The partial `rb` control discriminates one cell out of 196 608 (disclosed in its REPORT); a future
   fixture change could silence it.
3. `g_dsp_attn_split_full_v2` is launched but absent from the 19-root compile matrix — a root the
   stage-1 gate never covers.