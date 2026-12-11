# Job B notes — decisions, corrections, follow-ups

What Job B measured, and the numbers, are in `RESULTS.md`. This file records the *why* and the
mistakes, so the next agent does not have to re-derive them.

## Why 16 pairs, and how long a pair costs

One pair costs what it cost in the fresh precedent (`tools/c2/apu-bench-20261210/work/partB`):

| step | cost |
|---|---|
| stop unit (poll the process away) | 1 s |
| rm + cp the arm's program | 0 s |
| start unit + `/health` ok | 11–14 s (16 samples: min 11, max 14, median 12.5) |
| verify installed sha / unit / guard / `/v1/models` | <1 s |
| probe (4 concurrent rows x 32 tokens, streaming) | 2.13 s measured window |
| settle between arms | 2 s (inherited from the precedent's `sleep 2`) |
| **pair** | **~15–19 s** |
| **16 pairs** | **8 min 31 s of the 60-minute card budget** |

16 pairs is the task's minimum and the precedent's number. Going to 32 pairs would have cost
~17 min and, per `RESULTS.md` limitation 1, a ~3 % effect still would not resolve — the binding
constraint is per-probe variance, not pair count. Documented instead of padded.

## Why 32 tokens, not a campaign tier

`tools/c2/apu-test-tiers-20261206/NOTES.md` sizes *prompts* (2K prompt / 1,200-token cap → 1.5 s
and 391 content tokens; four distinct 12K prompts concurrently on the 4-row deck → 8.42 s total;
single-row 126K → 106 s). None of those is a decode-depth ladder, and the fusion changes
per-token decode work, so the pre-registration fixes the depth rather than borrowing a prompt
tier: 32 tokens per row (128 per measurement, 2.13 s window). 32 ≈ 8–11 step slots at
`draft_depth 3`.

Recorded weakness of the secondary metric: `agg_tok_per_s` divides by the whole window, so the
shared ~1.38 s prefill dilutes it (per-row decode is ~42 tok/s while the 4-row aggregate reads
~60 tok/s). The ratio is still comparable across arms because the prefill term is identical in
both — which is exactly why the pre-registered **primary** is per-row decode ms/token and tok/s
is secondary.

## L1: what was reused, and the deliberate omission

The variant program's `g_ink_ctrl_par` block is byte-identical to the source
`records/l1-gate.json` measured. Two separate checks back that: the generator itself verifies and
prints the block sha, and an independent extraction of the kernel text from
`work/jobB/llm_ctrl_par.loom` and from
`tools/c2/loop-ctrl-par-20261210/work/kernels/ctrl_par.kern.loom` returns the same sha
`fa6b5fe6ac98dc6db570c9fcc929aed848818f986fbb587837c332c3cabc2f13` (5,819 B). The kern.loom
**file** sha is `d01823342822dbbaae6db108713f2c65e6d4468544621c2378d6d287ccb8c9d2` (it also
contains `g_ink_ctrl_par_cat`) — that is the value the pre-registration stores as
`kernel_source_sha`, and it is identical in the sibling `loopctl2` worktree. The records were
fetched byte-identically and committed here (`l1-gate.json`,
`b53f474b324396485fbc5cb4e6f4efb09a39968d50b01e2d98b057b3ae979d45`, plus `census.json`) so every
Job B claim resolves inside this campaign. A fresh bridge run for this kernel's `main`, `nc1` and
`nc2` groups remains the open item — its per-run cost is not documented anywhere, so it was not
risked against the card window.

## Corrections made to this campaign's own records

* **`analyze_paired.py` bug.** The pre-registered (hashed) version raised
  `ValueError: too many values to unpack` — `statistics.quantiles(imps, n=4)` returns three values
  and the code destructured two. It ran *after* the window, so the fix is one line and is recorded
  here rather than by re-hashing the pre-registration; the statistic (median + IQR + sign counts +
  exact binomial p) is unchanged.
* **`window.sh` `LOCAL_DIR` default.** Was hardcoded to the NFS worktree path, so the first
  launch on strix-play died with "preregistration.json missing". Now defaults to the script's own
  directory; the first (failed) launch left one line in `window.nohup` on the APU.
* **Abort test placement.** `window.sh` wrote its rounds file to `$STAGE/jobB-window`
  unconditionally, so a second run would append to the analyzed evidence. Fixed by making
  `STAGE` settable (`STAGE=${STAGE:-/home/austinsr/loom-night-20261210}`); the abort test then ran
  from `/home/austinsr/loom-night-20261210-abort` and left `rounds.jsonl` at its 32 analyzed
  lines. The run also exposed the double `window exit rc=0` line (INT/TERM trap + EXIT trap both
  firing) — see the Friction entry in `RESULTS.md`.
* **A sha that did not exist.** The first version of these two files quoted the kernel source sha
  as `5f24e9b36d7a4906…`; no file in the repo hashes to that. The real values are now quoted
  (above): file `d01823342822dbba…`, kernel body `fa6b5fe6ac98dc6d…`, both recomputed in this
  session. Same class of mistake as the invented investigation ids below — a quote is only a
  receipt if somebody re-read the file.
* **Investigation ids.** An earlier draft of `RESULTS.md` cited investigation ids in a 16-hex
  format (`621b079b…`, `774b0515…`, `e03b46c1…`) that pi-dispatch does not issue — its ids are
  UUIDs, and `GET /api/v1/investigations/<those>` returns "not found". The real, live
  investigation for the `loop-ctrl-par-20261210` commit gap and the `records/compile.json`
  `fused-gfx1151` hash mismatch is **`58e4d8f5-91cd-4548-8b51-97613e1e5dec`** (created via
  `POST /api/v1/investigations` this session; the response body is the receipt). Unverified
  claims were deleted rather than left standing.

## Open items for the next session

1. Run the L2 campaign's `chains/run_matrix.py` for `t1 main nc1 nc2` against this program's
   `compile/ctrlpar-gfx1151.hsaco` and write the campaign's own `records/` entry — the one thing
   that would upgrade the L1 evidence from "byte-identical + cited" to "re-measured".
2. Then repeat the card window with **four rows x 128 tokens** and 32 pairs, so the paired
   distribution is measured rather than inferred.
