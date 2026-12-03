# g_ink_attn_split — gfx1151 ISA read-path audit

Companion to `FINDINGS.md` (source-level analysis). This document answers, at the machine-code level,
what the deployed attention kernel actually does for KV reads, with the full disassembly next to it.

## 1. Toolchain (exact)

| Step | Binary | Version | Path |
|---|---|---|---|
| Compile | `loom-compile` | **hrx-loom 0.3.0** (pip `show hrx-loom` → `Version: 0.3.0`) | `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile` on **venus** (`austinsr-Venus-series`) |
| Disassemble | `llvm-objdump` | **AMD LLVM 22.0.0git** (ROCm 7.2.3 user space) | `/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump` |

The 0.3.0 SDK was used, not the 0.2.0 at `/home/austinsr/loom/.venv`. `llvm-objdump -d --mcpu=gfx1151`
was accepted directly (no `--triple` needed).

Compile command:

```
loom-compile llm.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
  --root=@g_ink_attn_split --output=g_ink_attn_split.hsa \
  --compile-report=details --compile-report-output=report.json
```

- Source: `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` on strix-play,
  **sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`**, 83,682 lines,
  kernel definition at line 23419.
- Version cross-check: an earlier venus-side copy of the same file (sha256 `e287b129…`, 83,682 lines,
  same kernel at 23419) was compiled first. The two compiles produce a **byte-identical disassembly**
  (2,116 lines; the only `diff` line is the objdump filename header) and a **byte-identical
  compile report** (2,944,854 B each). Every statement below therefore holds for the deployed body.
- Artifacts: hsaco 17,376 B; code `0x1000–0x3D1C` (11,548 B, 1,824 instructions).
  Full listing: [`g_ink_attn_split.gfx1151.lst`](g_ink_attn_split.gfx1151.lst) (2,116 lines, committed).
  Compile report: [`compile-report.json`](compile-report.json) (2.9 MB, committed; also kept at
  `/tmp/apu-attn/report.sp.json`).
- Report facts (all verified in the disassembly): 88 VGPR (74 peak-live + 14 overhead), 70 SGPR,
  **0 spills**, 4,096 B LDS, occupancy 100 %, limiter `max_waves`, 16 subgroups/SIMD.
  Compiler's static instruction mix: 82 global loads (484 B/lane), 3 global stores (24 B/lane),
  0 buffer/flat/scratch, 64 `ds_store` + 4 `ds_load`, 2 barriers — matches the histogram below.

## 2. Instruction histogram — every global memory access

From the full listing (static count; "per wavefront" = ×32 lanes):

| mnemonic | width | n | B/lane | B/wavefront |
|---|---|---|---|---|
| `global_load_b128` | 16 B | **13** | 16 | 512 |
| `global_load_b32` | 4 B | **69** | 4 | 128 |
| `global_store_b128` | 16 B | 1 | 16 | 512 |
| `global_store_b32` | 4 B | 2 | 4 | 128 |
| `buffer_load_*` / `buffer_store_*` | — | **0** | — | — |
| `flat_load_*` / `flat_store_*` | — | **0** | — | — |
| `scratch_load_*` / `scratch_store_*` | — | **0** | — | — |

LDS / control side:

| mnemonic | n | note |
|---|---|---|
| `ds_store_b32` | 64 | 4 B/lane, 128 B each; 32 per page × (near+far) staging blocks |
| `ds_load_b32` | 4 | 4 B/lane; 2 in each full-page position loop (K, V) |
| `s_barrier` | 2 | one per full-page staging block; both outside the position loop |
| `s_waitcnt` (all forms) | 94 | 88 plain + 5 `depctr` + 1 `vscnt` |

Where the 69 `global_load_b32` live (addresses from the listing):

| location | n | what |
|---|---|---|
| near-full page staging prologue `0x1730–0x1B28` | 32 | 16 K + 16 V rows for one 16-position page, **wave 0 only** |
| far-full page staging prologue `0x2CE4–0x30B0` | 32 | same, far twin |
| per-page setup (map) `0x1298` | 1 | `g_kv_offset8` map entry, once per page (inside the page loop) |
| near-partial position loop `0x22C8` (K), `0x24E0` (V) | 2 | per-position, **both waves** |
| far-partial position loop `0x3770` (K), `0x3988` (V) | 2 | per-position, both waves |

Where the 13 `global_load_b128` live:

| location | n | what |
|---|---|---|
| prologue `0x11A8–0x11D4` | 5 | Q (1×16 B) + r16 (4×16 B), once per WG |
| near-full position loop `0x1F24–0x1F3C` | 4 | rel_bias row (4×16 B = 64 B/lane), per position, both waves |
| near-partial position loop `0x2710–0x2728` | 4 | same |
| far paths | 0 | **dead-code-eliminated**: far pages have `dist ≥ 1024` always, so `in_ext` is constant false and the bias load disappears |

## 3. KV read shape (item: width and coalescing)

- **KV loads are `global_load_b32` — 4 B/lane, 128 B per wavefront-instruction.** Each load fetches
  exactly one 128 B row (lane `l` reads bytes `[4l, 4l+4)` of row `kh` of a 1024 B position block):
  consecutive lanes, consecutive bytes, **fully coalesced, 2× 64 B sectors, 100 % sector efficiency**.
  This is the widest single instruction the pattern allows: the 8 rows of a block belong to 8 *different*
  workgroups (one row each), and a position's rows are 1024 B apart, so no wider coalesced load exists
  without restructuring the lane→byte mapping (this is FINDINGS.md H3, confirmed: 32 requests per
  4 KiB page).
- **Wide (16 B/lane) loads are used only for Q/r16 (prologue) and rel_bias (in-loop)** — the data that
  is 16 B per lane in the source views.
- **No buffer descriptors, no `buffer_load_lds` direct-to-LDS, no flat, no scratch.** KV path is
  `global_load → VGPR → ds_store → LDS → ds_load`: the 32 `ds_store_b32` immediately following the
  staging drain confirm the VGPR staging; there is no direct-to-LDS form anywhere in the listing.
- The 16 B/lane rel_bias loads address `global_load_b128 v[..], v32, s[38:39]` (VGPR lane index +
  SGPR 64-bit base) — the whole 32-lane wave reads the same 64 B row (no `%lane` in the bias index),
  so all 8 kh workgroups × 2 waves broadcast the same 64 B per position from the 64 KiB table.

## 4. Bytes per KV position, per plane (vs the 2 KiB expectation)

Geometry confirmed in ISA: position block = 1024 B = 8 rows × 128 B; workgroup `kh` reads row `kh`
(128 B = its 4 B × 32 lanes). Per position, per layer visit, per workgroup:

| path | who loads | per WG | ×8 kh WGs | vs ideal |
|---|---|---|---|---|
| **full page** (dominant; all pages except ≤2 boundaries per split) | wave 0 only | K 128 B + V 128 B = **256 B** | **2 KiB** | **×1.0 — exactly the expected 2 KiB/position (1 KiB K plane + 1 KiB V plane)** |
| partial page (first/last page of each split's range; ≤2 of ~49 at 192K) | both waves | 512 B | 4 KiB | ×2.0, but ≤ ~4 % of positions |

Weighted ≈ 2.04 KiB/position → ≈ 390 MiB for 192K positions in one full-attention layer visit.

**The compiled kernel does not over-read per position: it issues exactly the expected 2 KiB.**
The measured ~3 GiB at 192K is 8.0× the single-layer 384 MiB ideal — consistent with 8
full-attention layer visits per decode step at the *ideal* width (the arena's 16 planes are
8 K + 8 V slots). So the 68.5 GB/s gap is **not** a per-position width/redundancy problem; it is a
latency / in-flight-bytes problem, which the ISA pins down as follows.

## 5. Wait counts in the innermost loop and what blocks on what (item 5)

Loop map (near variant; far twin in parentheses):

```
page loop: head 0x1224 (n_pages = (n+15)>>4, s12) / back-edge entry 0x125C;
           check s7<s12 at 0x122C/0x125C (done → 0x3C38/0x3C34 output-init+store);
           back-edge 0x3C30 → 0x125C; page counter s7++ at 0x3C2C.
All 1,991 instructions in the listing are reachable (CFG check from entry 0x1000) —
both the full-page and partial-page position loops are live code.
├─ per-page prologue (once per 16 positions; wave 0 loads, waves 1–2 branch at 0x12EC to the barrier)
│    0x1730–0x1B28  32× global_load_b32 issued back-to-back, NO wait between them
│    0x1B30–0x1CB0  s_waitcnt vmcnt(31) → ds_store → vmcnt(30) → ds_store → … → vmcnt(0) → ds_store
│    0x1CB0 lgkmcnt(0); 0x1CB4 s_barrier
├─ position loop (head 0x1CBC j<n check; back-edge 0x221C → 0x1CBC)
│    0x1CE8 ds_load_b32 K        → 0x1CF0 s_waitcnt lgkmcnt(0) → fp8→f32 dequant → 4× v_fmac QK
│                                  + 4× DPP + permlanex16 (subgroup reduce)
│    [if dist<1024, near only]
│    0x1F24–0x1F3C 4× global_load_b128 rel_bias (all issued before first wait)
│    0x1F44/1F60/1F7C/1F98 s_waitcnt vmcnt(3,2,1,0) with 4× v_fmac between each
│    0x1FBC ds_load_b32 V (+2048) → 0x1FEC s_waitcnt lgkmcnt(0) → dequant → exp/softmax → 4× v_fmac PV
│    j++ (s_add s6,s6,1 at loop tail)
└─ partial-page loop (head 0x2234 near / 0x36CC far)
     K: 0x22C8 global_load_b32 → 0x22D0 s_waitcnt vmcnt(0)   ← FULL DRAIN, blocks the wave
     V: 0x24E0 global_load_b32 → 0x24E8 s_waitcnt vmcnt(0)   ← FULL DRAIN, blocks the wave
     (+ rel_bias b128 ×4 with vmcnt(3..0) on the near variant, 0x2710–0x2784)
```

Answers:

1. **Is there a `s_waitcnt vmcnt` inside the position loop?**
   - **Full-page position loop: no vmcnt on KV at all** — KV arrives from LDS (`ds_load_b32` +
     `lgkmcnt(0)` only, short latency). The only in-loop vmcnts are the **staggered**
     `vmcnt(3)→(2)→(1)→(0)` on the four rel_bias `b128` loads (near pages only): all four are issued
     up front, so at most three stay in flight while the 16-fmac bias dot consumes them row by row.
     Far pages have zero in-loop vmcnts (bias DCE'd).
   - **Partial-page position loop: yes, twice per position** — a full `vmcnt(0)` immediately after
     the K `b32` load and another after the V `b32` load. Each KV load blocks the wave until its data
     lands; the next position's loads are issued only after the current position's dequant + dots
     finish. Zero memory/compute overlap, two exposed DRAM round-trips per position. (≤ ~4 % of
     positions at 192K, so not the dominant cost, but the worst-case path in the binary.)

2. **Are the loads buffer descriptors or global? Direct-to-LDS or via VGPRs?**
   Global, via VGPRs. Zero `buffer_*` instructions exist; KV addresses are per-lane 64-bit VGPR pairs
   (`global_load_b32 v34, v[70:71], off`); the data then goes `ds_store_b32` into the 4 KiB LDS
   buffer. No `buffer_load_lds` / direct-to-LDS form is present or used.

3. **What dependency forces the waits?**
   - Prologue: each `ds_store` needs its own load (LDS address = row `i`, data = load `i`), and the
     `s_barrier` (acq_rel) needs all 32 stores complete — hence the ordered `vmcnt(31)→(0)` drain
     ladder. But all 32 loads are in flight before the first wait, so the ladder costs ≈ one DRAM
     round-trip + 32 ds_stores per page, not 32 round-trips.
   - Full-page loop: `lgkmcnt(0)` before the fp8 dequant (`v_perm`/`v_bfi`/`v_pk_mad` chain →
     `v_fmac`); the rel_bias stagger waits feed the 16-fmac bias dot.
   - Partial loop: the dequant chain is ≤ ~12 instructions after the load, so the load's full latency
     is exposed before the first FMA can issue; the compiler does not rotate the loop (no `pipeline`
     hint on the `%j` loops; 88 VGPRs with Q/r16/softmax live across the iteration).

4. **Consequence for FINDINGS.md's hypotheses (ISA-level verdict):**
   - **H1 is killed by its own free check**: the ISA shows **32 independent `global_load_b32` issued
     before the first dependent `s_waitcnt`/`ds_store`** in the staging loop (0x1730–0x1B28, then
     drain at 0x1B30) — "≥8 loads in flight kills H1". `pipeline(16)` was honored by the 0.3.0
     backend; the staging loop is *not* a dependent load→ds_write chain.
   - **H2 stands, and is now sharper**: page N+1's loads cannot issue until page N's 16-position
     consume loop has finished, because the loads sit in the next iteration of the sequential page
     loop behind a single 4 KiB buffer (back-edge 0x3C30 → 0x125C goes through the per-page
     prologue; program order bars any cross-page prefetch). Each page therefore exposes one full DRAM round-trip with
     2 of 3 waves parked at the `s_barrier` for the whole fetch.
   - **H3 stands**: 4 B/lane ⇒ 128 B per request ⇒ 32 requests per 4 KiB page; fully coalesced but
     narrow in instruction count (8 `b128`-wide requests would suffice per page if a WG owned 4 rows).

## 6. Reproduction

```
# on venus
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile llm.loom \
  --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split \
  --output=attn.hsa --compile-report=details --compile-report-output=report.json
/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump -d --mcpu=gfx1151 attn.hsa
```

`llm.loom` = sha256 `4632583b…ef` (strix-play deployed body, 83,682 lines).
