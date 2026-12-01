# kvint8-dynfix (20261201) — dynamic-store int8 conversion for the serving path

Fixes the defect that made the deployed `Inkling-sc17` sidecar package incoherent on the APU:
the patched **readers** dequantize pool K as `int8 × f16 block scale` from the 16-KiB side arena,
but the kernels that **write** pool K/V on the serving path still wrote f16 K / no scales.

## Chain (sha256)

| link | file | sha256 (first 16) |
|---|---|---|
| stock (deployed 11-30, fp8) | `~/models/Inkling-2-Mini-fp8kv/program/llm.loom` (APU) | `113c95b7adade76d` |
| sidecar final (deployed 12-01) | `llm-sidecar-final.loom` (local copy of APU `Inkling-sc17/program/llm.loom`; also committed as `../kvint8-sidecar-20261201/work/llm-sc17.loom`) | `37e60bdc04e14662` |
| **this fix (delivered)** | `work/llm-dynfix.loom` | `e5395f7bc5b6307c` |
| negative control (drifted) | `work/llm-dynfix-bad.loom` | `3544abac4b2b0555` (rejected by compiler, see gate) |

Sidecar chain for the non-llm programs (unchanged by this fix): storage `02d7ffbb…` (pool 1024 B/pos,
scale side arena at `pool×16384`), prepare `3a111c8a…`, service `a390abcf…`, control `ebe653e0…`.

## The patch (patch_dynstore.py — deterministic, fail-closed, selftest-ing)

Two serving-path writer kernels converted f16-K/no-scale → int8-K + f16-scale + e4m3-V,
byte-identical in structure to the already-converted fork path `g_ink_kv_fork_copy`
(provenance template; its `g_kv_offset8s` scale offset and `vector.reduce<maxnumf>` scale
derivation were reused verbatim):

1. `g_ink_sconv_commit_kv_c1024` (~21872; the SWA long-context writer) — K quantized via
   `vector.reduce<maxnumf>` over the 8×32 block (f16 scale, not the int8 max of the fork path),
   scale stored via `g_kv_offset8s`, K stored via `view<8x32xi8>` (same layout as V's
   `view<8x32xe4m3>` — same 1024 B/pos), V remains e4m3.
2. `g_ink_sconv1_dyn_kv_prep_store` (~22844; the per-token serving store, `@rdna3` + `@rdna4`
   targets) — same conversion; its `%k_off/%v_off` origins already feed the scale side through
   `g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool)`.

Not touched (correctly): `g_ink_kv_prep_store` / `g_ink_kv_prep_store_lv` (already int8+scale;
`draft_depth 0` never runs the verify path anyway), `g_dsp_kv_store_paged` +
`g_dsp_attn_split_full` (self-contained f16 DSP pair, verified pair-symmetric), ring/SWA-reread
paths (f16 ring stays f16 — the g16 combine reads it via `g_gdn_slots` ring offsets).

`check_pairing.py` — independent pairing/shape/provenance checker (selftest on 6 synthetic
cases). Full-program census after the fix: **175 pool-plane buffer.view sites across 32 kernels,
K=14 / V=14 / S=10 kernels, every kernel whose K-plane views are int8 has a matching scale
view and vice versa; 0 unclassified.** Kernels with f16 K/V are f16 on *both* planes
(fork-copy K is int8 + V e4m3 + S — the mixed-but-complete case the checker understands).

## Gates

| gate | result |
|---|---|
| `python3 patch_dynstore.py --selftest` | 6/6 synthetic checks PASS; real program: 2 kernels patched, 0 skipped, 0 failures |
| `python3 check_pairing.py llm-sidecar-final.loom` (pre) | 2 FAIL sites (the two dyn kernels) — detects the defect |
| `python3 check_pairing.py work/llm-dynfix.loom` (post) | PASS, 175 sites classified, symmetric |
| compile gate `loom-compile --device=gfx1151,gfx1201` on 14 roots (8 sidecar + 2 patched × 2 targets) | **14/14 rc=0, 0 notes/warnings**, 2396/2397 kernels, ~37.7 s |
| negative control: drift one K-quant hunk → `vector<4xi9>` (committed `work/llm-dynfix-bad.loom`) | **rc=1**, `PARSE/007 unknown type 'i9'` at both patched kernels (20912/22088) + `PARSE/001 undefined SSA value '%kq'` — rc=0 is meaningful |
| harness hsaco byte-match: recompiled `g_ink_sconv_commit_kv_c1024` / `g_ink_attn_split_swa_span` (patched + stock) | **4/4 sha256 identical** to the previous agent's verified scratch hsacos |

Log: `compile/dynfix-gate.log`.

## Dispatch check (gfx1201 bridge, from the inkling kvint8v2 harness, copied to `dc/`)

- **Check 1** (`run_check1.sh`): 5 store dispatches × {patched, legacy} arms, byte-exact vs oracle.
  **PASS / PASS** (`dc/dispatch_check.json`, `dc/dispatch_check_legacy.json`).
- **Check 2** (`run_fragment.sh`): 17 store steps (pos 0..16) + attn_split reader (pos 16, 24 heads,
  256 splits) × {patched, stock}. **store patched PASS, stock PASS; reader patched PASS
  (pm 9.5e-7, pl 3.3e-7, po 5.5e-6), reader stock PASS (pm 9.5e-7, pl 3.9e-7, po 1.3e-5);
  cross_arm pm_max_abs 2.34e-4, pl_max_rel 7.0e-5, po_max_abs 2.66e-4** — the expected int8-vs-e4m3
  K logit difference, matching the previous agent's recorded numbers (2.3e-4 / 7.0e-5 / 2.7e-4)
  to rounding. `dc/fragment_check.json`.

## APU hardware (192.168.4.14, loom-serve 0.3.0, RDNA4)

Package `~/models/Inkling-int8v3` built from the sc17 package structure (parameter symlinks the
fp8 package; all non-llm programs copied from sc17), `program/llm.loom = e5395f7b…` (sha verified
on the APU after scp). Configs `~/pc-int8v3-small.json` (rows 1, ctx 32768) and
`~/pc-int8v3-deep.json` (rows 1, ctx 147456).

| step | result |
|---|---|
| registration (small + deep) | `ready`, incarnation 1, ~20 s each — no protection fault (the 1088 in-pool layout's failure mode; sidecar 1024 geometry is what sc17 already proved) |
| prompt 1 "Reply with exactly one word: hello" | **content "hello"**, finish stop |
| prompt 2 "What is 17 times 23?" | **391** with coherent show-of-work (17×20=340 + 17×3=51); reasoning independently derived 391 |
| **127K needle** (distinctive string `ZQK-7XN-442-PLM` at char midpoint, prompt_tokens **127,402**) | **recovered: "ZQK-7XN-442-PLM"** |
| decode @127K | **11.44 tok/s** vs fp8 baseline 7.06 @126,839 → **1.62× faster** (target beaten) |
| prefill @127K | 462 tok/s vs fp8 baseline 633 → 1.37× slower (int8 dequant in the attention read path) |
| needle + decode @10K (10,054 tokens) | needle recovered; decode **17.78 tok/s** vs fp8 baseline 25.80 → **1.45× slower at short context** (dequant cost without the cache-capacity benefit — honest regression, see Notes) |

`needle-127K-int8v3.json`, `needle-10K-int8v3.json`, `evidence-apu.txt` (serve logs, process line,
APU package sha, prompt/readback transcripts).

### fp8 restore (final state)

`pc-p4096-c8.json` on `~/models/Inkling-2-Mini-fp8kv`: `registration: ready`, incarnation 1,
readback "hello" → `"content":"hello"`, finish stop, usage 22/54.
`sha256sum` of the fp8 package `program/llm.loom` = `113c95b7…` (unchanged).
The int8v3 package remains on the APU (`~/models/Inkling-int8v3`) for re-deployment.

## Gotchas

- **Cross-arm arena contamination (Check 1).** The bridge harness reads each run's `arena.raw` as
  *input*; `gen_dispatch_check.py` writes pristine sentinels once. Running the legacy arm after the
  patched arm *without* re-running gen makes legacy start on the patched arm's output (int8 codes
  at scale offsets, e.g. 64 differing bytes at 0x400c2+ in run3's slot) and the legacy checker
  fails. `run_check1.sh` re-runs gen per arm — required, not optional.
- **Reasoning-token consumption.** This model streams `reasoning_content` before `content`; with
  `max_tokens: 16` a completion can be entirely reasoning and `content` empty. Use ≥128 and
  collect both fields (needle check falls back to reasoning text if content is empty).
- **needle_bench prefill math.** TTFT is measured from first *delta* (reasoning included); prefill
  tok/s = prompt_tokens / TTFT. (First draft divided by the absolute timestamp → 0.0; fixed and
  the 127K record re-derived: 462.24 tok/s.)
- The 30 `kernel.def target(@rdnaX)` kernels are invisible to a `kernel.def \w+` regex; the
  pairing checker uses `[^)]+`.
- Multi-pass readers hold several same-shape views on the same offset (K then V then S per pass);
  key provenance on (offset, line), not offset alone.

## Files

```
patch_dynstore.py        patcher (deterministic, selftest-ing, --selftest / --out)
check_pairing.py         pairing/shape/provenance checker (--selftest / <program.loom>)
llm-sidecar-final.loom   input (APU sc17 program, 37e60bdc…)
work/llm-dynfix.loom     output (e5395f7b…) — deployed to APU
work/llm-dynfix-bad.loom negative control
hsaco/*.hsaco, *.log     harness-verification recompiles (4/4 byte-match)
compile/dynfix-gate.log  14-root × 2-target compile gate
dc/                      harness copy (331 MB; work*/ git-ignored) + check results
needle_bench.py          streaming needle/rate client
needle-*.json, evidence-apu.txt   APU evidence
```
