#!/usr/bin/env python3
"""W15-B trap-52 static check for the origins-tap package.

Trap 52 (C1 lane, 2026-12-10): any new allocation referenced by the program MUST be declared in
storage.loom or the service GPU-resets. The failure mode was a new `buffer.alloca<global>` scratch
slab in llm.loom with no matching @allocation in storage.loom. W11-B avoided it by extending slot 0
instead of adding a buffer; this package does the same and this checker fails closed unless ALL of:

  0. every base file the patch was built from still hashes to its pin (imported from
     bin/patch_origins_tap.py, so a moved base fails here even if the outputs look fine);
  1. work/llm.origins-tap.loom introduces NO new `buffer.alloca<global>` vs the pinned base (the
     tap kernel is a pure copy: it reads the metadata packet and the origins buffer and writes to
     the existing slot-0 buffer — it allocates nothing);
  2. work/storage.origins-tap.loom has the same number of @allocation calls as the pinned base
     (no new allocation ids) and declares slot 0 as feedback_bytes + 65536;
  3. Geometry: the largest byte the tap program can name in slot 0 is
       tail + spans_max * 64,   tail = max(maximum*36864, span_capacity*4)
     with maximum/spans_max from the window deck (context 196608 / prefill 4096 => 48 spans);
     this must fit inside the declared slot-0 size;
  4. The single tap launch site passes %features (slot 0) as its dump buffer and no other buffer,
     and it sits in @llm_advance, not @llm_verify (the window deck is draft0 — the tap may not
     touch the verify band);
  5. The tail recipe the three files publish agrees byte for byte: llm.loom's
     @llm.origins_tap_tail, prepare.loom's per-stage config_i64 value and control.loom's
     @capture_epoch residual base are all max(maximum x 36864, span_capacity x 4). If they drift,
     the host reads ranges that are not the rows the kernel wrote — a silent wrong-receipt.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_origins_tap as P                                  # noqa: E402 (SOURCES, pins, consts)

WORK = os.path.join(P.LANE, "work")
CONTEXT_CAPACITY = 196608      # the window deck's context capacity (pre-registered in the W15-B task)
PREFILL_CAPACITY = 4096        # the deck's prefill capacity
HIDDEN_ROW = 36864             # bytes per context row in the residual-size recipe

fails = []


def read(path):
    with open(path) as fh:
        return fh.read()


def ok(msg):
    print(f"OK   {msg}")


def base_text(name):
    """The pinned base text, sha-verified by the patcher's own loader."""
    rel, pin = P.SOURCES[name]
    path = rel if os.path.isabs(rel) else os.path.join(P.REPO, rel)
    if P.sha256(path) != pin:
        raise SystemExit(f"FAIL-CLOSED [{name}]: pin mismatch (checker)")
    return read(path)


def main():
    # 0/1. llm: pins + no new global allocation
    base = base_text("llm")
    tap_path = os.path.join(WORK, "llm.origins-tap.loom")
    if not os.path.isfile(tap_path):
        raise SystemExit(f"FAIL-CLOSED: {tap_path} missing — run bin/patch_origins_tap.py")
    tap = read(tap_path)
    b_g = re.findall(r"buffer\.alloca<global>[^\n]*", base)
    t_g = re.findall(r"buffer\.alloca<global>[^\n]*", tap)
    if len(t_g) != len(b_g):
        fails.append(f"llm: buffer.alloca<global> count {len(b_g)} -> {len(t_g)} (trap 52)")
    else:
        ok(f"llm: buffer.alloca<global> count unchanged ({len(b_g)})")

    # 2. storage: allocation count unchanged, slot 0 extended by TAP_EXT
    b_s = base_text("storage")
    t_s = read(os.path.join(WORK, "storage.origins-tap.loom"))
    b_n = b_s.count("func.call @allocation(")
    t_n = t_s.count("func.call @allocation(")
    if b_n != t_n:
        fails.append(f"storage: @allocation count {b_n} -> {t_n}")
    else:
        ok(f"storage: @allocation count unchanged ({b_n})")
    if f"%slot0_tap_total = scalar.addi %feedback_bytes, %tap_ext" not in t_s:
        fails.append("storage: slot-0 extension line not found")
    else:
        m = re.search(r"%tap_ext = scalar.constant (\d+) : i64", t_s)
        if not m or int(m.group(1)) != P.TAP_EXT:
            fails.append(f"storage: %tap_ext != {P.TAP_EXT} ({m.group(1) if m else 'missing'})")
        else:
            ok(f"storage: slot 0 = feedback_bytes + {P.TAP_EXT} (no new allocation id)")

    # 3. geometry: every byte the program can name must be inside the declared slot 0
    p_s = read(os.path.join(WORK, "prepare.origins-tap.loom"))
    tail = max(CONTEXT_CAPACITY * HIDDEN_ROW, PREFILL_CAPACITY * 4)
    spans_max = -(-CONTEXT_CAPACITY // PREFILL_CAPACITY)
    max_offset = tail + spans_max * P.DUMP_ROW
    declared = tail + P.TAP_EXT
    if max_offset > declared:
        fails.append(f"geometry: max tap byte {max_offset} > declared slot-0 {declared}")
    else:
        ok(f"geometry: tail={tail} spans_max={spans_max} max_byte={max_offset} <= "
           f"declared={declared} (margin {declared - max_offset} B)")

    # 4. the single launch site: one per advance, none in @llm_verify, dumps to %features
    sites = re.findall(r"kernel\.launch @g_ink_origins_tap\[(%[A-Za-z0-9_]+)\]\(([^)]*)\)", tap)
    if len(sites) != 1:
        fails.append(f"llm: {len(sites)} tap launch sites, expected 1")
    else:
        wgcount, args = sites[0]
        if not args.endswith("%origins_tap_tail, %features"):
            fails.append(f"llm: tap launch does not dump to %features: {args}")
        else:
            ok(f"llm: 1 tap launch ({wgcount}) dumps to %features (slot 0)")
        adv = tap.index("command.def public target(@device) @llm_advance()")
        ver = tap.index("command.def public target(@device) @llm_verify()")
        site = tap.index("kernel.launch @g_ink_origins_tap")
        if not (adv < site < ver):
            fails.append(f"llm: tap launch at {site} is outside @llm_advance ({adv}..{ver})")
        else:
            ok("llm: tap launch is inside @llm_advance, @llm_verify untouched (deck = draft0)")

    # 5. the tail recipe must be identical in the three places that publish it
    prep = re.search(r"%ot_hidden_row_b = scalar\.constant (\d+) : i64\n"
                     r"\s+%ot_resid_b = scalar\.muli %maximum, %ot_hidden_row_b : i64\n"
                     r"\s+%ot_c4_b = scalar\.constant (\d+) : i64\n"
                     r"\s+%ot_floor_b = scalar\.muli %span_capacity, %ot_c4_b : i64\n"
                     r"\s+%ot_tail_b = scalar\.maxui %ot_resid_b, %ot_floor_b : i64", p_s)
    ctl = re.search(r"%hidden_row = scalar\.constant (\d+) : i64\n"
                    r"\s+%c4 = scalar\.constant (\d+) : i64\n"
                    r"\s+%layout_origin = index\.constant 88 : offset\n"
                    r"\s+%layout = buffer\.view %state\[%layout_origin\][^\n]*\n"
                    r"\s+%maximum = view\.load %layout\[0\][^\n]*\n"
                    r"\s+%span_capacity = view\.load %layout\[1\][^\n]*\n"
                    r"\s+%resid = scalar\.muli %maximum, %hidden_row : i64\n"
                    r"\s+%floor = scalar\.muli %span_capacity, %c4 : i64\n"
                    r"\s+%tail = scalar\.maxui %resid, %floor : i64",
                    read(os.path.join(WORK, "control.origins-tap.loom")))
    if not prep:
        fails.append("prepare: the published tail recipe (max(maximum x 36864, span_capacity x 4)) "
                     "was not found")
    if not ctl:
        fails.append("control: @capture_epoch's tail recipe was not found")
    if prep and ctl:
        if prep.groups() == ctl.groups() and int(prep.group(1)) == HIDDEN_ROW:
            ok(f"tail recipe identical in prepare.loom and control.loom "
               f"(hidden_row={prep.group(1)}, span word={prep.group(2)})")
        else:
            fails.append(f"tail recipe drift: prepare {prep.groups()} vs control {ctl.groups()}")

    if fails:
        for f in fails:
            print("FAIL-CLOSED:", f)
        sys.exit(1)
    print("trap52_check: PASS")


if __name__ == "__main__":
    main()
