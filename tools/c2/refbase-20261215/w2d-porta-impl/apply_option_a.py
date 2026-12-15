#!/usr/bin/env python3
"""Lane W2-D (halogen) Port A implementation -- apply the Q2 Option-A change set.

Design of record : ../q2-fp8kv/PLAN.md section 2 (Option A: fp8 e4m3 KV on the reference
                   package, ~20 constant/element-type sites) plus its compile-checked
                   skeletons ../q2-fp8kv/skeleton/skel_fp8_attn_tile.loom and
                   ../q2-fp8kv/skeleton/skel_fp8_kv_write.loom -- the skeletons are the
                   source of the exact e4m3 op syntax, so nothing here invents an SDK API.

Inputs (created by the lane):
    tmp_ref_ref/   untouched `cp -r` of /home/user/projects/loom-optimized/tmp/ref-r9700
    tmp_ref/       the ported copy (this script's output)

U1 fix (lane W5-C, 2026-12-15, record: ../w4c-porta-l1/records/u1-config-fix.md):
    @inkling.conv_origin / @inkling.ring_bytes / @inkling.slot_bytes (config.loom :39/:41/:43)
    now carry the fp8 sizes 83886080 / 83886080 / 87719936 instead of the f16 sizes
    167772160 / 167772160 / 171606016. W2-D left them at the reference value and filed the
    inconsistency as U1; the values are forced by the same element-size halving
    (ring = 40 x 2 097 152, slot = ring + conv 3 833 856) and equal the patched hooks
    constant %o167772160 = 83886080 and storage %recurrent_bytes = 87719936, so a rebuild
    of tmp_ref from this table reproduces them (3 extra sites, EXPECTED_TOTAL 32 -> 35).

Usage:
    python3 apply_option_a.py            # patch ./tmp_ref (must be byte-pristine)
    python3 apply_option_a.py --check    # verify ./tmp_ref reproduces the recorded result

Fail-closed contract (AGENTS: no silent edits):
  F1  before touching a file its sha256 must equal the sha256 of the same path under
      PRISTINE -- patching twice or patching a hand-edited file aborts;
      in --check mode the target must instead be byte-equal to the recomputed result.
  F2  every site names a 1-based line number and the EXACT expected text at that line
      (multi-line hunks carry the whole block); any mismatch aborts with file:line,
      expected and found.
  F3  per-file and global site counts must equal the declared EXPECTED_COUNTS.
  F4  after the edit, every post-condition regex must match its declared occurrence
      count in the patched text -- this is what catches the 2x element-size class of
      error (a `view<8xf16>` left on an f8E4M3 region, a stale `view<41896xi32>`, a
      stray 32768/262144/4096/171606016 left behind).
  F5  files not listed in EXPECTED_COUNTS must be byte-identical to pristine.

Outputs: patched tree in ./tmp_ref, records/hunks.json (every hunk + shas + counts).
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PRISTINE = os.path.join(HERE, "tmp_ref_ref")     # untouched copy of tmp/ref-r9700
TARGET = os.path.join(HERE, "tmp_ref")           # the ported copy
RECORDS = os.path.join(HERE, "records")
SOURCE_OF_TRUTH = "/home/user/projects/loom-optimized/tmp/ref-r9700"

# --------------------------------------------------------------------------- sites
# (file, line_in_pristine, expected_text_or_block, replacement_lines, origin)
#   origin "plan"   = a row of q2-fp8kv/PLAN.md section 2 (or its comment line)
#   origin "forced" = mechanically implied by a plan row (view type / assume range that
#                     must track a changed size; leaving it stale would be a wrong program)
SITES = [
    # ---- program/storage.loom (PLAN section 2, table 1) -----------------------
    ("program/storage.loom", 12,
     "// Recurrent region: local ring of 40 visits (4096 B per entry, 1024 entries), "
     "then the conv state of 48 visits at ring_bytes + visit * 79872.",
     ["// Recurrent region: local ring of 40 visits (2048 B per entry, 1024 entries), "
      "then the conv state of 48 visits at ring_bytes + visit * 79872."],
     "plan"),
    ("program/storage.loom", 31,
     "  %kv_token_bytes = scalar.constant 32768 : i64",
     ["  %kv_token_bytes = scalar.constant 16384 : i64"],
     "plan"),
    ("program/storage.loom", 32,
     "  %page_bytes = scalar.constant 262144 : i64",
     ["  %page_bytes = scalar.constant 131072 : i64"],
     "plan"),
    ("program/storage.loom", 34,
     "  %plane_token_bytes = scalar.constant 4096 : i64",
     ["  %plane_token_bytes = scalar.constant 2048 : i64"],
     "plan"),
    ("program/storage.loom", 37,
     "  %recurrent_bytes = scalar.constant 171606016 : i64",
     ["  %recurrent_bytes = scalar.constant 87719936 : i64"],
     "plan"),

    # ---- program/config.loom (PLAN section 2, table 6) -----------------------
    # @inkling.kv_token_bytes is per-visit-plane in the reference reading (8 x 4096 =
    # 32768 = storage.loom kv_token_bytes), so the fp8 reading is 8 x 2048 = 16384.
    ("program/config.loom", 33,
     "config.def @inkling.kv_token_bytes = 4096 : index",
     ["config.def @inkling.kv_token_bytes = 2048 : index"],
     "plan"),
    # U1 fix (W5-C): the three remaining ring-geometry keys have to track the same halving --
    # left at the reference values they contradict the patched storage/hooks constants in the
    # same package (w4c-porta-l1/records/u1-config-fix.md; forced by the :33/31/37 rows).
    ("program/config.loom", 39,
     "config.def @inkling.conv_origin = 167772160 : index",
     ["config.def @inkling.conv_origin = 83886080 : index"],
     "forced"),
    ("program/config.loom", 41,
     "config.def @inkling.ring_bytes = 167772160 : index",
     ["config.def @inkling.ring_bytes = 83886080 : index"],
     "forced"),
    ("program/config.loom", 43,
     "config.def @inkling.slot_bytes = 171606016 : index",
     ["config.def @inkling.slot_bytes = 87719936 : index"],
     "forced"),

    # ---- program/dispatch/hooks_attn.loom (PLAN section 2, table 2; both hooks) --
    ("program/dispatch/hooks_attn.loom", 55,
     "  %o4096 = index.constant 4096 : offset",
     ["  %o4096 = index.constant 2048 : offset"],
     "plan"),
    ("program/dispatch/hooks_attn.loom", 57,
     "  %o4194304 = index.constant 4194304 : offset",
     ["  %o4194304 = index.constant 2097152 : offset"],
     "plan"),
    ("program/dispatch/hooks_attn.loom", 62,
     "  %o167772160 = index.constant 167772160 : offset",
     ["  %o167772160 = index.constant 83886080 : offset"],
     "plan"),
    ("program/dispatch/hooks_attn.loom", 88,
     "  %o4096 = index.constant 4096 : offset",
     ["  %o4096 = index.constant 2048 : offset"],
     "plan"),
    ("program/dispatch/hooks_attn.loom", 90,
     "  %o4194304 = index.constant 4194304 : offset",
     ["  %o4194304 = index.constant 2097152 : offset"],
     "plan"),
    ("program/dispatch/hooks_attn.loom", 95,
     "  %o167772160 = index.constant 167772160 : offset",
     ["  %o167772160 = index.constant 83886080 : offset"],
     "plan"),

    # ---- program/kernel/attn/attn_kv_append.loom (writer, PLAN table 3) ------
    ("program/kernel/attn/attn_kv_append.loom", 16,
     "  %c16_o = index.constant 16 : offset",           # 8 values x element size
     ["  %c16_o = index.constant 8 : offset"],
     "plan"),
    ("program/kernel/attn/attn_kv_append.loom", 18,
     "  %c262144 = index.constant 262144 : offset",     # page stride
     ["  %c262144 = index.constant 131072 : offset"],
     "plan"),
    ("program/kernel/attn/attn_kv_append.loom", 19,
     "  %c32768 = index.constant 32768 : offset",       # head stride = 2 kinds x kind stride
     ["  %c32768 = index.constant 16384 : offset"],
     "plan"),
    ("program/kernel/attn/attn_kv_append.loom", 20,
     "  %c16384 = index.constant 16384 : offset",       # K->V stride = 64 tok x 128 dim x 1 B
     ["  %c16384 = index.constant 8192 : offset"],
     "plan"),
    ("program/kernel/attn/attn_kv_append.loom", 21,
     "  %c256_o = index.constant 256 : offset",         # token stride inside a page
     ["  %c256_o = index.constant 128 : offset"],
     "plan"),
    ("program/kernel/attn/attn_kv_append.loom", 90,     # two-line hunk (view + store)
     ["        %dst = buffer.view %state[%dst_off] : buffer -> view<8xf16>",
      "        vector.store %value, %dst[0] : vector<8xf16>, view<8xf16>"],
     ["        %dstf = vector.extf %value : vector<8xf16> to vector<8xf32>",
      "        %dst8 = vector.fptrunc %dstf : vector<8xf32> to vector<8xf8E4M3>",
      "        %dst = buffer.view %state[%dst_off] : buffer -> view<8xf8E4M3>",
      "        vector.store %dst8, %dst[0] : vector<8xf8E4M3>, view<8xf8E4M3>"],
     "plan"),  # syntax copied verbatim from skeleton/skel_fp8_kv_write.loom:398-401
               # (compiled rc=0 on SDK 0.3.0 / gfx1201; see records/artifact-hashes.txt)

    # ---- program/kernel/attn/attn_tile.loom (reader, PLAN table 4) -----------
    ("program/kernel/attn/attn_tile.loom", 43,
     "  %cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf16>",
     ["  %cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf8E4M3>"],
     "plan"),   # 8192 x 1 B == the K sub-block of a 64-token page at fp8 (was 8192 x 2 B f16)
    ("program/kernel/attn/attn_tile.loom", 72,
     "      %c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>",
     ["      %c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>",
      "      %c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>"],
     "plan"),
    ("program/kernel/attn/attn_tile.loom", 89,
     "      %c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>",
     ["      %c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>",
      "      %c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>"],
     "plan"),
    ("program/kernel/attn/attn_tile.loom", 231,
     "  %c32768 = index.constant 32768 : index",        # head stride (scaled by %c1_o)
     ["  %c32768 = index.constant 16384 : index"],
     "plan"),
    ("program/kernel/attn/attn_tile.loom", 232,
     "  %c16384 = index.constant 16384 : offset",       # K -> V offset
     ["  %c16384 = index.constant 8192 : offset"],
     "plan"),
    ("program/kernel/attn/attn_tile.loom", 234,
     "  %c262144 = index.constant 262144 : offset",     # page stride
     ["  %c262144 = index.constant 131072 : offset"],
     "plan"),

    # ---- program/dispatch/spans.loom (fork copy, PLAN table 5) ---------------
    ("program/dispatch/spans.loom", 100,
     "// Grid: x = 1024 chunks of 41896 words (the region is 42,901,504 words), y = span.",
     ["// Grid: x = 1024 chunks of 21416 words (the region is 21,929,984 words), y = span."],
     "plan"),  # comment of the kernel whose chunk geometry the plan row changes
    ("program/dispatch/spans.loom", 113,
     "  %chunk_bytes = index.constant 167584 : offset",
     ["  %chunk_bytes = index.constant 85664 : offset"],
     "plan"),
    ("program/dispatch/spans.loom", 114,
     "  %words = index.constant 41896 : index",
     ["  %words = index.constant 21416 : index"],
     "plan"),
    ("program/dispatch/spans.loom", 150,
     "      %src = buffer.view %arena[%src_at] : buffer -> view<41896xi32>",
     ["      %src = buffer.view %arena[%src_at] : buffer -> view<21416xi32>"],
     "forced"),  # a 41,896-word view of an 85,664-byte chunk would read past the chunk
    ("program/dispatch/spans.loom", 151,
     "      %dst = buffer.view %arena[%dst_at] : buffer -> view<41896xi32>",
     ["      %dst = buffer.view %arena[%dst_at] : buffer -> view<21416xi32>"],
     "forced"),
    ("program/dispatch/spans.loom", 153,
     "        %at = index.assume %j [range(%j, 0, 41895)] : index",
     ["        %at = index.assume %j [range(%j, 0, 21415)] : index"],
     "forced"),  # loop is [0 to %words); the assume must describe the new word count
    ("program/dispatch/spans.loom", 154,
     "        %value = view.load %src[%at] : view<41896xi32> -> i32",
     ["        %value = view.load %src[%at] : view<21416xi32> -> i32"],
     "forced"),
    ("program/dispatch/spans.loom", 155,
     "        view.store %value, %dst[%at] : i32, view<41896xi32>",
     ["        view.store %value, %dst[%at] : i32, view<21416xi32>"],
     "forced"),
]

EXPECTED_COUNTS = {
    "program/storage.loom": 5,
    "program/config.loom": 4,
    "program/dispatch/hooks_attn.loom": 6,
    "program/kernel/attn/attn_kv_append.loom": 6,   # 5 constants + 1 two-line store hunk
    "program/kernel/attn/attn_tile.loom": 6,        # 3 constants + 3 view/load sites
    "program/dispatch/spans.loom": 8,               # 3 plan rows + 5 forced mirrors
}
EXPECTED_TOTAL = sum(EXPECTED_COUNTS.values())      # 35 hunks (32 W2-D + 3 U1 config keys)

# ------------------------------------------------------------------- post checks
# (regex, expected_occurrences) on the patched text -- byte-arithmetic mirrors.
POST = {
    "program/storage.loom": [
        (r"%kv_token_bytes = scalar\.constant 16384 : i64", 1),
        (r"%page_bytes = scalar\.constant 131072 : i64", 1),
        (r"%plane_token_bytes = scalar\.constant 2048 : i64", 1),
        (r"%recurrent_bytes = scalar\.constant 87719936 : i64", 1),
        (r"\b32768\b", 0),            # no stale f16 per-token total
        (r"\b262144\b", 0),           # no stale f16 page size
        (r"\b4096\b", 0),             # no stale f16 per-plane size
        (r"\b171606016\b", 0),        # no stale f16 recurrent size
        (r"\b16384\b", 1),            # only the new kv_token_bytes
        (r"\b2048\b", 2),             # plane_token_bytes + the untouched %token_bytes
        (r"\b64\b", 3),               # block_tokens, %view_stride, geometry_view[0] store
    ],
    "program/config.loom": [
        (r"config\.def @inkling\.kv_token_bytes = 2048 : index", 1),
        (r"config\.def @inkling\.kv_token_bytes = 4096", 0),
        # U1 fix (W5-C): ring geometry keys now carry the fp8 sizes; the f16 values must be gone
        (r"config\.def @inkling\.conv_origin = 83886080 : index", 1),
        (r"config\.def @inkling\.conv_origin = 167772160", 0),
        (r"config\.def @inkling\.ring_bytes = 83886080 : index", 1),
        (r"config\.def @inkling\.ring_bytes = 167772160", 0),
        (r"config\.def @inkling\.slot_bytes = 87719936 : index", 1),
        (r"config\.def @inkling\.slot_bytes = 171606016", 0),
    ],
    "program/dispatch/hooks_attn.loom": [
        (r"%o4096 = index\.constant 2048 : offset", 2),      # both hooks
        (r"%o4096 = index\.constant 4096 : offset", 0),
        (r"%o4194304 = index\.constant 2097152 : offset", 2),
        (r"%o4194304 = index\.constant 4194304 : offset", 0),
        (r"%o167772160 = index\.constant 83886080 : offset", 2),
        (r"%o167772160 = index\.constant 167772160 : offset", 0),
        (r"%o79872 = index\.constant 79872 : offset", 2),    # conv state untouched
        (r"view<4096xf32>", 2),  # the two attn_k_conv/attn_v_conv weight views (not KV bytes)
        (r"= index\.constant 4096 : offset", 0),   # no f16 plane-size constant left
    ],
    "program/kernel/attn/attn_kv_append.loom": [
        (r"view<8xf8E4M3>", 2),       # %dst declaration + the store's view operand
        (r"vector<8xf8E4M3>", 2),     # fptrunc result + the store's value operand
        (r"view<8xf16>", 0),          # the f16 store view is gone
        (r"vector\.extf %value : vector<8xf16> to vector<8xf32>", 1),
        (r"vector\.fptrunc %dstf : vector<8xf32> to vector<8xf8E4M3>", 1),
        (r"%c16_o = index\.constant 8 : offset", 1),
        (r"%c262144 = index\.constant 131072 : offset", 1),
        (r"%c32768 = index\.constant 16384 : offset", 1),
        (r"%c16384 = index\.constant 8192 : offset", 1),
        (r"%c256_o = index\.constant 128 : offset", 1),
        (r"view<\[%cap\]x1024xf16>", 2),   # k_act / v_act stay f16 (they are activations)
    ],
    "program/kernel/attn/attn_tile.loom": [
        (r"view<8192xf8E4M3>", 3),    # 1 view + 2 load annots
        (r"view<8192xf16>", 0),
        (r"vector<8xf8E4M3>", 2),
        (r"vector\.extf %c8 : vector<8xf8E4M3> to vector<8xf16>", 2),
        (r"%c32768 = index\.constant 16384 : index", 1),
        (r"%c16384 = index\.constant 8192 : offset", 1),
        (r"%c262144 = index\.constant 131072 : offset", 1),
        (r"\b262144\b", 1),           # only the (renamed) %c262144 constant
        (r"view<64x136xf16>", 4),     # LDS stage untouched
    ],
    "program/dispatch/spans.loom": [
        (r"\b41896\b", 0),
        (r"\b41895\b", 0),
        (r"\b167584\b", 0),
        (r"view<21416xi32>", 4),
        (r"%words = index\.constant 21416 : index", 1),
        (r"%chunk_bytes = index\.constant 85664 : offset", 1),
        (r"\[range\(%j, 0, 21415\)\]", 1),
    ],
}


def sha256_file(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def by_file_sites():
    grouped = {}
    for rel, line, expect, repl, origin in SITES:
        grouped.setdefault(rel, []).append((line, expect, repl, origin))
    # F3
    if len(SITES) != EXPECTED_TOTAL:
        die(f"site list has {len(SITES)} entries, EXPECTED_TOTAL is {EXPECTED_TOTAL}")
    for rel in sorted(grouped):
        if rel not in EXPECTED_COUNTS:
            die(f"{rel}: sites present but not declared in EXPECTED_COUNTS")
        if len(grouped[rel]) != EXPECTED_COUNTS[rel]:
            die(f"{rel}: {len(grouped[rel])} site entries vs EXPECTED_COUNTS "
                f"{EXPECTED_COUNTS[rel]}")
    for rel in EXPECTED_COUNTS:
        if rel not in grouped:
            die(f"{rel}: declared in EXPECTED_COUNTS but has no sites")
    return grouped


def patched(rel):
    """(pristine_text, patched_text) with every site validated against pristine (F2)."""
    pri_path = os.path.join(PRISTINE, rel)
    if not os.path.isfile(pri_path):
        die(f"pristine file missing: {pri_path}")
    before = open(pri_path, encoding="utf-8").read().splitlines()
    out = list(before)
    hunks = []
    for line, expect, repl, origin in sorted(by_file_sites()[rel], key=lambda s: -s[0]):
        old = expect if isinstance(expect, list) else [expect]
        if line + len(old) - 1 > len(before):
            die(f"{rel}:{line}: block of {len(old)} lines runs past end "
                f"({len(before)} lines)")
        found = before[line - 1:line - 1 + len(old)]
        if found != old:
            die(f"{rel}:{line}: pristine text mismatch\n"
                f"  expected: {old}\n  found:    {found}")
        out[line - 1:line - 1 + len(old)] = repl
        hunks.append({"file": rel, "line": line, "removed": old,
                      "added": repl, "origin": origin})
    return "\n".join(before) + "\n", "\n".join(out) + "\n", hunks


def main(argv):
    check_only = "--check" in argv
    grouped = by_file_sites()
    os.makedirs(RECORDS, exist_ok=True)
    all_hunks, manifest_files = [], []

    for rel in sorted(grouped):
        tgt = os.path.join(TARGET, rel)
        if not os.path.isfile(tgt):
            die(f"target file missing: {tgt}")
        pri_text, new_text, hunks = patched(rel)
        cur = open(tgt, encoding="utf-8").read()
        if check_only:
            if cur != new_text:
                die(f"{rel}: --check failed, {tgt} does not reproduce the recorded edit")
        if not check_only:
            with open(tgt, "w", encoding="utf-8") as f:
                f.write(new_text)
        sha_after = sha256_file(tgt)
        if sha_after != hashlib.sha256(new_text.encode("utf-8")).hexdigest():
            die(f"{rel}: written bytes differ from the computed patch")
        manifest_files.append({"path": rel, "sites": len(grouped[rel]),
                               "sha256_pristine": hashlib.sha256(pri_text.encode()).hexdigest(),
                               "sha256_patched": sha_after})
        all_hunks.extend(hunks)

    # F5: nothing else in the tree may differ
    if not check_only:
        ref = {os.path.relpath(os.path.join(r, f), PRISTINE)
               for r, _d, fs in os.walk(PRISTINE) for f in fs}
        got = {os.path.relpath(os.path.join(r, f), TARGET)
               for r, _d, fs in os.walk(TARGET) for f in fs}
        if ref != got:
            die(f"file set differs from pristine: {sorted(ref ^ got)}")
        changed = {rel for rel in sorted(got)
                   if sha256_file(os.path.join(TARGET, rel))
                   != sha256_file(os.path.join(PRISTINE, rel))}
        if changed != set(grouped):
            die(f"changed set {sorted(changed)} != declared {sorted(grouped)}")

    doc = {
        "lane": "w2d-porta-impl",
        "date": "2026-12-15",
        "design_of_record": "tools/c2/refbase-20261215/q2-fp8kv/PLAN.md section 2 (Option A)",
        "skeleton_syntax_source": "q2-fp8kv/skeleton/skel_fp8_attn_tile.loom, "
                                  "skel_fp8_kv_write.loom (compile-checked 2026-12-15)",
        "source_of_truth": SOURCE_OF_TRUTH,
        "pristine_copy": "tmp_ref_ref (untouched cp -r of the source tree)",
        "patched_copy": "tmp_ref",
        "expected_site_counts": EXPECTED_COUNTS,
        "expected_total_hunks": EXPECTED_TOTAL,
        "removed_lines": sum(len(h["removed"]) for h in all_hunks),
        "added_lines": sum(len(h["added"]) for h in all_hunks),
        "files": manifest_files,
        "hunks": sorted(all_hunks, key=lambda h: (h["file"], h["line"])),
    }
    with open(os.path.join(RECORDS, "hunks.json"), "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(f"{'checked' if check_only else 'patched'}: {len(grouped)} files, "
          f"{len(all_hunks)} hunks ({EXPECTED_TOTAL} declared), "
          f"{doc['removed_lines']} lines removed / {doc['added_lines']} added")
    for mf in manifest_files:
        print(f"  {mf['path']:44s} {mf['sites']} sites  "
              f"{mf['sha256_pristine'][:12]} -> {mf['sha256_patched'][:12]}")


if __name__ == "__main__":
    main(sys.argv[1:])
