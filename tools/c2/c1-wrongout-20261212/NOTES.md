# c1-wrongout-20261212 — L2: why does an L1-exact program answer wrong when served?

Root-caused the C1 repaired arm (`e47eac5e`, `programs/variant-l1.loom` in
`c1-fixtures-20261212/`). No card, no service, no deploy. Worktree
`c1/wrongout-20261212`.

## Root cause (named)

The "repair" (merge the slab into the `rel_bias` buffer at offset 65,536) was
applied at **kernel level** and **fixture level**, but **not at command level**.
In the repaired program:

1. **The reader is bound to the 65,536-byte read-only weight.** Every
   hoisted attention kernel now reads the slab from its `rel_bias` argument
   (e.g. `variant-l1.loom:42959-42960` `%cslab_base = 65536`, `42975`
   `view.load %slab_v[...]`), but `@llm_advance` still binds that argument to
   the weight table: `variant-l1.loom:67404`
   `%rbias_0 = command.parameter %weights, "blk.0.attn_rel_bias.weight" :
   view<65536xi8>` (per layer, `blk.N`). At serve time the kernel's slab load
   is an out-of-bounds read past a 65,536-byte weight view into adjacent
   weight bytes — silent, deterministic garbage (weights are one large
   mapping; nothing faults).
2. **The producer never runs.** The two producer kernels are appended at the
   end of the file — `variant-l1.loom:109829` `@g_ink_attn_rel_slab` and
   `:109874` `@g_ink_attn_rel_slab_log2` — with **zero `kernel.launch` sites
   in the whole program** (grep count 0; neither `@llm_advance` (line 67137)
   nor `@llm_verify` (line 86597) launches them). No merged allocation
   exists either (`slab_size`/`%slab` count 0), unlike the 20261210 arm
   (`c1-relbias-20261210/programs/variant.loom:67217-67218` and `86731-86732`
   `%slab = buffer.alloca`, **96 producer launches**, first at `:67567`
   immediately before the first slab-reading split launch).
3. **First slab reader in the decode path**: `variant-l1.loom:67564`
   `scf.if %single {` → `:67571` `kernel.launch @g_ink_attn_split_swa(... %rbias_0 ...)`
   (else branch `:67573` `@g_ink_attn_split_swa_span`). No producer launch
   precedes it — for **every** layer that reads the slab, the producer simply
   does not exist in the command.

So the served configuration differs from what L1 compiled in both directions
the task hypothesised: (b) the program's *served* binding is a 65,536-byte
weight view, not the merged 163,840-byte buffer the kernels expect, and
(c) the `%rel_slab` region is read before — indeed without — any producer
write on the live path. The answer is degenerate because every hoisted
attention kernel (split_swa, split_swa_span, split_span_q1/q2/q4, swa_span)
runs with garbage bias on every token; the flash2 kernels keep the inline
table dot and are unaffected, but the split family covers the decode path.

## Task 1 — model.json binding diff: **absent**

Arm B's package is a `cp -a` of production with **only `program/llm.loom`
replaced**; `stage_c1f.sh` step 3 enforces `diff -rq -x llm.loom -x
model.json.lock` byte-identity and the rehearsal attempt 3 log
(`apu-two-20261212/c1/records/g4c1-handoff3.out:21-22`) carries the read-back:

```
package verified identical to production apart from the program file
arm-B program on box: e47eac5ee9a3c571dbabfddde9b91e0ea3cb9b7dbf338c847780dba5fed735f3
```

model.json (services/variants/presets) has no kernel-launch surface at all —
kernels launch only from command bodies in the `.loom` program — so a
byte-identical model.json cannot be the cause, and the defect is in the
program.

## Task 3 — sentinel experiment (offline, `work/experiment.py`,
`records/sentinel-experiment-20261212.json`)

gfx1151 emulator, shapes q1-short (V2 log2 producer) + swa-short (V1
producer), 6 baseline runs + 6 experiments, all rc=0:

| shape | base re-run | S: sentinel in static `rel_bias.raw` slab | P: sentinel in producer output `slab.raw` | W: rel_bias = 65,536-B table-only (serve binding) |
|---|---|---|---|---|
| q1-short | pm/pl/po EXACT | pm 96 / pl 66 / po 10,881 B differ | **pm/pl/po EXACT** | pm 96 / pl 23 / po 8,210 B differ |
| swa-short | pm/pl/po EXACT | pm 3,063 / pl 3,058 / po 391,963 B differ | **pm/pl/po EXACT** | pm 3,052 / pl 2,919 / po 390,147 B differ |

Read:
- **S diverges** → the kernel genuinely reads the slab region of the buffer
  it is given; the fixture is content-sensitive.
- **P is EXACT** → the attention run **never consumes the producer's output**:
  the producer writes `slab.raw`, the reader reads the separately pre-seeded
  `rel_bias.raw`. Corrupting the producer output (or not running the producer
  at all) cannot change the L1 verdict. **The L1 gate is blind to this class:
  a producer→reader binding that is missing, mis-bound, or writes to the
  wrong allocation passes 12/12 bit-identical.** That is a finding about the
  gate, and it is exactly what the served arm does.
- **W diverges with rc=0, no fault** → bound the way `@llm_advance` binds at
  serve time (65,536-byte weight view), the kernel silently miscomputes —
  the emulator does not fault on the OOB read, so it cannot serve as the
  detector either.

## Task 4 — recommendation

**Close this arm as KNOWN-NOT-SERVABLE with the cause named** (the C0
serve-correctness gate already enforces this mechanically;
`records/serve-correctness-20261212.json` stands). The cause is not numeric
luck — it is the missing command-level wiring listed above.

The next arm must restore, at command level, what the 20261210 arm had:
(a merged allocation of 65,536 + t·24·1024·4 bytes in `@llm_advance` and
`@llm_verify`, (b) the table copied into `[0,65536)` of it, (c) 96 producer
launches (one per layer, after the `qr_prep` step that produces `%r_buf`,
passing the weight as `%table` and the merged buffer as `%rel_bias`), and
(d) the reader bound to the merged buffer — then re-run the full gate stack.
The separate-slab 20261210 design (extra buffer argument) remains the
simpler fallback now that `allocation-check.py` is the ABI gate.

**What the L1 gate must add** (so the next arm cannot pass this way):
1. **Static producer→reader dataflow check on the program** (no emulator
   needed): for every buffer argument that any launched kernel reads at an
   offset beyond its bound size, verify the launch binding resolves to an
   allocation at least that size, and that a producer launch writing that
   allocation precedes the first reading launch in the same command.
   Concretely, fail on: an exported producer `kernel.def` with zero launch
   sites in any command; a kernel reading `buffer.view %arg[off]` where the
   launch binding of `%arg` is smaller than `off + extent`. `allocation-check.py`
   (0 findings on `e47eac5e`) checks launch-ABI/alloc consistency, not this
   dataflow — it is blind to the same class.
2. **Single-process producer→reader handoff in the fixture harness**: run
   producer and attention in one spec/process, with the reader's input file
   *being* the producer's output file, slab region seeded 0x5A before the
   producer run. The current 3-run file wiring (producer → `slab.raw`,
   reader → pre-seeded `rel_bias.raw`) structurally cannot see a binding
   mismatch (experiment P).
3. **Served-binding equivalence**: the spec's buffer sizes/roles for each
   kernel argument must match the program's command bindings (here: fixture
   passed 163,840 B where the command binds `view<65536xi8>`); a size
   mismatch is a gate failure, not a pass.
