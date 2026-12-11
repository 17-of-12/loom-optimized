# deadcode-20261211 — REPORT (L3: retire the dead kernel surface)

**Verdict: all 49 dead defs are deletable. The variant is proven
bit-identical on the live set at source, product-bytecode, and ISA level.
No card window was needed.**

Base: APU program `c8ab834b…e8d6e3` (8,017,381 B, 110,226 lines).
Variant: `variant/llm.deadcode.loom`, `20a077179ee724d93ac6ddaa325b0c8a5a6447ed5a7e1fc8151c9468e759dced`
(7,528,557 B, 101,447 lines) — read-back:

```
$ sha256sum base/llm.base.loom variant/llm.deadcode.loom
c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3  base/llm.base.loom
20a077179ee724d93ac6ddaa325b0c8a5a6447ed5a7e1fc8151c9468e759dced  variant/llm.deadcode.loom
```

## 1. Census — independently re-confirmed

`work/census-reconfirmed.json`: **248 kernel.def, 9,093 launch sites, 199
distinct launched, 49 dead, 14 of them MoE** — exact match with the
c2-route-20261210 record. (My first regex counted only the bracket form of
the launch and missed 3 paren-form sites inside the spec-decode command; the
corrected census matches name-for-name.)

## 2. Classification — 49/49 retired by design, 0 findings

`records/classification.json` (49 rows, each with its live replacement and the
replacement's site counts in this program).

- **Category 1 — retired by design: all 49.** Every dead def has a named live
  replacement in the same program (e.g. `g_moe_route*` → `g_ink_moe_topk`
  144 sites; `g_ink_sconv_*_c1024` → the c2304 family; `g_moe_combine*` →
  `g_ink_moe_combine_sconv_*_add_*`; the dspark `g_dsp_*`/`g_head_*` dead
  names → the live dspark chain). All 49 replacement names were verified to
  be live defs in the base (script-checked, none is itself dead).
- **Category 2 — orphaned by a patch in this repo: 0.** The dead set of the
  APU program is **exactly** the dead set of the upstream reference snapshot
  `a0c2d09a` (2026-12-06), verified name-for-name, so no lane here (apu-rebase
  half2, arm B deploy, d3 draft deck) orphaned anything — they all preserved
  the live set. The orphaning happened in upstream Inkling development; the
  card program (older, different lineage, 2026-11-28) still launched 20 of
  the 49 at that date.
- **Category 3 — census-blind: 0 (no finding).** No template selection, no
  indirect launch, no func/config references: zero word-boundary references
  to any dead name outside its own def block (the one substring hit is a
  comment naming the live `g_dsp_markov_out_q8`), and none of the 49 is a
  template or target-scoped twin.

## 3. Proof of correctness

| check | result |
|---|---|
| `loom-kernel-diff.py` base vs variant `--json` | shared 230 / only-A 49 / only-B 0; **all 230 shared bodies byte-identical**; only-A = exactly the 49 classified names |
| launch census on variant | 9,093 sites / 199 distinct, per-kernel counts identical |
| def inventory on variant | 199 kernel + 29 func + 2 config + 36 template (templates untouched) |
| `loom-link` product build, 6 command roots, both targets | rc=0 ×4 (base & variant × gfx1151 & gfx1201) |
| `--print-plan` symbol sets | 265 = 265, identical |
| **`--strip-debug` .loombc, per target** | **byte-identical** (2,357,322 B gfx1151; 2,358,176 B gfx1201) |
| ISA matrix: 199 live roots × 2 targets × 2 programs (796 compiles) | **600/600 rc-0 pairs bit-identical (hsaco sha256)**; 0 mismatches; the 98 pairs that fail standalone fail identically in both programs (196/196 diagnostics identical after path:line normalization) |
| dead-root matrix: 49 dead names as roots | base compiles 35/49 (gfx1151), 34/49 (gfx1201); **variant compiles 0/49 on both** |
| artifact token check | 0/49 dead names present as exact tokens in the stripped product (12 raw substring hits are prefix overlaps with live names, e.g. `g_ink_mix` ⊂ `g_ink_mix2`) |

Standalone compile failures are constraint proofs that need command-level
range context or a target match (`SUBRANGE/009`, `TARGET/005`, `TARGET/052`,
`AMDGPU/023`); they are properties of standalone compilation, not of the
deletion — base and variant fail identically. Concretely: the 9 `target(@rdna4)`
GEMM twins fail on gfx1151 and the 9 `target(@rdna3)` GEMMs fail on gfx1201
by scoping (`TARGET/052`), plus unscoped roots that need command-level ranges
(incl. `g_gemm_bf16_store_m128_n64`, `AMDGPU/023` fragment layout).

## 4. What the deletion buys

| measure | base | variant |
|---|---|---|
| program text | 8,017,381 B | 7,528,557 B (**−488,824 B, −6.10%**) |
| lines | 110,226 | 101,447 (−8,779) |
| kernel defs | 248 | 199 (−49) |
| loom-link product build (gfx1151 / gfx1201) | 0.38 s / 0.40 s | 0.38 s / 0.41 s — no measurable change |
| product materialization (print-plan symbols) | 265 | 265 — unchanged |
| stripped .loombc | — | byte-identical — unchanged |
| ISA-level materialization surface (dead roots compilable on demand) | 35/49 on gfx1151, 34/49 on gfx1201 | **0/49 on both** |

Two honest caveats:

1. **The product build already DCEs the dead defs.** `loom-link` materializes
   only the symbol set reachable from the 6 command roots (265 symbols), so
   the served bytecode was never carrying the 49 — the stripped artifacts
   prove it byte-for-byte. What the deletion buys is the **text**: 489 KB of
   program source (parse time, review surface, and the standing risk that a
   future patch re-wires a call site back to a dead kernel that has no
   replacement), plus the on-demand compilation surface (a root request for
   any of the 49 now fails instead of compiling 35–38 of them).
2. **Compile time is not a lever at this scale.** Whole-program link is
   ~0.4 s either way; the 489 KB is 6% of the text, and the fleet's real
   compile cost (per-kernel codegen at serve time) is unchanged because the
   live set is bit-identical.

## 5. Risk statement

Residual risk is **low**. The only way this deletion could break a live path
is a launch the census cannot see; the program's IR has exactly one launch
spelling (static `kernel.launch @name`), there is no indirect/dynamic launch
mechanism, no template or config routes to a dead name, and the product
build's symbol plan is unchanged. The deployment step (replacing the served
program) is deliberately **not** part of this lane — it needs a card window
(stop, serve, measure, restore, verify, one `loom-serve` per device) and
should be taken only when a window is available, after which the live
2K/12K probes from `tools/c2/apu-test-tiers-20261206` apply as usual.

## Artifacts (read-back)

```
$ ls -la records/
total 24452
drwxrwxr-x 2 austinsr austinsr     4096 Dec 11 02:04 .
drwxrwxr-x 6 austinsr austinsr     4096 Dec 11 02:05 ..
-rw-rw-r-- 1 austinsr austinsr        0 Dec 11 01:54 base.gfx1151.link.err
-rw-rw-r-- 1 austinsr austinsr   3796218 Dec 11 01:54 base.gfx1151.loombc
-rw-rw-r-- 1 austinsr austinsr   2357322 Dec 11 01:55 base.gfx1151.strip.loombc
-rw-rw-r-- 1 austinsr austinsr        0 Dec 11 01:54 base.gfx1201.link.err
-rw-rw-r-- 1 austinsr austinsr   3797817 Dec 11 01:54 base.gfx1201.loombc
-rw-rw-r-- 1 austinsr austinsr   2358176 Dec 11 02:03 base.gfx1201.strip.loombc
-rw-rw-r-- 1 austinsr austinsr    28269 Dec 11 01:55 base.plan.txt
-rw-rw-r-- 1 austinsr austinsr    12831 Dec 11 01:44 classification.json
-rw-rw-r-- 1 austinsr austinsr        0 Dec 11 02:03 deadcode.gfx1151.link.err
-rw-rw-r-- 1 austinsr austinsr   3796225 Dec 11 02:03 deadcode.gfx1151.loombc
-rw-rw-r-- 1 austinsr austinsr   2357322 Dec 11 02:03 deadcode.gfx1151.strip.loombc
-rw-rw-r-- 1 austinsr austinsr        0 Dec 11 02:03 deadcode.gfx1201.link.err
-rw-rw-r-- 1 austinsr austinsr   3797824 Dec 11 02:03 deadcode.gfx1201.loombc
-rw-rw-r-- 1 austinsr austinsr   2358176 Dec 11 02:03 deadcode.gfx1201.strip.loombc
-rw-rw-r-- 1 austinsr austinsr    30124 Dec 11 01:55 deadcode.plan.txt
-rw-rw-r-- 1 austinsr austinsr     5872 Dec 11 02:04 deletion.json
-rw-rw-r-- 1 austinsr austinsr   248520 Dec 11 02:04 isa-matrix.json
-rw-rw-r-- 1 austinsr austinsr    59794 Dec 11 02:04 verification.json
```

## Friction

- **Block shape is a trap.** `kernel.def … {` … `} launch(…)` … `}` — the
  mid-block `} launch(` line looks like a def's end to any naive
  "first column-0 brace" parser. A wrong detector orphans whole kernel
  bodies and still passes a launch-census check (bodies contain no launch of
  their own owner). The line-count magnitude check is the only thing that
  caught it; the deletion script now asserts the two-part shape explicitly.
- **`sed -n 'Ap;Bp'` prints in file order, not address order** — burned me
  once while cross-checking line numbers; use `sed -n 'Np'` per line.
- **`loom-link` works fine on this program** (command roots + target-scoped
  `kernel.def target(@rdna4)` twins), contradicting the older C2 finding
  that `loom-link` is unusable on programs with target-scoped symbols; that
  finding was about check cases. Worth a doc erratum.
- The APU program's command root names differ from the splitctx lane's base
  (`@llm_prep_q8_0g_q4_0s` vs `@llm_prep_q8_0_q4_0`, plus a 6th
  `@llm_prep_f32e_bf16c`) — a per-lane copy-paste of the root list will
  silently fail with SYMBOL/017.
