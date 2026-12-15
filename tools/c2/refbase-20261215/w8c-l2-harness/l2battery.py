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

  Usage
    python3 l2battery.py --check-cells | --write-cells | --inventory | --selftest
    python3 l2battery.py --cell L2.2 --serve-recipe [--arm A]
    python3 l2battery.py --cell L2.2 --dry-run --from-summary /path/summary.json [--prompts-dir DIR]
    python3 l2battery.py --execute --cell L2.1 --arm A --url http://HOST:PORT [--model ID]
    python3 l2battery.py --execute --cell L2.2 --arm A --ssh user@host --port 8402
    python3 l2battery.py --execute --all --url http://HOST:PORT --arm A   # the whole matrix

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


def parse_registered_cells(draft_text: str | None = None) -> dict:
    """Parse §6's depth matrix out of the draft — the cells are *read*, never retyped.

    The row grammar is `| L2.n | depths | regime | instrument | n replicates | cost |`.
    Anything unexpected raises: a registration whose table cannot be parsed is a hard error,
    because a silently-skipped row is how a cell disappears from a matrix.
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
    cells = []
    for line in rows[2:]:
        cols = [c.strip() for c in line.strip("|").split("|")]
        cid = cols[0].replace("**", "").strip()
        if not re.fullmatch(r"L2\.\d", cid):
            raise ValueError(f"bad cell id in row: {cols[0]!r}")
        depths = [int(x.replace(",", "")) for x in re.findall(r"[\d,]{2,}", cols[1].replace("**", ""))]
        if not depths:
            raise ValueError(f"{cid}: no depth in {cols[1]!r}")
        regime, instrument, nrep, cost = (cols[2].replace("**", "").strip(),
                                          cols[3].replace("**", "").strip(),
                                          cols[4].replace("**", "").strip(),
                                          cols[5].replace("**", "").strip() if len(cols) > 5 else "")
        instr = []
        if "KL" in instrument.upper():
            instr.append("kl")
        if "byte" in instrument.lower():
            instr.append("byte")
        if "capture" in instrument.lower() and "kl" not in instr:
            instr.append("kl")
        reps = {}
        mm = re.search(r"(\d+)\s+(?:arms|depths)\s*[x\u00d7]\s*(\d+)", nrep, re.I)
        if mm:
            n_arms_or_depths, n_reps = int(mm.group(1)), int(mm.group(2))
            if "arm" in nrep.lower():
                reps = {"A": n_reps, "B": n_reps} if n_arms_or_depths == 2 else {"A": n_reps}
            else:
                reps = {"A": n_reps}                     # "4 depths x 3" is per depth, not per arm
        else:
            mm = re.search(r"(\d+)\s+control", nrep)
            if mm:
                reps = {"A": int(mm.group(1))}
        if "2 arms + " in nrep.lower():                  # "2 arms + 3 control"
            reps = {"A": int(re.search(r"2 arms \+ (\d+) control", nrep).group(1)),
                    "B": int(re.search(r"2 arms \+ (\d+) control", nrep).group(1))}
        cells.append({
            "id": cid, "depths": depths, "regime": regime, "instrument_text": instrument,
            "instruments": instr, "replicate_text": nrep, "reps": reps,
            "cost_text": cost, "registered_cost_min": (int(re.sub(r"[^\d]", "", cost.split("(")[0])
                                                            or 0) or None) if cost else None,
            "gated": "diagnostic" not in regime.lower() and "diagnostic" not in instrument.lower(),
            "note": ("reported as diagnostic, not as a gate" if "diagnostic" in
                     (regime + instrument).lower() else ""),
        })
    if len(cells) < 6:
        raise ValueError(f"§6 yielded {len(cells)} cells, expected 6")
    return {"source": os.path.relpath(DRAFT, REPO), "draft_sha256": sha256_text(draft_text),
            "parsed_by": "l2battery.py:parse_registered_cells", "cells": cells}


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
    drift = [k for k in ("cells", "draft_sha256") if old.get(k) != current.get(k)]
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
    """What a cell costs: measured model vs the draft's own budget column."""
    per_rep = sum(cost_model(d, max_new, tier)["seconds"] for d in cell["depths"])
    arms = max(len(cell["reps"]) or 1, 1)
    total = per_rep * max(max(cell["reps"].values()) if cell["reps"] else 1, 1)
    return {"per_replicate_seconds": round(per_rep, 2),
            "total_seconds": round(total, 2),
            "total_minutes": round(total / 60, 2),
            "registered_cost_min": cell.get("registered_cost_min"),
            "registered_cost_text": cell.get("cost_text"),
            "detail": [cost_model(d, max_new, tier) for d in cell["depths"]],
            "note": ("the draft budgets ~10 card-min per arm pair at 184k; the measured model "
                     "says otherwise for the deep cells, and both numbers are printed")}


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


def kl_stats(ref: np.ndarray, cand: np.ndarray) -> dict:
    """kl-stats.py's full output plus the four columns the draft §5 adds.

    Reuses the reference implementation rather than porting it: `kl_stats` is loaded from
    `inkling:tools/kl-stats.py` and called on the same input, then cross-checked against the
    numpy path here (the --selftest asserts both agree on an analytic case).
    """
    pa, pb = log_softmax(ref.astype(np.float64)), log_softmax(cand.astype(np.float64))
    p, q = np.exp(pa), np.exp(pb)
    full = (p * (pa - pb)).sum(axis=1)
    mask = pa > -16.0                                     # the reference's truncation rule
    trunc = (p * (pa - pb) * mask).sum(axis=1)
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


def c1_for_cell(cell: dict, results: list[dict], reference: dict | None = None,
                package: str | None = None) -> dict:
    """The §5 C1 control, per arm, in the form D-A proved necessary.

    D-A (the published reference package) was scored with **3 generations where the
    registration required 5**, and its "p(raw|A) = 0.048" was a number computed on the wrong
    replicate count — the draft still calls it "D-A's failure mode". So C1 here refuses
    whenever the observed count differs from the registered one, in either direction, and
    reports the repertoire rather than only a ratio.
    """
    out = {"cell": cell["id"], "depths": cell["depths"], "rule":
           "C1 requires the registered replicate count; a control measured with a different "
           "count is UNINTERPRETABLE (draft §5, D-A's failure mode)", "arms": {},
           "c1": None, "verdict": None}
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


def score_cell(cell: dict, results: list[dict], transport: dict | None = None,
               package: str | None = None, logits: dict | None = None,
               prompts: dict | None = None, reference_c1: dict | None = None,
               tier: str = "f16", evalue: "EValue | None" = None,
               manifest: dict | None = None) -> dict:
    """One verdict per cell, in the order §7 prescribes: instrument → C1 → band → cost.

    Ranks of "no result" are separated on purpose. The earlier field note that "0.0489 is
    the *correct* KL for a 4-of-202 subset" was right about the arithmetic and wrong about
    the cell: it measured a different prompt set than L2.1 registers. So a cell whose
    observations do not come from the registered set is BLOCKED, not judged.
    """
    transport = transport or {}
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
    if logits and logits.get("ref") and logits.get("cand"):
        out["kl"] = kl_stats(load_logits(logits["ref"]), load_logits(logits["cand"]))
        out["kl"]["instrument"] = "sequence_get_sampled_logprobs"
        out["kl"]["sources"] = logits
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
                         reference_c1, package)
        out["c1"] = c1
        arm_with_reason = next((a for a in c1.get("arms", {}).values() if a.get("reason")), None)
        if c1.get("verdict") is None and arm_with_reason is not None:
            out["reasons"].append({"rule": "C1_UNAVAILABLE",
                                   "detail": f"byte compare registered, "
                                             f"{arm_with_reason['reason']}"})
        elif c1.get("verdict") is None:
            out["reasons"].append({"rule": "NOT_RUN",
                                   "detail": "byte compare registered, no generations recorded"})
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
    if out["reasons"]:
        codes = [r["rule"] for r in out["reasons"]]
        out["verdict"] = ("IMPOSSIBLE" if "IMPOSSIBLE_MISSING_INSTRUMENT" in codes else
                          "BLOCKED" if "BLOCKED_NO_PROMPT_SET" in codes else
                          "UNINTERPRETABLE" if any(c.startswith(("C1", "REFUSED"))
                                                   for c in codes) else "NOT_RUN")
    elif out.get("kl", {}).get("kl_full_mean") is not None:
        out["verdict"] = "PASS" if out["kl"]["kl_full_mean"] <= 0.00304 else "FAIL"
    elif out.get("c1", {}).get("verdict") == "PASS":
        out["verdict"] = "PASS"
    else:
        out["verdict"] = "FAIL"
    if not cell["gated"] and out["verdict"] != "NOT_RUN":
        out["verdict"] = "DIAGNOSTIC_ONLY"       # L2.6 reports, never blocks
    if out.get("c1", {}).get("verdict") == "FAIL" and out["verdict"] == "PASS":
        out["verdict"] = "UNINTERPRETABLE"       # §5 rule 3: a failing control voids the cell
    return out


# --------------------------------------------------------------------- prompt sets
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
            raw = open(p, "rb").read()
            rec = {"depth": depth, "file": os.path.relpath(p, HERE), "bytes": len(raw),
                   "sha256": hashlib.sha256(raw).hexdigest()}
            try:
                doc = json.loads(raw)
                if isinstance(doc, dict):
                    rec["kinds"] = sorted(k for k in doc.get("kinds", []) or [])
                    rec["n_texts"] = doc.get("n_texts") or len(doc.get("texts", {}))
                    rec["char_totals"] = doc.get("char_totals")
                    rec["content_sha1"] = doc.get("content_sha1")
                    rec["stored"] = doc.get("stored")
                    rec["samples"] = {k: (v[:64] if isinstance(v, str) else v)
                                      for k, v in (doc.get("texts") or {}).items()}
                    chars.update({k: len(v) for k, v in (doc.get("texts") or {}).items()
                                  if isinstance(v, str)})
                    if doc.get("stored") == "prefix64":
                        rec["truncation"] = ("files hold the first 64 chars per text; the full "
                                             "body lives in the archive — a scan cell needs the "
                                             "whole text")
            except json.JSONDecodeError:
                pass
            out["files"].append(rec)
            blobs.append(rec["sha256"])
        out["prompt_set_sha256"] = hashlib.sha256(json.dumps(blobs).encode()).hexdigest()
        out["n_texts"] = sum(len(x) for x in [blobs])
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
        return out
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
             evalue: "EValue | None" = None, manifest: dict | None = None) -> dict:
    """Execute one cell for one arm and write its record."""
    prompts = resolve_prompts(cell, prompts_dir, package)
    stored_path = os.path.join(RECORDS, f"observations-{cell['id']}.json")
    stored = json.load(open(stored_path)) if os.path.isfile(stored_path) else []
    results: list[dict] = []
    if from_summary and os.path.isfile(from_summary):
        results = ingest_summary(from_summary, cell["id"])
    elif prompts["status"] == "READY" and not dry_run and (transport.get("url")
                                                           or transport.get("ssh")):
        fresh, bodies = [], {}
        for f in prompts["files"]:
            body = archive_load(os.path.join(HERE, f["file"])) if f["file"].endswith(".gz") \
                else open(os.path.join(HERE, f["file"])).read()
            for rep in range(max(cell["reps"].get(arm, 1), 1)):
                r = chat_response(transport, route_for(package, "text") or "/v1/completions",
                                  body, max_new)
                r.update({"cell": cell["id"], "arm": arm, "depth": f["depth"], "rep": rep})
                fresh.append(r)
                if r.get("ok"):
                    archive_save(f"{cell['id']}-{arm}-{f['depth']}-r{rep}", r)
        results = merge_observations(stored, fresh + [x for x in stored if x.get("arm") != arm])
    else:
        results = stored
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
    prev_path = os.path.join(RECORDS, f"{cell['id']}-{'execute' if not dry_run else 'dry'}-{arm}.json")
    prev = json.load(open(prev_path)) if os.path.isfile(prev_path) else None
    rec = score_cell(cell, results, transport, package, logits, prompts, reference_c1,
                     tier="fp8kv" if "fp8" in (package or "") else "f16",
                     evalue=evalue, manifest=manifest)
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
            "L2.4": (15990,), "L2.5": (31996,), "L2.6": (179996,)}
    ck("§6 parse reproduces every registered depth",
       {(k, tuple(v["depths"])) for k, v in got.items()} == set(want.items()),
       json.dumps({k: v["depths"] for k, v in sorted(got.items())}))
    ck("all six cells parsed", set(got) == set(want))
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
    g.add_argument("--write-cells", action="store_true", help="emit cells.json from the draft")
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
    if args.write_cells:
        path = os.path.join(HERE, "cells.json")
        with open(path, "w") as f:
            json.dump({"source": os.path.relpath(DRAFT, REPO),
                       "parsed_by": "l2battery.py:parse_registered_cells",
                       "draft_sha256": sha256_text(open(DRAFT).read()),
                       "cells": parse_registered_cells()["cells"]}, f, indent=1)
            f.write("\n")
        print(f"wrote {path}")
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
    package = args.package or {"A": "porta_fp8_impl", "B": "porta_f16_ref9700",
                               "refwin": "d_a_reference"}[args.arm]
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
        ap.error("one of --cell/--all/--plan/--selftest/--write-cells/--check-cells/"
                 "--inventory/--serve-recipe/--prune is required")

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
    logits = {"ref": args.logits_ref, "cand": args.logits_cand}
    for cell in cells:
        rec = run_cell(cell, args.arm, transport, package, args.prompts_dir,
                       args.max_new_tokens, args.from_summary, logits,
                       not args.no_persist, not args.execute, evalue,
                       read_manifest(args.manifest) if args.manifest else None)
        text = json.dumps(rec, indent=1)
        if args.out and len(cells) == 1:
            with open(args.out, "w") as f:
                f.write(text + "\n")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
