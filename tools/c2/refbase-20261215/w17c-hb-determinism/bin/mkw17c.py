#!/usr/bin/env python3
"""mkw17c.py — W17-C: the H-B candidate — dense-list port (W7-D fix (c)) ALONE on the
pristine deployed base 534f6e73, with no cov contract change.

Lane W17-C (implement-qwen4), 2026-12-16. No card, no service. Reads (READ ONLY):
    ../w8a-combined/build/casper-deployed.w8a-combined.loom
    (deployed base: 113c95b7 + gemv group fusion + FK1-lite + FK3-sound; sha256
     534f6e73..., 84,701 lines; w8a-combined ledger row, lean-kernel AGENTS.md §2)
Writes (all under this dir):
    casper-deployed.w17c-hb.loom    the patched monolith (H-B candidate, NOT a card claim)
    w17c-hb.patch                   unified diff base -> patched (round-trip verified)
    build/edited.json               the edited blocks + census (parity.py input)
    build/expected_changed_roots.json
    artifacts.sha256

What H-B is (W7-D REPORT.md §2, verbatim definition)
----------------------------------------------------
"H-B (secondary, and it is the one the program can actually fix by itself). Indirect
dispatch makes a *launch size* a memory read, and the value read is produced by relaxed
atomics." Concretely, in g_attention_fallback_list (base def :17876-18011):
  * two relaxed-atomic slot stealings, base :17979 and :17991
        %slot32  = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c256_slot]
                      {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32
        %pslot32 = view.atomic.rmw<addi> %c1_i32, %scratch_view[%c258_slot]
                      {ordering = relaxed, scope = workgroup} : i32, view<260xi32> -> i32
    distribute short-run tokens over %list and block-start tokens over the partial tile
    list. The ENTRY ORDER of both lists is a function of atomic arrival order — schedule
    dependent. (Line numbers :17979/:17991 are identical in stock 113c95b7 and in this
    base; the file grew BELOW this point: 83,583 -> 84,701 lines.)
  * count[0] (the fallback-list length) is written from the atomic counter (:18005, lane 0
    after the barrier) and is then read back as the GRID SIZE of the three consumer
    kernels — 192 launch sites `kernel.launch @g16_ink_attn_{split_listed,
    split_listed_swa,combine_listed}[%fallback_count](...) : [buffer](...)` — i.e. a
    launch size is a memory read.
W6-B audited the atomics value-neutral (C2: consumers recompute each token independently;
the program comment :17969-17970 "order does not matter, each is computed on its own").
W7-D's point: value-neutrality does NOT cover "the count itself is stale or the entries it
counts are not yet visible: a short count silently launches fewer workgroups, and the
tokens whose partials are never written leave stale %po/%pm/%pl partials that the combine
kernel then consumes without any way to tell 'not computed' from 'computed'" (W7-D §2).
H-B is therefore a CANDIDATE mechanism for the deep-context nondeterminism, not a proven
one: W16-B facts — "whether it *is* the mechanism is unproven (W6-B: value-neutral audit;
W7-D: the count case is the counter)". It is schedule-dependent and shared by all four
same-lineage programs, consistent with W6-B's program-invariance observation.

What this patch does (fix (c), the dense-list port)
---------------------------------------------------
Ported VERBATIM from W11-A's mkw11a.py §(c) (itself a verbatim port of W8-B's mkw8b.py
§(c); same anchors, same assertions, same SSA names %cw8b_*; only the comment labels
moved). The relaxed-atomic builder is deleted, not tuned:
  * g_attention_fallback_list: scratch 1040 B -> 2080 B (view<260xi32> -> view<520xi32>);
    the fallback list becomes DENSE — entry = token + 1 when the token is listed, 0
    otherwise — every position written once by its owner lane, so list[] is a function of
    the packets alone; the partial list is compacted by per-lane counts + exclusive
    prefix-sum IN TOKEN ORDER (the same machinery the tile list already used); count[0]
    and tiles[tokens/2] keep their meaning (lane 0 after the retained final barrier).
  * the three consumers (g16_ink_attn_split_listed ×16 sites, _swa ×80, combine_listed
    ×96): def header (%count_buffer: buffer) -> (%tokens: index); launch.config
    workgroups(%count, ...) -> workgroups(%tokens, ...) — the launch dimension is now the
    token index expression %t, NOT a buffer read; the body decodes the dense list
    (listed = entry != 0, token = entry - 1); split's live gate becomes
    listed & live; combine's dead-token zeroing becomes listed & !live, so unlisted
    positions are never written (same buffer effect as not launching them).
  * the 192 launch sites: `[%fallback_count]` -> `[%t]`, ` : [buffer](` -> ` : [index](`
    (file-wide ` : [buffer](` is asserted to be exactly these 192 lines on the base).
  * the two workgroup-local atomics at base :43462/:43525 (g_moe_bucket scatter) are
    OUT OF SCOPE and stay (W6-B C2 found them value-neutral; W8-B left them).

What this patch does NOT do (deliberately)
------------------------------------------
No records[2]/cov change: W11-A (a) and (b') are NOT ported. W16-B: on the chat path the
traced host publishes the fork word atomically with every COW, so cov is a NO-OP unless
the deployed binary violates the traced invariant; the H-B fingerprint comparison must
isolate the builder change, so this artifact differs from the deployed base ONLY in the
four kernels below (+ the launch-site annotations in the command band, which is not a
compile root). Post-asserts check records[2] loads are still 0 and that @g_gdn_slots and
g_ink_swa_fork_copy_all are byte-unchanged.

Equivalence / soundness argument (what is proved, what is not)
--------------------------------------------------------------
proved_symbolic (construction; same argument as W8-B SOUNDNESS.md §4 and W11-A REPORT §"What
I measured" — verbatim port):
  1. The SET of listed tokens is unchanged (same predicates g_run_qualifies /
     g_block_starts / g_tile_starts, same token loop). Only the PLACEMENT changes:
     atomic-arrival order -> token-indexed dense placement.
  2. Per-token computation is untouched and token-indexed: split writes
     part_acc[%token, %hd, %sp, %lane] / part_ml[%token, ...]; combine reads
     part_ml/part_acc[token] in fixed sp order. Two different placements of the same
     token set therefore produce the same values at the same addresses.
  3. The launch set of ACTIVE workgroups is unchanged: base launched one (slot, kh, sp)
     triple per listed token (grid = count, slot < count); patched launches one (t, kh,
     sp) triple per token with t < tokens, of which exactly the listed ones do work
     (listed gate) and the rest write nothing. Unlisted tokens' out/part slots are
     untouched on both sides.
  4. count[0]/tiles[half] keep their meaning and their writer (lane 0, after barrier);
     they are no longer consumed as a grid dimension anywhere (%fallback_count census 0).
  5. The partial tile list changes ORDER only (atomic arrival -> token order); its
     consumer (g_attention_flash2_partial) is untouched and computes each listed block
     independently ("each is computed on its own", base :17969-17970).
tested (compile level, bin/compile-all.sh + bin/parity.py): whole-monolith gfx1201 sweep,
166 roots, base vs patched — equal exit codes, byte-identical .hsaco everywhere EXCEPT
the four edited roots (which must differ: an edit that vanishes in codegen is a failed
patch). The command band (192 re-annotated launch sites in @llm_advance/@llm_verify) is
not a compile root but is typechecked by every root-scoped compile (W14-C parity note).
NOT proved: that H-B is the defect mechanism, and that this patch fixes the observed
nondeterminism — W16-B: unproven as the mechanism. The fingerprint gate (PLAN.md §4) is
the receipt: baseline 534f6e73 vs this artifact on the same 32-round deck.

Fail-closed policy (mkw8b/mkw11a/mkw14b conventions): sha256+md5-pinned input; every
anchor matches exactly once inside its brace-matched kernel range; every substitution
asserts its count; new SSA names asserted unused in their kernel before insertion;
post-rewrite census asserted; patch round-trip (patch -p1 reproduces the artifact
byte-for-byte); re-render determinism; records[2] census == 0 (the (a)/(b') isolation).
"""
import hashlib, json, os, re, shutil, subprocess, tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # w17c-hb-determinism/
C2 = os.path.dirname(HERE)                                                   # refbase-20261215/
SRC = os.path.join(C2, "w8a-combined", "build", "casper-deployed.w8a-combined.loom")
PIN_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
PIN_MD5 = "d1a94ca30af8f9236f15ff69533e3b39"
OUT = os.path.join(HERE, "casper-deployed.w17c-hb.loom")
PATCH = os.path.join(HERE, "w17c-hb.patch")
BUILD = os.path.join(HERE, "build")

# the four kernel blocks this patch edits; nothing else may change
EDITED_BLOCKS = ["kernel:g_attention_fallback_list",
                 "kernel:g16_ink_attn_split_listed",
                 "kernel:g16_ink_attn_split_listed_swa",
                 "kernel:g16_ink_attn_combine_listed"]

raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN_SHA, "base sha256 mismatch (fail closed)"
assert hashlib.md5(raw).hexdigest() == PIN_MD5, "base md5 mismatch (fail closed)"
orig_lines = raw.decode().split("\n")
n_lines = len(orig_lines)
assert n_lines == 84702, f"line count moved: {n_lines} (84701 lines + trailing split)"
lines = list(orig_lines)

# ---------------------------------------------------------------- helpers
def find_unique(pat, why, lo=0, hi=None):
    hi = hi if hi is not None else len(lines)
    hits = [i for i in range(lo, hi) if pat in lines[i]]
    assert len(hits) == 1, f"{why}: {len(hits)} hits for {pat!r} in [{lo},{hi})"
    return hits[0]

def find_all(pat, why, expect):
    hits = [i for i, l in enumerate(lines) if pat in l]
    assert len(hits) == expect, f"{why}: {len(hits)} hits != {expect}"
    return hits

def kernel_range(def_idx):
    depth = 0
    for i in range(def_idx, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0 and i > def_idx:
            return def_idx, i
    raise AssertionError(f"kernel at {def_idx} never closed")

def replace_exact(old_lines, new_lines, why, lo=0, hi=None):
    hi = hi if hi is not None else len(lines)
    m = len(old_lines)
    hits = [i for i in range(lo, hi - m + 1) if lines[i:i + m] == old_lines]
    assert len(hits) == 1, f"{why}: {len(hits)} exact hits"
    s = hits[0]
    lines[s:s + m] = new_lines
    return s

def assert_names_unused(names, lo, hi, why):
    body = "\n".join(lines[lo:hi + 1])
    for nm in names:
        assert f"%{nm}" not in body, f"{why}: name %{nm} already used in kernel"

def cnt(pat, ls=None):
    return sum(l.count(pat) for l in (ls if ls is not None else lines))

# ---------------------------------------------------------------- (c1) builder (verbatim from mkw8b.py)
bi = find_unique('kernel.def export("g_attention_fallback_list")', "builder def")
b_lo, b_hi = kernel_range(bi)
assert cnt("  %scratch_bytes = index.constant 1040 : offset", lines[b_lo:b_hi + 1]) == 1
sb = find_unique("  %scratch_bytes = index.constant 1040 : offset", "scratch_bytes", b_lo, b_hi + 1)
lines[sb] = "  %scratch_bytes = index.constant 2080 : offset"

REG_OLD_HEAD = "  // Every token of a run shorter than 9 is the listed fallback's; the blocks of a longer run that flash2 does not take"
rs = find_unique(REG_OLD_HEAD, "builder region head", b_lo, b_hi + 1)
rr = None
for i in range(rs, b_hi + 1):
    if lines[i] == "  kernel.return":
        rr = i
        break
assert rr is not None, "builder kernel.return not found after region head"
old_region = lines[rs:rr]
assert sum(1 for l in old_region if "view.atomic.rmw" in l) == 2, "region atomic count != 2"
assert sum(1 for l in old_region if "view<260xi32>" in l) == 4, "region 260-view count != 4"

REG_NEW = """  // W17-C (H-B candidate; dense-list port of W8-B (c) via W11-A): dense list, no relaxed atomics. Every token writes its
  // own fallback-list entry (token + 1 when the token is the fallback's, 0 otherwise - the
  // entry is the token's own index plus one, so the list is a function of the packets alone
  // and the 0 entry is an unambiguous empty sentinel), and the partial list is compacted by
  // an exclusive prefix-sum over per-lane counts in token order. count[0] and
  // tiles[tokens/2] keep their meaning (the two list lengths), written by lane 0 after
  // the retained final barrier.
  %cw8b_pbase = index.constant 260 : index
  %cw8b_ptot = index.constant 516 : index
  %cw8b_stot = index.constant 517 : index
  %cw8b_ms, %cw8b_mp = scf.for %t = [%lane to %tokens step %c256](%s = %c0_i32 : i32, %p = %c0_i32 : i32) -> (i32, i32) {
    %token = index.assume %t [lt(%t, %tokens)] : index
    %long = func.call @g_run_qualifies(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %short = scalar.xori %long, %true : i1
    %s_step = scf.select %short, %c1_i32, %c0_i32 : i32
    %s_next = scalar.addi %s, %s_step : i32
    %block_start = func.call @g_block_starts(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %whole = func.call @g_tile_starts(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %part = scalar.xori %whole, %true : i1
    %listed_part0 = scalar.andi %block_start, %part : i1
    %listed_part = scalar.andi %long, %listed_part0 : i1
    %p_step = scf.select %listed_part, %c1_i32, %c0_i32 : i32
    %p_next = scalar.addi %p, %p_step : i32
    scf.yield %s_next, %p_next : i32, i32
  }
  view.store %cw8b_ms, %scratch_view[%lane] : i32, view<520xi32>
  %cw8b_pidx = index.add %lane, %cw8b_pbase : index
  %cw8b_pidx_b = index.assume %cw8b_pidx [range(%cw8b_pidx, 260, 515)] : index
  view.store %cw8b_mp, %scratch_view[%cw8b_pidx_b] : i32, view<520xi32>
  kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
  scf.if %first {
    %cw8b_ptotal = scf.for %l = [%c0 to %c256 step %c1](%sum = %c0_i32 : i32) -> (i32) {
      %cw8b_lb = index.add %l, %cw8b_pbase : index
      %cw8b_lbb = index.assume %cw8b_lb [range(%cw8b_lb, 260, 515)] : index
      %cw8b_cl = view.load %scratch_view[%cw8b_lbb] : view<520xi32> -> i32
      view.store %sum, %scratch_view[%cw8b_lbb] : i32, view<520xi32>
      %cw8b_sn = scalar.addi %sum, %cw8b_cl : i32
      scf.yield %cw8b_sn : i32
    }
    view.store %cw8b_ptotal, %scratch_view[%cw8b_ptot] : i32, view<520xi32>
    %cw8b_stotal = scf.for %l = [%c0 to %c256 step %c1](%sum = %c0_i32 : i32) -> (i32) {
      %cw8b_b0 = index.assume %l [range(%l, 0, 255)] : index
      %cw8b_cl2 = view.load %scratch_view[%cw8b_b0] : view<520xi32> -> i32
      view.store %sum, %scratch_view[%cw8b_b0] : i32, view<520xi32>
      %cw8b_sn2 = scalar.addi %sum, %cw8b_cl2 : i32
      scf.yield %cw8b_sn2 : i32
    }
    view.store %cw8b_stotal, %scratch_view[%cw8b_stot] : i32, view<520xi32>
  }
  kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
  %c2 = index.constant 2 : index
  %half = index.div %tokens, %c2 : index
  %half_entry = index.add %half, %c1 : index
  %cw8b_poff = view.load %scratch_view[%cw8b_pidx_b] : view<520xi32> -> i32
  %cw8b_nend = scf.for %t = [%lane to %tokens step %c256](%n = %cw8b_poff : i32) -> (i32) {
    %token = index.assume %t [lt(%t, %tokens)] : index
    %long = func.call @g_run_qualifies(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %short = scalar.xori %long, %true : i1
    // dense fallback entry: token + 1 when the token is the fallback's, 0 otherwise
    %cw8b_t32 = index.cast %token : index to i32
    %cw8b_t32p1 = scalar.addi %cw8b_t32, %c1_i32 : i32
    %cw8b_dentry = scf.select %short, %cw8b_t32p1, %c0_i32 : i32
    view.store %cw8b_dentry, %list_view[%token] : i32, view<[%tokens]xi32>
    %block_start = func.call @g_block_starts(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %whole = func.call @g_tile_starts(%info, %tokens, %token) : (buffer, index, index) -> (i1)
    %part = scalar.xori %whole, %true : i1
    %listed_part0 = scalar.andi %block_start, %part : i1
    %listed_part = scalar.andi %long, %listed_part0 : i1
    %n_next = scf.if %listed_part -> (i32) {
      %n_bound = scalar.assume %n [range(%n, 0, 8191)] : i32
      %n_value = index.cast %n_bound : i32 to index
      %pentry_value = index.add %half_entry, %n_value : index
      %pentry = index.assume %pentry_value [lt(%pentry_value, %tokens)] : index
      %ptoken32 = index.cast %token : index to i32
      view.store %ptoken32, %tiles_view[%pentry] : i32, view<[%tokens]xi32>
      %inc = scalar.addi %n, %c1_i32 : i32
      scf.yield %inc : i32
    } else {
      scf.yield %n : i32
    }
    scf.yield %n_next : i32
  }
  kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)
  scf.if %first {
    %fallbacks = view.load %scratch_view[%cw8b_stot] : view<520xi32> -> i32
    %count_view = buffer.view %count[%zero] : buffer -> view<1xi32>
    view.store %fallbacks, %count_view[0] : i32, view<1xi32>
    %partials = view.load %scratch_view[%cw8b_ptot] : view<520xi32> -> i32
    %half_bound = index.assume %half [lt(%half, %tokens)] : index
    view.store %partials, %tiles_view[%half_bound] : i32, view<[%tokens]xi32>
  }""".split("\n")
lines[rs:rr] = REG_NEW

# re-locate the builder range (the splice shifted everything below rs)
bi = find_unique('kernel.def export("g_attention_fallback_list")', "builder def (post)")
b_lo, b_hi = kernel_range(bi)
n260 = cnt("view<260xi32>", lines[b_lo:b_hi + 1])
assert n260 == 9, f"builder remaining view<260xi32> = {n260} != 9"
for i in range(b_lo, b_hi + 1):
    lines[i] = lines[i].replace("view<260xi32>", "view<520xi32>")
n520_new = sum(1 for l in REG_NEW if "view<520xi32>" in l)
assert cnt("view<260xi32>", lines[b_lo:b_hi + 1]) == 0
assert cnt("view<520xi32>", lines[b_lo:b_hi + 1]) == 9 + n520_new
assert cnt("view.atomic.rmw", lines[b_lo:b_hi + 1]) == 0
print(f"  (c1) builder: scratch 1040->2080 B, 260->520 views x{9 + n520_new}, atomics 2->0")

# ---------------------------------------------------------------- (c2) consumer kernels (verbatim from mkw8b.py)
PREAMBLE_OLD = [
    "  %token32 = view.load %list_view[%bounded_slot] : view<[%tokens]xi32> -> i32",
    "  %token_bound = scalar.assume %token32 [range(%token32, 0, 8191)] : i32",
]
PREAMBLE_NEW = [
    "  %cw8b_e0 = scalar.constant 0 : i32",
    "  %cw8b_e1 = scalar.constant 1 : i32",
    "  // W17-C (c): dense list - entry = token + 1 when listed, 0 when empty (sentinel)",
    "  %cw8b_entry = view.load %list_view[%bounded_slot] : view<[%tokens]xi32> -> i32",
    "  %listed = scalar.cmpi ne, %cw8b_entry, %cw8b_e0 : i32",
    "  %cw8b_traw = scalar.subi %cw8b_entry, %cw8b_e1 : i32",
    "  %token32 = scf.select %listed, %cw8b_traw, %cw8b_e0 : i32",
    "  %token_bound = scalar.assume %token32 [range(%token32, 0, 8191)] : i32",
]
LIVE_OLD = ["  %live = scalar.cmpi ne, %live32, %c0_i32 : i32"]
LIVE_NEW_SPLIT = [
    "  %live0 = scalar.cmpi ne, %live32, %c0_i32 : i32",
    "  %live = scalar.andi %listed, %live0 : i1",
]
LIVE_NEW_COMBINE = [
    "  %live0 = scalar.cmpi ne, %live32, %c0_i32 : i32",
    "  %live = scalar.andi %listed, %live0 : i1",
    "  %cw8b_dead0 = scalar.cmpi eq, %live32, %c0_i32 : i32",
    "  %cw8b_deadl = scalar.andi %listed, %cw8b_dead0 : i1",
]
ELSE_OLD = [
    "  } else {",
    "    vector.store %zero4, %ov[%token, %hd, %lane, %c0] : vector<4xf32>, view<[%tokens]x24x32x4xf32>",
    "  }",
]
ELSE_NEW = [
    "  } else {",
    "    scf.if %cw8b_deadl {",
    "      vector.store %zero4, %ov[%token, %hd, %lane, %c0] : vector<4xf32>, view<[%tokens]x24x32x4xf32>",
    "    }",
    "  }",
]

def patch_consumer_def(name, new_def_line, cfg_old_prefix, cfg_new_line, const_keep):
    """Replace the count-buffer def header with a token-index header (mkw8b.py, verbatim)."""
    di = find_unique(f'kernel.def export("{name}")', f"def {name}")
    for off, want in [(1, "  %origin_c = index.constant 0 : offset"),
                      (2, "  %counts = buffer.view %count_buffer[%origin_c] : buffer -> view<1xi32>"),
                      (3, "  %word = view.load %counts[0] : view<1xi32> -> i32"),
                      (4, "  %bounded = scalar.assume %word [range(%word, 0, 8192)] : i32"),
                      (5, "  %count = index.cast %bounded : i32 to index")]:
        assert lines[di + off] == want, f"{name} hdr+{off}: {lines[di + off]!r}"
    cfg_i = None
    for off in range(6, 6 + len(const_keep) + 2):
        if lines[di + off].startswith(cfg_old_prefix):
            cfg_i = di + off
            break
    assert cfg_i is not None, f"{name}: launch.config not found near header"
    assert lines[di + 6:cfg_i] == const_keep, f"{name}: const lines moved: {lines[di + 6:cfg_i]}"
    lines[cfg_i] = cfg_new_line
    del lines[di + 1:di + 6]          # the five count-buffer lines
    lines[di] = new_def_line

def consumer_kernel_range(name):
    return kernel_range(find_unique(f'kernel.def export("{name}")', f"def {name} (range)"))

# --- split_listed (FULL layers)
patch_consumer_def(
    "g16_ink_attn_split_listed",
    'kernel.def export("g16_ink_attn_split_listed") @g16_ink_attn_split_listed(%tokens: index) {',
    "  kernel.launch.config workgroups(%count, %ckvh, %cS)",
    "  kernel.launch.config workgroups(%tokens, %ckvh, %cS) workgroup_size(%clanes, %c1, %c1) : index",
    ["  %c1 = index.constant 1 : index", "  %ckvh = index.constant 8 : index",
     "  %cS = index.constant 16 : index", "  %clanes = index.constant 96 : index"])
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_split_listed")
assert_names_unused(["cw8b_e0", "cw8b_e1", "cw8b_entry", "listed", "cw8b_traw", "live0"], k_lo, k_hi, "split")
replace_exact(PREAMBLE_OLD, PREAMBLE_NEW, "split preamble", k_lo, k_hi + 1)
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_split_listed")
replace_exact(LIVE_OLD, LIVE_NEW_SPLIT, "split live", k_lo, k_hi + 1)

# --- split_listed_swa (SWA layers)
patch_consumer_def(
    "g16_ink_attn_split_listed_swa",
    'kernel.def export("g16_ink_attn_split_listed_swa") @g16_ink_attn_split_listed_swa(%tokens: index) {',
    "  kernel.launch.config workgroups(%count, %ckvh, %cS)",
    "  kernel.launch.config workgroups(%tokens, %ckvh, %cS) workgroup_size(%clanes, %c1, %c1) : index",
    ["  %c1 = index.constant 1 : index", "  %ckvh = index.constant 8 : index",
     "  %cS = index.constant 16 : index", "  %clanes = index.constant 96 : index"])
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_split_listed_swa")
assert_names_unused(["cw8b_e0", "cw8b_e1", "cw8b_entry", "listed", "cw8b_traw", "live0"], k_lo, k_hi, "split_swa")
replace_exact(PREAMBLE_OLD, PREAMBLE_NEW, "split_swa preamble", k_lo, k_hi + 1)
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_split_listed_swa")
replace_exact(LIVE_OLD, LIVE_NEW_SPLIT, "split_swa live", k_lo, k_hi + 1)

# --- combine_listed (both layer kinds; sliding via %sliding arg)
patch_consumer_def(
    "g16_ink_attn_combine_listed",
    'kernel.def export("g16_ink_attn_combine_listed") @g16_ink_attn_combine_listed(%tokens: index) {',
    "  kernel.launch.config workgroups(%count, %cqh, %c1)",
    "  kernel.launch.config workgroups(%tokens, %cqh, %c1) workgroup_size(%c32, %c1, %c1) : index",
    ["  %c1 = index.constant 1 : index", "  %c32 = index.constant 32 : index",
     "  %cqh = index.constant 24 : index"])
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_combine_listed")
assert_names_unused(["cw8b_e0", "cw8b_e1", "cw8b_entry", "listed", "cw8b_traw", "live0",
                     "cw8b_dead0", "cw8b_deadl"], k_lo, k_hi, "combine")
replace_exact(PREAMBLE_OLD, PREAMBLE_NEW, "combine preamble", k_lo, k_hi + 1)
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_combine_listed")
replace_exact(LIVE_OLD, LIVE_NEW_COMBINE, "combine live", k_lo, k_hi + 1)
k_lo, k_hi = consumer_kernel_range("g16_ink_attn_combine_listed")
replace_exact(ELSE_OLD, ELSE_NEW, "combine else", k_lo, k_hi + 1)

# --- stale comments above the two split defs (two occurrences)
c_hits = find_all("// 16-split indirect-dispatched fallback attention over %list / %count_buffer (runs < 9 tokens).",
                 "split comments", 2)
for i in c_hits:
    lines[i] = "// 16-split fallback attention over the dense %list (runs < 9 tokens); grid %t, empty entries exit (W17-C)."

# ---------------------------------------------------------------- (c3) launch sites (verbatim from mkw8b.py)
NAMES = [("g16_ink_attn_split_listed", 16),
         ("g16_ink_attn_split_listed_swa", 80),
         ("g16_ink_attn_combine_listed", 96)]
total_sites = 0
for nm, expect in NAMES:
    pat = f"kernel.launch @{nm}[%fallback_count]("
    hits = [i for i, l in enumerate(lines) if pat in l]
    assert len(hits) == expect, f"{nm}: {len(hits)} launch sites != {expect}"
    for i in hits:
        l = lines[i]
        assert l.count(f"@{nm}[%fallback_count](") == 1
        assert l.count(" : [buffer](") == 1, f"site {i+1}: annotation not [buffer]: ...{l[-90:]}"
        l = l.replace(f"@{nm}[%fallback_count](", f"@{nm}[%t](")
        l = l.replace(" : [buffer](", " : [index](")
        lines[i] = l
    total_sites += len(hits)
assert total_sites == 192
print(f"  (c3) launch sites: {total_sites} re-annotated ([%fallback_count]->[%t], [buffer]->[index])")

# ---------------------------------------------------------------- post-asserts (W8-B census + W11-A additions)
assert cnt("[%fallback_count]") == 0, "[%fallback_count] remains"
assert cnt(" : [buffer](") == 0, " : [buffer]( remains"
# the two builder atomics are gone; the two out-of-scope workgroup-local atomics in the
# scatter/compaction kernel (base :43462, :43525) remain untouched
assert cnt("view.atomic.rmw") == 2, f"atomic count {cnt('view.atomic.rmw')} != 2"
assert cnt("%scratch_view[%c256_slot] {ordering") == 0 and cnt("%scratch_view[%c258_slot] {ordering") == 0
assert cnt("workgroups(%count,") == 0, "workgroups(%count, remains"
assert cnt("kernel.def export") == sum(1 for l in orig_lines if "kernel.def export" in l), "kernel.def count changed"
assert cnt("kernel.launch @") == sum(l.count("kernel.launch @") for l in orig_lines), "kernel.launch count changed"
assert cnt("kernel.launch @g_attention_fallback_list[%t]") == 2
assert cnt("@g16_ink_attn_split_listed[%t](") == 16
assert cnt("@g16_ink_attn_split_listed_swa[%t](") == 80
assert cnt("@g16_ink_attn_combine_listed[%t](") == 96
assert cnt("view<260xi32>") == 0 and cnt("view<520xi32>") == 9 + n520_new
for nm, c in [("%cw8b_stot", 5), ("%cw8b_ptot", 5), ("%cw8b_dentry", 2), ("%cw8b_entry", 9)]:
    n = cnt(nm)
    assert n == c, f"{nm}: {n} != {c}"
    print(f"  census {nm}: {n}")

# ---------------------------------------------------------------- block machinery (W14-B pattern)
# A .loom monolith is a flat list of top-level blocks: every `kernel.def [target(...) ]export("k")`
# and every `func.def [inline|public] @f(...)` starts at column 0 and is closed by `}` at column
# 0. command.def blocks are NOT indexed here: they are not compile roots (the 166-root sweep
# covers kernel.def exports only), but they ARE typechecked by every root-scoped compile.
OPEN_RE = re.compile(r"^(?:kernel\.def (?:target\(@[A-Za-z0-9_+\-]+\) )?export\(\"(?P<k>[^\"]+)\"\)|"
                     r"func\.def (?:(?P<v>inline|public) )?@(?P<f>[A-Za-z0-9_]+))")


def blocks(ls):
    """[(kind, name, text)] — kind is 'kernel' or 'func'; text includes the closing brace."""
    out, start, cur = [], None, None
    for i, line in enumerate(ls):
        if cur is not None and line == "}":
            out.append((cur[0], cur[1], "\n".join(ls[start:i + 1])))
            cur, start = None, None
            continue
        m = OPEN_RE.match(line)
        if m and not line.startswith((" ", "\t")):
            if cur is not None:
                raise SystemExit(f"ABORT: unterminated block {cur} starting line {start + 1}")
            cur = ("kernel" if m.group("k") else "func", m.group("k") or m.group("f"))
            start = i
    if cur is not None:
        raise SystemExit(f"ABORT: unterminated trailing block {cur}")
    return out


def index_blocks(ls):
    return {(kind, name): text for kind, name, text in blocks(ls)}


def callees(text):
    return set(re.findall(r"func\.call @([A-Za-z0-9_]+)", text))


def expected_roots(base_ls, patched_ls, edited_blocks):
    """Roots whose code can differ = blocks that changed + every kernel that transitively
    calls a changed func.def. W17-C edits no func.def, so this is the edited set itself —
    but the caller walk is kept so a future anchor slip that touches a func fails loudly
    instead of silently widening the blast radius."""
    b, p = index_blocks(base_ls), index_blocks(patched_ls)
    changed = {(f"{kind}:{name}") for (kind, name) in b if b[(kind, name)] != p.get((kind, name))}
    if set(p) != set(b):
        raise SystemExit("ABORT: patched file declares a block the base does not")
    if changed != set(edited_blocks):
        raise SystemExit(f"ABORT: source diff touched {sorted(changed)}, "
                         f"patcher declared {sorted(edited_blocks)}")
    graph = {name: callees(text) for (kind, name), text in b.items() if kind == "func"}
    roots = {key.split(":")[1] for key in changed}
    frontier = [key.split(":")[1] for key in changed if key.startswith("func:")]
    seen = set(frontier)
    while frontier:
        cur = frontier.pop()
        for fname, calls in graph.items():
            if cur in calls and fname not in seen:
                seen.add(fname)
                frontier.append(fname)
    kgraph = {name: callees(text) for (kind, name), text in b.items() if kind == "kernel"}
    changed_funcs = {key.split(":")[1] for key in changed if key.startswith("func:")} | seen
    for kname, calls in kgraph.items():
        if calls & changed_funcs:
            roots.add(kname)
    return sorted(changed), sorted(roots)


# ---------------------------------------------------------------- W17-C isolation asserts
# (a)/(b') must NOT be present: this artifact isolates the H-B builder change.
assert cnt("view.load %records[2]") == 0, "records[2] reader present — (a) leaked in"
assert cnt("view.load %recs[2]") == 0, "recs[2] reader present — (b') leaked in"
assert cnt("scalar.ori %at_fork, %covers : i1") == 0
_b, _p = index_blocks(orig_lines), index_blocks(lines)
for _blk in ("func:g_gdn_slots", "kernel:g_ink_swa_fork_copy_all"):
    _k, _n = _blk.split(":")
    assert _b[(_k, _n)] == _p[(_k, _n)], f"{_blk} changed — only the four (c) kernels may change"
print("  isolation: records[2] readers 0, @g_gdn_slots + fork_copy byte-unchanged")

new_text = "\n".join(lines)
open(OUT, "w").write(new_text)

# ---------------------------------------------------------------- patch round-trip + determinism
diff = subprocess.run(["diff", "-u",
                       "--label=a/casper-deployed.w8a-combined.loom",
                       "--label=b/casper-deployed.w17c-hb.loom", SRC, OUT],
                      capture_output=True, text=True)
assert diff.returncode == 1, "diff produced no changes (fail closed)"
open(PATCH, "w").write(diff.stdout)
hunks = sum(1 for l in diff.stdout.splitlines() if l.startswith("@@"))

rerender = HERE + ".rerender"
with open(rerender, "w") as fh:
    fh.write(new_text)
assert hashlib.sha256(open(rerender, "rb").read()).hexdigest() == hashlib.sha256(new_text.encode()).hexdigest(), \
    "re-render differs (non-deterministic patcher)"
os.remove(rerender)

tmp = tempfile.mkdtemp(prefix="w17c-roundtrip-")
try:
    shutil.copyfile(SRC, os.path.join(tmp, "casper-deployed.w8a-combined.loom"))
    ap = subprocess.run(["patch", "--quiet", "--backup", "-p1", "-i", PATCH],
                        cwd=tmp, capture_output=True, text=True)
    assert ap.returncode == 0, f"patch -p1 failed ({ap.returncode}): {ap.stderr.strip()}"
    back = hashlib.sha256(open(os.path.join(tmp, "casper-deployed.w8a-combined.loom"),
                               "rb").read()).hexdigest()
    assert back == hashlib.sha256(new_text.encode()).hexdigest(), \
        "patch -p0 round-trip does not reproduce the artifact"
finally:
    shutil.rmtree(tmp)
print(f"  round-trip: patch -p1 on a base copy reproduces the artifact byte-for-byte")

# ---------------------------------------------------------------- parity inputs
os.makedirs(BUILD, exist_ok=True)
changed_blocks, expected = expected_roots(orig_lines, lines, EDITED_BLOCKS)
with open(os.path.join(BUILD, "edited.json"), "w") as fh:
    json.dump({
        "base": {"path": os.path.relpath(SRC, C2), "sha256": PIN_SHA, "md5": PIN_MD5},
        "blocks": EDITED_BLOCKS,
        "command_band": {"reannotated_launch_sites": 192,
                         "split_listed": 16, "split_listed_swa": 80, "combine_listed": 96,
                         "note": "launch-site annotations live in command.def @llm_advance/"
                                 "@llm_verify — not compile roots, typechecked by every "
                                 "root-scoped compile (W14-C parity note)"},
        "hunks": hunks, "lines_in": n_lines, "lines_out": len(lines),
    }, fh, indent=2, sort_keys=True)
    fh.write("\n")
with open(os.path.join(BUILD, "expected_changed_roots.json"), "w") as fh:
    json.dump({"changed_blocks": changed_blocks, "expected_changed_roots": expected},
              fh, indent=2)
    fh.write("\n")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

with open(os.path.join(HERE, "artifacts.sha256"), "w") as f:
    for p in [SRC, OUT, PATCH, os.path.abspath(__file__)]:
        f.write(f"{sha(p)}  {p}\n")
print(f"  base lines: {n_lines}  patched lines: {len(lines)}  delta: {len(lines) - n_lines}")
print(f"  patch: {len(diff.stdout.splitlines())} lines, {hunks} hunks")
print(f"  expected changed roots ({len(expected)}): {expected}")
print(f"  out sha256: {sha(OUT)}")
print("mkw17c: OK")
