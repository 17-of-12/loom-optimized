# REPORT — Lane W14-C: O3 norm fusion, built on deployed 534f6e73, L1-proved byte-equivalent

Date: 2026-12-16. No card, no service touched (venus only). No git commit (controller commits).

## What I was asked

The next launch-count lever after W4-E's bucket analysis: design and build the safest
highest-count fusion in the O3 norm bucket (W4-E: 252 → 53, −199 launches, ~0.137 ms gap) on
pristine deployed `534f6e73…`, with a fail-closed scripted patcher, compile parity, an
equivalence argument, and a frozen pre-reg for the measurement window.

## What I did (commands, all from `tools/c2/refbase-20261215/w14c-o3-norm/`)

1. **Census** (`census_o3.py` → `census_out.txt`): walked `@llm_verify`'s t=4 band; found 28
   same-visit norm triples with no intervening producer/consumer across plane boundaries:
   4× planes=3 `mix_out` triples (FULL steps 5/11/17/47), 20× shared-weight `ctrl_out` triples
   (SWA steps), 4× per-plane-weight `ctrl_out` triples (FULL steps 23/29/35/41). The remaining
   68 band-reachable q8 launches are singles or cross-boundary (left alone — W5-B/W6 race findings
   make boundary fusions the risky kind).
2. **Patcher** (`mkw14c.py`): 3 new kernel defs (per-plane arithmetic = deployed
   `g_ink_rms_norm_q8` body verbatim; plane via `workgroup.y` + `scf.select`, the W4-B qr_prep
   precedent) + 28 launch-site rewrites. Fail-closed: source pin, band-range assert, exact-site
   anchors with count asserts, weight-name check, post-patch launch-count asserts. Deterministic.
3. **Compile parity** (`bin/compile-all.sh`, `bin/parity.py` → `records/compile-parity.json`):
   136 roots × both arms, same `loom-compile` 0.3.0, amdgpu:gfx1201.
4. **L1 emulator differential** (`mkw14c_base.py`, `gen_w14c_l1.py`, 10 bridge runs via
   `lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh`, `check_w14c_l1.py` →
   `records/l1-equivalence.json`): base-vs-fused byte comparison on edge-covering deterministic
   inputs under the rocjitsu gfx1201 emulator.
5. **Docs**: `EQUIV.md` (claim classes), `WINDOW-PRE-REG.md` (frozen window plan), this report.
   `artifacts.sha256` binds every artifact.

## What I measured

**Artifact**: `casper-deployed.w14c-o3norm.loom`, sha256
`ee46b315eeda944ee7e95fc15e1538b00cb76a51728df4718adfca4e57d1f079`, 84,983 lines, 5,927,114 B
(base `534f6e73…`: 84,701 lines). Launches: `kernel.launch @` 7,863 → 7,807 (−56);
band-reachable q8 152 → 96; base launches 304 → 220 + 28 fused.

**Compile parity** (`records/compile-parity.json`, sha `f1ccedc7…`):

    roots_total 136 | byte_identical 122 | pre_existing_fails_identical 14 | mismatches [] | PARITY-OK

The 14 identical fails are the `SUBRANGE/009` footprint-origin class — including the pristine
`g_ink_rms_norm_q8` root itself (a pre-existing trap, documented in W7-B's base-metrics work;
parity preserved, not introduced). Unrooted whole-file compile fails both sides (mixed entry
categories). New roots: c3/c3w/p3 all status OK, 0 invalid IR ops, **100 % occupancy, 0 spills**
(SGPR 25/32/25 vs base 20 — the plane/weight `scf.select` buffer selects; VGPR 26 unchanged):

    base_q8_assume: sgpr=20 vgpr=26 occ=100% spills=0
    c3: sgpr=25 vgpr=26 occ=100% spills=0
    c3w: sgpr=32 vgpr=26 occ=100% spills=0
    p3: sgpr=25 vgpr=26 occ=100% spills=0

**L1 emulator differential** (`records/l1-equivalence.json`, sha `e3acfecb…`):

    checks=20 fails=0 verdict=IDENTICAL

8 tokens × 576 × 4 f32 × 3 planes; splitmix64 inputs with crafted edge rows (all-zero amax=0/nz
path, 1e-6 f16-subnormal-d edge, single-4096 amax, negative, stream). Base arm = deployed kernel
itself (assume-fixed per sconvt16 NOTES finding-2: `range(idx,0,4)` added to its own assume —
metrics/L1 artifact only, the ship patch never touches the base kernel), launched in both deployed
modes (planes=3/idx=P and planes=1/idx=0). All 20 out+q (codes, f16-rounded d, sum-of-q meta)
comparisons byte-identical across c3, c3w, p3; token-0 edge zeros confirmed in every arm.

**What did not work, with the number that killed it**: the first L1 run MISMATCHed planes 1/2 at
byte 0 (300 fails). Cause: my harness spec passed `(planes=1, idx=P>0)` — violating the kernel's
own `lt(idx, planes)` assume; base-arm outputs were the garbage ones (1e-13 values where 0.0 was
required). The fused arm was correct. Fixed to the deployed `(planes=3, idx=P)` pattern → 0 fails.
The differential gate caught its own harness bug — the negative control has teeth.

## What I conclude

- The O3 safe-subset fusion is **built and L1-proved**: 56 fewer launches per verify call,
  byte-identical outputs under emulation, zero codegen change to any existing kernel, no
  occupancy/spill cost. Claim class: **tested** (L1 emulator, t=8 shape, record e3acfecb…).
- The span effect is small and I say so before any window: −56 launches × ≈0.688 µs
  (W4-E O3 rate) ≈ **−0.039 ms ≈ −0.17 %** of a 23.2 ms span — below the ±2.5 % noise floor and
  below the W8-A 0.995 PASS bar. `WINDOW-PRE-REG.md` is frozen with the 16-adjacent-pair
  protocol, the W8-A decision rule, and this power statement: a span PASS is unlikely even if the
  fusion is perfect; the window's real jobs are the content gate and a no-regression bound.
  Whether to spend the card-hour at all is the controller's call, recorded there.
- Remaining O3 (−143 of the bucket's −199) is the boundary-crossing kind (concat_rms adjacency,
  ctrl_apply interleaving) where W5-B/W6 found races — not attempted here, by design.

## What I could not determine

- End-to-end behaviour of the patched program on the card (no card in this lane): the whole-file
  compile is typechecked (122 roots) but never executed; the window's content gate is the place.
- t ≠ 8 shapes on device: per-token arithmetic is t-invariant by construction, but only t=8 ran
  under emulation.
- Whether the 14 pre-existing SUBRANGE/009 root fails affect any deployment path: the deployed
  service compiles the program through its own pipeline and runs `534f6e73…` today, so the
  standalone-root failure class does not block deployment — but I did not verify the service's
  compile path (no service access in this lane).

## Friction

- **Unclear directions**: the task text's acceptance list ("16 adjacent pairs, 2.5 % noise
  floor") pointed at W8-A/W2A conventions without naming them; recovered from
  `w8a-combined/PLAN.md` §5–§7 and W2A/W4A reports. If lane tasks keep citing protocol fragments
  by shorthand, a one-line pointer to the canonical PLAN would save the archaeology.
- **Surprising defaults**: the pristine `g_ink_rms_norm_q8` root does not compile standalone on
  gfx1201 (SUBRANGE/009) — 14 of 136 roots are in this class, and the kernel this lane fuses is
  among them. The assume-fix convention (sconvt16 NOTES finding-2) is documented only in W7-B's
  mkw7b_base.py docstring; it deserves a line in lean-kernel/AGENTS.md's traps.
- **Missing tooling**: none — the rocjitsu bridge made the L1 receipt cheap (~0.2 s/run), and
  `bin/parity.py` generalized cleanly from W12-B.