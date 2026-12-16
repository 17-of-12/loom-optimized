# W12-D (deepseek-flash, read-only) — P1 sizing: modular sequence-control program for Port A KL capture

Verdict: P1 is a near-copy, not a port. Effort class: hours (one card window).

Already present in modular Port A tree (`w2d-porta-impl/tmp_ref/`): capture kernel (@inkling_capture_rows),
launch in head hook (hooks_dense.loom:154/157, capture_id 30/31 -> all_rows=1), residual region sized from
capture_width (storage.loom:63-72), config gates (card_defaults.loom:3,9), prepare/resize_state/epoch/
encode_epoch/encode_state/request_defaults/request_options/bind_request identical to gem.

Absent (must author):
- program/control/sequence.loom (new, ~110-130 lines): 10 func.decl + func.def public @sequence_*_v1;
  8 pure forwards + request_options + ~22-line prepare_request + ~45-line capture_epoch.
  Token-major capture: derive span row windows from plan token cursor (epoch.loom:85-190).
- model.json (~35-40 lines): services.sequence {kind:"sequence",version:1}; variants.<v>.services.sequence
  {programs:["source"], config:{inkling.dense_type:0, inkling.capture_id:31, inkling.capture_width:200064},
  parameters: copy chat}; presets.sequence {service, variant, programs:"source", execution:{rows:1,
  context_capacity:196608, prefill_capacity:1024}}; add sequence.loom to programs.source.inputs.
- serve: loom-serve --preset=sequence --listen=127.0.0.1:8405 (second drop-in; production keeps :8402).
Harness: /usr/bin/python3 tools/kl-depth2.py http://127.0.0.1:8405 <model> <pkg>/tokenizer.json <text> out.npz 512

Milestones: M0 loom-link --root=@sequence_prepare_v1 --root=@sequence_capture_epoch_v1 --to=bc (no card);
M1 sequence deployment returns a logits row for a 4-token prompt: SSE attached/chunk/done, len(data)==800256,
argmax(row[0:200058]) == chat greedy first token, negative control capture_id 0.

Key risks: capture_epoch arity 4-arg (0.3.0 gem) vs 3-arg docs; publish_epoch 13 vs 14 params (copy from
modular package, not gem); modular prepare @require rejects draft_depth!=0 and non-empty options; capture
cost per token (all_rows=1 runs head gemm over all live rows, ~410MB alloca at 512 tok); residual size
packet_capacity*capture_width*4 (819MB at 1024, 1.64GB at 2048 for width 200064); name only the span's
last token row per capture range (transfer economy); traps: capture_id 31 only (30 stale cols), one card
one model, /usr/bin/python3, max_sessions 1; sequence.loom must be in programs.source.inputs.

## Friction

Retroactive addition (2026-12-16, per AGENTS.md section 4): the original run recorded no friction
lines in this report, so each list is written `none` explicitly instead of omitting the section.
Original text above untouched.

Unclear directions: none
Surprising defaults: none
Missing tooling: none
