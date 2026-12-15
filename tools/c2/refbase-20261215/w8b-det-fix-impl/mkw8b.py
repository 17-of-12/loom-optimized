#!/usr/bin/env python3
"""mkw8b.py — W8-B: determinism fix (b)+(c) on a monolith copy.

Lane W8-B, 2026-12-15. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom
Writes (all under this dir):
    casper-deployed.w8b-det.loom   the patched monolith (deploy candidate, NOT a card claim)
    w8b-det.patch                  unified diff pristine -> patched
    artifacts.sha256               hashes of every artifact

What this lane ships
--------------------
Fix (b) — un-gate the fork transfer (g_ink_swa_fork_copy_all, pristine :21106-21112):
    need = nz_start & at_fork & diff_slot & short_span
    -> need = nz_start & diff_slot
  The parent ring is copied into the writer slot whenever the row's read/write slots
  differ and the row did not start at zero, so a step can never resolve its reader to a
  slot nobody filled (W7-D H-A). at_fork / short_span / a0 / a1 dropped; the %fork64
  load stays (dead; keeps the W7-D evidence/sites.txt recs[0..3] inventory intact).

Fix (c) — dense list + token-derived launch dimension (H-B):
  * g_attention_fallback_list (pristine :17876-18011): both relaxed-atomic slot stealings
    (:17979, :17991) are deleted. The fallback list becomes dense — list[t] = t + 1 when
    token t is the fallback's (short run), else 0 — every position written exactly once by
    the lane that owns it; the partial list is compacted by the same per-lane-count +
    exclusive-prefix-sum machinery the tile list already uses, in token order. count[0]
    and tiles[tokens/2] keep their meaning (the two list lengths), written by lane 0 after
    the retained final barrier. Scratch grows 1040 B -> 2080 B (view<260xi32> ->
    view<520xi32>): slots 0..255 short counts (reused after the tile phase), 260..515
    partial counts, 516 partial total, 517 short total; slots 256..259 keep their old
    meaning (257 = tile total, read by the zero-fill before the new phases).
    The 0 entry is the empty sentinel; a listed entry is token + 1, so token 0 in the list
    is unambiguous (entry 1) — the plain "list[t] = t" form would collide with the
    sentinel at position 0 and corrupt att[0] in the combine kernel when token 0 is not
    a fallback token (NOTES.md §2).
  * Consumers g16_ink_attn_split_listed (16 launch sites), g16_ink_attn_split_listed_swa
    (80), g16_ink_attn_combine_listed (96): grid [%fallback_count] (buffer-derived, read
    by the kernel's launch.config from count[0]) -> [%t]; def header
    (%count_buffer: buffer) -> (%tokens: index); launch.config workgroups(%tokens, ...).
    Body: entry = list[slot]; listed = entry != 0; token = entry - 1 when listed else 0;
    live &= listed; the combine kernel's dead-token zeroing else-branch is gated on
    listed & !live, so sentinel workgroups write nothing.
  * Launch-site census: 192 sites (16 + 80 + 96), each `[%fallback_count]` -> `[%t]` and
    its ` : [buffer](` annotation -> ` : [index](`. File-wide ` : [buffer](` is exactly
    these 192 lines (asserted).

Untouched by design:
  * @g_gdn_slots (:18016-18035) — fix (a) needs the records[2] contract; not this lane.
  * the tile list construction (prefix-sum, already deterministic), the tile zero-fill,
    every flash2 kernel, every other kernel body.
  * @llm_advance / @llm_verify structure (no launch added/removed; 192 annotations edited).

Fail-closed policy (mkw6d.py / mkw7b.py conventions): sha256+md5-pinned input; every
anchor must match exactly once inside its kernel range; every substitution asserts its
count; new SSA names asserted unused in their kernel before insertion; post-rewrite
census (atomic count, [%fallback_count] count, kernel.def/kernel.launch counts,
: [buffer]( count) asserted; patched line count reconciled.
"""
import hashlib, os, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
PIN_SHA = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
PIN_MD5 = "c03baa9cbed0b400bae98b47a5966834"
OUT = os.path.join(HERE, "casper-deployed.w8b-det.loom")
PATCH = os.path.join(HERE, "w8b-det.patch")

raw = open(SRC, "rb").read()
assert hashlib.sha256(raw).hexdigest() == PIN_SHA, "monolith sha256 mismatch (fail closed)"
assert hashlib.md5(raw).hexdigest() == PIN_MD5, "monolith md5 mismatch (fail closed)"
orig_lines = raw.decode().split("\n")
n_lines = len(orig_lines)
assert n_lines == 83583, f"line count moved: {n_lines} (83582 lines + trailing split)"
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

# ---------------------------------------------------------------- (b) fork gate
GATE_OLD = [
    "    %nz_start = scalar.cmpi ne, %start32, %c0_i32 : i32",
    "    %at_fork = scalar.cmpi eq, %start64, %fork64 : i64",
    "    %diff_slot = scalar.cmpi ne, %read64, %write64 : i64",
    "    %short_span = index.cmp ult, %length, %cWIN : index",
    "    %a0 = scalar.andi %nz_start, %at_fork : i1",
    "    %a1 = scalar.andi %a0, %diff_slot : i1",
    "    %need = scalar.andi %a1, %short_span : i1",
]
GATE_NEW = [
    "    %nz_start = scalar.cmpi ne, %start32, %c0_i32 : i32",
    "    %diff_slot = scalar.cmpi ne, %read64, %write64 : i64",
    "    // W8-B (b): the transfer no longer waits for the fork name (W7-D H-A). Whenever",
    "    // the row's read and write slots differ and the row did not start at zero, the",
    "    // parent ring is copied into the writer slot before this step reads it, so the",
    "    // reader cannot resolve to a slot nobody filled. at_fork/short_span/a0/a1 are",
    "    // dropped; the %fork64 load above stays (dead; record inventory kept).",
    "    %need = scalar.andi %nz_start, %diff_slot : i1",
]
fci = find_unique('kernel.def export("g_ink_swa_fork_copy_all")', "fork_copy def")
f_lo, f_hi = kernel_range(fci)
replace_exact(GATE_OLD, GATE_NEW, "fork gate", f_lo, f_hi + 1)
assert cnt("kernel.launch @g_ink_swa_fork_copy_all[%spans]") == 2
print("  (b) fork gate: need = nz_start & diff_slot (at_fork/short_span dropped)")

# ---------------------------------------------------------------- (c1) builder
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

REG_NEW = """  // W8-B (c): dense list, no relaxed atomics. Every token writes its own fallback-list
  // entry (token + 1 when the token is the fallback's, 0 otherwise - the entry is the
  // token's own index plus one, so the list is a function of the packets alone and the
  // 0 entry is an unambiguous empty sentinel), and the partial list is compacted by an
  // exclusive prefix-sum over per-lane counts in token order. count[0] and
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

# ---------------------------------------------------------------- (c2) consumer kernels
PREAMBLE_OLD = [
    "  %token32 = view.load %list_view[%bounded_slot] : view<[%tokens]xi32> -> i32",
    "  %token_bound = scalar.assume %token32 [range(%token32, 0, 8191)] : i32",
]
PREAMBLE_NEW = [
    "  %cw8b_e0 = scalar.constant 0 : i32",
    "  %cw8b_e1 = scalar.constant 1 : i32",
    "  // W8-B (c): dense list - entry = token + 1 when listed, 0 when empty (sentinel)",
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
    """Replace the count-buffer def header with a token-index header.
    const_keep: the const lines to keep verbatim (they sit between the count lines
    and the launch.config line)."""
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
    lines[i] = "// 16-split fallback attention over the dense %list (runs < 9 tokens); grid %t, empty entries exit (W8-B)."

# ---------------------------------------------------------------- (c3) launch sites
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

# ---------------------------------------------------------------- post-asserts
assert cnt("[%fallback_count]") == 0, "[%fallback_count] remains"
assert cnt(" : [buffer](") == 0, " : [buffer]( remains"
# the two builder atomics are gone; the two out-of-scope workgroup-local atomics in the
# scatter/compaction kernel (pristine :42849, :42912) remain untouched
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

new_text = "\n".join(lines)
open(OUT, "w").write(new_text)
diff = subprocess.run(["diff", "-u",
                       "--label=a/casper-deployed.pristine.loom",
                       "--label=b/casper-deployed.w8b-det.loom", SRC, OUT],
                      capture_output=True, text=True)
open(PATCH, "w").write(diff.stdout)
hunks = sum(1 for l in diff.stdout.splitlines() if l.startswith("@@"))
print(f"  patch: {len(diff.stdout.splitlines())} lines, {hunks} hunks")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

with open(os.path.join(HERE, "artifacts.sha256"), "w") as f:
    for p in [SRC, OUT, PATCH, os.path.abspath(__file__)]:
        f.write(f"{sha(p)}  {p}\n")
print(f"  out sha256: {sha(OUT)}")
print("mkw8b: OK")