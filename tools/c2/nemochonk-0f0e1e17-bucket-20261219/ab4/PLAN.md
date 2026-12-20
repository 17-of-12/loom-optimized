# ab4 — CPU-only ablation prep for D1 and D2' (nemochonk@0f0e1e17, bundle A)

Date: 2026-12-19 (UTC). Scope: CPU/venus only — no card, no `loom-serve`, no ssh to strix.
All artifacts: `ab4/` (scripts + compile outputs) and `records/` (machine-readable status).
Plan source: `PLAN-ARCHITECT-v2.md` (post reviewer pass 2); review record: `PLAN-REVIEW.md`.

## What is done here (CPU, evidence on disk)

### D2' static pre-check — `static_d2p.sh` + `records/d2p-static.json`
Six pinned roots compiled with the **0.3.0** loom-compile (`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`),
target `amdgpu:gfx1151`, `--compile-report=details`; all rc=0; reports under `ab4/compile/`.

| root | file | VGPR (final/peak) | SGPR | LDS | occ % | limiting | next-tier VGPR |
|---|---|---|---|---|---|---|---|
| `@nc_moe_pf_up_tm128_t6` | `kernel/nc_moe_mxfp4_pf.loom` | 192 / 189 | 40 | 20,480 | 50 | vgpr | <= 168 |
| `@nc_moe_pf_dn_tm128_f16ys` | `kernel/nc_moe_mxfp4_pf.loom` | 160 / 141 | 48 | 34,816 | 56 | vgpr | <= 144 |
| `@nc_moe_mxfp4_up_act_t6_b16` | `kernel/nc_moe_mxfp4_dec.loom` | 70 / 70 | 20 | 0 | 100 | max_waves | — |
| `@nc_moe_mxfp4_dn_km_sk2_w16` | `kernel/nc_moe_mxfp4_dn_km.loom` | 64 / 57 | 32 | 8,192 | 100 | max_waves | — |
| `@nc_t8e_moe_in_t4` | `kernel/nc_linear_t8de.loom` | 116 / 98 | 30 | 16,384 | 75 | vgpr | <= 96 |
| `@nc_t8d_shdn_latup_t8` | `kernel/nc_linear_t8.loom` | 120 / 95 | 18 | 8,448 | 75 | vgpr | <= 96 |

Workgroup per root (`records/d2p-static.json` `workgroup_flat`): pfup 256, pfdn 512, upact 64,
dnkm 512, t8e 256, t8d 128. Only the 0.3.0 reports are committed for this lane; the
0.2.0/0.3.0 agreement claim is not retained (no committed 0.2.0 reports on disk).

**Arm (ii) LDS consequence (verified against the 0.3.0 numbers):**
- UP: 20,480 + 32,768 (f16 double buffer) = 53,248 B <= 64 KB/CU → fits; WG/CU drops 3 -> 1.
- DN: 34,816 + 32,768 = 67,584 B > 64 KB/CU → does NOT fit → DN arm (ii) must use the
  64-row slice (58,368 B) or arm (iii) VGPR decode-prefetch.
These are expectations for the arm compile reports; the arms are not built yet (card-phase design).

### D1 ab1 — `ab1_quant_error.py`
- **Layout part (run, PASS, rc 0):** pinned-source anchors verified by grep
  (stride 1,671,168 x7 in dec.loom; scale offset 1,572,864 x3 dec.loom + x2 pf.loom;
  q8_0 views 13,369,344 / 2,506,752 / 3,145,728 in nc_verify.loom; router staged
  6,291,456 -> 3,145,728 in nc_weights.loom) and closing arithmetic:
  shared 16,384 rows x (384+24) = 6,684,672 = half the pinned 13,369,344 view;
  lat 6,144 rows x (192+12) = 1,253,376 = half of 2,506,752;
  router 8,192 rows x (96+6) = 835,584 (3.76x of the current 3,145,728 table —
  the current router format is not the shared/lat q8_0 row layout, no 1/2 claim made).
- **Quant-error part: `not_attempted` locally.** Requires the real GGUF shards
  (strix-play paths, sha256-pinned from `model.json.lock`, re-hashed on host 2026-12-19):
  `.../UD-Q4_K_XL/NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL-00001-of-00002.gguf`
  (`acaa1922…`) and `-00002-of-00002.gguf` (`c874ab8b…`). The script verifies the shas
  before use (fail closed), dequantizes GGML Q8_0 — 32-element scale-first blocks,
  2 B little-endian `ggml_half d` + 32 int8 = **34 B/block** (bit-exact against the
  local gguf module's `Q8_0.dequantize_blocks`; the pinned views close exactly on this
  layout: 13,369,344 B = 16,384 rows x (768/32) x 34 and 2,506,752 B = 6,144 rows x
  (384/32) x 34; the earlier 256-element / 260 B / data-first / f32-d assumption does
  not close on any pinned view and is removed) — and requantizes MXFP4 (per-32 E8M0,
  e4m3fn RNE — the earlier
  "independent bit-level oracle, 0 mismatches on 89,136 values" claim is NOT retained: no
  committed test/output substantiates it, and it is not part of the gate) and reports
  per-tensor rel_rms + GEMV relative
  error against the pre-registered gate **rel_rms <= 0.05 and GEMV <= 0.03**
  (PLAN-ARCHITECT-v2 D1 ab1 line). The plain per-32 E8M0 scheme is an error UPPER bound for
  the shipped 2-bit E8M0-delta variant (`dec.loom:1068,1172-1190`).
- **Self-test (`--selftest`, committed output `records/ab1-selftest-20261219.txt`, run
  2026-12-20, PASS, rc 0, 34 checks):** synthetic 32-element Q8_0 block roundtrips (exact: d=0.25f16
  x 32 codes; 2x64 tensor, 4 blocks, scales {-0.1875, 2.0, 2**-10, 0.0}), pinned-view
  closing arithmetic (34 B form closes; the removed 260 B form would be 12,779,520 B,
  not 13,369,344 B), fail-closed refusals (cols=31 -> not a multiple of 32; raw 33 != 34;
  raw 34 != 68 one short block; 36 B/block f32-d form named and refused), the
  `not_attempted` behavior with the required inputs named (shards absent on this host),
  the zero-match refusal (the 2026-12-19 vacuous-pass fix, worst_rel_rms None), and —
  added 2026-12-20 — the real installed `gguf` module: `GGML_QUANT_SIZES[Q8_0] == (32, 34)`
  pin, the Reader API surface, synthetic GGUFs written with the installed `GGUFWriter`
  (raw Q8_0 tensors) read back with the real `GGUFReader` (`rd.tensors` iteration, Q8_0
  matching, F32 type filter, regex filter, byte-exact uint8 handoff, dequant of the
  planted values), the real-Reader positive exact-requant path (worst rel_rms 0.0 /
  GEMV 0.0, matched-count fields recorded), the real-Reader zero-match refusal (0 of 2,
  pattern + count + actual Q8_0 names in the record), a real-Reader gate violation
  (worst rel_rms 0.05861 > 0.05 -> ok/pass False -> rc 1), streaming-sha digest
  equivalence (8 MiB default / 1 KiB x293 / empty), all 8 `exit_code_for` branches, and
  None-safe `worst_rel_rms` formatting.
  Dequant guard: `cols % 32 == 0` and raw length `== rows * (cols//32) * 34`, else
  ValueError with the exact numbers.
- **Exit contract (2026-12-20, fail closed — `exit_code_for`, all branches selftested):**
  layout miss -> 1; `--layout-only` -> 0; `not_attempted` (named reason) -> 0;
  `refused` -> 1; `ok` + pass True -> 0; **`ok` + pass False (completed run failing the
  pre-registered gate) -> 1** — the 2026-12-19 "0 = completed" contract is replaced;
  unknown status -> 1.
- **Router top-10 selection agreement: NOT RUN.** Design in the script docstring:
  agreement fraction + boundary rank correlation between q8_0 and MXFP4 router GEMVs on an
  instrumented x_shortcut capture. No capture and no calibrated reference exist yet
  (PLAN-REVIEW pass 2); thresholds to be fixed before any router deployment.

> **2026-12-20 Bundle A — qwen-reviewer D1 blockers fixed in `ab1_quant_error.py`**
> (CPU lane; no card, no shard copies, no ssh): (1) **Reader API** — tensor iteration now uses
> the installed `gguf` module's real Reader API (`rd.tensors` of `ReaderTensor`: `.name`,
> `.tensor_type` with exact `GGMLQuantizationType` comparison, `.shape` raw dims
> innermost-first with leading dims folding into rows, `.data` raw uint8 row-major); the old
> `get_tensor_names()`/`get_tensor(name)`/`.dtype.name` calls do not exist on that module and
> are removed; index-based `get_tensor(i)` verified present. Selftest cases 6–10 cover this
> behaviorally with `GGUFWriter`-built / `GGUFReader`-read synthetic GGUFs (incl. byte-exact
> uint8 handoff and F32 type filtering). (2) **Streaming sha** — pinned-sha verification
> streams each shard in bounded 8 MiB chunks (`sha256_file`) instead of `.read()`-ing a
> ~26 GiB shard; case 11 proves digest equivalence vs `hashlib.sha256`. (3) **Fail-closed exit
> contract** — see `exit_code_for` above; a completed run failing the pre-registered gate now
> exits 1. (4) `worst_rel_rms=None` formats as `null` (case 13), and the zero-match record names
> the pattern, the 0-of-N count and the shards' actual Q8_0 tensor names so a subset gate cannot
> pass silently. Selftest 34 checks PASS rc 0; `--layout-only` rc 0; default run rc 0
> (not_attempted on this shard-less host). `records/ab1-selftest-20261219.txt` +
> `records/ab4-cpu-status.json` refreshed in place.

## What remains card-only (not attemptable in this lane)

| item | why card-only | next command (when a lease exists) |
|---|---|---|
| D1 ab1 quant-error on real weights | shards live on strix-play (no ssh/copy here) | run `ab1_quant_error.py` on the host holding the sha-verified shards (2026-12-20: a zero-Q8_0-match now refuses with rc 1 and lists the actual Q8_0 names; a gate failure exits 1) |
| D1 G1 kernel tests | `ab_kernel.py` runs kernels against the device | per `ab_kernel.py` harness (T=1/T=8 + all glue + stage shapes) |
| D2' arm builds + G1 | arms modify the pf kernels; verdict is a single-kernel A/B | build arms, `ab_kernel.py`, then **separately leased** ABBA block |
| D1 G2-G4 | golden token-by-token, agent gate, LEVEL=dev gates.sh | standard campaign gates on a leased block |
| D2' ABBA end-to-end | card window | `ab_perf.py` ABBA, complete `profile_stats.py`, restore/verify |
| Router capture | instrumented x_shortcut serve on the card | card-facing instrumentation, then agreement test |

**Card-candidate order (plan v2):** D1 is the A5/A6 first window; D2' is a **separately
leased block**, not the same single-block A5. Before ANY card window:
`/home/user/projects/lean-kernel/scripts/opt-preflight.sh --package nemochonk --card --owner <lane> --deck-sha <sha>`
plus `window-lease.py`. **Current state: preflight REFUSES** — upstream moved to
`d7abdb56` (Main #10c, 2026-12-19T20:15:33Z) during this lane, so pin `0f0e1e17` is STALE;
rebase onto the new revision before any window (records here are valid for 0f0e1e17 only).

## File map
- `ab4/static_d2p.sh` — committed D2' static pre-check (0.3.0, fail-closed, deterministic)
- `ab4/compile/{pfup,pfdn,upact,dnkm,t8e,t8d}.{hsaco,report.json,log,rc}` — 0.3.0 outputs
- `ab4/ab1_quant_error.py` — committed ab1 (layout + quant-error + router-design placeholder; `--selftest` for the Q8_0 layout + reader-API + streaming-sha + exit-contract guards; 2026-12-20 reader/streaming/exit fixes)
- `records/d2p-static.json` — D2' static summary (generated by the script)
- `records/ab1-selftest-20261219.txt` — committed `--selftest` output (Q8_0 layout regression guard)
- `records/ab4-cpu-status.json` — checkpoint-2 status + next card-facing commands
- `ab4/PLAN.md` — this file
