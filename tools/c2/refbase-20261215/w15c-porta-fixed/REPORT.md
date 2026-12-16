# W15-C (implement-qwen4) Port A — conv-origin fix applied + L0 arena gate + compile parity + decode-window plan

Date 2026-12-16. Lane **W15-C** of `refbase-20261215`. Host: venus (no card, no service).
Workdir: `tools/c2/refbase-20261215/w15c-porta-fixed/`. No git commit (per task).
Inputs: W2-D base `w2d-porta-impl/tmp_ref`, W13-A sequence control
`w13a-p1-sequence/tmp_ref`, W14-A device-verified patch `w14a-nanbracket/patched/`.

## 1. Fix + pins

`assemble_tree.py` (sha256 `df36e55a…c500f`) assembles the tree fail-closed: source
fingerprints checked before read (A1/A2), the 5 sites named by line with exact expected text
(A3), result must hash to the W14-A device-verified files (A4), every other file byte-equal to
the base (A5). `--verify` re-hashes everything (passes).

- `tree/` = 80 files (79 base + `program/control/sequence.loom`).
  - `program/dispatch/hooks_mix.loom` → `517106bb6596ec434f0d30fec2ee3bd9509eaeaa0354fd78338eb5f53e92571f`
    == W14-A device-verified file (unpatched fingerprint was `cee64e4a…583a`, the pristine
    value W14-A's record pins for the W13-A pkg).
  - `program/dispatch/hooks_experts.loom` → `f401b0b22d6a08a77b58d22e9f323ef9f979c8ee7acd4910ee69e9e2a8ae6d53`
    == W14-A device-verified file.
  - `model.json` → `1832d2e3e7b0b3bb8bb5e74ae081b2c4822e667bf9d1939833c598951e8f6c55` (W13-A
    sequence wiring, capture_id 31 / capture_width 200064); `sequence.loom` → `f3bbd3ab…d27`.
- `unpatched_tree/` = hash-verified copy of the W13-A tree (negative control + parity baseline).
- Pins: `records/w15c-tree-pins.json` (`d50ff9b5…3518`) — per-file sha256 of both source trees,
  the fixed tree, and the unpatched control, with the record each pin comes from.
- Note: the patch is value-only — SSA names still read `%i167772160` (W14-A noted the same);
  the L0 gate parses constant *values*, not names.

## 2. L0 arena-constant cross-check

`l0_arena_constants.py` (sha256 `4b556c3d…49e95`). Rules: **C** config identities
(`conv_bytes==visits*conv_visit_bytes`, `slot_bytes==ring_bytes+conv_bytes`,
`conv_origin==ring_bytes`); **G** fp8 geometry pin of record (CHANGES.md after-column);
**K** per-file literal table (every literal ≥256 on a constant line classified, counts pinned,
arena families equal their config-derived value, `4352==2048+hidden`, storage
`planes==kv_heads`); **L** f16-legacy absence (`167772160/171606016/4194304/262144/32768`);
**V** fail-closed coverage (unclassified literal ≥256 → FAIL).

Negative control — unpatched fp8 tree, `rc=1`, **9 errors**, at exactly the 5 W14-A sites
(3 independent rules fire per site):

```
ERR K: hooks_mix.loom: literal 83886080 occurs 0x, table expects 4x (= @inkling.conv_origin …)
ERR V: hooks_mix.loom: unclassified arena/layout literal 167772160 (4x) >= 256 -- fail closed …
ERR L: hooks_mix.loom: f16-geometry literal 167772160 present (f16 ring_bytes / conv_origin)  [x4]
ERR K: hooks_experts.loom: literal 83886080 occurs 0x, table expects 1x (…)
ERR V: hooks_experts.loom: unclassified arena/layout literal 167772160 (1x) >= 256 …
ERR L: hooks_experts.loom: f16-geometry literal 167772160 present (…)  [x1]
FAIL (9 error(s), 4 ok)
```

Positive control — fixed tree, `rc=0`, **PASS (0 errors)**: identities `3833856==48*79872`,
`87719936==83886080+3833856`, `83886080==83886080`, `planes 8==kv_heads` all OK.
Wrong-tree control — f16 pristine (`tmp_ref_ref`): **FAIL (32 errors)**, caught first by G
(`kv_token_bytes=4096 (want 2048), conv_origin=167772160 (want 83886080), …`): internally
consistent f16 is not this campaign's tree. Full outputs: `records/w15c-l0-check.json`
(`94c55b15…9da1a`, claim: tested, static/venus).

## 3. Compile parity (gfx1201, hrx_loom 0.3.0)

`parity.py` (sha256 `fbe11ebe…3345b`); artifacts `build/{unpatched,fixed}/`, record
`records/w15c-compile-parity.json` (`a1e97ecb…b6f`). All 26 Q1-census device roots attempted
in both trees:

- **20/20 compilable roots: hsaco byte-identical between unpatched and fixed. Byte-delta
  set = EMPTY.** The 6 attn roots also match W2-D's recorded shas exactly (crosscheck 6/6
  True, e.g. `inkling_attn_tile 2ea93217…da14`, `inkling_attn_kv_append 5192860e…79cc6`).
  The 4 mix/conv kernels the fixed hooks launch (`inkling_mix_states c4eed414…`,
  `inkling_conv_res ed8b501f…`, `inkling_conv_commit 037ad447…`,
  `inkling_conv_res_combine 8bda0e18…`) are likewise identical.
- 6 roots refuse **identically in both trees** (pre-existing package gaps, not the fix):
  `inkling_experts_down_w64` [TARGET/052 wave64 vs gfx1201] + 5 ctrl roots [SYMBOL/007
  `@inkling.mix.ctrl_bf16`/`ctrl_chunk` unresolved] — verbatim in the record, compared after
  normalizing the outdir path.
- **Where the fix's bytes actually are:** the changed files are `command.def` host dispatch,
  outside every device-root closure — so zero hsaco delta is the correct parity result. At
  link level the delta is exactly the 5 lines: `loom-link --root=@inkling_model --to=text`
  diffs as 5×(`- index.constant 167772160` / `+ index.constant 83886080`);
  `@inkling_hook_post_ffn` and `@inkling_hook_experts` diff 1 line each. Read-back: fixed
  link contains `index.constant 83886080` ×1 and no `167772160`; unpatched the reverse.
  Compile of a command-root module is structurally unavailable (receipt: rc=1
  `[COMPILE/REQUEST] unrooted module has mixed default entry categories`; same class as
  W13-A M0 — host roles are not device exports; loom-serve materializes them at registration).

So the task's expectation "changes confined to hooks_mix/hooks_experts" holds, sharpened:
confined to their **host dispatch text**, zero device-kernel bytes.

## 4. Decode/multi-step window plan (pre-registered)

`PLAN.md` — written before any device run, acceptance fixed in advance. Gist: casper GPU 1,
production `loom-serve-gfx12` stopped for the window (serialization rule), lane sequence
service on :8405 (W13-A/W14-A recipe; modular chat is unregistrable on this binary), Mainline
GGUF `e6427665…f3cd3` hash-verified on read-back, deck `kind sequence` rows 1 / ctx 196608 /
prefill 1024, capture_id 31 width **200064** (the W14-A zero-row trap). Battery: (A) 4-tok
anchor — must reproduce `167124a8…39bc93aa` bit-identical (pos 0 writes but never reads the
cache; any drift invalidates the window); (B) 8-tok prompt + appends to pos ≥ 4 — first
on-device execution of the fp8 reader; (C) 256-tok continuation (4 pages); (D) determinism
repeat. Same battery on W13-A's f16 pkg as A/B partner. Acceptance: any NaN/non-pad inf →
REJECT (foreign-memory mode); reader-works pattern = all rows finite + top-1 agreement with
f16 at every cache-read position, with margins/KL/max|Δlogit| recorded, no invented thresholds
(f16 margin <0.05 flip = inconclusive → L2 lane; ≥0.5 flip = defect evidence — stated as
interpretation aids up front). Boundary: ≤~300 positions only; ≥8k depth, chat path, and
golden dequant equality stay card-only/L1-L2. Cost: one window, ~10 captures, minutes.

## 5. Acceptance status

- Fixed tree built: **yes** (assemble + verify; W14-A-byte-identical hooks files).
- L0 fails unpatched / passes fixed: **yes, pasted above** (9 errors / 0 errors).
- Compile parity: **yes** — delta set empty across 20 roots; 6 pre-existing refusals identical
  in both trees; link-text delta exactly the 5 lines.
- PLAN pre-registered: **yes** (`PLAN.md`).
- Honest card-only residue: the fp8 reader itself has still never run on device — every
  device claim above is static/link-level (claim: tested on venus, static scope). W14-A's
  on-device confirmation covered position 0 only.

## Friction

Unclear directions: the task's "the fix should change hooks_mix/hooks_experts kernels only"
presumes the hooks files compile to device kernels; they are host `command.def`s, so the
correct parity result is an empty hsaco delta with the change visible only in link text — I
report the measured result rather than force the expectation. "pid-pin the source hashes" is
read as pinning source sha256s (no pid exists for static files); PINS.json records both source
trees and the result, with the record behind each pin.
Surprising defaults: `loom-compile` on a command-root linked module fails with
`unrooted module has mixed default entry categories` rather than W13-A's clearer
"not a device HAL kernel" class; the 5 fix sites are byte-identical lines, so site identity
exists only as (file, line number) — any future reformat of those functions moves the sites
silently past a text-only patcher (the L0 count rules are what actually pin them).
Missing tooling: none.

## Pre-existing findings (max 5)

1. Six Q1-census device roots are uncompilable offline in any tree of this lineage:
   `inkling_experts_down_w64` (TARGET/052) and 5 `ctrl` roots (SYMBOL/007 unresolved
   `@inkling.mix.ctrl_bf16`/`ctrl_chunk`) — same Q1 class as W2-D's three refusals.
2. The conv-origin literal is duplicated as a bare `index.constant` in 7 sites across 3 files
   with no config linkage; the durable upstream fix is deriving them from `@inkling.conv_origin`
   (W14-A friction item 3; this lane's L0 gate is the stopgap that makes drift fail closed).
3. SSA names `%i167772160` persist after the value patch — misleading to grep-based audits;
   value-level tooling (this lane's L0) is required.
4. W2-D's A4 L0 checked KV constants only within patched files; no cross-file arena check
   existed until this lane (W14-A root cause, confirmed here).
5. `capture_width != 200064` on a sequence deck registers READY and returns zeros (W14-A
   trap) — baked into PLAN.md so the window cannot hit it blind.