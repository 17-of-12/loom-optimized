# swa-lds-staging-20261211 — L3: SWA LDS staging variant, built and gated; residency cliff found

**Verdict (stated first):** the variant is byte-identical and clean on every local gate (L0 compile,
allocation checker 0 findings, no launch-ABI change, L1 exact at 2 shapes). The emulator says the
design as budgeted is a **net loss**: the per-key global-load cut is real (−63.4 %), but 36,864 B of
LDS per workgroup moves the limiting resource from `max_waves` to `amdgpu.lds`, collapsing
residency from 16 subgroups/SIMD to 3 (compile report; the device's 64 KB/CU implies 1 WG/CU).
Simulated deep-shape ticks go 2,050 → 22,539 (×11.0). **A negative emulator result is a complete
answer: the 8-page window is not shipped.** The handoff (`HANDOFF.md`) hands the bench lane a
1-page (4,608 B) rebuild that keeps the dedup gain at base occupancy, with the wall model's own
arithmetic as its prediction.

No card was used. All measurements are local (this box), on the committed program.

## 0. Inputs and provenance

| item | value |
|---|---|
| design | `tools/c2/apu-swastage-20261211/REPORT.md` job 2 (the L3 variant of lever #1) |
| base program | `base.loom`, sha256 `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| provenance check | equals the deployed APU program per `lean-kernel:docs/51-DEPLOYED-KERNEL-INDEX-APU.md` header **and** the local copy `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom` (both read back to the same sha) |
| kernel | `g_ink_attn_split_swa`, index line 42873, 80 launch sites, block [96,1,1] (24 lanes × 3 waves), grid [1,8,64] = `%cS` |
| variant program | `variant.loom`, sha256 `b535c262798a0d326e696f41b452933c56a80ffb9c668aa24d9af9ff46d659e2` |
| patcher | `patch_swa_staging.py` (fail-closed: base sha pin, exact-line anchors, SSA-name collision scan, brace balance, single-loop-body guard) |
| L1 runner | `run_l1.py` (bridge `run_swa_pair.sh` + `gen_swa_inputs.py` from `lean-kernel:scripts/rocjitsu-qual/loom-bridge/`, same grid for both arms) |
| compiled | `base_swa.hsaco` sha256 `fd7f6c3259d175e49c17f2804492838ea59b68931b4450a3fc8804c37b31875b` · `variant_swa.hsaco` sha256 `34cb611d221d978712b98d6f26af5ef807e1d431968a19ed5de9626f80d2e4fc` (target `amdgpu:gfx1151`, `--format=amdgpu-hsaco`) |

## 1. The port (mechanical record)

The flat 29-line key loop (lines 42907–42936 of `base.loom`) is replaced by a page loop:

- **LDS layout** (one workgroup buffer, 36,864 B): K page `[pos][lane][4×f16]` 16,384 B ·
  V page 16,384 B · row-bias page `[pos][lane]` f32 4,096 B. 8 page slots per buffer (depth 8),
  slot = `pg % 8` (`%cRING`).
- **Structure**: outer `%pg` loop carries `(m, l, acc)`; wave 0 stages page `pg` into its slot
  (K/V as 32-bit pairs, row-bias scalar); barrier; inner `%i` loop reads K/V/bias from LDS and
  runs the **fp text verbatim** (the 576 B/key path becomes 576 B/key of LDS traffic); barrier;
  next page.
- **Loop bound**: 127/128 = 8 pages at the deep shape; partial pages at the near shape
  (n_keys=11 → pages of 6+5; the staging loop copies only the live keys via the existing `%nk`
  guard, the consume loop skips via `%k<%nk` as before).
- Two compile-side fixes were needed and are in the patcher:
  1. the loop-IV page index needed `index.assume %pg [range(%pg, 0, 7)]` — **the hi of a `range`
     is INCLUSIVE in this IR** (verified against the file's own idioms: `%sp` `[0, 63]`,
     `%db` `[0, 1023]`);
  2. the 8-page slot index needed a `mul + rem` pair with an explicit 0..7 proof.
- fp semantics: the fp16 K/V round-trip through LDS is a no-op (f16 storage of f16 values);
  the row-bias f32 staging is bit-identical. No softcap/clip text was touched.

## 2. Local gates (all pass)

| gate | base | variant |
|---|---|---|
| `loom-compile --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split_swa` | OK, 9.2 KB | OK, 9.2 KB |
| resources (compile report) | SGPR/VGPR 35/56, LDS 0 B, resident 16 subgroups/SIMD (100 %, `max_waves`) | SGPR/VGPR 36/60, LDS **36,864 B**, resident **3 subgroups/SIMD (18 %, `amdgpu.lds`)** |
| `allocation-check.py` (standalone) | PASS, 0 findings, 326 allocas | PASS, **0 findings**, 327 allocas (+1 workgroup buffer), 4,742 views (+3) |
| `allocation-check.py --compare base variant` | — | PASS, 0 findings; `command_parameters` 3,093 / launch sites 9,057 **identical** → launch ABI unchanged (the C1 wedge guard: this class of change is the one that wedged the card; the guard passes) |

**The residency cliff (the finding).** The compile report's tier ladder for the variant:
`tier 3 (current) → tier 4 requires ≤ 25,600 B (reduce by 11,264) → next-worse cliff at 43,009 B`.
The base kernel lives at the `max_waves` limit (16 WGs/CU, 0 B LDS). Any staging budget above
25,600 B lands the kernel in the LDS-limited tier ladder, and the device's 64 KB/CU
(emulator `DEVICE: lds_kb=64`; the compile preset's 131,072 B pool is a 2-CU domain) gives
`floor(65,536 / 36,864) = 1` WG/CU on the card. The budget was chosen to fill "the 36,864 B
ceiling established by the gdn window" — a ceiling, not a target. The shipped S52 `span_l1` win
used **4,096 B** with residency unchanged at 16 both arms. This design should have been budgeted
by the cliff, not the ceiling. (Note: 8 page slots are also unnecessary — the loop is barrier
serialized, so depth 1 never aliases; the extra 32,256 B buys nothing in this structure.)

## 3. L1 correctness (byte-identity, gfx1151 bridge)

Same grid for both arms (`[1,8,64]` = this program's `%cS`), block `[96,1,1]`, inputs from
`gen_swa_inputs.py` (splitmix64, deterministic manifest per shape):

| shape | pos | n_keys | s_eff | pages | pm | pl | po |
|---|---|---|---|---|---|---|---|
| near | 10 | 11 | 2 | 6+5 (partial) | byte-identical | byte-identical | byte-identical |
| deep | 1023 | 1024 | 64 | 8×8 (full) | byte-identical | byte-identical | byte-identical |

sha256 of all six outputs and the input manifests: `records/l1-near.json`, `records/l1-deep.json`.
The near shape exercises the partial-page staging guard; the deep shape exercises the slot-ring
wrap at full depth.

## 4. Emulator (gfx1151 preset; the axis that prices the window)

Per-dispatch instruction mix, deep shape (64 live sp × 16 keys per WG × 3 waves):

| family | base | variant | Δ |
|---|---|---|---|
| `global_load_b128` | 105,984 | 40,448 | **−62.3 %** |
| `global_load_b64` | 49,152 | 16,384 | **−66.7 %** |
| total global loads (loop) | 155,136 | 56,832 | **−63.4 %** |
| global family (all loads) | 159,104 | 68,992 | −56.6 % |
| LDS family | 0 | 196,608 | new |
| wave_instructions | 3,059,712 | 3,309,056 | +8.2 % |
| control | 212,368 | 264,848 | +24.7 % |
| scalar / vector ALU | 864,512 / 1,353,216 | 606,080 / 1,443,840 | −30.0 % / +6.7 % |

The design goal landed: each key's K/V/bias is fetched once per workgroup instead of three times.

Simulated tick span (same tick model, both arms; device 16 CUs, 1 SIMD/CU, 64 KB LDS):

| | base | variant | ratio |
|---|---|---|---|
| simulated ticks (deep) | 2,050 | 22,539 | **×11.0** |
| per-WG span (mean) | 1,025 | 2,049 | ×2.00 |
| concurrent WGs (derived) | 256 (16/CU) | 46.5 (~3/CU) | ÷5.5 |

Reading: the dedup is real, and it is exactly the designed −2/3 of the loop's global requests.
The cost is twofold: (i) per-WG, wave-0 staging puts the WG's memory path on one wave, doubling
the per-WG span in the model; (ii) per-CU, 3–16× fewer concurrent workgroups (the tick model
uses the compile report's 3/CU; the device's 64 KB says 1). `AP` §3's in-flight-line argument:
base runs at 44 GB/s with 2–9 in-flight lines per CU; at 1–3 WGs/CU the per-CU supply is
comparable *only* if each remaining wave keeps its full outstanding count, which the barrier
structure does not guarantee across the page handoff.

Caveat, stated: tick span is **refuted as an absolute cost measure** on this part
(`WALL-TIME-MODEL-20261211` §4.6: 1 tick for up to 5.4 M instructions; a dead WG priced at 3.28
ticks). The ×11 is therefore an **upper bound on the per-kernel ratio**, not a card prediction.
The residency collapse itself is hardware-derived (compile report + device LDS size), not a model
output.

## 5. Prediction for the card (for the record)

Pre-registered context: `WALL-TIME-MODEL-20261211` §6 predicted the *lever* (LDS staging of the
remaining attention kernels) at **−3.1 % wall at 127K-class, −1.3 % at 192K-class, interval
[−5.7 %, −1.1 %]**, with falsifiers F1–F4. That arithmetic presumes the S52 mechanism transfers at
**unchanged residency** (S52 moved 3 duplicate KV fetches → 1 at 4,096 B, resident 16 both arms).

**For the built 8-page / 36,864 B design — my prediction: FAIL, strongly positive.**

- split_swa per-kernel device time: **×2 … ×11**, point ×11 (the tick model's per-kernel ratio as
  the pessimistic bound; the lower bound is the per-WG span doubling at held DRAM supply).
  4,314 µs/step → 8.6 … 47.5 ms/step.
- Row @192K (143.4–189.3 ms/tok, S52 shape): paired median **+2.3 % … +30 %**, point ≈ +23–30 %
  (the tick-ratio kernel delta of ≈ 43 ms/step against the two row bases). Direction: regression,
  not the predicted −1.3 %.
- Falsifier status: this outcome is outside every pre-registered F1–F4 in a *named* new way —
  **F5 (new): the window budget violated the residency precondition.** The S52 transfer requires a
  staging budget at or below the LDS cliff for this kernel's workgroup shape (≤ 9,216 B keeps
  ≥ 7 WGs/CU; ≤ 4,608 B keeps the 16-WG base tier on the 64 KB/CU device). 36,864 B moved the
  limiting resource from `max_waves` to `amdgpu.lds`, which is outside the wall model's stated
  regime for this lever. If a 192K window were run on this build and read anywhere in
  [+2.3 %, +30 %] with the split_swa HAL-dispatch line at +100 … +1000 %, F5 is confirmed and
  the 36,864 B budget is retired for this kernel family.

**For the 1-page / 4,608 B rebuild (the handoff candidate): the wall model's original arithmetic
applies** — residency preserved (floor(65,536/4,608) = 14 WGs/CU vs base 16; the compile report
lists the variant's VGPR tier still at 16), same dedup gain (−63.4 % of the loop's global loads,
page depth is inert in this barrier-serialized structure), same fp text. Prediction: point
**−3.1 % @127K / −1.3 % @192K, interval [−5.7 %, −1.1 %]**, F1–F4 as pre-registered, plus the
bar caveat from the wall model itself: at the 2.5 % bar a 192K-shape window does not pass on this
arithmetic (max −2.16 %); measure at 127K-class or pre-register a lower bar.

## 6. Disposition

- **Do not ship the 8-page window.** The negative emulator answer is complete: the design's own
  budget destroys the lever's precondition, and the residency fact is hardware-derived, not
  model-derived.
- **Handoff:** `HANDOFF.md` — the 1-page rebuild (exact patcher delta), the gate sequence
  (all local, ~20 min), and the window spec with the prediction above. The bench lane decides
  the shape (127K-class recommended by the bar arithmetic) and runs it.
- The 8-page build stays committed as the negative record: it is the datum that prices the
  residency cliff for this kernel family (F5), which no prior record had.

## Friction

- The dispatch budget line ("against the 36,864 B LDS ceiling established by the gdn window, 8
  pages deep") read like a constraint to fill, and filling it produced the cliff. A budget line
  that names the *limiting resource to preserve* (residency ≥ 16 WGs/CU) instead of a byte
  ceiling would have prevented it; the S52 precedent (4,096 B, residency unchanged) was the
  available reference and was not cited in the dispatch.
- `range(x, lo, hi)` inclusivity is not documented anywhere I found; the patcher now encodes it
  as a comment. Cost: one compile round-trip (~3 min).
- The tick model's device (16 CUs × 1 SIMD × 64 KB LDS) disagrees with the compile preset's
  occupancy domain (131,072 B) by a factor of 2 on the LDS pool; the two instruments therefore
  give different residency numbers for the same kernel (1 vs 3 WGs per CU). Both are recorded;
  the device figure is the one to trust for the card.
