#!/usr/bin/env python3
"""gen_f4e2m1_pair_storage.py — the FAVOURABLE-geometry f4e2m1 + e8m0 KV storage (lane B).

Read-only input: the registered fp8 storage of the deployed APU program
  loom-optimized:tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom  (5133094f...)

Output: work/storage.f4e2m1-pair.loom — that document with the `kv` region re-typed to the
favourable scale pair, in the pair-interleaved layout the companion program patch
(work/patch_fp4_pair.py -> work/llm.f4e2m1-pair-kv.loom) addresses:

    one position RECORD   1,104 B = K half 528 + V half 576   (both halves 16 B aligned)
      K half  528 B = [0,512) f4e2m1 payload (1,024 nibbles, little_endian_nibbles)
                      + [512,520) 8 e8m0 scales — scale_group_elements = 128, per_token:
                        one scale per head-row of 128 dims, i.e. along the axis the QK dot
                        reduces over, so it factors out of the MMA (NOTES.md §5)
                      + [520,528) alignment pad — payload_registers = 4 (expressions.py:233-240)
                        needs a 16 B start; 520 does not give one, 528 does
      V half  576 B = [528,1040) f4e2m1 payload (512 B)
                      + [1040,1104) 64 e8m0 scales — the per-channel table of a 16-position page
                        (1,024 channels x 1 B), carried inline at 64 B per position: the group
                        runs along the token axis the PV dot reduces over. A record that carried
                        payload without its scales would be 512 B and is a bug, not a
                        simplification.
    plane region          pool x 1,104 B      plane_count 8   (a plane holds K AND V now; the
                                                              program still reads 16 K/V planes —
                                                              %k_plane = 2*layer, layer 0..7)
    page (16 positions)  17,664 B = 1,104 x 16 -> %block_bytes, the storage's own contract
    token                 8,832 B = 8 x 1,104  (fp8 today: 16,384 B; lane 1's block_1d-32
                                                  default: 8,704 B; the design figure with K
                                                  unpadded at 520: 8,768 B — see the report)

The drafter region (`draft_pos_bytes 2048`, `draft_block_bytes 32768`) is untouched: this is the
target KV cache, not the drafter's fp16 cache (AGENTS.md trap 42), and the program's 2,048-byte
addresser `@g_kv_offset` keeps its geometry.

Two things this document does NOT settle, stated rather than hidden:
  * `%plane_count` drops 16 -> 8 because the arena is pair-interleaved. Anything that reads
    geometry_view[10] as "number of K/V planes" reads it as "number of plane regions" after this
    patch; the record is a single-stride structure and cannot carry two (the K/V split lives in
    the %rec_* constants below).
  * the pool the program admits is a contract, not a derivation: at 1,104 B x 8 planes the deck's
    68,719,476,736 B would derive 7,780,284 slots while the program's own `index.assume` ceiling
    is 4,194,304 (REPORT.md §4 records the same refusal for lane 1's pair).

Fail-closed the gen_fp8.py way: every substitution is counted and asserted against the input's
sha256, the byte map is checked against itself, and a mismatch exits non-zero and writes nothing.
"""
import hashlib
import pathlib
import sys

SRC = ("/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/"
       "storage.rebase-fp8.loom")
SRC_SHA = "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"
OUT = pathlib.Path(__file__).resolve().parent / "storage.f4e2m1-pair.loom"

FP8_POS, FP8_PLANES, FP8_BLOCK = 1024, 16, 16384
K_PAYLOAD, K_SCALE, K_PAD = 512, 8, 8
V_PAYLOAD, V_SCALE = 512, 64
K_BYTES, V_BYTES = K_PAYLOAD + K_SCALE + K_PAD, V_PAYLOAD + V_SCALE   # 528, 576
RECORD = K_BYTES + V_BYTES                                            # 1,104
PLANES = 8                                                            # pair regions
SLOTS_PER_PAGE = 16
BLOCK = RECORD * SLOTS_PER_PAGE                                       # 17,664

HEADER_OLD = ("// KV geometry: 16 planes (K and V per attention layer) of pool x 1024 bytes "
              "(fp8 E4M3 KV heads x head_dim).")
HEADER_NEW = """// KV geometry, f4e2m1 + e8m0 FAVOURABLE pair (apu-kv-fp4 lane B, 2026-12-08): the arena is
// pair-interleaved. 8 plane REGIONS of pool x 1,104 bytes, one record per position carrying
// BOTH planes of one layer:
//   K half 528 B  = 512 B f4e2m1 payload (1,024 nibbles) + 8 B e8m0 (scale_group_elements 128,
//                   per_token — one scale per 128-dim head row, along the axis QK reduces over)
//                   + 8 B pad to the 16 B boundary the four-register payload load needs.
//   V half 576 B  = 512 B f4e2m1 payload + 64 B e8m0 (the per-channel table of a 16-position
//                   page, 1,024 scales, inline at 64 B per position, along the axis PV reduces).
// page = 1,104 x 16 = 17,664 B (%block_bytes), token = 1,104 x 8 = 8,832 B against fp8 16,384.
// plane_count is 8 because a region now holds K and V together; the program still reads 16 K/V
// planes (%k_plane = 2*layer, layer 0..7) and its addresser halves the plane to find the record.
// Scales are part of the layout, not an afterthought: a 512 B payload-only record would be a
// different (and wrong) arena. Synthesized by apu-kv-fp4b-patch-20261208 from the registered fp8
// storage 5133094f; the matching program patch is work/llm.f4e2m1-pair-kv.loom and it is still a
// geometry patch — no quantizer, no dequant, e4m3 views — so nothing here is servable."""

MAP_OLD = "  %%kv_position_bytes = scalar.constant %d : i64" % FP8_POS
MAP_NEW = "\n".join([
    "  // byte map of one position record (lane B); names deliberately avoid the gate's",
    "  // `<region>_pos_bytes` pattern so `kv` stays the one region this storage declares",
    "  %%rec_kv_bytes = scalar.constant %d : i64" % RECORD,
    "  %%rec_k_bytes = scalar.constant %d : i64          // payload %d + scales %d + pad %d"
    % (K_BYTES, K_PAYLOAD, K_SCALE, K_PAD),
    "  %%rec_k_payload = scalar.constant %d : i64" % K_PAYLOAD,
    "  %%rec_k_scale = scalar.constant %d : i64          // 1,024 dims / 128 per head row"
    % K_SCALE,
    "  %%rec_k_pad = scalar.constant %d : i64            // 16 B alignment for 4-register loads"
    % K_PAD,
    "  %%rec_v_bytes = scalar.constant %d : i64          // payload %d + scales %d"
    % (V_BYTES, V_PAYLOAD, V_SCALE),
    "  %%rec_v_payload = scalar.constant %d : i64" % V_PAYLOAD,
    "  %%rec_v_scale = scalar.constant %d : i64          // 1,024 per-channel e8m0 per page of 16"
    % V_SCALE,
    "  %%kv_position_bytes = scalar.constant %d : i64" % RECORD,
])


def die(msg):
    sys.exit("gen_f4e2m1_pair_storage: %s" % msg)


def main() -> int:
    text = pathlib.Path(SRC).read_text()
    if hashlib.sha256(text.encode()).hexdigest() != SRC_SHA:
        die("%s is not the registered fp8 storage (%s)"
            % (SRC, hashlib.sha256(text.encode()).hexdigest()))
    # the byte map must be its own sum before it is written anywhere
    for label, got, want in (("K half", K_PAYLOAD + K_SCALE + K_PAD, K_BYTES),
                             ("V half", V_PAYLOAD + V_SCALE, V_BYTES),
                             ("record", K_BYTES + V_BYTES, RECORD),
                             ("page", RECORD * SLOTS_PER_PAGE, BLOCK),
                             ("token", RECORD * PLANES, RECORD * PLANES)):
        if got != want:
            die("byte map contradicts itself: %s %d != %d" % (label, got, want))
    if RECORD % 16 or K_BYTES % 16:
        die("record %d / K half %d must be multiples of 16 B" % (RECORD, K_BYTES))

    subs = [
        ("header", HEADER_OLD, HEADER_NEW, 1),
        ("kv_position_bytes + byte map", MAP_OLD, MAP_NEW, 1),
        ("plane_count", "  %%plane_count = scalar.constant %d : i64" % FP8_PLANES,
         "  %%plane_count = scalar.constant %d : i64" % PLANES, 1),
        ("block_bytes", "  %%block_bytes = scalar.constant %d : i64" % FP8_BLOCK,
         "  %%block_bytes = scalar.constant %d : i64" % BLOCK, 1),
    ]
    for label, old, new, expect in subs:
        n = text.count(old)
        if n != expect:
            die("%s matched %d time(s), expected %d" % (label, n, expect))
        text = text.replace(old, new, 1)
        print("  changed %s (%d substitution)" % (label, n))

    # the drafter region must still be the fp16 2,048 B/plane cache
    for label, needle in (("draft_pos_bytes", "  %draft_pos_bytes = scalar.constant 2048 : i64"),
                          ("draft_block_bytes",
                           "  %draft_block_bytes = scalar.constant 32768 : i64"),
                          ("page constant", "  %c16_i64 = scalar.constant 16 : i64")):
        if text.count(needle) != 1:
            die("%s: expected the registered %r once, found %d"
                % (label, needle.strip(), text.count(needle)))
        print("  kept    %s (%s)" % (label, needle.split("= ")[1].split(" :")[0].strip()))

    OUT.write_text(text)
    print("wrote   %s" % OUT)
    print("sha256  %s" % hashlib.sha256(text.encode()).hexdigest())
    pool = 4194304
    print("arith   record %d = K %d (%d+%d+%d) + V %d (%d+%d); page %d = %d x %d; token %d = "
          "%d x %d" % (RECORD, K_BYTES, K_PAYLOAD, K_SCALE, K_PAD, V_BYTES, V_PAYLOAD, V_SCALE,
                       BLOCK, RECORD, SLOTS_PER_PAGE, RECORD * PLANES, PLANES, RECORD))
    print("        vs design 8,768 (K unpadded 520): %+d B/token; vs lane 1 8,704: %+d; "
          "vs fp8 16,384: %+.1f %%" % (RECORD * PLANES - 8768, RECORD * PLANES - 8704,
                                       100.0 * (RECORD * PLANES - 16384) / 16384))
    print("        arena at the program's admitted pool %d: %d B (%.2f GiB), fp8 same pool "
          "%d B (%.2f GiB)" % (pool, pool * RECORD * PLANES,
                               pool * RECORD * PLANES / 2.0 ** 30, pool * 16384,
                               pool * 16384 / 2.0 ** 30))
    print("        derived pool from the deck: 68,719,476,736 // %d = %d — the program assumes "
          "<= 4,194,304, so the pool must be STATED (REPORT.md §4)"
          % (RECORD * PLANES, 68719476736 // (RECORD * PLANES)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
