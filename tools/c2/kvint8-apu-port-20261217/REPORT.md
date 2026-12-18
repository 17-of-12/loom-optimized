# kvint8-apu-port-20261217 — lane report

No REPORT.md existed before 2026-12-17b (prior lanes left `records/*.json` only; this file starts here and
is appended per lane). All numbers below are read back from the files/commands cited.

---

## 2026-12-17c — W1 serving-writer L1 emulator exactness: `g_ink_sconv1_dyn_kv_prep_store`

**Claim: `tested`** (L1 emulator, gfx1151 preset; not gfx1151 hardware). Scope and artifact hashes:
`records/l1-writer-w1-int8.json`.

**Pins.** Program `out/llm.int8.loom` sha `adf6f0d0c40d737715011d25c8fa4cd7153b4e2778a5988dc87d9b77deb89748`
(unchanged by this lane — read only). Kernel body L42404–42664, extracted to
`work/l1-writer-w1/kernel-body.txt` sha `c3ea879c295b139da2c31e0947b914308f835bec3d5912b4fb3b0fc1840c9213`.
Compiled hsaco sha `b8981ac713605bf4b41ab21348b0557c2fca8dce3d3f4d9c1e01c97799bb1dcc`
(SGPR 44 / VGPR 52, 16/16 resident subgroups, 0 spills; compile report sha in the record).

**Method.** Five launch configurations over one 4 MiB poison-filled arena (role `rw`: staged from
`arena_in.raw`, copied back): fresh t0, fresh t2 with special blocks, in-place advance (at_fork=false,
reader=write ring), at_fork advance (reader=read ring), cross-page pool=64. Ring bases staged with two
different deterministic f32 patterns (read-base vs write-base) so the `g_gdn_slots` reader selection is
observable. Weights/dyn zero ⇒ `kres = kx3` exactly; K amplitude grid ±3.0/±1.5 ⇒ `kf0 ≥ 2.5298 > 1` for
every head ⇒ `kf = 1.0` exactly ⇒ K path band-free. V path carries `rsqrtf<afn>`: the oracle bands vm
±8 ulp and rsqrt a further ±16 ulp (9×13 candidates/head) and **requires** every (head,block) codes AND
scale bytes invariant across the band — it held (recorded per run). t=2 specials: zero-amax block
(kh6,kblk2), mixed ±127/±1 block (kh3,kblk0), tiny-scale clamp block (kh7,kblk1: kconv ±2⁻¹⁷ →
dd=f32(2⁻¹⁷)/127 → f16 subnormal k=1 → q=±128.0 → clamp → ±127; without the clamp `fptosi(±128)`
wraps to 0x80).

**Result: 5/5 runs rc=0, whole-arena byte-exact PASS.** 4 194 304 bytes compared per run;
0 differing bytes; 0 unexpected non-poison bytes; per run 2048 K/V codes + 128 scale bytes match,
0 mismatch. Margins: K quotient min-distance-to-.5 = 0.492249, K f16 midpoint ≥ 0.2185 steps,
V quotient 0.454575, V f16 midpoint ≥ 0.0166 steps (tripwires 1e-3 / 0.1 / 0.005).

**Device observations (read back from `arena_out.raw`, run1/run4).** Tiny-block K codes `[127,129]`
unsigned = ±127 signed — **clamp fired**; tiny-block scale bytes `0100` = f16 0x0001 — **device
preserves f16 subnormals** (the oracle's IEEE assumption held; codes are ±127 under either policy,
so the KV payload is subnormal-policy-independent). Zero block: codes `[0]`, scale `0000`. Mixed block:
`{±1, ±127}`. 0 poison bytes left in the K codes region.

**Negative controls (both FAIL, as required).** `k_scale_bit`: one flipped expected K-scale byte →
exactly 1 differing byte (`arena[0x42880] exp=0x09 got=0x08`) → FAIL. `v_plane_shift`: expected V codes
moved to the wrong slot → 2048 differing bytes → FAIL. Records + shas in `records/l1-writer-w1-int8.json`.

**Not proved.** gfx1151 hardware; geometries/inputs beyond the five runs and the recorded band
assertions; the verify-path writer (separately proved, `records/l1-writer-{A,B,C}.json`); end-to-end
serving (this is L1, single dispatch).

### Friction
- Unclear directions: the task brief's W1 contract was truncated ("It writes code offsets…"); the ring
  layout (3×4096 B f32 slots, `knew=[kold[1],kold[2],kx3]`) and offset helpers had to be re-derived from
  the kernel body. The old `inkling/.../dispatch-check` template's ring arithmetic (1024 B slots — the
  old program's int8/e4m3 layout) does NOT carry over and silently produced 24 488 phantom diff bytes on
  the first oracle run; caught fail-closed, fixed (slots are float-element slices of the pattern, i.e.
  4096 B each).
- Surprising defaults: numpy slice-assignment with an out-of-range base silently yields an empty slice —
  the first oracle's ring-region checks for the in-place run were vacuous (reader base folded onto the
  writer base) instead of erroring. The full-arena comparison caught it; region slices alone would not.
- Missing tooling: none — the gfx1151 bridge harness covered the `rw` arena role (stage + copy-back)
  without modification. Disclosure: one oracle stdout redirect briefly landed in `/tmp/oracle-clean.log`
  against the scratch rule; removed below, no artifact depended on it (the record binds
  `comparison-clean.json`).

### Pre-existing findings
- The old dispatch-check NOTES (inkling tree) describe the PRE-int8-v2 contract (V e4m3, 1024 B ring
  slots); any future port must re-derive ring/offset arithmetic from the live program, not that template.
- `MASTER-PLAN.md` §5 literal-S2-text contradiction persists (carried from earlier lanes; unchanged).

---

## 2026-12-17b — FIX storage fork: add cache-region geometry declaration (review B1)

**Scope.** Storage lane only: `patch_storage_int8.py` + `out/storage.int8.loom` + records. No git, no
card, no service, no casper, no lean-kernel edits, `gen_kvint8_apu.py`/`out/llm.int8.loom` untouched
(parallel llm-patcher lane owns them and is live on the shared NFS: `out/llm.int8.loom` sha
`0c3fa6be433ad10256e3b5b2be031fadc7c9fbc90ceb1e82ee643d851121e80e` at lane start,
`b269947e6e18a10062124dcbfad1423e73bb1c5769c58df83a6ee6dbb9b91480` at lane end; this lane wrote neither).

### Finding fixed (review B1, blocking)
The v1 fork (`92a2783c412cc40f50c2909ac7e5e288d08c74baece08b17cd48778025c8017a`) grew `%biased_pool` and
declared the gate-parseable `sca` region but left the **geometry records unchanged**. The host parses the
geometry record's cache regions — one (allocation, origin, plane count, plane stride, per-page bytes) tuple
each — and builds demand-backing/eviction/fork/snapshot ranges from them; a side arena not declared there
is never demand-committed and its first store faults (trap 52 class). Precedent proven at
`tools/c2/kvint8-sidecar-20261201/patch_sidecar.py:727-768` (storage-sc17.loom sha 02d7ffbb): geometry
104→144 / 144→184, side tuple at offset 104, draft tuple moved 104→144.

### Files + shas (after this lane)
| file | sha256 |
|---|---|
| `patch_storage_int8.py` | rewritten (B1 hunks + extended selftest) |
| `out/storage.int8.loom` (fork v2) | `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce` |
| `tmp/storage.int8.v1.loom` (v1 preserved) | `92a2783c412cc40f50c2909ac7e5e288d08c74baece08b17cd48778025c8017a` |
| `records/storage-diff.txt` (regenerated) | `804cf701ef0e56239c0c085430d9d586c4facc9b06233681be43fb980d6af46d` (+35 lines) |
| `records/geometry-int8-fork-v2.json` (new gate receipt) | `3202223fdd1599fcfa1f34a58b2568a39789f27ec82d5c2f893a2dc65b361cb0` |
| `tmp/geometry-fp8-control-rerun-20261217b.json` | `ba9eeb3fd52c87a6e2b2d1ce922590e020b71bb85538d6023fd0ac436a80e698` |
| `records/g3-storage-fork.json` | updated (`fork_v1_pre_B1` + `b1_fix` sections) |
| `records/registry-entry-apu-kvint8-sidecar.json` | `storage_sha256` → v2, `_comment`/`_expect_note` updated |

### Diff summary (input `5133094f…` → fork v2, +35 lines, all five hunks)
- **S1** header comment (13 lines): documents the side arena **and the geometry side-region tuple (review B1)**.
- **S2** (unchanged from v1): `%sca_planes 16`, `%sca_pos_bytes 64`, `%sca_plane_bytes = %pool*64`,
  `%sca_bytes = %sca_plane_bytes*16`, `%sca_block_bytes 1024`, `%pool_plus_sca`,
  `%biased_pool = %pool_plus_sca + %alignment_bias`.
- **S3 (B1)** `%geometry_one = index.constant 104 → 144 : offset`, `%geometry_two = index.constant 144 → 184 : offset`.
- **S4 (B1)** after `view.store %block_bytes, %geometry_view[12]`:
  `%side_at = index.constant 104 : offset` + `%side_view = buffer.view %geometry[%side_at] : buffer -> view<5xi64>` +
  5 stores `[ %c1_i64 (allocation 1), %pool_bytes (origin), %sca_planes, %sca_plane_bytes, %sca_block_bytes ]`
  (modeled on patch_sidecar.py:747-768; uses this fork's own `%sca_*` names; no new allocation id).
- **S5 (B1)** draft region `%region_at = index.constant 104 → 144 : offset`.
- Unchanged: `%kv_position_bytes 1024`, `%plane_count 16`, `geometry_view` fields 0..12, allocation count 11,
  all ids, draft region content, recurrent 174227456, logits region, private/origins/map arithmetic.

### Selftest
`python3 patch_storage_int8.py --selftest` → **SELFTEST PASS (19 controls, 0 failures)**:
CLI positive (pinned input → fork, rc=0); CLI negative (wrong input sha, rc=2); reverse-patch byte-identity
positive (`reverse(patch(input)) == input`, structure-aware, every inserted block and changed line verified)
and corruption negative (one space appended to `func.def public @llm_storage…` → `reverse()` refuses with
`post-check failed: reverse patch does not reproduce the input byte-for-byte`); per-hunk shape checks
(S1–S5 each exactly once, old lines zero, no plan-literal 1024 constant); anchor-drift negatives on
`%pool_bytes` **and** `%geometry_one`; S2/S3/S4 adjacency negatives; double-apply refusal.

### Gate verdicts (lean-kernel `scripts/arena-geometry-check.py`, registry deck rows 4 × ctx 196608, 64gib, no `--pool`)
- **bad80905 + fork v2** → `VERDICT: PASS`; storage parsed (`roots ['llm_storage:34']`, was `:28` in v1 —
  header growth), no UNPARSABLE; regions: kv 1,024 B/pos × 16 max_offset 64,625,852,415 (margin 4,093,624,321),
  draft 2,048 B/pos × 2 max_offset 34,762,424,319, sca 64 B/pos × 16 (unbounded — fp8 program doesn't address it).
  Region set identical to the v1 receipt → the B1 fix moves no program reach.
  Recorded: `records/geometry-int8-fork-v2.json` (+ `tmp/geometry-int8-fork-v2.txt`).
- **bad80905 + input storage (control rerun)** → `VERDICT: PASS`, checks/regions identical to
  `records/geometry-fp8-control.json` (kv 64,625,852,415, draft 34,762,424,319). Recorded:
  `tmp/geometry-fp8-control-rerun-20261217b.json`.
- **Gate limitation kept (not fixed, per task):** `StorageRegion` has no base-offset field, so when the
  int8 program addresses the sca region its reach (side base `pool×16384` + sidecar reach vs region-local
  `pool×1024`) structurally looks OUT_OF_BOUNDS. Honest verdict for the int8 pair remains the recorded
  `refuse:OUT_OF_BOUNDS` expectation in the registry entry; a full int8-program pairing is pending the
  parallel patcher lane — not faked here.

### Compile parity (exact command + result)
`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile <file> --format=vm --config=llm.logits=false --output=tmp/storage-compile-<label>.vmfb`
(via `patch_storage_int8.py` compile_check, timeout 120): **input rc=0, fork rc=0, artifact
`e7580c50abb0873a2101387058d705862cf0dee66bd8f45476e88eba3c01321c` identical for both** — reproduces the
previous lane's reported receipt exactly. Note: the tool CAN compile storage standalone this way, but the
artifact is a 16-byte module identical across contents (proves parse/elaborate rc=0 only); content equality
is proven by the reverse-patch check, and this caveat is now recorded in `records/g3-storage-fork.json`.

### Friction
- Unclear directions: task said "append to REPORT.md or a dated correction record" — no REPORT.md existed in
  the campaign dir; created REPORT.md and merged the update into `records/g3-storage-fork.json` (v1 data kept
  under `fork_v1_pre_B1`).
- Missing tooling: the task named the gate flags but not the invocation root; reconstructed the exact command
  from `lean-kernel/scripts/arena-geometry-check.py --help` + prior receipt records (1 extra lookup, no cost).
- The `loom-compile --format=vm` storage artifact is content-independent (16 bytes, same sha for input and
  fork) — the "compile parity" gate cannot discriminate storage content; documented in g3, real proof is
  reverse-patch + geometry gate.

### Pre-existing findings
- `MASTER-PLAN.md` §5 still prints the literal S2 text (`%sca_pos_bytes 1024`, no geometry hunk) that the
  gate refuses as UNPARSABLE — the plan text itself was never amended after the v1 deviation; doc vs artifact
  contradiction persists (documented in records/g3-storage-fork.json).
- `loom-compile` storage-only `--format=vm` produces a 16-byte artifact identical for any storage content —
  a check that cannot fail on content (now caveated in records/g3-storage-fork.json).
- v1 fork artifact `92a2783c…` was preserved only in `tmp/` (gitignored) by the previous lane; still not a
  committed record (this lane had no git): preserved as `tmp/storage.int8.v1.loom`.

## 2026-12-17 (second pass) — L1 emulator reader differential: R1 attn_split + R8 span_q1

Record: `records/l1-reader-int8.json` (pins, fixture shas, per-arm compare shas, controls).
Static derivation: `work/l1-reader/SCALE-ADDRESSING.md`. Claim level: **tested** — L1
emulator (gfx1151 preset) on synthetic fixtures; not content-level, not on-hardware.

### Result summary

| kernel | arm | verdict | pm Δ | pl Δ | po Δ | over-tol (tol 1e-3/2.5e-2/1e-2) |
|---|---|---|---|---|---|---|
| R1 g_ink_attn_split | int8 | PASS | 1.9e-06 | 1.4e-06 | 2.2e-05 | 0/0/0 |
| R1 g_ink_attn_split | fp8 control | PASS | 1.3e-06 | 1.3e-06 | 1.5e-05 | 0/0/0 |
| R8 g_ink_attn_split_span_q1 | int8 | PASS | 1.8e-08 | 4.5e-06 | 1.9e-07 | 0/0/0 |
| R8 g_ink_attn_split_span_q1 | fp8 control | PASS | 4.7e-08 | 4.1e-06 | 5.6e-07 | 0/0/0 |

Sensitivity (one f16 scale block perturbed; expected cells from the geometry):
R1 sensK changed {(9..11), sp12} pm {(10,12)}; sensV po-only (24 cells, pm/pl identical).
R8 sensK {(6..8), sp15} with the design-allowed argmax move at (7,15); sensV po-only at
{(15..17), sp5}, pm/pl bit-identical; sensF (FAR page 0) {(3..5), sp0}, pm unchanged.
Negative controls (corrupted oracle scale addressing vs clean outputs) — all FAIL as
required: R1 scb/block0/vplane/head → po over 14014/46421/49116/42973; R8 adds page0 →
22273. vplane is po-only in both arms, which is exactly the V-scale-path discriminator.

### What the differential found (not a kernel bug — an oracle bug, found fail-closed)

The first q1 oracle paired NEAR K/V slot (j, lane-half h) with page position `j+h`;
the kernel uses `2j+hf` (mask offsets `ko_idx = cr_2j + hf`, L46115+; page view
`[si, hf, kh, c, e]`; FAR staging `kv8_21 = si*2+hf`). The wrong mapping scores
positions {0..8} with duplicates and misses 9..15. Probe ladder that localized it:
single-key probe START=0 matched to 4.3e-9/0/0 (decode+dot+store+sentinels correct),
16-position zero-bias probe diverged po 0.886, sensK/sensV responses matched the
2j+h prediction exactly. Oracle corrected, never tuned to hide a mismatch: both arms
were mismatched before the fix and both pass after, at f32 rounding class.

Also recorded: no `ds_read`/`ds_write` in either compiled q1 arm — the backend lowered
the staged-LDS path to direct global loads (same data, different instruction shape).

### Pending kernels

R2 span, R3 direct, R4 listed, R5/R6 flash2 ts2/partial, R7 far, R9 q2, R10 q4 — not
attempted this pass. The q1 fixture/arg derivation (`gen_fixture_q1.py`, `oracle_q1.py`,
pool=1056 geometry, span metadata table) is reusable for q2/q4; R2 shares R1's
per-position structure. See `records/l1-reader-int8.json` → `pending`.

### Friction
- Unclear directions: none — the task's arg-table pointers were sufficient; the older
  arm_f_small arg tables were NOT reusable (different geometry: pool 128 vs 1056, info
  layout), re-derived from the live program's metadata reader, as the task allowed.
- Surprising defaults: numpy 2.x `np.array_equal(1d_array, scalar)` returns False on the
  shape check alone — it silently flagged all 31 inactive q1 splits until replaced with
  elementwise `==`. Two comparator bugs of this class briefly masked the real signal.
- Missing tooling: no L1 fixture generator existed for the span family; built from the
  program's metadata reader. Two probe runs (single-key, zero-bias) were the only way to
  separate decode from softmax-order from mapping errors — worth keeping as a pattern.
  Disclosure: two scratch files (`/tmp/.exp_before`, `/tmp/.exp_after`, oracle
  regeneration stability check) briefly landed in /tmp against the scratch rule; both
  removed in the same command, no artifact depended on them.

### Pre-existing findings
- `MASTER-PLAN.md` §5 literal-S2-text contradiction persists (carried from the g3 pass;
  unchanged by this lane).
- The q1 program's staged-LDS design is invisible in the compiled artifact (backend
  lowered it to global loads): any future LDS-occupancy claim about q1 must be made
  against the program IR, not the HSACO.

## 2026-12-17d — G6 instruction-mix proof: `g_ink_attention_flash2_far` base fp8 vs int8 (+ r1/q1 reuse)

Record: `records/g6-instruction-mix.json` (built by `work/g6-mix/build_record.py`).

### Files + shas
| artifact | sha256 |
|---|---|
| `work/g6-mix/compile/fp8__g_ink_attention_flash2_far.hsaco` (from `s52-restore-20261212/programs/patched.loom` `bad80905…`, `loom-compile --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attention_flash2_far --compile-report=details`) | `b7dd6dc7beb9b3bebb3b6527e9b3880cd4fc9b321eb3d76aa9a858e7bef39aea` |
| `work/g6-mix/compile/int8__g_ink_attention_flash2_far.hsaco` (from `out/llm.int8.loom` `adf6f0d0…`, same flags) | `3aecc00165e54a87e9aeed0ed0b5345a6a4535902a9a5267d0b5de83cfb45224` |
| both equal the hashes in `records/l1-compile.json` (`input:`/`output:` `g_ink_attention_flash2_far`) — the compiles reproduce the lane's pinned binaries | |
| `work/g6-mix/runs/fp8-t128/` (Dec-6 far fixture inputs copied: `q.raw 81b6a21a… info.raw 021b7080… tiles.raw 7186c614… origins.raw 1a2169d2… arena.raw 1e16e56d…`) | spec `37248b07d2a4b41e35a3264b455e6b612babcdfd444ffa9b09749de4045973d1` |
| `work/g6-mix/runs/int8-t128/` (same q/info/tiles/origins; `arena.raw` generated per the int8 layout at pool 1280: codes `(plane·1280+pos)·1024`, scales `1280·16384+plane·1280·64+pos·64`, rng 20261217) | `8abd5f9568cd779046328754399bef9a9b395af00aab511db1feb431f1b09805`, spec `5edca2d7307f067cb64c00b5568ed58e1945d98eab31c7d9a6f6bd9615bf347e` |

### Fixture / args
Both arms launched with **identical index args** `tokens=128, layer=0, context=1280, pool=1280`,
`grid=[8,8,1] workgroup=[768,1,1]` (= t/16 × 8 KV heads, matches the far launch signature in BOTH
programs), 13 args total. Bridge runs on venus gfx1151 (`QUAL=/home/austinsr/rocjitsu-venus
PRESET=gfx1151 HARNESS=…/harness-gfx1151 run_bridge.sh`), both **rc=0**,
`harness: ok kernel=g_ink_attention_flash2_far grid=[8,8,1] block=[768,1,1] args=13`; plugin
snapshot at `runs/<arm>/plugin-out/instruction-mix.log`; outputs written back
(`out.raw 1572864`, `far_m.raw 12288`, `far_l.raw 12288`, `far_end.raw 512`).
Shape caveat: this is the task-sanctioned **tokens=128** shape, not 8,192 — see *Pending*.

### Per-arm totals + decisive mnemonics (far t128)
| | base fp8 | int8 |
|---|---:|---:|
| plugin log | `work/g6-mix/runs/fp8-t128/plugin-out/instruction-mix.log` | `work/g6-mix/runs/int8-t128/plugin-out/instruction-mix.log` |
| dispatch | grid `[6144,8,1]` = 8×8 wgs × 768 thr, 64 wgs, 24 waves/wg | same |
| **wave-instructions** | **2,431,761** | **2,476,816** (+45,055, +1.85%) |
| families scalar/vector/matrix/lds/global/control | 939,803 / 699,165 / 24,576 / 65,344 / 151,496 / 551,377 | 939,008 / 668,120 / 24,576 / 65,344 / 199,120 / 580,648 |

Decisive mnemonics (static = `llvm-objdump` count in the compiled hsaco; measured = plugin executions at t128):

| mnemonic | fp8 static | fp8 measured | int8 static | int8 measured |
|---|---:|---:|---:|---:|
| `v_bfe_u32` (fp8/pack decode) | 192 | 64,512 | 160 | 49,152 |
| `v_cvt_f16_f32_e32` (f32→f16 pack) | 192 | 64,512 | 160 | 49,152 |
| `v_bfi_b32` (fp8 bit-splice) | 64 | 22,776 | **0** | **0** |
| `v_perm_b32` | 56 | 24,824 | 24 | 9,728 |
| `v_pk_mul_f16` / `v_pk_add_f16` (int8 code×scale dequant) | 0 / 0 | 0 / 0 | 0 / 0 | 7,680 / 7,680 |
| `v_cvt_f16_i16` / `v_cvt_f32_i32` / `v_cvt_pk_i16_f32` (G6-predicted) | 0 | 0 | 0 | 0 |
| `v_mov_b32_e32` | 116 | 62,631 | 254 | 113,608 |
| `scratch_load_b32` | 0 | 0 | 85 | 32,936 |
| `v_mul_f32_e32` | 194 | 43,098 | 192 | 72,900 |
| `global_load_b32` / `ds_load_b128` / `s_waitcnt` | 14/64/108 | 110,592/49,152/163,872 | 14/64/182 | 110,592/49,152/191,112 |

Corroboration at the r1/q1 shapes (existing l1-reader logs, analysed in place — this also covers the
"same comparison for q1" ask): r1 `g_ink_attn_split` 736,512 → 703,104 (**−4.5%**),
`v_bfi_b32` 12,288→0, `v_perm_b32` 12,288→0, replaced by `v_bfe_i32` 18,432 (0→18,432);
q1 `g_ink_attn_split_span_q1` 2,930,432 → 2,722,864 (**−7.1%**), `v_bfi_b32` 101,376→0,
`v_pk_mul_f16`/`v_pk_add_f16` 0→101,376 each, `v_perm_b32` stays 101,376.

### Interpretation
* **The fp8 software-decode signature is removed.** Its canonical forms are a paired
  `v_bfe_u32`+`v_cvt_f16_f32_e32` (exactly equal counts in every fp8 artifact — far
  64,512/64,512, static 192/192; r1/q1 in pure pack form `v_bfi_b32`+`v_perm_b32`) and the
  `v_bfi_b32` bit-splice itself. In the int8 far the `v_bfi_b32` is **gone (64→0 static,
  22,776→0 measured)** — acceptance's key item — and `v_perm_b32` drops 56→24 static /
  24,824→9,728 measured. In the r1 int8 kernel the whole pack family goes 12,288→0.
* **What replaced it, and its cost.** Direct f16 multiply on the packed form
  (`v_pk_mul_f16`+`v_pk_add_f16`, 7,680 measured in far, 101,376 in q1 int8), a larger
  `v_mov_b32_e32` (+51k in far) and 32,936 `scratch_load_b32` (register shuffling — the int8
  far still needs the same 238→209-vGPR dataflow), plus 27,240 extra `s_waitcnt`. The fp8
  residue in the int8 far (49,152 paired bfe+cvt) is the **Q staging f32→f16 pack**, which the
  int8 patch keeps by design (only KV e4m3 sites were transformed; `global_load_b32` matches
  the q buffer byte-for-byte in both arms).
* **Totals.** r1 −4.5%, q1 −7.1% (pure decode readers). At far t128 the int8 arm measures
  **+1.85%** (2,431,761→2,476,816): far's budget is dominated by Q staging and control, and
  the int8 static code carries ~7% more instructions per hot-loop body (2,393 vs 2,336
  disasm lines) while the hot path runs fewer packed-decode instances (49,152 vs 64,512).
  The G6 acceptance wording expects "total wave-instructions down" — for **far at t128 it is
  slightly up**, and the per-gain belongs to the pure-decode kernels; stated plainly rather
  than smoothed.
* **U5 settled:** `v_cvt_f16_i16` / `v_cvt_f32_i32` / `v_cvt_pk_i16_f32` measure **zero in
  every int8 artifact**; the gfx1151 backend lowers int8→float via `v_bfe_i32` (r1: 18,432)
  and the f16 `v_pk_*` forms, matching the plan's fallback assumption (f32-sitofp lowering),
  not its primary expectation.
* **Scaling with shape:** the removed fp8 instruction count is a pure function of decoded
  elements — static 192−160=32 paired decodes per unrolled far body + the `v_bfi_b32`/`v_perm_b32`
  forms; measured it scales with keys decoded per workgroup (t×24×128 elements: r1 12,288
  splices per 8 tokens → 101,376 per 1056-token q1 window → 22,776 per 128-token far). The
  true 8,192-token mix needs a pair compiled at pool ≥ 8,192.

### Pending
* **True 8k shape:** MASTER-PLAN G6 names `tools/c2/flash2-pgring-20261213/run-8k-base/` as the
  fixture — that directory does not exist in this checkout, and the pair's far binaries are
  pool=1280-compiled (max representable prefill 1,280), so t8192 requires a fresh pair compile at
  pool≥8192 (~100 MB q fixture per arm). Not run; recorded as pending rather than approximated.
* Output **equality** between arms at t128 is not claimed (the int8 arm decodes the fp8 fixture
  bytes as int8 codes+the fp8 bytes; the task scopes G6 to the instruction mix, not outputs).

### Friction
- **The pre-registered G6 fixture is missing.** `tools/c2/flash2-pgring-20261213/run-8k-base/` is
  cited by MASTER-PLAN but absent from the tree (and no `flash2-pgring-20261213` campaign dir
  exists); the task text also points at an `arm_f_small`-era fixture whose pool (1280) matches our
  far binary exactly, but whose existence pre-dates the pool parameterisation now recorded per-root
  in `records/l1-compile.json`. Reconstructing the shape from the launch signature worked; a
  committed per-root fixture-manifest for far would have saved the archaeology.
- **Per-root pool values are only reconstructible from binary sizes/specs** (far 1280, r1 128, q1
  1056): the compile record stores no `--config`, so cross-checking "which hsaco is THE base"
  depends on sha-matching archived compiles. An explicit `config_value` field in
  `records/l1-compile.json` would close this class of question.
- No other friction; the bridge flock honoured concurrent lanes and every compile/run was
  timeout-wrapped.

### Pre-existing findings
- `tools/c2/flash2-pgring-20261213/` (G6's pre-registered 8k fixture) referenced by MASTER-PLAN
  but not present in the checkout — filed in this section (candidate for the investigations queue).
- `records/l1-compile.json` omits the `--config`/pool value used per root (the same
  `patched.loom` compiles at different pool values per root); documented above.
