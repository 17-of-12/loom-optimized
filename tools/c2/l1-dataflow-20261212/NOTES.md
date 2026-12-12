# l1-dataflow-20261212 — L3: the L1 gate never read the launch graph (dead producers, too-small bindings)

L3, no card, no service, no kernel change. Worktree `gate/l1-dataflow-20261212`
(`/home/austinsr/wt/l1df`). One tool plus its registry and record here; the gate consumer is in
`lean-kernel:scripts/cpu-only-check.sh`; Parts B and C are documents elsewhere in this tree
(§5). Scratch in `work/` (`work/probe.py` is the measurement script whose numbers are quoted
below — the numbers themselves are in `records/`).

## 1. The blind spot this closes

`../c1-wrongout-20261212/records/sentinel-experiment-20261212.json` proves the C1 arm-B program
passed the L1 equivalence gate **12/12 shapes bit-identically** while its producer kernels
`@g_ink_attn_rel_slab` and `@g_ink_attn_rel_slab_log2` had **zero launch sites in any command**
and the readers kept loading a bias slab at offset 65,536 of a 65,536-byte weight view — a
silent out-of-bounds read that answered `17 x 23 -> " User: 23 level: 23"` when served. The L1
gate compares kernels against fixtures; it never read the program's launch graph.
`../c1-fixtures-20261212/records/allocation-check-20261212.json` is also blind to it: it walked
**4,756 views and reported 0 findings** on the same program, because its `view_bytes()` returns
`None` whenever a view's element count is not a literal — which is exactly the
`view<[%tokens]x24x1024xf32>` the reader used.

## 2. What was built, and where it runs

| file | what it is |
|---|---|
| `l1-dataflow-check.py` | the two static checks (DEAD_PRODUCER, BINDING_TOO_SMALL) + a built-in control suite (`--selftest`) |
| `programs.json` | every program the checks are run against, with its sha256 and its **registered verdict** |
| `records/check-l1-dataflow-20261212.json` | the `--all` report the registry is checked against |
| `lean-kernel:scripts/cpu-only-check.sh` | new core section `l1-dataflow` (lean-kernel commit `220ae2b`) — runs `--selftest` then `--all`; when the tool is absent it **skips loudly** (`exit 3` + `SKIP:` marker, never a silent PASS) |
| `lean-kernel:tests/test_l1_dataflow.py` | 6 tests (lean-kernel suite: 112 passed, 46 subtests passed) |

## 3. Check 2 — BINDING_TOO_SMALL (shipped, not deferred)

For every accessor whose buffer can be named — `buffer.view %p[off]` inside a kernel, resolved
through that kernel's **launch sites** (including sites inside `template.apply` blocks, which the
earlier parser missed) — assert `off + extent <= bytes_of(binding)` and print the arithmetic:

```
BINDING_TOO_SMALL kernel @g_ink_attn_split_span_q1:45415 -> blk.5.attn_rel_bias.weight
  kernel @g_ink_attn_split_span_q1 reads %rel_bias[65536] : view<[%tokens]x24x1024xf32>
  (98304 B, up to 805306368 B); llm_advance binds that parameter to
  blk.5.attn_rel_bias.weight, which is 65536 B (65536 + 98304 = 163840 > 65536)
```

Dynamic extents are judged through the scope's own `index.assume` range, using the **minimum**
legal size, so a failure holds at every legal token count — that is the class
`allocation-check.py` refuses to judge. A kernel launched from several commands
(`llm_advance`/`llm_verify`/`llm_dflash_propose`) is judged against the **smallest** buffer it is
ever bound to and reported once: without that rule arm B reported 1,424 findings for 5 defective
views. **Check 2 is shipped**, not deferred.

## 4. Check 1 — DEAD_PRODUCER (and the evidence rule that keeps it honest)

Read-driven: for each region a **launched** kernel reads, look at who writes that region. A
launched kernel writes it → nothing to say. **Only unlaunched kernels write it → fail, naming
both sides.** Nothing writes it → an input buffer (weights, token data), also not this check's
business.

```
DEAD_PRODUCER blk.8.attn_rel_bias.weight
  buffer blk.8.attn_rel_bias.weight[65536, 163840) : view<[%tokens]x24x1024xf32> is read by
  @g_ink_attn_split_swa, but all of its writers -- @g_ink_attn_rel_slab,
  @g_ink_attn_rel_slab_log2 -- have 0 launch sites in any command
```

The reader side is exact (the buffer its launch site binds). An unlaunched kernel has **no**
binding, so its output buffer is attributed by parameter-name convention (`%rel_bias` in the dead
producer and in the reader that kept reading it — the very pairing the C1 notes record). That
inference is only trusted where the read is provably unservable, which is what turns the finding
into a fact rather than a guess; `L1_DATAFLOW_DEAD_EVIDENCE=all` widens it to every read a
launched kernel cannot have had produced, and the measured difference is in the code comment
(`all` mode: arm B 68 findings instead of 44; the default 44 are the subset the file proves).
Every other exported kernel with 0 launch sites — 49 in the deployed program, listed as a known
property by `scripts/kernel-index.sh` — is reported as a **stat**, not a finding: a kernel nobody
launches and nobody reads is dead code, not a defect (the `ORPHAN` control pins that down).

## 5. Proof (both arms), and the control suite

| program | sha256 | result | counts |
|---|---|---|---|
| `tools/c2/c1-fixtures-20261212/programs/base.loom` (the deployed `c8ab834b…`) | `c8ab834bde52a74f…` | **PASS** | `DEAD_PRODUCER 0, BINDING_TOO_SMALL 0` |
| `…/programs/variant-l1.loom` (C1 arm B) | `e47eac5ee9a3c571…` | **FAIL** | `DEAD_PRODUCER 44, BINDING_TOO_SMALL 5` (49 total, 49 shown) |

Parser stats, same run — base: 248 kernel defs, 6 commands, 36 templates, **9,093 launch sites**,
49 unlaunched kernel defs, 962 buffer ids, **117,432 accessors judged** (1,666 unattributed),
445 static / 827 dynamic / 626 unjudged views. Arm B: 250 kernel defs, 51 unlaunched, 447 static /
842 dynamic / 626 unjudged. The two-file delta *is* the C1 defect: 2 kernel defs added, 2 kernel
defs became unlaunched, 2 static + 15 dynamic views added, and 44+5 findings appear where the
deployed program has none.

`--selftest` (8 controls, all `ok`): base PASS · **C1 shape in miniature** FAIL both codes ·
in-bounds-dead-producer PASS (the documented scope limit) · orphan PASS · static overrun FAIL ·
dynamic overrun FAIL · `template.apply` overrun FAIL · correct `template.apply` PASS.

The task text names arm B as `e47e5d45`; the staged file hashes `e47eac5ee9a3…` (verified with
`sha256sum`, and `c1-fixtures-20261212/records/allocation-check-20261212.json` registers the same
hash). Registered as `e47eac5e…`; the prose is a transcription slip, not a second file.

## 6. Parts B and C (the rest of the task)

* **B** — `docs/WALL-TIME-MODEL-20261211.md` gains a dated correction section: global KV priced
  256 GB/s, measured **132.695 GB/s** (kernel `g_ink_attn_split_span_q1` alone 132.75) — 1.93×
  the charged time; SWA term 97.668 GB/s; the expert charge (7,389,326,336 B/step) reads
  314.442 GB/s, above any physical ceiling, so it is over-stated (`account.py:23` flags "no
  cross-session expert dedup (worst case)") and must be priced at 23.5 ms/step or 4.32 GB at
  184 GB/s. Every figure labelled measured vs inferred; source
  `tools/c2/apu-profile-20261212/records/analysis.json` (`497a00a6…`).
  `python3 gate/derive.py --check` → "derive: registries and rendering match the records".
* **C** — `research/EXTERNAL-PRIOR-ART-20261212.md`, 120 lines, every figure with URL + date
  (llama.cpp issue #34242, PRs #32224/#21344, AMD-Ecosystem #84, charlie12345/ROCmFPX,
  llamaperf.com, 1bit.gg), framed against the two open problems and ending with four things to
  try that have not been.

## Friction

* The task text's arm-B hash (`e47e5d45`) does not match the staged file (`e47eac5e`); I had to
  hash the file and cross-read the c1-fixtures record to know which program to register. Cite
  hashes from the registry, not from prose, in future briefs.
* `scripts/kernel-index.sh` and `allocation-check.py` live in other campaigns' directories, so
  "the deployed program" had to be located by reading `gate.json`-adjacent registries; a single
  canonical "deployed program" pointer in this repo would remove that lookup (the lean-kernel
  `docs/34` LEDGER-LIVE pattern is the model).
* The C1 arm's real defect (a slab region nothing launched produces) is provable for only 44 of
  the 68 dead-producer reads the tool can construct; the rest need the previous program as
  context. Saying which program a check may read would be a spec line worth having.
