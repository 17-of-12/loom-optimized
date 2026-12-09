# The static ISA listing is not a trustworthy instrument on gfx1151

Found 2026-12-09 while attributing the gu kernel's instructions. This is a finding about **our tooling**,
not about the kernel, and it retroactively qualifies every static instruction count taken in this project.

`llvm-objdump` (ROCm 22.0.0git, `--mcpu=gfx1151`) emits `.long` for **80 words** of
`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`. Classified by the first word's encoding field:

| encoding | words | what it actually is | repairable |
|---|---|---|---|
| `0x33` VOPD | 16 (+16 field words) | RDNA3/4 **dual-issue pairs** — two operations in 8 B | no: needs a VOPD decoder |
| `0x06` | 16 | undetermined class | no |
| VOP3P (`0x35`) / VOP3 with literal (`0x34`) | 45 words | e.g. `v_perm_b32`, `v_pack_b32_f16`, `v_mul_lo_u32` | **yes** — see below |

The 12-byte case is the one that silently corrupts an analysis. A VOP3 carrying a literal source is
12 bytes on disk, and objdump renders it as `.long` / a **fabricated** 4-byte instruction / `.long`.
At `0x18A0` the kernel has `v_mul_lo_u32 v20, v6, 0x1200`; objdump reports three instructions there,
one of them an invented `v_cndmask_b32_e32 v0, v6, v255, vcc_lo`. An address-chain trace through that
region reads a phantom definition of `v0`/`v20` and a truncated one of the real instruction.

**Net effect on this kernel**: 1,766 objdump lines represent **1,520 real instructions** — 1,542 after
repair, minus 16 for VOPD pairs counted twice, minus 6 for the three 12-byte forms counted three times
each. About 1.4 % of sites were unnamed and 1.4 % were over-counted.

## The repair, and its limit

`tools/isa-decode.py` (selftest PASS, 6 negative controls) repairs the VOP3P/VOP3 cases using the
emulator's own `opcode -> (mnemonic, encoding_bytes)` table — the emulator decodes what objdump cannot —
and leaves everything it cannot name as `.long`, classified. Two rules it enforces, both learned here:

1. **The encoding field decides the class, never the opcode bits.** A VOPD word at `0xCC104014` carries
   bit pattern `16` in `[16:25]`, which is `v_pk_mul_f16`'s opcode; consulting the table first
   mis-decodes dual-issue instructions as packed multiplies.
2. **A decoded line is never rewritten.** LDS, VMEM and SOP encodings are not VOP3, and bits `[16:25]`
   are not an opcode there.

It cannot repair VOPD or the `0x06` class. So the standing rule:

> Per-iteration instruction counts come from the **emulator's dynamic mix**, which is produced by a
> decoder that knows gfx1151 and reports all 61 mnemonics. The static listing may be used only for
> *site* counts of classes `isa-decode.py` can name, and a "this kernel executes N instructions per
> iteration" claim from the listing alone is not admissible.

Qualifies, without invalidating, the comparisons already made: the LDS and swizzle windows compared two
listings produced by the same broken decoder, so their **deltas** stand; their absolute inventories did not.

## 2026-12-09 second pass — the repair was still lossy; the counts above are corrected

`tools/isa-decode.py` passed its selftest while **dropping 176 of 1,766 lines (10.0 %)** — its
`LINE` regex required whitespace before `//`, and objdump drops that padding when the operand
text reaches column 80. Lost: all 32 `v_wmma` sites, 60 objdump-named `v_dual_*`, 32
`v_mov_b32_dpp`, 52 `s_delay_alu`. Two further defects fixed with it: an 8 B VOP3/VOP3P that
objdump splits across two lines had its src-field word ignored (42 repairs came out operandless),
and the mix's `encoding_bytes` was applied as a fixed size, so a `v_mul_lo_u32` with **no** `0xFF`
literal marker was read as 12 B and swallowed the next instruction.

Corrected, measured on this kernel (`--stats`, `unparsed: 0`):

| here | was | now |
|---|---|---|
| objdump lines | 1,766 | 1,766 |
| instruction slots | 1,520 | **1,719** |
| repairable words | 45 | **46** (45 at 8 B, **1** at 12 B) |
| 12-byte sites | 3 | **1** (`0x18A0`; the other three were mis-reads) |
| unnamed | 16 VOPD + 16 `0x06` | unchanged — they are **16 VOPD dual-issue pairs**, 32 words |

The standing rule stands and was used: per-iteration counts came from the dynamic mix, the
listing only for sites. See `FINDINGS.md` §0 and §1a for the receipts.
