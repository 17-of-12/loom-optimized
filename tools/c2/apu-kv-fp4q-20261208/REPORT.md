# apu-kv-fp4q lane A report — FP4 KV quantizer oracle and fixtures

## What I was asked

Lane A of the FP4 KV round: (1) a pure-Python f4e2m1 × e8m0 quantizer oracle
with dequantizer, both settled geometries; (2) round-trip and error fixtures,
per-token K and per-channel V sets, and the wrong-axis V quantified; (3) the
fixture contract in the L1 harness shape, with per-position amaxes, a boundary
page map, and a program sha stamp; (4) a selftest with negative controls.
Work in `/home/austinsr/wt/fp4q` only, file-scoped commits, push nothing.

## What I did

Worktree at `ee2e3fa`; all work committed at `63d9d84` (28 files, +2,644)
plus this doc pair. Commands (all in
`/home/austinsr/wt/fp4q/tools/c2/apu-kv-fp4q-20261208/work/`):

```
python3 gen_fp4_fixtures.py > ../records/gen-summary.json     # 1.0 s, rc=0
python3 read_fp4_fixtures.py ../fixtures \
    --program /home/user/projects/inkling/tmp/reproduce/apu/llm.loom --expect-refusal
python3 selftest_fp4q.py ../fixtures --program .../apu/llm.loom  # > ../records/selftest.txt
```

Read first, per the brief: `apu-kv-fp4-20261207/{REPORT,NOTES}.md`,
`apu-l1-harness-20261206/work/{gen_inputs,oracle}.py`,
`verify_fp4_widen.py`, and the SDK format definitions in
`/home/austinsr/loom-0.3.0/.venv/.../loom/format/` (f4e2m1 schema,
`zero_scale_fallback=true` at `expressions.py:66`).

Deliverables: `work/fp4_quant.py` (oracle), `work/gen_fp4_fixtures.py`
(fixtures), `work/read_fp4_fixtures.py` (contract reader),
`work/selftest_fp4q.py` (controls), `fixtures/` (21 files, 1.7 MB),
`records/{gen-summary.json,gen-stderr.txt,selftest.txt}`.

## What I measured

Reader against the fixtures (program `c8ab834b…`, the deployed APU program):

```
OK  k_per_token: {"plane_bytes": 270336, "slots_written": 32, "max_slot": 511,
    "verdict": "OK", "decode_exact": 32768}
OK  v_channel:   {"plane_bytes": 294912, "slots_written": 32, "max_slot": 511,
    "verdict": "OK", "decode_exact": 32768}
OK  v_wrongaxis: {"plane_bytes": 786432, "slots_written": 32, "max_slot": 511,
    "verdict": "REFUSED_WRONG_AXIS", "decode_exact": 32768}
```

Selftest, 13/13 (`records/selftest.txt`): P1 round-trip 16 codes × 8 scale
bytes exact; P2 zero codes → 0 under all 255 scale bytes, 0xFF refused;
P3a/P3b every fixture scale byte == `scale_byte_for_amax(amax)` (256 K groups,
2048 V channel-tiles, recomputed independently); P4 numpy == exact scalar on
every element; P5 reader decodes all three sets exactly. Negative controls,
each caught: N1 nibble swap (29,638/32,768 elements differ when swapped,
0 when correct); N2 V decoded with K's scale table (21,169/32,768 differ);
N3 wrong program stamp refused; N4 truncated plane refused (STRIDE);
N5 wrong-axis as serving geometry exits 1 (0 with `--expect-refusal`);
N6 non-zero payload under a 0x00 fallback scale refused; N7 lifted 0xFF poison
refused.

Error and byte numbers (`records/gen-summary.json`, full tables in NOTES §4-5):

| quantity | value |
|---|---|
| K favourable element mean rel err | 0.1708 (8.0% > 0.5) |
| V favourable element mean rel err | 0.2860 (19.5% > 0.5) |
| V favourable per-channel L1 median | 0.1240 / 0.1281 (0 channels > 0.5) |
| V wrong-axis own-scale mean rel err | 0.0875, max 0.200, none > 0.5 |
| V wrong-axis under a shared scale | channel L1 median 2.23 / 2.20, 1014 / 1022 > 0.5 |
| K table applied to V | channel L1 median 1.65 / 1.41, 1014 / 1022 > 0.5 |
| bytes/token: fp8 vs favourable vs wrong-axis | 16,384 vs 8,768 (8,832 K-padded) vs 16,448 |

## What I conclude

- The oracle is `tested` (not proved, not run on a device): exact scalar
  reference + numpy cross-check + 13 selftest controls, scope = the fixture
  corpus and the round-trip table, artifacts `63d9d84`.
- The wrong-axis V is refused three ways: by byte cost (16,448 vs 16,384 B/token
  — no saving), by shared-scale collapse (median channel error 2.23 vs 0.124),
  and by contract verdict (reader exits non-zero). The element-wise error of
  the wrong-axis set (0.0875) is the *best* of the three — the refusal is a
  cost refusal, and the fixtures keep the set so that argument stays
  refutable with arithmetic.
- The fixture contract reader refuses mismatched programs, strides, page maps,
  poison, fallbacks and zero-policy violations by name; the program stamp is
  `c8ab834b…` and must be restamped when the fp4 program lands.

## What I could not determine

- Whether the device's e8m0 materialisation (`(B-127+15)<<10` f16) matches the
  oracle on real amaxes outside `[113, 142]` — fixture bytes sit in
  `[112, 128]`; the subnormal band is flagged, not tested on a card.
- Anything about the fp4 *program*: it does not exist yet; no L1/L2/L3 run was
  attempted (`not_attempted` — no card window was in scope for this lane).
- The "trap 19" the brief cites for the sha-stamp convention does not exist in
  either AGENTS.md (lean-kernel's trap list jumps 12→20). I implemented
  `gen_inputs.py`'s `expect_sha` + `_meta.program_sha256` convention; if trap
  19 means something else, the reader's PROGRAM_SHA refusal is the place to
  extend.

## Friction

Unclear directions: the brief's "trap 19" does not exist; I implemented the
gen_inputs.py stamp+refuse convention and named it in the reader and NOTES.
Surprising defaults: the SDK's `zero_scale_fallback=true` default is not
surfaced by `loom-compile --help`; I read it out of
`loom/format/cxx/expressions.py:66` instead.
Missing tooling: none beyond the above — the L1 harness's `oracle.py` and
`gen_inputs.py` conventions were sufficient to mirror.

## Pre-existing findings

- `probe2.loom` declares `scale_group_elements = 1` in the `channel` topology
  while the settled V geometry is 32 (effective 16 elements/scale from the
  576 B/plane figure) — `apu-kv-fp4-20261207/work/probe2.loom:15`; both
  spellings recorded in NOTES §2, unreconciled upstream.
- The trap numbering dispatch briefs cite is broken in both trees: lean-kernel
  AGENTS.md §5 runs 1-12 then 20-49 — 13-19 do not exist, although the section
  header says "13-44 are further down" — and loom-optimized's AGENTS.md has no
  numbered trap list at all (0 matches for the trap format). A brief citing
  "trap 19" (this one did) cannot be resolved in either tree.
- `records/` regenerates four split evidence files
  (`error-k-per-token.json`, `error-v-channel.json`, `error-v-wrongaxis.json`,
  `roundtrip-table.json`) on every generator run; they are committed here, but
  a later run that edits the generator will leave them inconsistent with
  `gen-summary.json` unless regenerated together — noted so the next run does
  not "discover" the drift.