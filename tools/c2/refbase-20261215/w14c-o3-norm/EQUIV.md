# EQUIV — Lane W14-C (O3 norm fusion): what equivalence is proved, and what is not

Date: 2026-12-16. No card, no service touched. All artifacts under this directory.

## 1. What the patch does (mechanism)

Built on pristine `534f6e73…` (= the W8-A combined artifact, sha
`534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, the deployed program).
Nothing else in the lineage was touched.

Three new kernel defs, inserted after `g_ink_rms_norm_q8` (patched file lines 19315/19426/19539):

| kernel | replaces | triples | launch signature |
|---|---|---:|---|
| `g_ink_rms_norm_q8_c3`  | same-visit ctrl_out0/1/2 triples, SWA steps (shared weight `an_N`)   | 20 | `(t, 3, x0, x1, x2, w, o0, o1, o2, q0, q1, q2)` |
| `g_ink_rms_norm_q8_c3w` | same-visit ctrl_out0/1/2 triples, FULL steps 23/29/35/41 (per-plane weights `aqn/akn/avn_N`) | 4 | `(t, 3, x0, x1, x2, w0, w1, w2, o0..o2, q0..q2)` |
| `g_ink_rms_norm_q8_p3`  | planes=3 `mix_out` triples, FULL steps 5/11/17/47                    | 4  | `(t, 3, mix, w0, w1, w2, o0..o2, q0..q2)` |

Each fused kernel: grid `(t, 3, 1)`, workgroup 256, `workgroup.y` selects the plane through an
`scf.select` chain (the W4-B qr_prep precedent); the per-plane arithmetic is the deployed
`g_ink_rms_norm_q8` body **verbatim** (p3 keeps the original 4D `[%pl]x[%tokens]x576x4` view and
`[%pi, %tok, %ch, %c0]` loads; c3/c3w use the 3D per-buffer view). The 220 single base launches,
the whole `@llm_advance` path and every other kernel are untouched.

Net launch effect (whole file): `kernel.launch @` 7,863 → 7,807 (−56); band-reachable
`g_ink_rms_norm_q8` (census, t=4/spans=1) 152 → 96. Base launches 304 → 220, fused 28.

## 2. Static receipts (venus, SDK 0.3.0)

- **Patcher** `mkw14c.py`: fail-closed — source pin assert, verify-band range assert
  `[67710, 82735]` (15,026 lines), exact-site anchors (every triple matched by its full 3-line
  launch pattern, count asserted), weight-name check per group, post-patch launch-count asserts.
  Deterministic: re-run reproduces sha `ee46b315eeda944ee7e95fc15e1538b00cb76a51728df4718adfca4e57d1f079`
  (84,983 lines, 5,927,114 B).
- **Compile parity** (`bin/compile-all.sh`, `bin/parity.py`, both arms same tool
  `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`, target amdgpu:gfx1201):
  - 122/122 roots that compile on the base compile on the patched file with **byte-identical hsaco**
    (sha256 set comparison, `LC_ALL=C comm` both directions).
  - 14 pre-existing compile fails fail **identically** on both sides (class: `SUBRANGE/009`
    footprint-origin — includes the pristine `g_ink_rms_norm_q8` root itself; parity preserved,
    not introduced).
  - 3 new roots compile clean: status OK, 0 invalid IR ops.
  - Export-set relation exact: patched = base ∪ {c3, c3w, p3} (comm 0 extra / 0 missing).
- **New-kernel resources** (compile reports `build/new/*.report.json`):

  | kernel | SGPR | VGPR | occupancy | spills | limit |
  |---|---:|---:|---:|---:|---|
  | base (assume-fixed, L1 arm) | 20 | 26 | 100 % | 0 | max_waves |
  | c3  | 25 | 26 | 100 % | 0 | max_waves |
  | c3w | 32 | 26 | 100 % | 0 | max_waves |
  | p3  | 25 | 26 | 100 % | 0 | max_waves |

## 3. L1 emulator differential — **tested**, byte-identical

Instrument: rocjitsu gfx1201 emulator on venus (build `021b351d…`, preset `gfx1201_r9700`,
`lean-kernel/scripts/rocjitsu-qual/loom-bridge/`), 9+1 bridge runs, ~0.2 s each.

- Inputs (`gen_w14c_l1.py`): 8 tokens × 576 × 4 f32 per plane × 3 planes, splitmix64 streams,
  per-plane seeds; crafted edge rows — t0 all-zero (amax=0 → d=0 → NaN path, q nz-forced),
  t1 1e-6-scale (f16-subnormal `d` rounding edge), t2 single 4096.0 amax, t3 negative,
  t4-7 stream [-2,2). Weights: shared `ws` + per-plane `w0/w1/w2`.
- Base arm: the deployed `g_ink_rms_norm_q8` itself, extracted text-exact by `mkw14c_base.py`
  with the sconvt16 NOTES finding-2 convention — `range(%idx_arg, 0, 4)` added to the kernel's own
  `lt(idx, planes)` assume (the call-site contract; the pristine root fails SUBRANGE/009 exactly
  here). **Not a ship artifact** — the shipped patch never touches the base kernel.
  Launched in both deployed modes: `(t, 3, idx=P, mix_out, w_P, …)` (the 12 `@llm_advance`
  sites' pattern) and `(t, 1, 0, x0, ws, …)` (the 208-site verify pattern).
- Fused arms: c3 / c3w / p3 hsacOs from the patched program.
- Gate (`check_w14c_l1.py`): 20/20 checks byte-identical — out (f32) and q (i32 codes + f16-rounded
  `d` and sum-of-q meta) for all 3 planes, scenarios A (shared weight) and B (per-plane weights),
  plus single-mode plane-0 cross-check; liveness (no untouched 0xA5 region); token-0 edge
  (codes all zero, d=0, sum_q=0 in every arm).
- Record: `records/l1-equivalence.json`, sha256
  `e3acfecbeb575960e3e4c3841769c10c2df01d3ba7d71cf45d0239c03d8ec1a8`, verdict IDENTICAL, 0 fails.

**The gate has teeth**: the first run MISMATCHed planes 1/2 at byte 0. Cause: the harness spec
passed `(planes=1, idx=P>0)`, violating the kernel's own `lt(idx, planes)` assume — a harness bug,
not a kernel bug (fused outputs were the correct ones). Fixed to the deployed `(planes=3, idx=P)`
pattern; re-run → IDENTICAL. A plane mix-up in the `scf.select` chain would have failed this gate
loudly; it did not.

## 4. Claim classes and what remains unproven

| claim | class | scope |
|---|---|---|
| fused output == base output, byte-exact | **tested** (L1 emulator) | t=8, 3 planes, both weight scenarios, edge rows above; record e3acfecb… |
| no existing kernel's codegen changed | **tested** | 122/122 root hsacOs byte-identical under one tool |
| patched program compiles | **tested** | 122 roots OK + 3 new OK; 14 pre-existing fails unchanged |
| whole-program behaviour on the card | **not_attempted** | no card/window in this lane |
| t ≠ 8 shapes on device | **unsupported** | arithmetic is per-token; L1 ran t=8 only |
| logprob-level equivalence | **unsupported** | service computes no logprobs (W8-A precedent) |

The window (WINDOW-PRE-REG.md) is the place where the content gate (t=1/2/4 completions) and the
span measurement would run; until then the end-to-end claim stays at the L1 level above.