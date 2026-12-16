#!/usr/bin/env python3
"""mkw11a.py — W11-A: determinism fix (a)+(b')+(c) on the DEPLOYED program base 534f6e73.

Lane W11-A, 2026-12-15. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/
        casper-deployed.w8a-combined.loom
    (w8a combined: gemv fusion + FK1-lite + FK3-sound on monolith 113c95b7; the program
     deployed to casper 2026-12-15T20:47Z per w10a-deploy; sha256 534f6e73..., 84,701 lines)
Writes (all under this dir):
    casper-deployed.w11a-det.loom   the patched monolith (deploy candidate, NOT a card claim)
    w11a-det.patch                  unified diff base -> patched
    artifacts.sha256                hashes of every artifact

What this lane ships
--------------------
Fix (a) — the records[2] coverage contract, program side (CONTRACT-RECORDS2.md):
  * @g_gdn_slots (base :18016-18035): the reader selection becomes verifiable.
        legacy:  reader = (start == fork) ? read : write
        new:     covers    = (start == records[2]) & (start != 0)
                 use_parent = (read != write) & (at_fork | covers)
                 reader     = use_parent ? read : write
    records[2] (cov) is written by the HOST (loom-serve row bookkeeping) at every step
    whose write slot was rotated/invalidated: cov := that step's start position. An
    unmaintained marker (0, the zero-init value) never fires for start > 0, so the legacy
    fork-name rule is preserved bit-for-bit until a host opts in (fail-safe default).
    One extra view.load + 5 scalar ops in the inline; all 27 caller kernels pick it up
    through the single chokepoint (census: 34 call sites).
  * g_ink_swa_fork_copy_all (base :21688+): the transfer gate loads recs[2] and fires on
    (at_fork | covers) — see (b') below. The two copies of the rule now share one
    predicate (W7-D 1.2: "the two copies of the rule must agree").

Fix (b') — un-gate the transfer, WITH the coverage predicate (W8-B's (b), integrated):
    legacy gate: need = nz_start & at_fork & diff_slot & short_span
    (b')  gate:  need = nz_start & (at_fork | covers) & diff_slot & short_span
  DEVIATION FROM W8-B's SHIPPED (b), stated up front: W8-B shipped
  need = nz_start & diff_slot (dropping at_fork AND short_span). W8-B's own SOUNDNESS.md
  §3 showed that an ungated transfer re-fires on every step whose slots differ and,
  because fork_copy runs before the row's own ring writes within a step, re-copies the
  parent's fork-time ring over the writer slot's accumulated positions — a regression
  under ANY host model where diff_slot stays true while the writer accumulates (Model F
  fixed-slot, and Model R after the first post-rotation step). The (a) contract supplies
  the predicate that predicate-P analysis lacked: "is the write slot unseeded at this
  start?" (b') keeps the legacy gate's firings verbatim (at_fork branch, short_span
  branch — for length >= 1024 g_ink_swa_commit supplies the whole window from the step's
  own activations, W7-D 1.2) and ADDS exactly the marker steps. Monotone superset of the
  shipped gate: old_need => new_need.

Fix (c) — dense list + token-derived launch dimension (H-B), ported VERBATIM from
  W8-B's mkw8b.py (same anchors, same assertions, same code; only the input pin moved):
  * g_attention_fallback_list (base :17876-18011): both relaxed-atomic slot stealings
    (:17979, :17991 on this base) are deleted; the fallback list is dense (entry = token
    + 1 when listed, 0 otherwise, every position written once by its owner lane); the
    partial list is compacted by per-lane counts + exclusive prefix-sum in token order;
    count[0] and tiles[tokens/2] keep their meaning. Scratch 1040 B -> 2080 B
    (view<260xi32> -> view<520xi32>).
  * Consumers g16_ink_attn_split_listed (16 launch sites), g16_ink_attn_split_listed_swa
    (80), g16_ink_attn_combine_listed (96): grid [%fallback_count] (buffer-derived) ->
    [%t]; def header (%count_buffer: buffer) -> (%tokens: index); launch.config
    workgroups(%tokens, ...); body decodes the dense list (entry != 0 = listed, token =
    entry - 1); combine's dead-token zeroing gated on listed & !live.
  * Launch-site census: 192 sites, each `[%fallback_count]` -> `[%t]` and its
    ` : [buffer](` annotation -> ` : [index](` (asserted: file-wide ` : [buffer](` is
    exactly these 192 lines on the base).

Untouched by design:
  * the paged-KV path (@g_kv_offset / @g_kv_offset8, records[4]): records[2] does not
    govern it (W7-D 1.3: the map IS the state there; its witness is W7-D (d), a separate
    diagnostic build, not this patch).
  * the tile list construction (prefix-sum, already deterministic), the tile zero-fill,
    every flash2 kernel, every other kernel body.
  * @llm_advance / @llm_verify launch structure (no launch added/removed; 192 annotations
    edited; kernel.def/kernel.launch counts asserted unchanged).
  * the two workgroup-local atomics at base :43462/:43525 (g_moe_bucket scatter, outside
    this lane — W6-B C2 found them value-neutral; W8-B left them; noted, not analyzed).

Fail-closed policy (mkw8b.py conventions): sha256+md5-pinned input; every anchor matches
exactly once inside its brace-matched kernel range; every substitution asserts its count;
new SSA names asserted unused in their kernel before insertion; post-rewrite census
(atomic count, [%fallback_count] count, kernel.def/kernel.launch counts, : [buffer](
count, records[2]-load count, ori-site count) asserted.
"""
import hashlib, os, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = ("/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/"
       "casper-deployed.w8a-combined.loom")
PIN_SHA = "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"
PIN_MD5 = "d1a94ca30af8f9236f15ff69533e3b39"
OUT = os.path.join(HERE, "casper-deployed.w11a-det.loom")
PATCH = os.path.join(HERE, "w11a-det.patch")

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

# ---------------------------------------------------------------- (a) g_gdn_slots reader
SLOTS_OLD = [
    "  %read64 = view.load %records[0] : view<5xi64> -> i64",
    "  %write64 = view.load %records[1] : view<5xi64> -> i64",
    "  %fork64 = view.load %records[3] : view<5xi64> -> i64",
    "  %start64 = scalar.extui %start32 : i32 to i64",
    "  %at_fork = scalar.cmpi eq, %start64, %fork64 : i64",
    "  %reader64 = scf.select %at_fork, %read64, %write64 : i64",
]
SLOTS_NEW = [
    "  %read64 = view.load %records[0] : view<5xi64> -> i64",
    "  %write64 = view.load %records[1] : view<5xi64> -> i64",
    "  // W11-A (a): records[2] = cov, the write-slot coverage marker - CONTRACT-RECORDS2.md.",
    "  // cov == start (start != 0) is the host's certification that this row's write slot was",
    "  // rotated or invalidated for the step starting at `start`: the read slot then holds the",
    "  // authoritative state covering [0, start) and the reader must be the parent. An",
    "  // unmaintained marker (0, the zero-init value) never fires for start > 0, so the legacy",
    "  // fork-name rule is preserved bit-for-bit until a host opts in.",
    "  %cov64 = view.load %records[2] : view<5xi64> -> i64",
    "  %fork64 = view.load %records[3] : view<5xi64> -> i64",
    "  %start64 = scalar.extui %start32 : i32 to i64",
    "  %at_fork = scalar.cmpi eq, %start64, %fork64 : i64",
    "  %cw11a_zero32 = scalar.constant 0 : i32",
    "  %cw11a_nz32 = scalar.cmpi ne, %start32, %cw11a_zero32 : i32",
    "  %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64",
    "  %covers = scalar.andi %cw11a_cov_eq, %cw11a_nz32 : i1",
    "  %cw11a_diff = scalar.cmpi ne, %read64, %write64 : i64",
    "  %cw11a_parent_or_fork = scalar.ori %at_fork, %covers : i1",
    "  %cw11a_use_parent = scalar.andi %cw11a_diff, %cw11a_parent_or_fork : i1",
    "  %reader64 = scf.select %cw11a_use_parent, %read64, %write64 : i64",
]
si = find_unique("func.def inline @g_gdn_slots(", "g_gdn_slots def")
s_lo, s_hi = kernel_range(si)
assert_names_unused(["cov64", "cw11a_zero32", "cw11a_nz32", "cw11a_cov_eq", "covers",
                     "cw11a_diff", "cw11a_parent_or_fork", "cw11a_use_parent"],
                    s_lo, s_hi, "g_gdn_slots")
replace_exact(SLOTS_OLD, SLOTS_NEW, "g_gdn_slots reader", s_lo, s_hi + 1)
print("  (a) g_gdn_slots: reader = (diff_slot & (at_fork | covers)) ? read : write")

# ---------------------------------------------------------------- (a)+(b') fork gate
GATE_OLD = [
    "    %read64 = view.load %recs[0] : view<5xi64> -> i64",
    "    %write64 = view.load %recs[1] : view<5xi64> -> i64",
    "    %fork64 = view.load %recs[3] : view<5xi64> -> i64",
    "    %start64 = scalar.extui %start32 : i32 to i64",
    "    %nz_start = scalar.cmpi ne, %start32, %c0_i32 : i32",
    "    %at_fork = scalar.cmpi eq, %start64, %fork64 : i64",
    "    %diff_slot = scalar.cmpi ne, %read64, %write64 : i64",
    "    %short_span = index.cmp ult, %length, %cWIN : index",
    "    %a0 = scalar.andi %nz_start, %at_fork : i1",
    "    %a1 = scalar.andi %a0, %diff_slot : i1",
    "    %need = scalar.andi %a1, %short_span : i1",
]
GATE_NEW = [
    "    %read64 = view.load %recs[0] : view<5xi64> -> i64",
    "    %write64 = view.load %recs[1] : view<5xi64> -> i64",
    "    // W11-A (a)+(b'): cov = records[2], the same coverage predicate @g_gdn_slots uses",
    "    // (CONTRACT-RECORDS2.md). The transfer fires for the legacy fork name OR the marker:",
    "    // a monotone superset of the shipped gate (every span the old gate seeded still",
    "    // seeds). nz_start zeroes the cov == 0 default; short_span keeps the length >= 1024",
    "    // case, where g_ink_swa_commit supplies the whole window from the step's own",
    "    // activations (W7-D 1.2), so no redundant copy fires. Unlike W8-B's un-gated (b),",
    "    // this never re-copies a writer slot that is already accumulating (W8-B SOUNDNESS",
    "    // 3: an ungated transfer re-copies the parent ring over the row's own positions on",
    "    // every step whose slots differ).",
    "    %cov64 = view.load %recs[2] : view<5xi64> -> i64",
    "    %fork64 = view.load %recs[3] : view<5xi64> -> i64",
    "    %start64 = scalar.extui %start32 : i32 to i64",
    "    %nz_start = scalar.cmpi ne, %start32, %c0_i32 : i32",
    "    %at_fork = scalar.cmpi eq, %start64, %fork64 : i64",
    "    %diff_slot = scalar.cmpi ne, %read64, %write64 : i64",
    "    %short_span = index.cmp ult, %length, %cWIN : index",
    "    %cw11a_cov_eq = scalar.cmpi eq, %start64, %cov64 : i64",
    "    %cw11a_fork_or_cov = scalar.ori %at_fork, %cw11a_cov_eq : i1",
    "    %a0 = scalar.andi %nz_start, %cw11a_fork_or_cov : i1",
    "    %a1 = scalar.andi %a0, %diff_slot : i1",
    "    %need = scalar.andi %a1, %short_span : i1",
]
fci = find_unique('kernel.def export("g_ink_swa_fork_copy_all")', "fork_copy def")
f_lo, f_hi = kernel_range(fci)
assert_names_unused(["cov64", "cw11a_cov_eq", "cw11a_fork_or_cov"], f_lo, f_hi, "fork_copy")
replace_exact(GATE_OLD, GATE_NEW, "fork gate", f_lo, f_hi + 1)
assert cnt("kernel.launch @g_ink_swa_fork_copy_all[%spans]") == 2
print("  (a)+(b') fork gate: need = nz_start & (at_fork | covers) & diff_slot & short_span")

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

REG_NEW = """  // W11-A (c, ported from W8-B): dense list, no relaxed atomics. Every token writes its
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
    "  // W11-A (c): dense list - entry = token + 1 when listed, 0 when empty (sentinel)",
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
    lines[i] = "// 16-split fallback attention over the dense %list (runs < 9 tokens); grid %t, empty entries exit (W11-A)."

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
# W11-A (a) census: exactly one records[2] reader in each of the two rule sites
assert cnt("view.load %records[2]") == 1, "records[2] reader in g_gdn_slots != 1"
assert cnt("view.load %recs[2]") == 1, "recs[2] reader in fork_copy != 1"
assert cnt("scalar.ori %at_fork, %covers : i1") == 1, "g_gdn_slots ori site != 1"
assert cnt("scalar.ori %at_fork, %cw11a_cov_eq : i1") == 1, "fork gate ori site != 1"
assert cnt("%cw11a_use_parent") == 2, "cw11a_use_parent def+use != 2"
assert cnt("scf.select %cw11a_use_parent, %read64, %write64 : i64") == 1
assert cnt("scf.select %at_fork, %read64, %write64 : i64") == 0, "legacy reader select remains"
assert cnt("%a0 = scalar.andi %nz_start, %cw11a_fork_or_cov : i1") == 1
print("  census (a): records[2] readers 1+1, ori sites 1+1, legacy selects gone")

new_text = "\n".join(lines)
open(OUT, "w").write(new_text)
diff = subprocess.run(["diff", "-u",
                       "--label=a/casper-deployed.w8a-combined.loom",
                       "--label=b/casper-deployed.w11a-det.loom", SRC, OUT],
                      capture_output=True, text=True)
assert diff.returncode == 1, "diff produced no changes (fail closed)"
open(PATCH, "w").write(diff.stdout)
hunks = sum(1 for l in diff.stdout.splitlines() if l.startswith("@@"))
print(f"  base lines: {n_lines}  patched lines: {len(lines)}  delta: {len(lines) - n_lines}")
print(f"  patch: {len(diff.stdout.splitlines())} lines, {hunks} hunks")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

with open(os.path.join(HERE, "artifacts.sha256"), "w") as f:
    for p in [SRC, OUT, PATCH, os.path.abspath(__file__)]:
        f.write(f"{sha(p)}  {p}\n")
print(f"  out sha256: {sha(OUT)}")
print("mkw11a: OK")