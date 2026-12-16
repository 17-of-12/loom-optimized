# PLAN — W15-C decode/multi-step window: exercise the fp8 KV reader on device

**Pre-registered 2026-12-16 (venus, no card).** Lane W15-C of `refbase-20261215`.
This file is written BEFORE any device run; the window that executes it may only change
`status` fields and the recorded numbers, not the acceptance rules below.

## Objective

The W14-A fix (5 conv-origin constants, `167772160 → 83886080`) made the fp8-KV Port A tree
produce finite, f16-identical logits at **position 0** — but at position 0 the fp8 cache is
**written and never read** (W14-A record: "at position 0 every attention key comes from
activations, the fp8 cache is written but never read"). The **fp8 e4m3 KV reader** in
`attn_tile` (pos ≥ 1, multi-token live set, multi-visit decode) has still never executed on
device (W2-D/W13-A: "reader never executed on device"). This window runs it and records what
happens.

## Tree and artifacts (pinned; see records/w15c-tree-pins.json)

- Fixed tree: `w15c-porta-fixed/tree/` — W2-D fp8 base + W13-A sequence control + W14-A
  5-line fix; `program/dispatch/hooks_mix.loom` sha256 `517106bb…571f` and
  `hooks_experts.loom` sha256 `f401b0b2…a6d53` (byte-identical to the W14-A
  device-verified patch); `model.json` sha256 `1832d2e3…c6c55` (capture_id 31,
  capture_width 200064); `sequence.loom` sha256 `f3bbd3ab…d27`.
- L0 gate: `l0_arena_constants.py` — PASS on the fixed tree, FAIL (9 errors) on the
  unpatched tree (records/w15c-l0-check.json). **Re-run and require PASS before the window
  starts** (the tree on casper must be re-hashed against the pins after transfer).
- Checkpoint: Mainline GGUF `unsloth/Inkling-2-Mini-GGUF@ea0c79b2…/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file`,
  sha256 `e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3`,
  17,629,760,736 B — already on casper (W13-A download, hardlinked into both W13-A pkgs).
  **Verify the hash on read-back before binding it to the pkg.** The production GGUF
  (`e62d463c…`) is a DIFFERENT file and must not be used (W13-A gguf_pairing).

## Host / serialization (casper, GPU 1)

Device: `amdgpu://GPU-df296ae94fa9916a`, binary `/opt/loom/venv03/bin/loom-serve`
(hrx_loom 0.3.0). One loom-serve per device; production `loom-serve-gfx12` (:8402) is
**stopped for the window** and restored after:

1. `sudo -n systemctl stop loom-serve-gfx12`; verify nothing listens on :8402/:8405.
2. Lane instance on :8405 with W14-A's device line:
   `--pool_backing=elastic --memory_bytes=32256mib --listen=127.0.0.1:8405`.
3. Track the lane PID in `work/my.pid`; kill ONLY that PID at the end.
4. Restore: `sudo -n systemctl start loom-serve-gfx12`; re-verify pins
   `534f6e73…251bbb` (llm.loom) / `00c66e64…8607` (model.json) and one real completion
   (W14-A recipe: chat `inkling-4x192k-agent` "Say ok" → finish stop).

## Deck (sequence service — the only registrable control plane on this binary)

Modular chat cannot register on 0.3.0@e2c41a72 (code 5, `text_epoch_v1`; W13-A dead-ends).
Deck per W13-A/W14-A: `kind sequence`, rows 1, context_capacity 196608, prefill_capacity
1024, options {} (draft0). **Service trap (W14-A, marked tested): `inkling.capture_width`
must be 200064; any other width registers READY and silently returns zeros.** Row layout:
800256 B = 4 × 200064 f32; body = first 200058 f32; pad x[200058:200064] = −inf ×6 proves
the row is the post-head logits row (capture_id 31).

## Prompt battery (fixed fp8 tree, then identical battery on the f16 tree)

Two trees, one window: the fixed fp8 pkg (from `w15c-porta-fixed/tree/`) and W13-A's f16 pkg
(`/home/austinsr/wt/w13a-sequence/pkg-f16`, pristine f16-KV + same sequence.loom/model.json/
GGUF — verify its hooks_mix.loom hashes to the f16-consistent value before trusting it).
Same deck name per tree (`inkling-sequence-w15c-fp8` / `-f16`), same prompts, same capture
config. Captures are taken per SSE event; assert the 800256 B row shape on every capture.

| # | prompt | purpose | pre-registered expectation |
|---|--------|---------|---------------------------|
| A | 4 tok `[200000, 200004, 35240, 150720]` (' Say ok' family), pos 0 | regression anchor (W13-A/W14-A battery) | fp8 row sha256 **bit-identical** to `167124a8b6adbfb47ae7b2d887315e455374c42972ef39fe8ef2c6ce39bc93aa` (W13-A row-f16-4tok.bin = W14-A row31-fixed.bin). Cache written, never read at pos 0 → fp8/f16 must agree bitwise. **If not identical, the window is invalid — stop.** |
| B | 8-token prompt, then append/continue to **pos ≥ 4** (multi-step decode, multi-visit) | **first on-device execution of the fp8 reader** (every position ≥ 1 attends to cached K/V) | rows finite at every position; see acceptance |
| C | 256-token continuation (4 pages of 64; multi-visit across page boundaries) | reader at page boundaries, larger live count | rows finite; bounded deviation vs f16 |
| D | repeat of B | determinism | two captures sha-identical (W13-A battery pattern) |

Optional extension (only if B/C are finite but a position looks anomalous): second
registration with `inkling.capture_id 99` (visit tensors, same width trap 200064) to capture
the attn_tile input tensors (q/k/v) per position — W14-A's column map in
`w14a-nanbracket/analyze_row.py`.

## Analysis (per position, per tree)

- NaN count and ±inf count over the body (200058 f32); pad check (6 × −inf).
- argmax id, logit value, margin (top-2 gap).
- vs the f16 row at the same position: top-1 agreement; max |Δlogit|; KL(fp8‖f16) over the
  softmax of both rows. **Numbers are recorded, not thresholded** (below).
- Row sha256 per capture; committed to `records/` before any report cites them.

## Acceptance (pre-registered; interpretation bands are aids, not gates)

1. **REJECT (binary, no threshold):** any NaN or non-pad ±inf in any captured row of the
   fixed fp8 tree. That is the W13-A/W14-A foreign-memory failure mode; the reader (or the
   fix) is broken on device.
2. **REJECT:** battery A not bit-identical to `167124a8…` (window invalid — the tree/deck/
   checkpoint pairing is wrong).
3. **Reader-works confirmation pattern:** all rows finite AND top-1 agreement with the f16
   tree at every position where the fp8 cache is read (positions ≥ 1 in B and C). Record the
   full pattern (which positions agree, margins, KL, max |Δlogit|). Interpretation aids
   (stated now, not tuned after the fact): a top-1 flip at a position whose f16 margin is
   ≥ 0.5 is reader-defect evidence; a flip at a near-tie (f16 margin < 0.05, cf. W13-A's
   4-tok margin 0.0071) is inconclusive on its own and goes to the L2 lane.
4. **Determinism:** D sha-identical to B.
5. Anything else finite-but-divergent (bounded KL, mixed top-1): record, do not invent a
   pass threshold; escalate to the L2 content lane with the numbers.

## What this window cannot prove (card-only boundary, stated up front)

- Depth: positions here are ≤ ~300; the L2 instrument is content-only at depth and
  reasoning text is not reproducible at ≥ 8k context on this service by measurement.
  Long-context reader behaviour (pos in the thousands, many page boundaries) stays unproven.
- The chat/text service path (unregistrable on this binary) and any production-tree claim.
- Whether the reader's e4m3 dequant path matches a golden reference — that is the L1/L2
  lanes' object; this window only separates "reader executes and produces finite, f16-like
  logits" from "reader reads foreign memory".
- GGUF pairing is asserted by hash, not by tensor-content equality.

## Cost / stop rule

Service start dominates (model load); W13-A's full M1 battery (4tok + 97tok + negative +
two-tree A/B) fit one window. Battery A–D × 2 trees ≈ 10 captures at prefill scale ≪ the
12K tier (9 s class on APU; casper window is minutes). Stop rule: any REJECT condition, or
two failed registrations of the same class (report verbatim), or service not restored by the
end of the window → stop, restore production, report.