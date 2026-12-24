# NOTICE — provenance and third-party material

Three classes of material appear in or are referenced by this repository. They are not the same and
must not be merged when redistributing.

## 1. Work authored here

The ablation transforms under `tools/ablation/`, the patcher chain `tools/reproduce_program.sh`, the
gates (`fixture_program.py`, `serve-variant.sh`), the measurement harnesses, the evidence documents
under `docs/` and `evidence/`, and every number in them. MITNC-1.0 for code, CC BY 4.0 for documents.

## 2. Upstream material, not redistributed here

- **hrx-loom SDK** (`hrx_loom` 0.3.0) — Apache-2.0 with LLVM exceptions per its own documentation.
  Not included. Install it separately.
- **LARK** — the Lean verifier used for kernel qualification in the sibling project. Not included here.
  A patch against it lives in the sibling repository under that project's terms.
- **PaITON** — surveyed by static analysis only. Nothing from those binaries is used, copied or
  loaded; the three `PAITON-*.md` files are analysis of published code objects, not code.

## 3. Derived artifacts, identified but not distributed

The Loom **programs** (`llm.loom`, `prepare.loom`, and the eight predecessors) are compiled artifacts
of the upstream model package. They are identified by SHA-256 in `programs/MANIFEST.md` and are not
included in this repository. No licensing conclusion is drawn here about derived program text; anyone
redistributing a program should reach their own view of the model package's terms first.

Fixture data (`.npy`, arena captures) is likewise absent. It is regenerable from the harnesses and
amounts to ~900 MB.

## What this means practically

You can read every measurement, run every gate against the shipped evidence JSONs, and apply the
transforms to a program you obtained legitimately. You cannot rebuild the programs from this
repository alone, by design.

If you believe material here is misattributed, open an issue; corrections are recorded rather than
quietly applied.

## 4. The model and the Loom programs (added 2026-11-29)

The programs in `dist/pkg/`, `reference/` and `evidence/programs/` are *derived* artifacts: Loom IR
generated from the Inkling 2 Mini weights by the upstream `gen_llm.py` generator, then transformed by
this project.

- Upstream weights: `thinkingmachines/Inkling-2-Mini` and the `unsloth/Inkling-2-Mini-GGUF`
  conversion, both **Apache-2.0** as published on Hugging Face (checked 2026-11-29).
- Generator: `gen_llm.py` from the upstream `loom-port-llm` starter (Apache-2.0 with LLVM exceptions),
  identified in `dist/pkg/.../skills/loom-skills/.../starter/gen_llm.py`.
- The transform scripts in `tools/c2/` are authored here and licensed MIT like the rest of the code.

They are redistributed here under Apache-2.0 with that attribution, on the view that generated program
text derived from Apache-2.0 weights by an Apache-2.0 generator is itself Apache-2.0. **Weights are
still not distributed** — 30 GB of them, obtainable from the sources above. If you believe a specific
file here is misattributed, open an issue and it will be corrected in `CORRECTIONS` rather than
quietly removed.
