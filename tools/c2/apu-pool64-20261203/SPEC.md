# SPEC — raising the Inkling pool ceiling past 32 GiB (the `pool64` patch)

2026-12-03, strix-play (gfx1151). Derived from `docs/APU-CAPACITY-CEILING-20261203.md`; the
code-level justification for every claim here is `ANALYSIS.md` in this directory.

## What is being changed, in one sentence

Five `index.assume` statements in `llm.loom` that declare the KV pool to be at most **2,097,152
positions** (= exactly 32 GiB at 16 KiB/position) are widened to **4,194,304 positions** (64 GiB),
so that the program can be *configured* at pool sizes the old program refused to compile at — and
nothing else about the program changes.

## The patch contract

| | |
|---|---|
| base program | `Inkling-attnv2/program/llm.loom`, sha256 `9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343` (the APU production program since 2026-12-03 06:55Z) |
| patched program | `llm.loom` sha256 **`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`**, 5,855,509 B |
| generator | `patch_pool_bound.py <base> <out> --ceiling 4194304 --expect-sites 5` (this directory); it refuses to write the file unless the number of rewritten sites equals `--expect-sites`, and `patch-report-attnv2.txt` is the diff it produced |
| sites rewritten (5) | `llm.loom:20752` `g_ink_sconv1_dyn_kv_prep_store`, `:21826` `g_ink_sconvt_dyn_kv_prep_store`, `:23355` `g_ink_kv_prep_store`, `:23432` `g_ink_attn_split`, `:83429` `g_ink_kv_prep_store_lv` |
| sites left alone (9) | every `index.assume %pool_arg` whose upper bound is already `2,147,483,584` (= 2^31−64): `:24097`, `:24551`, `:25220`, `:26263`, `:27279`, `:29516`, `:31688`, `:40815`, `:41683` |
| not touched | `prepare.loom` (contains no pool bound — only `pool != 0`), `storage.loom` (computes `pool × 16 KiB` in **i64**, so it has no 2^21 ceiling), `control.loom`, `service.loom`, `model.json`, the `parameter/` symlink, `deploy/k-r8-p4096-attnv2.json`, and the 14 other `2097152` constants in `llm.loom` that bound *rows*, *positions*, *key counts* or a *2 MiB byte size* rather than the pool (`ANALYSIS.md` §C lists them with line numbers) |

**The fifth site matters.** The finding names four kernels. `g_ink_kv_prep_store_lv`
(`llm.loom:83429` in the attnv2 file / `:83329` in the stock `113c95b7` file) carries the same
`range(%pool_arg, 16, 2097152)`. A patch of only the four would still have failed registration at
48 GiB, and the failure would have looked like "the finding was right but the fix didn't work".
`--expect-sites 5` is what turns that class of mistake into a refusal at patch time.

## Why 4,194,304 and not 2,147,483,584

The nine unpatched sites assert `16 … 2,147,483,584`, which is what the index width implies. The
patch deliberately does **not** copy that number into the five store/attention kernels, because
their own body bounds the reachable address space far earlier: `@g_kv_offset8` (`llm.loom:37`)
caps the physical page at `2^27−1` (`:54`) and multiplies by 16 slots/page and by 16 planes, so
the *addressable* pool is `2^31/16 = 2^27` positions, not 2^31. Choosing `2^22` (64 GiB at
16 KiB/position):

* is exactly the value `--memory_bytes=64gib` produces (`bytes / 16,384`),
* stays a power of two and inside every one of the program's own width assertions, and
* leaves the *deployed* configuration (48 GiB → 3,145,728) with 1 GiB of margin below the
  asserted ceiling, so the deck is not sitting on the very edge of what the program believes.

The open question — whether the ceiling is 48 GiB, 64 GiB, or the same 32 GiB the program used to
compute — is answered in `REPORT.md`, not asserted here.

## Package and deck (nothing in place is edited)

| artifact | value |
|---|---|
| new package (strix-play) | `$HOME/models/Inkling-attnv2-pool64/` — `llm.loom` replaced by the patched file; `prepare.loom`, `control.loom`, `storage.loom`, `service.loom`, `head_weights.loom`, `weights.loom`, `tokenizer.json`, `llm_config.json` copied from `Inkling-attnv2`; `parameter` is a **symlink** to `$HOME/models/Inkling-2-Mini-fp8kv/parameter`, the same approach `Inkling-attnv2/` uses |
| new deck | `deploy/inkling-apu-pool64.json` (repo, `$HOME` placeholder) → installed as `$HOME/loom-decks/inkling-apu-pool64.json`; capacity fields identical to `inkling-apu-agent-v2` (rows 4, context 196,608, prefill 4,096, max_tokens 16,384, `draft_depth 0`, prefix_cache 8) — only `model.path` and `name` differ |
| production unit | `loom-serve-apu.service`, rewritten by `serve_deck.sh`; every prior unit is backed up to `$HOME/deploy-backups/loom-serve-apu.service.pre-<label>.<UTC>Z` with a `shas.pre-*` sidecar before the edit, and the same file is restored on any verification failure |
| left alone | `Inkling-2-Mini-fp8kv` (stock, `113c95b7…`), `Inkling-attnv2` (the previous production package), every other `$HOME/models` package and its `PROGRAM.sha256`/`PACKAGE.sha256`, and every other deck in `loom-decks/` (all eight of them were read; none points at `Inkling-attnv2` except `inkling-apu-agent-v2.json`) |

## Verification ladder (each rung is cheap and reversible; the expensive rungs come last)

| # | rung | evidence | status |
|---|---|---|---|
| 1 | the source analysis says 2^21 is declared, not required | `ANALYSIS.md` (14 pool sites, both files, with the offset arithmetic) | done |
| 2 | the patch changes **no machine code** | `compile_all_compare.sh`: every root of base and patched compiled with the server's own SDK → 135 roots, combined HSACO `3259a4828d02402d…`, **identical** | done |
| 3 | the patched program still serves at the **old** 32 GiB | `phaseB-serve-32gib.log`: `ready` 9 s, ctx 196,608, 92 commands / 1,587 kernels / **0** errors, pool `34,359,738,368` B = 32.000 GiB, `17×23 → 391` | done |
| 4 | the patched program passes the **124K needle at 32 GiB** | `q-needle-124k.json` (`ok`, 124,023 prompt tokens, `GOLDEN-HERON-4471` recovered) + `q-arith-124k.json` (`ok`, 124,033 tokens, `391`) | done |
| 5 | the patched program serves at **48 GiB** | `phaseC-serve-48gib.log`: `ready` 6 s, ctx 196,608, 92/1,587/**0** errors, pool `51,539,607,552` B = **48.000 GiB**, `17×23 → 391` | done |
| 6 | the patched program passes the **124K needle at 48 GiB** | `q48-needle-124k.json`, `q48-arith-124k.json` | done |
| 7 | **four 192K sessions** actually run | `burstn.py --mode fresh --rows 4 --tokens 192000 --max-tokens 512 --temperature 1.0` (the shape that returned `code 8` at 32 GiB) | in `REPORT.md` |
| 8 | the ceiling is determined, not guessed | `--memory_bytes` sweep up to the program's own 64 GiB ceiling | in `REPORT.md` |

Rungs 1–4 must pass before rung 5 is attempted (a patched program that no longer serves the
current deck at the current size is a regression, not a promotion), which is why the 32 GiB serve
and its needle were run *before* moving the unit to 48 GiB.

## Rollback

`serve_deck.sh` keeps the exact pre-change unit files, so rollback is a copy plus
`systemctl daemon-reload && systemctl restart loom-serve-apu` (the script does this itself on any
failed rung). To go back to the *unpatched* program entirely, point the unit's `--model` back to
`$HOME/loom-decks/inkling-apu-agent-v2.json` — the `Inkling-attnv2` package was never modified.
The patched package is deleted only after the window's verdict is recorded.
