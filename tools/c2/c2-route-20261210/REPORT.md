# C2 — one route kernel, runtime CTA count (L4, ~7 h, no card; 2026-12-10, program `c8ab834b…` APU, lane `tools/c2/c2-route-20261210`)

## 1. Census (`work/census.py` + `loom-kernel-diff.py --json`; artifact `work/defs_census.json`)
Pair sites: `g_ink_moe_topk` **144**, `g_ink_moe_topk_lv` **96**, `g_moe_bucket_split128i` **96**. 248 kernel
defs (279 all), 9,093 sites, 199 launched → **49 dead, 14 dead-MoE**: `g_moe_route`, `_route_tr`, `_route_tr_live`,
`g_moe_wscale`, `g_moe_bucket`, `_bucket_split`, `_split3`, `_split256`, `g_moe_combine`, `_combine_sorted`,
`_combine_sorted_f16`, `g_moe_dn_nvfp4_q8_k1152_r2`, `g_moe_gu_nvfp4_fused_sc_q8_k2304_r2`, `g_ink_moe_gu_nvfp4_w1_k2304_r4` (the audit's 14, name-for-name).

## 2. Why they are two kernels
`bucket` reads `ids` written by `topk`, across WGs (1 WG ← t WGs) — a producer→consumer global
dependency; the program's only global-visibility mechanism for such a hand-off is the **dispatch
boundary** (zero device-scope atomics, zero `scf.while`, zero acquire/release program-wide); the dead
`g_moe_route` (earlier router+topk fusion) documents the failure (lines 64116-17): cross-WG readback "raced through the per-WGP cache … (prefill outputs varied run to run)" — a visibility mechanism, not a perf choice.

## 3. Merged kernel (`work/g_moe_route_bucket_split128i.loom`, both targets, SDK 0.3.0)
grid = **tokens + 1** (launch arg, the runtime CTA count). WGs 0..t-1: 256 threads — topk on 0-127 (arithmetic
unchanged; 128-255 neutral in every WG reduce), barrier, release `atomicAdd(cnt_done,1,device)`; WG t: all 256
spin acquire-`fetch_add(cnt_done,0,device) != t` (vLLM `_spin_until`), bucket body verbatim, lane 0 resets `cnt_done` (persistent; verified 0/5 after run; re-run determinism green) — S0 recompile sha16 `80f511bc26fdced4` = apu-moe-chain table.
| kernel | tgt | SGPR | VGPR | instr | occ |
|---|---|---|---|---|---|
| g_ink_moe_topk_lv | 1151 / 1201 | 24 / 16 | 11 | 220 / 233 | 100 % |
| g_moe_bucket_split128i | 1151 / 1201 | 38 | 16 | 517 / 558 | 100 % |
| **g_moe_route_bucket_split128i** | 1151 / 1201 | **40** | **16** | **787 / 836** | 100 % |

## 4. L1 (`records/route-l1-record.json`, bridge `PRESET=gfx1151`)
t = 1, 4, 16, 64 (F2) + 130 (F1 bonus): **5/5 PASS** — ids, wts, tile_info, tile_info64, split_meta, cnt128,
cnt64, rowmap, pos **all byte-exact vs the staged pair** (rowmap/pos byte-exact on the emulator; R16/F2 cover
dead tokens incl. F2 cnt128 = 0). F1 re-run reusing the previous run's reset counter: byte-identical (**PASS**).

## 5. Emulator delta (plugin counters; not cycles — docs/19)
Dispatches **2 → 1** at every shape. wave_instructions pair-sum → merged: R1 8,699→23,158 · R4 23,167→53,658 ·
R16 77,593→167,251 · F2 303,785→641,633 · F1 634,022→1,320,678 (~2.1×: 256-thread topk + spin; emulator instruction artifact — card time is what the window measures).

## 6. Dead-def verdict
Census justifies deleting the 14 from the **APU** program (0 launch sites each); not deleted here (no program
change — boundary). Saving: text 248→234 defs, proportional parse/compile; **zero serve-time saving** (dead defs
never dispatch). The 7 route/bucket twins are in that deletable set; P67 adds that when the merge ships, the live
pair (topk 144 + topk_lv 96 + bucket 96 sites) must also disappear — a merge that leaves both is the failure class.

## 7. Card window — pre-registered in `CARD-WINDOW-PREREG.md` (arms, gates G1-G4, stop rule, four deploy conditions). **Stopped before the card**, per task.

## Friction

- Bridge plugin-out race: `run_bridge.sh`'s flock serializes runs, not run→snapshot. On R1 my snapshot
  captured a concurrent lane's run (`harness: ok`, our kernels absent). Worked around in-driver (validate
  kernel presence + poison re-run; `run_arm`). The bridge should snapshot inside the lock or offer a hook.
- `loom-kernel-diff.py` requires two programs; single-program inventory needs the undocumented A=A trick.
- The harness OK signal is the workdir `.run-stderr` line `harness: ok …`; the bridge README documents the
  exit code and plugin log but not this line — drivers must parse it.

## Pre-existing findings

1. Card program ≠ APU program on the route family (docs/20, read-only): card launches `g_moe_route_tr_live`
   (96), `g_moe_wscale`/`_lv` (44+44), `g_moe_bucket` (96), `g_moe_combine` (96); `g_ink_moe_topk_lv` and
   `g_moe_bucket_split128i` — the pair this lane merged — are absent from the card index. Bounds C2's card
   window; the audit's "14 dead twins could go" holds per program.
2. The APU program has no device-scope atomics, no `scf.while`, no acquire/release anywhere (0/0/0; 12
   workgroup-relaxed atomics) — the dispatch boundary is its only cross-WG visibility mechanism; the merged
   kernel is the program's first device-scope release/acquire chain.
3. The dead `g_moe_route`'s comment (lines 64116-17) records a measured cross-WG readback race — three
   router+topk fusion attempts died; that history is why the separation survived.
4. Emulator wave_instructions ≠ card cycles (docs/19); the ~2.1× instruction count is expected, not a
   prediction — the card window measures the real delta.
