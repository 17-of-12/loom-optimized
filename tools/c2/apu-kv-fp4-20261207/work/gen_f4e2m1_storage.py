#!/usr/bin/env python3
"""gen_f4e2m1_storage.py — synthesize the f4e2m1+e8m0 KV storage for the apu-kv-fp4-20261207 pair.

Read-only input: the registered fp8 storage of the deployed APU program
  loom-optimized:tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom  (5133094f...)

Output: work/storage.f4e2m1.loom — that document with the `kv` region re-typed to the SDK's
f4e2m1 encoding (loom/format/cxx/expressions.py:33-46: payload_elements 32,
payload_packing little_endian_nibbles, scale_format e8m0, scale_group_elements 32,
affine scale_only):

    payload   1,024 f4e2m1 elements      -> 1,024 nibbles            =   512 B
    scales      32 e8m0 scales (1 per 32 elements)                   =    32 B
    per position per plane                                           =   544 B
    block_bytes 544 x 16 positions per page (the storage's page size) =  8,704 B

payload_registers = ceil(32/8) = 4 (expressions.py:233-240), so a payload group is 4 VGPRs and
544 is a multiple of 16 — every position's payload stays 16-byte aligned, which is what the
4-register load in the reader needs. The drafter region (`draft_pos_bytes 2048`,
`draft_block_bytes 32768`) is untouched: this converts the target KV cache, not the drafter's
fp16 cache (AGENTS.md trap 42).

Fail-closed the gen_fp8.py way: every substitution is counted and asserted, and the input's
sha256 must be the registered one; a mismatch exits non-zero and writes nothing.
"""
import hashlib
import pathlib
import sys

SRC = "/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom"
SRC_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
OUT = pathlib.Path(__file__).resolve().parent / "storage.f4e2m1.loom"

FP8_POS, FP4_POS = 1024, 544
FP8_BLOCK, FP4_BLOCK = 16384, 8704

REPLACEMENTS = [
    ("kv_position_bytes",
     "%kv_position_bytes = scalar.constant " + str(FP8_POS) + " : i64",
     "%kv_position_bytes = scalar.constant " + str(FP4_POS) + " : i64"),
    ("block_bytes",
     "%block_bytes = scalar.constant " + str(FP8_BLOCK) + " : i64",
     "%block_bytes = scalar.constant " + str(FP4_BLOCK) + " : i64"),
    ("header",
     "// KV geometry: 16 planes (K and V per attention layer) of pool x " + str(FP8_POS) +
     " bytes (fp8 E4M3 KV heads x head_dim).",
     "// KV geometry: 16 planes (K and V per attention layer) of pool x " + str(FP4_POS) +
     " bytes (f4e2m1 payload, little_endian_nibbles, plus one e8m0 scale per 32 elements:"
     " 512 B payload + 32 B scales). Synthesized by apu-kv-fp4-20261207 from the registered"
     " fp8 storage " + SRC_SHA[:8] + "; the program that uses it is not built."),
]


def main() -> int:
    text = pathlib.Path(SRC).read_text()
    if hashlib.sha256(text.encode()).hexdigest() != SRC_SHA:
        sys.exit("gen_f4e2m1_storage: %s is not the registered storage (%s)"
                 % (SRC, hashlib.sha256(text.encode()).hexdigest()))
    for label, old, new in REPLACEMENTS:
        n = text.count(old)
        if n != 1:
            sys.exit("gen_f4e2m1_storage: %s matched %d times, expected 1" % (label, n))
        text = text.replace(old, new, 1)
    OUT.write_text(text)
    print("wrote %s" % OUT)
    print("sha256 %s" % hashlib.sha256(text.encode()).hexdigest())
    for label, _o, _n in REPLACEMENTS:
        print("  changed %s (1 substitution)" % label)
    print("arithmetic: payload 1024 elements x 0.5 B = %d B; scales 1024/32 = %d x 1 B = %d B;"
          " plane position = %d B; x 16 planes = %d B/token = %.1f KiB/token; page = %d x 16 ="
          " %d B (block_bytes); 16-B aligned: %s"
          % (1024 // 2, 1024 // 32, 1024 // 32, FP4_POS, FP4_POS * 16, FP4_POS * 16 / 1024.0,
             FP4_POS, FP4_BLOCK, "yes" if FP4_POS % 16 == 0 else "no"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
