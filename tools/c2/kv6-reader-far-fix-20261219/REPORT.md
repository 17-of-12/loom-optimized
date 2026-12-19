# Far reader 6-bit addressing/scale fix + L1 rerun — kv6-reader-far-fix-20261219

## What you were asked
Diagnose and fix the 6-bit `g_ink_attention_flash2_far` addressing/scale mismatch
(far2 L1 verdict: blocked), then rerun its L1 here. Acceptance: root cause named with
evidence; a minimal fix (program or oracle) verified; far L1 PASS or a precise remaining
blocker; no edits outside this new dir; no card. Pins were verified, not re-derived:
input program `4dd2db53…` ✓, storage `3c4ec0f6…` (untouched) ✓, generator copy
`3aaf1587…` ✓.

## What you did (commands)
1. Compared the f8 original far body (`work/kernel_body_far_f8.gir`, sha `fbae0110…`,
   extracted from `s52-restore-20261212/programs/patched.loom`) with the pre-fix kv6 body
   (`work/kernel_body_far_prefix.gir`, sha `d37d4269…`, from the pinned program): the f8
   kernel carried the head term in the base (`%kv_off = kv*128`) and loaded a 1-D
   `view<8xf8E4M3>` at row `%c0`; the kv6 patch retyped the view to `view<8x24x4xi8>` and
   indexed the head **row** by `%kv`, while the base kept `kv*96`.
2. Fixed the generator copy (`gen_kv6_apu.py`, sha `9bf8ecaa…`; diff vs base = the three
   fixes below + record metadata; full diff in `logs/` history):
   - **D1** `%kv_off = index.constant 0 : offset` — head lives in the view row only, as in
     the writer's stores and every other kv6 reader (`@g_kv_offset8` has no kv argument;
     ts2/partial/addr-family/q1 all PASS with row-only head).
   - **D2a** K chunk-2 window indices `3(g1+4)+j` → `3g1+j` (the +48 B `la1` view delta
     already supplies group +4; the pre-fix extra +48 B landed a full head-row away).
   - **D2** scalar half-unpack emission order `A0,B0,A1,B1,…` → `A0..A3,B0..B3`
     (the docstring's claimed `[u(8h)..u(8h+7)]`).
3. `python3 gen_kv6_apu.py` → full compile matrix 38/38 rc=0, pairing checker rc=0,
   protected roots bit-identical, compiler determinism probe identical, q1 LDS 4608 B.
   Only `g_ink_attention_flash2_far` changed (953→953 lines; def-level sha diff).
4. `bash drive.sh` — fixtures, self-test, gfx1151 emulator (venus `rocjitsu-venus`; no
   card), doc primary, prefix control, negative controls, old-arm root-cause proof, record.

## What you measured
Artifacts: program `out/llm.int6g16.loom` sha `c787053c9342454d7f90a74fc9ede6383edc1ef13403b6caaf2ee273d0b99eaa`;
far body `kernel_body_far.gir` sha `43788e2f5ae79b32128289b22b46fe1520c8e65ce673db7cfe794e1e2fc28957`;
new hsaco `7667b976e872b0edd674407ad6470e852b2aad34070b192e8c04cae538669f5c`;
old hsaco recompiled from `4dd2db53…` reproduces far2's `c783fd0f…` **exactly** (same
compiler+flags → identical conditions); record `records/l1-reader-far-fixed.json` sha `b06fee89…`.

Resources (same compiler/flags): VGPR 231→185, SGPR 58→52, spills 0→0, LDS 18944→18944.

Fixture identity: all 24 program-independent input files (arena/q/info/tiles/origins/far_*_in
× 3 arms) byte-identical to far2's manifest (seed 20261219); only kernel + spec hsaco-sha differ.

Verdict matrix (tolerance 1e-2 + 1e-3·|ref|, pre-registered, unchanged; emulator rc=0 all arms,
elapsed 2/5/1 s; far_m/far_l within tol, far_end bit-exact, uncovered sentinels bit-exact):

| arm  | doc (primary; must PASS)      | prefix vs NEW kernel (control; must FAIL) | prefix vs OLD measured outputs (root cause; must PASS) |
|------|-------------------------------|-------------------------------------------|--------------------------------------------------------|
| base | PASS, max_abs 7.32e-4         | FAIL, max_abs 34.23                       | PASS, max_abs 9.16e-4                                  |
| deep | PASS, max_abs 0.844           | FAIL, max_abs 2.51e5                      | PASS, max_abs 0.766                                    |
| gate | PASS, max_abs 8.87e-4         | FAIL, max_abs 31.49                       | PASS, max_abs 1.77e-3                                  |

Negative controls: 18/18 `FAIL_AS_DESIGNED` (scb/vplane/group0/page0/head/nibbleswap × 3 arms).
The prefix-vs-new FAIL deltas equal far2's doc-vs-old FAIL deltas — base 34.232453 vs
34.232454, deep 251285.82 vs 251285.60 (1e-6 relative), gate 31.49311637878418 vs
31.49311637878418 (bit-identical) — as required by old≈prefix and new≈doc, and they agree.

## What you conclude
- **Root cause (named, with evidence):** three defects in the far code path, all static and
  all confirmed dynamically — (D1) base head term `kv*96` + view row `%kv` → head `2*kv`
  with slot carry `(2kv)//8`; (D1b) K upper-64 through `la1`(+48) with windows `3(g1+4)+j`
  → head `2kv+1` groups 0–3 dequantized against head-`kv` groups 4–7 scales (far2's
  "residual defect not in any mode" — why head2/head2perm failed); (D2) unpack emission
  order → dim `8l+i` held code `8l+SIGMA[i]`, SIGMA=[0,4,1,5,2,6,3,7], K and V alike.
  The `prefix` oracle mode encodes exactly these and reproduces the OLD kernel's measured
  outputs on 3/3 arms at noise level → **no fourth defect** in the unchanged f8 logic
  (VT store, PV MMA, softmax all clean).
- **Fix verified — claim `tested`** (scope: L1 emulator, gfx1151, this dir's artifacts):
  the fixed kernel matches the documented 6-bit reader contract on all arms; every control
  fails as designed; fixture identity and protected-root bit-identity rule out fixture or
  collateral drift. Side benefit: −46 VGPR, −6 SGPR, occupancy tier 6→8, spills still 0.
- **Equivalence proved:** L1 emulator only. **Unproved:** L2 content-level equivalence,
  real hardware, and the other 12 kernels (untouched by construction — only the far def
  changed, protected roots bit-identical; their L1s were not rerun here).

## What you could not determine
- `occupancy_percent` is not a field in the compile reports (units/limiting only).
- Whether the D1 pattern could exist in a kernel outside this program — checked here:
  `%kv_off`-style base head terms exist only in the far def (grep over the full program);
  but this program's other readers were not re-L1'd as part of this task.

Process note: pre-compaction I extracted the f8 far body to `/tmp/far_orig.gir` as scratch
(against the no-/tmp rule); it is superseded by `work/kernel_body_far_f8.gir` (extracted
with provenance from the named input program); the /tmp copy is stale evidence, ignore it.

## Friction
- Unclear directions: none — the task and its acceptance criteria were precise.
- Surprising defaults: far2's `head2perm` mode was documented as "the kernel's actual
  semantics" but encoded a single-head model; the two-head K read was recorded as a
  "residual defect not in any mode", which forced `blocked` even though the defect set was
  fully characterized. The verdict machinery rewards a complete defect model, not a named
  one. Also `gen_fixture_far.py` hardcodes `compile/far_fixed.hsaco` by name — the
  "fixed" in the filename predates any fix.
- Missing tooling: (1) no def-level diff gate over regenerated programs (I hand-rolled a
  per-def sha diff; a `--expect-only-def-changed` flag on the generator would make the
  blast-radius check a one-liner); (2) `check_pairing_kv6.py` is a dtype-family gate and
  cannot see addressing defects — an addressing-pairing gate (writer store offsets vs
  reader load offsets per head/group) would have caught D1 at generation time.