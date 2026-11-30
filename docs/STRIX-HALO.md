# Strix Halo research arm — gfx1151

**Status: scoping, no measurements yet.** This file exists so the arm starts from the facts we already
have rather than from a blank page, and so the first card-hour on a Strix Halo machine is chosen rather
than improvised.

## The question

The R9700 work answers "how far can a 32 GB discrete card be pushed on a 26.4 B looped MoE". Strix Halo
asks a different question, and it is not the same project with a different device string:

| | R9700 (gfx1201) | Strix Halo (gfx1151) |
|---|---|---|
| memory | 32 GB GDDR6 | up to 128 GB unified LPDDR5X |
| bandwidth | **643 GB/s measured** | ~256 GB/s class |
| CUs | 64 | 40 |
| wave | 32 | 32 (RDNA3.5) |
| cost | workstation card | one APU, no card |

So the trade is **capacity against bandwidth**, roughly 4× the memory for a bit under half the
bandwidth. At batch 1 the weights alone are 17 GB, which is ~26 ms on the card against ~66 ms on the
APU — a 2.5× decode penalty before any KV traffic. What the APU buys is depth: 16 KiB/token means
roughly 100 GB of KV headroom, or on the order of 6 M resident tokens against the card's 1.8 M.

The research question is therefore: **does the capacity win beat the bandwidth loss for agent
workloads?** Not "does it run", and not "is it faster", because it will not be faster at batch 1.

## What we already know, before touching the hardware

**Loom compiles for gfx1151 today.** Verified 2026-11-29 with SDK 0.3.0 from this repository:

```
loom-compile evidence/programs/llm.v0.1.2-deployed.loom --target=amdgpu:gfx1151 \
    --format=amdgpu-hsaco --root=@g_quant_q8 --output=q8_1151.hsaco
→ 13,264 B, sha256 72fae709…, ELF carries "gfx1151"
```

That is not a fallback: the same root built for gfx1201 gives a different object
(`6e8f2a32…`, tagged `gfx1201`). So **there is no compiler work in this arm's critical path** — the
question is which kernels are *correct and fast* on a different CU count, and that is a measurement
question.

**The `@rdna3` twins compile for gfx1151 as they are, and my first reading of them was wrong.**
Verified 2026-11-29 by resolving the scope names from the program header and compiling:

- `amdgpu.target<gfx11-generic> @rdna3` and `amdgpu.target<gfx12-generic> @rdna4` (program lines 2-3), and
  the SDK's target catalog maps `gfx1150`–`gfx1153` to code-object processor **`gfx11-generic`**.
- There are **39 definitions per scope: 15 `kernel.def` + 24 `template.def`**, not 39 kernels.
- The `@rdna3` kernels carry **no arch suffix** — the symbol is `@g_ink_attention_flash2_ts2`, while the
  `@rdna4` twin is `@g_ink_attention_flash2_ts2_rdna4`. My earlier `root symbol not found` was a naming
  error on my part, not a scope gate.
- All 15 compile for gfx1151 (260,456 B in one invocation, artifact tagged `gfx1151`), and `.text` is
  **byte-identical** across gfx1151, gfx11-generic and gfx1100. The `TARGET/052` gate fires correctly in
  both directions as a negative control.

So there is **no new-twin work in this arm**: the port is runtime validation and tuning, not codegen.

**The emulator does cover gfx1151, and this was the item I expected to be the blocker.**
Verified 2026-11-29, twice — once by a subagent and once by me re-running its artifact:

- rocjitsu models RDNA 3.5 as a first-class ISA with a full *execution* backend
  (`isa/arch/amdgpu/generated/rdna3_5/`, `supports_execution=true`) and **ships `configs/gfx1151.json`**
  (gpu_id 5510, `gfx_target_version` 110501, 64 CUs, 51.5 GB, 2700 MHz). It is used by the project's own
  tests (`tests/kfd_ioctl_test.cpp` KfdNativePm4Target gfx1151).
- A plugin preset is `configs/gfx1151.json` plus the same `plugins`/`sinks` block the R9700 preset carries.
  Built at `/home/austinsr/strix-emu-gfx1151/`, with a mirrored `run.sh` (the stock `run_bridge.sh`
  hard-codes the R9700 preset and writes into the emulator tree).
- **Two kernels ran byte-exactly.** A hand-written i32 vector copy and the bridge's reduced
  `g_ink_slot_to_slot` fixture: `DEVICE arch=gfx1151 cus=16`, `harness: ok`, outputs byte-identical across
  reruns, and the slot-copy output byte-identical to the gfx1201 run.
- One caveat worth knowing before writing a gate: Loom 0.3.0 emits **ELF MACH 0x4a** for gfx1151, which
  rocjitsu's own tables do not list (they know 0x43/gfx1150 and 0x4e/gfx1201). That table is not on the
  standalone execution path — ROCR, not the VM, enforces MACH, and it accepts 0x4a against the agent
  derived from `gfx_target_version`. It matters only for DBT guest mode and the code-object-API tooling.
  Negative controls confirm the gate is real: a gfx1150 object on a gfx1151 agent (and the reverse) fail
  with `hsaco_load_failed`.
## The verification ladder for this arm

Mirrors the card ladder, with the same refusal paths:

| rung | what | available today |
|---|---|---|
| L0 | compiles clean for the target, no warnings | **yes** — all 15 `@rdna3` kernels compile for gfx1151 |
| L1 | emulator bit-exactness against the f32 reference | **blocked**: no gfx1151 emulator config |
| L2 | KL and top-1 against the f16 program on the same corpus | needs hardware |
| L3 | soak: concurrent sessions, health, page faults | needs hardware |
| L4 | throughput against the roofline, not against the card | needs hardware |

Nothing in this arm may report a number that skips L0/L1 reasoning about *why* the kernel is expected to
be correct on a different CU count and wave shape.

## First three experiments, in order

1. ~~Twin audit~~ — **done 2026-11-29**: the `@rdna3` twins compile for gfx1151 with byte-identical
   `.text`. What remains is runtime validation on a gfx1151 device (correctness and counters), which is
   the same L1/L2 rung as any other kernel.
2. **gfx1151 emulator config.** Build one from the gfx1201 preset (it is a plugin config plus device
   description). Until this exists we cannot check bit-exactness anywhere, and the arm stops at L0.
3. **Roofline on paper, then on the machine.** Compute the decode floor at the APU's actual measured
   bandwidth, so the first hardware run has a predicted number to falsify rather than an impression.

## Non-goals

- Porting the *tuned* kernels. The transforms in `tools/c2/` are geometry work (split counts, tile
  shapes) derived from R9700 counters; they need re-derivation, not copying.
- Beating the card at batch 1. It cannot, and a comparison framed that way will be misread.
- Touching the engram-transplant work. That project is grafting an engram table from Qwen 3.8 Flash Next
  into Inkling 2; it will need kernel and verification work on this model when it lands, and this arm is
  where that verification would live — but the arm does not start by assuming the graft succeeds.

## What this arm is for, in one line

If Strix Halo is going to be the always-on host for this model — 128 GB of unified memory, no card, one
box per developer — then the question is not whether it is fast, it is **how much resident context it can
hold before the bandwidth floor makes the answer useless**, and that is a measurement nobody has made.
