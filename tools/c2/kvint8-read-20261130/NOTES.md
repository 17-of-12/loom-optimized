# NOTES — kvint8 read path, what is and isn't verified

Date: 2026-11-30. All work on copies in this directory; `evidence/` untouched.

## Verified (with the evidence)

1. **Census is complete.** Every `f8E4M3` K-vector in the pristine deploy is in exactly the
   4 store kernels or the 8 reader kernels; V dequants and the SWA-ring e4m3 path are
   accounted for and left untouched. The store spec's "11 K-read sites" is corrected to
   8 kernels / 27 extf lines / 20 offset calls / 8 stride constants (SPEC-READ §1).
2. **Patch is exact and fail-closed.** `patch_read.py` requires the store-patched sha
   `da937059…`, applies 71 operations with exact expected counts (any mismatch aborts with a
   named error before writing), and post-checks that no K-extf or `g_kv_offset8` call
   survives in the 8 readers. Selftest 4/4. Output sha `37dd1ea0…` is reproducible.
3. **Compile (proof-level) on both targets.** All 10 kernels (8 readers + 2 store twins)
   compile for gfx1151 **and** gfx1201 from the read-patched program
   (`work/compile-gates.log`, `work/work-compile/g_*gfx1151.log` x10). The new dynamic-origin
   `view.load` of f16 at `[kh, kbl]` passes the compiler's range proofs with the
   `[range(.,0,4)]`/`[range(.,0,3)]` assumes; nothing existing was weakened. A wrong-target
   control (gfx1250) fails, so the compiles are real per-target compiles, not a cache echo.
4. **Store->read round-trip on the gfx1151 emulator.** The patched **store** kernel wrote a
   64-position int8+scale arena (verified bit-exact vs the e4m3 reference at the store stage),
   then the patched **readers** consumed that exact arena:
   - `g_ink_attn_split` (256 splits, 8 tokens, pos_list [0,1,15,16,1023,0,1,7]):
     pm 3312/3312, pl 3312/3312, po 423936/423936 within rtol=atol=1e-4 of the numpy
     reference that does `int8 * f16-block-scale` exactly; single-key tokens are **bit-exact**
     (`l == 1.0`, `po == V` to the last bit); all 1910 inactive split slots remain FILL.
   - `g16_ink_attn_split_listed` (16 splits — the smallest reader, driven with the 36-entry
     span list + 16-slice count buffer): part_ml.m 1944/1944, part_ml.l 1944/1944,
     part_acc 248832/248832 within gate; single-key bit-exact; 47/47 inactive slots FILL.
   The 1e-4 gate is loose only because the kernel uses the fast-math exp in its softmax —
   residual vs the reference is ~1e-6..1e-5 cumulative, while any dequant error shows at
   1e-2..1e0 (proven by the negative controls). Bit-exactness on single-key tokens pins the
   dequant itself: with one key, `po = V` and `l = 1` must hold to the last bit regardless of
   the exp approximation, and they do.
5. **Negative controls bite.**
   - wrong scale block (block 1's scale used for block 0): 78.6% of po beyond gate.
   - e4m3-era interpretation of the same bytes (old reader on new arena): 100% of pm beyond
     gate. (po can't be used for this control — NaN codes from the e4m3 misread mask it out
     for multi-key splits and single-key po is K-independent; pm is NaN-safe and K-dependent.)
   - correct int8 reference: 0.000000 beyond gate.
   A patch that missed a dequant site or used the wrong scale would fail at least one.

## Not verified

- **The flash2 twins and the span/split kernels beyond `split`/`listed` were compile-verified
  only, not probe-driven.** Driving `g_ink_attention_flash2_ts2`/`partial` standalone needs
  the tile/sink/gate buffer contract (and they are the `SUBRANGE/011`-sensitive
  `kernel.subgroup.reduce` class); the span kernels need the 216-byte span layout. The dequant
  blocks inserted there are line-for-line the same pattern as the probe-verified ones (same
  shapes, same scale-load shape, same arithmetic), and all ten compile clean — but "compiles +
  identical pattern" is not "executed".
- **`g_ink_attn_split_span_l1`** has the one structurally different site (the four-way
  4-kblock mid pass). Compile-verified only, for the span-layout reason above.
- **No real silicon.** Everything dynamic ran on the gfx1151 emulator preset
  (`/home/austinsr/strix-emu-gfx1151/run.sh` via `run_bridge.sh`), not on the R9700/Strix
  Halo APU.
- **No mixed-layer check.** SWA-ring layers remain e4m3/1024 while global layers are now
  int8/1088. The program's per-layer kernel selection is untouched, but a full-model run has
  not been exercised (no card, no service restart per boundary).
- **Not deployed, not committed.** `work-read-patched.loom` is a candidate artifact only.

## The three risks a card/APU window must settle

1. **Silicon execution of the new read instructions.** The proofs bound the compiler's memory
   model; the first real-gfx1151 execution of `vector.load` on `view<8x32x4xi8>` /
   `view<8x128xi8>`, the dynamic-origin f16 `view.load`, and `vector.sitofp(vector<4xi8|16xi8>)`
   has not happened on hardware. Expectation: plain lowering (int8 `cvt`), but a silicon-only
   ISA mis-lowering is only catchable on the card — the window should first run
   `check_read.py`'s two probes with the bridge pointed at hardware (same specs, same arena)
   and require the same 100%-within-gate + bit-exact single-key result.
2. **The performance claim is unmeasured.** The entire motivation is that the e4m3 read is the
   depth bottleneck on gfx1151 (`v_cvt_pk_f32_fp8_e32` absent -> bit-manipulated dequant;
   measured 2026-11-30: f16-KV build 9.22 tok/s @127K vs deployed fp8 7.06, at 2x the KV
   bytes). int8 `sitofp`/`mulf` should recover that cost at ~1.06x the bytes — but the
   tok/s number on the patched build exists nowhere yet. The window must bench the
   read-patched build against the deployed fp8 build at matched context length.
3. **The quality claim is unmeasured.** The spec's "improve quality 6.10x" (int8+block scale
   vs e4m3 for K) is an assertion from the store-stage analysis, not a measurement on this
   program. The window must run the eval/perplexity suite (or whatever 6.10x was computed
   from) on the patched build to confirm the quality move before deployment.

Secondary (lower) risks for the same window:
- flash2/span kernels get their first real execution at the same time (item "not verified" 1);
- the mixed ring/global format is a first-run for any SWA+global layer mix.
