#!/usr/bin/env python3
"""W11-B expert-id tap patcher for the deployed Inkling2-Mini-fp8kv package.

Base pins (all sha256-verified before patching; fail closed otherwise):
  llm       534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
            (tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom)
  storage   5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
            (w10a-deploy/evidence/preflight-inputs/storage.loom, trap-42 deployed pin)
  prepare   3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
            (tools/c2/apu-profile-20261202/pkg/prepare.loom)
  control   ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633
            (w10a-deploy/evidence/preflight-inputs/control.loom)

What it does
  llm.loom      config.def @llm.expert_tap (default TRUE — tap package is measurement-only)
                + @llm.tap_tail; kernel.def g_ink_expert_tap after g_ink_moe_topk;
                hoist %tap_on/%tap_tail/%tap_v0..47 into @llm_advance; one tap launch
                after each of the 48 g_ink_moe_topk launches in @llm_advance's body
                (decode band, t<64; @llm_verify untouched — the window deck is draft0).
  storage.loom  slot-0 allocation extended by 1048576 B UNCONDITIONALLY (128 tap rows
                of 8192 B). No config gate: KL-CAPTURE-NOTES §1 — a config gate in
                storage.loom reads false at materialize time. No new allocation id and
                no new buffer.alloca<global> => trap-52 structurally avoided.
  prepare.loom  @llm.expert_tap/@llm.tap_tail decls + rodata key + per-stage
                config_i64(llm.tap_tail) = max(maximum*36864, span_capacity*4).
  control.loom  @capture_epoch replaced: per-span residual triples naming 8192 B tap
                rows (tail + span*8192); @prepare_request inserted (sequence service
                ABI); bind_request SELECT/wanted arming (kl-patch-seq h5, key renamed).

Usage: patch_expert_tap.py <workdir>   (reads <workdir>/base.<name>.loom,
       writes <workdir>/<name>.expert-tap.loom; prints sha256 of each output)

FIX-5 (W12-A, 2026-12-16; pre-existing W11-B defect, filed in W12-A REPORT.md):
  the original @prepare_request insertion used
  CTL_PREP_REQ_RE.sub(lambda mm: CTL_PREP_REQ_NEW, ...) — a callable
  replacement skips backreference expansion, so the template's "\\g<lead>"
  group reference stayed LITERAL in the output and the patched control.loom
  (pin 9537d2c5...) was unparseable by the casper binary:
    control.loom:406:1: PARSE/025: unexpected character
  (dry-run on casper 127.0.0.1:8405, 2026-12-16). Fixed here with
  mm.expand(...); the fixed control.loom sha
  13cd243577478470fc9ab300ec51ddc6c540c8c3b80e74997ad192bab2d600d9 is
  re-pinned in the W12-A driver. The W11-B pins for llm/storage/prepare are
  unaffected (they use apply(), plain text.replace).
"""
import hashlib
import re
import sys

PINS = {
    "llm": "534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb",
    "storage": "5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f",
    "prepare": "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54",
    "control": "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633",
}

MAGIC = 1414551621  # 'EXPT' little-endian i32 = 0x54505845
TAP_ROW = 8192
TAP_EXT = 1048576  # 128 rows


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
    "// expert-tap:begin\n"
    "// W11-B measurement tap (this package is measurement-only; default ON here).\n"
    "// g_ink_expert_tap copies each MoE visit's top-8 expert ids into the residual tap tail.\n"
    "config.def @llm.expert_tap = true : i1\n"
    "// Base byte offset of the tap tail in the residual (prepare.loom: the feedback-region\n"
    "// size; storage.loom appends 1048576 B after it unconditionally in this package).\n"
    "config.def @llm.tap_tail = 0 : index\n"
    "// expert-tap:end\n"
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
    "// expert-tap:begin\n"
    "// W11-B measurement tap: copy one MoE visit's top-8 expert ids into the residual tap\n"
    "// tail. Row layout (8192 B = 2048 i32, based at llm.tap_tail): [0]=magic 'EXPT',\n"
    "// [1]=t, [2]=48 visits, [3]=0; visit v's ids at i32 offset 4 + v*32 + tok*8 + k\n"
    "// (t <= 4; t > 4 writes nothing — the row stays stale and the host rejects on magic).\n"
    "// Launched after every g_ink_moe_topk in @llm_advance under %tap_on.\n"
    'kernel.def export("g_ink_expert_tap") @g_ink_expert_tap(%tokens: index) {\n'
    "  %c1 = index.constant 1 : index\n"
    "  %c128 = index.constant 128 : index\n"
    "  kernel.launch.config workgroups(%c1, %c1, %c1) workgroup_size(%c128, %c1, %c1) : index\n"
    "} launch(%tokens_arg: index, %visit_arg: index, %ids: buffer, %tail_arg: index, %dump: buffer) {\n"
    "  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 64)] : index\n"
    "  %visit = index.assume %visit_arg [range(%visit_arg, 0, 47)] : index\n"
    "  // %tail_arg is llm.tap_tail (prepare.loom): the feedback-region size in slot 0's\n"
    "  // residual; 2^40 B is above any pool this model is deployed with (same bound as\n"
    "  // kl-patch-seq's g_logits_capture; the gfx12 target context rejects the\n"
    "  // unassumed index->offset cast).\n"
    "  %tail = index.assume %tail_arg [range(%tail_arg, 0, 1099511627776)] : index\n"
    "  %thread_id = kernel.workitem.id<x> : index\n"
    "  %c0 = index.constant 0 : index\n"
    "  %c4 = index.constant 4 : index\n"
    "  %c8 = index.constant 8 : index\n"
    "  %c32 = index.constant 32 : index\n"
    "  %zero = index.constant 0 : offset\n"
    "  %c0_i32 = scalar.constant 0 : i32\n"
    "  %c48_i32 = scalar.constant 48 : i32\n"
    f"  %magic_i32 = scalar.constant {MAGIC} : i32\n"
    "  %n = index.mul %tokens, %c8 : index\n"
    "  %t_ok = index.cmp ule, %tokens, %c4 : index\n"
    "  %is_v0 = index.cmp eq, %visit, %c0 : index\n"
    "  %is_lane0 = index.cmp eq, %thread_id, %c0 : index\n"
    "  %tail_off = index.cast %tail : index to offset\n"
    "  %row = buffer.view %dump[%tail_off] : buffer -> view<2048xi32>\n"
    "  scf.if %t_ok {\n"
    "    scf.if %is_v0 {\n"
    "      scf.if %is_lane0 {\n"
    "        %t32 = index.cast %tokens : index to i32\n"
    "        view.store %magic_i32, %row[0] : i32, view<2048xi32>\n"
    "        view.store %t32, %row[1] : i32, view<2048xi32>\n"
    "        view.store %c48_i32, %row[2] : i32, view<2048xi32>\n"
    "        view.store %c0_i32, %row[3] : i32, view<2048xi32>\n"
    "      }\n"
    "    }\n"
    "    %voff = index.mul %visit, %c32 : index\n"
    "    %voff4 = index.add %voff, %c4 : index\n"
    "    %dst = index.add %voff4, %thread_id : index\n"
    "    %in_range = index.cmp ult, %thread_id, %n : index\n"
    "    scf.if %in_range {\n"
    "      %idsv = buffer.view %ids[%zero] : buffer -> view<[%tokens]x8xi32>\n"
    "      %tok = index.div %thread_id, %c8 : index\n"
    "      %rk = index.rem %thread_id, %c8 : index\n"
    "      %v = view.load %idsv[%tok, %rk] : view<[%tokens]x8xi32> -> i32\n"
    "      view.store %v, %row[%dst] : i32, view<2048xi32>\n"
    "    }\n"
    "  }\n"
    "  kernel.return\n"
    "}\n"
    "// expert-tap:end\n"
)

ADV_HEAD_OLD = (
    "command.def public target(@device) @llm_advance() launch(%weights: buffer, %features: buffer, "
    "%metadata: buffer, %origins: buffer, %arena: buffer, %tokens: buffer, %outputs: buffer) {\n"
    "  %t = config.get @llm.tokens : index\n"
    "  %spans = config.get @llm.spans : index\n"
)
ADV_HOIST = ADV_HEAD_OLD + (
    "  // expert-tap:begin\n"
    "  %tap_on = config.get @llm.expert_tap : i1\n"
    "  %tap_tail = config.get @llm.tap_tail : index\n"
    + "".join(f"  %tap_v{i} = index.constant {i} : index\n" for i in range(48))
    + "  // expert-tap:end\n"
)

TOPK_LAUNCH_RE = re.compile(
    r"^    kernel\.launch @g_ink_moe_topk\[%t\]\(%t, %(one_i32|zero_i32), %rlogits, "
    r"%m_rb_(\d+), %(?:m_dns_(\d+)|m_rb_(\d+)), %ids, %wts\) : "
    r"\[index\]\(index, i32, buffer, view<128xf32>, view<128xf32>, buffer, buffer\)\n",
    re.M,
)


def patch_llm(text):
    text = apply(text, LLM_CFG_OLD, LLM_CFG_NEW, "llm/config.def")
    text = apply(text, TAP_KERNEL_ANCHOR, TAP_KERNEL_ANCHOR.replace(
        'kernel.def export("g_ink_sconv_stat_c1024")',
        TAP_KERNEL + 'kernel.def export("g_ink_sconv_stat_c1024")'), "llm/tap-kernel-def")
    text = apply(text, ADV_HEAD_OLD, ADV_HOIST, "llm/advance-hoist")

    # Locate @llm_advance body and patch only its 48 topk launches.
    adv_start = text.index("command.def public target(@device) @llm_advance()")
    ver_start = text.index("command.def public target(@device) @llm_verify()")
    assert adv_start < ver_start, "FAIL-CLOSED [llm]: @llm_advance not before @llm_verify"
    head, body, tail = text[:adv_start], text[adv_start:ver_start], text[ver_start:]

    sites = list(TOPK_LAUNCH_RE.finditer(body))
    if len(sites) != 48:
        raise SystemExit(f"FAIL-CLOSED [llm]: {len(sites)} topk launches in @llm_advance, expected 48")
    visits = [int(m.group(2)) for m in sites]
    if visits != list(range(48)):
        raise SystemExit(f"FAIL-CLOSED [llm]: visit order {visits[:5]}... not 0..47")
    # one_i32 for visits 0..43 (nvfp4, dn-scaled), zero_i32 for 44..47 (q8_0)
    for m in sites:
        v = int(m.group(2))
        expect = "one_i32" if v < 44 else "zero_i32"
        if m.group(1) != expect:
            raise SystemExit(f"FAIL-CLOSED [llm]: visit {v} launches {m.group(1)}, expected {expect}")

    out = []
    last = 0
    for m in sites:
        v = int(m.group(2))
        out.append(body[last:m.end()])
        out.append(
            "    // expert-tap:begin\n"
            "    scf.if %tap_on {\n"
            f"      kernel.launch @g_ink_expert_tap[%c1](%t, %tap_v{v}, %ids, %tap_tail, %features) : "
            "[index](index, index, buffer, index, buffer)\n"
            "    }\n"
            "    // expert-tap:end\n"
        )
        last = m.end()
    out.append(body[last:])
    text = head + "".join(out) + tail

    # sanity: verify band untouched, counts right
    n_tap = text.count("@g_ink_expert_tap[")
    if n_tap != 48:
        raise SystemExit(f"FAIL-CLOSED [llm]: {n_tap} tap launch sites, expected 48")
    ver_body = text[text.index("command.def public target(@device) @llm_verify()"):]
    if "@g_ink_expert_tap" in ver_body:
        raise SystemExit("FAIL-CLOSED [llm]: tap launch leaked into @llm_verify")
    return text


# ---------------------------------------------------------------- storage.loom

STORAGE_OLD = "  func.call @allocation(%allocations, %c0, %feedback_bytes, %c0_i64) : (buffer, index, i64, i64)\n"
STORAGE_NEW = (
    "  // expert-tap:begin\n"
    "  // W11-B tap: extend slot 0 past the feedback region by 1048576 B (128 tap rows of\n"
    "  // 8192 B). The tail starts at feedback_bytes — after every byte the hidden-row\n"
    "  // kernels write — so no other state overlaps it; g_ink_expert_tap lands the rows\n"
    "  // there and @capture_epoch's residual triples name them for the sequence stream.\n"
    "  // UNCONDITIONAL: this storage.loom is the tap package's (measurement-only); a\n"
    "  // config gate here reads false at materialize time (KL-CAPTURE-NOTES section 1).\n"
    f"  %tap_ext = scalar.constant {TAP_EXT} : i64\n"
    "  %slot0_tap_total = scalar.addi %feedback_bytes, %tap_ext : i64\n"
    "  func.call @allocation(%allocations, %c0, %slot0_tap_total, %c0_i64) : (buffer, index, i64, i64)\n"
    "  // expert-tap:end\n"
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
    "// expert-tap:begin\n"
    "config.decl @llm.expert_tap : i1\n"
    "config.decl @llm.tap_tail : index\n"
    "// expert-tap:end\n"
)

PREP_RODATA_OLD = 'global.rodata.def @logit_slots_key = bytes("6c6c6d2e6c6f6769745f736c6f7473")\n'
# note: kl-patch-seq anchored on the actual deployed hex; recompute below if mismatch
PREP_RODATA_NEW = PREP_RODATA_OLD + (
    "// expert-tap:begin\n"
    '// "llm.tap_tail": base offset of the tap tail in the residual (set per stage).\n'
    'global.rodata.def @tap_tail_key = bytes("6c6c6d2e7461705f7461696c")\n'
    "// expert-tap:end\n"
)

PREP_LOAD_OLD = (
    "  // logits:begin\n"
    "  %logits_cfg = config.get @llm.logits : i1\n"
    "  %logit_slots_key = global.load @logit_slots_key : buffer\n"
    "  // logits:end\n"
)
PREP_LOAD_NEW = PREP_LOAD_OLD + (
    "  // expert-tap:begin\n"
    "  %tap_cfg = config.get @llm.expert_tap : i1\n"
    "  %tap_tail_key = global.load @tap_tail_key : buffer\n"
    "  // expert-tap:end\n"
)

PREP_TAIL_OLD = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  %stage_count32 = index.cast %count : index to i32\n"
)
PREP_TAIL_NEW = (
    "  view.store %pins, %layout[4] : i64, view<5xi64>\n"
    "  // expert-tap:begin\n"
    "  // W11-B tap: every target stage gets the tap tail base — the feedback-region size\n"
    "  // (max(maximum x 36864, span_capacity x 4)), where storage.loom starts the appended\n"
    "  // rows. Gated on llm.expert_tap (default true in this package).\n"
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
    "  // expert-tap:end\n"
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
    "// expert-tap:begin\n"
    "// The one definition (default true) is in llm.loom (tap package).\n"
    "config.decl @llm.expert_tap : i1\n"
    "// expert-tap:end\n"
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
  // expert-tap:begin
  // W11-B tap: one residual range per span — the {TAP_ROW} B tap row (magic 'EXPT' +
  // 48 visits x 4 tokens x 8 expert ids) in the tap tail storage.loom appended after
  // the feedback region. The tail base is max(maximum x 36864, span_capacity x 4), the
  // layout recipe words 0-1 in %state (prepare.loom). Single-token decode appends write
  // row 0; the host reads it per append. Rows of multi-span (prefill) appends stay
  // stale — the host rejects them on the magic word.
  %tap_cfg = config.get @llm.expert_tap : i1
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
  // expert-tap:end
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
    "  // expert-tap:begin\n"
    "  // W11-B tap (kl-patch-seq h5, key renamed): after the host-plan device flag\n"
    "  // writes above, arm bit 0 of the SELECT flag (packet field 6) and the logits\n"
    "  // \"wanted\" bit (top_k field 7, bit 30) in every span's device packet so\n"
    "  // g_head_mv_*/g_head_select run for every span (sequence spans carry no SELECT\n"
    "  // bit). The host plan keeps flags 0, so @plain_publish_epoch derives progress\n"
    "  // from the plan (credit 0 -> zero outputs) and the armed device results are\n"
    "  // simply ignored host-side. The ids tap itself gates only on llm.expert_tap.\n"
    "  %tap_cfg = config.get @llm.expert_tap : i1\n"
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
    "  // expert-tap:end\n"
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
    # FIX-5: mm.expand() so the template's \g<lead> group reference is
    # expanded (the original lambda returned the template verbatim, leaving
    # a literal "\g<lead>" in the output — unparseable, see header).
    text = CTL_PREP_REQ_RE.sub(lambda mm: mm.expand(CTL_PREP_REQ_NEW), text, count=1)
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
        dst = f"{work}/{name}.expert-tap.loom"
        with open(dst, "w") as fh:
            fh.write(out)
        print(f"{name}: {sha256(dst)}  {len(out.splitlines())} lines  -> {dst}")


if __name__ == "__main__":
    main()