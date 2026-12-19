# kv6 final candidate — card load test, 2026-12-19

Purpose: get the first on-silicon speed comparison of the night's 6-bit KV work against production int8so `7f5aefe6`.

Candidate staged on strix-play as `/home/austinsr/models/Inkling-attnv2-pool64-kv6final`:
- llm `b608deabae20a32d5110dbaca5003e71575b8810626ea9eb2a56c494014f13bd`
- storage `3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb`
- deck `/home/austinsr/loom-decks/inkling-apu-pool64-kv6final.json` sha `fdcdca6f68688d1f38dcd2bfffd8ff1977ca94308ac85724ec46e71a1efc585a`
- production package/deck untouched; all probe runs used `serve_deck.sh --probe-only` and restored production.

## Result: candidate never loads; no speed measurement exists

`loom-serve-apu` registration reaches terminal `failed` in 15 s with 140 compile errors:

```
AMDGPU/052: AMDGPU target 'gfx1151' export 'g_ink_attention_flash2_far'
config 'amdgpu.rdna3_5.core' rejected '@g_ink_attention_flash2_far' for
processor 'gfx1151': its fixed 768-workitem workgroup uses 24 wave32 waves and
requires at least 6 resident waves per SIMD, but final resources admit 5
(SGPRs=52, VGPRs=256, LDS=18944 bytes, limiting resource='amdgpu.vgpr')
```

The same failure occurred with the far-fix-only (`c787053c`) and q1/q2/q4-optimized (`e5cd3f4b`) candidates
(VGPRs=248), and with a text-only copy of model.json (same 256), so it is a property of the 6-bit far
kernel under the serving compiler, not the deck or vision files.

## Why the compile gates missed it

- `loom-compile --root=@g_ink_attention_flash2_far --target=amdgpu:gfx1151` reports far **185 VGPR,
  tier 8/16, launchable true** on both `b608deab` and `c787053c` (and 209 on production int8so).
- `loom-compile --target=amdgpu:gfx11-generic` rejects the same far kernel at 248 VGPR; the service's
  product compile rejects at 248/256. The root-only `gfx1151` compile report is not the serving
  compile's resource result. This is the AGENTS trap-50 note in concrete form: root compile is not a
  serve gate.

## What this means

- Last night's 6-bit candidate has **no speed report** because it cannot register, let alone serve a request.
- Production restored and verified after every probe: units active, pins `7f5aefe6` / `8d386b65` /
  `6db07d0a`, completion 17x23 -> 391.
- Next required step is far-kernel occupancy under the serving compiler (<=240 VGPR or valid workgroup
  geometry), then a real service probe before any L1/L2/window work can be priced.
