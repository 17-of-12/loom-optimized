# Lane W4-C (halogen) — Port A L1 gate: fp8 e4m3 KV round-trip oracle + emulator runs (writer)

- **Date:** 2026-12-15
- **Work dir:** `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w4c-porta-l1/`
- **Design of record:** `tools/c2/refbase-20261215/q2-fp8kv/PLAN.md` §4 (L1) — implemented from
  the w2d port tree (`w2d-porta-impl/tmp_ref` + `build/tmp_ref/*.hsaco`), not re-derived
- **Nothing committed to git** (task rule); no card, no service, `tmp/ref-r9700` untouched;
  the w2d tree was **not edited** (the U1 fix is written up, not applied)

## Files in this work dir

| file | role |
|---|---|
| `oracle/oracle.py` | L1.1 python oracle (round-trip + attention-output), runs in ~20 s, stdlib+numpy |
| `oracle/oracle-results.json`, `oracle/run-stdout.txt` | the machine record + the console output of the actual run |
| `bridge/gen_writer_inputs.py` | builds the emulator fixture (spans/rows/k_act/v_act + `expected.raw`) for the patched writer |
| `bridge/w-global/spec.json`, `bridge/w-local/spec.json` | the two bridge specs run (page-map path, ring path) |
| `bridge/w-global/state.raw`, `bridge/w-local/state.raw` | device output copied back by the harness |
| `bridge/check_writer_output.py` | byte-exact gate `state.raw` vs `expected.raw` |
| `bridge/attn_tile-spec.md` | the reader spec + exact command — **written, not run** (reason below) |
| `records/bridge-runs.json` + `records/bridge-w-{global,local}-check.json` / `-counters.json` | run records, check results, extracted emulator counters |
| `records/u1-config-fix.md` | the w2d U1 re-check: confirmed values + exact diff + the two L0 post-conditions to change |

---

## 1. Oracle results (task item 1 — real run, `python3 oracle.py`)

Encoder model: `fp8_e4m3_encode_rne` / `fp8_e4m3_decode` imported from
`tools/c2/apu-l1-harness-20261206/work/gen_inputs.py` (the measured-vs-device record:
device `vector.fptrunc` stores match `fp8_e4m3_encode_rne` byte-for-byte where the naive
encoder misses ~5 % at binade boundaries). The port's conversion pair is exactly
writer `vector.extf f16->f32` + `vector.fptrunc f32->e4m3`, reader `vector.extf e4m3->f16`
(per `w2d-porta-impl/port-a.diff`).

| group | n | max abs err | max rel err | mean rel err | vs theory |
|---|---:|---:|---:|---:|---|
| all finite e4m3 codes re-encoded (127 positive incl. +0, 126 negative nonzero) | 253 | 0 | 0 | 0 | **byte-exact** — 0 mismatched codes |
| all f16 values \|x\| ≤ 448 | 48 642 | **16.0** | **0.0588235** | 0.252874¹ | rel err == **1/17 exactly** (the RNE bound: worst case is the odd-mantissa tie just above a power of two rounding DOWN, e.g. x=0.0166016→0.015625; 23→24; the abs bound 16 is the 432↔448 tie) |
| all f16 values x > 448 (saturating) | 14 846 | — | — | — | **all** encode to 0x7E/0xFE (= ±448) — saturate, no NaN |
| K rows, model distribution (norm-clipped 22.627, 40×8×128) | 40 960 | 0.125 | 0.0588235 | 0.0240729 | consistent (typical K elements ~N(0,2), 22.627/√128 with the clip) |
| V rows, model distribution (unit-RMS, 40×8×128) | 40 960 | 0.015625 | 0.0588235 | 0.0407139 | consistent |

¹ mean over ALL values incl. subnormal f16 magnitudes whose relative error → 1 as they round
to 0 (correct e4m3 behaviour); the normal-range max is the 1/17 row above.

Edge classes verified explicitly: ±0, ±448, 448.0001 and 1e6 (saturate to 0x7E),
2⁻⁹ (min subnormal), 2⁻¹⁰ (subnormal ties → even = 0), 2⁻⁶ (min normal), odd-mantissa
ties for **every** binade from 2⁻⁶ to 448 (all pick the even code — RNE correct).

Known modelling divergence (flagged, not hidden): the harness encoder sets the sign bit only
for nonzero magnitudes, so it maps `-0.0 → 0x00`; IEEE/hardware e4m3fn `fptrunc` keeps the
sign (`0x80`). It affects only the encoding of −0 (never a nonzero KV value) and the device
behaviour on −0 is untested (no fixture value reaches it) — see Friction.

## 2. Attention-output error (softmax-weighted sum, f16 K/V vs fp8 K/V)

Synthetic tiles, f32 math on both arms (`scores = q·Kᵀ·√(1/128)`, softmax over keys,
`out = P·V`), the ONLY delta is the KV round-trip; metric = per-head
`rel_L2 = ‖out_fp8 − out_f16‖ / ‖out_f16‖` (the FP8-RESULTS metric). 40 trials × 8 heads =
320 measurements per row:

| geometry | mean | median | p99 | max | n |
|---|---:|---:|---:|---:|---:|
| 64-key tile (one reference page) | 3.694e-2 | 3.597e-2 | 5.727e-2 | 6.552e-2 | 320 |
| 1024-key window (full SWA window = 16 pages) | 3.797e-2 | 3.771e-2 | 5.125e-2 | 6.127e-2 | 320 |
| FP8-RESULTS matched preconditions (K norm-clip 22.627 + V unit-RMS, 1024 keys) | **3.833e-2** | 3.796e-2 | 4.989e-2 | 5.485e-2 | 320 |
| — precedent (docs/FP8-RESULTS.md, our program, same format) | **3.93e-2** | — | — | — | 40 trials |
| attribution: K-only fp8 (1024 keys) | 2.711e-2 | 2.643e-2 | 4.090e-2 | 5.386e-2 | 320 |
| attribution: V-only fp8 (1024 keys) | 2.656e-2 | 2.633e-2 | 3.224e-2 | 3.413e-2 | 320 |

The matched-precondition row reproduces the published 3.93e-2 to within 2.5 % (3.833e-2) —
the oracle and the precedent agree, and K and V contribute near-equal halves (√2 composition:
√(0.0271² + 0.0266²) = 3.80e-2 ≈ the both-arms value; independent, unbiased rounding).

## 3. Bridge feasibility + what ran (task item 2)

**The bridge CAN run a reference-tree kernel** — proven by execution, not by reading: the
harness ABI (`index` args = i64 slots, `buffer` args = device pointers, launch
grid/block from the spec) matches the reference kernel ABI, and two launches of the
**patched writer HSACO** (`w2d-porta-impl/build/tmp_ref/inkling_attn_kv_append.hsaco`,
sha256 `5192860e9e343531b9f68d21ab677272ae7b36958181d6e64b20ac3218d79cc6`, copied
byte-identically into the fixture dirs) succeeded:

```
$ QUAL=/home/austinsr/rocjitsu-venus bash …/loom-bridge/run_bridge.sh w-global w-global/spec.json 300
run_bridge: rc=0 workdir=…/w4c-porta-l1/bridge/w-global …
DEVICE name=AMD Radeon AI PRO R9700 arch=gfx1201 cus=32 wave=32 lds_kb=64 global_mem_gi=29.9
harness: ok kernel=inkling_attn_kv_append grid=[8,1,1] block=[128,1,1] args=10
```

| run | spec | result |
|---|---|---|
| `bridge/w-global` (`%global=1`, page-map addressing) | 8 tokens × 1 span, 10 args, grid [8,1,1] × block [128,1,1] | rc 0; **`state.raw` sha256 == `expected.raw` sha256** (`3b418cce66…`) — all 16 384 written bytes byte-exact vs the oracle, 0 bytes written outside the expected region |
| `bridge/w-local` (`%global=0`, ring addressing: slot + ring·131 072) | same, `%global=0`, span record slot=0 | rc 0; **same `state.raw` sha256**, 0 mismatches |

`expected.raw` is built with `fp8_e4m3_encode_rne` of the f16 activations at exactly the
addresses the patched kernel computes (`t·128 + h·16384 + kind·8192`, page base from the
rows-record page map / ring slot). **This closes PLAN.md §6 item 2 ("store rounding path:
the two-hop f16→f32→e4m3 fptrunc compiles but its RTN rounding is unverified until
L1.1")** for the writer, on both addressing paths, on the emulator: the device rounding is
exactly RNE as modelled.

Emulator counters extracted to `records/bridge-w-{global,local}-counters.json`
(e.g. 8 workgroups, 4 waves/WG, 10 752 wave-instructions, `global` family 576) and the
per-run `plugin-out/` snapshots (logging/throughput/instruction-mix/tick-span) live in the
work dirs per the bridge concurrency contract.

**What did NOT run:** the patched `inkling_attn_tile` reader under the emulator. Its spec +
exact command are written (`bridge/attn_tile-spec.md`); it was not executed because asserting
its `out`/`partial` outputs requires the numpy reference for the reference tile math —
PLAN.md scopes that as **L1.2** ("numeric equivalence vs an f16 oracle run"), not L1.1; the
L1.1 read-path property (fp8→f16 `extf` exact because fp8 ⊂ f16) is proven in oracle group 1
and the reader HSACO is already hash-verified against Q2's artifact record by w2d. No claim
of an L1 *reader* run is made. Also not run (out of lane): card serve test, KL — both need
the R9700 window.

## 4. U1 diff (task item 3 — written, w2d tree NOT edited)

Full text in `records/u1-config-fix.md`. Confirmed by reading
`w2d-porta-impl/tmp_ref/program/config.loom`: `:39 @inkling.conv_origin = 167772160`,
`:41 @inkling.ring_bytes = 167772160`, `:43 @inkling.slot_bytes = 171606016` — exactly the
three stale keys and the exact values the task names. The correct fp8 values are
83886080 / 83886080 / 87719936 (derivable: 40 × 2 097 152 ring; ring + 3 833 856 conv =
87 719 936; and they equal the *already patched* hooks constant `%o167772160 =
index.constant 83886080` at hooks_attn.loom:62,:95 — the manifest-vs-program inconsistency
w2d flagged is real and one-sided). Proposed diff and the two L0 post-conditions it forces:

```diff
--- a/program/config.loom (w2d tmp_ref, patched today)      +++ b/program/config.loom
-config.def @inkling.conv_origin = 167772160 : index
+config.def @inkling.conv_origin = 83886080 : index
-config.def @inkling.ring_bytes = 167772160 : index
+config.def @inkling.ring_bytes = 83886080 : index
-config.def @inkling.slot_bytes = 171606016 : index
+config.def @inkling.slot_bytes = 87719936 : index
```

1. **`A5c`** (`l0.py:286`) must change from `changed == {"kv_token_bytes"}` to
   `changed == {"kv_token_bytes","conv_origin","ring_bytes","slot_bytes"}` with value
   asserts `ring_bytes == local_visits·ring_visit`, `slot_bytes == storage %recurrent_bytes`,
   `conv_origin == hooks %o167772160` (exact new code in `records/u1-config-fix.md`).
2. **`A7`** (`l0.py:341`) currently asserts `cfg["conv_origin"] == cfg0["conv_origin"]`
   (conv tuple identical to reference); it must split into "conv **size** untouched" +
   "conv **origin** == patched ring end (83886080)" — exact new code in the same file.

`A6`/`A6b`/`A6c` read `storage.loom` and are unaffected; `A5b` compares the hooks constant
and passes either way. (This also retires w2d's U1 note text once applied.)

## 5. Tolerance recommendation (pre-registration, task item 1 second half)

Against the f16 reference attention output (the L1.2 quantity), pre-register:

> **rel L2(out_fp8, out_f16): mean over ≥ 40 trials ≤ 4.5e-2, and any single measurement
> ≤ 7.0e-2.** Additionally the L1.1 byte gate stays **exact equality** (already met on the
> emulator: sha-identical `state.raw`).

Justification (three independent anchors, all in this lane or in FP8-RESULTS):
1. **Prior measured value on this exact model+format:** 3.93e-2 (FP8-RESULTS,
   matched-preconditioned, 8 heads × 128 dims × 1024 keys, 40 trials) — 4.5e-2 gives it a
   15 % margin, which absorbs f16-mma reduction-order differences in a real kernel run
   without letting a real regression through.
2. **This oracle's measured distribution:** means 3.69–3.83e-2 across all five geometries/
   arms; the per-measurement distribution maxes at 6.55e-2 (64-key tiles) — 7.0e-2 covers
   the observed max with ~7 % margin; a gate looser than 7e-2 would accept outputs as
   correct that this oracle shows are impossible for correct code.
3. **Arithmetic bound:** a single e4m3 rounding error is ≤ 1/17 = 5.88 % relative
   (measured max in section 1 equals the theory exactly); softmax averaging over ≥ 64 keys
   makes the composed error concentrate ~3.8e-2 with √-composition across K and V
   (verified: √(K²+V²) reproduces the both-arms number). A pure-single-value worst case
   (6.25 % machine epsilon) can never be exceeded at the value level, so a > 7e-2 output
   error means a *code* bug, not the format.
Notes: (a) this tolerance governs the quantization-attributable delta only — sample the
f16 and fp8 arms with identical inputs/arithmetic; (b) it applies to the U3-unified layout
(all 48 visits fp8, what w2d shipped) — if the architect restricts fp8 to the 8 global
visits, the K-only/V-only half-sizes (≈ 2.7e-2) become the reference numbers and the
tolerance should be re-set from them (single measurement now, not 5 years of drift);
(c) token-identity must not be used as a gate — FP8-RESULTS lesson 6/7 (temp-0 attractor,
0/8 identical at sampling); KL stays optional until a logits export exists, per PLAN §4-L2.

## 6. What ran vs what is planned (honesty table)

| item | status |
|---|---|
| L1.1 python oracle (round-trip + attention error) | **RAN** — `oracle/oracle.py`, tables above from `oracle/run-stdout.txt` |
| Bridge run, patched writer, global page-map spec | **RAN** — rc 0, byte-exact (sha-identical state.raw) |
| Bridge run, patched writer, local ring spec | **RAN** — rc 0, byte-exact |
| Emulator counter extraction (both runs) | **RAN** — `records/bridge-w-*.json` |
| w2d U1 re-check + proposed config diff + L0 post-condition changes | **DONE** — `records/u1-config-fix.md`, w2d tree not edited |
| Bridge run, patched reader (`inkling_attn_tile`) | **NOT RUN** — spec + command written (`bridge/attn_tile-spec.md`); needs the L1.2 output oracle; recommended first run is the bit-identical differential against the pristine f16 reader |
| L1.3 geometry (storage launch rows=4 ctx=131072), L2 card window, KL | not in this lane (needs the card / package reassembly per w2d "What remains") |

## Friction

**Unclear directions**
1. The task facts say "(U3 resolved: unified; the 40 SWA visits are now e4m3)", but w2d's own
   CHANGES.md still lists U3 as an open architect decision (task said global-only, the
   reference layout cannot express per-visit types). Which record wins is ambiguous; I
   followed the plan/w2d implementation (unified) and reported the K-only/V-only halves so
   the global-only option can be re-toleranced later without re-measuring.
2. "Build the L1 harness for the patched attn_tile reader + attn_kv_append writer … try one
   spec": one spec for two kernels. I ran two writer specs (the tractable one) and wrote the
   reader spec rather than running it — the task's own fallback wording; a stronger reading
   ("run the reader too") is possible.
3. Acceptance says "code committed in your work dir" while the task header says "no git
   commit". Read as: files placed in the work dir, no git operations. No git command was run.

**Surprising defaults**
1. `run_bridge.sh` derives its emulator config from `$QUAL/src/configs/<preset>.json`, but the
   venus prefix has **no `src/` tree**; the python config-write fails silently (script has no
   `set -e` around it) and the run proceeds on whatever `guest/config-*.json` already exists.
2. The spec schema has no `offset` arg type — offset-class parameters (`%kv_origin`) must be
   written as `{"type":"index"}` (8-byte slot). Works (both runs prove it), but it is
   undocumented for reference kernels and only inferable from the harness ABI comment.
3. The emulator `logging` plugin labels the *total work-items* field `grid` and the block
   `wg` for our kernel (`grid=[1024,1,1] wg=[128,1,1]`), while the README documents
   `grid=[block_x, grid_y, grid_z]` (and a second note says the opposite). Two docs, two
   answers; the snapshot itself (grid 1024 = 8×128) matches the second note.
4. `gen_inputs.py`'s encoder models fptrunc as sign-from-magnitude, so −0.0 → 0x00 while
   IEEE e4m3fn has a signed zero; the "measured" reference encoder silently cannot represent
   device behaviour on −0 (the fixture never exercised it). Now documented in my oracle, not
   silently papered over.
5. `hipMemset`/`hipMemcpy` from the harness appear in the emulator's logging as extra kernel
   dispatches (`__amd_rocclr_copyBuffer/fillBufferAligned`) — a first read of a run snapshot
   shows 6 dispatches for a 1-kernel spec; only the named symbol is the kernel under test.

**Missing tooling**
1. No generator for **reference-package** bridge fixtures (spans table, rows record + page
   map, activation buffers) — every lane hand-rolls them; `bridge/gen_writer_inputs.py` is
   the first one and should be upstreamed next to `gen_q8_inputs.py` in lean-kernel.
2. No documented mapping "reference kernel → spec.json" (arg types incl. offset, grid/block
   from `kernel.launch.config`); the lean-kernel bridge docs cover only our own kernel family.
3. No oracle scaffolding for the `attn_tile` outputs (`out`/`partial`) — L1.2 needs a numpy
   reference for the reference tile math; nothing in either repo provides it.
4. `extract_counters.py` works but only single-kernel-per-dir; multi-dispatch snapshots
   require picking the symbol by hand (minor).
5. No way to verify the emulator's fptrunc behaviour on special values (−0, saturation)
   without the hardware — an emulator-dispatchable micro-kernel that stores
   `fptrunc(vector<8xf32>)` of a fixture vector would have closed it directly.

## Pre-existing findings (max 5)

1. **w2d U1 is confirmed and one-sided**: patched `config.loom` :39/:41/:43 carry f16 sizes
   (167772160/167772160/171606016) while the patched program constants already hold fp8
   values (83886080/87719936) — exact diff + the two forced L0 post-condition changes are in
   `records/u1-config-fix.md` (fix not applied, per task rule).
2. **The measured e4m3 encoder can't represent −0**: `apu-l1-harness-20261206/work/gen_inputs.py::fp8_e4m3_encode_rne`
   maps −0.0 → 0x00 (sign applied only when magnitude > 0); IEEE e4m3fn and the expected
   hardware fptrunc give 0x80. Any oracle using this encoder silently mispredicts the cache
   byte for −0.0 inputs (now flagged in this lane's oracle; upstream fix not applied here).
3. **`run_bridge.sh` config step is silently broken on this host's prefix** (`$QUAL/src`
   missing on venus): the preset regen step always fails and the run proceeds on the stale
   `guest/config-gfx1201_r9700-plugins.json`; a wrong/stale preset is undetectable from the
   script's rc (observed while running this task; both runs used the pre-existing config).
4. **No hash record exists for w2d's patched `inkling_attn_kv_append.hsaco`** in q2 records
   (only the reader's was recorded; w2d itself notes its writer hsaco differs from Q2's
   skeleton): this lane's `records/bridge-runs.json` now pins it
   (`5192860e9e343531b9f68d21ab677272ae7b36958181d6e64b20ac3218d79cc6`) and proves the
   emulated binary is byte-identical to w2d's build.
5. **The task-facts plane decomposition still contradicts w2d** (facts repeat "8 planes ×
   2048 B/position"; w2d friction records the earlier "16 × 1024" wording and the l0.py A3
   note that the plan's own `:34` says 1024): the ambiguity w2d filed is not resolved in this
   task's own wording; w2d's A3 arithmetic (8 × 2048 = 16384, matching kv_token_bytes) was
   followed, and the bridge fixture's store addresses confirm it on-device (byte-exact at
   `t·128 + h·16384 + kind·8192`).
