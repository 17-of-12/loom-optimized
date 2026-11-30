# NOTES — int8 + per-32-element block-scale KV store (2026-11-29)

Companion to `SPEC.md` (the patch specification + arithmetic) for
`evidence/programs/llm.v0.1.2-deployed.loom` (sha256 `113c95b7…238224`).
No deployment, no card, no ssh: everything below ran on the local NFS tree + the
rocjitsu gfx1201 emulator.

## What I found

1. **The answer to "can the store kernel be built and verified under the emulator
   without the card?" is YES — and it was done.** The full 5,849,037 B program compiles
   with a single-kernel `--root=@g_ink_kv_prep_store` under the deployed loom-0.3.0
   toolchain (no TARGET/005 trap on this path — that trap bit the *bridge harness build*,
   which is prebuilt and reused here), and the patched kernel executes correctly on the
   emulator: **K codes 100.0000% exact, K scales 100.0000% bit-exact, V byte-identical**
   (SPEC §5). The old e4m3 path also reproduces at 100.0000% on the same harness, so the
   harness itself is a trustworthy control.

2. **The quantizer is `g_quant_q8`'s arithmetic, already deployed** (lines 708–740):
   `d = amax/127`, `q = round(x/d)`, zero-group guard. The store patch reuses its exact
   op set (`absf`, `reduce<maxnumf>`, `divf`, `fptrunc`, `roundf`, `select`, `fptosi`), so
   no new language construct was needed — every form in the patch has a deployed-program
   precedent (xi8 vector store: line 42215; f16 view: line 201; 2-D static views throughout).

3. **`vector.roundf` in this toolchain is half-away-from-zero, not RNE** — measured, not
   assumed. The crafted tie block (amax = 127, d16 = 1.0) returned `0.5→1, 1.5→2,
   2.5→3, -0.5→-1, -2.5→-3, 63.5→64` from the device; a numpy `np.rint` (RNE) reference
   mismatches exactly those 8 codes out of 8,192 (99.9023% → 100.0000% once the mode is
   fixed). Any card-window reference implementation must use the measured mode, or it will
   "fail" on ties.

4. **`vector.fptosi` saturates on the underflow corner** (d16 = 0 ⇒ k/0 = ±inf):
   `+inf → 0xFF (−1)`, `−inf → 0x00`, `NaN → 0`. Read-back `q·d16 = q·0 = 0`. Safe, degenerate,
   unreachable for real KV (needs |k| < 7.6e-6 across a whole 32-block). Measured on device.

5. **The new store quantizes on the *stored* f16 scale** (`q = round(k/f32(f16(amax/127)))`),
   not on the full-precision f32 scale like `g_quant_q8`. Deliberate: the reader dequantizes
   with the stored f16, so quantizing on the same grid makes `q·d16` the nearest representable
   recon — strictly tighter than `g_quant_q8`'s (code, stored-scale) asymmetry. Consequence:
   the stored f16 scale is the *only* scale that exists; there is no full-precision scale to
   lose, which is also what makes the scale bit-exact check (256/256) meaningful.

6. **Layout**: one 1088-B position block = 1024 B int8 codes + 64 B f16 scales
   (8 heads × 4 blocks × 2 B, head h block b at `+1024 + h*8 + b*2`), paged exactly like
   today's 1024-B blocks via a new `g_kv_offset8i` (a byte-for-byte copy of `g_kv_offset8`
   with the one constant changed). V keeps e4m3 at the same in-position offset and rides the
   same 1088 stride with a 64 B pad. The old `g_kv_offset8` is untouched, so all 20 SWA
   kernels (stores *and* readers) keep working unchanged.

7. **Cost**: store-side +64 B/token (6.25%), +27 VGPR (17→44, rounded 48), 0 LDS, one extra
   coalesced 32-f32 load per lane-group (L2-resident) per 32 elements, and 8× redundant
   amax per block (bandwidth-bound kernel, negligible). Register/compile-report evidence in
   `work/{base,patched}/compile.json`.

## What I could not verify (and why)

- **Real-hardware behavior.** The emulator is a software simulation of gfx1201; it validated
  the IR lowering, the op semantics I measured (round mode, fptosi saturation), and the
  layout. It does not validate: actual `v_cvt`/ALU timing, HBM behavior under the +6.25%
  store increase, or any driver/runtime interaction. The measured rounding mode *should* be
  the same on silicon (it's the compiler's lowering, not the simulator's), but it is a
  simulator-measured fact — re-confirm on the card if the window cares about tie bytes.
- **Model-level quality (perplexity / task metrics).** This spec proves the store writes
  exactly what the arithmetic says; it cannot prove the model is still good. That is the
  numerical gate's job (risk 1).
- **The 16 KiB/token ↔ kernel-geometry mapping.** 16 KiB/token is a given fact and is
  self-consistent at 1.0625 B/elem (16 → 17 KiB, +768 MiB at 4×196,608 tokens). The store
  kernel's per-token unit is 8 heads × 128 elem per plane (1,024 B/position). I did not
  re-derive how model tokens map to that unit (the task says not to); the patch's
  1024→1088 stride is exact at the kernel level and scales to the given totals.
- **The read side.** The 11 K-read sites (§4 of the SPEC) are specified, not patched and not
  run: the deliverable was the store patch + its emulator verification. Until the read sites
  change, a patched store + unpatched readers would read the int8 plane as e4m3 (garbage
  scores, no crash) — the read-path equivalence check is a card-window item (risk 2).
- **g_ink_kv_prep_store_lv got the same patch** (it is byte-identical in its K path), but I
  only *executed* the non-lv twin on the emulator. The lv twin compiled fine (same root);
  running it would need its lv launch args (a different `%k_in` provenance) — low risk since
  the 13-line K block is byte-identical and the non-lv twin passed bit-exactly.

## The three risks a card window would have to settle

1. **Numerical gate.** Emulator exactness ≠ quality parity. The offline study's 6.10×
   advantage (0.00310 vs 0.01890 score error) is on synthetic geometry; the deployed model's
   perplexity/task scores under int8+block KV need the card. Everything store-side that could
   muddy that measurement is now *known* (exact codes, exact scales, known rounding mode), so
   the gate is a clean A/B: same prompts, e4m3 store vs int8 store, read side per SPEC §4.
2. **Read-path equivalence.** 11 sites × (dequant change + stride constant 1024→1088). A
   single missed site desyncs the position walk (every later position misaligned by 64 B ×
   positions — silent garbage, not a crash). Mitigation: the emulator harness in this
   directory regenerates reference K-dequant bytes for identical KV, so each card run can
   byte-diff against a known-good dequant before trusting scores.
3. **Capacity/soak.** 12 → 12.75 GiB (+768 MiB) for the 4 global layers at 196,608 tokens,
   on top of the shipped 2,048-token SWA rings, on a 30 GB card. Need: a long-context soak at
   the target working set to confirm headroom (and no allocator churn from the larger
   position blocks), plus a bandwidth profile of the store kernel (it now writes +6.25%
   bytes and does 8× the max-work per token; the +27 VGPR should not hurt, but measure).

## Reproduce

```
cd /home/user/projects/loom-optimized/tools/c2/kvint8-spec-20261129
python3 patch_store.py --selftest          # 7/7 fixture sites + 3/3 negative rejections
python3 check_store.py                     # copy -> patch -> compile (x2) -> emulator (x2) -> verify
# artifacts: work/llm.{base,patched}.loom, work/{base,patched}/{kernel.hsaco,compile.json,
# arena.raw,spec.json}, work/results/check-*.txt
```

## Files

- `SPEC.md` — the specification: 7 sites, full Loom source, exactness chain, read-path
  contract, memory arithmetic, results, risks.
- `patch_store.py` — fail-closed patcher (named sites, expected hit counts, scope-limited to
  the two global store kernels; selftest with negative cases).
- `check_store.py` — end-to-end emulator check + numpy model (deterministic inputs, crafted
  edge blocks, half-away rounding model, e4m3 decode verified exhaustively over 256 byte values).
- `work/` — all run artifacts (programs, hsaco, compile reports, raw inputs, arena outputs,
  timestamped reports).
