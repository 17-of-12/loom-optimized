# REPORT — apu-f16-wconv-20261206 · finish the f16 arena: convert the writers

CPU only, per the brief (no ssh, no card, no loom-serve). Artifact `work/ours_f16_wconv.llm` sha256
`38113dada3a55cfa9c5b48a3c0c243078fd519f5fa1bfcaf59d2fed689c7caf4` (5,904,020 B, 84,330 lines), from the quarantined variant
`ours_f16.llm` sha256 `8b470204…fb39b` (verified before touching; pinned in the patcher); deployed reference `base.llm` sha256
`854354a3…7360` verified, untouched. Full kernel enumeration, out-of-scope verifications and receipts: `work/build_manifest.txt`.

## Writers enumerated (table)

From `base.llm` text (def-lines regenerated for `854354a3`; the index doc's lines are pinned to `113c95b7`). Fork surface = **12 defs /
24 `@g_kv_offset8` sites**; variant residual = **11 defs / 22 sites** (arena window pre-converted `flash2_ts2` rdna3). Trap 41: both
numbers, scoped — the brief's "22 sites in the deployed program" is the variant's count; `base.llm` carries 24. The 8 remaining fork-
surface kernels are readers (spans in the manifest): all fp8@1024 in base, all 2048/f16 in the converted program.

| kernel (base.llm def span) | role | stride base / variant | int8 K-scale sidecar |
|---|---|---|---|
| g_ink_sconv1_dyn_kv_prep_store 20745-20931 | **writer** | 1024 / 1024 | none |
| g_ink_sconvt_dyn_kv_prep_store 21818-22132 | **writer** | 1024 / 1024 | none |
| g_ink_kv_prep_store 23348-23418 | **writer** | 1024 / 1024 | none |
| g_ink_kv_prep_store_lv 84130-84205 | **writer** | 1024 / 1024 | none |

Sidecar: **no writer writes one, and the deployed program has none at all** — the writers' only arena stores are K/V rows (verified per
body); the brief's `pool*16384 + (plane*pool+slot)*64` formula matches the *int8 variant* window `kvint8-sidecar-20261201`, not
`base.llm` (BUILD-REPORT §2 site 9 agrees). Brief premise false — reported per the brief's own rule.

## Conversion (what changed, and the diff shape)

`patch_f16_writers.py` — the exact inverse of the fp8 fork (`gen_fp8.py`): the fork's old↔new template pairs run backwards as
indentation-tolerant, shape-verified block replacements with counted expectations inside named kernel defs; a miss, extra hit,
unexpected shape or SSA residue is a named error. 22 sites → 0 across 11 defs; f8E4M3 lines 195 → 0; every changed line inside the 11
kernel bodies. One mechanism, one addresser swap (`@g_kv_offset8` → `@g_kv_offset`, 1024 → 2048), f16 rows, LDS KV pages doubled — not
22 hand edits into 22 shapes. Pre-strip intermediate: sha256 `5ba0f031…866c`.

**The brief's two requirements conflict, and I had to choose.** "Keep the e4m3 path intact behind the same structure the fp8 package
uses" (keep `@g_kv_offset8` defined) vs "the gate … accepting the converted one". The gate claims a definition's address space whether
or not anything calls it — a kept-but-orphaned def reports STRIDE_MISMATCH [1024, 2048] vs [2048] under **both** gate versions (scratch
test: with orphan → refuse; without → PASS). The testable acceptance criteria won: `strip_orphan_addr.py` removes the orphan (fail-
closed, sha-pinned), preserving the def verbatim (`e4m3_addr_def_preserved.txt`, sha256 `5523f9db…1b9`) and the untouched deployed
package (the live e4m3 path); re-instating is one mechanical step (the exact inverse). Scope note: "convert the writers" understates it
— 4 store kernels alone leave the 8 readers reading 1024 against 2048-written data (the quarantine bug mirrored) and the gate still
refuses; the whole fork surface had to move.

## Geometry proof (gate + chain, pasted)

Gate — `--pairs`, HEAD gate (7b723d7, the state at issue; copy `gate_head.py`), registry entry `f16-arena-converted` added (expect
pass):

    OK       f16-arena-variant        refuse (STRIDE_MISMATCH)
    OK       f16-arena-converted      pass (None)
    OK       f16-window-base          pass (None)
    EXIT=0

Working-tree gate (another agent's **uncommitted** bounds rework, mtime 09:51 EST): converted `stride_agreement` **PASSES** (2,048
B/plane — holds under both gates); `bounds_and_pools` refuses OUT_OF_BOUNDS (max offset 408,424,577,024 = layer-47 far/ts2 assume range
× pool × 2048); the **same rework refuses the deployed base pair too** (208,907,404,393,472) — pre-existing, baseline ran before that
edit; scripts/ untouched by me.

Chain — `chain3_wconv.py` (this window's driver over the harness's chain3/gen_inputs/oracle/bounds; `gen_inputs.py` extended elem-aware,
fp8 path byte-identical). Converted variant, arena at its own geometry (layer 7, pool 1280, identity page map;
`runs/wconv-L7-identity/`):

    writer  41,943,033/41,943,040 B exact vs the f16 store model; 7 diffs,
            max_byte_delta 1; slots 249/256; decoded max abs 1.953e-3 = 1 f16 ULP
            (predicted boundary flips)
    far     max_abs 1.879e-3, mean_abs 2.030e-6 (deployed pass class 1.466e-2/9.516e-6)
    ts2     max_abs 3.328e-4, mean_abs 8.949e-6 (deployed pass class 8.121e-4)
    reader view: k_all_zero=False v_all_zero=False -- NO zero-model signature;
            writer/reader plane windows overlap 2,621,440/2,621,440 B (100%)
    control: ts2_pert sha_differs_from_base=True (writer data reaches ts2)
    compiled far object sha256 3256b161…8adf == the donor's ref far, byte-identical

Geometry **proved_symbolic** (static gate, both versions); content-level agreement at reduced shape **tested** (L1 chain); device-side
on gfx1151 **not_attempted**.

## Refusal proof

| program | arena handed | gate | chain |
|---|---|---|---|
| old split (readers f16, writers fp8) | fp8 | refuse STRIDE_MISMATCH (registry, re-run OK) | refuse OUT_OF_BOUNDS before run: far 39,583,743 / ts2 41,943,039 of 20,971,520 B (`regress-variant-L7-identity-rfp8`) |
| old split | f16 | refuse STRIDE_MISMATCH | runs, **k_all_zero=True, 100% zero-model match** (393,216/393,216, max_abs 0.0) — the failure signature, not a pass (`regress-variant-L7-identity-rf16`) |
| converted | fp8 | — | refuse OUT_OF_BOUNDS before run (reaches 41,943,039 of 20,971,520) |
| converted | f16 (own) | **pass** | **pass** — oracle matches writeback-built reference, no zero model |

Regression: deployed re-run writeback sha `f9bc4af6…` MATCHES the recorded run; far/ts2 output shas MATCH; recorded runs untouched.

## What still needs the card

1. Device execution of the converted program on gfx1151 (L1 chain is a CPU model; the f16 store/load + mma device path is unproven on hardware).
2. VGPR/occupancy re-measure of the 11 converted kernels' objects (far is carried byte-identical = the donor's 43%; ts2/writers are new objects, unmeasured).
3. A stability window on strix-play before any serve (the split variant wedged the host 11 h; no card work scheduled until stability is confirmed — per brief).
4. The gate's bounds semantics to settle (the WIP rework refuses every program with the layer-47 assume range, deployed included); expect=pass records the gate-at-issue conclusion.

## Friction

Unclear directions: the e4m3-vs-gate conflict above — "keep intact" and "the gate accepts" cannot both hold under the gate's current
semantics; I satisfied the testable criteria, preserved the def verbatim, and report the conflict rather than resolving it silently.
"Convert the writers" understates scope (see above).

Surprising defaults: the gate claims a dead definition's address space, contrary to its own documented rule ("claimed … only when the
program actually addresses it (a view, a load or a store)") — worth upstream attention given the gate is being edited right now. Another
agent's uncommitted gate edit (09:51 EST) flipped the registered deployed pair from pass to refuse mid-session; my baseline ran before
it, both states pasted above. (Harness commit dcf4065 already recorded the gate/registry self-test as red pre-session.)

Missing tooling: the chain had no f16-fixture support (make_arrays hard-coded the e4m3 plane decode) — extended gen_inputs.py minimally,
fail-closed on unknown elems, fp8 path proven byte-identical by re-run; no per-kernel compile driver in my window — used the far-port
compile.sh recipe (one root per invocation, gfx1151, timeout 900, all rc=0).
