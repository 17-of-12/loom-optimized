# The 64 GiB pool cap on strix-play: what it is, what set it, and what raising it costs

> **Corrected 2026-12-18:** the paragraph below that attributed 21.406 GiB of pool `cached` to
> drafter state was the retracted reading. That cache was deactivated primary weights left after a
> failed burst, not the in-model MTP head (`docs/POSTMORTEM-DSPARK-POOL-20261202.md` Correction
> sections). The head is ~402 MB on disk (~390 MB in the current Swift package), with embeddings
> and LM head borrowed from the target; measured serving cost is ~0.36 GiB weights + ~0.7-1.7 GiB
> draft region/state. No 21 GiB draft-retention term exists.

Question raised 2026-12-06: we keep writing "64 GiB pool" for a box with 128 GB of unified memory.
Was the cap set because the speculative-decoding head needed memory, and is it costing us capacity?

## What the cap actually is

Five `index.assume` sites in the deployed program, each `range(%pool_arg, 16, 4194304)`:

```
$ grep -c "range(%pool_arg, 16, 4194304)" <deployed llm.loom>
5
$ grep -o "range(%pool_arg, [0-9]*, [0-9]*)" <deployed llm.loom> | sort | uniq -c | sort -rn
      6 range(%pool_arg, 16, 2147483584)
      5 range(%pool_arg, 16, 4194304)
      4 range(%pool_arg, 1, 2147483584)
```

4,194,304 positions x 16,384 B per position = **exactly 64 GiB**. The other ten kernels in the same
program already assume 2,147,483,584 positions (`2^31 - 64`), so the program is not internally
consistent about the bound — five kernels gate registration and ten do not.

## What set it, and what did not

- **Not RAM.** The box has `MemTotal` 130,504,360 kB (121.6 GiB) and 124.5 GiB of GTT; `overcommit_memory`
  is 0, so `CommitLimit` (78 GiB here) is advisory, not binding. The 64 GiB was never a host limit.
- **Not the drafter.** The in-model MTP head is 402 MB on disk (~390 MB in the current Swift
  package), with token embeddings and LM head borrowed from the target. Its measured serving cost
  is **~0.36 GiB of weights plus ~0.7-1.7 GiB of draft region/state** (100K test, 28 GiB pool),
  not a 21 GiB footprint. The previously cited **21.406 GiB** `retained.cached` after the
  2026-12-02 depth-2 4×60K burst was **deactivated primary weights** left cached because the burst
  returned 0 tokens and never reactivated them — the drafter-state attribution was retracted
  (`docs/POSTMORTEM-DSPARK-POOL-20261202.md`, both Correction sections). It is also not the reason
  the 64 GiB cap exists; the cap is the program's `range(%pool_arg, 16, 4194304)` bound.
- **What set it:** the program's own bound was 2^21 positions (32 GiB), authored conservatively. On
  2026-12-03 four 192K sessions were refused at that bound, so the five sites were raised once, to
  2^22 (64 GiB), which fits the shape that needed it. The derivation is in
  `docs/APU-CAPACITY-CEILING-20261203.md`.

So the cap is **1.85x the working shape**: 4 x 191,996 charges 34.57 GiB on a freshly restarted server
(16.55 GiB of that is resident weights), i.e. about 24.6 KiB of pool per KV token, against 16 KiB of
theoretical KV. The box is running the shape it was sized for, with 29 GiB spare.

## What raising it would take, measured today (CPU only, no card time)

The bound is an assumption, not an arithmetic change: replacing `4194304` with `6291456` (96 GiB)
and compiling the three affected kernels under `--target=amdgpu:gfx1151` gives **byte-identical
HSACO**:

| kernel | 64 GiB bound | 96 GiB bound |
|---|---|---|
| `g_ink_attn_split` | `53b98e72a6ebd8cd` | `53b98e72a6ebd8cd` |
| `g_ink_kv_prep_store` | `f1661d93dbe39c99` | `f1661d93dbe39c99` |
| `g_ink_sconv1_dyn_kv_prep_store` | `178666b1275322f2` | `178666b1275322f2` |

That is the same result the 32 -> 64 raise got (135 compile roots, identical code), so the five-site
patch is a known shape of change: patch, compile, run `scripts/arena-geometry-check.py --pairs` and
the L1 chain, then a card window.

## Options

| pool | positions | what fits | cost |
|---|---|---|---|
| 64 GiB (today) | 4,194,304 | 4 x 192K (uses 34.6 GiB), or 8 x 96K | leaves 60 GiB of GTT unused |
| 96 GiB | 6,291,456 | 8 x 192K (uses ~69 GiB), or 4 x 380K | leaves ~28 GiB of GTT for the OS, page cache and the small draft region/state (~1-2 GiB) |
| 112 GiB | 7,340,032 | 4 x 448K | leaves ~12 GiB; the draft head is ~0.4 GiB weights + ~1-2 GiB region/state (no 21 GiB retention), but the 112 GiB bound is beyond what the current shape needs |

The retracted 21 GiB retention is **not** a reason to forbid 112 GiB; the reason to raise only when
needed is shape demand and keeping host/GTT headroom (the current APU d3 4×192K soak recorded
`cached` 0.006-0.051 GiB and committed 40.6/57.0 GiB under the 64 GiB limit).

## Recommendation

Raise to **96 GiB** only when a shape needs it (eight concurrent 192K rows, or four beyond 300K),
not speculatively: the patch is a five-line change with a compile proof already in hand, and the
risk of a larger pool is the host's remaining memory under the live session workload/draft state
(~1-2 GiB), not a 21 GiB draft retention. Until then the honest sentence for the docs is "64 GiB
because the program's bound is 2^22 positions", not "64 GiB because the box has 64 GiB" -- it does
not, and it never did.

**What would make this wrong:** if a future shape's pool `committed`/`cached` or GTT grows past the
host reserve (or a failed burst leaves deactivated weights cached again), a larger pool could
exceed GTT. Measure pool `committed`/`cached` and GTT before and after a burst at both pool sizes;
do not gate on the retracted 21 GiB "drafter state" signature.
