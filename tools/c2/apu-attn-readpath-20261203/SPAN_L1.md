# `g_ink_attn_split_span_l1` — the kernel a four-row decode step actually runs

Closes the gap left by `FINDINGS.md` (which read `@g_ink_attn_split`, the **one-row** kernel) and
`DISASM.md` (ISA for that same one-row kernel). Everything below is `@g_ink_attn_split_span_l1`.

Source: `llm.loom` **sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 83,682
lines** — the same file (same hash) the two earlier dispatches read, taken from the venus-side copy
`/tmp/apu-attn/llm.strixplay.loom`. IR line numbers are that file; everything else is an instruction
offset in this kernel's `.text` from `llvm-objdump -d --mcpu=gfx1151` (symbol base `0x1000`).

## 1. Which kernel a four-row step executes

`llm.loom:50969–50972` (all four are compile-time constants from the card config):

```
50969:   %single = index.cmp eq, %t, %c1 : index
50970:   %gemm = index.cmp uge, %t, %c64 : index
```

`llm.loom:52619–52628` (the non-gemm arm; the gemm arm at :52613–52618 runs the flash2 templates and
never reaches these kernels):

```
52619: } else {
52620: scf.if %single {
52621: kernel.launch @g_ink_attn_split[%t](...)
52622: } else {
52623: %one_per_span_0 = index.cmp eq, %t, %spans : index
52624: scf.if %one_per_span_0 {
52625: kernel.launch @g_ink_attn_split_span_l1[%spans](...)
52626: } else {
52627: kernel.launch @g_ink_attn_split_span[%spans](...)
```

So the selection is three predicates, in order:

| condition | kernel | grid x |
|---|---|---|
| `t >= 64` (`%gemm`) | `sel_f2_*` flash2 templates (:52614–52615) — neither split kernel | — |
| `t == 1` (`%single`) | `g_ink_attn_split` | `%t` |
| `t == spans`, `t > 1` | **`g_ink_attn_split_span_l1`** | `%spans` |
| `t != spans`, `t > 1` | `g_ink_attn_split_span` | `%spans` |

`%spans` is not in the program text; it is a card config key,
`llm.loom:50931` `config.decl @llm.spans : %value: index where [range(%value, 1, 8192)]`, read at
`:50939 %spans = config.get @llm.spans`. **At t=4 `spans` is 4** (one span per row: `g_ink_attn_split_span_l1`
takes token `%first+0` and nothing else — `:24595 %tok_0 = index.add %first, %c0` — while its
sibling `g_ink_attn_split_span` loops `scf.for %cb = [%c0 to %length step %c4]` over up to four
tokens, :24145). Probes in this tree set `spans = tokens = 4`
(`tools/c2/fulladv_walk.py:25 CFG_DEFAULTS = {"tokens": 4, "spans": 4, ...}`,
`tools/c2/gen_checks25.py:278–386` exercises `span_l1` at `spans=4`), and the 4×192K window served
`rows 4`.

`256` is **not** in the grid x dimension and not `spans`: it is `%cS`, the split-K span count
(`:24544/%cS = 256`, `%s_eff = min(ceil(n_keys/8), 256)`, `:24608–24611`), the **z** dimension.

## 2. Build

```
loom-compile llm.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
  --root=@g_ink_attn_split_span_l1 --output=span_l1.hsa \
  --compile-report=details --compile-report-output=span_l1.report.json
```

`loom-compile` 0.3.0 (`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`), 0.13 s, no diagnostics.
`--root` prunes the module to this one kernel; the report carries `"function":
"g_ink_attn_split_span_l1"` and `"lowered": "g_ink_attn_split_span_l1"`.

| quantity | value | source |
|---|---|---|
| hsaco | **17,392 B** | `ls`, report `artifact_size` |
| `.text` | `0x1000–0x3263`, **8,804 B** (`0x2264`) | symtab `g_ink_attn_split_span_l1`, report `emission.code_byte_count` |
| instruction count | **1,571** — one listing line per instruction, each line's encoding width checked against the next address (1,571/1,571 agree); **285** of them print as `.long` because this objdump build's gfx1151 decoder does not name the opcode, not because they are unknown code | `span_l1.gfx1151.lst` |
| compiler's own tally | `emission.instruction_count: 1406`, `code_byte_count: 8804` — 165 fewer than the listing; not reconciled here (the report is a descriptor count, and the listing has 237 `s_delay_alu` + 285 `.long` among its 1,571) | report `emission` |
| registers | **75 VGPR** (peak live 76), **38 SGPR**, 0 spills | report `target_resources` |
| occupancy | 100 %, `limiting_resource = max_waves`, 16 subgroups/SIMD | report `target_resources` |
| memory | `{"private_bytes": 0, "local_bytes": 0}` — **no LDS, no scratch** | report `memory` |
| barriers | `execution_barrier_count: 0` | report `static_instruction_mix` |
| loads / stores | `global_load_count: 23` (`global_load_byte_count: 204` per lane), `global_store_count: 6` (48 B) | report `static_instruction_mix` |

Full listing: [`span_l1.gfx1151.lst`](span_l1.gfx1151.lst) (1,577 lines, committed).

### Instruction histogram (every instruction, 1,571 lines)

| mnemonic | count | | mnemonic | count | | mnemonic | count |
|---|---|---|---|---|---|---|---|
| `.long` (unnamed opcode) | 285 | | `v_lshl_add_u32` | 28 | | `s_mul_hi_u32` | 7 |
| `s_delay_alu` | 237 | | `v_add_co_ci_u32_e64` | 27 | | `v_cselect_b32` | 7 |
| `v_bfi_b32` | 96 | | `s_cbranch_scc0` | 26 | | `s_lshl_b32` | 6 |
| `s_mov_b32` | 89 | | `v_pk_mad_u16` | 24 | | `v_permlanex16_b32` | 6 |
| `v_perm_b32` | 72 | | `v_add_f32_dpp` | 24 | | `v_add_f32_e32` | 6 |
| `v_mov_b32_e32` | 68 | | `v_fma_f32` | 24 | | `s_load_b32` | 5 |
| `v_lshlrev_b32_e32` | 67 | | `s_branch` | 23 | | `s_cmp_lt_u32/i32` | 5+5 |
| `v_and_b32_e32` | 61 | | `s_waitcnt` (plain) | 21 | | `s_lshr_b32` | 4 |
| `v_cndmask_b32_e32` | 45 | | `v_lshrrev_b32_e32` | 14 | | `s_min_i32` | 4 |
| `v_fmac_f32_e32` | 38 | | `s_cmp_lg_i32` | 14 | | `v_dual_max_f32` | 4 |
| `s_add_u32` | 32 | | `s_addc_u32` | 14 | | `global_store_b32` | 4 |
| `v_mul_f32_e32` | 31 | | `global_load_b32` | 13 | | `s_load_b256` | 2 |
| | | | `v_or_b32_e32` | 12 | | `s_load_b64` | 2 |
| | | | `v_max/sub_f32_e32` | 12+12 | | `s_and_saveexec_b64` | 2 |
| | | | `v_exp_f32_e32` | 12 | | `s_nop` / `s_mov_b64` / `s_lshl_b64` | 2 each |
| | | | `s_sub_u32` | 10 | | `global_store_b128` | 2 |
| | | | `v_dual_mul_f32` | 10 | | `s_waitcnt_depctr` | 8 |
| | | | `global_load_b128` | 9 | | `s_waitcnt_vscnt` | 1 |
| | | | `s_cselect_b32` | 7 | | `s_endpgm`, `v_rcp_f32_e32`, `v_readfirstlane_b32`, `v_mad_u32_u24`, `global_load_b64`, `s_or_b32`, `s_max_i32`, `s_cmp_eq_i32`, `v_dual_fmac_f32`, `v_dual_mov_b32`, `v_cvt_f32_u32_e32`, `v_cvt_u32_f32_e32`, `s_cmp_le_u32`, `v_dual_add_f32` | 1 each |

Reading of the mix: **192 instructions (96 `v_bfi_b32` + 72 `v_perm_b32` + 24 `v_pk_mad_u16`) are
fp8-E4M3→f32 expansion** — the cost of reading `vector<4xf8E4M3>` (4 B/lane); 237 `s_delay_alu` +
68 `v_mov_b32_e32` are the scheduler's own filler; only 23 instructions are global loads.

## 3. Grid, coverage, workgroups per step

`llm.loom:24546` `workgroups(%spans, %cKH, %cS) workgroup_size(%lanes, %c1, %c1)` with `%cKH = 8`,
`%cS = 256`, `%lanes = 96` → **grid (4, 8, 256) = 8,192 workgroups of 96 lanes = 3 waves** for a
four-row step, per dispatch.

Every one of the 8,192 is active at 192K: `:24608 %s_need = index.div %nk7_b, %c8` =
`ceil(191,971/8) = 23,997`, `:24609 %s_eff = index.min %s_need, %cS` = **256**, `:24611 %sp_active =
index.cmp ult, %sp, %s_eff` is true for all `sp`. Coverage per workgroup (`:24613–24620`):
`chunk = floor((n_keys + s_eff − 1)/s_eff)` = **750 positions** at the measured depth 191,971
(768 at a full 196,608) — 256 × 750 = 192,000 ≥ n_keys, so the (span, kh) slice is covered once.

Per decode step: 8 full-attention slots (`%fslot_* = 0…7`, `:52602, :54160, :55713, :58017, :60328,
:62655, :64968, :66537`) each launch this kernel once (8 launch sites, :52625…:81573) → **65,536
workgroups per four-row step**, each walking 750 positions.

## 4. The loads: 23 total, all three waves issue them

| site | offset | width | what | per lane |
|---|---|---|---|---|
| `0x10F4` | — | `b128` | `%qr_0` q vector (`:24599`) | 16 B |
| `0x111C`,`0x1124`,`0x112C`,`0x1134` | 0/16/32/48 | `b128` ×4 | `%r16_0` rel-bias row (`:24601`) | 64 B |
| `0x1230` | +32 | `b64` | `@g_gdn_span` packet, once per workgroup (`:18062–18065`) | 8 B |
| `0x12E8` | 0 | `b32` | **page map** `view.load %map[%page]` (`:53`) — once per 16 positions | 4 B |
| **`0x13D0`** | 0 | `b32` | **K**, near path (`:24648`) | 4 B |
| **`0x15E0`** | 0 | `b32` | **V**, near path (`:24652`) | 4 B |
| `0x181C`,`0x1824`,`0x182C`,`0x1834` | 0/16/32/48 | `b128` ×4 | rel-bias table `view<1024x16xf32>` (`:24662`) | 64 B |
| **`0x1A08`** | 0 | `b32` | **K** j+0, full-page loop | 4 B |
| **`0x1BA8`** | +1024 | `b32` | **K** j+1 | 4 B |
| **`0x1D60`** | +2048 | `b32` | **K** j+2 | 4 B |
| **`0x1F18`** | +3072 | `b32` | **K** j+3 | 4 B |
| **`0x2148`** | 0 | `b32` | **V** j+0, same loop | 4 B |
| **`0x22E8`** | +1024 | `b32` | **V** j+1 | 4 B |
| **`0x24A0`** | +2048 | `b32` | **V** j+2 | 4 B |
| **`0x2658`** | +3072 | `b32` | **V** j+3 | 4 B |
| **`0x2C18`** | 0 | `b32` | **K**, boundary path (`:24797`) | 4 B |
| **`0x2E30`** | 0 | `b32` | **V**, boundary path (`:24801`) | 4 B |

Counts: 13 × `global_load_b32` + 9 × `global_load_b128` + 1 × `global_load_b64` = **23** =
report `global_load_count`; 13×4 + 9×16 + 8 = **204 B per lane** = report
`global_load_byte_count`. Every one of them is `global_load_b32` 4 B/lane = **128 B/wavefront,
one 128 B line, 4×32 B sectors, fully used** (32 lanes × 4 contiguous B; `%lane` is the only
per-lane term, `view<8x32x4xf8E4M3>` `[%kh, %lane, %c0]`, `:24704–24705`).

**All warps, no gate.** The sibling parked 2 of 3 waves at a barrier and gated its loads behind
`index.cmp eq, %wave, %c0`. This kernel has **no gate at all**: `grep -c '\ts_cbranch_execz'` = 0,
`grep -c '\tv_cmp'` = **0** (there is no vector compare and no exec-mask branch in 1,571
instructions), no `s_barrier`, no `ds_*`. And the KV address contains no wave term: `%hd = kh*3 +
wave` (`:24579`) feeds only q/r, and in the listing the wave value (`v5 = v0 >> 5`, `0x1018`) is
consumed at exactly five places — `0x1070` (hd), `0x10BC` (q address), `0x10FC` (r address),
`0x3154`/`0x31FC` (the po/pl epilogue stores) — and never by a KV address.

**Consequence, and it is a finding in its own right:** because `%kc[%kh, %lane, %c0]` has no `%wave`
or `%hd` term, the three waves of a workgroup issue **byte-identical** KV addresses. A workgroup
therefore moves 3 × 128 B of requests per position-plane to fetch 128 B of unique data; the 2
redundant requests are cache traffic (merged or L1 hits), not DRAM, but they are full
`vmcnt(0)`-drained stalls each (below).

## 5. Bytes per position, K/V in the same iteration

`%pos_bytes = 1024` (`:24587`), `%plane_stride = pool * 1024` (`:24588`). Per KV position per plane
this workgroup reads **32 lanes × 4 B = 128 B** (one of the eight `kh` slices of the 1024 B position);
both planes read = **256 B per position per workgroup**. K and V are the same `ko` + `%plane_stride`
(`:24646/:24650`, `:24700–24723`), so **K and V are read in the same iteration** — in the full-page
loop all four K loads (`0x1A08…0x1F18`) are issued before all four V loads (`0x2148…0x2658`), i.e.
one pass, no second walk, no second map read.

Requested bytes per dispatch = 8,192 × 750 × 256 B = **1.573 GB**; unique bytes = 4 rows × 191,971
positions × 2 planes × 1024 B = **1.573 GB** — i.e. requested = unique. The 4 spans are 4 different
rows, so there is **no cross-span redundancy** and each 128 B request is a real DRAM line.

## 6. Where `s_waitcnt` sits — a full drain after every single KV load

`grep -c '\ts_waitcnt'` = 30 (21 plain, 8 `s_waitcnt_depctr`, 1 `s_waitcnt_vscnt`). Loads and waits in
the hot loop, in address order:

```
0x1A08  global_load_b32 v39, v[46:47], off
0x1A10  s_waitcnt vmcnt(0)                 <- 1 instruction after the load
0x1BA8  global_load_b32 v45, v[46:47], off offset:1024
0x1BC8  s_waitcnt vmcnt(0)                 <- 4 instructions after
0x1D60  global_load_b32 v51, v[46:47], off offset:2048
0x1D80  s_waitcnt vmcnt(0)
0x1F18  global_load_b32 v46, v[46:47], off offset:3072
0x1F38  s_waitcnt vmcnt(0)
0x2148  global_load_b32 v2,  v[40:41], off            (V j+0)
0x2150  s_waitcnt vmcnt(0)                 <- 1 instruction after
0x22E8  global_load_b32 v29, v[40:41], off offset:1024
0x2308  s_waitcnt vmcnt(0)
0x24A0  global_load_b32 v57, v[40:41], off offset:2048
0x24C0  s_waitcnt vmcnt(0)
0x2658  global_load_b32 v40, v[40:41], off offset:3072
0x2678  s_waitcnt vmcnt(0)
```

**N = 0 in every case: a full drain, 1–4 instructions after each load, inside the innermost body.**
The near path drains at `0x13D8` and `0x15E8` (1 instruction after each), the boundary path at
`0x2C20` and `0x2E38` (1 instruction after each), and the map read at `0x1308`. The compiler's own
accounting agrees — report `wait_plan`: `{"action_count": 31, "full_drain_count": 27,
"partial_wait_count": 4, "max_outstanding_before": 5, "max_full_drain_outstanding_before": 1}`, and
`wait_reason_summary_rows` attributes 18 of the vmem_load waits to `amdgpu.ssa_use`, 1 to
`amdgpu.loop_entry_conservative_ssa_use`.

**This is a scheduling choice, not a data dependency, and the listing proves it.** The IR already
issues all eight loads before any use (`:24705–24723` load K0..K3 then V0..V3; the first `extf` is
`:24724`). The backend nonetheless splits the group. The one place it does *not* split is the 4 ×
`b128` bias row: `0x181C 0x1824 0x182C 0x1834` back-to-back, then `0x183C s_waitcnt vmcnt(3)`,
`0x1858 vmcnt(2)`, `0x1874 vmcnt(1)`, `0x1890 vmcnt(0)` — 4 outstanding, drained incrementally. Same
for q+r in the prologue: 5 × `b128` then `0x1154 s_waitcnt vmcnt(4)`. So the scheduler *can* keep a
load group open; it chooses not to for the KV loads.

## 7. LDS and barriers

`report.memory = {"private_bytes": 0, "local_bytes": 0}`, `local_memory_count: 0`,
`execution_barrier_count: 0`; `grep -c '\tds_'` = 0, `grep -c '\ts_barrier'` = 0. **0 B LDS and 0
barriers per workgroup, per position, per anything.** This kernel does not stage KV through LDS at
all: loads go to VGPRs and are consumed there. The sibling's 4,096 B one-page buffer, its two
barriers and its `load → ds_write` chain (FINDINGS H1/H2) **do not exist in the kernel that runs at
four rows** — H1 and H2 are dead hypotheses for this workload.

## 8. The page map: once per page

One call site, `:24635 %ko_base = func.call @g_kv_offset8(...)` per page, inlined to a single
`global_load_b32` at **`0x12E8`**, then `v_lshl_add_u32 v3, v3, 4, v36` (`0x130C`) = `physical * 16 +
within-page` (`:56–58`). That instruction sits inside the page loop, whose condition is
`0x1250 s_cmp_lt_i32 s5, s13` and whose back edge is `0x30DC s_branch → 0x1250` (body `0x125C–0x30DC`);
the position loops inside it reuse `%ko_base + j*1024` (`0x1A08` + immediate `1024/2048/3072`). So:
**the map is read once per 16 positions, never per position**, and K/V share that one read. The
`g_gdn_span` packet `b64 @ 0x1230` is hoisted further still — once per workgroup.

## 9. Loop map (for anyone re-reading the listing)

| region | address range | instructions | loads | waits |
|---|---|---|---|---|
| near (`%near_pg`) per-position loop | cond `0x1330`, body `0x133C–0x194C` | 283 / position | K `0x13D0`, V `0x15E0`, bias ×4 `0x181C–0x1834` | `vmcnt(0)` ×2, `vmcnt(3..0)` ×4 |
| far, full 16-position page, **4× unrolled** | `0x196C–0x2B70`, back edge `0x2B70 → 0x196C` | **783 / 4 positions = 196 per position** | 8 (`0x1A08…0x2658`) | 8 × `vmcnt(0)` |
| far, boundary page (`n_in_pg < 16`) | `0x2B7C–0x30D4`, back edge `0x30D4 → 0x2B7C` | 243 / position | K `0x2C18`, V `0x2E30` | `vmcnt(0)` ×2 |
| page loop over everything | `0x125C–0x30DC`, back edge `0x30DC → 0x1250` | 1,371 | 17 | 24 |

Which path a page takes: `:24690 %full_pg = index.cmp eq, %n_in_pg, %c16` → the 4× path (`0x195C
s_cmp_eq_i32 s20, s1` = 16, `0x1964 s_cbranch_scc0 → 0x2B78` otherwise); the near path is `:24641
%near_pg` = "page reaches past `%pos_0`, or within `%cEXT = 1024` of it" (`:24637–24641`). At 192K
only the last span's chunk (750 positions < 1,024) is near, i.e. ~0.4 % of pages; the boundary path
runs on the last page of each slice.

## 10. Verdict on 65 GB/s: what bounds MLP

**The per-load `vmcnt(0)` does.** Each wave has exactly **one** 128 B request outstanding at any
instant, by construction, at the 8 addresses in §6 (`0x1A10, 0x1BC8, 0x1D80, 0x1F38, 0x2150,
0x2308, 0x24C0, 0x2678`), plus `0x13D8/0x15E8/0x2C20/0x2E38` on the cold paths. Eight independent
loads are available per iteration in the IR and the registers exist (75 VGPR, no spills), so the
MLP ceiling is **1 per wave**, never 8.

Machine-wide that is `resident_waves × 128 B`: 75 VGPR and 3 waves/workgroup with
`resident_subgroups_per_simd = 16` gives ≤640 waves = **80 KiB of KV in flight at 100 % wave duty
cycle**, less at realistic duty. 65 GB/s at 80 KiB ⇒ **~1.2 µs per request**; at a 300–400 ns
latency the same code would deliver ~200+ GB/s. So the drain bounds MLP, but whether it alone
*explains* 65 GB/s depends on a latency I did not measure.

What the code does **not** do, and therefore cannot be blamed:

- It does not waste bytes: every KV request is one aligned 128 B line, 4/4 sectors used, and
  requested = unique (§5).
- It does not over-read: 256 B per position per workgroup, K and V in one pass (§5).
- It is not barrier-, LDS- or wave-gated (§4, §7), and does not re-read the page map (§8).

Two further candidates the ISA points at, in order, if the drain turns out to be only part of it:

1. **3× duplicate requests.** All three waves load the same 128 B line (§4). If those land on three
   different SIMDs' L1 paths they each take a miss + full drain, so two-thirds of the 13 KV load
   sites' stalls fetch nothing new. This is the single largest structural waste in the code.
2. **Instruction issue.** The hot loop costs **588 issued instructions per 256 B of unique KV**
   (196 per position per wave × 3 waves): 0.44 B/instruction, and 192 of the kernel's 1,571
   instructions are fp8→f32 expansion. At 65 GB/s the kernel is issuing ≈1.5×10¹¹ instructions/s,
   i.e. **≈50 % of a 160-scheduler machine at 1.8 GHz** (CU count and clock not measured here) —
   consistent with issue slots going idle inside the eight drains.

## 11. What to change, cheapest first

1. **Give each wave ≥4 outstanding KV requests** by carrying the raw fp8 loads across the loop
   iteration (`scf.for` iter_args of the eight `vector<4xf8E4M3>` from `:24705–24723`, load next
   iteration's at the top, convert/consume the previous at the bottom). Cost: +8 VGPR (75 → 83,
   still inside the 16-wave budget). This is the change the listing argues for most directly,
   because the backend already does exactly this for the 4 × `b128` bias row (`0x181C–0x1890`).
   *Test:* recompile and check that the eight `vmcnt(0)` in §6 become `vmcnt(3)`…`vmcnt(0)` or that
   the span between `0x1A08` and `0x1A10` fills with other positions' loads. **Not done here**
   (compile-only audit).
2. **Drop the 2-of-3 duplicate fetch**: give the second and third wave a different `%hd` slice of
   the same position (e.g. `%lane` base `wave*32 + lane` over a 96-wide view) so a workgroup covers
   384 B of a position per instruction instead of 3 × the same 128 B. Requires the K layout to be
   read as `view<8x96x4xf8E4M3>`-style slices — a re-index, not a re-layout, since 96 lanes × 4 B =
   384 B < 1024 B.
3. **Then, and only then, widen**: 4 B/lane → 16 B/lane (one wave spans 4 positions' worth of a
   `kh` slice), which cuts the 192 fp8-expansion instructions per 4 positions by ~4× and with it the
   issue pressure. Pays only after 1–2 raise in-flight bytes.
4. **File the scheduling gap.** "load group in the IR, wait at first use in the ISA, while a nearby
   4-load group is kept open" is a reproducible loom backend ticket: 8 loads batched in IR
   (`:24705–24723`) → 8 separate `vmcnt(0)` (`0x1A10…0x2678`), versus 4 batched bias loads
   (`0x181C–0x1890`) from a group that is *not* prescheduled.

## Method / receipts

- Compile on venus: `timeout 600 loom-compile … --root=@g_ink_attn_split_span_l1` → exit 0, 0.13 s,
  `span_l1.hsa` 17,392 B, `span_l1.report.json` 2,287,609 B.
- Disassemble: `llvm-objdump -d --mcpu=gfx1151 span_l1.hsa` (AMD LLVM 22.0.0git, ROCm 7.2.3 user
  space at `/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/`), stderr empty.
- Every count in §2 was recomputed from the listing with a parser over the `// <addr>: <encoding>`
  columns (1,571 instruction lines, byte total `0x2264` = the symtab size) and cross-checked against
  the compile report; load counts and per-lane byte totals agree exactly (23 / 204 B).
- strix-play was not touched: the program text used is the venus copy with the deployed sha256
  `4632583b…fb315ef`, the same hash the two earlier dispatches verified against the box.
