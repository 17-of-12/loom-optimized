#!/usr/bin/env python3
"""W25-C: surface the v1 epoch-ABI (requested, granted, padding) triple in control.loom.

Investigation 7ff45132-abcd-40cb-8716-d8bbefd3139c. The deployed packer admits a row to a
closed power-of-two catalog (sources/abi_v1.loom, @packets), so a 4100-token submission
runs a (4096,4) stage plus a stub epoch. The granted capacity (the 'records' field of the
packet, passed by the host as first_packet_capacity/next_packet_capacity) and the implicit
padding (granted - requested) are nowhere recorded, so the campaign fingerprint window
cannot tell two runs with different padding apart.

This patch inserts a 5xi32 record into the control buffer at the verified-free header
region [1680,1700) (control.loom ebe653e0 offset sweep; see REPORT.md), inside the
host-side @encode_epoch wrapper immediately after the existing draft-gate flag store at
[1676]:

  [1680] first_requested  sum of plan[s][0] over s in [0, first_count)
  [1684] first_granted    %first_packet_capacity (v1 records for the first packet)
  [1688] first_padding    first_granted - first_requested  (signed; negative = overflow)
  [1692] next_requested   sum of plan[s][0] over the continuation cohort
  [1696] next_granted     %next_packet_capacity

No host rebuild: control.c binds @encode_epoch unchanged (same signature); the host plan
is untouched (the gate does not rewrite plan rows), so the sums are the raw host
requests. Reads the slots back with the same hal.buffer readback the pending 3-arm
window already plans for [1676] and [1700][4].

Style: kl-patch-seq.py fail-closed hunks, pinned source sha, idempotent.
"""
import hashlib
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else "sources/control.loom"
DST = sys.argv[2] if len(sys.argv) > 2 else "patch/control.loom.patched"

PINS = {
    "sources/control.loom":
        "ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633",
}

ANCHOR = """  %gate = scalar.cmpi ne, %flag_value, %c0_i32 : i32
  %flag_at = index.constant 1676 : offset
  %flag_view = buffer.view %control_state[%flag_at] : buffer -> view<1xi32>
  view.store %flag_value, %flag_view[0] : i32, view<1xi32>
  // cursors, flags and the total packed length"""

INSERT = """  %gate = scalar.cmpi ne, %flag_value, %c0_i32 : i32
  %flag_at = index.constant 1676 : offset
  %flag_view = buffer.view %control_state[%flag_at] : buffer -> view<1xi32>
  view.store %flag_value, %flag_view[0] : i32, view<1xi32>
  // W25-C v1 epoch-ABI triple: (requested, granted, padding) per cohort.
  // Slots [1680,1700) are otherwise unused (w25c-abi-v1-surface/REPORT.md, offset sweep).
  // first_padding < 0 signals a requested total above the granted v1 records (the
  // overflow the closed catalog is supposed to make unreachable).
  %abi_at = index.constant 1680 : offset
  %abi_view = buffer.view %control_state[%abi_at] : buffer -> view<5xi32>
  %abi_first_req = scf.for %s = [%c0 to %spans step %c1](%acc = %c0_i32 : i32) -> (i32) {
    %sr = index.assume %s [lt(%s, %plan_extent)] : index
    %abi_len = view.load %requests[%sr, 0] : view<[%plan_extent]x9xi32> -> i32
    %abi_sum = scalar.addi %acc, %abi_len : i32
    scf.yield %abi_sum : i32
  }
  %abi_first_pad = scalar.subi %first_packet_capacity, %abi_first_req : i32
  %abi_next_b = scalar.assume %next_count [range(%next_count, 0, 8192)] : i32
  %abi_next_spans = index.cast %abi_next_b : i32 to index
  %abi_next_begin = index.add %spans, %abi_next_spans : index
  %abi_next_req = scf.for %s = [%spans to %abi_next_begin step %c1](%acc = %c0_i32 : i32) -> (i32) {
    %sr = index.assume %s [lt(%s, %plan_extent)] : index
    %abi_len = view.load %requests[%sr, 0] : view<[%plan_extent]x9xi32> -> i32
    %abi_sum = scalar.addi %acc, %abi_len : i32
    scf.yield %abi_sum : i32
  }
  view.store %abi_first_req, %abi_view[0] : i32, view<5xi32>
  view.store %first_packet_capacity, %abi_view[1] : i32, view<5xi32>
  view.store %abi_first_pad, %abi_view[2] : i32, view<5xi32>
  view.store %abi_next_req, %abi_view[3] : i32, view<5xi32>
  view.store %next_packet_capacity, %abi_view[4] : i32, view<5xi32>
  // cursors, flags and the total packed length"""

MARKER = "W25-C v1 epoch-ABI triple"


def fail(msg):
    print(f"patch_abi_surface: {msg}", file=sys.stderr)
    sys.exit(1)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    if SRC in PINS:
        actual = sha256(SRC)
        if actual != PINS[SRC]:
            fail(f"source pin mismatch for {SRC}: {actual[:12]} != {PINS[SRC][:12]}")
    with open(SRC) as f:
        text = f.read()
    if MARKER in text:
        fail("patch already applied (marker present); refusing to double-apply")
    if text.count(ANCHOR) != 1:
        fail(f"anchor found {text.count(ANCHOR)} times, expected exactly 1")
    patched = text.replace(ANCHOR, INSERT, 1)
    out_lines = patched.count("\n")
    if out_lines != text.count("\n") + INSERT.count("\n") - ANCHOR.count("\n"):
        fail("unexpected line-count delta")
    with open(DST, "w") as f:
        f.write(patched)
    with open(DST + ".sha256", "w") as f:
        f.write(f"{sha256(DST)}  {DST}\n")
    print(f"patched {SRC} -> {DST} (+{patched.count(chr(10)) - text.count(chr(10))} lines, "
          f"sha256 {sha256(DST)[:12]})")


if __name__ == "__main__":
    main()
