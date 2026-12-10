# smoke-fp8 — arm-fp8 (control) card smoke on the APU

**verdict: PASS** — full window 28 s, window 2026-12-10 10:45:56–10:46:24 (APU local, -05:00)
**device:** gfx1151 Strix Halo iGPU, APU 192.168.6.143 (100.102.158.30), loom-serve 0.3.0 (`/home/austinsr/loom03`)

## What the smoke is

The card smoke is the serve-time full-module compile + registration gate that
root-only `loom-compile` cannot provide (see compile-fp8.md §Method). The control
arm must pass — it pins the toolchain (SDK 0.3.0 on gfx1151, production deck
geometry), not the patch: it is the production program plus the capture patch,
and if it fails, the fp4 arm's failure would be uninterpretable.

Arm staged: `/home/austinsr/models/Inkling-apu-smoke-arm-fp8/` (18 G, rsync -a from
`work/arm-fp8`; staged sha readback: llm.loom `905e27429a250470a479…`,
storage.loom `5ca4b9c6e294b13fb2c9…` — byte-identical to local).
Smoke deck: `/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp8.json`
(sha256 `77254334518b5425…`, local `work/smoke-deck-arm-fp8.json`) — a copy of the
production deck `inkling-apu-pool64-d3-rebased.json`
(sha256 `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`) with
only `name` and `model.path` changed; every capacity field identical
(rows 4, context 196,608, prefill 4096, max_tokens 16,384, draft_depth 3,
prefix_cache 16).

## Window (from the staged log, phases bounded in `work/smoke_arm_fp8.sh`)

| phase | result |
|---|---|
| 0 preflight | prod unit active, `/health` ok, staged shas read back |
| 1 stop unit | `systemctl stop loom-serve-apu` (sudo), no loom-serve process remains |
| 2 start smoke serve | same ExecStart flags as the unit (`--device=amdgpu://id/000000e2…`, `--pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402`), `--model=` smoke deck |
| 3 health | **ok after 12 s** — serve-time full-module compile + registration of the capture-patched arm on gfx1151, including the new `g_logits_capture` root (root-only TARGET/005 artifact does not apply here) |
| 4 16-token generate | rc=0, model `inkling-apu-smoke-arm-fp8`, `completion_tokens: 16`, reasoning content streamed, `finish_reason: length` (16-token cap, as requested) |
| 5 stop smoke, restore | smoke serve killed, `systemctl start loom-serve-apu`, unit active + `/health` ok |
| 6 verify production | 16-token generate rc=0 on model `inkling-apu-pool64-d3-rebased` (production responding) |
| dmesg | delta **0** lines across the window (no GPU fault) |

Serve log of the smoke instance: single event `{"event":"ready","address":"0.0.0.0:8402","models":1}`,
zero error/warning lines.

Post-window state readback (this record's verification): `loom-serve-apu` active,
`loom-pool-guard-apu` active, serve pid 1210458, unit ExecStart unchanged (prod
deck d3-rebased), `/health` ok.

## Conclusion

The control arm registers, compiles at serve time, and generates on the APU
under the exact production geometry. The toolchain (SDK 0.3.0, gfx1151, 64 GiB
elastic pool, d3 deck) is pinned. The fp4 arm's smoke is now interpretable:
any failure there is attributable to the fp4 program/storage, not the toolchain
or the capture patch.
