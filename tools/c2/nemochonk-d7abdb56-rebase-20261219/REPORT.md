# NemoChonk package rebase 0f0e1e17 -> d7abdb56 — record

**Date:** 2026-12-20 (02:00–02:40 UTC, continuation of the 2026-12-19 campaign day)
**Host:** CPU/local (venus) + strix-play filesystem only. **No** card window, no loom-serve, no
`/home/austinsr/models/Inkling-*`, no GPU-facing MCP execute, no weights re-download.
**Machine-readable identity:** `records/identity.json` (this directory).

## What the rebase is

Upstream `loom-fun/NemoChonk-Nano-95B-A7B-Preview-loom` moved
`0f0e1e17a6775a23f017228aa5f7d59e50ced9f1` -> `d7abdb56b95e6f542b46dfe6c354befefad24495`
(Main #10c (386e74b): "Incident #38 replay-mask fix + restores Main #10/#10b speed & Win mem
fix", lastModified 2026-12-19T20:15:33Z; commit message references `programs 09779afaed38`).
The read-only diff was re-verified at repo level on 2026-12-20: **9 files changed, no renames**;
`model.json`, `model.json.lock`, `llm_config.json`, `config.json` are **byte-identical** between
the revisions (shas in `records/identity.json`). The 9 changed files: 3 card files (README.md,
REPORT.md, info.json — not part of the serving package) + 6 program files (materialized in the
package). All 13 repo files of d7abdb56 are snapshotted under
`upstream/gguf-loom-d7abdb56/` (committed), so every hash below is verifiable from the repo.

## Method (why hardlink-clone, not re-fetch)

The materialized package's checkpoint shards (56.1 GiB) are identical across the two revisions
(same upstream GGUF repo, same shards — verified: model.json.lock byte-identical, and all 4 shard
shas re-hashed on the host equal the lock's origin shas). Re-fetching would download 53 GB for
zero bytes of difference. Instead: `cp -al` clone (hardlinks, zero data copy) + swap of exactly
the 6 changed program files, each `rm` + `cp` (hardlink broken before content changes), so the
0f0e1e17 package cannot be touched through a shared inode.

## Procedure + read-back (pasted)

### 1. Pre-check: 0f0e1e17 package matches the local 0f0e1e17 checkout

strix-play `sha256sum` (before any change): the 6 soon-to-be-changed program files in
`/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17` carry exactly the
0f0e1e17 hashes of the local checkout
(`07cd35c3…/280d3480…/d3e0c5b4…/1d9b0c7c…/edcdcc24…/583ac381…`), and
`model.json` = `5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0` — the same
value `bench/roofline-nemochonk.json` records as `package_model_json_sha256`. The local
checkout is therefore the same program set as the materialized package.

### 2. Fetch the 9 changed d7abdb56 files + 4 identity files from HF raw

Fetched to a gitignored scratch dir on venus, sha256-verified (full list in
`records/identity.json` and in the committed snapshot `upstream/gguf-loom-d7abdb56/`).
Byte-identity check at repo level: `cmp -s` -> model.json / model.json.lock / llm_config.json /
config.json **IDENTICAL**; all 9 changed files **DIFFER** (all 6 program files by content).

### 3. Clone on strix-play

```
$ cp -al $OLD $NEW          # rc=0
$ stat -c "%i %s %n" $OLD/model.json $NEW/model.json
28710690 17305 .../NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17/model.json
28710690 17305 .../NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56/model.json
$ stat -c "%i %s %n" .../UD-Q4_K_XL/*-00001-of-00002.gguf (both packages)
28589285 49524185280   (old and new — hardlinked)
28589287 3858659584    (old and new — hardlinked)
```

### 4. Swap the 6 program files (rm + cp, hardlinks broken)

New-package read-back (sha + inode + link count):

```
e543bef9ebbf9a1eaea56d815994326ea719f5bf19b99c250b09bc620af5952f  program/kernel/nc_gdp_spec.loom
28710708 1 program/kernel/nc_gdp_spec.loom
4d03a03d5deabb3c505acb62da480f55badef4c8f30d6c6b7fb8a08b422ae377  program/kernel/nc_mtp_coupled_gumbel.loom
28710709 1 program/kernel/nc_mtp_coupled_gumbel.loom
5f2bde8f2e5a28c9b64145bf1ad8a9926f6537882e7a74b9ff31c9929d7dbf97  program/kernel/nc_mtp_tree.loom
28710710 1 program/kernel/nc_mtp_tree.loom
1451d684848853ff30f9b00236e9da9a7cb2b9ab7c6eb3525bef210dd6524b88  program/kernel/nc_verify_ops.loom
28710711 1 program/kernel/nc_verify_ops.loom
af9d71a5b0dcd9b7084daa93f494e89af8854bf96a58c0d5b7286728585c6cef  program/shared/motif/sequence/qwen3_8/continuation.loom
28710712 1 program/shared/motif/sequence/qwen3_8/continuation.loom
6026444484dc82af376ea965d757438af3fe114f2ce2e7d8edf3cda8488a2879  program/shared/program/text/qwen3_8/encode.loom
28710713 1 program/shared/program/text/qwen3_8/encode.loom
```

All six equal the HF-fetched d7abdb56 hashes (step 2). New inodes, link count 1.

**0f0e1e17 package after the swap — re-hashed, unchanged:**

```
07cd35c35410a928d3bf5627aebb61646b6f0c255ab2bfa7bff9ffa1655789e0  program/kernel/nc_gdp_spec.loom
280d34808603c50793f3647c9b11ff25503b8c95ba1b35f858b81e09dcbe5539  program/kernel/nc_mtp_coupled_gumbel.loom
d3e0c5b486cf810ad7daaa8ecc8077814c2aba78ba1738b17f8e46d5b80e98ca  program/kernel/nc_mtp_tree.loom
1d9b0c7c89e74c7eecf2bd65706457571de0bbd1444e61dcba4c8a13eecdeb19  program/kernel/nc_verify_ops.loom
edcdcc249f3af6bf62f4ff2d37dff209b57739929d6daa7e6d66c4509c0ec78a  program/shared/motif/sequence/qwen3_8/continuation.loom
583ac381059cc6bd4f00bb326689d4ed32d47c4ccab40fef8fc5c2b7374d3c38  program/shared/program/text/qwen3_8/encode.loom
```

### 5. Full installed-tree diff (all 77 .loom files, both packages)

`diff` of the two full `sha256sum` lists: **exactly 6 pairs differ** — the swapped set.
71 files identical. Top-level `model.json` / `model.json.lock` / `tokenizer.json` in the new
package: `5e47fad1…` / `b2268f4e…` / `1c01b190…` (byte-equal to the 0f0e1e17 package, as
expected for a clone).

### 6. Checkpoint re-hash (all 4 shards of the new package)

```
acaa1922b5c5ec587179a7781ae1d144a985b7929406e9a21c4d59dc0a594c8d  parameter/UD-Q4_K_XL/...-00001-of-00002.gguf
c874ab8b2eac25887ac94889ef1bf966f91945e35f107f020d1f1b84b94ff5c4  parameter/UD-Q4_K_XL/...-00002-of-00002.gguf
6bbdcc3e5c69bc909d19fbd9f7eaaf35096018354398ec723198d932b0b1087b  parameter/mmproj-BF16.gguf
634a6f417421b99bc16e02e1844e55b352406de3adbbd84e4df6fbb536ba69ce  parameter/mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf
```

Each equals the `@checkpoint/...` origin sha in the materialized `model.json.lock` (lock
itself `b2268f4efa04543332a7496dc9e791ef86c65db4578f8a99c4072420173533de`). Inodes
28589285/28589287 (hardlinked, link count 5 across the five NemoChonk packages).

### 7. `programs_sha256` — canonical computation

Tool: `card_lib.programs_sha256`, extracted **verbatim** (ast) from
`skills/loom-benchmark/scripts/card/card_lib.py`, sha256
`6853e9c7a51f8f167ff56e5949c03942bbef70b313b5387f8a7da234ba57cacf` on both hosts;
extracted-function snippet sha256 `867d000ac2f2e81599a8240b5cff8c6fd2e6541d477833c4a93e314165d968be`.

| input | result | evidence |
|---|---|---|
| local 0f0e1e17 checkout (published tree, 79 .loom) | `95ec268597e2466174024b4f1230ff37ba0afa537856e63ebfefcd52f9f8671b` | == 0f0e1e17 card `info.json` value (tool validated end-to-end) |
| scratch 0f0e1e17 checkout + 6 d7abdb56 program files (published tree) | `09779afaed38dacfdfcae49a3e0d0cc873075b643a9616206900961e25b640d1` | **== task-expected value**, == d7abdb56 card `info.json` (all 10 session rows), == upstream commit message ref |
| installed tree, 0f0e1e17 package (strix-play, 77 .loom) | `3661bf9cb66a2827ca71ed0bf6d90dc7dc7820183fd9f77740f27c5612947ad8` | on-disk artifact identity |
| installed tree, d7abdb56 package (strix-play, 77 .loom) | `1670d57afd2761c2ac754095c0e9f3b7a89eaf6f2876a2c77e5915218c9446ea` | on-disk artifact identity |

The installed set is the serving preset's program group only; the card field is over the
published tree (see `records/identity.json`, `programs_sha256.note`).

## Identity verdict

`/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56` is the 0f0e1e17
materialized package with exactly the 6 changed program files replaced by the upstream
d7abdb56 bytes, and nothing else: checkpoint shards, tokenizer, model.json, model.json.lock
byte-preserved (hardlinked), all re-hashed; the 0f0e1e17 package re-verified untouched.

Caveats (recorded, not hidden):

- The materialized `model.json`/`model.json.lock` are loom-fetch artifacts of the **0f0e1e17**
  fetch (the origins url in model.json still names 0f0e1e17; the lock carries the 0f0e1e17 fetch
  provenance). Their content is valid for d7abdb56 because the repo-level `model.json` and
  `model.json.lock` are byte-identical across the two revisions (verified, shas in
  `records/identity.json`). A future `loom-fetch` of d7abdb56 would rewrite them with new
  provenance but the same checkpoint bytes.
- `llm_config.json`/`config.json` are not materialized into the package (loom-fetch serves from
  model.json); the roofline floors come from the committed cfg record
  `nemochonk-0f0e1e17-bucket-20261219/records/roofline-cfg-0f0e1e17.json`, whose source
  (llm_config.json) is byte-identical across the revisions, so the ceiling is unchanged.

## Stale-record note (trap 47b)

**Every number in `tools/c2/nemochonk-0f0e1e17-bucket-20261219/` (profile, buckets, price,
roofline floors applied to that profile, drafting windows) is valid for the 0f0e1e17 artifact
only.** The 6 changed program files include the MTP/spec/verify/continuation/encode programs —
the decode and drafting paths this campaign measures. Before the A5/D1 card window:

1. **A3 re-profile on d7abdb56** (serve the new package, 126K/261K tiers per
   `tools/c2/apu-test-tiers-20261206/NOTES.md` costs) and refresh the bucket/price records for
   the new pin. Do not cite 0f0e1e17 profile numbers as d7abdb56.
2. **D1 ab1 gate re-run**: the 2026-12-19 ab1 Q8_0 gate was **vacuous** (regex matched zero
   Q8_0 tensors; fixed to fail closed — see
   `nemochonk-0f0e1e17-bucket-20261219/records/ab4-cpu-status.json`,
   `zero_tensor_vacuous_gate_fix_2026_12_20`). On the card host, first check the tensor-name
   pattern against the shard's actual Q8_0 tensor list; if it still matches nothing, the
   corrected gate now fails loudly instead of passing.

## Gates

After this commit: `upstream-parity-check.py` (nemochonk) must print CURRENT;
`opt-preflight.sh --package nemochonk` must pass (no STALE refusal); `gen_buckets.py --check`,
`todo-campaign-check.py`, `gate/check.sh` must stay green (the roofline revision move required
the documented `ROOFLINE_REVISIONS` accommodation in `gen_buckets.py` — floors unchanged).
