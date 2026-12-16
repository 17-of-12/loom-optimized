# W14-A (implement-qwen4) — bracket the first NaN in the fp8-KV reference tree — casper GPU 1

Date 2026-12-16. Lane **W14-A** of the `refbase-20261215` campaign, work tree
`/home/austinsr/wt/w14a-nan` on casper (192.168.4.15, GPU 1, `gfx12` R9700
`GPU-df296ae94fa9916a`, `/opt/loom/venv03/bin/loom-serve` = hrx_loom 0.3.0).
No card. Full machine-readable record: `records/w14a-nanbracket-record.json`.

> Provenance of this file: the original W14-A report was never committed and was overwritten by a
> concurrent lane session (W14-B) at 08:28 today; that session's text is preserved alongside as
> `REPORT.md.w14b-session.0828`. This report was regenerated from `records/w14a-nanbracket-record.json`
> and the files in this directory — every number below is read back from those files.

## Result (one line)

The 200058/200058 NaN logits on the W2-D **fp8-KV** tree are caused by **five hardcoded conv-state
origin constants** that the fp8 port left at the f16 value `167772160` instead of `83886080`; patching
those 5 lines makes `cur_post_ffn` (visit 0, 2304 words) go from **2304/2304 NaN → 2304/2304
finite** with every other visit-0 tensor bit-identical.

## What the lane did

| step | what | evidence in this dir |
|---|---|---|
| 1 | read the tensor-row layout for `capture_id 99` (`@inkling.capture_width` f32 words, per-visit column map from `layer.loom`) | `analyze_row.py` (column table: id 10 x @0, 11 xn @2304, 12 q @4608, … ) |
| 2 | reproduce a **non-zero** capture row | `row99-w200064.bin` (sha `bc172a13047cc35b…`) |
| 3 | bracket the first NaN across the visit-0 tensor columns | record `attempt1_bracket.tensor_map_visit0` |
| 4 | root-cause | record `root_cause` + `patched/conv-offset-fix.diff` |
| 5 | patch (5 lines) and re-capture | `row99-fixed.bin` (sha `8d8b727e0239de35…`) |
| 6 | restore the production service and verify it answers | record `production_restore` |

## The service trap found on the way (worth carrying forward)

`inkling.capture_width` values other than **200064** silently produce an **all-zero** row —
registration goes READY, no error. `capture_id 99` + `capture_width 33432` (the true id-99 tensor-row
width) returned 800256 B of zeros across three restarts; only `capture_width 200064` (the fixed
sequence readback width) returns real tensor data. Any future capture work on a *sequence* deck must
use 200064 or read zeros. (`service_trap_capture_width`, marked `claim: tested`.)

## Root cause (the five missed constants)

The W2-D fp8-KV port changed the per-visit conv-state origin from **167772160** (f16 `ring_bytes`) to
**83886080** (fp8 `ring_bytes`) in `config.loom` (`conv_origin`, `ring_bytes`) and in
`hooks_attn.loom` (two sites) — but **missed five reader-side constants** that compute the same conv
address:

| file | line | site |
|---|---|---|
| `hooks_mix.loom` | 67 | `hook_mix_attn` → `mix_states` commit |
| `hooks_mix.loom` | 132 | `hook_post_attn` → `conv_res` (site 2048) |
| `hooks_mix.loom` | 150 | `hook_mix_ffn` → `mix_states` commit (site 2048) |
| `hooks_mix.loom` | 189 | `hook_post_ffn` → `conv_res` (site 4352) + `conv_commit` layer 23 |
| `hooks_experts.loom` | 100 | `hook_experts` → `conv_res_combine` (site 4352) |

Mechanism: `conv_res` computes `state_base = span_read_slot + visit*79872 + 167772160`, so the reader
read conv state from the **f16** offset while the writer wrote at the **fp8** offset — the reader read
unwritten arena bytes, which is where the NaNs came from. W2-D's own L0 check (A4) covered only the KV
constants of the six patched files and never cross-checked the arena layout between
`hooks_mix`/`hooks_experts`/`hooks_attn`.

## Patch and confirmation

```
5 lines: index.constant 167772160 -> index.constant 83886080
  hooks_mix.loom        4 sites
  hooks_experts.loom    1 site
patched/hooks_mix.loom       sha256 517106bb6596ec434f0d30fec2ee3bd9509eaeaa0354fd78338eb5f53e92571f
patched/hooks_experts.loom   sha256 f401b0b22d6a08a77b58d22e9f323ef9f979c8ee7acd4910ee69e9e2a8ae6d53
```

Word-level diff of the re-captured row (`row99-fixed.bin` vs `row99-w200064.bin`): **only**
`cur_post_ffn` changed — 2304/2304 NaN → 2304/2304 finite (range −7.165 … 12.09); the other 18
visit-0 tensors and the row tail are bit-identical. `x` (id 10) is still NaN at visit 0 and that is a
**debug artifact, not the compute path**: `hook_mix_attn` is a no-op at layer 0
(`scf.if %is0 {} else {…}`), so nothing writes `x` before capture 10 (`norm_in` reads `cur`, and
`attn_tile` reads `x` only after `attn_prep` overwrites it with `v_act`, which is finite).

## Cleanup / no stray state

The lane's own `loom-serve` on `:8405` was killed (verified: no stray instance). Production unit
`loom-serve-gfx12` (`:8402`) pins were re-checked against `prod-pre.sha`:

```
534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb  /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom
00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607  model.json
```

and the service answers: `POST /v1/chat/completions model inkling-4x192k-agent "Say ok"
max_tokens 2048 reasoning low` → `finish=stop`, content `ok`, completion_tokens 43.
W13-A's own package was not modified: `sed -i` broke the hardlink, and
`/home/austinsr/wt/w13a-sequence/pkg/program/dispatch/hooks_mix.loom` still hashes to
`cee64e4a90a930b0…` (pristine `tmp_ref` tree).

## Still unproven after this lane (from the record)

1. The **fp8 KV reader path on device** at decode (`attn_tile` reading the e4m3 cache, pos ≥ 4) is
   still not exercised — needs a decode/multi-step run. W2-D already recorded "reader never executed
   on device".
2. Longer prompts / more live tokens on the patched tree (W13-A's `row-f16-97tok.bin`
   `80c33024…` is the reference if a 97-token comparison is wanted).
3. The 5 patched constants are still **hardcoded literals** (register names still read
   `%i167772160`). The upstream fix should derive them from config `@inkling.conv_origin`, and L0
   should add a cross-file arena-layout check (`hooks_mix` / `hooks_experts` / `hooks_attn`).

## Files in this lane

```
REPORT.md                        this file (regenerated — see provenance note)
REPORT.md.w14b-session.0828     the W14-B session's text that overwrote the original
analyze_row.py                   capture_width 99 column map + row dumper
row99-w200064.bin                pre-patch capture row (bc172a13…)
row99-fixed.bin                  post-patch capture row (8d8b727e…)
row31-fixed.bin                  second post-patch capture (id 31)
patched/conv-offset-fix.diff     the 5-line diff
patched/hooks_mix.loom           patched file (517106bb…)
patched/hooks_experts.loom       patched file (f401b0b2…)
records/w14a-nanbracket-record.json   the full machine-readable record
```

## Friction

1. **An untracked report is one `write` away from gone.** This lane's report was overwritten by a
   concurrent session before it was committed; the project rule "records/*.json committed, before the
   document that cites them" exists for exactly this. Commit as soon as the record exists.
2. **`capture_width` accepts values it cannot honour.** A width other than 200064 on a sequence deck
   registers READY and returns zeros instead of rejecting the value — an hour of restarts to
   discover.
3. **Hardcoded layout constants duplicated across files.** The same address (the conv-state origin)
   is spelled as a literal in five files; the port patched the authoritative two. Deriving it from
   `@inkling.conv_origin` (or an L0 cross-file check) is the durable fix.
