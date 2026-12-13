# rows-scoping-20261213 — is the q1 attention grid row-blind?

SCOPE only, no card, no serve. Question: does batching rows raise the KV read rate, or does the
attention grid have no row dimension (so more rows adds work inside workgroups, not workgroups)?

## Verdict

**The grid is not row-blind.** The parallel axis is the *span* (gridDim.x), the production launch
is `96 × rows × 8 × 64`, and each row contributes exactly one active length-1 span — so a row
**adds workgroups** (512 active + 48,640 dormant per row), with the per-workgroup work identical
across row counts. The "dead on the drawing board" objection is refuted at the structural level.
Whether the *hardware* raises the aggregate GB/s with rows is an empirical question this lane does
not settle (see §5).

## 1. The live grid (trace, 2026-12-12)

`tools/c2/apu-profile-20261212/analysis/decode_dispatches.csv`, kernel `g_ink_attn_split_span_q1`:

| grid | dispatches | rows | avg duration |
|---|---|---|---|
| `96 × 8 × 64` | 8 | 1 | 3.066 ms |
| `192 × 8 × 64` | 16 | 2 | 5.200 ms |
| `384 × 8 × 64` | 168 | 4 | 10.314 ms (152 real @ 11.399 ms avg, 16 all-dormant @ ~3 µs) |

Grid x = **96 × rows**, linear. 8 × 11.806 ms (median real dispatch) = 94.78 ms — the recorded KV
term of the 138.05 ms step. The 16 all-dormant 384-grid dispatches (~3 µs for 196,608 dormant
WGs) show the dormant filler costs ~0.03 % of a real dispatch on this hardware.

## 2. The kernel (deployed program `c8ab834b`, body read from `llm.loom` lines 45273-45936)

- `%span = kernel.workgroup.id<x>` (gridDim.x = span axis); `%kh = id<y>` (0..7); `%sp = id<z>`
  (0..63 splits). One WG = (span, KV head group, split).
- `%tok_0 = first + 0`, where `first` comes from the span packet (`g_gdn_span`, line 752):
  header `[count, eos, 0, 0]`, packets `[length, start, 0, row, first, 0, flags, top_k, 0]`.
  `first` is used **only as an index into the per-token buffers** (`q_in[tok]`, `r_in[tok]`,
  `pm/pl/po[tok]`) — it does not change how much KV work the WG does. The token identity is in
  the body, but the *work assignment* is on the grid: each active span is one row's token.
- Inactive spans (`span ≥ count` or `length ≠ 1`) fall through to `kernel.return` after the two
  metadata loads — this is the 95-per-row dormant population, and the emulator prices it (below).
- Per row per layer: `n_pages = pos/16 + 1` pages, split across the 64 z-WGs (`s_eff = 64`
  capped), each of the 8 head-group WGs reading its own KV slice (GQA 24 q-heads / 8 KV groups,
  `kpg[ri, hf, kh, c, c0]` with `kh = grid.y`): 2,048 B of KV per position, read **once** per row
  per layer across the 512-WG ensemble.

## 3. Static shape (no card; `loom-compile` 0.3.0, gfx1151)

`records/compile-static-20261213.json`. HSACO `9619538e…` bit-exact against the c1 lane's
registered base sha.

| | |
|---|---|
| VGPR / SGPR | **82** / **64** (peak live 81 / 66) |
| workgroup | 96 = 3 waves × 32 |
| occupancy | **100 %**, tier **16** (16 waves/SIMD, full) |
| limiting resource | **max_waves** |
| spills | 0 |
| LDS | **0 bytes** (`memory.local_bytes = 0`) |
| matrix/MFMA | 0 (shuffle-reduce ALU dots) |

The kernel is wave-limited and register-light: nothing in the static shape couples its throughput
to a row count — the row count enters only through the grid.

## 4. Emulator (rocjitsu, gfx1151 preset, harness-gfx1151)

Fixture: 1,024 keys/row (65 pages), layer 0, pool `R×1040`; generator
`work/gen_rows_fixture.py` (`7d6a5919…`), spec shas in the record. Four runs, all rc=0
(`records/emulator-rows-20261213.json`):

| shape | grid | WGs | wfs/wg | wave_instructions | per-active-WG instr | per-dormant-WG instr |
|---|---|---|---|---|---|---|
| rows4 active | 4×8×64 | 2,048 | 3 | 15,653,856 | 7,643.48 | — |
| rows4 prod | 384×8×64 | 196,608 | 3 | 46,005,216 | 7,643.48 | 156.0 |
| rows8 active | 8×8×64 | 4,096 | 3 | 31,307,712 | 7,643.48 | — |
| rows8 prod | 768×8×64 | 393,216 | 3 | 92,010,432 | 7,643.48 | 156.0 |

- **All totals are exactly ×2 from 4→8 rows** (wave_instructions and every instruction family);
  the per-active-WG instruction count is bit-identical. 8 rows adds workgroups, not iterations.
- **Instruction mix does not change**: same 76 mnemonics; per-active-WG family split is identical
  (vector 69.4 %, scalar 14.3 %, control 14.3 %, global 1.7 %, lds 0.22 %).
- Per active WG at this context: 129.84 global records ≈ 4,160 B of KV
  (65 pages × 4,096 B ÷ 64 splits); per dormant WG: 156 instructions (30 global = the two
  metadata loads) — dormant WGs are 99.0 % of the prod launch's WGs but 65.97 % of its
  wave_instructions at 4 rows, identical at 8 rows.
- sgprs/vgprs per the emulator's logging plugin: 106 / 88 (compile report: 64 / 82 — the
  emulator's logging counts differ; the compile report is the static source of record).

## 5. The bytes arithmetic for the 8-row shape (arithmetic, not a conclusion)

Pool ceiling (`docs/APU-POOL-CEILING-REVISIT-20261206.md`): 64 GiB bound = 4,194,304 positions;
the options table's largest 8-row shape at 64 GiB is **8 × 96K** (8 × 192K needs the 96 GiB
bound, ~69 GiB). KV per position = 2,048 B (K+V, all KV groups); 8 attention layers per step.

| shape | row-positions | KV bytes/step | time @ 132.75 GB/s | time @ 4 × 33.19 GB/s (per-row rate held) |
|---|---|---|---|---|
| 4 × 191,996 (measured) | 767,984 | 12.583 GB | **94.78 ms (measured)** | — |
| 8 × 98,304 (max at 64 GiB) | 786,432 | 12.885 GB | 97.1 ms | 48.5 ms |

(12.885 GB = 8 rows × 8 layers × 98,304 × 2,048 B; page-rounded 8×8×6,145×32,768 B = 12.887 GB —
same to 4 s.f. The 132.75 GB/s and the per-row 33.19 GB/s = 132.75/4 are the recorded rates of
the 4 × 192K deployment.)

The 8-row shape moves ~2.4 % more KV bytes than today's 4-row shape. At the recorded aggregate
rate its KV term is ~97 ms (≈ today's 94.78 ms); at a per-row rate held at 33.19 GB/s it is
~48.5 ms. Which of those two the hardware delivers is the remaining empirical question — it is a
measurement on the card (8 × 96K serve window), not a scoping result.

## 6. What this does not say

- It does not measure the 8-row rate on the APU (no serve, per the task).
- The third-party 1-row ~64 GB/s (1bit.gg, 2026-11-23) is a total-token-time rate
  (2.1 GB ÷ 32.57 ms), a lower bound on that deployment's KV-term rate; our per-row KV-term rate
  is 33.19 GB/s. The gap is consistent with either regime and is not resolved here.
- Emulator `wall_seconds` is host simulation time (14.3 s / 26.2 s), not a hardware proxy.

## Provenance

| file | what |
|---|---|
| `records/compile-static-20261213.json` | static shape, HSACO/report shas, c1 base-sha cross-check |
| `records/emulator-rows-20261213.json` | 4 runs: specs, rc, full counters, derived per-WG values, trace grid table |
| `q1.report.json` | `loom-compile --compile-report=details` output (5.3 MB) |
| `work/gen_rows_fixture.py` | deterministic fixture generator (layout comments cite the kernel body) |
| `work/q1.hsaco` | the compiled kernel (33,776 B) |
| `work/fixtures/rows{4,8}-{active,prod}/` | specs + raw buffers + plugin-out snapshots |

## Friction

- `run_bridge.sh`'s harness logs `grid_x × block_x` as the "grid" in throughput.log (4→384); the
  `workgroups` field is the only trustworthy launch dimension. Anyone comparing launch grids
  against the trace must not read that field.
- `loom-compile` with `--compile-report` but no `--format` writes the artifact (the HSACO) to
  stdout — the first compile attempt of this lane dumped 33 KB of binary into the terminal
  before the report flag was paired with a redirect.
- The kernel's `%wave` assume range is `[0,2)` while the WG is 3 waves and the `%hd` assume is
  `[0,23)` (3 heads × 8 groups): the stale wave range is harmless here (all three waves store
  heads) but would mislead a future static analysis that trusts the assume ranges.
- The c1 fixture `.raw` payloads are not in the repo (only manifests/specs), so a new multi-row
  fixture had to be regenerated from the kernel body rather than extended from a registered shape.
