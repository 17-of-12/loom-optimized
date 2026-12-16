# W13-A P1 — modular sequence control program, link gate (M0), sequence window (M1) on casper

Lane: W13-A (implement-qwen4) Port A P1. Date: 2026-12-16. Host: casper GPU 1 (only lane on casper).
Records: `records/w13a-m0-link.json`, `records/w13a-m1-window.json`, `records/w13a-fp8-kv-device-refuted.json`.

## What I was asked

1. Author `program/control/sequence.loom` for the Port A modular tree (sequence preset, draft0, empty options);
2. pass the link gate (M0);
3. run the M1 sequence window on casper: register the sequence service, capture logits rows via the
   capture hooks, assert the row shape, run the negative control, and compare the greedy first token
   against the chat service;
4. restore/verify production 534f6e73 READY + real completion, no stray :8405 process.

## What I did

- Authored `sequence.loom` (176 lines, 9 func.decl, 11 public sequence roles forwarding to the tree's
  text roles) after two compile iterations (PARSE/009 scf.for result assignment; AMDGPU/034 range
  tightening). Final sha256 `f3bbd3ab979e0570523f42bdcbe4f4ebcb46fd0da9a527a1f49f4f0106e15d27`.
- M0 link gate: `loom-link` with all 11 sequence roots + full text root set (21 roles) rc=0, every
  root materialized — recorded in `records/w13a-m0-link.json`.
- Found the production package GGUF is **not** the tree's checkpoint (see measurements). Downloaded
  the pinned revision `unsloth/Inkling-2-Mini-GGUF@ea0c79b2.../Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file`
  (17,629,760,736 B) to casper; sha256 read-back `e6427665...f3cd3` matches `tmp/ref-r9700/REPORT.md` line 8 exactly.
- Registered the sequence deck (`kind sequence`, rows 1, context 196608, prefill 1024, options {}) on
  :8405, iterated model.json (chat `kind text`, llm.card flags, capture ids 30/31), captured rows via SSE.
- Ran the A/B that localized the NaN (fp8 tree vs pristine f16 tree, identical sequence.loom/model.json/GGUF/deck).
- Restored production via `sudo -n systemctl start loom-serve-gfx12`; killed only my own PIDs
  (tracked in `work/my.pid`); final `ps` shows no loom-serve on 8405.

## What I measured

**M0 (proved_symbolic, venus, hrx_loom 0.3.0):** link rc=0 for the 11 sequence roots and the 21-role
text set; sequence.loom sha above. Record: `w13a-m0-link.json`.

**GGUF pairing (tested, casper):**

```
production: e62d463c135ffe283df8d94b279a96ca145ac128b52ce854478613045bf4de15  17629759456 B
tree's:     e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3  17629760736 B  (downloaded, verified)
```

Production GGUF has `loop_msg_query`-family keys; the tree binds `loop_attn_down`-family keys present
only in the Mainline file. The two services cannot share a checkpoint.

**M1 battery on the f16 tree (tested, casper gfx12):**

```
registration: ready, error None            (commands=66 kernels=476 reused=1352 entries=1828)
SSE: 3 events [position,session] / [encoding,next_position,position,session,token_ids] / [position,session]
row: 800256 B = 4 x 200064 f32 (asserted); pad x[200058:200064] = -inf x6
4tok 'Say ok': argmax 873 'ok'  logit 22.15001  margin 0.00714  (near-tie with 150720)
determinism: two captures sha256-identical 167124a8...bc93aa
97tok prompt: nan 0, argmax 1377, margin 0.596
negative control (capture_id 0): 800256 B, all 200064 f32 = 0.0  -> capture gating proven
```

**Corrected 2026-12-16 (W16-D) — the pad sentinel.** The pasted line above (and the fp8 line below
it) records the padding columns 200058..200063 as `-inf x6`. The bytes the service actually returns
in those columns are `0x80644000` x6 — an f32 denormal, not `-inf` (`0xff800000`). Measured on both
hosts at every depth: `../w15a-gates-window/records/kl-probe-fixed.log:1`
(`PROBE OK: 1 row(s), 800256 B each, pad 0x80644000 x6, body NaN 0, inf 0, finite 200058/200058`),
`../w15a-gates-window/REPORT.md:50,99,113`, and `inkling/bin/kl-arm.py:376-381` ("padding columns
200058..200063 hold uninitialised (denormal) values, not -inf"). The paste is kept verbatim as
recorded; this note supersedes the `-inf` wording wherever this lane's prose is quoted, and a gate
must match `0x80644000`, not `-inf` (filed as lean-kernel `docs/50` row 160).

**fp8 tree (refuted, device):** same prompt/deck/GGUF → row `c533946f...dfdfd`, body 200058/200058
NaN, pad -inf; capture_id 30 (%xn hidden state) 2304/2304 NaN → NaN is upstream of the head. The
f16 A/B isolates the W2-D fp8 e4m3 KV port (reader never executed on device per w4c-porta-l1 REPORT)
as the cause. Record: `w13a-fp8-kv-device-refuted.json`.

**chat service (unsupported on this binary):** chat deck on BOTH trees → `registration failed
code 5: "export 'text_epoch_v1' not found"`. Offline link materializes text_epoch_v1 fine; its
signature (23 params) is identical to production's. Dead ends tried: kind text/chat, llm.card flags,
removing the sequence service, dir-mode --model. The reference tree's chat was measured on DevLab
with an unrecorded 0.3.0 commit; casper's 0.3.0@e2c41a72 rejects the modular chat export surface.

**restore (tested):** pins `534f6e73...251bbb` (llm.loom) and `00c66e64...8607` (model.json) both OK
after restart; `loom-serve-gfx12` active, registration ready; real completion: model
`inkling-4x192k-agent`, max_tokens 8, T=0 → finish=length, completion_tokens 8, cached_tokens 0,
reasoning head `The user asks to "Say`.

## What I conclude

- The authored `sequence.loom` + model.json wiring is a working sequence control plane: it registered
  READY and drove an end-to-end capture (shape, determinism, negative control all pass) — **proved on
  the f16 tree, not on the fp8 tree**.
- **The Port A fp8-KV tree is device-broken on this path (refuted):** NaN forward, localized upstream
  of the head; the fp8 reader/geometry is the cause. The M1 window as specified (fp8 tree rows) cannot
  pass until w4c/w6c fix the port. I did not weaken the assertion: the fp8 result stands as refuted.
- The chat-vs-capture argmax assertion **as specified is not attemptable** on this binary: (1) the
  modular tree's chat service cannot register; (2) production chat serves a different checkpoint.
  Strongest available substitute: within-tree argmax 873 'ok' for 'Say ok' (semantically correct),
  production chat agrees the model intends 'ok'. Vocabulary: tested within-tree / unsupported cross-tree.
- The GGUF pairing fact should bind future work: any claim mixing the production package and the
  modular tree is comparing two different 17.6 GB files.

## What I could not determine

- Which kernel in the fp8 port produces the NaN (reader decode vs page geometry vs offsets) — needs
  the L1/L2 lanes; my scope was device-level localization only.
- Why 0.3.0@e2c41a72's chat binding rejects the modular tree's text exports (binary-internal; no
  verbose flag, role names not in binary strings). The DevLab commit that accepted them is unrecorded.
- Whether the two GGUF files differ numerically (I compared sizes/sha/keys, not tensor content).

## Friction

Unclear directions: the task assumed the production GGUF and the modular tree share a checkpoint —
they do not; I had to spend a 17.6 GB download + key-name analysis to establish the pairing. Also
assumed the chat service would be available for the argmax assertion on the same binary — it is not
registrable for this tree lineage.
Surprising defaults: `capture_id 0` still returns a full 800256-byte zeroed row rather than an error;
the sequence SSE repeats the full row on all three events (4x redundancy by design?); a stale
instance on a held device binds :8405 fine while production holds GPU 1 (W12-A saw the same).
Missing tooling: no verbose/log-level flag on loom-serve registration failures; code 5 "export not
found" gives no hint of which compile stage dropped the export.