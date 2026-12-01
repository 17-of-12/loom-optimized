# kvint8v2 dispatch check — NOTES

Two independent emulator dispatch checks proving the int8+scale KV store
(`g_ink_sconv1_dyn_kv_prep_store`) and, for the fragment, the full-attention
split-K reader (`g_ink_attn_split`) behave byte-exactly / numerically
exactly against an independent Python oracle. All runs on the gfx1201
(R9700) rocjitsu-venus bridge
(`/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh`,
`QUAL=/home/austinsr/rocjitsu-venus`).

## Arms

| arm | program | K pool bytes | V pool bytes | K scale |
|---|---|---|---|---|
| patched | `work/kvint8v2/llm-sc17.loom` (deployed, hash `113c95b7…`) | int8 codes, 1024 B/pos | e4m3, 1024 B/pos | f16 `[8x4]`/pos in side arena at `pool*16384 + slot*64` |
| stock/legacy | `work/kvint8v2/stock-deployed.loom` (older deployed stock) | e4m3, 1024 B/pos | e4m3, 1024 B/pos, **unnormalized** (`vout = vconv = vraw/3`) | — |

Note: the two programs differ in V too — sc17 applies the per-head
`rsqrt(vm)` normalizer (`vm = f32(headsum(vconv^2)) * 0.0078125 + eps`,
the normquant feature), the stock program does not. The oracle encodes
both behaviors (`--mode patched` vs `--mode legacy`).

## Check 1 — 5-run store dispatch (this directory, `work/`)

`gen_dispatch_check.py` + `check_dispatch_result.py`, driver inline.
Single page (16 positions, `blocks=1`, `pool=16`), runs
`run0_fresh_t0 … run3_fresh_t3` (fresh row: start32=0=fork → at_fork=true,
token t, pos=t for t=0..3) and `run4_inplace_t3` (in-place ring:
start32=16 != fork=0 → at_fork=false → reader base = writer base
= WRITE_BASE, so the kernel reads the ring from where it writes;
token 3, pos=15). Each run drives one store kernel launch; the checker
compares the whole 4 MiB arena byte-exactly against an oracle that
recomputes the K codes (round-half-even of `kconv/kdf` with the
per-block `d16 = f16(amax/127)` scale), the K scales, and the e4m3 V (with a 16-ulp rsqrt band
for the kernel's `dotf/reassoc + subgroup.reduce` vm). Results:
`dispatch_check.json` (patched, PASS) and `dispatch_check_legacy.json`
(stock, PASS).

## Check 2 — 17-step store chain + reader fragment (`work-fragment/`)

`gen_fragment.py` + `check_fragment.py` + `run_fragment.sh`.
Purpose: drive the store **exactly as the real dispatch launches it**
(`sconv1_dyn[t=1](spans=1, blocks=2, pool=64, slot_5=5, fslot_5=0,
off_k=0, off_v=12288, …)`, layer=5 ring) for 17 sequential positions
(0..16, crossing the 16-position page boundary), then one
`g_ink_attn_split` reader launch (query at pos 16, 17 keys, 24 heads,
256 splits) reading the resulting pool. `@llm_advance` itself is a
command, not a kernel, and cannot be driven standalone through the
bridge — this is the largest fragment containing one full-attention
store and one reader.

Per step: fresh span (start32=0, fork=0), zeroed conv weights (wk/wv),
so `kres = kx3` and ring history cannot leak into the pool bytes.
K/V inputs use the clean-margin pattern of check 1 (byte-deterministic
codes/scales). The driver chains the output arena of step n into the
input of step n+1. Reader arena = step 16 output.

Results (`fragment_check.json`, verdict PASS):

- Store: all 17 steps x 2 arms byte-exact vs oracle (whole-arena
  compare), incl. pos 16 on page 1 (physical page map respected).
- Reader: patched pm worst abs 9.5e-7, pl worst rel 3.3e-7, po worst
  rel 5.5e-6; stock pm 9.5e-7, pl 3.9e-7, po 1.3e-5 — i.e. the reader
  dequantizes the int8+scale K and the e4m3 V and computes
  split-K online-softmax attention matching an f64 oracle to f32
  rounding.
- Cross-arm (same inputs, different quantization format):
  pm max abs 2.3e-4, pl max rel 7.0e-5, po max abs 2.7e-4
  (po max abs *rel* 1.7e-2 is inflated by near-zero denominators;
  the absolute 2.7e-4 is the meaningful figure). This is the expected
  int8+scale vs e4m3 K-logit difference, not a defect.

## Trap: `pool` is the slot count per K/V half-plane

`g_kv_offset8`/`g_kv_offset8s` compute `(plane*pool + slot) * {1024,64}`
with `slot = physical_page*16 + position%16` (absolute, no layer base).
K half = slots `[0, pool)`, V half = `[pool, 2*pool)`. The first
fragment run launched with `pool=16` while using 32 slots (2 pages):
K slots 16..31 then **collided with V slots 16..31** — the pos-16 K
codes overwrote V slot 0, and the reader decoded those int8 codes as
e4m3 (`0x7F` = e4m3 NaN), producing NaNs in exactly the
`e in {0,2}` accumulator elements (`0x81` decodes to a tiny subnormal,
`0x7F` to NaN). The oracle reproduced the identical collision formula
and "passed" — a check that is consistent with a bad launch argument is
still a bad check. Fix: `pool` >= max slot + 1 (used 64); the store and
reader launches, and every oracle offset, must use the same value.
The 1-page check 1 (pool=16, slots 0..15) is unaffected.

## Trap: page-map slot in the oracle

`check_dispatch_result.check_run` originally took the slot from the
first map page only (`page0*16 + pos%16`). Correct for check 1
(pos < 16, one page) but wrong for pos >= 16: it placed the expected
writes at slot 0 instead of slot 16. Now it indexes the map by
`pos // 16` and fails closed (`ORIGINS_TOO_SHORT`) if the origins
buffer does not carry the needed page entries.

## Files

- `gen_dispatch_check.py` / `check_dispatch_result.py` — check 1
  (`--mode patched|legacy`, `--out PATH`; `check_run(name, mode, pool)`
  is shared with check 2)
- `gen_fragment.py` / `check_fragment.py` / `run_fragment.sh` — check 2
  (36 bridge dispatches, ~10 min)
- `work/run{0..3,4}_*/` — check 1 workdirs; final on-disk arena =
  legacy arm output (last run), both JSONs above are PASS
- `work-fragment/{patched,stock}/store{00..16},read/` — check 2 workdirs
- `scratch_{patched,stock}_{store,split}.hsaco` — gfx1201 kernels
  (compile: `loom-compile PROGRAM --target=amdgpu:gfx1201 --root=@<k>`)
