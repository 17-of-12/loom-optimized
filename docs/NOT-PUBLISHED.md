# What is not in this repository, and why

An omission should be auditable, not invisible. Everything withheld falls into one of five categories,
and none of them is "we would rather keep an advantage."

## 1. Third-party material we may not re-license

| item | size | why | where to get it |
|---|---:|---|---|
| model weights (`Inkling-2-Mini`) | ~30 GB | Apache-2.0, but not ours to redistribute at that size | `thinkingmachines/Inkling-2-Mini`, `unsloth/Inkling-2-Mini-GGUF` |
| `hrx_loom` SDK 0.3.0 | — | Apache-2.0 with LLVM exceptions, upstream project | its own distribution |
| upstream `gen_llm.py` starter | — | ships in the loom-port-llm skill kit | the model package's `skills/` tree |
| `rocjitsu` emulator | — | upstream project, built locally | its own repository |

## 2. Other people's private material

**Agent session transcripts.** Roughly 1.9 GB of JSONL across all projects on the machine. They contain
the operator's own working conversation and the content of unrelated projects. This is a privacy
boundary about a person, not a licensing boundary about code. The numbers derived from them are in
`docs/` and `data/`; the transcripts stay where they are.

**The co-tenant on the card host.** GPU 0 of that machine runs somebody else's model. Its unit files,
device paths and service configuration are that operator's business. Placeholders (`[gpu-host]`,
`[bdf]`, `[serial]`) mark where they were removed.

## 3. Regenerable bulk data

**95 MB of fixtures** — arena captures, `check.file.read.npy` dumps, deterministic input arrays. Every
generator that produced them is published under `tools/c2/`, every fixture directory in the results
names the program it was built for via `PROGRAM.sha256`, and `tools/fixture_program.py` refuses a
mismatch. Shipping the bytes would make the repository worse, not more reproducible.

**Bulk window results** — a further ~12 MB of large JSON result blobs. The verdict files, rules and
per-window summaries are published; the per-case dumps are not.

## 4. Never ours

**The Qwen and DeepSeek model weights** used by the engineering agents that wrote this code.
**The pi harness and its session format.** **The Lean/LARK verifier** used by the companion project.

## 5. Published after checking, not before

Nothing here is held back for security reasons. Kernel optimisations are not exploits and the deployed
program is public. If you think an omission above is unjustified — particularly in category 3 — open an
issue: the default is publish, and category 3 is a judgement about repository quality, not rights.
