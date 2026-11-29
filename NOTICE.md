# NOTICE — provenance and third-party material

Three classes of material appear in or are referenced by this repository. They are not the same and
must not be merged when redistributing.

## 1. Work authored here

The ablation transforms under `tools/ablation/`, the patcher chain `tools/reproduce_program.sh`, the
gates (`fixture_program.py`, `serve-variant.sh`), the measurement harnesses, the evidence documents
under `docs/` and `evidence/`, and every number in them. MIT for code, CC BY 4.0 for documents.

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
