# apu-splitctx-20261210 — context-bounded splits in the span kernel (L4)

Variant: the split kernel's grid z goes from the constant 256 to
`%splits = min(ceil(%context / 8), 256)`, `%context = config.get @llm.context`,
mirroring the device-side per-span formula `%s_eff = min(ceil(n_keys/8), 256)`.
The deck invariant `n_keys <= context` makes it an upper bound on every span's
`s_eff`, so no live split is ever unlaunched; the combine kernels read only
splits `[0, s_eff)` and therefore never touch an unwritten entry.

One kernel changed, 16 launch sites (8 fslots × `@llm_advance`/`@llm_verify`),
one def. Everything else in the program is untouched (proven at the linked-
module level below).

## The change

`records/def-syntax.json` holds the exact base/variant defs and the two
syntax rules that had to be discovered empirically:

1. the trailing formal-type list on a `kernel.launch` carries **one type per
   def formal** — two formals with one type entry is a parse error even in a
   minimal program;
2. a grid dimension derived in `kernel.def` must rest on an `index.assume`
   range or the topology check rejects it. The variant assumes
   `[16, 1048576]` — the same range the card's own internal kernels already
   assume for the same `%context` value (base line 25220 + 6 siblings).

`work/make_variant.py` regenerates the variant from the base with fail-closed
counts (1 def, 16 sites, 2 lines per fslot, zero pre-existing variant text).
Base: `apu-spanl1-lds-20261203/patched_a.llm`
`bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426`.

## Gated results (all pass)

**L1 — output gate** (`work/compare_region.py`, `records/l1-gate.json`):
base vs variant byte-identical on every `(tok, hd, sp)` the combine can read:

| shape | C_eff | live region | dead region |
|---|---|---|---|
| l1-full4 (spans @4096k−1) | 256 | whole buffer byte-identical | — |
| l1-ctx256 | 32 | 3,072 entries/buffer (pm/pl/po) identical | 21,504/buffer differ as designed |
| l1-mixed128 (2×256-tok + 2×1024-tok spans) | 128 | 12,288/buffer identical | 12,288/buffer differ as designed |

Dead-region semantics spot-checked: base writes explicit identity
(`pm = -3.4028234663852886e+38` = 0xff7fffff, `pl = po = 0.0`); the variant
leaves the 0x5A init fill (never written, never read). In mixed128 the
`[32,128)` region of the two short spans **is** equal — both arms write
identity there, confirming the combine-visible region is exactly `[0, C_eff)`.

**L2/L3 — emulator table** (`records/emulator-table.json`,
`records/tick-span.json`; gfx1151 preset, tick-span + instruction-mix):

| shape | s_eff | base wgs → var wgs | base wave-ins → var wave-ins | Δ wave-ins | outputs |
|---|---|---|---|---|---|
| 256 | 32 | 8,192 → 1,024 (−87.5%) | 9,009,852 → 6,837,948 | **−24.1%** | live-identical |
| 1,024 | 128 | 8,192 → 4,096 (−50%) | 28,592,880 → 27,351,792 | **−4.3%** | live-identical |
| 8,192 | 256 | 8,192 → 8,192 | 147,193,728 → 147,193,728 | **0** | byte-identical |
| 196,608 | 256 | 8,192 → 8,192 | 3,254,564,352 → 3,254,564,352 | **0** | byte-identical |

Per-workgroup tick spans (same shapes): base and variant **tick-identical**
at 8,192/196,608 (52,874,780 and 1,176,641,536 total ticks, avg 6,454.4 /
143,633.0 per wg); at short context the variant drops the dead-workgroup
slice — 1024: 8,495,008 → 8,392,704 (−1.2%); 256: 2,121,712 → 2,098,176
(−1.1%). Dead workgroups cost **3.28 ticks/wg at ctx256, 25.0 at ctx1024,
vs 2,049 for a live workgroup** — over-splitting is nearly free in the tick
model because a dead workgroup only loads metadata, tests the guard, and
stores identity.

**L3 — full program** (`records/compile.json`):
- span-kernel hsaco: base and variant **byte-identical**
  (`bb12903e…`) — the change is launch-config-only;
- product build (`loom-link`, 5 command roots): base and variant both link,
  both disassemble to **162 entries**, command-root sets identical, and the
  full disasm diff is **79 lines = exactly the 1 def + 16 launch sites**;
- boundary: the venus toolchain cannot codegen command programs
  (`loom-compile`: "command-program roots require
  loomc_cmd_program_product_build"), so full-program codegen stays with the
  fleet's product build.

## The signal (for the card question)

The deck's context is 196,608, where `s_eff = 256` for every span and the
variant launches **exactly the same 8,192 workgroups with exactly the same
3,254,564,352 wave-instructions** (and identical ticks, identical bytes).
This lever buys nothing at the production shape. It only moves decks/sessions
with context < 2,048, where the cap `min(…, 256)` does not bind — and even
there the win is the launch-slot count (up to −87.5% workgroups at ctx 256),
not the instruction budget (≤ −24.1% wave-instructions, ≤ −1.2% ticks),
because dead splits are nearly free. If the question is "does the split
overhead matter on the APU," the measured answer is: not at 192K.

## Files

- `variant/llm-splitctx.llm` — the variant program (`af0b0bb6…`)
- `work/make_variant.py`, `work/gen_shapes.py`, `work/run.sh` (flock +
  contamination retry — the emulator guest is host-shared),
  `work/compare_region.py`
- `records/{def-syntax,compile,l1-gate,emulator-table,tick-span}.json`
- `runs/` — per-run plugin logs + `counters.json` (12 runs, all clean)

## Friction

- the emulator's `plugin-out` directory is host-shared and wiped per run: a
  concurrent lane's run interleaved into two of my first runs (one produced a
  `kernel_not_found` counter file, one a truncated `throughput.log`);
  `run.sh` now flocks `$QUAL/.emulator-lock` and re-dispatches until
  `extract_counters` succeeds — but other lanes' `run.sh` copies don't take
  that lock, so the retry (not the lock) is what actually saves a run.
- `loom-link`/`loom-lint` refuse the `.llm` suffix (format.c:97); the card
  source has to be copied to `.loom` before they'll read it.
- `loom-compile --compile-report-out` doesn't exist (the flag is
  `--compile-report-output`); the error message is a FLAGS ERROR with the
  right fix, but it costs a run to discover.
