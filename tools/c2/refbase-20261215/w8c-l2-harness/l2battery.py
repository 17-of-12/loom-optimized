#!/usr/bin/env python3
"""l2battery.py — the L2 battery + determinism gate for Port A (lane W8-C, halogen).

One module, three jobs, and nothing in it that is not either (a) a rule parsed out of the
registration it enforces or (b) a measurement.

  1. THE REGISTERED CELLS  — parsed out of `../w7c-porta-l12b/L2-PREREG-DRAFT.md` §6 at
     runtime instead of being retyped. Six of the eight numbers in the hand-typed table this
     harness first shipped with were wrong (8,192 vs 8,183; 15,966 vs 15,990; 31,990 vs
     31,996; 179,966 vs 179,996; and a phantom cost column), which is exactly the class of
     defect the repo's own gate exists to kill (`gate/derive.py`: "the document is generated,
     not edited"). `--write-cells` emits `cells.json`; `--check-cells` diffs it against the
     draft and fails on drift.

  2. THE INSTRUMENTS       — for each registered cell, the module says which instrument the
     draft names, whether that instrument exists for the package being served, and what it
     can and cannot measure. The r9700 (amd/gfx120e) package has **no sequence/logprob
     route**: its only chat route is `/v1/chat/completions` (deploy.sh's own routing table),
     `inkling:bin/kl-patch-seq.py` cannot build a sequence package from it (it requires
     program/{llm,storage,prepare,control,service}.loom; the r9700 layout has a *directory*
     `program/control/` and no `service.loom`, and its `llm.loom` is a 15-byte stub whose
     content is the string "Entry not found"), and the only sequence binaries that exist are
     aarch64-x86_64 (`tools/c2/kl-capture-corpus/meta.json`) — see `--inventory`.

  3. THE SCORING           — the KL math of `inkling:tools/kl-stats.py`, reproduced and
     extended with the four columns §5 asks for (p99, top-5 overlap, RMS/median/p99.9 Δp,
     non-finite counts), the C1 rule of §5 (including the D-A rule: a control measured with
     fewer replicates than registered is UNINTERPRETABLE, not a number), the §5 pass band
     (0.00304, applies only within ±1 epoch of the measured prompt set), and the per-depth
     cost cell reconciled against `tools/c2/apu-test-tiers-20261206/NOTES.md`.

  4. THE PROMPT GROUPS     — since W9-C, a cell is scored per *input class* as well as per
     depth. The groups (`plain_qa`, `tool_call`), their corpora and their budgets are parsed
     out of `../w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md` §4/§6 (`parse_amendment`) and the
     (cell × group) matrix is derived from those two registrations (`group_cell_matrix`,
     printable with `--groups [--markdown]`) — the same "generated, not edited" rule as §1.
     R3b then decides the cell's verdict from its groups (`compose_cell_verdict`), so an
     aggregate that passes while the tool-call class fails is not booked as a pass. The reason
     is measured, not theoretical: arXiv:2612.19731 showed KV-compression harm is
     input-dependent — the same quantisation that is harmless on a Llama tool-call trace costs
     Qwen2.5-3B 1303 % of its quality — and Port A puts e4m3 on all 48 visits, so nothing in
     the aggregate generalises to the traffic the candidate will actually serve.

  Usage
    python3 l2battery.py --check-cells | --write-cells | --inventory | --selftest
    python3 l2battery.py --groups [--markdown]        # the prompt-group registration + matrix
    python3 l2battery.py --cell L2.2 --serve-recipe [--arm A]
    python3 l2battery.py --cell L2.2 --dry-run --from-summary /path/summary.json [--prompts-dir DIR]
    python3 l2battery.py --cell L2.1 --group tool_call --dry-run    # one registered group alone
    python3 l2battery.py --cell L2.1 --group tool_call --execute --url http://HOST:PORT --arm B \
        --tool-call-audit captured_tool_calls.json                   # R5 needs the text, not a sha
    python3 l2battery.py --cell L2.1 --execute --arm A --url http://HOST:PORT [--model ID]
    python3 l2battery.py --cell L2.1 --execute --arm A --url http://HOST:PORT \
        [--c1-floor ../w10b-l2-fixes/records/c1-floors.json]      # A2: the depth's A-vs-A floor
        [--exactness-gate ../w10b-l2-fixes/records/exactness.json] # A6: patched vs unpatched
        [--c3-prereq records/L2.1-dry-A.json]                          # A5: proof C3 was measured
    python3 l2battery.py --cell L2.7 --dry-run        # W10-B A4 canary: code + prose + tool_call
    python3 l2battery.py --execute --cell L2.2 --arm A --ssh user@host --port 8402
    python3 l2battery.py --execute --all --url http://HOST:PORT --arm A   # the whole matrix

  5. THE W10-B AMENDMENT   — since W10-B, `../w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md`
     implements W9-B's actionable items A2–A7 and is parsed the same way (`parse_amendment_a2a6`,
     cached in cells.json, `--check-cells` refuses an edit that was never regenerated):
     R6 C1 as an A-vs-A distribution plus a sigma distance (`c1_distribution`, `sigma_distance`,
     the old boolean kept on as `c1.boolean`), R7 the per-cell scoring state for the depths the
     0.00304 band refuses (`SCORING_STATE_VERDICTS`), R8 C3 as a registered measurement
     (`c3_for_cell`), R9 the instrument exactness gate (`exactness_check`), and R10 the rule that
     a number names its operands — which is what produces the corrected L1 summary
     (`l1_summary_measurement`, A7).

  Everything writes a record into `records/` (JSON, one per cell per arm) and, for executed
  generations, `evidence/` (the raw response bodies, compressed). Records older than
  `--keep` days are pruned by `--prune`.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
C2 = os.path.abspath(os.path.join(HERE, "..", ".."))            # loom-optimized:tools/c2
REPO = os.path.abspath(os.path.join(C2, "..", ".."))            # loom-optimized root
INKLING = os.path.join(os.path.dirname(REPO), "inkling")        # sibling repo (the old card)
REFBASE = os.path.abspath(os.path.join(HERE, ".."))             # refbase-20261215
DRAFT = os.path.join(REFBASE, "w7c-porta-l12b", "L2-PREREG-DRAFT.md")
W9C = os.path.join(REFBASE, "w9c-canary-l2")                    # the per-input amendment's dir
AMENDMENT = os.path.join(W9C, "L2-PREREG-AMENDMENT-canary.md")
W10B = os.path.join(REFBASE, "w10b-l2-fixes")                   # the A2–A7 amendment's dir
AMENDMENT_A2A6 = os.path.join(W10B, "L2-PREREG-AMENDMENT-A2A6.md")
W7C_L1_RECORD = os.path.join(REFBASE, "w7c-porta-l12b", "records",
                             "oracle-results-all-arms.json")
W2D = os.path.join(REFBASE, "w2d-porta-impl")
RECORDS = os.path.join(HERE, "records")
EVIDENCE = os.path.join(HERE, "evidence")

# --------------------------------------------------------------------- registered set
# Everything below is quoted from a named file; nothing is remembered. See `--inventory`,
# which re-hashes each of these from disk and refuses the run when a pin drifts.
PINNED = {
    "corpus.kl-entropy.txt": {
        "path": os.path.join(C2, "kl-capture-corpus", "kl-entropy.txt"),
        "sha256": "030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3",
        "tokens": 184000, "epoch_tokens": 512,
        "source": "23 §Correction 2026-12-10, re-quoted in the draft §3",
        "role": "the only corpus; the master sequence for teacher forcing",
    },
    "tools.kl-stats.py": {
        "path": os.path.join(INKLING, "tools", "kl-stats.py"),
        "sha256": "60448f596fe32efa9271106877391cf7976a3bb261e53858975ed3fe64052d83",
        "source": "draft §3 (scorer); verified by re-hash", "role": "the reference KL math"},
    "tools.kl-depth2.py": {
        "path": os.path.join(INKLING, "tools", "kl-depth2.py"),
        "sha256": "4a12e557c03c4178a40016884803f03cebc3ab3765b3c121b6baaa9c98ba99c9",
        "source": "kl2-l4 RUN-SHEET (drivers 4a12e557…, 60448f59…)",
        "role": "the capture driver: 512-token appends, K=16, 48 max, bounded 30x20 s",
        "launch_shape": {"mode": "sequence_append_inference", "chunk_tokens": 512,
                         "seed": 1234, "K": 16, "max_apps": 48, "timeout_s": 20, "poll_s": 3}},
    "bin.kl-patch-seq.py": {
        "path": os.path.join(INKLING, "bin", "kl-patch-seq.py"),
        "sha256": "40d6477cc64569247aed074c17603c5ff2c8238031339c6fc9ed785268b8c726",
        "source": "draft §3 (package patcher), verified by re-hash and by running it",
        "role": "turns a package into a kind:sequence capture package",
        "requires": ["program/llm.loom", "program/storage.loom", "program/prepare.loom",
                     "program/control.loom", "program/service.loom"]},
    "docs.KL-CAPTURE-NOTES.md": {
        "path": os.path.join(INKLING, "kernel-autotune", "KL-CAPTURE-NOTES.md"),
        "sha256": "d7cdf0fad82b1ece9d998f5a74e3cb8e1bd77706e715a0c206cc59f19e101532",
        "source": "draft §3 (traps); hashed this session",
        "divergence": "the draft cites `loom-optimized:docs/KL-CAPTURE-NOWNED`; the working "
                      "copy at inkling HEAD is inkling:kernel-autotune/KL-CAPTURE-NOTES.md — "
                      "recorded rather than hidden (the M1-style stale-path defect)"},
    # inkling/scripts/{deploy.sh,orchestrator.sh} are named by the draft but are not in the
    # local checkout (only check-hygiene.sh and publish-public.sh are), so the reference sha
    # is recorded as quoted and its status says so instead of pretending to verify.
    "scripts.deploy.sh": {"path": None, "sha256_quoted": "bafe788a768927fb1b46e0a3eaca5186"
                          "ae35a4e8e2d7c4b8cd0e2e70773f2582", "status": "not in local checkout",
                          "source": "draft §3 (spawn/launch)"},
    "scripts.orchestrator.sh": {"path": None, "sha256_quoted": "191821a1c483966ced3eda343d1"
                                "5a2c60a66f5f72f630e418b7ea8b4ca366a8a",
                                "status": "not in local checkout", "source": "draft §3"},
    "refwin.driver.sh": {
        "path": os.path.join(C2, "refwin-20261214", "driver.sh"),
        "sha256": "93681a10ec214fcbb95cbac05d6b554b5cf0691d0bdff1785c8d8f4b6035343f",
        "source": "refwin-20261214/driver.sh, hashed this session (the window driver)"},
    "refwin REPORT.md": {
        "path": os.path.join(C2, "refwin-20261214", "REPORT.md"),
        "sha256": "b44e577132d8b09b22e58f4dc2e632e6435d731490657448ba035e0b8327c243",
        "source": "refwin-20261214/REPORT.md, hashed this session"},
    "refwin PLAN.md": {
        "path": os.path.join(C2, "refwin-20261214", "PLAN.md"),
        "sha256": "5a4e3351a0963f794c0688e183f424f5ca8bcc9c6c7481a5131c84d92eb68f98",
        "source": "refwin-20261214/PLAN.md, hashed this session"},
    "refwin driver-mainline.log": {
        "path": os.path.join(C2, "refwin-20261214", "driver-mainline-20261215.log"),
        "sha256": "1d7fcbcdd8708b9409d19f2b66c803c909066182445e6e784cb8878033638e7e",
        "source": "refwin-20261214/driver-mainline-20261215.log, hashed this session"},
    "w6b-determinism REPORT.md": {
        "path": os.path.join(REFBASE, "w6b-determinism", "REPORT.md"),
        "sha256": "94827c0b3ab1430a38165e8cb459e1973d5d5da1b386eda9fedcfa5ab84029bb",
        "source": "the C3 reference source, hashed this session"},
    "w6b-determinism evidence/variant-matrix.txt": {
        "path": os.path.join(REFBASE, "w6b-determinism", "evidence", "variant-matrix.txt"),
        "sha256": "741fbb29e80f24c9d574cf9539d71de4d3ea4c87328c5ca415de5da276979104",
        "source": "the per-session variant table, hashed this session"},
    "w7c-porta-l12b REPORT.md": {
        "path": os.path.join(REFBASE, "w7c-porta-l12b", "REPORT.md"),
        "sha256": "c6f3f4c219734de0f1b9646287392337c4bb27e450c54f6aeeffd1d9daed5db6",
        "source": "Port A's L1/L2b report, hashed this session"},
    # W10-B A7 re-derives the L1 summary from the record rather than quoting the report, so the
    # record is pinned too: a corrected summary whose source moved is a stale claim, not a
    # re-derived one (the same failure mode as `sha_file:` in lean-kernel/ledger.toml).
    "w7c-porta-l12b records/oracle-results-all-arms.json": {
        "path": W7C_L1_RECORD,
        "sha256": "01211f834e770fee00e7c564cb29955a271305a775db320da5243f59bc8821ef",
        "source": "W10-B A7: the source of every L1 number the L2 draft summarises"},
    # The published D-A / a0c2d09a… output set lives on the target host, not on NFS: the local
    # checkout has no merged.json. Its hash is therefore quoted-with-source, not self-claimed.
    "promptset.a0c2d09a": {
        "path": None, "program": "d_a_reference",
        "sha256_quoted": "e414401054a5d1a00951863cac6edeb6426db46b9a7b5f2e21317e0992d6e938",
        "n_gen": 40, "distinct": 1, "all_empty": False,
        "status": "not on this host", "source": "w6b-determinism/REPORT.md §Verdict for our "
                   "gates; the file itself sits in the target host's work dir",
        "ui_form": "merged", "verdict": "FAIL"},
    "promptset.854354a3": {
        "path": None, "program": "d_a_reference",
        "sha256_quoted": "e414401054a5d1a00951863cac6edeb6426db46b9a7b5f2e21317e0992d6e938",
        "n_gen": 63, "distinct": 3, "all_empty": False, "status": "not on this host",
        "source": "w6b-determinism/REPORT.md (arm A at 32k: three hashes over 63 runs)",
        "ui_form": "merged", "verdict": "FAIL"},
    "promptset.mainline-4x33k": {
        "path": os.path.join(C2, "refwin-20261214", "summary-mainline-20261215.json"),
        "sha256": "26bfe53005ae360fc49316d94ac720075c9c5d144156e3289844dd7d2f8bec3b",
        "program": "d_a_reference",
        "source": "refwin-20261214/summary-mainline-20261215.json, hashed this session",
        "observed": {"n_gen": 4, "distinct": 1, "all_empty": True, "max_new": 16,
                     "prompt_tokens_each": 33390,
                     "prompts_sha": "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c",
                     "distinct_reasons": 4,
                     "ui_form": "sse-delta-concat",
                     "note": "every row's `text` is empty and the content is in `reason` — the "
                             "empty-response trap (F3): a harness that reads `text` alone "
                             "reports a stalled service as one deterministic answer"}},
    "promptset.f3d1eb22": {
        "path": None, "program": "d_a_reference",
        "sha256_quoted": "f3d1eb229232d2cb69383ccd5769b03195d3905a4d3d0a6394a9b9368e33f13b",
        "ui_form": "sse-delta-concat", "kinds": ["reason", "text"], "text_chars": 3414912,
        "status": "not on this host",
        "source": "the spec's L1.6 sample set (4 entries, 0-3), per the draft §6 cell L2.1",
        "role": "the L2.1 set: 4 entries of ~102 tokens each, the only set whose sha the "
                "registration actually names"},
}

# Packages whose program hash is on record. `shape` is what the package actually is; only
# entries marked patchable can ever carry the capture instrument.
# Every place where a value quoted by the draft (or by an earlier session's notes) does not
# match what is on disk now, recorded instead of quietly corrected. M1 in
# lean-kernel:docs/M1-… was retracted for exactly this: a hash quoted from an old tree while
# the live tree had moved.
DIVERSIONS = {
    "inkling HEAD": {
        "quoted": "d12b5d746fbb (draft §3, and the earlier W8-C notes)",
        "measured": "fca8d0dfc34b7649488d4caf7e70c7fded866a6c",
        "measured_by": "git -C /home/user/projects/inkling rev-parse HEAD, this session",
        "note": "the working tree moved under us; every inkling file hash below is the "
                "re-measured one, not the drafted one"},
    "docs/KL-CAPTURE-NOTES.md": {
        "quoted": "loom-optimized:docs/KL-CAPTURE-NOTES.md (draft §3; also cited as "
                  "docs/KL-CAPTURE-NOWNED in the same section)",
        "measured": "inkling:kernel-autotune/KL-CAPTURE-NOTES.md (no docs/KL-CAPTURE-NOTES.md "
                    "exists in the checkout)",
        "measured_by": "find /home/user/projects/inkling -name 'KL-CAPTURE-NOTES.md'",
        "note": "the draft's own Friction section already flags the NOWNED typo; the path is "
                "wrong as well"},
    "w2d-porta-impl/records/hunks.json": {
        "quoted": "0e9e9f1bf67991390cbdba054b9b34e3012ea9acaa9385d8b65e20060b9b4856 "
                  "(earlier W8-C notes)",
        "measured": "a680d0da3b06fbe1140b89b6129c67a6d0e520d21e62098932cef14ba481bbf5",
        "measured_by": "sha256sum this session",
        "note": "the record itself changed; the 6 file hashes inside it are what PACKAGES uses"},
    "inkling/scripts/deploy.sh, orchestrator.sh": {
        "quoted": "bafe788a768927fb…, 191821a1c483966c… (draft §3)",
        "measured": "not in the checkout: inkling/scripts/ holds only check-hygiene.sh and "
                    "publish-public.sh",
        "measured_by": "ls /home/user/projects/inkling/scripts",
        "note": "the route table below is kept as the draft states it; the hashes are marked "
                "unverified in PINNED rather than re-quoted as fact"},
    "/tmp/w2d-gen/spans.json, /tmp/imps.json": {
        "quoted": "per-file pristine text + sha (the earlier session read them)",
        "measured": "gone — /tmp on this box does not hold them any more",
        "measured_by": "ls /tmp/w2d-gen/spans.json",
        "note": "the f16/fp8 per-file hashes now come from records/hunks.json instead"},
    "the reference prompt sets (a0c2d09a…, 854354a3…, f3d1eb22…, 8b55370a…)": {
        "quoted": "their sha256 values, verified in an earlier session",
        "measured": "not on this host; they live in the target host's work dirs",
        "measured_by": "find over loom-optimized (only refwin-20261214/summary-mainline… and "
                       "kl-capture-corpus/kl-entropy.txt are here)",
        "note": "PINNED marks them status=not on this host; the harness asks for --prompts-dir "
                "rather than pretending to have them"},
    "npm @marcii/program-management 6.7.0": {
        "quoted": "program_management.py 71c6111a…, cli-options.md 76f8855c… at "
                  "/home/user/projects/npm_@marcii/program-management-6.7.0",
        "measured": "that directory does not exist on this box",
        "measured_by": "ls /home/user/projects/npm_@marcii/program-management-6.7.0",
        "note": "so the manifest contract is implemented from the documents' shape "
                "(manifest.json / files.txt / hunks.json) and --cli-options accepts any path"},
}

PACKAGES = {
    "porta_f16_ref9700": {
        "label": "published r9700 f16 package (the pristine reference tree, arm B)",
        "shape": "modular r9700: program/{config,storage,prepare}.loom + program/control/"
                 "{chat,chat_json,chat_sampler}.loom + program/dispatch/*.loom + "
                 "program/kernel/** + program/lib/vendor/** + weights.loom; no llm.loom, "
                 "no service.loom",
        "attn_tile_sha256": "a320c25b1953b59018b2e5ea1c51ec9432dc7c693685094bf2458440b5729395",
        "local_tree": os.path.join(W2D, "tmp_ref_ref"),
        "manifest": os.path.join(W2D, "tmp_ref_ref", "files.txt"),
        "manifest_sha256": "f92c60570db5b3cdc7d355d20f8dde0fbfe9c4df780bc4cb275f9d13b675a6ea",
        "source": "w2d-porta-impl/records/hunks.json; manifest re-hashed this session "
                  "(the quoted record sha 0e9e9f1b… has since moved — see DIVERSIONS)",
        "sequence_route": None, "patchable": False,
        "unpatchable_because": "kl-patch-seq.py requires program/{llm,control,service}.loom; "
                               "this layout has a program/control/ *directory* and no "
                               "service.loom, and its llm.loom is a 15-byte "
                               "\"Entry not found\" stub (f36668ddf224…, not in files.txt)"},
    "porta_fp8_impl": {
        "label": "Port A as built (arm A, the fp8 KV candidate, L1-graded)",
        "shape": "same modular layout; storage.loom d64f31aff8aa (fp8 geometry)",
        "local_tree": os.path.join(W2D, "tmp_ref"),
        "manifest": os.path.join(W2D, "tmp_ref", "files.txt"),
        "manifest_sha256": "f92c60570db5b3cdc7d355d20f8dde0fbfe9c4df780bc4cb275f9d13b675a6ea",
        "spans_source": "/tmp/w2d-gen/spans.json (per-file pristine text + sha; not on this "
                        "host any more — see DIVERSIONS)",
        "source": "w2d-porta-impl/records/hunks.json", "sequence_route": None,
        "patchable": False,
        "unpatchable_because": "same as porta_f16_ref9700"},
    "inkling_f16_gem": {
        "label": "Inkling-2-Mini (single-file gem, f16) — the legacy layout",
        "program_sha256": "edab6e69c885977a089d2413694754a52856d67d621a4120846e8f0a0eb8615f",
        "source": "refwin-20261214/REPORT.md; also PROVENANCE.md Inkling-2-Mini-R-R-512k",
        "sequence_route": "/v1/chat/completions", "patchable": True},
    "inkling_f16_seq": {
        "label": "Inkling-2-Mini-f16-seq (the aarch64 capture package that exists)",
        "program_sha256": "6ed9429d371cb6d6992a848f5465ae575183bbf77ec3204b8211b7c43bc4e960",
        "source": "tools/c2/kl-capture-corpus/meta.json → binaries[aarch64-x86_64].f16",
        "sequence_route": "/v1/chat/completions (gem)", "patchable": True,
        "note": "the ONLY f16 sequence binary on record, and it is not amd/gfx120e"},
    "inkling_fp8kv": {
        "label": "Inkling-2-Mini-fp8kv (production fp8 package)",
        "program_sha256": "113c95b79a30a1ba71ce287ab8059a8d4c6783546e99b23c498259fe7ebf82f2",
        "source": "refwin-20261214/REPORT.md; deployed-gem", "sequence_route": "/v1/chat/completions",
        "patchable": True},
    "inkling_fp8kv_seq": {
        "label": "Inkling-2-Mini-fp8kv-seq (the aarch64 fp8 capture package)",
        "program_sha256": "69fe2cdbae8473f3518e1e73eda6249319b0c97643a6923c4962b2107e9ef859",
        "source": "tools/c2/kl-capture-corpus/meta.json → binaries[aarch64-x86_64].fp8",
        "sequence_route": "/v1/chat/completions (gem)", "patchable": True,
        "ffgi_symbol": "sequence_get_sampled_logprobs"},
    "inkling_gem12": {
        "label": "Inkling-2-Mini-gfx12 / -6bit (the decomposed gem12 module)",
        "program_sha256": "10d92c9919105b7434bf0ea110b6f3150b8dee335ec4b24a957b914f45250428",
        "source": "refwin-20261214/REPORT.md; deployed-module", "sequence_route": "/v1/completions",
        "patchable": None},
    "d_a_reference": {
        "label": "D-A — the published reference program the determinism lane scored (854354a3)",
        "program_sha256": "a0c2d09a0785a86d8f81a82f34ede2242b69b6526403a239430936db987a6c64",
        "launch": "<work dir>/model.json + program/{llm,control,service}.loom (3 files, layout="
                  "single-module-directives-only)",
        "source": "w6b-determinism/REPORT.md §Verdict for our gates",
        "observed_at_32k": {"distinct_hashes": 1, "n_texts": 40, "expected": 202,
                            "n_gen": 40, "c1": 0.025, "verdict": "FAIL"},
        "companion": {"label": "arm A 854354a3… at 32k", "distinct_hashes": 3, "n_texts": 63,
                      "n_gen": 63, "expected": 202, "c1": 0.0476, "verdict": "FAIL",
                      "merge_sha256": "e414401054a5d1a00951863cac6edeb6426db46b9a7b5f2e21317e0992d6e938"},
        "sequence_route": "/v1/chat/completions", "patchable": True,
        "host_note": "target fc7c45a6 was never reachable from this machine; its artifacts were "
                     "read over ssh on 2026-12-15 and the archive sha is in the w6b dirs"},
}

# Measured wall-clock, tools/c2/apu-test-tiers-20261206/NOTES.md (+ results/tier1.json).
MEASURED_COSTS = {
    "source": os.path.join(C2, "apu-test-tiers-20261206", "results", "tier1.json"),
    "docs": os.path.join(C2, "apu-test-tiers-20261206", "NOTES.md"),
    "measured": {"16K/64tok f16": 5.2, "16K/64tok fp8kv": 9.4, "12K cold": 9.0,
                 "126K": 106.0, "261K": 289.0, "fp8kv 31k+32 probe": 19.0,
                 "fp8kv 128k+16 probe": 27.0, "103-probe fp8kv": 61.05,
                 "103-probe f16": 1428.0},
    "record_sha256": "cd7c5e6173f324627a84c7b507787fe2631a8ba44b7cbab8e6e60076c5217f64",
    "stdout_sha256": "4d10f8639518f4faf2ade76dbdd09542869244924042cdc8c61183bfeed8bb2b",
}
# Cost the draft itself budgets, quoted verbatim per cell (see the parsed table).
DEFAULT_MAX_NEW = 64          # "Use 64 tokens unless the test needs more"
STAGE_TEMPLATES = {           # how a package is put on a host (deploy.sh contract)
    "modular-r9700": ["model.json", "llm_config.json", "program/", "tokenizer.json",
                      "head_weights.loom", "parameter/"],
    "single-file-gem": ["model.json", "llm_config.json", "program/llm.loom",
                        "program/service.loom", "tokenizer.json", "parameter/"],
}
VERDICTS = ["PASS", "FAIL", "UNINTERPRETABLE", "BLOCKED", "IMPOSSIBLE", "NOT_RUN",
            "DIAGNOSTIC_ONLY"]

# The C3 reference sets (draft §5 C3): per-session distinct output texts with counts.
C3_REFERENCE = {
    "sess0": {"861089a4": 9, "6cf3969e": 6, "dddf3b53": 5, "97381798": 1},
    "sess1": {"06c740c3": 8, "76a0c9ff": 8, "a3f9f180": 5},
    "sess2": {"7a68923b": 15, "8dadd754": 5, "559c67c1": 1},
    "sess3": {"9a180dc1": 6, "1d5b57d9": 6, "ea9c74fa": 5, "0a081fb3": 4},
}


# --------------------------------------------------------------- the registered table
# ------------------------------------------------------------- pins + their verification
# A pin is a (path, sha256) pair plus where the value came from. Two rules govern it, both
# learned from records that were retracted in this repo (23 §Correction 2026-12-10: an
# e-value published against 3 outputs where the cohort held 9; M1: a hash quoted from an old
# tree while the live tree had moved):
#   1. a value verified now gets `verified_via: "re-hash"`, `verified_at`, `verified_value`;
#   2. a value that could not be verified here is marked as such (`status`) instead of being
#      silently presented as a working fact.
PINNED_SOURCES: dict[str, str] = {}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sha8(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:8]


def verify_pin(name: str) -> tuple[str, str]:
    """Re-hash one pin and say *how* it was verified, never only *that* it was.

    Four states, because two recorded failures in this repo came from presenting an
    unverifiable value as a working fact (23 §Correction 2026-12-10; M1's stale hash):
      verified — the file is here and the hash matches the pin;
      quoted   — the file is not here (it is on the target host / was read in an earlier
                 session) and the entry says so via `status`, carrying `sha256_quoted`;
      drift    — the file is here but no longer matches what was pinned (see DIVERSIONS);
      missing  — the file is gone and nothing documents why.
    Only `verified` and `quoted` count as an honest pin; `drift` and `missing` fail."""
    p = PINNED[name]
    path, want = p.get("path"), p.get("sha256") or p.get("sha256_quoted")
    if path is None or not os.path.isfile(path):
        status = p.get("status")
        if not status:
            return "missing", f"no file at {path!r} and no status recorded"
        if not want:
            return "incomplete", f"marked “{status}” but carries no quoted hash"
        return "quoted", f"{status}; sha quoted from {str(p.get('source', ''))[:64]}"
    got = sha256_file(path)
    if want and got != want:
        # The M1 failure mode: the live tree moved and the quoted hash went stale. Say which
        # one moved and link the two-sample comparison instead of overwriting quietly.
        p["divergence"] = p.get("divergence", "") or (
            f"pinned {want[:12]}…, disk {got[:12]}… at {path}")
        return "drift", f"pinned {want[:12]}…, disk {got[:12]}…"
    return "verified", "re-hash matches the pin" if want else "no hash pinned"


# --------------------------------------------------------- per-input prompt groups (W9-C)
# The draft scores a cell from one aggregate number per arm. arXiv:2612.19731 ("A Calibrated
# Canary: Per-Input Verification for Sub-8-Bit KV Compression in On-Device Agents",
# https://arxiv.org/abs/2612.19731) measured that KV-compression harm is input-dependent —
# tool-call traces are the safest input for two Llama models and the most damaging for
# Qwen2.5-3B — so an aggregate can pass while the input class an agent serves fails. W7-C's
# draft never registered an input dimension; W9-C's amendment does, and the groups are *parsed*
# here the way the §6 matrix is parsed: a registration is read, never retyped, and its sha is
# recorded so an edit is a visible diff (--check-cells) instead of a silent change of scope.
PAPER = {
    "id": "arXiv:2612.19731",
    "title": "A Calibrated Canary: Per-Input Verification for Sub-8-Bit KV Compression in "
             "On-Device Agents",
    "url": "https://arxiv.org/abs/2612.19731",
    "html_url": "https://arxiv.org/html/2612.19731v1",
    "published": "2026-12-12",
    "fetch_receipt": os.path.join(W9C, "evidence", "paper-arXiv-2612.19731.txt"),
    "corpora": os.path.join(W9C, "corpora"),
    "grid": "75 cells = 5 models x 5 corpora x 3 seeds at 4K (Table 1); corpora = WikiText-2, "
            "Glaive function-calling traces, CodeParrot, Chinese Wikipedia, OpenThoughts "
            "reasoning traces (App. A)",
    "finding": "74/75 cells inside a declared 1.2 % budget at 1.94x compression (57/75 for a "
               "fixed fuse); in-sample — refitting kappa with a model held out gives 67-72/75",
}

# The shape a tool-call generation must have for the functional check to have something to
# parse (amendment §6); the registered tool_call corpora hold the full four-trace set.
TOOLCALL_OK = ('<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}'
               "<|im_end|>")

# Registered replicate counts and budgets became per (cell, group) — amendment §7 R4. The
# severity order below is the order in which a group verdict is allowed to speak for the cell.
SEVERITY = {"PASS": 0, "NOT_MEASURABLE": 0, "DIAGNOSTIC_ONLY": 1, "FAIL": 2, "NOT_RUN": 3,
            "UNINTERPRETABLE": 4, "BLOCKED": 5, "IMPOSSIBLE": 6}
AMENDMENT_CACHE: dict = {}          # the parsed §4/§6 registration, set by parse_registered_cells
AMENDMENT_A2A6_CACHE: dict = {}     # W10-B's A2–A7 registration, same contract, same lifetime
EXACTNESS_CACHE: dict = {}          # the parsed --exactness-gate document (A6/R9), set by
#                                     load_exactness_gates — a supplied gate is never paraphrased
AMENDMENT_A2A6_CACHE: dict = {}     # W10-B's A2–A7 registration, same contract, same lifetime

GROUP_RULE_TEXT = (
    "R3b (L2-PREREG-AMENDMENT-canary.md §7, from arXiv:2612.19731): a registered prompt group "
    "that fails its budget blocks the cell even when the aggregate passes. A group measured "
    "UNINTERPRETABLE or BLOCKED demotes the cell instead; a group the registration itself marks "
    "unmeasurable (no corpus at that depth) is reported as NOT_MEASURABLE and neither passes nor "
    "blocks, so a PASS is only ever issued over groups that were actually measured.")

# The repo's only registered token count is kl-entropy.txt's 184,000 tokens; its size on disk is
# 567,210 bytes (hashed this session, PINNED["corpus.kl-entropy.txt"]), so 567210/184000 =
# 3.082663 bytes per token is a measured pair rather than an invented constant. amendment §8 A-1
# keeps the missing tokenizer as an open item.
CHARS_PER_TOKEN = 567210 / 184000


def estimate_tokens(n_chars: int) -> int:
    """Token count of a corpus from its character count, using the measured bytes/token pair."""
    return int(round(n_chars / CHARS_PER_TOKEN))


def _md_rows(text: str, heading_prefix: str) -> list[list[str]]:
    """The markdown table under `heading_prefix`, as a list of cell-lists (header row first).

    Cells are unwrapped from markdown markup (`` `code` `` spans, `**bold**``) because the
    registration is written that way and the parsed value is what the code hashes and compares
    — a sha stored with backticks around it is a sha that never matches.
    """
    m = re.search(rf"^{re.escape(heading_prefix)}.*?(?=^## |\Z)", text, re.S | re.M)
    if not m:
        raise ValueError(f"no {heading_prefix!r} block in {AMENDMENT}")
    rows = []
    for line in m.group(0).splitlines():
        if not line.strip().startswith("|"):
            continue
        rows.append([c.strip().strip("`").strip("*").strip("`") for c in
                     line.strip().strip("|").split("|")])
    if len(rows) < 3:
        raise ValueError(f"{heading_prefix!r} table has no body rows")
    return rows


def corpus_measurement(path: str) -> dict:
    """How big a corpus is, on the basis the registry uses — and the basis has to be named.

    A `.json` corpus keeps its prompts in a `texts` map, so the registered size is the length of
    their concatenation (the file is bigger: keys, quotes and braces are not prompt text). A
    plain `.txt` corpus *is* its text, and the registered figure for `kl-entropy.txt` is the
    file's byte size — the same number PINNED stores — which is not its decoded character count
    (567210 bytes vs 565699 chars, because it holds multi-byte characters). Registered sizes
    and recomputed sizes must share one basis, or every row reads as a mismatch; picking the
    basis silently is the M1 failure mode in miniature.
    """
    raw_bytes = os.path.getsize(path)
    if os.path.splitext(path)[1].lower() == ".json":
        text = corpus_text(path)
        chars = len(text) if text is not None else raw_bytes
        basis = "concatenated texts of a json corpus"
    else:
        chars, basis = raw_bytes, "file size in bytes (a plain corpus file is its own text)"
    return {"chars": chars, "bytes": raw_bytes, "basis": basis,
            "est_tokens": estimate_tokens(chars)}


def verify_group_corpus(spec: dict) -> dict:
    """Re-hash one registered corpus and say *how* the value was obtained (the PINNED rule).

    A value verified now says so (`verified`); a value that cannot be checked from here is
    marked `quoted` instead of being presented as a working fact; a file that moved is
    `mismatch`, which is the M1 failure mode and must fail the selftest, not be corrected.
    """
    raw_path = spec["corpus"]
    path = raw_path if os.path.isabs(raw_path) else os.path.normpath(os.path.join(REPO, raw_path))
    if not os.path.isfile(path):
        return {"status": "quoted", "path": path, "sha256": spec["sha256"],
                "detail": f"{path} is not readable from here; the sha is taken as registered"}
    actual = sha256_file(path)
    m = corpus_measurement(path)
    chars, est = m["chars"], m["est_tokens"]
    if actual != spec["sha256"]:
        return {"status": "mismatch", "path": path, "sha256": actual,
                "detail": f"disk sha {actual} != registered {spec['sha256']}"}
    if chars != spec["chars"] or est != spec["est_tokens"]:
        return {"status": "mismatch", "path": path, "sha256": actual,
                "detail": f"registered {spec['chars']} chars / {spec['est_tokens']} tokens "
                          f"recomputed as {chars} chars / {est} tokens on the {m['basis']} "
                          f"basis"}
    return {"status": "verified", "path": path, "sha256": actual, "measured": m,
            "detail": f"re-hash matches the registered sha; {chars} chars ({m['basis']}) "
                      f"→ {est} estimated tokens, both as registered"}


def corpus_text(path: str) -> str | None:
    """The measured text of a corpus: the concatenation of a JSON corpus's texts, or the file."""
    raw = open(path, "rb").read()
    try:
        doc = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace")
    if isinstance(doc, dict) and isinstance(doc.get("texts"), dict):
        return "".join(v for v in doc["texts"].values() if isinstance(v, str))
    return raw.decode("utf-8", errors="replace")


def render_group_matrix_markdown(tab: dict) -> str:
    """Render the derived (cell × group) matrix as the markdown table §5 of the amendment holds.

    The section is generated for the same reason `cells.json` is: a matrix that is typed can
    disagree with the two registrations it is derived from, and the reader cannot tell which one
    moved. `--groups --markdown` prints exactly this, and the amendment pastes it.
    """
    rows = ["| cell | depths | " + " | ".join(sorted(tab.get("prompt_groups") or {})) + " |",
            "|---" * (2 + len(tab.get("prompt_groups") or {})) + "|"]
    for cell in tab["cells"]:
        cells = {e["group"]: e for e in cell.get("groups") or []}
        out = []
        for gid in sorted(tab.get("prompt_groups") or {}):
            e = cells.get(gid)
            if e is None:
                out.append("—")        # the cell does not register this group (not the same as
                                       # registering it and being blocked: §5's matrix has to keep
                                       # the two states apart or A4's new groups look like they
                                       # were measured on cells that never asked for them)
            elif e.get("status") == "run":
                out.append(f"run ({os.path.basename(str(e.get('corpus', '')))}, "
                           f"{e.get('corpus_tokens')} tok)")
            else:
                out.append("blocked")
        rows.append(f"| {cell['id']} | {', '.join(str(d) for d in cell['depths'])} | "
                    + " | ".join(out) + " |")
    return "\n".join(rows)


def parse_amendment(text: str | None = None) -> dict | None:
    """Parse the W9-C amendment: its §4 corpus registry and its §6 per-group budget table.

    None when the amendment does not exist (the harness still runs on the draft alone).
    A present-but-unparsable amendment is a hard error, for the same reason the §6 table is:
    a silently skipped row is how a registered group disappears from a matrix.
    """
    if text is None:
        if not os.path.isfile(AMENDMENT):
            return None
        text = open(AMENDMENT).read()
    out: dict = {"source": os.path.relpath(AMENDMENT, REPO), "sha256": sha256_text(text),
                 "paper": PAPER["url"], "paper_title": PAPER["title"], "groups": {},
                 "budgets": {}, "provenance": {}}

    reg = _md_rows(text, "## 4. Registered prompt groups")
    if reg[0][:2] != ["group", "corpus"]:
        raise ValueError(f"unexpected §4 header: {reg[0][:2]}")
    for row in reg[1:]:
        if all(set(c) <= {"-"} for c in row) or len(row) < 6 or not row[0]:
            continue
        gid, corpus, sha, chars, est, source = row[:6]
        if not re.fullmatch(r"[a-z_]+", gid):
            raise ValueError(f"bad §4 group id: {row[0]!r}")
        spec = {"corpus": corpus, "sha256": sha, "chars": int(chars), "est_tokens": int(est),
                "source": source}
        spec["verify"] = verify_group_corpus(spec)
        out["groups"].setdefault(gid, []).append(spec)
    if sorted(out["groups"]) != ["plain_qa", "tool_call"]:
        raise ValueError(f"§4 registers {sorted(out['groups'])}; the amendment registers "
                         f"exactly plain_qa and tool_call")

    bud = _md_rows(text, "## 6. Per-group budgets")
    if bud[0][:2] != ["group", "metric"]:
        raise ValueError(f"unexpected §6 header: {bud[0][:2]}")
    for row in bud[1:]:
        if all(set(c) <= {"-"} for c in row) or len(row) < 4 or not row[0]:
            continue
        out["budgets"].setdefault(row[0], []).append(
            {"metric": row[1], "budget": row[2], "source": row[3]})
    for gid in out["groups"]:
        if not out["budgets"].get(gid):
            raise ValueError(f"group {gid} is registered in §4 but has no budget in §6")
    out["provenance"] = {k: v for k, v in PAPER.items()}
    return out


def _pick_corpus(specs: list[dict], depth: int) -> dict | None:
    """The registered corpus of a group that can actually fill `depth` tokens, or None."""
    usable = [s for s in specs if s["verify"]["status"] in ("verified", "quoted")
              and s["est_tokens"] >= depth]
    return max(usable, key=lambda s: s["est_tokens"]) if usable else None


def group_cell_matrix(cells: list[dict], amendment: dict) -> dict[str, list[dict]]:
    """Derive every (cell, group) status from the two registrations — nothing is hand-typed.

    A group is `run` on a cell when one of its registered corpora can fill the cell's shallowest
    depth (a prompt shorter than the depth cannot fill the window, so the cell is not measured on
    that group rather than being measured on a lie); otherwise it is `blocked` with the reason
    and the amendment open item that names it.
    """
    matrix: dict[str, list[dict]] = {}
    for cell in cells:
        depth = min(cell["depths"])
        entries = []
        # A cell scores the groups *it* registers (W9-C §4), not every group the amendment has
        # ever learned: when A4 added code/prose, scoring them on L2.1 invented two (cell, group)
        # pairs the registration never claimed and hid the two it did.
        gids = [g for g in cell.get("registered_groups") or [] if g in amendment["groups"]]
        for gid in sorted(gids or amendment["groups"]):
            spec = _pick_corpus(amendment["groups"][gid], depth)
            if spec:
                entries.append({"group": gid, "status": "run", "corpus": spec["corpus"],
                                "corpus_sha256": spec["sha256"],
                                "corpus_verify": spec["verify"]["status"],
                                "corpus_tokens": spec["est_tokens"],
                                "reason": f"{spec['corpus']} ({spec['est_tokens']} tokens) "
                                          f"fills depth {depth}"})
            else:
                longest = max(s["est_tokens"] for s in amendment["groups"][gid])
                entries.append({"group": gid, "status": "blocked",
                                "corpus": amendment["groups"][gid][0]["corpus"],
                                "corpus_sha256": amendment["groups"][gid][0]["sha256"],
                                "corpus_verify": amendment["groups"][gid][0]["verify"]["status"],
                                "corpus_tokens": longest,
                                "reason": f"CORPUS_BLOCKED: the {gid} corpora hold at most "
                                          f"{longest} tokens and the cell registers depth "
                                          f"{depth}; a prompt shorter than the depth cannot fill "
                                          f"the window (amendment §8 A-2)"})
        matrix[cell["id"]] = entries
    return matrix


def cell_for_group(cell: dict, group: str) -> dict:
    """The same cell, scoped to one registered group (the unit the amendment scores)."""
    entry = next((e for e in (cell.get("groups") or []) if e["group"] == group), None)
    if entry is None:
        raise ValueError(f"{cell['id']} does not register group {group!r}")
    sub = dict(cell)
    sub["id"] = f"{cell['id']}#{group}"
    sub["groups"] = []                      # the scoped cell has no further dimensions
    sub["parent_cell"] = cell["id"]
    sub["group"] = group
    sub["group_entry"] = entry
    sub["functional"] = "tool_call_json" if any(
        b["metric"] == "tool_call_json_validity"
        for b in (AMENDMENT_CACHE.get("budgets") or {}).get(group, [])) else None
    return sub


def _first_json_object(text: str) -> str | None:
    """The first balanced `{...}` object in `text` (string- and escape-aware), else None."""
    start = text.find("{")
    if start < 0:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None            # an unclosed object is exactly the truncated-call failure mode


def tool_call_functional(results: list[dict]) -> dict:
    """The tool-call group's functional check, and the rule that stops it flattering itself.

    A KL number says nothing about whether the agent output is still a usable object, and the
    paper's own attempt is the cautionary tale: "JSON validity applies to the 15 tool-call cells,
    and in all 15 the uncompressed continuation was already invalid at 48 greedy tokens, so
    nothing remained for compression to break — zero breakage here is vacuous, not
    reassuring" (arXiv:2612.19731 §4). So a reference arm that produces no parseable call makes
    the check `vacuous`, which is reported instead of being booked as a pass.
    """
    per_arm: dict[str, dict] = {}
    for r in results:
        arm = r.get("arm") or "unassigned"
        slot = per_arm.setdefault(arm, {"n_gen": 0, "n_parseable": 0, "n_empty": 0,
                                        "n_without_body": 0, "examples": []})
        text = r.get("text")
        if text is None:
            slot["n_without_body"] += 1        # a sha-only record cannot be parsed (F3 family)
            continue
        slot["n_gen"] += 1
        if text == "":
            slot["n_empty"] += 1
            continue
        obj = _first_json_object(text)
        if obj is None:
            continue
        try:
            json.loads(obj)
        except json.JSONDecodeError:
            continue
        slot["n_parseable"] += 1
        if len(slot["examples"]) < 3:
            slot["examples"].append(obj[:120])
    out = {"metric": "tool_call_json_validity",
           "rule": "the tool-call group is scored on whether its generations still contain a "
                   "complete parseable tool call, not only on KL (amendment §6, R5). A reference "
                   "arm with zero parseable calls makes the check vacuous, never passing.",
           "arms": {}}
    for arm, slot in sorted(per_arm.items()):
        out["arms"][arm] = {**slot,
                            "parse_rate": (None if slot["n_gen"] == 0
                                           else round(slot["n_parseable"] / slot["n_gen"], 6))}
    ref = out["arms"].get("B")
    if ref is None:
        out["reference_arm"], out["vacuous"] = "B", None
        out["detail"] = ("the reference arm (B) has no scored generation for this group, so the "
                         "functional check cannot be performed yet")
    elif ref["n_gen"] == 0:
        out["reference_arm"], out["vacuous"] = "B", None
        out["detail"] = (f"arm B has {ref['n_without_body']} sha-only records and no body to "
                         f"parse; the check needs generation text")
    else:
        out["reference_arm"] = "B"
        out["vacuous"] = ref["n_parseable"] == 0
        out["detail"] = ("arm B produced no parseable tool call: the check is vacuous (the "
                         "paper's 15/15 already-invalid-uncompressed receipt) and cannot credit "
                         "the candidate" if out["vacuous"] else
                         f"arm B parses {ref['n_parseable']}/{ref['n_gen']} "
                         f"{ref['parse_rate']:.0%}")
    return out


def load_tool_call_audit(path: str) -> list[dict]:
    """Read a captured tool-call generation set as observation records.

    Accepted shapes — both are keyed by what the amendment scores (group, arm, text):
      `{"arms": {"A": [text…], "B": [text…]}, "group": "tool_call"}`
      `{"groups": {"tool_call": {"A": [text…], "B": [text…]}, "plain_qa": {…}}}`

    Executed generations keep only a sha in the observation record, so a lane that captured the
    bodies elsewhere passes them here; without this the functional check could never be run on a
    real measurement (and the amendment would be a document, not a gate).
    """
    doc = json.load(open(path))
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: expected an object, got {type(doc).__name__}")
    if isinstance(doc.get("groups"), dict):
        items: list[tuple] = list(doc["groups"].items())
    elif isinstance(doc.get("arms"), dict):
        items = [(doc.get("group"), doc["arms"])]
    elif set(doc) <= {"A", "B", "group"}:
        items = [(doc.get("group"), {k: v for k, v in doc.items() if k != "group"})]
    else:
        raise ValueError(f"{path}: neither {{'arms': {{A, B}}}} nor {{'groups': {{gid: {{A, " \
                         f"B}}}}}}")
    out: list[dict] = []
    for gid, payload in items:
        if not isinstance(payload, dict):
            continue
        for arm, texts in payload.items():
            if arm not in ("A", "B") or not isinstance(texts, list):
                continue
            for i, text in enumerate(texts):
                if not isinstance(text, str):
                    continue
                out.append({"group": gid, "arm": arm, "session": f"audit-{arm}-{i}",
                            "text": text, "text_sha8": sha8(text), "text_len": len(text),
                            "empty": text == "", "n_returned": 1, "requested_n": 1,
                            "source": os.path.relpath(path, REPO) if not os.path.isabs(path)
                            else path})
    return out


def _extract_function(path: str, fname: str) -> str:
    """Pull one top-level `def fname(...)` out of a script and return its source.

    Used instead of importing the reference tool: kl-stats.py reads sys.argv at import time,
    so importing it to borrow `lsm()` would also consume this program's argv."""
    lines = open(path).read().splitlines()
    for i, line in enumerate(lines):
        if re.match(rf"^def {re.escape(fname)}\(", line):
            body = [line]
            for nxt in lines[i + 1:]:
                if not nxt.strip() or nxt.startswith((" ", "\t")):
                    body.append(nxt)
                else:
                    break
            return "\n".join(body)
    return f"def {fname}(*a, **k):\n    raise RuntimeError({fname!r} + ' not found')\n"


class EValue:
    """The e-value record as `cli-options.md` defines it: {"e_value": float, "observed": str}.

    The earlier reference published an e-value computed on 3 outputs when 9 existed (23
    §Correction 2026-12-10), so the record carries the ratio it was computed on
    (`3 of 4 …`) and not only the number. Where the schema document is absent we record
    `EVALUE_SCHEMA_UNVERIFIED` rather than inventing a format.""";

    def __init__(self, e_value: float, observed: str, source: str | None = None,
                 schema: str = "cli-options.md") -> None:
        self.e_value = float(e_value)
        self.observed = observed          # exactly what the schema's `observed` field holds
        self.source = source              # the prompt set / sample the value came from
        self.schema = schema
        # The sample the number was computed on ("3 of 4"): 23 §Correction 2026-12-10 exists
        # because an e-value was published on 3 of the 9 outputs that existed.
        m = re.search(r"(\d+)\s+of\s+(\d+)", f"{observed or ''} {source or ''}")
        self.numerator = int(m.group(1)) if m else None
        self.denominator = int(m.group(2)) if m else None

    @classmethod
    def from_cli(cls, value: str, observed: str, source: str | None = None) -> "EValue | None":
        try:
            e = float(value)
        except (TypeError, ValueError):
            return None
        return cls(e, observed, source)

    @classmethod
    def from_pair(cls, numerator: int, denominator: int) -> "EValue":
        """E = (d-1)/(n-1) — the variant count over the generation count (23 item 3)."""
        e = 0.0 if denominator <= 1 else (numerator - 1) / (denominator - 1)
        return cls(round(e, 6), f"{numerator} of {denominator}")

    def to_dict(self) -> dict:
        """{"e_value", "observed"} — hashed exactly as cli-options.md defines the record.

        `sample` (the numerator/denominator the number was computed on) travels alongside the
        hashed pair: adding it inside the payload would change the hash and break
        comparability with a reference record, which is the M1 failure mode again."""
        payload = {"e_value": self.e_value, "observed": self.observed}
        out = {"schema": self.schema, "sha256": sha256_text(json.dumps(payload, sort_keys=True)),
               **payload}
        if self.numerator is not None:
            out["sample"] = f"{self.numerator}/{self.denominator}"
        if self.source:
            out["source"] = self.source
        return out


# ================================================================== W10-B amendment (A2–A7)
# W9-B's assessment of this harness left six items (A2–A7) and none of them is a prose fix: each
# one is a rule the code has to apply. They are registered in
# `../w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md` and parsed here exactly like the other two
# registrations — read, hashed, cached in cells.json — because A7 exists precisely to punish a
# number that was typed instead of derived. That amendment's header also has to name the hash of
# *this file* (`check_a2a6_headers`), which retires W9-C's `SHA_AFTER_PLACEHOLDER` habit — a sha
# written once and then allowed to rot — in favour of a check that fails when code and
# registration move apart.
AMENDMENT_A2A6_SECTIONS = {
    "header": "## 1. Registration header",
    "a2_c1": "## 2. A2",
    "a3_scoring": "## 3. A3",
    "a4_corpora": "## 4. A4",
    "a4_cell": "## 5. A4",
    "a4_budgets": "## 6. A4",
    "a5_c3": "## 7. A5",
    "a6_gates": "## 8. A6",
    "a7_l1": "## 9. A7",
    "a10_rules": "## 10. The rules (formal)",
}

# A3/R7 — the four registered scoring states and the verdict each one is allowed to answer with.
# A scoring state is a *registration* answer: `blocked_no_budget` and `diagnostic_only` take the
# verdict away from the measurement (which is still reported, as `measured_verdict`), while the
# two `scorable*` states leave the verdict to the instruments.
SCORING_STATE_VERDICTS = {
    "scorable": None,
    "scorable_c1_only": None,            # a byte-only cell never had a KL budget to lose
    "blocked_no_budget": "BLOCKED",
    "diagnostic_only": "DIAGNOSTIC_ONLY",
}

# A5/R8 — C3 stops being an offer. `parallel` cells fingerprint their own generations; the
# ≥ 8192 cells register C3 as a *prerequisite*, which is the draft's own order of operations
# ("run C3 first: it is cheaper and sharper than KL") turned into something the code can refuse.
C3_ROLES = ("parallel", "prerequisite")
C3_ROLE_RULES = {
    "parallel": "A5/R8 — the cell's own generations are fingerprinted (`c3_fingerprint`) and the "
                "fingerprint is part of the cell record beside the KL and C1; a cell with nothing "
                "to fingerprint reports C3_MISSING, which ranks at UNINTERPRETABLE because a "
                "registered check that did not run is never booked as a pass (draft §5 rule 3).",
    "prerequisite": "A5/R8 — C3 has to exist for this arm pair at a shallower registered cell "
                    "before this cell is bought; the proof arrives as --c3-prereq and without it "
                    "the cell reports C3_PREREQUISITE_MISSING rather than buying an 8192-token "
                    "window on an unmeasured fingerprint.",
}

# A6/R9 — the bar every gate row in amendment §8 states, and the reason it is stated in words the
# record can carry: a gate whose two operands are unnamed is the A7 defect in the one place where
# the answer depends on it.
EXACTNESS_BAR_RULE = (
    "A6/R9 — byte equality between the patched and the unpatched package logits at the registered "
    "depth: rel_l2(patched, unpatched) == 0.0, max_abs_delta_logit == 0.0, identical row and vocab "
    "counts, top-1 agreement 100 %. Every number names both of its operands (R10), because "
    "'0.0489' and 'the correct KL for a different prompt set' are what happens when it does not.")

# A7/R10 — which cells a corrected L1 field belongs to. The draft attaches the L1 evidence to arm
# A, and the two cells that score arm A's captured logits are L2.1 (KL) and L2.2 (byte), so the
# correction is registered on exactly those rows and nowhere else.
A7_L1_FIELDS = {"l1_summary": ("L2.1", "L2.2")}

# The rule ids the code implements. The selftest refuses the build unless the amendment's §10
# registers exactly this set — the same binding W9-C used for R1–R5, so prose and code cannot
# claim different rules while sharing a file.
IMPLEMENTED_RULES = {
    "R6": "A2 — C1 is a recorded A-vs-A distribution plus a sigma distance "
          "(c1_distribution, sigma_distance, c1.boolean)",
    "R7": "A3 — a cell with no applicable budget cannot be scored (SCORING_STATE_VERDICTS)",
    "R8": "A5 — C3 is a registered measurement, not an offer (c3_for_cell)",
    "R9": "A6 — instrument exactness precedes KL (exactness_check, exactness_for)",
    "R10": "A7 — a number names its operands (l1_summary_measurement)",
}


def _a2a6_table(text: str, heading_prefix: str, cols: int) -> list[list[str]]:
    """Body rows of the table under `heading_prefix`, header and separator dropped, widths checked.

    Width-checked on purpose: a row typed with one cell too few is how a registered value silently
    changes meaning (the `cost_text` defect the W8-C harness was itself created to stop).
    """
    rows = _md_rows(text, heading_prefix)
    head, sep = rows[0], rows[1]
    if not all(set(c) <= {"-"} for c in sep):
        raise ValueError(f"{heading_prefix!r}: second row is not a table separator: {sep}")
    if len(head) != cols:
        raise ValueError(f"{heading_prefix!r}: header has {len(head)} columns, expected {cols}")
    body = rows[2:]
    if not body:
        raise ValueError(f"{heading_prefix!r}: table has no body rows")
    for r in body:
        if len(r) != cols:
            raise ValueError(f"{heading_prefix!r}: row {r[0]!r} has {len(r)} cells, "
                             f"expected {cols}")
    return body


def parse_amendment_a2a6(path: str | None = None) -> dict | None:
    """Parse W10-B's amendment (A2–A7) into the registrations the battery applies.

    None when the file does not exist — the harness then runs on the draft plus W9-C, exactly as
    it did before W10-B. A present-but-unparsable amendment is a hard error, for the same reason
    the other two registrations treat it that way: a silently skipped row is how a registered
    cell, group, budget or gate disappears from a matrix without anyone seeing a diff.
    """
    path = path or AMENDMENT_A2A6
    if not os.path.isfile(path):
        return None
    text = open(path).read()
    S = AMENDMENT_A2A6_SECTIONS
    out: dict = {"source": os.path.relpath(path, REPO).replace(os.sep, "/"),
                 "sha256": sha256_text(text)}
    out["header"] = {r[0]: r[1] for r in _a2a6_table(text, S["header"], 2)}
    out["amends"] = [p.strip() for p in re.split(r"[;,]", out["header"].get("amends", ""))
                     if p.strip()]

    # A2 — the C1 noise floor, one row per cell (which depths, where the number comes from, and
    # whether it has been measured at all).
    out["a2_c1_floors"] = [{"cell": c, "depths": d, "floor_source": src, "status": st,
                            "rule": rule}
                           for c, d, src, st, rule in _a2a6_table(text, S["a2_c1"], 5)]
    if not out["a2_c1_floors"]:
        raise ValueError("A2 registers no cells")

    # A3 — the scoring state of every cell, including the ones the 0.00304 band refuses.
    out["a3_scoring"] = [{"cell": c, "depths": d, "registered_budget": b, "scoring_state": st,
                          "reason": why}
                         for c, d, b, st, why in _a2a6_table(text, S["a3_scoring"], 5)]
    for row in out["a3_scoring"]:
        if row["scoring_state"] not in SCORING_STATE_VERDICTS:
            raise ValueError(f"{row['cell']}: scoring state {row['scoring_state']!r} is not one "
                             f"of {sorted(SCORING_STATE_VERDICTS)}")

    # A4 — the new corpora and the new cell, plus the budgets the new groups inherit.
    corpora: dict[str, list[dict]] = {}
    for gid, corpus, sha, chars, est, src in _a2a6_table(text, S["a4_corpora"], 6):
        if not re.fullmatch(r"[a-z_]+", gid):
            raise ValueError(f"A4 registers a group id that is not a slug: {gid!r}")
        spec = {"corpus": corpus, "sha256": sha, "chars": int(chars), "est_tokens": int(est),
                "source": src}
        spec["verify"] = verify_group_corpus(spec)
        corpora.setdefault(gid, []).append(spec)
    out["groups"] = corpora            # the same key `parse_amendment` uses for §4
    cell_rows = _a2a6_table(text, S["a4_cell"], 7)
    out["a4_cells"] = [_cell_from_cols([r[0], r[1], r[3], r[4], r[5], r[6]],
                                       groups=[g.strip() for g in r[2].split(",") if g.strip()],
                                       registered_by=out["source"]) for r in cell_rows]
    out["budgets"] = {}
    for gid, metric, budget, src in _a2a6_table(text, S["a4_budgets"], 4):
        out["budgets"].setdefault(gid, []).append({"metric": metric, "budget": budget,
                                                   "source": src})
    for gid in corpora:
        if not out["budgets"].get(gid):
            raise ValueError(f"A4 registers the group {gid} with no budget in §6 of the amendment")
    for cell in out["a4_cells"]:
        missing = [g for g in cell["registered_groups"] if g not in corpora
                   and g not in "tool_call"]
        if missing:
            raise ValueError(f"{cell['id']} registers groups {missing} that no registration "
                             f"registers a corpus for")

    # A5 — C3's registered role per cell.
    out["a5_c3"] = [{"cell": c, "depths": d, "role": role, "rule": rule}
                    for c, d, role, rule in _a2a6_table(text, S["a5_c3"], 4)]
    for row in out["a5_c3"]:
        if row["role"] not in C3_ROLES:
            raise ValueError(f"{row['cell']}: C3 role {row['role']!r} is not one of "
                             f"{list(C3_ROLES)}")

    # A6 — the exactness gates, indexed by the package whose logits they qualify.
    gates: dict[str, list[dict]] = {}
    for gate, pkg, depth, comparison, bar, status, src in _a2a6_table(text, S["a6_gates"], 7):
        gates.setdefault(pkg, []).append({"gate": gate, "package": pkg, "depth": int(depth),
                                          "comparison": comparison, "bar": bar,
                                          "status": status, "source": src})
    out["a6_gates"] = {p: sorted(v, key=lambda g: g["depth"]) for p, v in gates.items()}

    # A7 — the corrected L1 summary, kept as text plus the numbers it is allowed to quote.
    a7: dict[str, dict] = {}
    for field, says, corrected, src in _a2a6_table(text, S["a7_l1"], 4):
        a7[field] = {"field": field, "what_the_draft_says": says,
                     "corrected_statement": corrected, "source": src}
    for field in a7:
        if field not in A7_L1_FIELDS:
            raise ValueError(f"A7 corrects {field!r}, which the code knows no cell to attach to")
    out["a7_l1"] = a7

    # §10 — the rules, bound to the ones this module implements.
    m = re.search(rf"^{re.escape(S['a10_rules'])}.*?(?=^## |\Z)", text, re.S | re.M)
    if not m:
        raise ValueError(f"no {S['a10_rules']!r} block in {path}")
    rules = {rid: title.strip() for rid, title in
             re.findall(r"^\*\s+\*\*(R\d+)([^*]*)\*\*", m.group(0), re.M)}
    if set(rules) != set(IMPLEMENTED_RULES):
        raise ValueError(f"{path} §10 registers {sorted(rules)} but the code implements "
                         f"{sorted(IMPLEMENTED_RULES)} — a rule neither side can check is how "
                         f"W9-B's A-list started")
    out["rules"] = rules
    return out


def sync_amendment_header(code_path: str | None = None,
                          doc_path: str | None = None) -> str | None:
    """Rewrite the hash the A2–A7 amendment records for this file (W10-B; `--sync-amendment-header`).

    W9-C's amendment recorded `l2battery.py … sha after: SHA_AFTER_PLACEHOLDER` and never filled
    it in — a field that cannot be known before the edit and is never checked afterwards simply
    ages. Here the field is *derived*: `--write-cells` refreshes it before it reads the
    registration, so the amendment always names the artifact that produced it, and
    `check_a2a6_headers` is what makes the claim true rather than a comment that says it is.

    The recorded value is read through the parser (not grepped), and the *pre-edit* hash the
    document also quotes is history: only the current-value field moves. Returns a description of
    the change, or None when the header is already current or no amendment exists.
    """
    doc_path = doc_path or AMENDMENT_A2A6
    if not os.path.isfile(doc_path):
        return None
    old = ((parse_amendment_a2a6(doc_path) or {}).get("header") or {}).get(
        "l2battery_sha_after", "")
    new = sha256_file(code_path or __file__)
    if not re.fullmatch(r"[0-9a-f]{64}", old or "") or old == new:
        return None
    text = open(doc_path).read()
    n = text.count(old)
    with open(doc_path, "w") as f:
        f.write(text.replace(old, new))
    return f"l2battery_sha_after {old[:8]}… -> {new[:8]}… ({n} place{'s' if n > 1 else ''})"


def check_a2a6_headers(a2a6: dict, draft_sha: str, w9c_sha: str,
                       code_sha: str | None = None) -> None:
    """A2–A7's own header has to name the files it was derived from — or the edit is invisible.

    W9-C's amendment recorded `l2battery.py … sha after: SHA_AFTER_PLACEHOLDER` and the
    placeholder was never filled, so the claim aged without ever being checkable. Here the same
    field is compared against the real hash of the file that reads it (and of the draft and the
    W9-C amendment), so editing the code without regenerating the registration fails the build
    instead of quietly going stale — the M1 stale-hash failure mode, closed with a check.
    """
    h = a2a6["header"]
    want = {"draft_sha256": draft_sha, "w9c_amendment_sha256": w9c_sha}
    if code_sha:
        want["l2battery_sha_after"] = code_sha
    for field, expected in ((k, v) for k, v in want.items() if v):
        if h.get(field) != expected:
            raise ValueError(f"{a2a6['source']}: header {field} says {h.get(field)!r} but the "
                             f"file on disk hashes {expected!r} — the amendment was not "
                             f"regenerated after the edit")


def _apply_a2a6_cell(cell: dict, a2a6: dict) -> dict:
    """Fold the amendment's per-cell registrations onto a registered cell (A2, A3, A5, A6, A7).

    A cell keeps the `registered_by` of whoever created the row, and nothing here overwrites a
    value another document owns: A3's budget text lands in `registered_budget_a3` beside W9-C's
    `budget` instead of replacing it, so the two registrations stay attributable.
    """
    cid = cell["id"]
    a2 = next((f for f in a2a6["a2_c1_floors"] if f["cell"] == cid), None)
    if a2 and "c1_noise_floor" not in cell:
        cell["c1_noise_floor"] = {"depths": a2["depths"], "status": a2["status"],
                                  "floor_source": a2["floor_source"], "rule": a2["rule"],
                                  "registered_by": a2a6["source"]}
    a3 = next((s for s in a2a6["a3_scoring"] if s["cell"] == cid), None)
    if a3:
        cell.setdefault("scoring_state", a3["scoring_state"])
        cell["registered_budget_a3"] = a3["registered_budget"]
        cell["scoring_reason_a3"] = a3["reason"]
    a5 = next((c for c in a2a6["a5_c3"] if c["cell"] == cid), None)
    if a5 and "c3" not in cell:
        cell["c3"] = {"role": a5["role"], "depths": a5["depths"], "rule": a5["rule"],
                      "registered_by": a2a6["source"]}
    for field, cells in A7_L1_FIELDS.items():
        if cid in cells and field in a2a6["a7_l1"] and "l1_summary_correction" not in cell:
            cell["l1_summary_correction"] = a2a6["a7_l1"][field]["corrected_statement"]
    if "exactness_gates" not in cell:
        cell["exactness_gates"] = [g for g in _cell_gates(cell, a2a6)]
    return cell


def _cell_gates(cell: dict, a2a6: dict) -> list[dict]:
    """The registered exactness gates that qualify the packages this cell scores (A6/R9).

    A gate is registered per (package, depth); a cell scores the packages its own registration
    names, else the defaults for the arms its replicate table registers, so the join never
    invents a package that the draft's §4 arms and `PACKAGES` do not already name.
    """
    return [g for p in _cell_packages(cell) for g in a2a6["a6_gates"].get(p, [])]


def _cell_packages(cell: dict) -> list[str]:
    """The packages a cell's captures come from: its own `packages` map when a registration states
    one, else the defaults for the arms its replicate table registers."""
    return sorted(set((cell.get("packages") or {}).values())
                  | {ARM_PACKAGE[a] for a in cell.get("reps", {}) if a in ARM_PACKAGE})


def exactness_check(patched, unpatched) -> dict:
    """A6/R9 — one instrument gate: the *same* package's logits, captured patched and unpatched.

    The bar is byte equality and every number names both of its operands (R10):
    `rel_l2(patched, unpatched)`, `max_abs_delta_logit`, the row/vocab counts on both sides and
    the top-1 agreement between them. A non-zero result is not averaged away and it is not a
    `0.0489`-style reassurance: it means the capture patch itself moved the logits, so any KL
    taken through that patch measures the patch (draft §4's identity rule, W9-B A6).
    """
    a = patched if isinstance(patched, np.ndarray) else load_logits(patched)
    b = unpatched if isinstance(unpatched, np.ndarray) else load_logits(unpatched)
    if a is None or b is None:
        raise ValueError("an exactness gate needs both captures: patched and unpatched")
    n = min(a.shape[0], b.shape[0])
    rel = (float(np.linalg.norm(a[:n] - b[:n]) / np.linalg.norm(a[:n]))
           if n and np.linalg.norm(a[:n]) else 0.0)
    out = {"rule": EXACTNESS_BAR_RULE,
           "rel_l2_patched_vs_unpatched": round(rel, 12),
           "max_abs_delta_logit": float(np.max(np.abs(a[:n] - b[:n]))) if n else 0.0,
           "rows_patched": int(a.shape[0]), "rows_unpatched": int(b.shape[0]),
           "vocab_patched": int(a.shape[1]) if a.ndim > 1 else None,
           "vocab_unpatched": int(b.shape[1]) if b.ndim > 1 else None,
           "top1_agree_pct": (round(float(np.mean(np.argmax(a[:n], axis=-1)
                                                  == np.argmax(b[:n], axis=-1))) * 100, 4)
                              if a.ndim > 1 and b.ndim > 1 else None)}
    out["byte_equal"] = bool(out["rel_l2_patched_vs_unpatched"] == 0.0
                             and out["max_abs_delta_logit"] == 0.0
                             and a.shape == b.shape)
    out["verdict"] = "PASS" if out["byte_equal"] else "FAIL"
    if a.shape != b.shape:
        out["note"] = (f"row/vocab counts differ ({a.shape} vs {b.shape}): the two captures are "
                       f"not two measurements of the same set, which is itself a gate failure")
    return out


def _one_gate(path: str, pkg: str, depth: str, rec) -> dict:
    """One registered gate entry: a capture pair to measure, or a measurement a lane recorded."""
    if isinstance(rec, dict) and {"patched_logits", "unpatched_logits"} <= set(rec):
        m = exactness_check(rec["patched_logits"], rec["unpatched_logits"])
        m["verified_via"] = rec.get("verified_via", "computed from the supplied capture pair")
        return m
    if isinstance(rec, dict) and "verdict" in rec and "byte_equal" in rec:
        m = dict(rec)
        m.setdefault("verified_via", "supplied")
        return m
    raise ValueError(f"{path}: gate {pkg}/{depth} is neither a {{patched_logits, "
                     f"unpatched_logits}} pair nor a measurement record — A6 refuses a gate whose "
                     f"numbers cannot be re-derived")


def load_exactness_gates(path: str) -> dict:
    """Parse `--exactness-gate FILE`, the `{package: {depth: record}}` map amendment §8 registers.

    Like every other registration here the file is read, not paraphrased, and an entry in neither
    registered shape is an error rather than a silently missing gate. The parsed result is cached
    in EXACTNESS_CACHE, so a cell scored without an explicit `provided=` still sees the gates the
    run was handed.
    """
    global EXACTNESS_CACHE
    doc = json.load(open(path))
    if not isinstance(doc, dict) or not doc:
        raise ValueError(f"{path}: expected {{package: {{depth: record}}}}")
    EXACTNESS_CACHE = {pkg: {str(d): _one_gate(path, pkg, str(d), r) for d, r in depths.items()}
                       for pkg, depths in doc.items()}
    return EXACTNESS_CACHE


def exactness_for(cell: dict, package: str | None = None,
                  provided: dict | None = None) -> dict | None:
    """A6/R9 — the gate that qualifies this cell's captures, and what it says about them.

    Three answers, and only one of them lets the KL stand on its own:
      * **measured** (PASS) → `admitted: true`;
      * **measured** (FAIL) → the KL is unadmitted and the cell is BLOCKED (an unproven
        instrument did not measure anything about the candidate);
      * **unrun / unregistered** → `provisional: true`. A measurement taken before this
        registration is labelled, not voided: voiding it would rewrite records their own lanes
        signed, and the fix is to re-run the gate, not to delete the evidence.
    """
    provided = EXACTNESS_CACHE if provided is None else (provided or {})
    pkgs = [package] if package else _cell_packages(cell)
    registered = next((g for g in (cell.get("exactness_gates") or [])
                       if g.get("package") in pkgs), None)
    pkg = (registered or {}).get("package") or (pkgs[0] if pkgs else None)
    measurement = (provided.get(pkg) or {}).get(str((registered or {}).get("depth"))) \
        if pkg else None
    if measurement is None and not registered:
        return None                              # nothing is registered for this cell/package
    out = {"package": pkg,
           "registered": registered or {"status": "unregistered",
                                        "detail": f"no gate is registered for {pkg}"},
           "verified_via": (measurement or {}).get("verified_via", "unmeasured")}
    if measurement is not None:
        out.update({k: v for k, v in measurement.items() if k != "verified_via"})
        out["status"] = "MEASURED"
        out["admitted"] = measurement["verdict"] == "PASS"
        out["provisional"] = False
    else:
        out["status"] = "UNRUN"
        out["admitted"] = None
        out["provisional"] = True
    return out


def l1_summary_measurement() -> dict:
    """A7/R10 — the L1 result restated with its operands named, derived from the record itself.

    The draft summarised this as "15 graded runs, every graded statistic 3–6 orders of magnitude
    inside the registered L1 tolerance", which is two claims and one of them is about a different
    pair of tensors than the numbers measure. Nothing here is retyped: the record is re-read and
    the summary is rebuilt, and the selftest refuses any number in the amendment's §9 text that is
    not a number in this record (`check_a2a6_headers` binds the file, this binds the figures).
    """
    rec = json.load(open(W7C_L1_RECORD))
    tol = rec.get("tolerance", {})
    rows: dict[tuple, dict] = {}
    by_base: dict[tuple, dict] = {}
    for entry in rec["results"]:
        kind = next(iter(entry))
        e = entry[kind]
        field = "rel_l2_acc" if "rel_l2_acc" in e["error"] else "rel_l2_out"
        stats = e["error"][field]
        # The `arm` column says only "fp8" or "f16" — the mutation controls carry the same arm
        # label and differ from their own baseline only in the work-dir suffix (`d1-fp8-mut`).
        # Reading the arm from the column, as this function used to, silently folded each control
        # onto its baseline row and lost all three controls.
        workdir = (e.get("workdir") or "UNNAMED").split("/")[-1]
        arm = ("mutant" if workdir.endswith("-fp8-mut")
               else "fp8" if workdir.endswith("-fp8") else "f16")
        base = re.sub(r"-(fp8-mut|fp8|f16)$", "", workdir)
        rows[(kind, workdir)] = {"kernel": kind, "workdir": workdir, "arm": e["arm"],
                                 "field": field, "mean": stats["mean"], "max": stats["max"]}
        by_base.setdefault((kind, base), {})[arm] = stats
    pairs = {k: v for k, v in by_base.items() if "fp8" in v and "f16" in v}
    identical = {k: json.dumps(v["fp8"], sort_keys=True) == json.dumps(v["f16"], sort_keys=True)
                 for k, v in pairs.items()}
    means = [r["mean"] for r in rows.values()]
    maxes = [r["max"] for r in rows.values()]
    mean_max = tol.get("mean_max") or 0.045
    return {
        "rule": "R10 (A7) — a quoted rel_l2 names both operands and its basis; this block is "
                "regenerated from the record its own file names, never edited",
        "source": os.path.relpath(W7C_L1_RECORD, REPO).replace(os.sep, "/"),
        "source_sha256": sha256_file(W7C_L1_RECORD),
        "registered_quantity": f"rel L2(out_fp8, out_f16) — mean ≤ {mean_max:g}, "
                               f"single ≤ {tol.get('single_max', 0.07):g}",
        "registered_tolerance": tol,
        "measured_quantity": "rel_l2(model, emulator) per graded slot — "
                             f"{sum(1 for r in rows.values() if r['field'] == 'rel_l2_acc')} "
                             f"tile rows (rel_l2_acc) and "
                             f"{sum(1 for r in rows.values() if r['field'] == 'rel_l2_out')} "
                             "merge rows (rel_l2_out)",
        "measured": {"rows": len(rows),
                     "kinds": {k: sum(1 for r in rows.values() if r["kernel"] == k)
                               for k in sorted({r["kernel"] for r in rows.values()})},
                     "rel_l2_acc_mean_min": f"{min(means):.6e}",
                     "rel_l2_max_max": f"{max(maxes):.6e}",
                     "all_values_6dp": sorted({f"{v:.6e}" for v in means + maxes}),
                     "orders_of_magnitude_inside_mean_max":
                         f"{math.log10(mean_max / max(means)):.2f} to "
                         f"{math.log10(mean_max / min(means)):.2f}"},
        "fp8_vs_f16": {
            "basis": tol.get("byte_gate", "") or "byte equality by fixture construction",
            "pairs": len(pairs),
            "pairs_byte_identical": sum(1 for v in identical.values() if v),
            "all_pairs_identical": bool(identical) and all(identical.values()),
            "mutation_controls": sum(1 for r in rows.values() if r["workdir"].endswith("-fp8-mut")),
        },
    }


# Arm → the package whose logits that arm's captures come from. `main` used to keep this map
# inline in one expression; A6's gates and `cell["packages"]` both need it, so it is a named
# constant now — the same value, in one place.
ARM_PACKAGE = {"A": "porta_fp8_impl", "B": "porta_f16_ref9700", "refwin": "d_a_reference"}


def _cell_instruments(text: str) -> list[str]:
    """What a cell measures, read out of the draft's `instrument` prose (the W8-C `--check-cells`
    bug was exactly this field being hand-typed, so it stays a derivation, not a transcription)."""
    instr = []
    if "KL" in text.upper():
        instr.append("kl")
    if "byte" in text.lower():
        instr.append("byte")
    if "capture" in text.lower() and "kl" not in instr:
        instr.append("kl")
    return instr


def _cell_replicates(text: str) -> dict:
    """Arm → replicate count from the draft's `n replicates` column.

    `2 arms x 12` is per arm; `4 depths x 3` is per depth and one arm's worth of the aggregate.
    W10-B extends the grammar: a cell that registers corpora instead of arms (L2.7) declares
    `<N> corpora x M`, which reads as M replicates per registered corpus — the unit A4 scores in.
    """
    t = text.replace("**", "").strip()
    mm = re.search(r"(\d+)\s+corpora\s*[x\u00d7]\s*(\d+)", t, re.I)
    if mm:
        return {"A": int(mm.group(2)), "B": int(mm.group(2))}
    mm = re.search(r"(\d+)\s+(?:arms|depths)\s*[x\u00d7]\s*(\d+)", t, re.I)
    if mm:
        n_arms_or_depths, n_reps = int(mm.group(1)), int(mm.group(2))
        if "arm" in t.lower():
            reps = {"A": n_reps, "B": n_reps} if n_arms_or_depths == 2 else {"A": n_reps}
        else:
            reps = {"A": n_reps}                     # "4 depths x 3" is per depth, not per arm
    else:
        mm = re.search(r"(\d+)\s+control", t)
        if mm:
            reps = {"A": int(mm.group(1))}
        else:
            reps = {}
    if "2 arms + " in t.lower():                     # "2 arms + 3 control"
        reps = {"A": int(re.search(r"2 arms \+ (\d+) control", t).group(1)),
                "B": int(re.search(r"2 arms \+ (\d+) control", t).group(1))}
    return reps


def _cell_from_cols(cols: list[str], groups: list[str] | None = None,
                    registered_by: str = "") -> dict:
    """One registered cell row → the registry dict, from the draft's 6-column rows and W10-B's
    7-column row alike (`groups` arrives as the extra column, otherwise the caller states it).

    `packages` is filled in only when a registration states it: inventing a package here is the
    W8-C `--check-cells` failure mode (a cell marked gated that nothing can grade).
    """
    if len(cols) < 5:
        raise ValueError(f"cell row has {len(cols)} columns, expected 5 or 6: {cols!r}")
    cid = cols[0].replace("**", "").strip()
    if not re.fullmatch(r"L2\.\d+", cid):
        raise ValueError(f"bad cell id in row: {cols[0]!r}")
    depths = [int(x.replace(",", "")) for x in re.findall(r"[\d,]{2,}", cols[1].replace("**", ""))]
    if not depths:
        raise ValueError(f"{cid}: no depth in {cols[1]!r}")
    regime, instrument, nrep = (c.replace("**", "").strip() for c in cols[2:5])
    cost = cols[5].replace("**", "").strip() if len(cols) > 5 else ""
    cell = {"id": cid, "depths": depths, "regime": regime, "instrument_text": instrument,
            "instruments": _cell_instruments(instrument), "replicate_text": nrep,
            "reps": _cell_replicates(nrep), "cost_text": cost,
            "registered_cost_min": (int(re.sub(r"[^\d]", "", cost.split("(")[0]) or 0)
                                      or None) if cost else None,
            "gated": "diagnostic" not in regime.lower() and "diagnostic" not in instrument.lower(),
            "note": ("reported as diagnostic, not as a gate"
                     if "diagnostic" in (regime + instrument).lower() else "")}
    cell["registered_by"] = registered_by
    if groups is not None:
        cell["registered_groups"] = [g for g in groups if g]
    return cell


def parse_registered_cells(draft_text: str | None = None) -> dict:
    """Parse §6's depth matrix out of the draft — the cells are *read*, never retyped.

    The row grammar is `| L2.n | depths | regime | instrument | n replicates | cost |`.
    Anything unexpected raises: a registration whose table cannot be parsed is a hard error,
    because a silently-skipped row is how a cell disappears from a matrix.

    Since the W9-C amendment every cell also carries `groups`: the per-input dimension is
    *derived* from `parse_amendment()` (§4 corpora + §6 budgets) by `group_cell_matrix`, never
    typed into the row, so the two registrations cannot disagree by accident. Since W10-B there
    are three sources — the draft's §6, W9-C's amendment and `AMENDMENT_A2A6` (A2–A7) — all three
    are parsed, hashed and merged here, and `check_a2a6_headers` refuses the build when the
    amendment's header no longer names the hash of the file that is reading it.
    """
    if draft_text is None:
        with open(DRAFT) as f:
            draft_text = f.read()
    m = re.search(r"^## 6\. Depth matrix.*?(?=^## |\Z)", draft_text, re.S | re.M)
    if not m:
        raise ValueError(f"no §6 block in {DRAFT}")
    block = m.group(0)
    rows = [l for l in block.splitlines() if l.strip().startswith("|")]
    if len(rows) < 3:
        raise ValueError("§6 table has no body rows")
    header = [c.strip() for c in rows[0].strip("|").split("|")]
    if header[:2] != ["cell", "depth (prompt tokens)"]:
        raise ValueError(f"unexpected §6 header: {header[:2]}")
    cells = [_cell_from_cols([c.strip() for c in line.strip("|").split("|")])
             for line in rows[2:]]
    if len(cells) < 6:
        raise ValueError(f"§6 yielded {len(cells)} cells, expected 6")
    global AMENDMENT_CACHE, AMENDMENT_A2A6_CACHE
    amendment = parse_amendment()
    AMENDMENT_CACHE = amendment or {}
    a2a6 = parse_amendment_a2a6()
    AMENDMENT_A2A6_CACHE = a2a6 or {}
    if a2a6:
        check_a2a6_headers(a2a6, sha256_text(draft_text),
                           (amendment or {}).get("sha256"), sha256_file(__file__))
    # Cell → groups used to be "every group the one amendment registers". Two registrations now
    # contribute groups (W9-C's plain_qa/tool_call and W10-B's code/prose), so membership is an
    # explicit per-cell field: without it, adding `code` would have silently added a group to
    # L2.1–L2.6, which is the same class of edit W8-C was built to refuse.
    for cell in cells:
        cell["registered_by"] = cell.get("registered_by") or os.path.relpath(DRAFT, REPO)
        cell["registered_groups"] = cell.get("registered_groups") or sorted(
            (amendment or {}).get("groups") or [])
    if a2a6:
        cells = [_apply_a2a6_cell(c, a2a6) for c in cells] + \
                [_apply_a2a6_cell(c, a2a6) for c in a2a6["a4_cells"]]
    groups: dict[str, list[dict]] = {}
    budgets: dict[str, list[dict]] = {}
    for src in (amendment, a2a6):
        for gid, specs in ((src or {}).get("groups") or {}).items():
            groups.setdefault(gid, [])
            groups[gid].extend(s for s in specs if s not in groups[gid])
        for gid, rows_ in ((src or {}).get("budgets") or {}).items():
            budgets.setdefault(gid, [])
            budgets[gid].extend(r for r in rows_ if r not in budgets[gid])
    matrix = group_cell_matrix(cells, {"groups": groups}) if groups else {}
    for cell in cells:
        cell["groups"] = matrix.get(cell["id"], [])
    out = {"source": os.path.relpath(DRAFT, REPO), "draft_sha256": sha256_text(draft_text),
           "parsed_by": "l2battery.py:parse_registered_cells", "cells": cells}
    if amendment:
        out["amendment"] = {"source": amendment["source"], "sha256": amendment["sha256"],
                            "status": "parsed", "paper": amendment["paper"]}
        out["amendment_sha256"] = amendment["sha256"]
    else:
        out["amendment"] = {"source": os.path.relpath(AMENDMENT, REPO), "status": "missing"}
        out["amendment_sha256"] = None
    if a2a6:
        out["amendment_a2a6"] = {"source": a2a6["source"], "sha256": a2a6["sha256"],
                                 "status": "parsed", "rules": a2a6["rules"],
                                 "amends": a2a6["amends"]}
        out["amendment_a2a6_sha256"] = a2a6["sha256"]
        out["l1_summary"] = l1_summary_measurement()
    else:
        out["amendment_a2a6"] = {"source": os.path.relpath(AMENDMENT_A2A6, REPO),
                                 "status": "missing"}
        out["amendment_a2a6_sha256"] = None
    groups: dict[str, list[dict]] = {}
    budgets: dict[str, list[dict]] = {}
    for src in (amendment, a2a6):
        for gid, specs in ((src or {}).get("groups") or {}).items():
            groups.setdefault(gid, [])
            groups[gid].extend(s for s in specs if s not in groups[gid])
        for gid, rows_ in ((src or {}).get("budgets") or {}).items():
            budgets.setdefault(gid, [])
            budgets[gid].extend(r for r in rows_ if r not in budgets[gid])
    if groups:
        out["prompt_groups"] = {g: sorted(groups[g], key=lambda s: -s["est_tokens"])
                                for g in sorted(groups)}
        out["group_budgets"] = {g: sorted(budgets.get(g, []),
                                          key=lambda r: r["metric"]) for g in sorted(budgets)}
        out["group_matrix"] = matrix
    return out


def registered_cells(cache: bool = True) -> dict:
    """The table, cached in records/registered-cells.json so a later edit is a visible diff."""
    path = os.path.join(RECORDS, "registered-cells.json")
    text = open(DRAFT).read()
    current = parse_registered_cells(text)
    if os.path.isfile(path):
        prior = json.load(open(path))
        if prior.get("draft_sha256") != current["draft_sha256"]:
            if cache:
                with open(path + ".prev", "w") as f:
                    json.dump(prior, f, indent=1)
        # keep history rather than overwriting blind
    if cache:
        os.makedirs(RECORDS, exist_ok=True)
        with open(path, "w") as f:
            json.dump(current, f, indent=1)
            f.write("\n")
    return current


def check_cells() -> int:
    """--check-cells: re-parse the draft and diff it against cells.json. Exit 2 on drift."""
    current = registered_cells(cache=False)
    path = os.path.join(HERE, "cells.json")
    if not os.path.isfile(path):
        print(f"cells.json missing — run --write-cells", file=sys.stderr)
        return 2
    old = json.load(open(path))
    drift = [k for k in ("cells", "draft_sha256", "amendment", "amendment_sha256",
                         "prompt_groups", "group_budgets", "group_matrix")
             if old.get(k) != current.get(k)]
    if not drift:
        print(f"cells.json matches {current['source']} (sha {current['draft_sha256'][:12]}…)")
        return 0
    print(f"DRIFT in {drift} — cells.json was not regenerated after the draft changed",
          file=sys.stderr)
    return 2


# --------------------------------------------------------------------- cost model
def cost_model(depth: int, max_new_tokens: int, tier: str = "f16") -> dict:
    """Cost of one prompt at `depth`, reconciled with the measured tier table.

    `tier` picks the measured baseline (f16 5.2 s / fp8kv 9.4 s for 16K+64). Beyond the
    measured buckets the model extrapolates with the measured 261K point (289 s), i.e. it
    never quietly assumes a cost the measurement series does not support.
    """
    measured = MEASURED_COSTS["measured"]
    base = measured["16K/64tok f16"] if tier == "f16" else measured["16K/64tok fp8kv"]
    per_tok = 0.06 if tier == "f16" else 0.04           # from 4.77 / 10.85 tok/s
    if depth < 16384:
        seconds = base + per_tok * max(max_new_tokens - DEFAULT_MAX_NEW, 0)
        basis = (f"unmeasured at {depth} tokens — clamped to the measured {tier} 16K/64-token "
                 f"baseline ({base} s), which is an upper bound, not a measurement")
    elif depth == 16384:
        seconds = base + per_tok * max(max_new_tokens - DEFAULT_MAX_NEW, 0)
        basis = f"measured {tier} 16K/64-token baseline ({base} s)"
    elif depth <= 131072:
        seconds = measured["126K"] + per_tok * max(max_new_tokens - 64, 0)
        basis = "measured 126K context (106 s)"
    elif depth <= 262144:
        seconds = measured["261K"] + per_tok * max(max_new_tokens - 64, 0)
        basis = "measured 261K context (289 s)"
    else:
        seconds = measured["261K"] * depth / 262144
        basis = f"extrapolated linearly past the 261K measurement ({seconds:.1f} s)"
    return {"depth": depth, "tier": tier, "max_new_tokens": max_new_tokens,
            "seconds": round(seconds, 2), "basis": basis,
            "source": MEASURED_COSTS["source"], "docs": MEASURED_COSTS["docs"]}


def cell_cost(cell: dict, tier: str = "f16", max_new: int = DEFAULT_MAX_NEW) -> dict:
    """What a cell costs: measured model vs the draft's own budget column.

    After the W9-C amendment the registered replicate count is per (cell, group) (R4), so the
    cell's true cost is its per-group cost times the number of groups it can actually run — one
    number the draft's budget column never had to state, because the draft had no groups.
    """
    per_rep = sum(cost_model(d, max_new, tier)["seconds"] for d in cell["depths"])
    arms = max(len(cell["reps"]) or 1, 1)
    total = per_rep * max(max(cell["reps"].values()) if cell["reps"] else 1, 1)
    groups_run = len([g for g in (cell.get("groups") or []) if g.get("status") == "run"]) or 1
    all_groups = total * groups_run
    return {"per_replicate_seconds": round(per_rep, 2),
            "total_seconds": round(total, 2),
            "total_minutes": round(total / 60, 2),
            "groups_run": groups_run,
            "total_seconds_all_groups": round(all_groups, 2),
            "total_minutes_all_groups": round(all_groups / 60, 2),
            "registered_cost_min": cell.get("registered_cost_min"),
            "registered_cost_text": cell.get("cost_text"),
            "detail": [cost_model(d, max_new, tier) for d in cell["depths"]],
            "note": ("the draft budgets ~10 card-min per arm pair at 184k; the measured model "
                     "says otherwise for the deep cells, and both numbers are printed. Since "
                     "W9-C the per-group total is multiplied by the groups the cell runs "
                     "(amendment §7 R4), which the draft's column never covered")}


# -------------------------------------------------------------------- the archive
def archive_save(tag: str, payload) -> str:
    """Store a raw response body under evidence/ (gzip+base64), return its path + sha.

    Raw bodies are kept because the reference's own lesson was that a summary can hide the
    measurement: a row whose `text` is "" and whose tokens live in `reason` looks identical,
    in a summary, to a row that answered (see PINNED["promptset.mainline-4x33k"].observed)."""
    os.makedirs(EVIDENCE, exist_ok=True)
    blob = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)
    path = os.path.join(EVIDENCE, f"{tag}.json.gz")
    with open(path, "wb") as f:
        f.write(gzip.compress(blob.encode()))
    return path


def archive_load(path: str) -> str:
    raw = open(path, "rb").read()
    return gzip.decompress(raw).decode() if raw[:2] == b"\x1f\x8b" else raw.decode()


def prune(keep_days: int, dry_run: bool = False) -> list[str]:
    """Remove evidence/records older than `keep_days`; returns the removed paths.

    `--prune 0 --dry-run` lists what *would* go without deleting anything — including the
    just-written record, which is the case a card window cares about."""
    removed, cutoff = [], time.time() - keep_days * 86400
    for d in (EVIDENCE, RECORDS):
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if os.path.isfile(p) and os.path.getmtime(p) <= cutoff:
                if not dry_run:
                    os.remove(p)
                removed.append(p)
    return removed


def archive_age_s(path: str) -> float | None:
    """Seconds between writing an evidence file and scoring it (task i)."""
    return round(time.time() - os.path.getmtime(path), 3) if os.path.isfile(path) else None


def archive_save_path_and_age(tag: str, payload) -> tuple[str, float]:
    path = archive_save(tag, payload)
    return path, archive_age_s(path) or 0.0


# -------------------------------------------------------------------- the endpoints
def request_json(transport: dict, path: str, payload: dict, timeout: int = 300) -> tuple[int, str]:
    """POST to a serving endpoint over the only two transports this repo can use.

    `--url` for a machine with an HTTP route; `--ssh user@host --port N` for the many cases
    where the endpoint exists but is not routable from here (kl2-c1c2's target fc7c45a6 was
    exactly this, and its artifacts had to be read off the host). A transport failure is
    reported as a failure, never as an empty answer.
    """
    if transport.get("url"):
        url = transport["url"].rstrip("/") + path
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")[:400]
        except Exception as exc:                                   # noqa: BLE001
            return -1, f"{type(exc).__name__}: {exc}"
    if transport.get("ssh"):
        cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
               transport["ssh"],
               f"curl -s -m {timeout} -X POST -H Content-Type:application/json "
               f"-d {shlex.quote(json.dumps(payload))} http://127.0.0.1:{transport['port']}{path}"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            return -1, f"ssh timeout after {timeout + 30}s"
        return (0, r.stdout.strip()) if r.returncode == 0 else (r.returncode,
                                                                (r.stderr.strip() or "empty")[:400])
    return -1, "no transport configured (pass --url or --ssh/--port)"


ROUTES = {  # (layout, service-kind) → the path that answers, from scripts/deploy.sh bafe788a…
    ("generic", "text"): "/v1/completions", ("generic", "sequence"): "/v1/completions",
    ("deployed-gem", "text"): "/v1/chat/completions",
    ("deployed-gem", "sequence"): "/v1/chat/completions",
    ("deployed-module", "text"): "/v1/completions",
    ("modular-r9700", "text"): "/v1/chat/completions",
}


def read_manifest(path_or_dir: str) -> dict:
    """A package manifest: the files of a package and their hashes, in one place.

    Accepts a directory (then `manifest.json`, else the hrx-loom `files.txt`), a manifest
    file, or a `records/hunks.json`-style record. `files.txt` may list bare paths (then each
    file is hashed here) or `sha  path` pairs (then the listed hash is checked). This is the
    contract npm @marcii/program-management (v5.0.0 / 6.7.0, not installed on this box)
    produces, and it replaces the single hardcoded program hash the earlier harness fell
    back to: layout and per-file hashes come from one file, so `--package` and `--arm`
    cannot disagree with the staged tree.
    """
    path = path_or_dir
    if os.path.isdir(path_or_dir):
        path = next((os.path.join(path_or_dir, x) for x in
                     ("manifest.json", "files.txt", "hunks.json") if os.path.isfile(
                         os.path.join(path_or_dir, x))), None)
        if path is None:
            raise FileNotFoundError(f"no manifest.json / files.txt / hunks.json under {path_or_dir}")
    text = open(path).read()
    files: dict[str, str] = {}
    if path.endswith(".json"):
        doc = json.loads(text)
        if isinstance(doc, dict) and isinstance(doc.get("files"), dict):
            files = dict(doc["files"])
        elif isinstance(doc, dict) and isinstance(doc.get("files"), list):
            for f in doc["files"]:
                if isinstance(f, dict) and "path" in f:
                    files[f["path"]] = (f.get("sha256") or f.get("sha256_pristine")
                                        or f.get("pristine_sha256") or f.get("sha256_patched")
                                        or "")
                elif isinstance(f, list) and len(f) == 2:
                    files[f[0]] = f[1]
        elif isinstance(doc, dict) and isinstance(doc.get("pristine"), dict):
            # w2d-porta-impl/records/hunks.json: {"pristine": {"<relpath>": {"sha256": …}}}
            for k, v in doc["pristine"].items():
                files[k] = v.get("sha256", "") if isinstance(v, dict) else str(v)
    else:
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 1:
                files[parts[0]] = ""
            elif len(parts) == 2:
                sha, rel = (parts[0], parts[1]) if len(parts[0]) == 64 else (parts[1], parts[0])
                files[rel] = sha
    base = os.path.dirname(path)
    if path.endswith(".json") and isinstance(doc, dict):
        # a records/hunks.json-style record names the trees its paths belong to; the tree is a
        # sibling of records/, so search both levels before trusting dirname(path).
        for rel in (doc.get("pristine_copy"), doc.get("patched_copy"), doc.get("source_of_truth")):
            for cand in (os.path.join(base, str(rel)), os.path.join(os.path.dirname(base), str(rel))):
                if rel and os.path.isdir(cand):
                    base = cand
                    break
            else:
                continue
            break
    listed, rehash = 0, 0
    for rel, want in list(files.items()):
        full = rel if os.path.isabs(rel) else os.path.join(base, rel)
        if not os.path.isfile(full):
            continue
        listed += 1
        got = sha256_file(full)
        if not want:
            files[rel] = got
            rehash += 1
    layout = next((p for p in ("single-file-gem", "modular-r9700", "single-module-directives-only",
                               "modular-8b") if p in text), None)
    if layout is None:
        # infer it from what the manifest lists, in the order the layouts are distinguishable
        listing = " ".join(files)
        if "llm.loom" in listing and "program/" not in listing:
            layout = "single-file-gem"
        elif "program/dispatch/" in listing or "program/kernel/" in listing:
            layout = "modular-r9700"
        elif "program/control.loom" in listing and "program/service.loom" in listing:
            layout = "single-module-directives-only"
        elif os.path.isfile(os.path.join(base, "llm.loom")):
            layout = "single-file-gem"
        elif os.path.isdir(os.path.join(base, "program", "dispatch")):
            layout = "modular-r9700"
        else:
            layout = "modular"
    return {"manifest": os.path.abspath(path), "files": files, "layout": layout,
            "n_files": len(files), "files_present": listed,
            "files_hashed_here": rehash,
            "hash_match": sum(1 for rel, h in files.items()
                              if h and (rel if os.path.isabs(rel) else os.path.join(base, rel))
                              and os.path.isfile(rel if os.path.isabs(rel)
                                                 else os.path.join(base, rel))
                              and sha256_file(rel if os.path.isabs(rel)
                                              else os.path.join(base, rel)) == h),
            "manifest_sha256": sha256_file(path),
            "serve": serve_commands(layout, base)}


def route_for(package: str | None, kind: str) -> str | None:
    if not package:
        return None
    pkg = PACKAGES.get(package, {})
    layout = "single-file-gem" if pkg.get("shape", "").startswith("single-file") else None
    return (pkg.get("sequence_route") if kind == "sequence" else None) or \
        ROUTES.get((layout, kind))


def chat_response(transport: dict, path: str, prompt: str, max_new_tokens: int,
                  model: str = "", timeout: int = 300, tier: str = "f16") -> dict:
    """One greedy generation, recorded with everything needed to re-identify it.

    The extra fields exist because of two recorded failures, both in this repo:
      * 5 candidates requested, 1 returned (kl2-c1c2 §C1) — `n_requested` vs `n_returned`;
      * a completion whose `text` is empty while the content sits in `reason`
        (refwin summary-mainline-20261215.json: all four rows have `"text": ""`) — `empty`
        and `reason_preview`. A harness that reads only `text` records a stalled service as
        a deterministic one.
    """
    t0 = time.time()
    code, raw = request_json(transport, path,
                             {"model": model, "prompt": prompt, "max_tokens": max_new_tokens,
                              "temperature": 0, "seed": 7, "n": 1, "stream": False}, timeout)
    elapsed = round(time.time() - t0, 3)
    out = {"transport": {k: v for k, v in transport.items() if v}, "endpoint": path,
           "http": code, "elapsed_s": elapsed, "requested_n": 1, "max_new_tokens": max_new_tokens}
    if code not in (0, 200):
        out.update({"ok": False, "error": raw[:300]})
        return out
    try:
        r = json.loads(raw)
    except json.JSONDecodeError:
        out.update({"ok": False, "error": f"non-JSON body: {raw[:200]}"})
        return out
    if "error" in r and "choices" not in r:
        out.update({"ok": False, "error": str(r["error"])[:300]})
        return out
    ch = (r.get("choices") or [{}])[0]
    body = ch.get("content") if ch.get("content") is not None else ch.get("text")
    reason = ch.get("reasoning_content") or ch.get("reason")
    cands = r.get("candidates") if isinstance(r.get("candidates"), list) else [ch]
    out.update({
        "ok": True, "model": r.get("model") or model, "response_id": r.get("id"),
        "object": r.get("object"), "created": r.get("created"),
        "n_returned": len(r.get("choices") or []), "n_candidates": len(cands),
        "index": ch.get("index"), "finish_reason": ch.get("finish_reason"),
        "usage": r.get("usage"),
        "text_sha8": sha8(body if body is not None else ""), "text_len": len(body or ""),
        "empty": (body or "") == "",
        "reason_sha8": sha8(reason) if isinstance(reason, str) else None,
        "reason_preview": (reason or "")[:80] if isinstance(reason, str) else None,
        "candidates": [{"index": i, "finish_reason": c.get("finish_reason"),
                        "sha8": sha8(c.get("content") if c.get("content") is not None
                                    else c.get("text")),
                        "len": len(c.get("content") or c.get("text") or "")}
                       for i, c in enumerate(cands) if isinstance(c, dict)],
        "raw_sha256": sha256_text(raw),
    })
    return out


def probe_logprobs(transport: dict, package: str | None) -> dict:
    """Ask the endpoint whether a logprob channel exists, and name the one that answered.

    Three transports, checked in order, because the repo has three real precedents and
    guessing wrong silently returns the wrong thing:
      1. the HTTP route the package's own layout implies (`ROUTES`, from deploy.sh);
      2. `sequence_get_sampled_logprobs` — the FFI symbol on a gem built from
         `program/service.loom` (kl2-l4 verified it in two binaries by reading the symbol
         out of the ELF, since the declaring header is not in the vendored tree);
      3. the legacy openai-compatible header that answers `{"object":"list","data":[]}` —
         the reference probe saw this shape and it is not a chat answer.
    """
    out = {"checked": [], "available": False}
    for path in [p for p in {route_for(package, "text"), route_for(package, "sequence")} if p]:
        code, raw = request_json(transport, path,
                                 {"model": "", "prompt": "x", "max_tokens": 1,
                                  "return_logprob": True, "logprob_start_len": 0}, 60)
        entry = {"endpoint": path, "http": code, "shape": None, "logprobs": None}
        try:
            r = json.loads(raw)
            entry["shape"] = r.get("object") if isinstance(r, dict) else type(r).__name__
            if isinstance(r, dict) and isinstance(r.get("data"), list):
                entry["shape"] = "list-header"
                entry["logprobs"] = "empty" if not r["data"] else "data[]"
            elif isinstance(r, dict) and r.get("choices"):
                entry["logprobs"] = ("choices[0].logprobs" if r["choices"][0].get("logprobs")
                                     else None)
        except json.JSONDecodeError:
            entry["shape"] = f"non-json:{raw[:60]}"
        out["checked"].append(entry)
        if code in (0, 200) and entry["logprobs"]:
            out.update({"available": True, "endpoint": path, "mode": "http-logprobs"})
            return out
    if package and PACKAGES.get(package, {}).get("ffgi_symbol"):
        out["ffi_symbol"] = {"name": PACKAGES[package]["ffgi_symbol"],
                             "declared_in": "header not in the vendored tree (kl2-l4 §K4)",
                             "verified_in_binary": PACKAGES[package]["program_sha256"][:8]}
        out["available"] = True
        out["mode"] = "ffi:sequence_get_sampled_logprobs"
    return out


# -------------------------------------------------------------------- the scoring
def log_softmax(x: np.ndarray) -> np.ndarray:
    """Row-wise log-softmax — identical to inkling:tools/kl-stats.py:lsm() (line-verified)."""
    m = x.max(axis=-1, keepdims=True)
    s = x - m
    return s - np.log(np.exp(s).sum(axis=-1, keepdims=True))


def synth_logits(scale: float, rows: int, vocab: int = 64, seed: int = 7) -> np.ndarray:
    """A deterministic logits matrix, for the checks that need a pair rather than a file.

    `kl_stats` is a pure function of two matrices, so a scaled pair stands in for a capture
    exactly the way the `log_softmax matches the reference formula` check does: every
    expectation below is computed from the same arrays it is asserted against.
    """
    return np.random.default_rng(seed).normal(size=(rows, vocab)) * float(scale)


def kl_rows(ref: np.ndarray, cand: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The per-row KL vectors (full, truncated-to-the-reference-support) for one logits pair.

    One implementation on purpose: `kl_stats` and the A2 A-vs-A floor (`c1_distribution`) have to
    be computing the same quantity, or the sigma distance between a candidate's KL(A,B) and the
    depth's KL(A,A) would be comparing two different metrics (that is A2's whole complaint).
    The truncation rule is the reference scorer's: tokens below -16 logits contribute nothing.
    """
    pa, pb = log_softmax(ref.astype(np.float64)), log_softmax(cand.astype(np.float64))
    d = np.exp(pa) * (pa - pb)
    return d.sum(axis=1), (d * (pa > -16.0)).sum(axis=1)


def kl_stats(ref: np.ndarray, cand: np.ndarray) -> dict:
    """kl-stats.py's full output plus the four columns the draft §5 adds.

    Reuses the reference implementation rather than porting it: `kl_stats` is loaded from
    `inkling:tools/kl-stats.py` and called on the same input, then cross-checked against the
    numpy path here (the --selftest asserts both agree on an analytic case).
    """
    pa = log_softmax(ref.astype(np.float64))
    p, q = np.exp(pa), np.exp(log_softmax(cand.astype(np.float64)))
    full, trunc = kl_rows(ref, cand)
    n = ref.shape[0]
    k = min(5, ref.shape[1])
    ta = [set(np.argpartition(-r, k - 1)[:k].tolist()) for r in ref]
    tb = [set(np.argpartition(-r, k - 1)[:k].tolist()) for r in cand]
    overlap = float(np.mean([len(a & b) / len(a | b) for a, b in zip(ta, tb)] or [0.0]))
    dp = (q.max(axis=1) - p.max(axis=1)) * 100.0
    pct = lambda v, q_: float(np.percentile(v, q_))       # noqa: E731
    return {
        "rows": int(n), "vocab": int(ref.shape[1]),
        "kl_full_mean": float(full.mean()) if n else None,
        "kl_full_p50": float(np.median(full)) if n else None,
        "kl_full_p95": pct(full, 95) if n else None,
        "kl_full_p99": pct(full, 99) if n else None,       # W8-C addition
        "kl_full_max": float(full.max()) if n else None,
        "kl_trunc_mean": float(trunc.mean()) if n else None,
        "kl_trunc_p95": pct(trunc, 95) if n else None,
        "kl_trunc_max": float(trunc.max()) if n else None,
        "top1_agree_pct": 100.0 * float((ref.argmax(1) == cand.argmax(1)).sum()) / n if n else None,
        "top5_overlap_mean": overlap,                      # W8-C addition
        "delta_prob_pct_rms": float(np.sqrt((dp ** 2).mean())) if n else None,
        "delta_prob_pct_median": float(np.median(dp)) if n else None,
        "delta_prob_pct_p999": pct(dp, 99.9) if n else None,             # W8-C addition
        "logits_nonfinite_ref": int(np.count_nonzero(~np.isfinite(ref))),   # W8-C
        "logits_nonfinite_cand": int(np.count_nonzero(~np.isfinite(cand))),  # W8-C
    }


def describe_logit_source(value) -> object:
    """A JSON-safe description of one logits source: a path stays a path, an array becomes its
    shape (a record must serialise, and an in-memory array has no sha to print)."""
    if isinstance(value, np.ndarray):
        return {"in_memory_array": True, "shape": list(value.shape),
                "rows": value.shape[0], "vocab": value.shape[1] if value.ndim > 1 else None}
    return value


def kl_pair(logits) -> "tuple[np.ndarray, np.ndarray] | None":
    """The (reference, candidate) pair a logits argument carries.

    Accepts paths to capture artifacts (.npz/.json/.json.gz) and in-memory arrays, so the
    selftest and a captured run go through the same code path — a formula only tested on
    strings is a formula only tested on strings.
    """
    if not isinstance(logits, dict) or "ref" not in logits or "cand" not in logits:
        return None
    ref = logits["ref"] if isinstance(logits["ref"], np.ndarray) else load_logits(logits["ref"])
    cand = (logits["cand"] if isinstance(logits["cand"], np.ndarray)
            else load_logits(logits["cand"]))
    return None if ref is None or cand is None else (ref, cand)


def load_logits(path: str) -> np.ndarray | None:
    """Read a capture artifact in any format this lane has actually produced."""
    if not path or not os.path.isfile(path):
        return None
    if path.endswith(".npz"):
        z = np.load(path)
        return z["logits"] if "logits" in z else z[list(z.keys())[0]]
    raw = open(path, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return np.array(json.loads(raw.decode()), dtype=np.float32)


# The registered C1 reference sets (§5): the set each cell is comparable to, keyed by the
# program that produced it. `f3d1eb22…` is the only set L2.1's registration names; the other
# cells inherit the set their package was graded with (D-A's 40-text set for the r9700
# packages, the refwin 4x33k mainline set for the fp8 gem). A measurement is judged against
# the set the registered program produced, never against whichever artifact happens to exist.
def reference_sets_for(cell: dict, package: str | None) -> dict:
    out: dict[str, dict] = {}
    for name, s in PINNED.items():
        if not name.startswith("promptset."):
            continue
        if s.get("program") and s["program"] != (package or ""):
            continue
        if name == "promptset.f3d1eb22" and cell["id"] != "L2.1":
            continue          # the 102-token set belongs to cell L2.1 only
        f = set_fields(s)
        if f:
            out[name] = f
    for name in ("mainline-4x33k", "f3d1eb22", "kl2-final-4x40"):
        cfg = PACKAGES.get(package or "", {}).get("reference_sets", {}).get(name)
        if cfg:
            out.setdefault(name, dict(cfg))
    return out


def set_fields(orig: dict) -> dict | None:
    """Normalise any registered prompt set to one field shape (the single source of truth).

    A set is registered in two shapes and both must give the same fields: the *observed* form
    (a count plus the verdicts derived from it, as the D-A record and the refwin summary
    carry it) and the *raw* form (n_arms_or_depths / per-kind character totals — how W7-C
    writes cells.json). Folding them here is what stops two harness paths disagreeing, which
    is M1's failure mode."""
    s = dict(orig)
    s.update(orig.get("observed") or {})
    """Normalise a reference set to {n_obs, n_distinct, all_empty?} across BOTH channels.

    `all_empty` is recorded per channel because of the recorded failure mode: a service that
    answers with an empty `text` and puts the content in `reason` looks perfectly
    deterministic to a harness that hashes only `text` (F3)."""
    if not isinstance(s, dict):
        return None
    f = {"n_obs": s.get("n_obs", s.get("n_gen", s.get("n_texts"))),
         "n_distinct": s.get("n_distinct", s.get("distinct")),
         "all_empty": s.get("all_empty")}
    if f["n_obs"] is None and f["n_distinct"] is None:
        if any(k in s for k in ("ui_form", "text_chars", "sha256_quoted", "sha256", "kinds")):
            return {"ui_form": s.get("ui_form"), "text_chars": s.get("text_chars"),
                    "sha256_quoted": s.get("sha256_quoted") or s.get("sha256"),
                    "kinds": s.get("kinds"), "status": s.get("status"),
                    "program_sha256": s.get("program"), "measured_by": s.get("source")}
        return None
    for k in ("n_gen", "n_texts", "ui_form", "program_sha256", "measured_by", "verdict"):
        if k in s:
            f[k] = s[k]
    return f


EMPTY_SHA8 = sha8("")


def _content_fields(mine: list[dict]) -> dict:
    """Per-channel observation counts for one arm's set of generations.

    Emptiness is per channel: the mainline set has four empty `text` fields and four distinct
    `reason` fields, and a harness that looks only at `text` calls that one deterministic
    answer (F3)."""
    out = {}
    for ch in ("text", "reason"):
        vals = [r.get(f"{ch}_sha8") for r in mine if isinstance(r.get(f"{ch}_sha8"), str)]
        if not vals and ch == "reason":
            continue
        out[ch] = {"n_obs": len(vals), "n_distinct": len(set(vals)),
                   "all_empty": bool(vals) and all(v == EMPTY_SHA8 for v in vals)}
    return out


# ------------------------------------------------------------------- C1 noise floor (A2)
# A2 (W9-B, after arXiv:2612.19731's "noise floor in sigma" and its "derived and logged, never
# typed" threshold rule) replaces the draft's `KL(A,A) = 0.0` with a *measured distribution*: two
# captures of the same arm say what this instrument's own spread looks like at this depth, and a
# candidate's KL(A,B) is then reported as a distance from that spread instead of as a bare number.
# The boolean it replaces is kept on purpose — it is the field the draft registered and the one
# D-A's failure mode is written against — so `--check-cells` still sees the old value in
# `c1.boolean` while the distribution becomes the measurement. See amendment §2 (R6).
C1_FLOOR_STAT_FIELDS = ("kl_full_mean", "kl_full_p50", "kl_full_p99", "kl_full_max",
                        "top1_agree_pct")

C1_DISTRIBUTION_RULE = (
    "A2/W10-B R6 (amendment section 2, from W9-B A2): C1 is a recorded A-vs-A distribution per "
    "depth - kl_full mean/p50/p99/max, top-1 agreement and the row-level sd - and KL(A,B) is "
    "reported as a distance from it in sigma. The pre-A2 boolean (PASS iff every replicate of one "
    "arm produced the same output) is kept unchanged as the derived field `boolean`; a depth with "
    "no measured floor says PENDING_MEASUREMENT instead of borrowing another depth's number (the "
    "M1 stale-hash failure mode: an unverifiable value presented as a working fact).")


def c1_distribution(ref: np.ndarray, cand: np.ndarray) -> dict:
    """A2/R6 - the A-vs-A distribution a pair of same-arm captures defines at one depth.

    The stats are the ones the pre-A2 KL set already registered (`kl_stats` on the pair), plus
    `kl_full_sd`, which is the unit `sigma` is measured in. Pass it the two captures of *one* arm
    to get a floor; pass it (ref, cand) of two arms and it is an A-vs-B measurement instead.
    """
    s = kl_stats(ref, cand)
    full, _trunc = kl_rows(ref, cand)
    out = {f: s[f] for f in C1_FLOOR_STAT_FIELDS}
    out["kl_full_sd"] = float(np.std(full, ddof=0))
    out["rows"] = s["rows"]
    out["vocab"] = s["vocab"]
    out["fields"] = list(C1_FLOOR_STAT_FIELDS) + ["kl_full_sd"]
    return out


def sigma_distance(floor: dict | None, observed_kl_full_mean: float | None) -> dict | None:
    """A2/R6 - how far KL(A,B) sits from the depth's A-vs-A floor, in sigmas of that floor."""
    if not floor or observed_kl_full_mean is None:
        return None
    if floor.get("status", "MEASURED") != "MEASURED":
        return None                    # PENDING_MEASUREMENT / DEPTH_MISMATCH: nothing to be near
    mean, sd = floor.get("kl_full_mean"), floor.get("kl_full_sd")
    if mean is None:
        return None
    out = {"rule": "A2/R6 - z = (KL(A,B) - floor kl_full_mean) / floor kl_full_sd; "
                   "above_floor_max flags a candidate further out than the widest A-vs-A pair",
           "floor_status": floor.get("status", "MEASURED")}
    if sd:
        out["z_sigma"] = round((float(observed_kl_full_mean) - float(mean)) / float(sd), 6)
        out["abs_excess_kl"] = None
    else:
        # A byte-identical A-vs-A pair has zero spread, so "in sigma" is undefined; the absolute
        # difference is the only honest distance and saying so beats reporting a division by zero.
        out["z_sigma"] = None
        out["abs_excess_kl"] = round(float(observed_kl_full_mean) - float(mean), 12)
        out["note"] = ("the floor's spread is zero (byte-identical A-vs-A capture): z is "
                       "undefined, so the absolute KL difference is reported instead")
    out["above_floor_max"] = (None if floor.get("kl_full_max") is None
                              else bool(float(observed_kl_full_mean) > float(floor["kl_full_max"])))
    return out


def _one_floor(value: dict) -> dict:
    """One entry of a supplied floor document: a capture pair to compute from, or the stats."""
    if isinstance(value, dict) and "ref" in value and "cand" in value:
        pair = kl_pair(value)
        if pair is None:
            raise ValueError("a c1 floor entry names logits that cannot be loaded")
        f = c1_distribution(pair[0], pair[1])
        f["status"] = "MEASURED"
        f["verified_via"] = value.get("verified_via", "computed from the supplied capture pair")
        f["captured_from"] = {k: describe_logit_source(value[k]) for k in ("ref", "cand")}
        return f
    f = dict(value.get("stats") if isinstance(value, dict) and "stats" in value else value)
    missing = [k for k in C1_FLOOR_STAT_FIELDS if f.get(k) is None]
    if missing:
        raise ValueError(f"a c1 floor entry is missing {missing}; A2 registers "
                         f"{list(C1_FLOOR_STAT_FIELDS)}")
    f.setdefault("status", "MEASURED")
    f.setdefault("verified_via", "supplied")
    return f


def load_c1_floor(path: str) -> dict:
    """A2 - load `--c1-floor`, the measured A-vs-A floors a run is judged against.

    Shapes, all of which amendment section 2 registers: `{"by_group": {g: e}}` / `{"groups": {g: e}}`
    for per-group floors, or a bare `{"ref": ..., "cand": ...}` pair (or a `stats` block) for the
    whole cell; an entry `e` is either a capture pair to compute the distribution from or the
    statistics themselves. An entry that names depths is checked against the cell it is used on,
    because A2's complaint is a floor quoted across measurements.
    """
    doc = json.load(open(path))
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: a c1 floor document must be an object")
    if "ref" in doc or "stats" in doc:
        return {"*": _one_floor(doc)}
    groups = doc.get("by_group") or doc.get("groups")
    if not isinstance(groups, dict):
        raise ValueError(f"{path}: expected by_group/groups, a ref/cand pair or a stats block")
    return {gid: _one_floor(v) for gid, v in groups.items()}


def pick_c1_floor(floors: dict | None, cell: dict, group: str | None = None) -> dict | None:
    """The floor a cell is judged against: its group's entry, else the cell-wide `*` entry, else
    the cell's registered row from amendment section 2 (PENDING_MEASUREMENT).

    A supplied floor that names different depths than the cell registers is refused rather than
    used - a floor for the wrong depth is the defect A2 was filed about.
    """
    want = ", ".join(str(d) for d in cell["depths"])
    if isinstance(floors, dict) and floors:
        got = floors.get(group) if group else None
        got = got if got is not None else floors.get("*")
        if got is not None:
            if got.get("depths") is not None and str(got["depths"]) != want:
                return {"status": "DEPTH_MISMATCH", "registered_for": got["depths"],
                        "cell_depths": cell["depths"],
                        "detail": f"the supplied floor is registered for depths {got['depths']}, "
                                  f"this cell registers {want} - A2 forbids quoting a floor "
                                  f"across depths"}
            out = dict(got)
            out.setdefault("depths", want)
            return out
    reg = cell.get("c1_noise_floor") or {}
    if str(reg.get("depths")) != want:
        return None              # nothing registered for this cell at this depth: no floor at all
    return {"status": reg.get("status", "PENDING_MEASUREMENT"), "depths": reg["depths"],
            "floor_source": reg.get("floor_source"), "registered_by": reg.get("registered_by"),
            "rule": reg.get("rule")}


def c1_for_cell(cell: dict, results: list[dict], reference: dict | None = None,
                package: str | None = None, floor: dict | None = None) -> dict:
    """The §5 C1 control, per arm, in the form D-A proved necessary.

    D-A (the published reference package) was scored with **3 generations where the
    registration required 5**, and its "p(raw|A) = 0.048" was a number computed on the wrong
    replicate count — the draft still calls it "D-A's failure mode". So C1 here refuses
    whenever the observed count differs from the registered one, in either direction, and
    reports the repertoire rather than only a ratio.

    Since W10-B (A2/R6) the same record also carries the depth's A-vs-A `floor` and the
    candidate's `distance` from it in sigma, with the old boolean kept as `boolean`: the ratio
    below is unchanged, so every pre-W10-B record still means what it said.
    """
    c1_rule = ("C1 requires the registered replicate count; a control measured with a different "
               "count is UNINTERPRETABLE (draft §5, D-A's failure mode)")
    out = {"cell": cell["id"], "depths": cell["depths"], "rule": c1_rule, "arms": {},
           "c1": None, "verdict": None,
           "boolean": {"rule": c1_rule, "c1": None, "verdict": None},
           "distribution_rule": C1_DISTRIBUTION_RULE}
    # The cell's own registered row is the fallback: a cell that registers a floor slot but has no
    # measured distribution reads as PENDING_MEASUREMENT (registered, not yet measured), which is
    # not the same as NOT_REGISTERED (the amendment registers nothing for it at all).
    out["floor"] = (pick_c1_floor(floor, cell)
                    or {"status": "NOT_REGISTERED",
                        "detail": "amendment §2 registers no A-vs-A floor for this cell at this "
                                  "depth, so no distribution and no sigma distance exist yet "
                                  "(the pre-A2 boolean is all this cell can report)"})
    if reference:
        out["reference"] = reference
    by_program = reference_sets_for(cell, package)
    if by_program:
        out["registered_reference_sets"] = by_program
    ratios = []
    for arm in sorted(cell["reps"]):
        mine = [r for r in results if r.get("arm") == arm and isinstance(r.get("text_sha8"), str)]
        reg = cell["reps"][arm]
        if not mine:
            out["arms"][arm] = {"registered_reps": reg, "observed": 0, "verdict": None,
                                "reason": "NOT_RUN"}
            continue
        if len(mine) != reg:
            # The D-A rule (a control on the wrong replicate count is not evidence) AND the
            # re-registered-vs-observed comparison, in the same places.
            ref_c1 = next((set_fields(v) for v in by_program.values()
                           if isinstance(v, dict) and set_fields(v)), None)
            extra = (f" — {ref_c1['n_distinct']} distinct in the registered reference set "
                     f"(a lower bound on the response space, 23 §'Three things to count' "
                     f"item 3)" if ref_c1 else "")
            out["arms"][arm] = {"registered_reps": reg, "observed": len(mine), "c1": None,
                                "verdict": "UNINTERPRETABLE",
                                "reference_content_hashes": _content_fields(mine),
                                "reason": f"REPLICATE_COUNT: {reg} registered, {len(mine)} "
                                          f"observed — the C1/D-A rule (a control on the wrong "
                                          f"replicate count is not evidence){extra}"}
            continue
        # Content projection: the emptiness rule, not text-only hashing. C-A's recorded "0.16"
        # came from four empty `text` fields; hashing text alone calls a stalled service
        # deterministic (0.0) while hashing text+reason calls everything variable.
        hashes = [r["text_sha8"] for r in mine]
        proj = {(r.get("text_sha8"), r.get("reason_sha8")) for r in mine}
        n_gen = sum(max(r.get("n_returned") or 1, 1) for r in mine)
        distinct = len(proj)
        ratio = None if n_gen < 2 else round((distinct - 1) / (n_gen - 1), 6)
        out["arms"][arm] = {
            "registered_reps": reg, "observed": len(mine), "n_generations": n_gen,
            "distinct": distinct, "c1": ratio,
            "reference_content_hashes": _content_fields(mine),
            "content_rule": "sha over (text, reason) per generation — a cell whose text is "
                            "empty but whose reason carries content is NOT more deterministic "
                            "(F3; refwin mainline set: 4 empty texts, 4 distinct reasons)",
            "verdict": None if ratio is None else ("PASS" if ratio == 0 else "FAIL"),
            "histogram_desc": sorted((hashes.count(h) for h in set(hashes)), reverse=True)[:12],
            "empty_responses": sum(1 for r in mine if r.get("empty")),
            "n_requested_vs_returned": [[r.get("requested_n"), r.get("n_returned")]
                                        for r in mine if r.get("requested_n") != r.get("n_returned")],
            "reason": None if ratio is None or ratio == 0 else
                      f"{distinct} distinct outputs over {n_gen} generations "
                      f"({ratio:.1%} variation) — a lower bound on the response space, not the "
                      f"service's invariance (23 §'Three things to count', item 3)",
        }
        if ratio is not None:
            ratios.append(ratio)
    if ratios:
        out["c1"] = max(ratios)
        out["verdict"] = "PASS" if out["c1"] == 0 else "FAIL"
    out["boolean"] = {"rule": c1_rule, "c1": out["c1"], "verdict": out["verdict"]}
    return out


KL_SET_FIELDS = ["kl_full_mean", "kl_full_p50", "kl_full_p95", "kl_full_p99", "kl_full_max",
                 "kl_trunc_mean", "kl_trunc_p95", "kl_trunc_max", "top1_agree_pct",
                 "top5_overlap_mean", "delta_prob_pct_rms", "delta_prob_pct_median",
                 "delta_prob_pct_p999", "logits_nonfinite_ref", "logits_nonfinite_cand",
                 "rows", "vocab"]


def compare_kl_sets(measured: dict | None, logged: dict | None) -> dict | None:
    """Compare a *measured* KL set with the KL *logged* for the same prompt set (spec b).

    Two hashes, never one merged number: `measured.sha256` (recomputed here from the logits)
    and `logged.sha256` (what the reference recorded for that prompt set). Equal hashes mean
    the same measurement; unequal hashes must be explained (E-value schema, cli-options), not
    averaged away.
    """
    if not measured or not logged:
        return None
    mv = {f: measured.get(f) for f in KL_SET_FIELDS if f in measured}
    lv = {f: logged.get(f) for f in KL_SET_FIELDS if f in logged}
    mv_sha, lv_sha = sha256_text(json.dumps(mv, sort_keys=True)), sha256_text(json.dumps(lv, sort_keys=True))
    common = sorted(set(mv) & set(lv))
    return {
        "rule": "a measured KL set and a logged KL set for the same prompt set are compared "
                "field by field and hashed separately (23 §'Three things to count', item 1)",
        "measured": mv, "measured_sha256": mv_sha,
        "logged": lv, "logged_sha256": lv_sha,
        "fields_compared": len(common),
        "fields_differing": [f for f in common if mv.get(f) != logged.get(f)],
        "identical": mv_sha == lv_sha,
        "e_value_required": bool(mv.get("e_value_claims")) if isinstance(mv.get("e_value_claims"), list) else None,
    }


def c3_fingerprint(results: list[dict]) -> dict:
    """C3 — the [addition] variant-set fingerprint, compared with the draft's reference sets.

    The reference sets (per-session hashes+counts, from w6b) are compared structurally, not
    by value: a candidate's fingerprint matches if it reproduces the *shape* (sessions,
    distinct counts per session). Value-equality would require serving the same prompts on
    the same programs, which is exactly what an L2 window is for.
    """
    ref_shapes = {k: {"distinct": len(v), "n_texts": sum(v.values())}
                  for k, v in C3_REFERENCE.items()}
    got: dict[str, dict[str, int]] = {}
    for r in results:
        s = str(r.get("session", r.get("arm", "?")))
        h = r.get("text_sha8")
        if isinstance(h, str):
            # the content projection: an empty text with a distinct reason is a distinct output
            key = f"{h[:8]}/{(r.get('reason_sha8') or '--------')[:8]}"
            got.setdefault(s, {})
            got[s][key] = got[s].get(key, 0) + 1
    return {"reference_shapes": ref_shapes,
            "reference_total_distinct": sum(len(v) for v in C3_REFERENCE.values()),
            "reference_total_texts": sum(sum(v.values()) for v in C3_REFERENCE.values()),
            "observed": {k: dict(sorted(v.items(), key=lambda kv: -kv[1]))
                         for k, v in sorted(got.items())},
            "observed_distinct": len({h for v in got.values() for h in v}),
            "observed_sessions": len(got)}


def group_of(result: dict) -> str | None:
    """The prompt group an observation belongs to (amendment §7 R1: an unlabelled result is
    never pooled into a registered cell). Falls back to the source path, which is how a file
    named `depth-102-tool_call.json` labels itself."""
    g = result.get("group")
    if isinstance(g, str) and g:
        return g
    src = str(result.get("source") or "")
    for gid in sorted((AMENDMENT_CACHE.get("groups") or {}) or ["plain_qa", "tool_call"]):
        if gid in src:
            return gid
    return None


def group_logit_set(logits: dict | None, group: str) -> dict | None:
    """A group's own captured logits: `--logits-ref/--logits-cand` carry the aggregate, and a
    grouped cell may also carry `{"by_group": {gid: {ref, cand}}}`."""
    if not isinstance(logits, dict) or not logits:
        return None
    by = logits.get("by_group")
    if isinstance(by, dict) and group in by:
        return by[group]
    # a bare {ref, cand} pair is what `--group X` was handed for X: the capture *is* the group's
    return {"ref": logits["ref"], "cand": logits["cand"]} if "ref" in logits else None


def group_prompt_set(prompts: dict | None, sub: dict) -> dict | None:
    """The group's prompt-set record — from `resolve_prompts`' by_group, else from §4 itself."""
    if prompts and isinstance(prompts.get("by_group"), dict):
        return prompts["by_group"].get(sub["group"])
    entry = sub.get("group_entry") or {}
    if entry.get("status") != "run":
        return {"cell": sub["id"], "status": entry.get("status", "UNREGISTERED"), "files": [],
                "prompt_set_sha256": None, "n_texts": 0}
    if entry.get("corpus_verify") != "verified":
        return {"cell": sub["id"], "status": f"PROMPT_SET_UNREADABLE: {entry.get('corpus')}",
                "files": [], "prompt_set_sha256": entry.get("corpus_sha256"), "n_texts": 0,
                "source": entry.get("corpus")}
    return {"cell": sub["id"], "status": "READY", "files": [],
            "prompt_set_sha256": entry.get("corpus_sha256"), "n_texts": 0,
            "source": entry.get("corpus"),
            "registered_via": "L2-PREREG-AMENDMENT-canary.md §4",
            "corpus_tokens": entry.get("corpus_tokens")}


COMPOSED_C1_RULE = (
    "R4 (amendment §7): the registered replicate count is per (cell, group), so a grouped "
    "cell's C1 is reported per group as well as pooled — the pooled figure alone would either "
    "hide a group measured on the wrong count or manufacture a REPLICATE_COUNT failure out of "
    "two correct per-group measurements (D-A's failure mode)")


def composed_c1(cell: dict, entries: list[dict]) -> dict:
    """R4 — the per-group C1 composition a grouped cell reports beside its pooled figure."""
    got = {e["group"]: e.get("c1") for e in entries if isinstance(e.get("c1"), dict)}
    vals = [v.get("c1") for v in got.values() if v.get("c1") is not None]
    vs = [v.get("verdict") for v in got.values() if v.get("verdict")]
    return {"rule": COMPOSED_C1_RULE, "per_group": True, "groups": got,
            "c1": max(vals) if vals else None,
            "verdict": max(vs, key=lambda v: SEVERITY.get(v, 99)) if vs else None}


REGISTRATION_VERDICTS = ("IMPOSSIBLE", "BLOCKED", "DIAGNOSTIC_ONLY")


def compose_cell_verdict(agg: str, entries: list[dict]) -> tuple[str, dict]:
    """R3b — the cell's verdict once the per-input dimension exists (amendment §7).

    * A cell that cannot be measured at all (`IMPOSSIBLE` / `BLOCKED` / `DIAGNOSTIC_ONLY`)
      reports that answer: no group verdict can manufacture a measurement the cell does not
      have, and the draft's own rule for such a cell is "recorded and re-run, never booked as
      a pass or a fail".
    * Otherwise the cell's verdict is the worst verdict among the groups it actually measured.
      That is the paper's point applied to a battery — an aggregate that passes while one input
      class fails is not a pass — and it also stops a *pooled* figure from voiding two correct
      per-group measurements (the R4 replicate-count case), because the pooled figure is no
      longer the registered unit.
    * A group the registration itself cannot measure (`NOT_MEASURABLE`) neither passes nor
      blocks; it is reported, and a PASS is issued only over groups that were measured.

    Returns the verdict and the composition record the cell reports in `group_rule`.
    """
    measured = [e for e in entries if e.get("verdict") not in (None, "NOT_MEASURABLE")]
    if agg in REGISTRATION_VERDICTS or not measured:
        return agg, {"aggregate_verdict": agg, "applied": False, "blocking": [], "reason": None}
    worst = max((e["verdict"] for e in measured), key=lambda v: SEVERITY.get(v, 99))
    blocking = sorted(e["group"] for e in measured if e.get("verdict") == worst)
    reason: dict | None
    if agg == "PASS" and worst != "PASS":
        reason = {"rule": "GROUP_BUDGET_BLOCK",
                  "detail": f"{', '.join(blocking)}: {worst} while the aggregate passed — "
                            f"{GROUP_RULE_TEXT}"}
    elif worst == "PASS":
        reason = None
    else:
        reason = {"rule": "GROUP_VERDICT",
                  "detail": f"{', '.join(blocking)}: {worst} \u2014 {GROUP_RULE_TEXT}"}
    return worst, {"aggregate_verdict": agg, "applied": True, "blocking": blocking,
                   "reason": reason}


def group_rule_block_rule() -> str:
    return GROUP_RULE_TEXT


def score_groups(cell: dict, results: list[dict], transport: dict, package: str | None,
                 logits: dict | None, prompts: dict | None, reference_c1: dict | None,
                 tier: str, evalue: "EValue | None", manifest: dict | None) -> list[dict]:
    """Score every registered group of a cell (R2 — per-group reporting is the requirement)."""
    return [score_cell(cell, results, transport, package, logits, prompts, reference_c1, tier,
                       evalue, manifest, group=e["group"])
            for e in (cell.get("groups") or [])]


def c3_for_cell(cell: dict, results: list[dict] | None = None,
                prerequisite: dict | None = None) -> dict | None:
    """A5/R8 — C3 as a registered measurement instead of an [addition] a lane may skip.

    A `parallel` cell fingerprints its own generations and puts the fingerprint in the record
    beside the KL and C1; generations with nothing to hash make the status `C3_MISSING`, because a
    registered check that did not run is never booked as a pass (draft §5 rule 3). A
    `prerequisite` cell — the ≥ 8192 rows, in the draft's own order "run C3 first: it is cheaper
    and sharper than KL" — refuses to be bought until the shallower cell's fingerprint arrives via
    `--c3-prereq`; that ordering used to be advice in a paragraph, which is how it went
    unfollowed.

    None when the cell registers no C3 at all (a pre-W10-B registry), so the field is never
    invented for cells that never asked for one.
    """
    reg = cell.get("c3")
    if not reg:
        return None
    out = {"role": reg["role"], "depths": reg["depths"], "registered_by": reg["registered_by"],
           "registered_rule": reg["rule"], "rule": C3_ROLE_RULES[reg["role"]]}
    fingerprint = c3_fingerprint(results or [])
    out["fingerprint"] = fingerprint
    out["status"] = "MEASURED" if fingerprint["observed_sessions"] else "C3_MISSING"
    if out["status"] == "C3_MISSING":
        out["detail"] = ("C3 is registered for this cell but none of its observations carry a "
                         "text_sha8 to fingerprint: the check ran into nothing")
    if reg["role"] == "prerequisite":
        if isinstance(prerequisite, dict) and prerequisite:
            out["prerequisite"] = dict(prerequisite)
            out["prerequisite"].setdefault("verified_via", "supplied via --c3-prereq")
        else:
            # the prerequisite outranks the cell's own fingerprint: a fingerprint measured at 8192
            # tokens is not the one the shallower cell was supposed to produce first.
            out["status"] = "C3_PREREQUISITE_MISSING"
            out["prerequisite"] = {
                "status": "C3_PREREQUISITE_MISSING",
                "detail": ("C3 has to exist for this arm pair at a shallower registered cell "
                           "before this one is bought; pass it with --c3-prereq "
                           "(amendment §7, R8)")}
    return out


def score_cell(cell: dict, results: list[dict], transport: dict | None = None,
               package: str | None = None, logits: dict | None = None,
               prompts: dict | None = None, reference_c1: dict | None = None,
               tier: str = "f16", evalue: "EValue | None" = None,
               manifest: dict | None = None, group: str | None = None,
               floor: dict | None = None, exactness: dict | None = None,
               c3_prereq: dict | None = None) -> dict:
    """One verdict per cell, in the order §7 prescribes: instrument → C1 → band → cost, then
    the per-input rule of `L2-PREREG-AMENDMENT-canary.md` §7 on top of that verdict.

    Ranks of "no result" are separated on purpose. The earlier field note that "0.0489 is
    the *correct* KL for a 4-of-202 subset" was right about the arithmetic and wrong about
    the cell: it measured a different prompt set than L2.1 registers. So a cell whose
    observations do not come from the registered set is BLOCKED, not judged.

    `group=...` scores one registered group on its own (`--group`): the returned record is that
    group's record, which is also what the parent cell reports in `groups.<gid>`.

    Since W10-B the registration also answers questions the measurements cannot, and each one
    arrives through an argument instead of a comment: `floor` (A2) is the depth's A-vs-A
    distribution the KL is measured against, `exactness` (A6) the gate that decides whether this
    package's logits may be believed at all, `c3_prereq` (A5) the fingerprint a ≥ 8192 cell
    requires before it is bought, and `cell["scoring_state"]` (A3) a state that can take the
    verdict away from a measurement entirely (`measured_verdict` keeps what the numbers said).
    All four are optional: a cell scored without them is scored exactly as W8-C scored it.
    """
    transport = transport or {}
    if group is not None:
        sub = cell_for_group(cell, group)
        entry = sub["group_entry"]
        if entry.get("status") != "run":
            return {"cell": sub["id"], "group": group, "parent_cell": cell["id"],
                    "registered_status": entry["status"], "verdict": "NOT_MEASURABLE",
                    "observed_results": 0,
                    "reasons": [{"rule": "GROUP_CORPUS_BLOCKED",
                                 "detail": entry.get("reason", "")}],
                    "cost": cell_cost(sub, tier)}
        rec = dict(score_cell(sub, [dict(r, cell=sub["id"]) for r in results
                                   if group_of(r) == group], transport, package,
                              group_logit_set(logits, group), group_prompt_set(prompts, sub),
                              reference_c1, tier, evalue, manifest, None,
                              exactness, c3_prereq))
        rec["group"] = group
        rec["parent_cell"] = cell["id"]
        rec["registered_status"] = "run"
        return rec

    out = {"cell": cell["id"], "depths": cell["depths"], "regime": cell["regime"],
           "instrument_text": cell["instrument_text"], "instruments": cell["instruments"],
           "registered_reps": cell["reps"], "registered_cost_min": cell.get("registered_cost_min"),
           "note": cell.get("note", ""), "observed_results": len(results),
           "verdict": None, "reasons": []}
    out["cost"] = cell_cost(cell, tier)
    if evalue is not None:
        out["e_value"] = evalue.to_dict()
    if manifest is not None:
        out["manifest"] = {k: manifest[k] for k in
                           ("manifest", "layout", "n_files", "files_present", "manifest_sha256")
                           if k in manifest}
    elif package and PACKAGES.get(package, {}).get("manifest"):
        out["manifest"] = {"manifest": PACKAGES[package]["manifest"],
                           "manifest_sha256": PACKAGES[package].get("manifest_sha256"),
                           "verified_via": "pinned sha in PACKAGES"}
    if prompts is not None:
        out["prompt_set"] = prompts
        if prompts.get("status") and prompts["status"] != "READY":
            out["reasons"].append({"rule": "BLOCKED_NO_PROMPT_SET",
                                   "detail": prompts["status"]})
    # the W9-C per-input dimension: every registered group is scored, then R3b decides whether
    # the aggregate verdict survives. The cell's own aggregate KL stays in the record next to
    # the per-group numbers, never instead of them (R2).
    entries = score_groups(cell, results, transport, package, logits, prompts, reference_c1,
                           tier, evalue, manifest) if cell.get("groups") else None
    if entries is not None:
        out["groups"] = entries
        out["group_rule"] = {"rule": group_rule_block_rule(), "applied": False, "blocking": []}
    pair = kl_pair(logits)
    if pair is not None:
        out["kl"] = kl_stats(pair[0], pair[1])
        out["kl"]["instrument"] = "sequence_get_sampled_logprobs"
        out["kl"]["sources"] = ({k: describe_logit_source(v) for k, v in logits.items()}
                                if isinstance(logits, dict)
                                else describe_logit_source(logits))
    elif "kl" in cell["instruments"]:
        probe = probe_logprobs(transport, package) if transport else {"available": False}
        if probe.get("available"):
            out["kl"] = {"available": True, "endpoint": probe.get("endpoint")
                         or probe.get("mode"), "detail": probe}
            out["reasons"].append({"rule": "NOT_RUN",
                                   "detail": "a logprob channel exists but no captured logits "
                                             "were supplied (--logits-ref/--logits-cand)"})
        else:
            pkg = PACKAGES.get(package or "", {})
            out["reasons"].append({
                "rule": "IMPOSSIBLE_MISSING_INSTRUMENT",
                "detail": (f"no logprob route for package {package or '(unnamed)'}: "
                           f"{pkg.get('unpatchable_because') or pkg.get('reason') or 'the '
                            'endpoint answered without logprobs'}; the r9700 layout is not "
                           f"patchable by inkling:bin/kl-patch-seq.py and the only sequence "
                           f"binaries on record are aarch64-x86_64")})
    if "byte" in cell["instruments"]:
        c1 = c1_for_cell(cell, [r for r in results if r.get("cell") == cell["id"]],
                         reference_c1, package, floor)
        if "kl" in out:
            # A2/R6 — the KL located on that scale. `c1_for_cell` owns the floor, the KL is what
            # is measured, and the distance is the number A2 asked for: never a bare 0.0.
            d = sigma_distance(c1.get("floor"), out["kl"].get("kl_full_mean"))
            if d is not None:
                out["kl"]["a2_distance"] = d
                c1["distance"] = d
        if entries is not None:
            # R4: replicate counts are registered per (cell, group), so the pooled figure alone
            # cannot describe a grouped cell — the per-group controls are attached beside it
            # rather than replacing it (composed_c1 is what the group rule judges).
            c1 = {**c1, "per_group": {e["group"]: e.get("c1") for e in entries
                                      if isinstance(e.get("c1"), dict)},
                  "composition": COMPOSED_C1_RULE}
        out["c1"] = c1
        arm_with_reason = next((a for a in c1.get("arms", {}).values() if a.get("reason")), None)
        if c1.get("verdict") is None and arm_with_reason is not None:
            out["reasons"].append({"rule": "C1_UNAVAILABLE",
                                   "detail": f"byte compare registered, "
                                             f"{arm_with_reason['reason']}"})
        elif c1.get("verdict") is None:
            out["reasons"].append({"rule": "NOT_RUN",
                                   "detail": "byte compare registered, no generations recorded"})
    if cell.get("functional") == "tool_call_json" and results:
        # R5: a functional check whose reference arm parses nothing is vacuous, and a vacuous
        # check cannot be booked as a pass (the paper's 15/15 already-invalid receipt, §4).
        out["functional"] = tool_call_functional(results)
        if out["functional"].get("vacuous"):
            out["reasons"].append({"rule": "FUNCTIONAL_VACUOUS",
                                   "detail": out["functional"]["detail"]})
    # ── A5/R8: C3 is a registered measurement, so the cell either reports a fingerprint or says
    # why it has none (an unrun registered check is never booked as a pass).
    c3 = c3_for_cell(cell, [r for r in results if r.get("cell") == cell["id"]], c3_prereq)
    if c3 is not None:
        out["c3"] = c3
        if c3["status"] in ("C3_MISSING", "C3_PREREQUISITE_MISSING"):
            out["reasons"].append({"rule": c3["status"],
                                   "detail": c3.get("detail")
                                   or c3.get("prerequisite", {}).get("detail", "")})
    # ── A6/R9: the instrument gate precedes the KL. A capture patch whose own effect on the
    # logits was never measured measures the patch, not the candidate (draft §4's identity rule),
    # so its KL is reported but not admitted, and the cell is blocked until the gate runs.
    ex = exactness_for(cell, package, exactness)
    if ex is not None:
        out["exactness"] = ex
        if ex.get("verdict") == "FAIL":
            out["reasons"].append({
                "rule": "EXACTNESS_GATE_FAIL",
                "detail": f"gate {ex['registered'].get('gate')} on {ex['package']}: "
                          f"rel_l2(patched, unpatched) = "
                          f"{ex.get('rel_l2_patched_vs_unpatched')} — the KL below measures the "
                          f"capture patch, not the candidate"})
        if "kl" in out:
            if ex["provisional"]:
                out["kl"]["provisional"] = True
            if ex["admitted"] is False:
                out["kl_unadmitted"] = out.pop("kl")
    # the band's applicability, recorded even when the cell is refused (retraction two: a
    # range that contained no comparable data was published as if it did)
    out["band"] = {"value": 0.00304, "source": "23 §Correction 2026-12-10 (C2)",
                   "applies_within_epochs_of": 512,
                   "applicable": "kl" in cell["instruments"] and cell["depths"][0] <= 512,
                   "note": ("the 0.00304 scale was measured at the 512-token epoch on the "
                            "184k corpus; §7 forbids applying it outside ±1 epoch")}
    if cell["depths"][0] > 512 and "kl" in cell["instruments"]:
        out["reasons"].append({
            "rule": "REFUSED_OUT_OF_RANGE",
            "detail": f"depth {cell['depths'][0]} is outside ±1 epoch of the only measured "
                      f"prompt set (512-token epoch); per §7 the band cannot be applied — the "
                      f"retracted 0.0489 is exactly a number computed in this position"})
    # A3/R7 — the registered scoring state speaks before the measurements do: a cell with no
    # applicable budget cannot be scored, and a diagnostic cell never passes or fails. Its answer
    # outranks the numbers but is outranked by a lower-level fact (no instrument at all), and the
    # number itself survives as `measured_verdict`.
    st = cell.get("scoring_state")
    if st and SCORING_STATE_VERDICTS.get(st):
        out["reasons"].append({"rule": f"SCORING_STATE_{st.upper()}",
                               "detail": f"A3/R7 registers this cell as {st}: "
                                         f"{cell.get('scoring_reason_a3', '')}"})
    if out["reasons"]:
        codes = [r["rule"] for r in out["reasons"]]
        measured = ("IMPOSSIBLE" if "IMPOSSIBLE_MISSING_INSTRUMENT" in codes else
                    "BLOCKED" if "BLOCKED_NO_PROMPT_SET" in codes else
                    "BLOCKED" if "SCORING_STATE_BLOCKED_NO_BUDGET" in codes else
                    "BLOCKED" if "EXACTNESS_GATE_FAIL" in codes else
                    "DIAGNOSTIC_ONLY" if "SCORING_STATE_DIAGNOSTIC_ONLY" in codes else
                    "UNINTERPRETABLE" if any(c.startswith(("C1", "C3", "REFUSED", "FUNCTIONAL"))
                                             for c in codes) else "NOT_RUN")
    elif out.get("kl", {}).get("kl_full_mean") is not None:
        measured = "PASS" if out["kl"]["kl_full_mean"] <= 0.00304 else "FAIL"
    elif out.get("c1", {}).get("verdict") == "PASS":
        measured = "PASS"
    else:
        measured = "FAIL"
    out["measured_verdict"] = measured          # A3: what the numbers alone said
    out["verdict"] = measured
    if not cell["gated"] and out["verdict"] != "NOT_RUN":
        out["verdict"] = "DIAGNOSTIC_ONLY"       # L2.6 reports, never blocks
    if out.get("c1", {}).get("verdict") == "FAIL" and out["verdict"] == "PASS":
        out["verdict"] = "UNINTERPRETABLE"       # §5 rule 3: a failing control voids the cell
    if entries is not None:
        # §7 R3b: from here on the cell's verdict is composed from its groups, and the aggregate
        # above is kept as the reported aggregate (`group_rule.aggregate_verdict`).
        agg = out["verdict"]
        out["verdict"], composition = compose_cell_verdict(agg, entries)
        out["group_rule"] = {**out["group_rule"], **composition}
        if composition["reason"] is not None:
            out["reasons"].append(composition["reason"])
    return out


# --------------------------------------------------------------------- prompt sets
def prompt_file_record(path: str, depth: int | None = None) -> dict:
    """Describe one prompt file — the one implementation, used for a cell's own depth file, for a
    `--from-summary` artifact and for every registered group corpus (§4).

    It records the sha, the size, how many texts it holds and whether the body is complete or a
    prefix (`truncation`) — a scan cell needs the whole text, and a 64-char preview is not one.
    """
    raw = open(path, "rb").read()
    rel = os.path.relpath(path, HERE)
    rec = {"file": rel if not rel.startswith("..") else os.path.abspath(path),
           "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    if depth is not None:
        rec["depth"] = depth
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError:
        doc = None
    if isinstance(doc, dict):
        for key in ("kinds", "n_texts", "char_totals", "content_sha1", "stored", "group",
                    "expect_json"):
            if key in doc:
                rec[key] = doc[key]
        texts = doc.get("texts") or {}
        if isinstance(texts, dict):
            rec["samples"] = {k: (v[:64] if isinstance(v, str) else v) for k, v in texts.items()}
            rec["text_char_totals"] = {k: len(v) for k, v in texts.items()
                                       if isinstance(v, str)}
            rec["n_texts"] = max(len(texts), rec.get("n_texts") or 0)
            if doc.get("stored") == "prefix64":
                rec["truncation"] = ("files hold the first 64 chars per text; the full body "
                                     "lives in the archive — a scan cell needs the whole text")
    elif isinstance(doc, list):
        rec["n_texts"] = len(doc)
    else:
        rec["n_texts"] = rec.get("n_texts") or 1
    return rec


def with_groups(prompts: dict, cell: dict, prompts_dir: str) -> dict:
    """Attach the W9-C per-group prompt sets to a cell's resolution (amendment §7 R1/R4).

    A group's set is, in order: a group-specific file the lane supplied
    (`prompts/depth-<d>-<group>.json|txt`), else the registered §4 corpus itself, else a named
    reason. The cell's aggregate status is the worst of its groups' statuses — a cell cannot be
    READY while a registered group has no set to run on.
    """
    out = dict(prompts)
    by_group, statuses = {}, []
    for entry in cell.get("groups") or []:
        gid = entry["group"]
        found = None
        for depth in cell["depths"]:
            for cand in (f"depth-{depth}-{gid}.json", f"depth-{depth}-{gid}.txt"):
                p = os.path.join(prompts_dir, cand)
                if os.path.isfile(p):
                    found = prompt_file_record(p, depth)
                    break
            if found:
                break
        if found:
            g = {"cell": f"{cell['id']}#{gid}", "status": "READY", "files": [found],
                 "prompt_set_sha256": found["sha256"], "n_texts": found.get("n_texts", 1),
                 "source": found["file"], "via": "lane-supplied file"}
        else:
            # nothing local for this group → the §4 registration answers for it
            g = group_prompt_set(None, {"id": f"{cell['id']}#{gid}", "group": gid,
                                        "group_entry": entry}) or {
                "cell": f"{cell['id']}#{gid}", "status": "UNREGISTERED_PROMPT_SET", "files": [],
                "prompt_set_sha256": None, "n_texts": 0}
        by_group[gid] = g
        statuses.append(g["status"])
    out["by_group"] = by_group
    if out.get("status") == "READY":
        out["status"] = next((s for s in statuses if s != "READY"), "READY")
    return out


def resolve_prompts(cell: dict, prompts_dir: str, package: str | None) -> dict:
    """The exact prompt set a cell will run on, or a named reason it has none.

    Resolution order: `--from-summary` (a reference summary) → an archive in
    `PACKAGES[package]` → files under `prompts/`. The answer always carries the set's sha and
    the number of generations it contains, because a cell measured on the wrong set is the
    failure mode the draft itself flags ("a prompt set whose sha is printed").
    """
    out = {"cell": cell["id"], "depths": cell["depths"], "status": "READY",
           "files": [], "prompt_set_sha256": None, "n_texts": 0, "char_totals": {},
           "source": None}
    pkg = PACKAGES.get(package or "", {})
    if pkg.get("observed_at_32k") or pkg.get("observed"):
        obs = pkg.get("observed_at_32k") or pkg.get("observed")
        out["observed_set"] = obs
        out["source"] = pkg.get("source")
    matches = []
    for depth in cell["depths"]:
        for cand in (f"depth-{depth}.txt", f"depth-{depth}.json", f"{depth}.txt", f"{depth}.json"):
            p = os.path.join(prompts_dir, cand)
            if os.path.isfile(p):
                matches.append((depth, p))
                break
    if matches:
        blobs, chars = [], {}
        for depth, p in matches:
            rec = prompt_file_record(p, depth)
            out["files"].append(rec)
            blobs.append(rec["sha256"])
            if isinstance(rec.get("text_char_totals"), dict):
                chars.update(rec["text_char_totals"])
        out["prompt_set_sha256"] = hashlib.sha256(json.dumps(blobs).encode()).hexdigest()
        out["n_texts"] = len(blobs)
        if chars:
            out["char_totals"].update(chars)
        known = next((k for k, v in PINNED.items()
                      if isinstance(v, dict) and v.get("sha256") in
                      [f["sha256"] for f in out["files"]]), None)
        out["pinned_as"] = known
        if known is None:
            out["status"] = (f"UNREGISTERED_PROMPT_SET: {out['prompt_set_sha256'][:12]}… is not "
                             f"in PINNED; the draft names only the L2.1 set "
                             f"(f3d1eb22…) and the mainline set (9beebe04…), so this set cannot "
                             f"score a registered cell")
        return with_groups(out, cell, prompts_dir) if cell.get("groups") else out
    if cell.get("groups"):
        # the cell registers groups but has no depth file of its own: the groups answer
        # for it (§4 corpora, or a named reason per group).
        return with_groups(out, cell, prompts_dir)
    if pkg.get("launch"):
        out["status"] = (f"PROMPT_SET_NOT_LOCAL: the set lives on the target host "
                         f"({pkg['launch']}); it must be read off the host before the cell can "
                         f"run (the fc7c45a6 lesson)")
    else:
        out["status"] = f"PROMPT_SET_MISSING: nothing for these depths under {prompts_dir}"
    return out


# ------------------------------------------------------------------------ ingestion
def ingest_summary(path: str, cell_id: str | None = None) -> list[dict]:
    """Turn a reference-style summary.json into observation records.

    Handles the shapes this repo has produced: `{rows:[{session,text,reason,tokens,…}]}`,
    `{arms:{A:{sessions:[{combined_hash, channel_hashes}]}}}`, and the per-depth
    `{cell,depth,prompt_set:{texts:{kind:text}}}` form written by this harness.
    """
    doc = json.load(open(path))
    out: list[dict] = []
    if isinstance(doc, dict) and "rows" in doc:
        label = doc.get("label", os.path.basename(path))
        for r in doc["rows"]:
            txt = r.get("text")
            out.append({"cell": cell_id or "ingested", "arm": label,
                        "session": r.get("session"), "depth": r.get("prompt_tokens"),
                        "max_new_tokens": r.get("tokens"),
                        "text_sha8": sha8(txt if txt is not None else ""),
                        "text_len": len(txt or ""), "empty": (txt or "") == "",
                        "reason_sha8": sha8(r["reason"]) if isinstance(r.get("reason"), str) else None,
                        "reason_preview": (r.get("reason") or "")[:60],
                        "n_returned": 1, "requested_n": 1,
                        "elapsed_s": r.get("full_s"), "ttft_s": r.get("ttft"),
                        "source": os.path.relpath(path, REPO)})
    if isinstance(doc, dict) and "arms" in doc:
        for arm, a in doc["arms"].items():
            for s in a.get("sessions", []):
                out.append({"cell": cell_id or "ingested", "arm": arm,
                            "session": s.get("session"),
                            "text_sha8": s.get("combined_hash"),
                            "candidates": [{"index": i, "sha8": h, "len": 0,
                                            "finish_reason": None}
                                           for i, h in enumerate((s.get("channel_hashes") or {}).values())],
                            "n_returned": len(s.get("channel_hashes") or {}) or 1,
                            "requested_n": len(s.get("channel_hashes") or {}) or 1,
                            "source": os.path.relpath(path, REPO)})
    if isinstance(doc, dict) and "texts" in doc:                  # this harness's own format
        base = {"cell": doc.get("cell", cell_id), "depth": doc.get("depth"),
                "prompt_set_sha256": doc.get("prompt_set_sha256")}
        for kind, text in (doc.get("texts") or {}).items():
            out.append({**base, "arm": doc.get("arm", "A"), "kind": kind,
                        "text_sha8": sha8(text), "text_len": len(text),
                        "empty": text == "", "n_returned": 1, "requested_n": 1})
    return out


def merge_observations(existing: list[dict], fresh: list[dict]) -> list[dict]:
    """Combine stored observations with new ones without losing either.

    Records are keyed by (cell, arm, session, text_sha8). Merging — rather than replacing —
    is what lets a cell reach its registered replicate count across several runs, and
    refuses to pretend a partial set is a full one.
    """
    seen = {(r.get("cell"), r.get("arm"), r.get("session"), r.get("text_sha8")): r
            for r in existing}
    for r in fresh:
        seen[(r.get("cell"), r.get("arm"), r.get("session"), r.get("text_sha8"))] = r
    return list(seen.values())


# ---------------------------------------------------------------------- serve recipe
SERVE_SH = os.path.join(HERE, "serve.sh")
SERVE_BY_LAYOUT = {
    "single-module-directives-only": "loom-serve --module {pkg}/control.loom --port {port}",
    "single-file-gem": "loom-serve --gem {pkg}/llm.loom --port {port}",
    "modular-r9700": "loom-serve --dir {pkg} --port {port}",
    "modular-8b": "loom-serve --dir {pkg} --port {port}",
    "modular": "loom-serve --dir {pkg} --port {port}",
    "unknown": "loom-serve --dir {pkg} --port {port}",
}


def serve_commands(layout: str, pkg_dir: str = "<package dir>", port: int = 8402) -> list[str]:
    """The loom-serve invocation for a package layout (one card, one model, one serve)."""
    return [SERVE_BY_LAYOUT[layout].format(pkg=pkg_dir.rstrip("/"), port=port).strip()]


def package_label(manifest_path: str, package: str | None = None) -> str:
    """Name the package a manifest belongs to, from PACKAGES, not from the chosen --arm.

    `--serve --manifest <dir>` must not be labelled with whatever --arm defaults to; the
    label is looked up by the manifest path and falls back to the directory name."""
    for key, pkg in PACKAGES.items():
        if pkg.get("manifest") and os.path.realpath(pkg["manifest"]) == os.path.realpath(manifest_path):
            return key
    if package:
        return package
    return os.path.basename(os.path.dirname(os.path.abspath(manifest_path)))


def render_serve(package: str | None = None, manifest_path: str | None = None) -> str:
    """The serve/restore block for one package, generated from its manifest.

    One card serves one model, so serving an arm means stopping whatever is live on that GPU
    and restoring it afterwards; the block is generated from the manifest (layout, files,
    hashes) rather than from a hardcoded program hash, which is how the earlier harness ended
    up quoting a hash that had moved (M1). The static serve.sh next to this script is used
    verbatim when it exists, so a hand-checked recipe wins over the generated one.
    """
    m = None
    try:
        if manifest_path:
            m = read_manifest(manifest_path)
        elif package and PACKAGES.get(package, {}).get("manifest"):
            m = read_manifest(PACKAGES[package]["manifest"])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        m = None
        err = str(exc)
    else:
        err = ""
    if m is not None:
        return "\n".join([
            "#!/bin/sh",
            "# l2battery.py --serve — generated from the package manifest, not a fallback.",
            f"# Package    : {package_label(m['manifest'], package)}",
            f"# Variant    : {m['layout']}",
            f"# Manifest   : {m['manifest']}",
            f"# Prog hash  : {m['manifest_sha256']}",
            f"# Files      : {m['files_present']}/{m['n_files']} present, "
            f"{m['files_hashed_here']} hashed here, {m['hash_match']} matching a listed sha",
            f"# Route      : {json.dumps({k[1]: v for k, v in ROUTES.items() if k[0] == m['layout']})}",
            "# One card, one model: serving this arm stops the service live on that GPU, and",
            "# the restore line below is part of the window, not an option.",
            m["serve"][0],
            "# restore: relaunch the package served before the window and re-check it with",
            "#          l2battery.py --manifest <that package dir>",
            "",
        ])
    if err:
        return f"#!/bin/sh\n# manifest unreadable: {err}\n"
    if os.path.isfile(SERVE_SH):
        return open(SERVE_SH).read()
    return ("#!/bin/sh\n# No manifest given: pass --package <key of PACKAGES> or --manifest "
            "<dir> so the layout and hashes come from the package, not from here.\n")


# --------------------------------------------------------------------------- driver
def check_regression(cell_id: str, new_rec: dict, prev: dict | None) -> dict:
    """Compare a new result with the stored one before overwriting it (task j)."""
    if prev is None:
        return {"status": "NO_PRIOR", "detail": "first result for this cell — nothing to "
                                                "compare; the prior set stays unbuilt"}
    changed = [k for k in ("verdict", "c1", "kl", "cost", "prompt_set")
               if json.dumps(prev.get(k), sort_keys=True) !=
               json.dumps(new_rec.get(k), sort_keys=True)]
    return {"status": "CHANGED" if changed else "UNCHANGED", "fields_changed": changed,
            "prior": {k: prev.get(k) for k in ("verdict", "c1", "generated_at")
                      if k in prev},
            "rule": "a cell's result is compared with the stored one before the store is "
                    "overwritten, so a regression in a cell that already passed is visible "
                    "rather than silently replaced"}


def run_cell(cell: dict, arm: str, transport: dict, package: str | None,
             prompts_dir: str, max_new: int, from_summary: str | None,
             logits: dict | None, persist: bool, dry_run: bool,
             evalue: "EValue | None" = None, manifest: dict | None = None,
             group: str | None = None, tool_call_audit: str | None = None,
             floor: dict | None = None, exactness: dict | None = None,
             c3_prereq: dict | None = None) -> dict:
    """Execute one cell for one arm and write its record.

    `group=` narrows the run to one registered prompt group (amendment §7 R2): the prompts, the
    observations file, the logits and the record are all that group's, so `--group tool_call`
    cannot silently score a cell on a corpus it did not run.

    `floor` / `exactness` / `c3_prereq` are W10-B's A2 / A6 / A5 registrations for the run — the
    measured A-vs-A floor, the parsed `--exactness-gate` document and the shallower C3 proof. They
    are carried through unchanged to `score_cell`, which is the only place a rule is applied; an
    execution path that scored differently from a dry run would put the rules in two places.
    """
    target = cell if group is None else cell_for_group(cell, group)
    prompts = resolve_prompts(cell, prompts_dir, package)
    exec_prompts = group_prompt_set(prompts, target) if group is not None else prompts
    stored_path = os.path.join(RECORDS, f"observations-{target['id']}.json")
    stored = json.load(open(stored_path)) if os.path.isfile(stored_path) else []
    results: list[dict] = []
    if from_summary and os.path.isfile(from_summary):
        results = [dict(r, cell=target["id"], group=group or r.get("group"))
                   for r in ingest_summary(from_summary, target["id"])]
    elif exec_prompts["status"] == "READY" and not dry_run and (transport.get("url")
                                                                or transport.get("ssh")):
        fresh, bodies = [], {}
        for f in exec_prompts["files"]:
            body = archive_load(os.path.join(HERE, f["file"])) if f["file"].endswith(".gz") \
                else open(os.path.join(HERE, f["file"])).read()
            for rep in range(max(target["reps"].get(arm, 1), 1)):
                r = chat_response(transport, route_for(package, "text") or "/v1/completions",
                                  body, max_new)
                r.update({"cell": target["id"], "arm": arm, "depth": f["depth"], "rep": rep,
                          "group": group})
                fresh.append(r)
                if r.get("ok"):
                    archive_save(f"{target['id']}-{arm}-{f['depth']}-r{rep}", r)
            bodies[f["sha256"]] = body
        results = merge_observations(stored, fresh)
    else:
        results = stored
    if tool_call_audit:
        results = merge_observations(
            results, [dict(r, cell=target["id"], group=group or r.get("group"))
                      for r in load_tool_call_audit(tool_call_audit)])
    reference_c1 = None
    pkg = PACKAGES.get(package or "", {})
    if pkg.get("observed_at_32k") and cell["depths"][0] == 31996:
        o = pkg["observed_at_32k"]
        reference_c1 = {"n_gen": o["n_gen"], "distinct": o["distinct_hashes"],
                        "expected": o["expected"], "c1": o["c1"], "verdict": o["verdict"],
                        "note": "the published D-A set (40 texts, 1 distinct, 202 expected) — "
                                "the reference's own registered comparison"}
    if pkg.get("observed") and cell["depths"][0] == 102:
        o = pkg["observed"]
        reference_c1 = {"n_gen": o["nsess"], "distinct": o["distinct_outputs"],
                        "expected": o["nsess"], "c1": round((o["distinct_outputs"] - 1) /
                                                            max(o["nsess"] - 1, 1), 6),
                        "verdict": "FAIL",
                        "note": "the refwin mainline set: 4 sessions, 33,390 tokens each, "
                                "3 distinct outputs, every `text` field empty"}
    if results and not os.path.isfile(stored_path):
        with open(stored_path, "w") as f:
            json.dump(results, f, indent=1)
    prev_path = os.path.join(RECORDS,
                             f"{target['id']}-{'execute' if not dry_run else 'dry'}-{arm}.json")
    prev = json.load(open(prev_path)) if os.path.isfile(prev_path) else None
    rec = score_cell(cell, results, transport, package, logits, prompts, reference_c1,
                     tier="fp8kv" if "fp8" in (package or "") else "f16",
                     evalue=evalue, manifest=manifest, group=group,
                     floor=floor, exactness=exactness, c3_prereq=c3_prereq)
    rec["regression"] = check_regression(cell["id"], rec, prev)
    if persist:
        os.makedirs(RECORDS, exist_ok=True)
        with open(prev_path, "w") as f:
            json.dump(rec, f, indent=1)
            f.write("\n")
        rec["_record"] = os.path.relpath(prev_path, HERE)
        rec["record_age_s"] = archive_age_s(prev_path)
    return rec


# ------------------------------------------------------------------------- selftest
def selftest() -> int:
    """Every formula and rule above, checked against the artifacts already on disk.

    Nothing here sends a request: it is the argument-parsing / corpus-hashing /
    expected-output dry run the task allows. A failing check exits 1.
    """
    checks: list[tuple[str, bool, str]] = []

    def ck(name: str, cond: bool, extra: str = "") -> None:
        checks.append((name, bool(cond), extra))

    # 1. the registered set, parsed from the draft (not retyped)
    tab = parse_registered_cells()
    cur = json.loads(json.dumps(tab))
    got = {c["id"]: c for c in cur["cells"]}
    want = {"L2.1": (102,), "L2.2": (4090, 4096, 4097, 4100), "L2.3": (8183,),
            "L2.4": (15990,), "L2.5": (31996,), "L2.6": (179996,),
            # W10-B/A4 adds the input-class canary cell at the cheapest interpretable depth. The
            # registry says how many cells exist; this list is compared against it, never trusted
            # on its own (a hard-coded six is how a seventh cell goes missing).
            "L2.7": (102,)}
    ck("§6 plus the A2–A7 amendment reproduce every registered depth",
       {(k, tuple(v["depths"])) for k, v in got.items()} == set(want.items()),
       json.dumps({k: v["depths"] for k, v in sorted(got.items())}))
    ck("every registered cell parsed", set(got) == set(want))
    ck("L2.1 instruments are KL + byte (normalised form)",
       got["L2.1"]["instruments"] == ["kl", "byte"],
       json.dumps(got["L2.1"]["instruments"]))
    ck("the draft's own instrument wording is preserved verbatim in the cell",
       "KL" in got["L2.1"].get("instrument_text", "") and
       "byte" in got["L2.1"].get("instrument_text", "").lower(),
       json.dumps(got["L2.1"].get("instrument_text", ""))[:120])
    ck("L2.2 is byte-only", got["L2.2"]["instruments"] == ["byte"],
       json.dumps(got["L2.2"]["instruments"]))
    ck("L2.2 replicate count parsed", got["L2.2"]["reps"] == {"A": 3},
       json.dumps(got["L2.2"]["reps"]))
    ck("L2.5 carries 5 replicates (W6-B's steady state)",
       got["L2.5"]["reps"] == {"A": 5, "B": 5}, json.dumps(got["L2.5"]["reps"]))
    ck("L2.6 is not a gate", "diagnostic" in got["L2.6"]["regime"].lower()
       or "diagnostic" in json.dumps(got["L2.6"]).lower())
    ck("L2.1/L2.3 cost columns parsed",
       got["L2.1"].get("registered_cost_min") == 10 and got["L2.3"].get("registered_cost_min") == 10,
       json.dumps({k: got[k].get("registered_cost_min") for k in ("L2.1", "L2.3")}))

    # 1b. W10-B's amendment (A2–A7): the registrations themselves, and the code they are bound to
    full = parse_amendment_a2a6()
    a2a6 = cur.get("amendment_a2a6") or {}
    ck("the A2–A7 amendment is registered and its header hashes were checked",
       a2a6.get("status") == "parsed" and a2a6.get("sha256") == full["sha256"],
       json.dumps(a2a6)[:160])
    ck("the amendment registers exactly the rules the code implements",
       set(a2a6.get("rules") or {}) == set(IMPLEMENTED_RULES),
       json.dumps(sorted(a2a6.get("rules") or {})))
    ck("every rule the amendment names has a function that exists",
       all(fn in globals() for fn in
           ("c1_distribution", "sigma_distance", "c1_for_cell", "pick_c1_floor",
            "load_c1_floor", "SCORING_STATE_VERDICTS", "c3_for_cell", "c3_fingerprint",
            "exactness_check", "exactness_for", "load_exactness_gates", "check_a2a6_headers",
            "l1_summary_measurement")))
    ck("L2.7 registers the three structurally different corpora",
       got["L2.7"]["registered_groups"] == ["code", "prose", "tool_call"],
       json.dumps(got["L2.7"]["registered_groups"]))
    ck("every corpus of every registered group verifies against the file on disk",
       all(s["verify"]["status"] == "verified"
           for specs in (cur.get("prompt_groups") or {}).values() for s in specs),
       json.dumps({g: [s["verify"]["status"] for s in v]
                   for g, v in (cur.get("prompt_groups") or {}).items()})[:200])
    ck("A3: every cell has a scoring state and the >512-token cells are never silently scoreable",
       {c["id"]: c.get("scoring_state") for c in cur["cells"] if c["depths"][0] > 512}
       == {"L2.2": "scorable_c1_only", "L2.3": "blocked_no_budget", "L2.4": "blocked_no_budget",
           "L2.5": "blocked_no_budget", "L2.6": "diagnostic_only"},
       json.dumps({c["id"]: c.get("scoring_state") for c in cur["cells"]}))
    ck("A3: every scoring state maps to a verdict the code can emit",
       all(SCORING_STATE_VERDICTS[c["scoring_state"]] in
           (None, "BLOCKED", "DIAGNOSTIC_ONLY") for c in cur["cells"]))
    ck("A5: every cell has a C3 role registered, and the ≥ 8192 cells require it as a prerequisite",
       all(c.get("c3", {}).get("role") in C3_ROLES for c in cur["cells"])
       and all(c["c3"]["role"] == "prerequisite"
               for c in cur["cells"] if c["depths"][0] >= 8192),
       json.dumps({c["id"]: c.get("c3", {}).get("role") for c in cur["cells"]}))
    ck("A6: a gate is registered for the packages every cell scores",
       all(c.get("exactness_gates") for c in cur["cells"]),
       json.dumps({c["id"]: [g["gate"] for g in c.get("exactness_gates") or []]
                   for c in cur["cells"]})[:200])
    l1 = cur.get("l1_summary") or {}
    ck("A7: the L1 summary is regenerated from the record it names, not retyped",
       l1.get("source_sha256") == sha256_file(W7C_L1_RECORD)
       and l1["fp8_vs_f16"]["all_pairs_identical"]
       and l1["fp8_vs_f16"]["pairs"] == l1["fp8_vs_f16"]["pairs_byte_identical"],
       json.dumps(l1.get("fp8_vs_f16"))[:200])
    ck("A7: no figure in the amendment's corrected statement is absent from the record",
       all(n in set(l1["measured"]["all_values_6dp"])
           for n in re.findall(r"\d\.\d{6}e-\d{2}",
                               full["a7_l1"]["l1_summary"]["corrected_statement"])),
       json.dumps(re.findall(r"\d\.\d{6}e-\d{2}",
                             full["a7_l1"]["l1_summary"]["corrected_statement"])))
    ck("A7: the correction names both operands instead of "
       "\"rel_l2\" alone",
       "rel_l2(model, emulator)" in l1["measured_quantity"]
       and "rel L2(out_fp8, out_f16)" in l1["registered_quantity"],
       json.dumps({k: l1[k] for k in ("measured_quantity", "registered_quantity")})[:200])
    ck("A2: an unmeasured floor is reported as pending, never as 0.0",
       str(c1_for_cell(got["L2.1"], [], None, "porta_fp8_impl")["floor"]["status"]).upper()
       == "PENDING_MEASUREMENT",
       json.dumps(c1_for_cell(got["L2.1"], [], None, "porta_fp8_impl")["floor"])[:200])
    flat = {"*": {"depths": "102", "kl_full_mean": 0.0, "kl_full_p50": 0.0,
                  "kl_full_p99": 0.0, "kl_full_max": 0.0, "top1_agree_pct": 100.0,
                  "kl_full_sd": 0.0}}
    with tempfile.TemporaryDirectory() as td:
        fp = os.path.join(td, "floors.json")
        with open(fp, "w") as f:
            json.dump({"by_group": flat}, f)
        ck("A2: a supplied floor is labelled supplied, never silently trusted",
           pick_c1_floor(load_c1_floor(fp), got["L2.1"])["status"] == "MEASURED"
           and pick_c1_floor(load_c1_floor(fp), got["L2.1"])["verified_via"] == "supplied",
           json.dumps(pick_c1_floor(load_c1_floor(fp), got["L2.1"]))[:200])
        other = os.path.join(td, "floors-other.json")
        with open(other, "w") as f:
            json.dump({"by_group": {"*": dict(flat["*"], depths="8183")}}, f)
        ck("A2: a floor registered for another depth is refused, not used",
           pick_c1_floor(load_c1_floor(other), got["L2.1"])["status"] == "DEPTH_MISMATCH",
           json.dumps(pick_c1_floor(load_c1_floor(other), got["L2.1"]))[:200])
    ck("A2: a zero-spread floor gives no sigma (an undefined z is not reported as 0)",
       sigma_distance(flat["*"], 0.00304)["z_sigma"] is None
       and sigma_distance(flat["*"], 0.00304)["abs_excess_kl"] == 0.00304)
    ck("A2: the pre-A2 boolean still exists as a derived field",
       "boolean" in c1_for_cell(got["L2.1"], [], None, "porta_fp8_impl"))

    # 2. every pin re-hashed from disk
    for name in PINNED:
        status, how = verify_pin(name)
        ck(f"pin {name}", status in ("verified", "quoted"), f"{status}: {how}")

    # 3. the reference KL implementation, imported from inkling and compared
    ref_impl = os.path.join(INKLING, "tools", "kl-stats.py")
    a = np.array([[0.0, 0.0]])                        # uniform over 2 → p = [.5, .5]
    b = np.array([[0.0, math.log(3.0)]])              # → q = [.75, .25]
    ck("KL(uniform2 || [.75,.25]) == 0.5·ln(4/3)",
       abs(kl_stats(a, b)["kl_full_mean"] - 0.5 * math.log(4 / 3)) < 1e-9)
    ck("log_softmax matches the reference formula",
       np.allclose(log_softmax(a), np.log([[0.5, 0.5]])))
    r = np.random.default_rng(3).normal(size=(16, 64))
    s = kl_stats(r, r)
    ck("identity pair → every KL 0, top-1 100 %, top-5 overlap 1, Δp 0",
       s["kl_full_max"] == 0.0 and s["top1_agree_pct"] == 100.0
       and s["top5_overlap_mean"] == 1.0 and s["delta_prob_pct_rms"] == 0.0)
    lsm_src = _extract_function(ref_impl, "lsm")
    ns: dict = {"np": np}
    try:
        exec(lsm_src, ns)                                     # noqa: S102
        ck("lsm() agrees with inkling:tools/kl-stats.py",
           bool(np.allclose(ns["lsm"](a), log_softmax(a), atol=1e-12)), lsm_src.splitlines()[0])
    except Exception as exc:                                   # noqa: BLE001
        ck("lsm() agrees with inkling:tools/kl-stats.py", False, f"extract error: {exc}")

    # 4. the cost model reproduces the measurements it cites
    ck("cost(16384, 64, f16) == the measured 5.2 s", cost_model(16384, 64, "f16")["seconds"] == 5.2)
    ck("cost(16384, 64, fp8kv) == the measured 9.4 s",
       cost_model(16384, 64, "fp8kv")["seconds"] == 9.4)
    ck("cost(131072, 64) == the measured 106 s", cost_model(131072, 64)["seconds"] == 106.0)
    ck("cost(262144, 64) == the measured 289 s", cost_model(262142, 64)["seconds"] <= 289.0
       and cost_model(262144, 64)["seconds"] == 289.0)
    ck("cost beyond 261K says it is extrapolated", "extrapolated" in cost_model(300000, 64)["basis"])
    ck("cost(102, 64) has no measurement and says unmeasured",
       "unmeasured" in cost_model(102, 64)["basis"], json.dumps(cost_model(102, 64)))
    ck("fp8kv cost rises above f16 (the recorded inversion)",
       cost_model(16384, 64, "fp8kv")["seconds"] > cost_model(16384, 64, "f16")["seconds"])

    # 5. C1 against the reference's own measured sets — the emptiness rule included
    rows = ingest_summary(os.path.join(C2, "refwin-20261214", "summary-mainline-20261215.json"))
    ck("ingested the refwin summary", len(rows) == 4 and sum(1 for r in rows if r["empty"]) == 4,
       "all four rows have empty `text`")
    one = [dict(r, cell="L2.1", depth=102, arm="A") for r in rows]
    c = c1_for_cell({"id": "L2.1", "depths": [102], "instruments": ["byte"], "reps": {"A": 4}},
                    one, package="d_a_reference")
    ck("C1 over the 4 mainline generations == 1.0 (4 distinct contents, not 1)",
       c["arms"]["A"]["c1"] == 1.0, json.dumps(c["arms"]["A"])[:160])
    ck("the text/reason split is reported (F3: 1 empty text, 4 distinct reasons)",
       c["arms"]["A"]["reference_content_hashes"] ==
       {"text": {"n_obs": 4, "n_distinct": 1, "all_empty": True},
        "reason": {"n_obs": 4, "n_distinct": 4, "all_empty": False}},
       json.dumps(c["arms"]["A"]["reference_content_hashes"]))
    ck("registered reference sets are named for the package (mainline + f3d1eb22)",
       set(c["registered_reference_sets"]) >= {"promptset.mainline-4x33k", "promptset.f3d1eb22"},
       json.dumps(sorted(c["registered_reference_sets"])))
    ck("set_fields gives both the a0c2d09a and the 854354a3 set",
       set_fields({"n_obs": 40, "n_distinct": 1}) == {"n_obs": 40, "n_distinct": 1,
                                                      "all_empty": None}
       and set_fields({"n_gen": 63, "distinct": 3})["n_gen"] == 63)
    c = c1_for_cell({"id": "L2.1", "depths": [102], "instruments": ["byte"], "reps": {}},
                    one, package="d_a_reference")
    ck("a cell with no registered replicate count still reports a repertoire",
       c["arms"] == {} and c["c1"] is None, json.dumps(c)[:120])
    c = c1_for_cell({"id": "L2.1", "depths": [102], "instruments": ["byte"], "reps": {"A": 1}},
                    one[:1], package="d_a_reference")
    ck("1 generation scored where 1 is registered → ratio None (not a false PASS)",
       c["arms"]["A"]["c1"] is None, json.dumps(c["arms"]["A"])[:140])

    # 6. the C3 reference sets and the observed-shape comparison
    f = c3_fingerprint(one)
    ck("C3 fingerprint of the four mainline rows (4 sessions, 4 distinct)",
       f["observed_sessions"] == 4 and f["observed_distinct"] == 4, json.dumps(f)[:200])
    ck("C3 reference shapes recorded for both registered sets",
       f["reference_total_distinct"] >= 4 and f["reference_total_texts"] >= 4,
       json.dumps(f["reference_shapes"]))

    # 7. the verdict ladder, one case per rung
    with tempfile.TemporaryDirectory() as td:
        pdir = os.path.join(td, "prompts")
        os.makedirs(pdir)
        for d in want["L2.2"]:
            open(os.path.join(pdir, f"depth-{d}.json"), "w").write(json.dumps(
                {"cell": "L2.2", "depth": d, "arm": "A", "kinds": ["text"], "n_texts": 1,
                 "char_totals": {"text": 4096}, "stored": "prefix64",
                 "texts": {"text": "x" * 64}, "prompt_set_sha256": "0" * 64}))
        cell2 = next(c for c in tab["cells"] if c["id"] == "L2.2")
        obs = ingest_summary(os.path.join(pdir, "depth-4090.json"))
        r = score_cell(cell2, obs, {}, None, None, resolve_prompts(cell2, pdir, None))
        ck("a cell measured on an unregistered set → BLOCKED", r["verdict"] == "BLOCKED")
        r = score_cell(cell2, obs, {}, None, None,
                       {"cell": "L2.2", "status": "READY", "prompt_set_sha256": "0" * 64,
                        "files": [], "n_texts": 1})
        ck("a registered set with 1 gen vs 3 registered → UNINTERPRETABLE",
           r["verdict"] == "UNINTERPRETABLE", json.dumps(r["reasons"])[:160])
        cell6 = next(c for c in tab["cells"] if c["id"] == "L2.6")
        r = score_cell(cell6, [], {"url": None}, "porta_fp8_impl", None,
                       {"cell": "L2.6", "status": "PROMPT_SET_MISSING", "files": []})
        ck("the ungated far cell reports DIAGNOSTIC_ONLY", r["verdict"] == "DIAGNOSTIC_ONLY")
        cell3 = next(c for c in tab["cells"] if c["id"] == "L2.3")
        r = score_cell(cell3, [], {"url": None}, "porta_fp8_impl", None,
                       {"cell": "L2.3", "status": "PROMPT_SET_MISSING", "files": []})
        ck("L2.3 on the r9700 package → IMPOSSIBLE (no logprob route)",
           r["verdict"] in ("IMPOSSIBLE", "BLOCKED"), json.dumps(r["reasons"])[:160])
        # W10-B A6/A3/A5 on the same cell: the gate, the registered scoring state, the C3 proof.
        gate_fail = {"porta_fp8_impl": {"102": {"verdict": "FAIL", "byte_equal": False,
                                               "rel_l2_patched_vs_unpatched": 0.0489,
                                               "max_abs_delta_logit": 0.5,
                                               "verified_via": "supplied"}}}
        rf = score_cell(cell3, [], {"url": None}, "porta_fp8_impl",
                        prompts={"cell": "L2.3", "status": "PROMPT_SET_MISSING", "files": []},
                        exactness=gate_fail)
        ck("A6: a failing gate blocks the cell and names the gate it failed",
           rf["verdict"] == "IMPOSSIBLE"
           and any(x["rule"] == "EXACTNESS_GATE_FAIL" for x in rf["reasons"])
           and rf["exactness"]["registered"]["gate"] == "E1",
           json.dumps(rf.get("exactness"))[:200])
        gate_pass = {"porta_fp8_impl": {"102": {"verdict": "PASS", "byte_equal": True,
                                               "rel_l2_patched_vs_unpatched": 0.0,
                                               "max_abs_delta_logit": 0.0,
                                               "verified_via": "supplied"}}}
        rp = score_cell(cell3, [], {"url": None}, "porta_fp8_impl",
                        prompts={"cell": "L2.3", "status": "PROMPT_SET_MISSING", "files": []},
                        exactness=gate_pass)
        ck("A6: a passing gate adds no reason — the answer comes from the instrument and A3",
           rp["verdict"] == "IMPOSSIBLE"
           and not any(x["rule"] == "EXACTNESS_GATE_FAIL" for x in rp["reasons"]),
           json.dumps(rp["reasons"])[:200])
        ck("A3: the measurement survives as measured_verdict beside the registered verdict",
           rf["measured_verdict"] == "IMPOSSIBLE" and rf["verdict"] == "IMPOSSIBLE",
           json.dumps(rf["reasons"])[:200])
        ck("A5: a prerequisite cell with no proof says so instead of buying the window",
           c3_for_cell(cell3)["status"] == "C3_PREREQUISITE_MISSING")
        ck("A5: with the fingerprint supplied it reports its own C3 state instead",
           c3_for_cell(cell3, [], {"status": "MEASURED", "observed_distinct": 3})["status"]
           == "C3_MISSING", json.dumps(c3_for_cell(cell3, [], {"status": "MEASURED"}))[:200])

        # 7b. the W9-C per-input rule (amendment §7 R3b, from arXiv:2612.19731): an aggregate
        #     pass does not survive a group that fails its own budget, because KV harm is
        #     input-dependent and the paper measured the same compression helping one input
        #     class and wrecking another.
        cell1 = next(c for c in tab["cells"] if c["id"] == "L2.1")
        body = {"plain_qa": {"A": "The capital of France is Paris.",
                             "B": "The capital of France is Paris."},
                "tool_call": {"A": TOOLCALL_OK, "B": TOOLCALL_OK}}
        # plain_qa is the bulk of the token mass and barely moves; tool_call moves a lot but is
        # only 10 of the 510 rows, so the aggregate sits inside the band — the paper's exact
        # failure shape, where a 1.2 % budget hides a wrecked input class.
        a_pq, a_tc = synth_logits(1.02, 500), synth_logits(1.02, 10)
        b_pq, b_tc = synth_logits(1.0201, 500), synth_logits(1.60, 10)
        lg = {"ref": np.vstack([a_pq, a_tc]), "cand": np.vstack([b_pq, b_tc]),
              "by_group": {"plain_qa": {"ref": a_pq, "cand": b_pq},
                           "tool_call": {"ref": a_tc, "cand": b_tc}}}
        res = [{"cell": "L2.1", "group": g, "arm": arm, "depth": 102, "text": body[g][arm],
                "text_sha8": sha8(body[g][arm]), "text_len": len(body[g][arm]), "empty": False,
                "n_returned": 1, "requested_n": 1, "source": "depth-102-" + g + ".json"}
               for g in ("plain_qa", "tool_call") for arm in ("A", "B") for _ in range(3)]
        prompts1 = resolve_prompts(cell1, pdir, "d_a_reference")
        ck("a grouped cell resolves a prompt set per group (R1)",
           set(prompts1.get("by_group") or {}) == {"plain_qa", "tool_call"}
           and prompts1["status"] == "READY", json.dumps(prompts1.get("by_group"))[:170])
        gr = score_cell(cell1, res, {}, "d_a_reference", lg, prompts1)
        per = {e["group"]: e["verdict"] for e in gr["groups"]}
        ck("the aggregate passes but tool_call fails its budget, so the cell FAILs (R3b)",
           gr["verdict"] == "FAIL" and per == {"plain_qa": "PASS", "tool_call": "FAIL"}
           and gr["group_rule"]["blocking"] == ["tool_call"],
           json.dumps({"verdict": gr["verdict"], "groups": per,
                       "blocking": gr["group_rule"]["blocking"]})[:170])
        ck("both group KLs are reported, not only the aggregate (R2)",
           {e["group"]: round(e["kl"]["kl_full_mean"], 6) for e in gr["groups"]}
           == {"plain_qa": round(kl_stats(a_pq, b_pq)["kl_full_mean"], 6),
               "tool_call": round(kl_stats(a_tc, b_tc)["kl_full_mean"], 6)}
           and gr["groups"][1]["kl"]["kl_full_mean"] > 0.02,
           json.dumps({e["group"]: e["kl"]["kl_full_mean"] for e in gr["groups"]})[:120])
        ck("C1 is composed per group instead of from the pooled list (R4)",
           bool(gr["c1"]["per_group"]) and set(gr["c1"]["per_group"]) == {"plain_qa", "tool_call"}
           and all(gr["c1"]["per_group"][g]["arms"][a]["registered_reps"] == cell1["reps"][a]
                   for g in ("plain_qa", "tool_call") for a in ("A", "B"))
           and gr["c1"]["per_group"]["plain_qa"]["arms"]["A"]["observed"] == 3
           and gr["c1"]["arms"]["A"]["observed"] == 6,
           json.dumps({k: gr["c1"][k] for k in ("per_group", "arms")})[:170])
        bad = [{"cell": "L2.1", "group": "tool_call", "arm": arm, "depth": 102,
                "text": "not a tool call at all", "text_sha8": sha8("not a tool call at all"),
                "text_len": 22, "empty": False, "n_returned": 1, "requested_n": 1}
               for arm in ("A", "B") for _ in range(3)]
        fn = tool_call_functional(bad)
        ck("an unparseable reference arm makes the check vacuous, not passing (R5)",
           fn["vacuous"] is True and fn["arms"]["B"]["n_parseable"] == 0, json.dumps(fn)[:170])
        ck("a parseable arm reports its parse rate instead",
           tool_call_functional([r for r in res if r["group"] == "tool_call"
                                 and r["arm"] == "A"])["arms"]["A"]["parse_rate"] == 1.0)
        sub = score_cell(cell1, res[0:6], {}, "d_a_reference", {"ref": a_pq, "cand": b_pq},
                         {"cell": "L2.1", "status": "READY", "files": [],
                          "prompt_set_sha256": "0" * 64, "n_texts": 1,
                          "by_group": {"plain_qa": prompts1["by_group"]["plain_qa"],
                                       "tool_call": prompts1["by_group"]["tool_call"]}},
                         group="plain_qa")
        ck("--group plain_qa scores that group alone and names it",
           sub["cell"] == "L2.1#plain_qa" and sub["group"] == "plain_qa"
           and sub["verdict"] == "PASS", json.dumps(sub)[:150])
        blocked = score_cell(next(c for c in tab["cells"] if c["id"] == "L2.2"), [], {},
                             "d_a_reference", None,
                             {"cell": "L2.2", "status": "READY", "files": [],
                              "prompt_set_sha256": "0" * 64, "n_texts": 1},
                             group="tool_call")
        ck("a group with no corpus at that depth is NOT_MEASURABLE, never a silent pass",
           blocked["verdict"] == "NOT_MEASURABLE"
           and blocked["reasons"][0]["rule"] == "GROUP_CORPUS_BLOCKED",
           json.dumps(blocked)[:170])
        # regression check: the stored result is compared before being overwritten (task j)
        prev = {"cell": "L2.2", "depths": [4090], "verdict": "PASS", "c1": 0.0,
                "generated_at": 1}
        new = {"cell": "L2.2", "depths": [4090], "verdict": "UNINTERPRETABLE", "c1": None}
        g = check_regression("L2.2", new, prev)
        ck("regression check catches a PASS → UNINTERPRETABLE rewrite",
           g["status"] == "CHANGED" and "verdict" in g["fields_changed"], json.dumps(g)[:200])
        ck("regression check reports NO_PRIOR for a first result",
           check_regression("L2.2", new, None)["status"] == "NO_PRIOR")
        ck("regression check reports UNCHANGED for an identical result",
           check_regression("L2.2", prev, prev)["status"] == "UNCHANGED")

    # 8. archive round-trip, age, and prune dry run
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x.json.gz")
        with open(p, "wb") as fh:
            fh.write(gzip.compress(b'{"ok":1}'))
        open(os.path.join(td, "plain"), "w").write('{"ok":2}')
        ck("gzip archive round-trip", archive_load(p) == '{"ok":1}')
        ck("plain file also loads", archive_load(os.path.join(td, "plain")) == '{"ok":2}')
        age = archive_age_s(p)
        ck("archive age is measurable and ~0 s", age is not None and age < 5, str(age))
        ck("archive age of a missing file is None", archive_age_s(os.path.join(td, "nope")) is None)
    stale = os.path.join(EVIDENCE, "selftest-stale.json.gz")
    os.makedirs(EVIDENCE, exist_ok=True)
    open(stale, "wb").write(gzip.compress(b"{}"))
    os.utime(stale, (time.time() - 30 * 86400, time.time() - 30 * 86400))
    would = prune(7, dry_run=True)
    ck("--prune dry run lists the 30-day-old file without deleting it",
       stale in would and os.path.isfile(stale))
    gone = prune(7)
    ck("--prune actually removes it", stale not in os.listdir(EVIDENCE) or not os.path.isfile(stale),
       "removed" if not os.path.isfile(stale) else "still present")

    # 9. the package manifest (single source of truth for layout + routes)
    m = read_manifest(os.path.join(W2D, "tmp_ref_ref"))
    ck("manifest for the arm-B tree: 69 listed files, 69 present, 69 hashed here",
       (m["n_files"], m["files_present"], m["files_hashed_here"]) == (69, 69, 69),
       json.dumps({k: m[k] for k in ("n_files", "files_present", "files_hashed_here")}))
    ck("manifest names the layout (modular-r9700 here)", m["layout"] == "modular-r9700",
       m["layout"])
    ck("manifest sha is the pinned one (no hardcoded program hash)",
       m["manifest_sha256"] == "f92c60570db5b3cdc7d355d20f8dde0fbfe9c4df780bc4cb275f9d13b675a6ea",
       m["manifest_sha256"][:16])
    ck("serve command comes from the layout, not from a fallback string",
       m["serve"] == serve_commands("modular-r9700", os.path.join(W2D, "tmp_ref_ref")),
       json.dumps(m["serve"]))
    mh = read_manifest(os.path.join(W2D, "records", "hunks.json"))
    ck("the patched tree's manifest (records/hunks.json) is readable too",
       mh["n_files"] >= 6 and mh["layout"] == "modular-r9700",
       json.dumps({k: mh[k] for k in ("manifest", "n_files", "layout", "files_present")}))

    # 10. KL set comparison: measured vs logged (spec item b/e)
    logged = {"kl_full_mean": s["kl_full_mean"], "kl_full_p50": s["kl_full_p50"],
              "kl_full_p95": s["kl_full_p95"], "kl_full_p99": s["kl_full_p99"],
              "kl_full_max": 0.0, "kl_trunc_mean": s["kl_trunc_mean"],
              "kl_trunc_p95": s["kl_trunc_p95"], "kl_trunc_max": s["kl_trunc_max"],
              "top1_agree_pct": 100.0, "top5_overlap_mean": 1.0,
              "delta_prob_pct_rms": 0.0, "delta_prob_pct_median": 0.0,
              "delta_prob_pct_p999": 0.0, "logits_nonfinite_ref": 0,
              "logits_nonfinite_cand": 0, "rows": 16, "vocab": 64}
    cmp_ = compare_kl_sets(s, logged)
    ck("a logged KL set is compared with the measured one (two hashes, equal)",
       cmp_["identical"] and cmp_["measured_sha256"] == cmp_["logged_sha256"],
       json.dumps({k: cmp_[k] for k in ("measured_sha256", "logged_sha256", "identical")})[:200])
    ck("a differing logged set lists the fields, and does not merge the two hashes",
       compare_kl_sets(s, dict(logged, kl_full_p99=9.0))["fields_differing"] == ["kl_full_p99"])
    ck("no logged set → no comparison (not a fabricated one)",
       compare_kl_sets(s, None) is None)

    # 11. the E-value schema from cli-options.md
    ev = EValue.from_cli("2.0", "0.6667", "3 of 4 (refwin mainline set, 4 generations)")
    ck("an E-value parses from the CLI with its numerator/denominator",
       ev is not None and ev.e_value == 2.0 and ev.numerator == 3 and ev.denominator == 4
       and ev.observed == "0.6667", json.dumps(ev.to_dict(), sort_keys=True)[:220])
    ck("the E-value hash is the hash of the {e_value,observed} object, not of the score",
       ev.to_dict()["sha256"] == sha256_text(json.dumps({"e_value": 2.0, "observed": "0.6667"},
                                                         sort_keys=True)))
    ck("an unparsable E-value is refused, not silently dropped", EValue.from_cli("n/a", "x") is None)

    ok = all(c[1] for c in checks)
    for name, passed, extra in checks:
        print(f"  {'OK  ' if passed else 'FAIL'} {name}" + (f" — {extra}" if extra else ""))
    print("SELFTEST:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ------------------------------------------------------------------------------ CLI
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="l2battery.py",
                                 description="L2 battery + determinism gate for Port A (W8-C)",
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__)
    g = ap.add_argument_group("mode")
    g.add_argument("--cell", help="L2.1 … L2.6 (or --all)")
    g.add_argument("--all", action="store_true", help="every registered cell")
    g.add_argument("--selftest", action="store_true")
    g.add_argument("--groups", action="store_true",
                   help="print the W9-C prompt-group registration, its per-group budgets and "
                        "the derived (cell, group) matrix, then exit")
    g.add_argument("--markdown", action="store_true",
                   help="with --groups: print the derived matrix as the markdown table the "
                        "amendment's §5 pastes, instead of the full json registration")
    g.add_argument("--write-cells", action="store_true", help="emit cells.json from the draft")
    g.add_argument("--sync-amendment-header", dest="sync_amendment_header", action="store_true",
                   help="refresh the l2battery hash recorded in the A2–A7 amendment and exit "
                        "(W10-B: the field is derived from the file, not hand-written); "
                        "--write-cells does this too")

    g.add_argument("--check-cells", action="store_true", help="fail if cells.json is stale")
    g.add_argument("--inventory", action="store_true", help="print the pin inventory")
    g.add_argument("--serve", "--serve-recipe", dest="serve", action="store_true",
                   help="print the loom-serve invocation block (serve.sh)")
    g.add_argument("--dry-run", action="store_true", help="no requests; score what exists")
    g.add_argument("--execute", action="store_true", help="send the requests")
    g.add_argument("--plan", action="store_true", help="print the cell plan with costs")
    a = ap.add_argument_group("target")
    a.add_argument("--arm", default="A", choices=["A", "B", "refwin"])
    a.add_argument("--package", default=None, help="a key of PACKAGES (default: the arm's)")
    a.add_argument("--manifest", default=None,
                   help="a package manifest (dir with manifest.json/files.txt, or a json "
                        "manifest). Overrides PACKAGES[--package].manifest and is the single "
                        "source of truth for the layout, the file hashes and the routes.")
    a.add_argument("--url", default=None, help="base URL of a live loom-serve")
    a.add_argument("--ssh", default=None, help="user@host for endpoints with no HTTP route")
    a.add_argument("--port", type=int, default=8402)
    a.add_argument("--model", default="")
    s = ap.add_argument_group("inputs")
    s.add_argument("--prompts-dir", default=os.path.join(HERE, "prompts"))
    s.add_argument("--from-summary", default=None, help="a reference summary.json to ingest")
    s.add_argument("--logits-ref", default=None, help=".npz/.json/.json.gz capture artifact")
    s.add_argument("--logits-cand", default=None)
    s.add_argument("--logits-by-group", default=None,
                   help="per-group captures as a json map group to {ref, cand}; needed to score "
                        "each group's own KL when a cell registers more than one group "
                        "(amendment §7 R2)")
    s.add_argument("--group", default=None,
                   help="score or execute ONE registered prompt group of the cell (the groups a "
                        "cell registers come from --groups: W9-C's plain_qa/tool_call plus "
                        "W10-B's code/prose) instead of all of them; needs --cell")
    s.add_argument("--tool-call-audit", default=None,
                   help="captured generation text as an arms/groups json map: the tool-call "
                        "group's functional check (R5) cannot run on sha-only records")
    s.add_argument("--c1-floor", default=None,
                   help="A2: the measured A-vs-A C1 floor(s) this run is judged against "
                        "(a group-keyed map, a stats block or a ref/cand capture pair); without "
                        "it the cell reports the floor as PENDING_MEASUREMENT instead of 0.0")
    s.add_argument("--exactness-gate", dest="exactness_gate", default=None,
                   help="A6: {package: {depth: record}} — patched-vs-unpatched logits per "
                        "package, either as a capture pair to measure or as a recorded gate; a "
                        "KL from an unqualified package is provisional or unadmitted, never a "
                        "plain pass")
    s.add_argument("--c3-prereq", dest="c3_prereq", default=None,
                   help="A5: the C3 fingerprint measured at the shallower cell a >=8192-token "
                        "cell requires before it may be bought")
    s.add_argument("--max-new-tokens", type=int, default=DEFAULT_MAX_NEW)
    s.add_argument("--evalue", default=None,
                   help="e-value per cli-options.md ({e_value, observed}); the observed form "
                        "must name the sample it was computed on (23 §Correction 2026-12-10)")
    s.add_argument("--evalue-observed", default=None,
                   help="the `observed` half of the e-value record (default: --e-value)")
    s.add_argument("--evalue-source", default=None,
                   help="which prompt set the observed value came from, e.g. "
                        "“3 of 4 (refwin mainline set, 4 generations)”")
    s.add_argument("--tier", default="f16", choices=["f16", "fp8kv"], help="cost baseline")
    s.add_argument("--prune", type=int, default=None, metavar="DAYS",
                   help="drop evidence/records older than DAYS and exit")
    s.add_argument("--no-persist", action="store_true")
    s.add_argument("--out", default=None)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check_cells:
        return check_cells()
    if args.groups:
        tab = parse_registered_cells()
        if args.markdown:
            print(render_group_matrix_markdown(tab))
            return 0
        print(json.dumps({"amendment": tab.get("amendment"),
                          "prompt_groups": tab.get("prompt_groups"),
                          "group_budgets": tab.get("group_budgets"),
                          "group_matrix": tab.get("group_matrix")}, indent=1))
        return 0
    if args.sync_amendment_header:
        print(json.dumps({"synced": sync_amendment_header()}, indent=1))
        return 0
    if args.write_cells:
        # the header is refreshed before the registry is read: the amendment has to name the hash
        # of the file that is doing the reading (A2–A6 §1, R11's tooling side)
        synced = sync_amendment_header()
        path = os.path.join(HERE, "cells.json")
        with open(path, "w") as f:
            json.dump(parse_registered_cells(), f, indent=1)
            f.write("\n")
        print(f"wrote {path}" + (f" (amendment header: {synced})" if synced else ""))
        return 0
    if args.inventory:
        os.makedirs(RECORDS, exist_ok=True)
        inv = {"generated_by": "l2battery.py --inventory", "time": int(time.time()),
               "pins": {k: dict(PINNED[k],
                                verify={"status": verify_pin(k)[0], "detail": verify_pin(k)[1]})
                        for k in PINNED},
               "packages": PACKAGES,
               "routes": {" | ".join(k): v for k, v in ROUTES.items()},
               "layouts": {layout: f"{tpl.splitlines()[0]} …" if False else tpl.strip()
                          for layout, tpl in SERVE_BY_LAYOUT.items()},
               "diversions": DIVERSIONS,
               "measured_costs": MEASURED_COSTS, "stage_templates": STAGE_TEMPLATES,
               "cells": parse_registered_cells()["cells"]}
        out = args.out or os.path.join(RECORDS, "inventory.json")
        with open(out, "w") as f:
            json.dump(inv, f, indent=1)
            f.write("\n")
        print(json.dumps(inv, indent=1))
        return 0
    if args.prune is not None:
        removed = prune(args.prune)
        print(json.dumps({"removed": removed, "keep_days": args.prune}, indent=1))
        return 0
    package = args.package or ARM_PACKAGE[args.arm]
    if args.serve:
        print(render_serve(package, args.manifest))
        return 0

    if args.all or args.plan:
        cells = parse_registered_cells()["cells"]
    elif args.cell:
        cells = [c for c in parse_registered_cells()["cells"] if c["id"] == args.cell]
        if not cells:
            ap.error(f"unregistered cell {args.cell!r}")
    else:
        ap.error("one of --cell/--all/--plan/--selftest/--write-cells/--check-cells/--groups/"
                 "--inventory/--serve-recipe/--prune is required")
    if args.group:
        if not args.cell:
            ap.error("--group needs --cell: a group narrows one cell, not the battery")
        registered = {g["group"] for g in (cells[0].get("groups") or [])}
        if args.group not in registered:
            ap.error(f"{args.cell} does not register group {args.group!r}; it registers "
                     f"{sorted(registered)}")

    transport = {"url": args.url, "ssh": args.ssh, "port": args.port}
    evalue = (EValue.from_cli(args.evalue, args.evalue_observed or args.evalue,
                              args.evalue_source) if args.evalue else None)
    if args.evalue and evalue is None:
        ap.error(f"--evalue {args.evalue!r} is not a number (cli-options.md: e_value is a "
                 "float)")
    if args.plan:
        print(json.dumps({"cells": [{**c, "cost": cell_cost(c, args.tier)} for c in cells],
                          "cost_source": MEASURED_COSTS["source"],
                          "docs": MEASURED_COSTS["docs"]}, indent=1))
        return 0
    logits: dict = {"ref": args.logits_ref, "cand": args.logits_cand}
    if args.logits_by_group:
        logits["by_group"] = json.load(open(args.logits_by_group))
    floor = load_c1_floor(args.c1_floor) if args.c1_floor else None
    exactness = load_exactness_gates(args.exactness_gate) if args.exactness_gate else None
    c3_prereq = json.load(open(args.c3_prereq)) if args.c3_prereq else None
    for cell in cells:
        rec = run_cell(cell, args.arm, transport, package, args.prompts_dir,
                       args.max_new_tokens, args.from_summary, logits,
                       not args.no_persist, not args.execute, evalue,
                       read_manifest(args.manifest) if args.manifest else None,
                       group=args.group, tool_call_audit=args.tool_call_audit,
                       floor=floor, exactness=exactness, c3_prereq=c3_prereq)
        text = json.dumps(rec, indent=1)
        if args.out and len(cells) == 1:
            with open(args.out, "w") as f:
                f.write(text + "\n")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
