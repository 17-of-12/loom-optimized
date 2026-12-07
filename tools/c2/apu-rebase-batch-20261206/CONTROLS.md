# CONTROLS.md — the pre-deploy compatibility controls (apu-rebase-batch-20261206, amendment 3)

`preflight.py` in this directory is the check that did not exist for attempts 1-4: it compares a
**candidate program's declared parameter extents** with a **package's declared weight policy** and
refuses the pair *before* the service is restarted. Its `--selftest` is hermetic; the two controls
below are the pair the window's REPORT.md asked for, run on strix-play against the real packages.

Everything in this file is pasted output, not a description of it.

## 0. selftest (11 cases, hermetic — no filesystem dependency)

Run from the repo (`python3 preflight.py --selftest`), byte-identical copy on the box
(`md5 81b45d7e1753921221679f796c3ad548`, `/home/austinsr/apu-rebase-batch-20261206/preflight.py`):

```
PASS program: parses a command.parameter line and sizes the view
PASS program: f32 views are sized by element count x 4
PASS program: two different sizes for one (doc,name) is an error
PASS program: an unknown element type is an error, not a skip
PASS policy(old schema): output.weight = blocks 14404176 x outb 18 = 259275168
PASS policy(new schema): blocks x outb still sizes the tensor; len/split/skip are inputs
PASS policy(no-op weights.loom) declares nothing
PASS policy: a file without @prepare_weight is not a weight policy
PASS check: a package whose policy sizes differ from the program refuse with the head named
PASS check: a matching package/program pair passes
PASS check: a card that points at a missing file is refused
preflight selftest: OK
```

## 1. NEGATIVE CONTROL — arm A's package + the arm-B candidate program → REFUSE

The pair attempts 1-4 actually deployed. The service's own journal line was

```
"registration": "failed", "error": {"code": 3,
 "message": "weight policy for 'output.weight' requires 259275168 bytes,
             reflected parameter has 492106752"}
```

Command (on strix-play, 2026-12-07):

```
$ cd /home/austinsr/apu-rebase-batch-20261206
$ python3 preflight.py --package /home/austinsr/models/Inkling-attnv2-pool64-bf \
      --program incoming/llm.rebase-fp8.honest.loom --no-hash --json /tmp/pf-armA.json
REFUSE: 171 incompatible parameter(s); first: weight policy for 'output.weight' requires 259275168 bytes, reflected parameter has 492106752
  - weight policy for 'output.weight' requires 259275168 bytes, reflected parameter has 492106752
  - weight policy for 'output.weight' requires 259275168 bytes, reflected parameter has 84934656
  - weight policy for 'blk.0.ffn_gate_inp.weight' requires 1179648 bytes, reflected parameter has 589824
  - weight policy for 'blk.1.ffn_gate_inp.weight' requires 1179648 bytes, reflected parameter has 589824
  - weight policy for 'blk.10.ffn_gate_inp.weight' requires 1179648 bytes, reflected parameter has 589824
  - weight policy for 'output.weight' requires 259275168 bytes, the program declares 84934656 (w_phead), 492106752 (weights) [head_weights.loom]
```

`rc=1`. The first line is the service's sentence, character for character — the check would have
refused the deploy in ~1 s instead of a restart plus a revert (the ~20 min cycle REPORT.md §5
records). The same verdict for the live deck's own card directory:

```
$ python3 preflight.py --package /home/austinsr/models/Inkling-attnv2-pool64 \
      --program incoming/llm.rebase-fp8.honest.loom --no-hash
REFUSE: 171 incompatible parameter(s); first: weight policy for 'output.weight' requires 259275168 bytes, reflected parameter has 492106752
```

`counts` from the JSON report: `d1_mismatch 170, d2_mismatch 1, unresolved 0`,
`program_parameters 791`, `package_program_parameters 791`,
`policy_documents {"head_weights.loom": 1, "weights.loom": 0}` — arm A's `weights.loom` is the
121-byte no-op policy (every tensor keeps its file bytes), `head_weights.loom` is the p40 head
policy that produced the 259,275,168 requirement, and the candidate's 170 differing extents are
exactly the tensors where the two weight families disagree (the q8 head and the f32-vs-f16 views
of `ffn_gate_inp`/`ffn_up`/`ffn_down` across the blocks).

## 2. POSITIVE CONTROL — the Swift package + the same candidate program → PASS

```
$ python3 preflight.py --package /home/austinsr/models/Inkling-2-Mini-Swift-loom \
      --program incoming/llm.rebase-fp8.honest.loom --no-hash
PASS: 791 program parameters match the package's declared weight policy (2 policy documents, 791 package program parameters)
```

`rc=0`, `counts {"d1_mismatch": 0, "d2_mismatch": 0, "unresolved": 0}`.

This is the proof of the diagnosis in amendment 3: the candidate program is written for the **Swift**
weight family, not arm A's. Independent corroboration from the pins, not from the parser —

```
a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5  ref/ref.llm.loom          (repo, ref/SOURCES.sha256)
a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5  Inkling-2-Mini-Swift-loom/program/llm.loom   (on the box)
```

i.e. the program the rebase lane started from (`ref.llm.loom`) **is** the Swift package's program,
and `d1_mismatch: 0` says the candidate declares the same 791 parameters at the same byte sizes.

## 3. arm B's staged package (the pair actually deployed)

Built by `window.py::build_package(CAND_SOURCE, CAND_PKG)` — a hardlink copy of the Swift package
with the program pair replaced by the candidate's `llm.loom` (c8ab834b…) and `storage.loom`
(5133094f…). Paths, file shas and the verdict live in
`results/<attempt>/package-preflight.json`; the file shas recorded there are the "sha256 of every
package file before deploying" that amendment 3 requires.
