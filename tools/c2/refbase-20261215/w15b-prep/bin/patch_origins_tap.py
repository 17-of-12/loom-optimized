#!/usr/bin/env python3
"""W15-B origins-tap patcher — the records-row capture patch for the deployed 534f6e73.

Base pins (every input is sha256-verified before anything is written; fail closed otherwise):

  llm      534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
           tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom
           (== w11b-expert-tap/work/base.llm.loom — the program the task names as 534f6e73)
  storage  5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
           tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/storage.loom (trap-42 pin)
  prepare  3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
           tools/c2/apu-profile-20261202/pkg/prepare.loom
  control  ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
           tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/control.loom

The four inputs are read in place from those paths (the package W8-A shipped and W10-A pinned), so
this lane adds no second copy of a 5.9 MB program to the tree. `--workdir` moves the outputs; the
default is this lane's `work/`.

What the patch does — the W11-B tap kit (g_ink_expert_tap: magic header, slot-0 residual tail,
fail-closed gate, @capture_epoch residual triples) pointed at the *records row* instead of the
expert ids:

  llm.loom      config.def @llm.origins_tap (default TRUE — a measurement-only package, the same
                convention as the W11-B tap package) and @llm.origins_tap_tail;
                kernel.def export("g_ink_origins_tap"); ONE tap launch at the head of
                @llm_advance's body — @llm_verify is untouched (the window deck is draft0).
                  The kernel is one work-item per span (128 >= the deck's 48 spans). For every
                  span the device packet marks live it takes that span's (row, start) through
                  @g_gdn_span — the program's own packet reader, so no packet offset is
                  re-invented here — and writes an 8xi64 (64 B) dump row at
                  llm.origins_tap_tail + span*64:

                    [0] magic 'ORIG'   [1] span      [2] the span's row (packet field 3)
                    [3] the span's start (packet field 1, extui'd as @g_gdn_slots does it)
                    [4..7] records[0..3] of origins at row*40 — read slot, write slot, cov
                           (W11-A CONTRACT-RECORDS2 / W14-B A1's field) and fork name

                  That is receipt R1 (the zero-filled row), R2 (what the host wrote for
                  records[0]/[1]) and R3 (the fork word the row names, next to the start the step
                  actually ran with) read back from the device — the only place that pairing is
                  observable while the service runs. The record is read through the same
                  `view<5xi64>` / 40 B row stride @g_gdn_slots (:18016 in the base) itself uses;
                  the host record is 4 words / 32 B (`model.c:1149 … + count++ * 32`), a
                  discrepancy W14-B A1's Friction 1 owns, and this patch adds no second opinion —
                  it reuses the program's reader.
                  Fail-closed gate: a work-item past the span count, or a span the packet does not
                  mark live, writes nothing, so its row stays stale and the host rejects it on the
                  magic word — the same shape as the W11-B tap's `t <= 4` gate.
  storage.loom  slot-0 allocation extended by 65536 B UNCONDITIONALLY (1024 dump rows of 64 B;
                the deck needs 48). No new allocation id, no new `buffer.alloca<global>` => trap
                52 structurally avoided (checked in bin/trap52_check.py). Unconditional because a
                config gate in storage.loom reads false at materialize time (KL-CAPTURE-NOTES §1).
  prepare.loom  @llm.origins_tap / @llm.origins_tap_tail decls + the `llm.origins_tap_tail`
                rodata key + per-stage config_i64(llm.origins_tap_tail) =
                max(maximum*36864, span_capacity*4) — the same value the W11-B tap package
                publishes, because this package's slot 0 begins where its feedback region ends.
  control.loom  @llm.origins_tap decl; @capture_epoch replaced so each span's residual triple
                names its 64 B dump row (that is what makes the dump host-readable); plus the
                kl-patch-seq h5 block (@prepare_request + SELECT/"wanted" arming) carried over
                from the W11-B tap package verbatim — the deployed control.loom has no
                @prepare_request at all, so the sequence service has no ABI entry point without
                it, and the arming keeps every span's packet consistent with the records the tap
                dumps (W11-B's reasoning, unchanged: the host plan keeps flags 0, so
                @plain_publish_epoch derives progress from the plan and the armed device results
                are ignored host-side).

Usage: patch_origins_tap.py [--workdir DIR] | [--check]
  writes  <workdir>/<name>.origins-tap.loom and prints sha256 of each output plus
          <workdir>/pins.json (base pins + output hashes);
  --check re-renders every output and exits 1 if the file on disk differs (the mkw14b.py habit:
          an artifact is only trustworthy while it is reproducible from its builder).
"""
import hashlib
import json
import os
import re
import sys

LANE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _repo_root(start):
    """Walk up to the loom-optimized root (the dir that holds tools/c2) — no fragile ../../.."""
    d = start
    while True:
        if os.path.isdir(os.path.join(d, "tools", "c2")) and os.path.isfile(os.path.join(d, "gate", "derive.py")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            raise SystemExit(f"FAIL-CLOSED: no loom-optimized root above {start}")
        d = parent


REPO = _repo_root(LANE)

SOURCES = {
    "llm": ("tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom",
            "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb"),
    "storage": ("tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/storage.loom",
                "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f"),
    "prepare": ("tools/c2/apu-profile-20261202/pkg/prepare.loom",
                "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54"),
    "control": ("tools/c2/refbase-20261215/w10a-deploy/evidence/preflight-inputs/control.loom",
                "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633"),
}
SUFFIX = "origins-tap"

MAGIC = 1195987535              # int.from_bytes(b'ORIG','little') = 0x4749524f; same convention
                                # as the W11-B tap, whose 'EXPT' is 0x54505845 = 1414551621
RECORD_STRIDE = 40              # the base's own origins row stride (@g_gdn_slots :18016, view<5xi64>)
DUMP_ROW = 64                   # bytes per dump row (8 x i64)
DUMP_ROWS = 1024                # rows the package reserves
TAP_EXT = DUMP_ROW * DUMP_ROWS  # 65536 B appended to slot 0
MAX_SPANS = 128                 # workgroup size == the widest span count the tap can dump
DECK_SPANS_MAX = 48             # ceil(196608 context / 4096 prefill) — the pre-registered deck


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def apply(text, old, new, name, occurrence=1):
    """Fail-closed exact replacement; the anchor must occur exactly `occurrence` times."""
    n = text.count(old)
    if n != occurrence:
        raise SystemExit(f"FAIL-CLOSED [{name}]: anchor occurs {n} times, expected "
                         f"{occurrence}: {old[:80]!r}")
    return text.replace(old, new)


# ---------------------------------------------------------------- llm.loom

LLM_CFG_OLD = (
    "// Rows of the logits region this stage may write (prepare.loom: min(spans, rows) under llm.logits).\n"
    "config.def @llm.logit_slots = 0 : index\n"
)
LLM_CFG_NEW = LLM_CFG_OLD + (
    "// origins-tap:begin\n"
    "// W15-B records tap (this package is measurement-only; default ON here).\n"
    "// g_ink_origins_tap copies each live span's origins record into the residual tap tail.\n"
    "config.def @llm.origins_tap = true : i1\n"
    f"// Base byte offset of the tap tail in the residual (prepare.loom: the feedback-region\n"
    f"// size; storage.loom appends {TAP_EXT} B after it unconditionally in this package).\n"
    "config.def @llm.origins_tap_tail = 0 : index\n"
    "// origins-tap:end\n"
)

# The kernel is inserted directly above g_ink_copy_buf, which bin/compile_all.sh then root-compiles
# from base and from the patched file as the untouched-kernel parity proof (the W11-B pattern).
COPY_BUF_ANCHOR = 'kernel.def export("g_ink_copy_buf") @g_ink_copy_buf(%tokens: index) {\n'

TAP_KERNEL = f"""// origins-tap:begin
// W15-B records tap: one work-item per span. For every span the device packet marks live, copy
// that span's origins record into the residual tap tail. Row layout ({DUMP_ROW} B = {DUMP_ROW // 8} i64,
// based at llm.origins_tap_tail + span*{DUMP_ROW}):
//   [0] magic 'ORIG'          [1] span index        [2] the span's row (packet field 3)
//   [3] the span's start (packet field 1)
//   [4] records[0] read slot  [5] records[1] write slot  [6] records[2] cov (W11-A/A1's field)
//   [7] records[3] fork name
// The record is read through the view @g_gdn_slots uses ({RECORD_STRIDE} B row, view<5xi64>) and
// (live, row, start) come from @g_gdn_span — the program's own packet reader, so nothing here
// re-invents the packet layout. Work-items past the span count and spans that are not live write
// nothing: their rows stay stale and the host rejects them on the magic word.
kernel.def export("g_ink_origins_tap") @g_ink_origins_tap(%spans: index) {{
  %c1 = index.constant 1 : index
  %wt{MAX_SPANS} = index.constant {MAX_SPANS} : index
  kernel.launch.config workgroups(%c1, %c1, %c1) workgroup_size(%wt{MAX_SPANS}, %c1, %c1) : index
}} launch(%spans_arg: index, %metadata_arg: buffer, %origins_arg: buffer, %tail_arg: index, %dump_arg: buffer) {{
  %spans = index.assume %spans_arg [range(%spans_arg, 1, {MAX_SPANS})] : index
  %thread_id = kernel.workitem.id<x> : index
  %record_stride = index.constant {RECORD_STRIDE} : offset
  %row_stride = index.constant {DUMP_ROW} : offset
  %magic = scalar.constant {MAGIC} : i64
  %in_range = index.cmp ult, %thread_id, %spans : index
  scf.if %in_range {{
    %span = index.assume %thread_id [lt(%thread_id, %spans)] : index
    %live, %length, %start32, %row, %first = func.call @g_gdn_span(%metadata_arg, %spans, %span) : (buffer, index, index) -> (i1, index, i32, index, index)
    %rowb = index.assume %row [range(%row, 0, 2147483646)] : index
    scf.if %live {{
      // the record the host wrote for this row: words 0..3 of the {RECORD_STRIDE} B row
      %record_off = index.scale %rowb, %record_stride : index, offset -> offset
      %record = buffer.view %origins_arg[%record_off] : buffer -> view<5xi64>
      %read64 = view.load %record[0] : view<5xi64> -> i64
      %write64 = view.load %record[1] : view<5xi64> -> i64
      %cov64 = view.load %record[2] : view<5xi64> -> i64
      %fork64 = view.load %record[3] : view<5xi64> -> i64
      // this span's dump row: tail + span*{DUMP_ROW}. The bound is the one the W11-B tap uses for
      // its own tail — the gfx12 target context rejects the unassumed index->offset cast.
      %tail = index.assume %tail_arg [range(%tail_arg, 0, 1099511627776)] : index
      %tail_off = index.cast %tail : index to offset
      %dump_span_off = index.scale %span, %row_stride : index, offset -> offset
      %dump_off = index.add %tail_off, %dump_span_off : offset
      %out = buffer.view %dump_arg[%dump_off] : buffer -> view<{DUMP_ROW // 8}xi64>
      %span64 = index.cast %span : index to i64
      %row64 = index.cast %rowb : index to i64
      %start64 = scalar.extui %start32 : i32 to i64
      view.store %magic, %out[0] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %span64, %out[1] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %row64, %out[2] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %start64, %out[3] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %read64, %out[4] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %write64, %out[5] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %cov64, %out[6] : i64, view<{DUMP_ROW // 8}xi64>
      view.store %fork64, %out[7] : i64, view<{DUMP_ROW // 8}xi64>
    }}
  }}
  kernel.return
}}
// origins-tap:end

"""


def patch_llm(text):
    n_cfg = text.count("config.def @llm.")
    text = apply(text, LLM_CFG_OLD, LLM_CFG_NEW, "llm/config.def")
    if text.count(COPY_BUF_ANCHOR) != 1:
        raise SystemExit("FAIL-CLOSED [llm]: g_ink_copy_buf anchor moved")
    text = apply(text, COPY_BUF_ANCHOR, TAP_KERNEL + COPY_BUF_ANCHOR, "llm/tap-kernel-def")

    adv = "command.def public target(@device) @llm_advance() launch(%weights: buffer, " \
          "%features: buffer, %metadata: buffer, %origins: buffer, %arena: buffer, " \
          "%tokens: buffer, %outputs: buffer) {\n  %t = config.get @llm.tokens : index\n" \
          "  %spans = config.get @llm.spans : index\n"
    ver = "command.def public target(@device) @llm_verify()"
    if text.index(adv) > text.index(ver):
        raise SystemExit("FAIL-CLOSED [llm]: @llm_advance not before @llm_verify")
    hoist = adv + (
        "  // origins-tap:begin\n"
        "  // W15-B records tap: the two values the tap needs, hoisted once for the command.\n"
        "  %origins_tap_on = config.get @llm.origins_tap : i1\n"
        "  %origins_tap_tail = config.get @llm.origins_tap_tail : index\n"
        "  %ot_c1 = index.constant 1 : index   // (the base defines %c1 further down the body)\n"
        "  // One tap launch per advance: g_ink_origins_tap covers every span of this step, so\n"
        "  // unlike the W11-B expert tap it is not repeated per MoE visit. The dump buffer is\n"
        "  // %features — slot 0, the buffer storage.loom grew by the tap extension.\n"
        "  scf.if %origins_tap_on {\n"
        "    kernel.launch @g_ink_origins_tap[%ot_c1](%spans, %metadata, %origins, "
        "%origins_tap_tail, %features) : [index](index, buffer, buffer, index, buffer)\n"
        "  }\n"
        "  // origins-tap:end\n"
    )
    text = apply(text, adv, hoist, "llm/advance-hoist")

    n_launch = text.count("kernel.launch @g_ink_origins_tap[")
    if n_launch != 1:
        raise SystemExit(f"FAIL-CLOSED [llm]: {n_launch} tap launch sites, expected 1")
    if text.count("config.def @llm.") != n_cfg + 2:
        raise SystemExit(f"FAIL-CLOSED [llm]: config.def count {n_cfg} -> "
                         f"{text.count('config.def @llm.')}, expected {n_cfg + 2}")
    ver_body = text[text.index(ver):]
    if "@g_ink_origins_tap" in ver_body.replace(
            'kernel.def export("g_ink_origins_tap") @g_ink_origins_tap', "", 1):
        # the kernel DEF sits after @llm_verify in this file ordering only if inserted below it;
        # a *launch* there would mean the tap changed the verify band (the deck is draft0).
        if "kernel.launch @g_ink_origins_tap" in ver_body:
            raise SystemExit("FAIL-CLOSED [llm]: tap launch leaked into @llm_verify")
    return text


# ---------------------------------------------------------------- storage.loom

STORAGE_OLD = ("  func.call @allocation(%allocations, %c0, %feedback_bytes, %c0_i64) : "
               "(buffer, index, i64, i64)\n")
STORAGE_NEW = (
    "  // origins-tap:begin\n"
    f"  // W15-B records tap: extend slot 0 past the feedback region by {TAP_EXT} B\n"
    f"  // ({DUMP_ROWS} dump rows of {DUMP_ROW} B; the deck needs {DECK_SPANS_MAX}). The tail starts at\n"
    "  // feedback_bytes — after every byte the hidden-row kernels write — so nothing overlaps\n"
    "  // it; g_ink_origins_tap lands the rows there and @capture_epoch's residual triples name\n"
    "  // them for the sequence stream. UNCONDITIONAL: this storage.loom is the tap package's\n"
    "  // (measurement-only); a config gate here reads false at materialize time\n"
    "  // (KL-CAPTURE-NOTES section 1). No new allocation id => trap 52 structurally avoided.\n"
    f"  %tap_ext = scalar.constant {TAP_EXT} : i64\n"
    "  %slot0_tap_total = scalar.addi %feedback_bytes, %tap_ext : i64\n"
    "  func.call @allocation(%allocations, %c0, %slot0_tap_total, %c0_i64) : (buffer, index, i64, i64)\n"
    "  // origins-tap:end\n"
)


def patch_storage(text):
    n_alloc_before = text.count("func.call @allocation(")
    text = apply(text, STORAGE_OLD, STORAGE_NEW, "storage/slot0-ext")
    n_alloc_after = text.count("func.call @allocation(")
    if n_alloc_before != n_alloc_after:
        raise SystemExit(f"FAIL-CLOSED [storage]: @allocation count {n_alloc_before} -> "
                         f"{n_alloc_after} (trap 52: a new allocation id needs a new declaration)")
    return text


# ---------------------------------------------------------------- prepare.loom

PREP_CFG_OLD = (
    "// logits:begin\n"
    "// A declaration: the one definition (default false) is in llm.loom; a second config.def of the key links ambiguously (LINK/MATERIALIZE).\n"
    "config.decl @llm.logits : i1\n"
    "// logits:end\n"
)
PREP_CFG_NEW = PREP_CFG_OLD + (
    "// origins-tap:begin\n"
    "config.decl @llm.origins_tap : i1\n"
    "config.decl @llm.origins_tap_tail : index\n"
    "// origins-tap:end\n"
)
PREP_RODATA_OLD = 'global.rodata.def @logit_slots_key = bytes("6c6c6d2e6c6f6769745f736c6f7473")\n'
PREP_RODATA_NEW = PREP_RODATA_OLD + (
    "// origins-tap:begin\n"
    '// "llm.origins_tap_tail": base offset of the records-tap tail in the residual (set per stage).\n'
    'global.rodata.def @origins_tap_key = bytes("6c6c6d2e6f726967696e735f7461705f7461696c")\n'
    "// origins-tap:end\n"
)
PREP_LOAD_OLD = (
    "  // logits:begin\n"
    "  %logits_cfg = config.get @llm.logits : i1\n"
    "  %logit_slots_key = global.load @logit_slots_key : buffer\n"
    "  // logits:end\n"
)
PREP_LOAD_NEW = PREP_LOAD_OLD + (
    "  // origins-tap:begin\n"
    "  %ot_cfg = config.get @llm.origins_tap : i1\n"
    "  %ot_key = global.load @origins_tap_key : buffer\n"
    "  // origins-tap:end\n"
)
PREP_TAIL_OLD = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  %stage_count32 = index.cast %count : index to i32\n"
)
PREP_TAIL_NEW = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  // origins-tap:begin\n"
    "  // W15-B records tap: every target stage gets the records-tap tail base — the\n"
    "  // feedback-region size (max(maximum x 36864, span_capacity x 4)), where storage.loom\n"
    "  // starts the appended rows. Gated on llm.origins_tap (default true in this package).\n"
    "  scf.if %ot_cfg {\n"
    "    %ot_hidden_row_b = scalar.constant 36864 : i64\n"
    "    %ot_resid_b = scalar.muli %maximum, %ot_hidden_row_b : i64\n"
    "    %ot_c4_b = scalar.constant 4 : i64\n"
    "    %ot_floor_b = scalar.muli %span_capacity, %ot_c4_b : i64\n"
    "    %ot_tail_b = scalar.maxui %ot_resid_b, %ot_floor_b : i64\n"
    "    scf.for %ot_jt = [%c0 to %count step %c1] {\n"
    "      %ot_stage_jt = view.load %stage_view[%ot_jt] : view<[%count]xi32> -> i32\n"
    "      func.call @config_i64(%ot_stage_jt, %ot_key, %ot_tail_b) : (i32, buffer, i64)\n"
    "    }\n"
    "  }\n"
    "  // origins-tap:end\n"
    "  %stage_count32 = index.cast %count : index to i32\n"
)


def patch_prepare(text):
    text = apply(text, PREP_CFG_OLD, PREP_CFG_NEW, "prepare/config.decl")
    text = apply(text, PREP_RODATA_OLD, PREP_RODATA_NEW, "prepare/rodata-key")
    text = apply(text, PREP_LOAD_OLD, PREP_LOAD_NEW, "prepare/cfg-load")
    text = apply(text, PREP_TAIL_OLD, PREP_TAIL_NEW, "prepare/stage-tail")
    return text


# ---------------------------------------------------------------- control.loom

CTL_CFG_OLD = 'func.decl import("input") @require(%condition: i32, %diagnostic: buffer)\n'
CTL_CFG_NEW = (
    "// origins-tap:begin\n"
    "// The one definition (default true) is in llm.loom (tap package).\n"
    "config.decl @llm.origins_tap : i1\n"
    "// origins-tap:end\n"
    "\n" + CTL_CFG_OLD
)

CAPTURE_EPOCH_OLD = """func.def public @capture_epoch(%state: buffer, %shape: i32, %count: i32, %plan: buffer) -> (buffer) {
  %origin = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %bounded = scalar.assume %count [range(%count, 1, 2147483647)] : i32
  %spans = index.cast %bounded : i32 to index
  %count64 = scalar.extui %bounded : i32 to i64
  %record_bytes = scalar.constant 48 : i64
  %bytes64 = scalar.muli %count64, %record_bytes : i64
  %bounded_bytes = scalar.assume %bytes64 [range(%bytes64, 48, 103079215056)] : i64
  %length = index.cast %bounded_bytes : i64 to offset
  %storage = buffer.alloca<private> align(8) %length : buffer
  %records = buffer.view %storage[%origin] : buffer -> view<[%spans]x2x3xi64>
  %half = scalar.constant 2 : i64
  %word = scalar.constant 4 : i64
  scf.for %i = [%c0 to %spans step %c1] {
    %span = index.cast %i : index to i64
    %low = scalar.muli %span, %word : i64
    %high = scalar.addi %low, %half : i64
    view.store %span, %records[%i, 0, 0] : i64, view<[%spans]x2x3xi64>
    view.store %high, %records[%i, 0, 1] : i64, view<[%spans]x2x3xi64>
    view.store %half, %records[%i, 0, 2] : i64, view<[%spans]x2x3xi64>
    view.store %span, %records[%i, 1, 0] : i64, view<[%spans]x2x3xi64>
    view.store %low, %records[%i, 1, 1] : i64, view<[%spans]x2x3xi64>
    view.store %half, %records[%i, 1, 2] : i64, view<[%spans]x2x3xi64>
  }
  func.return %storage : buffer
}
"""

CAPTURE_EPOCH_NEW = f"""func.def public @capture_epoch(%state: buffer, %shape: i32, %count: i32, %plan: buffer) -> (buffer) {{
  %origin = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %bounded = scalar.assume %count [range(%count, 1, 2147483647)] : i32
  %spans = index.cast %bounded : i32 to index
  %count64 = scalar.extui %bounded : i32 to i64
  // origins-tap:begin
  // W15-B records tap: one residual range per span — the {DUMP_ROW} B dump row (magic + span +
  // row + start + records[0..3]) that g_ink_origins_tap writes in the tap tail storage.loom
  // appended after the feedback region. The tail base is max(maximum x 36864, span_capacity x 4),
  // the layout recipe words 0-1 in %state (prepare.loom) — the same recipe the tap itself is
  // handed, so the byte range the service reads and the byte range the kernel writes cannot
  // drift apart. Single-token decode appends write row 0; rows of multi-span (prefill) appends
  // are written per span in order, which is the "fork-record ordering" half of receipt R3.
  %tap_cfg = config.get @llm.origins_tap : i1
  %result = scf.if %tap_cfg -> (buffer) {{
    %row_bytes = scalar.constant {DUMP_ROW} : i64
    %hidden_row = scalar.constant 36864 : i64
    %c4 = scalar.constant 4 : i64
    %layout_origin = index.constant 88 : offset
    %layout = buffer.view %state[%layout_origin] : buffer -> view<2xi64>
    %maximum = view.load %layout[0] : view<2xi64> -> i64
    %span_capacity = view.load %layout[1] : view<2xi64> -> i64
    %resid = scalar.muli %maximum, %hidden_row : i64
    %floor = scalar.muli %span_capacity, %c4 : i64
    %tail = scalar.maxui %resid, %floor : i64
    %triple_bytes = scalar.constant 24 : i64
    %capture_bytes = scalar.muli %count64, %triple_bytes : i64
    %capture_length = index.cast %capture_bytes : i64 to offset
    %capture_storage = buffer.alloca<private> align(8) %capture_length : buffer
    %capture_records = buffer.view %capture_storage[%origin] : buffer -> view<[%spans]x3xi64>
    scf.for %i = [%c0 to %spans step %c1] {{
      %span64 = index.cast %i : index to i64
      %row_at = scalar.muli %span64, %row_bytes : i64
      %row_offset = scalar.addi %tail, %row_at : i64
      view.store %span64, %capture_records[%i, 0] : i64, view<[%spans]x3xi64>
      view.store %row_offset, %capture_records[%i, 1] : i64, view<[%spans]x3xi64>
      view.store %row_bytes, %capture_records[%i, 2] : i64, view<[%spans]x3xi64>
    }}
    scf.yield %capture_storage : buffer
  }} else {{
    %record_bytes = scalar.constant 48 : i64
    %bytes64 = scalar.muli %count64, %record_bytes : i64
    %bounded_bytes = scalar.assume %bytes64 [range(%bytes64, 48, 103079215056)] : i64
    %length = index.cast %bounded_bytes : i64 to offset
    %storage = buffer.alloca<private> align(8) %length : buffer
    %records = buffer.view %storage[%origin] : buffer -> view<[%spans]x2x3xi64>
    %half = scalar.constant 2 : i64
    %word = scalar.constant 4 : i64
    scf.for %i = [%c0 to %spans step %c1] {{
      %span = index.cast %i : index to i64
      %low = scalar.muli %span, %word : i64
      %high = scalar.addi %low, %half : i64
      view.store %span, %records[%i, 0, 0] : i64, view<[%spans]x2x3xi64>
      view.store %high, %records[%i, 0, 1] : i64, view<[%spans]x2x3xi64>
      view.store %half, %records[%i, 0, 2] : i64, view<[%spans]x2x3xi64>
      view.store %span, %records[%i, 1, 0] : i64, view<[%spans]x2x3xi64>
      view.store %low, %records[%i, 1, 1] : i64, view<[%spans]x2x3xi64>
      view.store %half, %records[%i, 1, 2] : i64, view<[%spans]x2x3xi64>
    }}
    scf.yield %storage : buffer
  }}
  // origins-tap:end
  func.return %result : buffer
}}
"""

# kl-patch-seq h5 (verbatim from the W11-B tap package): the deployed control.loom has no
# @prepare_request, which the sequence service needs as its ABI entry point.
CTL_PREP_REQ_RE = re.compile(
    r"  func\.return %record : buffer\n"
    r"\}\n"
    r"\n"
    r"(?P<lead>//[^\n]*\n)"
    r"func\.def public @bind_request\(%state: buffer, %row: i32, %options: buffer\) \{\n"
)
CTL_PREP_REQ_NEW = (
    "  func.return %record : buffer\n"
    "}\n"
    "\n"
    "// Sequence append: validate the raw token IDs against the model vocabulary\n"
    "// (200058; head weights are padded to 200064 and the padding is not a valid ID),\n"
    "// then derive the request options from the request body.\n"
    "func.def public @prepare_request(%defaults: buffer, %request: buffer, %nonce: i64, %tokens: buffer) -> (buffer) {\n"
    "  %origin = index.constant 0 : offset\n"
    "  %length = buffer.length %tokens\n"
    "  %size = index.cast %length : offset to index\n"
    "  %stride = index.constant 4 : index\n"
    "  %count = index.div %size, %stride : index\n"
    "  %values = buffer.view %tokens[%origin] : buffer -> view<[%count]xi32>\n"
    "  %begin = index.constant 0 : index\n"
    "  %step = index.constant 1 : index\n"
    "  %vocabulary = scalar.constant 200058 : i32\n"
    "  %failure = scalar.constant 0 : i32\n"
    "  scf.for %i = [%begin to %count step %step] {\n"
    "    %token = view.load %values[%i] : view<[%count]xi32> -> i32\n"
    "    %invalid = scalar.cmpi uge, %token, %vocabulary : i32\n"
    "    scf.if %invalid {\n"
    '      %error = buffer.constant utf8("sequence token ID is outside the vocabulary") : buffer\n'
    "      func.call @require(%failure, %error) : (i32, buffer)\n"
    "    }\n"
    "  }\n"
    "  %options = func.call @request_options(%defaults, %request, %nonce) : (buffer, buffer, i64) -> (buffer)\n"
    "  func.return %options : buffer\n"
    "}\n"
    "\n"
    "\\g<lead>"
    "func.def public @bind_request(%state: buffer, %row: i32, %options: buffer) {\n"
)

CTL_ARM_OLD = (
    "  view.store %input_length, %transfers[1, 4] : i64, view<2x5xi64>\n"
    "  func.return %count, %state, %transfer_begin, %transfer_length : i32, buffer, i64, i64\n"
    "}\n"
)
CTL_ARM_NEW = (
    "  view.store %input_length, %transfers[1, 4] : i64, view<2x5xi64>\n"
    "  // origins-tap:begin\n"
    "  // W15-B (kl-patch-seq h5, carried over from the W11-B tap package): after the host-plan\n"
    "  // device flag writes above, arm bit 0 of the SELECT flag (packet field 6) and the logits\n"
    "  // \"wanted\" bit (top_k field 7, bit 30) in every span's device packet so g_head_mv_*/\n"
    "  // g_head_select run for every span (sequence spans carry no SELECT bit). The host plan\n"
    "  // keeps flags 0, so @plain_publish_epoch derives progress from the plan (credit 0 -> zero\n"
    "  // outputs) and the armed device results are ignored host-side. The records tap itself\n"
    "  // gates only on llm.origins_tap.\n"
    "  %ot_arm_cfg = config.get @llm.origins_tap : i1\n"
    "  scf.if %ot_arm_cfg {\n"
    "    %armed_one = scalar.constant 1 : i32\n"
    "    %wanted_bit = scalar.constant 1073741824 : i32\n"
    "    %packet_stride = index.constant 36 : offset\n"
    "    scf.for %a = [%c0 to %spans step %c1] {\n"
    "      %armed_at = index.scale %a, %packet_stride : index, offset -> offset\n"
    "      %armed_packet_at = index.add %header_bytes, %armed_at : offset\n"
    "      %armed_packet = buffer.view %metadata[%armed_packet_at] : buffer -> view<9xi32>\n"
    "      %armed_flags = view.load %armed_packet[6] : view<9xi32> -> i32\n"
    "      %armed_bits = scalar.ori %armed_flags, %armed_one : i32\n"
    "      view.store %armed_bits, %armed_packet[6] : i32, view<9xi32>\n"
    "      %armed_top_k = view.load %armed_packet[7] : view<9xi32> -> i32\n"
    "      %armed_wanted = scalar.ori %armed_top_k, %wanted_bit : i32\n"
    "      view.store %armed_wanted, %armed_packet[7] : i32, view<9xi32>\n"
    "    }\n"
    "  }\n"
    "  // origins-tap:end\n"
    "  func.return %count, %state, %transfer_begin, %transfer_length : i32, buffer, i64, i64\n"
    "}\n"
)


def patch_control(text):
    text = apply(text, CTL_CFG_OLD, CTL_CFG_NEW, "control/config.decl")
    text = apply(text, CAPTURE_EPOCH_OLD, CAPTURE_EPOCH_NEW, "control/capture-epoch")
    m = CTL_PREP_REQ_RE.search(text)
    if m is None:
        raise SystemExit("FAIL-CLOSED [control]: @prepare_request insertion anchor not found")
    if CTL_PREP_REQ_RE.search(text, m.end()) is not None:
        raise SystemExit("FAIL-CLOSED [control]: @prepare_request insertion anchor ambiguous")
    text = CTL_PREP_REQ_RE.sub(lambda mm: CTL_PREP_REQ_NEW, text, count=1)
    text = apply(text, CTL_ARM_OLD, CTL_ARM_NEW, "control/bind-request-arm")
    if text.count("func.def public @capture_epoch") != 1:
        raise SystemExit("FAIL-CLOSED [control]: @capture_epoch definitions after patch != 1")
    if text.count("func.def public @prepare_request") != 1:
        raise SystemExit("FAIL-CLOSED [control]: @prepare_request definitions after patch != 1")
    return text


PATCHERS = {"llm": patch_llm, "storage": patch_storage, "prepare": patch_prepare,
            "control": patch_control}


def render(workdir=None, write=True):
    """Verify every pin, render every output, write them (or return them when write=False)."""
    workdir = workdir or os.path.join(LANE, "work")
    out = {}
    for name in ("llm", "storage", "prepare", "control"):
        rel, pin = SOURCES[name]
        src = os.path.join(REPO, rel) if not os.path.isabs(rel) else rel
        if not os.path.isfile(src):
            raise SystemExit(f"FAIL-CLOSED [{name}]: {src} does not exist")
        got = sha256(src)
        if got != pin:
            raise SystemExit(f"FAIL-CLOSED [{name}]: {src} sha256 {got} != pin {pin}")
        with open(src, encoding="utf-8") as fh:
            out[name] = PATCHERS[name](fh.read())
    if not write:
        return out
    os.makedirs(workdir, exist_ok=True)
    shas = {}
    for name, text in out.items():
        dst = os.path.join(workdir, f"{name}.{SUFFIX}.loom")
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(text)
        shas[name] = sha256(dst)
        print(f"{name}: {shas[name]}  {len(text.splitlines())} lines  -> {dst}")
    return shas


def main(argv):
    check = "--check" in argv[1:]
    workdir = os.path.join(LANE, "work")
    args = argv[1:]
    if "--workdir" in args:
        i = args.index("--workdir")
        if i + 1 >= len(args):
            raise SystemExit("usage: patch_origins_tap.py [--workdir DIR] [--check]")
        workdir = args[i + 1]
        args = args[:i] + args[i + 2:]
    unknown = [a for a in args if a not in ("--check",)]
    if unknown:
        raise SystemExit(f"usage: patch_origins_tap.py [--workdir DIR] [--check]  (got {unknown})")

    if check:
        missing = [f"{workdir}/{n}.{SUFFIX}.loom" for n in PATCHERS
                   if not os.path.isfile(f"{workdir}/{n}.{SUFFIX}.loom")]
        if missing:
            raise SystemExit(f"FAIL-CLOSED: missing {missing} — run patch_origins_tap.py")
        expected = render(workdir, write=False)
        for name in PATCHERS:
            path = f"{workdir}/{name}.{SUFFIX}.loom"
            with open(path, encoding="utf-8") as fh:
                if fh.read() != expected[name]:
                    raise SystemExit(f"FAIL-CLOSED: {path} is not what this patcher renders "
                                     "(regenerate it)")
        print(f"{workdir}/*.{SUFFIX}.loom all match this patcher")
        return 0

    shas = render(workdir)
    pins = {"lane": "W15-B", "patcher": "bin/patch_origins_tap.py",
            "program": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
            "base": {n: {"source": SOURCES[n][0], "sha256": SOURCES[n][1]} for n in SOURCES},
            "outputs": {n: shas[n] for n in PATCHERS},
            "constants": {"magic": MAGIC, "magic_text": "ORIG", "record_stride": RECORD_STRIDE,
                          "dump_row_bytes": DUMP_ROW, "dump_rows": DUMP_ROWS,
                          "slot0_extension_bytes": TAP_EXT, "workgroup_size": MAX_SPANS,
                          "deck_spans_max": DECK_SPANS_MAX}}
    with open(os.path.join(workdir, "pins.json"), "w") as fh:
        json.dump(pins, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"pins: {workdir}/pins.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
