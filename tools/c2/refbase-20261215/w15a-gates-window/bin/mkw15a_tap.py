#!/usr/bin/env python3
"""W15-A records tap patcher for the deployed Inkling2-Mini-fp8kv package (monolith 534f6e73).

Base pins (all sha256-verified before patching; fail closed otherwise) — the same pins
W11-B's expert tap used (tools/c2/refbase-20261215/w11b-expert-tap/bin/patch_expert_tap.py):
  llm       534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
            (w8a-combined/build/casper-deployed.w8a-combined.loom == deployed /opt/loom/
             Inkling-2-Mini-fp8kv/program/llm.loom)
  storage   5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
  prepare   3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
  control   ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633

Purpose (W15-A receipts R1-R3): at the end of every @llm_advance command, dump the
device record rows + per-span publish metadata into the residual tap tail so the
sequence capture stream can carry them:
  R1 zero-fill:  the table dump shows every row's five words; unused rows must read
                 [0..3] == 0 and [2] (cov) == 0 for all rows (the host writes no
                 records[2] on this build — W14-B).
  R2 rotation:   records[0]/[1]/[3] (read/write/fork) per append across an H-A
                 rotation (session B continuing session A's prefix-cache entry).
  R3 ordering:   per-span start/length vs fork and read vs write at the first
                 continuation span — closes W12-B's open item (was diff_slot already
                 true at that publish; did the legacy triple nz_start&at_fork&
                 diff_slot hold; would a covers-only span have raced the cov field).

Mechanism: W11-B's proven scaffolding (kl-patch-seq adaptation), payload swapped:
  llm.loom      config.def @llm.records_tap (default TRUE — measurement-only package)
                + @llm.tap_tail; kernel.def g_ink_records_tap before
                g_ink_sconv_stat_c1024 (after @g_gdn_span, whose top-level-call shape
                the tap mirrors: one workgroup per span, like fork_copy_all);
                hoist %tap_on/%tap_tail into @llm_advance; one tap launch after the
                @g_ink_swa_fork_copy_all launch in @llm_advance only (@llm_verify
                untouched — window decks are draft0 / sequence teacher-forced).
  storage.loom  slot-0 allocation extended by 1048576 B UNCONDITIONALLY (128 tap rows
                of 8192 B). No config gate (KL-CAPTURE-NOTES §1). No new allocation id
                and no new buffer.alloca<global> => trap-52 structurally avoided.
  prepare.loom  @llm.records_tap/@llm.tap_tail decls + rodata key + per-stage
                config_i64(llm.tap_tail) = max(maximum*36864, span_capacity*4).
  control.loom  @capture_epoch replaced: per-span residual triples naming 8192 B tap
                rows (tail + span*8192); @prepare_request inserted (sequence service
                ABI); bind_request SELECT/wanted arming (kl-patch-seq h5, key renamed).

Tap row layout (8192 B = 1024 i64, based at llm.tap_tail):
  [0] magic 'REC1' (826492242), [1] spans, [2] version 1, [3..7] 0
  per-span s < min(spans,16): i64[8+8s .. 8+8s+7] =
      [row, start64, length64, read(recs[0]), write(recs[1]), fork(recs[3]),
       cov(recs[2]), map(recs[4])]   (all -1 when the span is inactive or row >= 4)
  table rows r < 4: i64[136+8r .. 136+8r+4] = records[0..4] of row r
  (136 = 8 header + 16 spans x 8; the window deck pins rows = 4)

Usage: mkw15a_tap.py <workdir>   (reads <workdir>/base.<name>.loom,
       writes <workdir>/<name>.records-tap.loom; prints sha256 of each output)
"""
import hashlib
import re
import struct
import sys

PINS = {
    "llm": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
    "storage": "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f",
    "prepare": "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
    "control": "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633",
}

MAGIC = struct.unpack("<i", b"REC1")[0]  # 826492242
assert MAGIC == 826492242, f"magic computation changed: {MAGIC}"
TAP_ROW = 8192
TAP_EXT = 1048576  # 128 rows
DUMP_ROWS = 4      # window deck pins rows = 4 (fp8-seq deck shape)
TAP_TBL_OFF = 8 + 16 * 8  # 136 i64


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def apply(text, old, new, name, occurrence=1):
    """Fail-closed exact replacement; occurrence must match exactly."""
    n = text.count(old)
    if n != occurrence:
        raise SystemExit(f"FAIL-CLOSED [{name}]: anchor occurs {n} times, expected {occurrence}: {old[:80]!r}")
    return text.replace(old, new)


# ---------------------------------------------------------------- llm.loom

LLM_CFG_OLD = (
    "// Rows of the logits region this stage may write (prepare.loom: min(spans, rows) under llm.logits).\n"
    "config.def @llm.logit_slots = 0 : index\n"
)
LLM_CFG_NEW = LLM_CFG_OLD + (
    "// records-tap:begin\n"
    "// W15-A measurement tap (this package is measurement-only; default ON here).\n"
    "// g_ink_records_tap dumps the device record rows + per-span publish metadata\n"
    "// into the residual tap tail at the end of @llm_advance.\n"
    "config.def @llm.records_tap = true : i1\n"
    "// Base byte offset of the tap tail in the residual (prepare.loom: the feedback-region\n"
    "// size; storage.loom appends 1048576 B after it unconditionally in this package).\n"
    "config.def @llm.tap_tail = 0 : index\n"
    "// records-tap:end\n"
)

TAP_KERNEL_ANCHOR = (
    "    view.store %wf, %wv[%tok, %bk] : f32, view<[%tokens]x8xf32>\n"
    "  }\n"
    "  kernel.return\n"
    "}\n"
    "\n"
    "\n"
    'kernel.def export("g_ink_sconv_stat_c1024") @g_ink_sconv_stat_c1024(%tokens: index) {\n'
)

TAP_KERNEL = (
    "// records-tap:begin\n"
    "// W15-A records tap: dump the device record rows + per-span publish metadata into\n"
    "// the residual tap tail. Row layout (8192 B = 1024 i64, based at llm.tap_tail):\n"
    "// [0]=magic 'REC1', [1]=spans, [2]=version 1, [3..7]=0; per-span s < min(spans,16):\n"
    "// i64[8+8s .. 8+8s+7] = [row, start64, length64, read, write, fork, cov, map]\n"
    "// (all -1 when the span is inactive or row >= 4); table rows r < 4:\n"
    "// i64[136+8r .. 136+8r+4] = records[0..4]. One workgroup per span (the\n"
    "// fork_copy_all shape); workgroup 0 also writes header + table. Read-only with\n"
    "// respect to %origins: the tap never stores into the records.\n"
    'kernel.def export("g_ink_records_tap") @g_ink_records_tap(%spans: index) {\n'
    "  %c1 = index.constant 1 : index\n"
    "  %c128 = index.constant 128 : index\n"
    "  kernel.launch.config workgroups(%spans, %c1, %c1) workgroup_size(%c128, %c1, %c1) : index\n"
    "} launch(%spans_arg: index, %metadata: buffer, %origins: buffer, %tail_arg: index, %dump: buffer) {\n"
    "  %spans = index.assume %spans_arg [range(%spans_arg, 1, 8192)] : index\n"
    "  %span_id = kernel.workgroup.id<x> : index\n"
    "  %span = index.assume %span_id [lt(%span_id, %spans)] : index\n"
    "  %thread_id = kernel.workitem.id<x> : index\n"
    "  %c1 = index.constant 1 : index\n"
    "  // %tail_arg is llm.tap_tail (prepare.loom): the feedback-region size in slot 0's\n"
    "  // residual; 2^40 B is above any pool this model is deployed with (same bound as\n"
    "  // kl-patch-seq's g_logits_capture; the gfx12 target context rejects the\n"
    "  // unassumed index->offset cast).\n"
    "  %tail = index.assume %tail_arg [range(%tail_arg, 0, 1099511627776)] : index\n"
    "  %c0 = index.constant 0 : index\n"
    "  %c4 = index.constant 4 : index\n"
    "  %c8 = index.constant 8 : index\n"
    "  %c16 = index.constant 16 : index\n"
    "  %zero = index.constant 0 : offset\n"
    "  %rec_stride = index.constant 40 : offset\n"
    "  %is_lane0 = index.cmp eq, %thread_id, %c0 : index\n"
    "  %is_wg0 = index.cmp eq, %span_id, %c0 : index\n"
    "  %tail_off = index.cast %tail : index to offset\n"
    "  %row = buffer.view %dump[%tail_off] : buffer -> view<1024xi64>\n"
    "  %c8_i64 = scalar.constant 8 : i64\n"
    "  %c136_i64 = scalar.constant 136 : i64\n"
    "  %neg1_i64 = scalar.constant -1 : i64\n"
    # header (workgroup 0, lane 0)
    "  scf.if %is_wg0 {\n"
    "    scf.if %is_lane0 {\n"
    f"      %magic_i64 = scalar.constant {MAGIC} : i64\n"
    "      %spans64 = index.cast %spans : index to i64\n"
    "      %one_i64 = scalar.constant 1 : i64\n"
    "      view.store %magic_i64, %row[0] : i64, view<1024xi64>\n"
    "      view.store %spans64, %row[1] : i64, view<1024xi64>\n"
    "      view.store %one_i64, %row[2] : i64, view<1024xi64>\n"
    "    }\n"
    "  }\n"
    # per-span publish records, spans < min(spans, 16)
    "  %over = index.cmp ult, %c16, %spans : index\n"
    "  %n_dump = scf.select %over, %c16, %spans : index\n"
    "  %dump_ok = index.cmp ult, %span, %n_dump : index\n"
    "  scf.if %dump_ok {\n"
    "    %live, %length, %start32, %rowidx, %first = func.call @g_gdn_span(%metadata, %spans, %span) : (buffer, index, index) -> (i1, index, i32, index, index)\n"
    "    %span64 = index.cast %span : index to i64\n"
    "    %base64 = scalar.muli %span64, %c8_i64 : i64\n"
    "    %at64 = scalar.addi %base64, %c8_i64 : i64\n"
    "    %at = index.cast %at64 : i64 to index\n"
    "    %a1 = index.add %at, %c1 : index\n"
    "    %a2 = index.add %a1, %c1 : index\n"
    "    %a3 = index.add %a2, %c1 : index\n"
    "    %a4 = index.add %a3, %c1 : index\n"
    "    %a5 = index.add %a4, %c1 : index\n"
    "    %a6 = index.add %a5, %c1 : index\n"
    "    %a7 = index.add %a6, %c1 : index\n"
    "    %row64 = index.cast %rowidx : index to i64\n"
    "    %row_ok = index.cmp ult, %rowidx, %c4 : index\n"
    "    scf.if %is_lane0 {\n"
    "      view.store %row64, %row[%at] : i64, view<1024xi64>\n"
    "      scf.if %live {\n"
    "        scf.if %row_ok {\n"
    "          %rec_off = index.scale %rowidx, %rec_stride : index, offset -> offset\n"
    "          %recs = buffer.view %origins[%rec_off] : buffer -> view<5xi64>\n"
    "          %read = view.load %recs[0] : view<5xi64> -> i64\n"
    "          %write = view.load %recs[1] : view<5xi64> -> i64\n"
    "          %cov = view.load %recs[2] : view<5xi64> -> i64\n"
    "          %fork = view.load %recs[3] : view<5xi64> -> i64\n"
    "          %map = view.load %recs[4] : view<5xi64> -> i64\n"
    "          %start64 = scalar.extui %start32 : i32 to i64\n"
    "          %length64 = index.cast %length : index to i64\n"
    "          view.store %start64, %row[%a1] : i64, view<1024xi64>\n"
    "          view.store %length64, %row[%a2] : i64, view<1024xi64>\n"
    "          view.store %read, %row[%a3] : i64, view<1024xi64>\n"
    "          view.store %write, %row[%a4] : i64, view<1024xi64>\n"
    "          view.store %fork, %row[%a5] : i64, view<1024xi64>\n"
    "          view.store %cov, %row[%a6] : i64, view<1024xi64>\n"
    "          view.store %map, %row[%a7] : i64, view<1024xi64>\n"
    "        } else {\n"
    "          view.store %neg1_i64, %row[%a1] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a2] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a3] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a4] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a5] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a6] : i64, view<1024xi64>\n"
    "          view.store %neg1_i64, %row[%a7] : i64, view<1024xi64>\n"
    "        }\n"
    "      } else {\n"
    "        view.store %neg1_i64, %row[%a1] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a2] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a3] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a4] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a5] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a6] : i64, view<1024xi64>\n"
    "        view.store %neg1_i64, %row[%a7] : i64, view<1024xi64>\n"
    "      }\n"
    "    }\n"
    "  }\n"
    # full table dump: rows 0..3 (workgroup 0)
    "  scf.if %is_wg0 {\n"
    "    %r0 = index.constant 0 : index\n"
    "    scf.for %r = [%r0 to %c4 step %c1] {\n"
    "      %rec_off2 = index.scale %r, %rec_stride : index, offset -> offset\n"
    "      %recs2 = buffer.view %origins[%rec_off2] : buffer -> view<5xi64>\n"
    "      %r64 = index.cast %r : index to i64\n"
    "      %base2_64 = scalar.muli %r64, %c8_i64 : i64\n"
    "      %at2_64 = scalar.addi %base2_64, %c136_i64 : i64\n"
    "      %at2 = index.cast %at2_64 : i64 to index\n"
    "      %b1 = index.add %at2, %c1 : index\n"
    "      %b2 = index.add %b1, %c1 : index\n"
    "      %b3 = index.add %b2, %c1 : index\n"
    "      %b4 = index.add %b3, %c1 : index\n"
    "      scf.if %is_lane0 {\n"
    "        %w0 = view.load %recs2[0] : view<5xi64> -> i64\n"
    "        %w1 = view.load %recs2[1] : view<5xi64> -> i64\n"
    "        %w2 = view.load %recs2[2] : view<5xi64> -> i64\n"
    "        %w3 = view.load %recs2[3] : view<5xi64> -> i64\n"
    "        %w4 = view.load %recs2[4] : view<5xi64> -> i64\n"
    "        view.store %w0, %row[%at2] : i64, view<1024xi64>\n"
    "        view.store %w1, %row[%b1] : i64, view<1024xi64>\n"
    "        view.store %w2, %row[%b2] : i64, view<1024xi64>\n"
    "        view.store %w3, %row[%b3] : i64, view<1024xi64>\n"
    "        view.store %w4, %row[%b4] : i64, view<1024xi64>\n"
    "      }\n"
    "    }\n"
    "  }\n"
    "  kernel.return\n"
    "}\n"
    "// records-tap:end\n"
)

ADV_HEAD_OLD = (
    "command.def public target(@device) @llm_advance() launch(%weights: buffer, %features: buffer, "
    "%metadata: buffer, %origins: buffer, %arena: buffer, %tokens: buffer, %outputs: buffer) {\n"
    "  %t = config.get @llm.tokens : index\n"
    "  %spans = config.get @llm.spans : index\n"
)
ADV_HOIST = ADV_HEAD_OLD + (
    "  // records-tap:begin\n"
    "  %tap_on = config.get @llm.records_tap : i1\n"
    "  %tap_tail = config.get @llm.tap_tail : index\n"
    "  // records-tap:end\n"
)

FORK_LAUNCH = (
    "  kernel.launch @g_ink_swa_fork_copy_all[%spans](%spans, %metadata, %origins, %arena) : "
    "[index](index, buffer, buffer, buffer)\n"
)
FORK_LAUNCH_NEW = FORK_LAUNCH + (
    "  // records-tap:begin\n"
    "  scf.if %tap_on {\n"
    "    kernel.launch @g_ink_records_tap[%spans](%spans, %metadata, %origins, %tap_tail, %features) : "
    "[index](index, buffer, buffer, index, buffer)\n"
    "  }\n"
    "  // records-tap:end\n"
)


def patch_llm(text):
    text = apply(text, LLM_CFG_OLD, LLM_CFG_NEW, "llm/config.def")
    text = apply(text, TAP_KERNEL_ANCHOR, TAP_KERNEL_ANCHOR.replace(
        'kernel.def export("g_ink_sconv_stat_c1024")',
        TAP_KERNEL + 'kernel.def export("g_ink_sconv_stat_c1024")'), "llm/tap-kernel-def")
    text = apply(text, ADV_HEAD_OLD, ADV_HOIST, "llm/advance-hoist")

    # Patch only the @llm_advance fork_copy launch; @llm_verify keeps the pristine line.
    adv_start = text.index("command.def public target(@device) @llm_advance()")
    ver_start = text.index("command.def public target(@device) @llm_verify()")
    assert adv_start < ver_start, "FAIL-CLOSED [llm]: @llm_advance not before @llm_verify"
    head, body, tail = text[:adv_start], text[adv_start:ver_start], text[ver_start:]

    n_adv = body.count(FORK_LAUNCH)
    n_ver = tail.count(FORK_LAUNCH)
    if n_adv != 1:
        raise SystemExit(f"FAIL-CLOSED [llm]: {n_adv} fork_copy launches in @llm_advance, expected 1")
    if n_ver != 1:
        raise SystemExit(f"FAIL-CLOSED [llm]: {n_ver} fork_copy launches in @llm_verify, expected 1")
    body = body.replace(FORK_LAUNCH, FORK_LAUNCH_NEW, 1)
    text = head + body + tail

    # sanity: tap launch count, verify band untouched
    n_tap = text.count("@g_ink_records_tap[")
    if n_tap != 1:
        raise SystemExit(f"FAIL-CLOSED [llm]: {n_tap} tap launch sites, expected 1")
    ver_body = text[text.index("command.def public target(@device) @llm_verify()"):]
    if "@g_ink_records_tap" in ver_body:
        raise SystemExit("FAIL-CLOSED [llm]: tap launch leaked into @llm_verify")
    if ver_body.count(FORK_LAUNCH) != 1:
        raise SystemExit("FAIL-CLOSED [llm]: @llm_verify fork_copy launch changed")
    return text


# ---------------------------------------------------------------- storage.loom

STORAGE_OLD = "  func.call @allocation(%allocations, %c0, %feedback_bytes, %c0_i64) : (buffer, index, i64, i64)\n"

STORAGE_NEW = (
    "  // records-tap:begin\n"
    "  // W15-A tap: extend slot 0 past the feedback region by 1048576 B (128 tap rows of\n"
    "  // 8192 B). The tail starts at feedback_bytes — after every byte the hidden-row\n"
    "  // kernels write — so no other state overlaps it; g_ink_records_tap lands the rows\n"
    "  // there and @capture_epoch's residual triples name them for the sequence stream.\n"
    "  // UNCONDITIONAL: this storage.loom is the tap package's (measurement-only); a\n"
    "  // config gate here reads false at materialize time (KL-CAPTURE-NOTES section 1).\n"
    f"  %tap_ext = scalar.constant {TAP_EXT} : i64\n"
    "  %slot0_tap_total = scalar.addi %feedback_bytes, %tap_ext : i64\n"
    "  func.call @allocation(%allocations, %c0, %slot0_tap_total, %c0_i64) : (buffer, index, i64, i64)\n"
    "  // records-tap:end\n"
)


def patch_storage(text):
    n_alloc_before = text.count("func.call @allocation(")
    text = apply(text, STORAGE_OLD, STORAGE_NEW, "storage/slot0-ext")
    # trap-52 static invariants: same number of @allocation calls (no new ids),
    # and no new global scratch allocas anywhere in the package (checked in
    # trap52_check.py against the llm file).
    n_alloc_after = text.count("func.call @allocation(")
    if n_alloc_before != n_alloc_after:
        raise SystemExit(f"FAIL-CLOSED [storage]: @allocation count {n_alloc_before} -> {n_alloc_after}")
    return text


# ---------------------------------------------------------------- prepare.loom

PREP_CFG_OLD = (
    "// logits:begin\n"
    "// A declaration: the one definition (default false) is in llm.loom; a second config.def of the key links ambiguously (LINK/MATERIALIZE).\n"
    "config.decl @llm.logits : i1\n"
    "// logits:end\n"
)
PREP_CFG_NEW = PREP_CFG_OLD + (
    "// records-tap:begin\n"
    "config.decl @llm.records_tap : i1\n"
    "config.decl @llm.tap_tail : index\n"
    "// records-tap:end\n"
)

PREP_RODATA_OLD = 'global.rodata.def @logit_slots_key = bytes("6c6c6d2e6c6f6769745f736c6f7473")\n'
PREP_RODATA_NEW = PREP_RODATA_OLD + (
    "// records-tap:begin\n"
    '// "llm.tap_tail": base offset of the tap tail in the residual (set per stage).\n'
    'global.rodata.def @tap_tail_key = bytes("6c6c6d2e7461705f7461696c")\n'
    "// records-tap:end\n"
)

PREP_LOAD_OLD = (
    "  // logits:begin\n"
    "  %logits_cfg = config.get @llm.logits : i1\n"
    "  %logit_slots_key = global.load @logit_slots_key : buffer\n"
    "  // logits:end\n"
)
PREP_LOAD_NEW = PREP_LOAD_OLD + (
    "  // records-tap:begin\n"
    "  %tap_cfg = config.get @llm.records_tap : i1\n"
    "  %tap_tail_key = global.load @tap_tail_key : buffer\n"
    "  // records-tap:end\n"
)

PREP_TAIL_OLD = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  %stage_count32 = index.cast %count : index to i32\n"
)
PREP_TAIL_NEW = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  // records-tap:begin\n"
    "  // W15-A tap: every target stage gets the tap tail base — the feedback-region size\n"
    "  // (max(maximum x 36864, span_capacity x 4)), where storage.loom starts the appended\n"
    "  // rows. Gated on llm.records_tap (default true in this package).\n"
    "  scf.if %tap_cfg {\n"
    "    %hidden_row_b_tap = scalar.constant 36864 : i64\n"
    "    %resid_b_tap = scalar.muli %maximum, %hidden_row_b_tap : i64\n"
    "    %c4_b_tap = scalar.constant 4 : i64\n"
    "    %floor_b_tap = scalar.muli %span_capacity, %c4_b_tap : i64\n"
    "    %tail_b_tap = scalar.maxui %resid_b_tap, %floor_b_tap : i64\n"
    "    scf.for %jt = [%c0 to %count step %c1] {\n"
    "      %stage_jt = view.load %stage_view[%jt] : view<[%count]xi32> -> i32\n"
    "      func.call @config_i64(%stage_jt, %tap_tail_key, %tail_b_tap) : (i32, buffer, i64)\n"
    "    }\n"
    "  }\n"
    "  // records-tap:end\n"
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
    "// records-tap:begin\n"
    "// The one definition (default true) is in llm.loom (tap package).\n"
    "config.decl @llm.records_tap : i1\n"
    "// records-tap:end\n"
    "\n" + CTL_CFG_OLD
)

CAPTURE_EPOCH_OLD = '''func.def public @capture_epoch(%state: buffer, %shape: i32, %count: i32, %plan: buffer) -> (buffer) {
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
'''

CAPTURE_EPOCH_NEW = f'''func.def public @capture_epoch(%state: buffer, %shape: i32, %count: i32, %plan: buffer) -> (buffer) {{
  %origin = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %bounded = scalar.assume %count [range(%count, 1, 2147483647)] : i32
  %spans = index.cast %bounded : i32 to index
  %count64 = scalar.extui %bounded : i32 to i64
  // records-tap:begin
  // W15-A tap: one residual range per span — the {TAP_ROW} B tap row (magic 'REC1' +
  // per-span publish records + table dump) in the tap tail storage.loom appended after
  // the feedback region. The tail base is max(maximum x 36864, span_capacity x 4), the
  // layout recipe words 0-1 in %state (prepare.loom). Single-span appends write row 0;
  // the host reads it per append. Rows of multi-span appends beyond row 0 stay stale —
  // the host rejects them on the magic word (the window appends <= prefill_capacity).
  %tap_cfg = config.get @llm.records_tap : i1
  %result = scf.if %tap_cfg -> (buffer) {{
    %row_bytes = scalar.constant {TAP_ROW} : i64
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
  // records-tap:end
  func.return %result : buffer
}}
'''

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
    "  // records-tap:begin\n"
    "  // W15-A tap (kl-patch-seq h5, key renamed): after the host-plan device flag\n"
    "  // writes above, arm bit 0 of the SELECT flag (packet field 6) and the logits\n"
    "  // \"wanted\" bit (top_k field 7, bit 30) in every span's device packet so\n"
    "  // g_head_mv_*/g_head_select run for every span (sequence spans carry no SELECT\n"
    "  // bit). The host plan keeps flags 0, so @plain_publish_epoch derives progress\n"
    "  // from the plan (credit 0 -> zero outputs) and the armed device results are\n"
    "  // simply ignored host-side. The records tap itself gates only on llm.records_tap.\n"
    "  %tap_cfg = config.get @llm.records_tap : i1\n"
    "  scf.if %tap_cfg {\n"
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
    "  // records-tap:end\n"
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
    # lambda return is literal: expand the \g<lead> backref by hand from the match
    # (a bare lambda returning CTL_PREP_REQ_NEW leaked the literal into the output —
    # PARSE/025 at control.loom:406 on the device compiler, 2026-12-16 window).
    text = CTL_PREP_REQ_RE.sub(
        lambda mm: CTL_PREP_REQ_NEW.replace("\\g<lead>", mm.group("lead")), text, count=1)
    text = apply(text, CTL_ARM_OLD, CTL_ARM_NEW, "control/bind-request-arm")
    return text


# ---------------------------------------------------------------- driver

def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    work = sys.argv[1]
    for name, pin in PINS.items():
        src = f"{work}/base.{name}.loom"
        got = sha256(src)
        if got != pin:
            raise SystemExit(f"FAIL-CLOSED [{name}]: {src} sha256 {got} != pin {pin}")
    fn = {"llm": patch_llm, "storage": patch_storage, "prepare": patch_prepare, "control": patch_control}
    for name, f in fn.items():
        text = open(f"{work}/base.{name}.loom").read()
        out = f(text)
        dst = f"{work}/{name}.records-tap.loom"
        with open(dst, "w") as fh:
            fh.write(out)
        print(f"{name}: {sha256(dst)}  {len(out.splitlines())} lines  -> {dst}")


if __name__ == "__main__":
    main()