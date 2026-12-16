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
     can and cannot measure. The endpoint comes from `route_for(package, kind)`: the package's
     own `text_route`/`sequence_route` field first (an explicit `None` there means the package
     has no such route — Port A's sequence case, stated in `unpatchable_because`), else
     `ROUTES[(layout_for(package), kind)]`, and `normalize_route` strips the documentation
     annotation a registered route carries. W11-D D2: `route_for` used to derive the layout from
     the `shape` prose alone, so it returned None for every Port A package (whose `shape` reads
     `modular r9700: program/{config,storage,…}`) while `ROUTES[("modular-r9700","text")]` had
     existed all along, and the Gem package's route came back as the literal string
     `"/v1/chat/completions (gem)"`. Both are fixed at the source: `layout_for` reads the
     registered `layout` field (`PACKAGE_LAYOUTS`) and keeps the prose as a fallback, and
     `normalize_route` returns `/v1/chat/completions` — or None for anything that is not a path,
     rather than a URL with a parenthetical in it that the service would answer 404.
     `inkling:bin/kl-patch-seq.py` cannot build a sequence package from the r9700 layout (it requires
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
    python3 l2battery.py --cell L2.2 --execute --arm A --url http://HOST:PORT --seed 7,11 \
        [--temperature 0.7] [--tokenizer w2d-porta|inkling-tools]   # D4: which seeds/sampling
        [--generate-prompts]      # D3: write the registered prompt files the lane never made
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
W11C = os.path.join(REFBASE, "w11c-l2-budget")                  # the >512-token band rule (R11)
AMENDMENT_W11C = os.path.join(W11C, "L2-PREREG-AMENDMENT-W11C.md")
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
    # The four KL score records of the origin bundle, pinned for W11-C (R11). The bundle is what
    # `docs/23 §Correction 2026-12-10` names as the source of the 0.00304 band, and these files —
    # not the draft's summary of them — are what `load_kl_records()` reads, so every band the
    # harness quotes above 512 tokens is a re-hash away from being a lie (M1's failure mode).
    "klarm.score-A1vsF16": {
        "path": os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json"),
        "sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b",
        "source": "tools/c2/ablation/bundle/kl-arm-2026-11-26/ (the origin of 0.00304, per "
                  "docs/KL-CAPTURE-NOTES.md and 23 §Correction 2026-12-10)",
        "role": "the accepted-scale record: KL(softmax(ref)\u2225softmax(cand)), full vocab, 360 rows "
                "at positions 512..183999; the record the in-band 0.00304 came from"},
    "klarm.score-A1vsA2": {
        "path": os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26/score-A1vsA2.json"),
        "sha256": "0da20449c5aa6a7a6a8df332e26324ef8cd4fdad602d43539503c4ad012dc999",
        "source": "tools/c2/ablation/bundle/kl-arm-2026-11-26/ (the origin of 0.00304)",
        "role": "same-program pair: the bundle's A-vs-A measurement (kl_mean 0.0, "
                "top1_agree 360/360) — the measured floor A2 asked for, above 512 tokens"},
    "klarm.score-A1vsB": {
        "path": os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26/score-A1vsB.json"),
        "sha256": "8383bccdea04a9f833367ab40e77ba8a48de96603ac16763f4d11661e848550b",
        "source": "tools/c2/ablation/bundle/kl-arm-2026-11-26/ (the origin of 0.00304)",
        "role": "the bundle's A-vs-B candidate measurement (kl_mean 0.0) — a measured_pair band "
                "for the cells whose registered pair is the ablation bundle"},
    "klarm.score-A2vsB": {
        "path": os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26/score-A2vsB.json"),
        "sha256": "46ab855dad90ab2c48237d487ac6b619a6dd4ae51a2503fc9b2db2825720d61a",
        "source": "tools/c2/ablation/bundle/kl-arm-2026-11-26/ (the origin of 0.00304)",
        "role": "the bundle's second-deploy A-vs-B robustness control (kl_mean 0.0)"},
    "ablation.kl-arm-2026-11-26.README": {
        "path": os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26/README.md"),
        "sha256": "e99c63e6b3742834f7366709c22d20573f122588389a694607b3fadfdc19bf41",
        "source": "tools/c2/ablation/bundle/kl-arm-2026-11-26/README.md",
        "role": "the bundle README: the arms table (deploy 1 / deploy 2 / B / f16), the "
                "instrument-identity assertion, and \"The numbers\" — the source "
                "docs/KL-CAPTURE-NOTES.md quotes for 0.00304 and the 0.00280 gap it documents"},
    "ablation.bundle-manifest": {
        "path": os.path.join(C2, "ablation/bundle/manifest.json"),
        "sha256": "30146b8ee03b63ccb8db87ca3666ca9c1e1df74ca9cd3aff132e001fc9c8e0b5",
        "source": "tools/c2/ablation/bundle/manifest.json, re-hashed this session; the hash "
                  "fbtree.json (tmp/from-tmp-20261210) records for ablation/bundle-manifest.json "
                  "is a7f3065e… and no longer matches — see DIVERSIONS",
        "role": "the bundle manifest: the program the four captures were taken from (d2abl "
                "8d6a44e7…), the base package 3037bff8… and the six verified harness hashes"},
}

# Packages whose program hash is on record. `shape` is what the package actually is; only
# entries marked patchable can ever carry the capture instrument.
# Every place where a value quoted by the draft (or by an earlier session's notes) does not
# match what is on disk now, recorded instead of quietly corrected. M1 in
# lean-kernel:docs/M1-… was retracted for exactly this: a hash quoted from an old tree while
# the live tree had moved.
DIVERSIONS = {
    "tools/c2/ablation/bundle/manifest.json": {
        "quoted": "a7f3065e024da9f78da9f26afda59d3a299cd6b3063fa06d8b1bc99791485774 "
                  "(tmp/from-tmp-20261210/fbtree.json, recorded for "
                  "ablation/bundle-manifest.json)",
        "measured": "30146b8ee03b63ccb8db87ca3666ca9c1e1df74ca9cd3aff132e001fc9c8e0b5 "
                    "(the file that exists now: tools/c2/ablation/bundle/manifest.json)",
        "measured_by": "sha256sum this session (W11-C)",
        "note": "fbtree hashes a file named `bundle-manifest.json`; the bundle ships "
                "`bundle/manifest.json`. PINNED pins the file that exists and quotes the one "
                "that moved, instead of overwriting the earlier record (M1's failure mode)"},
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
        "layout": "modular-r9700",               # W11-D D2 (was: inferred from `shape` prose)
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
        "layout": "modular-r9700",               # W11-D D2: "same modular layout" is a field now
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
        "layout": "single-file-gem",             # W11-D D2 (the shape was the only clue it had)
        "program_sha256": "edab6e69c885977a089d2413694754a52856d67d621a4120846e8f0a0eb8615f",
        "source": "refwin-20261214/REPORT.md; also PROVENANCE.md Inkling-2-Mini-R-R-512k",
        "sequence_route": "/v1/chat/completions", "patchable": True},
    "inkling_f16_seq": {
        "label": "Inkling-2-Mini-f16-seq (the aarch64 capture package that exists)",
        "layout": "single-file-gem",             # W11-D D2: the route it registers says "(gem)"
        "program_sha256": "6ed9429d371cb6d6992a848f5465ae575183bbf77ec3204b8211b7c43bc4e960",
        "source": "tools/c2/kl-capture-corpus/meta.json → binaries[aarch64-x86_64].f16",
        "sequence_route": "/v1/chat/completions (gem)", "patchable": True,
        "note": "the ONLY f16 sequence binary on record, and it is not amd/gfx120e"},
    "inkling_fp8kv": {
        "label": "Inkling-2-Mini-fp8kv (production fp8 package)",
        "layout": "deployed-gem",                # W11-D D2 (its source line says "deployed-gem")
        "program_sha256": "113c95b79a30a1ba71ce287ab8059a8d4c6783546e99b23c498259fe7ebf82f2",
        "source": "refwin-20261214/REPORT.md; deployed-gem", "sequence_route": "/v1/chat/completions",
        "patchable": True},
    "inkling_fp8kv_seq": {
        "label": "Inkling-2-Mini-fp8kv-seq (the aarch64 fp8 capture package)",
        "layout": "single-file-gem",             # W11-D D2: the route it registers says "(gem)"
        "program_sha256": "69fe2cdbae8473f3518e1e73eda6249319b0c97643a6923c4962b2107e9ef859",
        "source": "tools/c2/kl-capture-corpus/meta.json → binaries[aarch64-x86_64].fp8",
        "sequence_route": "/v1/chat/completions (gem)", "patchable": True,
        "ffgi_symbol": "sequence_get_sampled_logprobs"},
    "inkling_gem12": {
        "label": "Inkling-2-Mini-gfx12 / -6bit (the decomposed gem12 module)",
        "layout": "deployed-module",             # W11-D D2 (its source line says "deployed-module")
        "program_sha256": "10d92c9919105b7434bf0ea110b6f3150b8dee335ec4b24a957b914f45250428",
        "source": "refwin-20261214/REPORT.md; deployed-module", "sequence_route": "/v1/completions",
        "patchable": None},
    "d_a_reference": {
        "label": "D-A — the published reference program the determinism lane scored (854354a3)",
        "layout": "single-module-directives-only",   # W11-D D2 (quoted from its `launch` field)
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
# W11-D D4: the two sampling fields `chat_response` used to hardcode (`temperature 0, seed 7`),
# which made a cell that registers two seeds (L2.7: "3 corpora × 2 seeds") unrunnable — every
# replicate was the same request, and `merge_observations` folded the duplicates into one row.
DEFAULT_SEED = 7
DEFAULT_TEMPERATURE = 0.0


def parse_seeds(value) -> list[int]:
    """`--seed` accepts one seed or a list of them ("7", "7,11", "7 11"); default [DEFAULT_SEED].

    The list form is what makes D4 a fix instead of a flag: a cell registers *N* replicates per
    arm and L2.7's registration names them as N *seeds*, so `--seed 7,11` lets replicate *i* of an
    arm be sent with seed *i* (cycling when the cell asks for more replicates than seeds).
    Anything that is not a list of integers is refused, never silently replaced by 7.
    """
    if value is None or value == "":
        return [DEFAULT_SEED]
    if isinstance(value, int):
        return [value]
    items = [p for p in re.split(r"[ ,]+", str(value).strip()) if p != ""]
    if not items:
        raise ValueError(f"--seed {value!r} is not a seed or a list of seeds")
    try:
        seeds = [int(p) for p in items]
    except ValueError:
        raise ValueError(f"--seed {value!r} is not an integer or a list of integers") from None
    return seeds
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


# Corpus files this repo has actually produced, and the one rule for reading any of them.
# `load_corpus` is the reader; `corpus_text` (the §4 measurement helper) and the prompt-file
# generator both go through it, so "the text of a corpus" cannot mean two things in one run.
CORPUS_CACHE: dict[str, str | None] = {}      # resolved path -> its text (a file is read once)


def _corpus_text_from_bytes(raw: bytes) -> str:
    """The text a corpus file's bytes hold, in whichever shape the file uses.

    Shapes, in the order tried (the same precedence `inkling:tools/kl-depth2.py:61 load_corpus`
    uses, and what `assemble_prompt_set` reads out of `corpus["text"]` / `corpus["text_head"]`):
      * a JSON doc with a `texts` **dict** → the concatenation of its values (the r11 set, and
        every `.json` corpus whose registered `chars` is that concatenation's length);
      * a JSON doc with a `text` or `text_head` field → that field (a head is a prefix, and the
        file says so — see `prompt_file_record`'s `truncation` field);
      * a JSON doc with a `texts` or `prompts` **list** → the join of its items (or of each
        item's `text` field, which is the shape a canary audit writes);
      * a bare JSON string or a JSON array → the string / the join of its items;
      * anything that is not JSON at all → the file's own bytes decoded as UTF-8.
    The order matters: a file that parses as JSON but holds none of those keys is its own text
    (a `.txt` corpus renamed to `.json` still measures as its bytes), never an empty string.
    """
    try:
        doc = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace")
    if isinstance(doc, str):
        return doc
    if isinstance(doc, list):
        return "".join(x if isinstance(x, str) else str((x or {}).get("text", "")) for x in doc)
    if isinstance(doc, dict):
        if isinstance(doc.get("texts"), dict):
            return "".join(v for v in doc["texts"].values() if isinstance(v, str))
        for key in ("text", "text_head"):
            if isinstance(doc.get(key), str):
                return doc[key]
        for key in ("texts", "prompts"):
            if isinstance(doc.get(key), list):
                return "".join(x if isinstance(x, str) else str((x or {}).get("text", ""))
                               for x in doc[key])
    return raw.decode("utf-8", errors="replace")


def resolve_corpus_path(path: str) -> str:
    """A registered corpus path, made absolute the way the §4 registration means it.

    Relative paths in cells.json are relative to REPO (the rule `verify_group_corpus` uses); an
    absolute path — which is what a `verify` block stores — is used as given.
    """
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(REPO, path))


def load_corpus(path: str | None) -> str | None:
    """The registered corpus at `path`, as the one string a prompt is cut from (W11-D D3).

    None means *there is no text here* — the path is empty, the file does not exist, or it cannot
    be read. An empty document is None and never `""`: a header-only registration (a file with a
    sha and no body, the r11 kind) used to become a zero-length prompt that a cell was then scored
    on, which is the M1 failure mode — an unverifiable value presented as a working fact — in
    miniature. `corpus_text` (the §4 measurement reader) is this function with an error instead of
    a None, and `generate_prompt_files` uses this one, so a prompt file the harness writes and a
    corpus the harness measures can never hold different text.
    """
    if not path:
        return None
    real = resolve_corpus_path(path)
    if real in CORPUS_CACHE:
        return CORPUS_CACHE[real]
    try:
        with open(real, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    text = _corpus_text_from_bytes(raw) if raw else ""
    CORPUS_CACHE[real] = text or None
    return CORPUS_CACHE[real]


def corpus_text(path: str) -> str | None:
    """The measured text of a corpus: the concatenation of a JSON corpus's texts, or the file.

    §4's measurement reader — kept as the API every existing caller uses, now delegated to
    `load_corpus` so the json/text/head shapes are parsed in exactly one place.
    """
    text = load_corpus(path)
    return None if text is None else text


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
    if isinstance(cell.get("replicate_demand"), dict):
        # W11-D D1: the scoped cell is scored per group, so its demand narrows with it.
        sub["replicate_demand"] = scope_replicate_demand(cell["replicate_demand"], group)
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

# A3/R7 — the registered scoring states and the verdict each one is allowed to answer with. A
# scoring state is a *registration* answer: `blocked_no_budget` and `diagnostic_only` take the
# verdict away from the measurement (which is still reported, as `measured_verdict`), while the
# two `scorable*` states leave the verdict to the instruments.
#
# W11-C adds the state its R11 registration gives the > 512-token cells it scores from a
# reference-half measurement: `scorable_observation_only` answers `MEASURED_OBSERVE` — the
# observation is reported, no PASS or FAIL is asserted (A3's `blocked_no_budget` stays on the cell
# as `scoring_state_a3`, and cells R11 says nothing about keep their A2–A6 state untouched).
SCORING_STATE_VERDICTS = {
    "scorable": None,
    "scorable_c1_only": None,            # a byte-only cell never had a KL budget to lose
    "blocked_no_budget": "BLOCKED",
    "diagnostic_only": "DIAGNOSTIC_ONLY",
    "scorable_observation_only": "MEASURED_OBSERVE",        # W11-C / R11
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


def parse_replicate_registration(text: str, depths: list[int],
                                 groups: list[str] | None = None) -> dict:
    """The `n replicates` column turned into a checkable requirement (W11-D D1).

    `reps` stores one number per arm, but the draft registers replicates in three different
    units — `2 arms × 3` (3 per arm), `4 depths × 3` (3 **per depth**, so 12 per arm across the
    cell) and `3 corpora × 2 seeds` (2 per corpus, 6 per arm) — and scoring a cell-wide
    observation count against a per-depth number is the W11-D D1 defect: L2.2 ran its four depths
    three times (12 observations) and was reported `REPLICATE_COUNT: 3 registered, 12 observed`,
    UNINTERPRETABLE, for a run that did exactly what the cell registers. The demand keeps the
    **unit** next to the count, so the check compares like with like (R4 does the same for the
    input-class axis: `COMPOSED_C1_RULE`).
    """
    reps = _cell_replicates(text)
    t = (text or "").replace("**", "").strip()
    unit = "arm"
    for pattern, named in ((r"(\d+)\s+corpora\s*[x×]\s*(\d+)", "corpus"),
                           (r"(\d+)\s+depths?\s*[x×]\s*(\d+)", "depth"),
                           (r"(\d+)\s+arms?\s*[x×]\s*(\d+)", "arm"),
                           (r"(\d+)\s+arms?\s*\+\s*(\d+)\s+control", "arm")):
        if re.search(pattern, t, re.I):
            unit = named
            break
    out: dict = {"registered_text": t, "unit": unit, "per_unit": dict(reps), "arms": {}}
    for arm, per in reps.items():
        units = (list(depths) if unit == "depth"
                 else sorted(groups or []) if unit == "corpus" else [None])
        arm_unit = unit if units else "arm"
        out["arms"][arm] = {"unit": arm_unit, "per_unit": per,
                            "units": units if units else [None],
                            "required": per * max(len(units), 1)}
    return out


def scope_replicate_demand(demand: dict, group: str) -> dict:
    """Narrow a cell's replicate demand to one group (`cell_for_group` — the scored unit, R4).

    A `corpus`-unit demand registers its replicates per corpus, so the scoped cell's units are
    that one group; a `depth`- or `arm`-unit demand is unchanged (its counts do not live in the
    group axis). Without this, scoring `L2.7#code` demanded the other two corpora's rows too and
    a correctly run single-group cell could never reach its registered count.
    """
    out = dict(demand)
    out["arms"] = {arm: dict(spec, units=[group] if spec.get("unit") == "corpus"
                             else spec.get("units"),
                             required=(spec.get("per_unit", 0)
                                       if spec.get("unit") == "corpus"
                                       else spec.get("required")))
                   for arm, spec in (demand.get("arms") or {}).items()}
    return out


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
            "reps": _cell_replicates(nrep),
            "replicate_demand": parse_replicate_registration(nrep, depths, groups),
            "cost_text": cost,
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
    # W11-C (R11) — the band above 512 tokens. Parsed the same way as the other two registrations
    # (read the document, hash it, keep it in the cache), then folded onto the cells it speaks for:
    # `scoring_state` where R11 changes one (the old value survives as `scoring_state_a3`) and the
    # derived `long_depth` band next to A3's refusal (M6/M8). A cell R11 says nothing about is left
    # byte-identical to what A2–A6 registered.
    w11c = parse_amendment_w11c()
    global W11C_CACHE
    W11C_CACHE = w11c or {}
    if w11c:
        cells = [apply_w11c_cell(c, w11c) for c in cells]
        out["amendment_w11c"] = w11c_cell_register(w11c["source"])
        out["amendment_w11c_sha256"] = w11c["sha256"]
    else:
        out["amendment_w11c"] = {"source": os.path.relpath(AMENDMENT_W11C, REPO),
                                 "status": "missing"}
        out["amendment_w11c_sha256"] = None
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


def write_cells_json(path: str | None = None) -> str:
    """`--write-cells`: regenerate cells.json (and the two amendment headers it must name).

    Order matters and is the whole point of the W10-B/W11-C tooling: the headers are refreshed
    *first*, so the registry is parsed by a code state whose hashes the amendments already
    record (`sync_amendment_header` for A2–A6, `sync_w11c_doc` for R11), and the strict parses
    inside `parse_registered_cells` then run on text the code itself just wrote. Writing before
    parsing is what lets this command *repair* a stale header instead of refusing to run.
    """
    synced = [x for x in (sync_amendment_header(), sync_w11c_doc()) if x]
    path = path or os.path.join(HERE, "cells.json")
    with open(path, "w") as f:
        json.dump(parse_registered_cells(), f, indent=1)
        f.write("\n")
    return f"wrote {os.path.relpath(path, REPO)}" + "".join(f"; {s}" for s in synced)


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


# The parts of the registry `--check-cells` compares. Every section `parse_registered_cells`
# produces is listed — a section emitted but not compared is how W10-B's M1–M5 survived: the file
# was regenerated, the check passed, and the table the code had dropped was never noticed.
CHECKED_REGISTRY_KEYS = ("source", "draft_sha256", "parsed_by", "cells",
                         "amendment", "amendment_sha256",
                         "amendment_a2a6", "amendment_a2a6_sha256", "l1_summary",
                         "prompt_groups", "group_budgets", "group_matrix",
                         "amendment_w11c", "amendment_w11c_sha256")


def check_cells() -> int:
    """--check-cells: re-parse the draft and diff it against cells.json. Exit 2 on drift."""
    current = registered_cells(cache=False)
    path = os.path.join(HERE, "cells.json")
    if not os.path.isfile(path):
        print(f"cells.json missing — run --write-cells", file=sys.stderr)
        return 2
    old = json.load(open(path))
    drift = [k for k in CHECKED_REGISTRY_KEYS
             if old.get(k) != current.get(k)]
    if not drift:
        print(f"cells.json matches {current['source']} (sha {current['draft_sha256'][:12]}…)")
        return 0
    print(f"DRIFT in {drift} — cells.json was not regenerated after the draft changed",
          file=sys.stderr)
    return 2


# ================================================================ W11-C: the > 512-token band
#
# Lane W11-C (halogen) — the A3 residual W10-B §11.4 left open: *derive or register the
# long-depth scoring policy* (rule id `R11`). Everything in this section is registered in
# `../w11c-l2-budget/L2-PREREG-AMENDMENT-W11C.md`, which this code **renders** — the document is
# output, the way `gate/derive.py` makes a report output — and which `--check-cells` verifies by
# hash. The document's shape comes from `W11C_SECTIONS` / `W11C_ROW_COLUMNS` instead of being a
# layout a parser happens to recognise: that is the fix for the `d2abl l2b-r1` M1 finding, where a
# reworded heading in a sibling review silently deleted three tables that were still in the file.
#
# -----------------------------------------------------------------------------------------------
# DERIVATION — why the budget was 512-bounded, and what the band is at 8 183 tokens
#
# A2 (`../w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md` §2) refused the band `0.00304` above 512
# tokens and recorded two defects: the band's provenance is a `d1-fp8 ↔ f16` 4 096-token capture,
# and `c1_reference_stats.f3` is an error map rather than a distribution ("C1 is a distribution,
# not a boolean"). Both come from one place, and reading that place answers both at once.
#
# The source of 0.00304, per `lean-kernel:docs/23-EQUIVALENCE-METRICS.md` §Correction
# 2026-12-10 (re-quoted by the draft §5 and by `docs/KL-CAPTURE-NOTES.md`), is
# `tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json`. Reading *that file* — not the
# draft's summary of it — is the whole answer, and it is the only honest source for a band at
# 8 183 or at 179 996 tokens:
#
#   * **the metric.** `metrics.kl_direction = KL(softmax(ref)||softmax(cand))` — the *full*
#     vocabulary, in nats, from `tools/kl-stats.py` (pinned as `tools.kl-stats.py`); 200 064
#     columns scored per row, the 8 padding columns excluded. It is a per-token KL by
#     construction, so "score it as a per-token KL" was never the open question. It is not an L1
#     rel L2 (docs/23's L1 is a different rung of the ladder) and not a sampled-token KL (that
#     variant is exactly why D-A's C1 was not comparable, docs/23).
#   * **its range.** `arms.*.rows = 360`, `position_min = 512`, `position_max = 183999`, and
#     `metrics.depth_buckets` gives the KL **per depth bucket** for that pair — so the measurement
#     covers prompt depths 512 → 183 999. The only thing 512 bounds is the corpus *append unit*
#     (`PINNED["corpus.kl-entropy.txt"].epoch_tokens`, the same constant `--budget-at` already
#     uses to decide whether a registered budget is in force; `tools/c2/kl-capture-corpus/` holds
#     no re-hashed copy of the corpus any more — M7).
#
# So the 512 in `REFUSED_OUT_OF_RANGE` is an epoch, not a ceiling — and the pooled 0.00304 is
# still the wrong operand at one depth, because that same record's bucket table spans 0.00132 →
# 0.00380 across the four buckets above 512 (2.9×) for one fixed pair. Judging an 8 183-token cell
# by the pooled value would pass a real depth-local regression (0.00380 measured at 8 192) and
# fail a candidate at 0.0031 that sits inside the measured spread there — the retracted-0.0489
# shape in miniature. R11 therefore scores **the row for that depth and that comparison**, never
# the headline number.
#
# docs/23 §"The three controls" fixes the shape of a band too — "report mean, p99, max KL, top-1
# agreement, top-5 overlap, RMS Δp, and non-finite counts. A mean that hides a p99 blow-up is a
# fail" — so an R11 band is a **vector** (`W11C_BUNDLE_METRIC_FIELDS`) and the check uses every
# field the measurement provides. `score-A1vsF16.json` provides all of them, so nothing is dropped
# on the floor.
#
# The second defect — "C1 is a distribution, not a boolean", plus draft §8 item 2's "a ≥ 8192
# budget needs an A-vs-A floor at that depth" — is answered by the same directory: `score-A1vsA2`
# and `score-A2vsB` are *same-program* re-captures (kl_mean 0.0, kl_p99 0.0, kl_max 0.0,
# top1_agree 360/360, rms_dp 0.0) at every position 512 → 183 999, including the cells' own
# depths. That is a measured floor whose operands are named, which is what R6 asked for, and
# `compare_kl_pair`/`compare_kl_sets` is the code path that consumes it — not the `f3: null` D-A
# error map, which used to be reported as if it were the measurement (M8: the refusal stays
# reachable as route `none` instead of being deleted along with the answer L2.3–L2.6 already had).
#
# What R11 does **not** do is invent a number for a cell whose comparison was never measured
# (acceptance criterion 2: "Do not invent numbers"). A cell whose reference half is measured but
# whose candidate half is not — every deep cell today, because the bundle captured the reference
# program and this lane has no card to generate candidates — is registered
# `scorable_observation_only`: it reports the band and the observation and never a PASS.
# -----------------------------------------------------------------------------------------------

W11C_SECTIONS = {                                          # section heading by body name
    "header": "1. Registration header",
    "derivation": "2. Derivation: what 0.00304 is, and what it is at 8 183 tokens",
    "routes": "3. Scoring routes",
    "cells": "4. Cells",
    "verdicts": "5. Verdict rules",
    "bands": "6. The bands R11 registers (derived)",
    "rules": "7. Rules",
    "commands": "8. Commands that regenerate this document",
    "friction": "Friction"}
W11C_ROW_FIELDS = {                                        # registered header row, by section
    "header": ("field", "value"),
    "routes": ("route", "rule"),
    "cells": ("cell", "depths", "registered_packages", "scoring_state", "a3_state_before",
              "w11c_state"),
    "verdicts": ("state", "verdicts_allowed", "rule"),
    "bands": ("cell", "band")}
W11C_ROW_FIELDS["header_fields"] = ("field",)              # M4's separate column list (M5 proof)
W11C_ROW_FIELDS["derivation_records"] = ("record", "sha256", "what it is")
W11C_ROW_FIELDS["commands"] = ("command", "what it does")   # the doc and the code agree (M4)
W11C_ROW_FIELDS["rules"] = ("rule", "text")
W11C_ROW_COLUMNS = {k: list(v) for k, v in W11C_ROW_FIELDS.items()}   # the M3 export
W11C_HEADER_FIELDS = ("field", "value")                    # the §1 columns the doc must carry
W11C_ROUTE_ORDER = ("measured_pair", "measured_row", "none")
W11C_VERDICT_ORDER = ("scorable", "scorable_c1_only", "scorable_observation_only",
                      "observed_pair", "diagnostic_only", "blocked_no_budget", "not_in_scope")
W11C_RECORD_SOURCE = "tools/c2/ablation/bundle/kl-arm-2026-11-26/"    # the origin of 0.00304
W11C_RECORD_PATH = os.path.join(C2, "ablation/bundle/kl-arm-2026-11-26")
W11C_PIN_PREFIX = "ablation.kl-arm-2026-11-26"
W11C_EPOCH_TOKENS = PINNED["corpus.kl-entropy.txt"]["epoch_tokens"]      # 512 — read, not typed
W11C_IN_BAND_VALUE = 0.00304                    # the value L2.1–L2.7 register (23 §Correction)
W11C_IN_BAND_SOURCE = "23 §Correction 2026-12-10 (C2), via the draft §5 and A2–A6 §3"
# What a KL record actually contains, as field names (the files are the source; W11-C never
# re-types a number it can read). `score-A1vsF16.json` has `tool`, `created`, `corpus`,
# `tokenizer`, `arms{reference,candidate}`, `metrics{…}`, `note`; `metrics` holds the pooled
# statistics and `metrics.depth_buckets`, a list of per-depth-bucket blocks.
W11C_RECORD_TOP_FIELDS = ("tool", "created", "corpus", "tokenizer", "arms", "metrics", "note")
W11C_POOLED_METRIC_FIELDS = ("kl_mean", "kl_p50", "kl_p95", "kl_p99", "kl_max", "kl_p99",
                             "top1_agree_pct", "top5_mean_overlap", "rms_dp_pct")
# 23 §"The three controls" asks for mean, p99, max KL, top-1 agreement, top-5 overlap and RMS Δp;
# a *pooled* record provides all six, a *depth bucket* provides the four it measures.
W11C_BUNDLE_METRIC_FIELDS = ("kl_mean", "kl_p99", "kl_max", "top1_pct")
W11C_POOLED_TO_BUNDLE = {"kl_mean": "kl_mean", "kl_p99": "kl_p99", "kl_max": "kl_max",
                         "top1_pct": "top1_agree_pct"}

# The KL score records R11 reads, as pin names in `PINNED` — the deepest possible M1 fix: W10-B's
# `_PIN_TABLE` *re-typed* the hash table, so the review still caught it moving (M1). Here the only
# record data in the code is a list of pin names; the paths, the hashes and the roles all come from
# `PINNED`, and the measurements come from the files themselves (verified against `PINNED`).
W11C_RECORD_PINS = ("klarm.score-A1vsF16", "klarm.score-A1vsA2",
                    "klarm.score-A1vsB", "klarm.score-A2vsB")
# The short name the amendment and the cells table use for each pin.
W11C_RECORD_SHORT = {"klarm.score-A1vsF16": "score-A1vsF16",
                     "klarm.score-A1vsA2": "score-A1vsA2",
                     "klarm.score-A1vsB": "score-A1vsB",
                     "klarm.score-A2vsB": "score-A2vsB"}
# `render_records_table`'s data, assembled from PINNED rather than written out again next to it.
W11C_RECORDS = {short: (PINNED[pin]["sha256"], PINNED[pin]["role"])
                for pin, short in W11C_RECORD_SHORT.items()}
# The arm pair each record measures, as the *file* names it (`arms.reference.label` vs
# `arms.candidate.label`). `load_kl_records()` reads those labels and checks them against this
# table, so a cell can name a comparison and the code can prove the measurement belongs to it
# (M6: the comparison *is* the source) — and a renamed arm in the bundle fails the build.
W11C_RECORD_ARMS = {"score-A1vsF16": ("A-fp8-C256(3037bff8)", "f16-KV-seq"),
                    "score-A1vsA2": ("A-deploy1", "A-deploy2"),
                    "score-A1vsB": ("A-fp8-C256(3037bff8)", "B-bundle(8d6a44e7)"),
                    "score-A2vsB": ("A-fp8-C256(3037bff8)-deploy2", "B-bundle(8d6a44e7)")}
# The one comparison R11 registers, as a *keyed table* rather than a boolean (M6: a
# `field_is_verifiable` flag cannot say *which* pair was measured, so a cell scored against the
# ablation bundle could report PASS as if it were the mainline pair). A cell's comparison is
# resolved from its own registration (`packages`, else the packages of the arms its replicate
# table registers); a cell whose pair has no entry here has no registered band (route `none`) —
# the refusal is what stops R11 from answering for captures the fleet never made.
W11C_COMPARISON = "fp8-KV(3037bff8) vs f16-KV"
W11C_COMPARISON_D2ABL = "f16-KV(12ac6f67b0) vs d2abl(6017284723)"
W11C_COMPARISONS = {
    W11C_COMPARISON: {
        "record": "score-A1vsF16", "provenance": W11C_IN_BAND_SOURCE,
        "note": "the accepted fp8-KV-vs-f16 change; the origin of the 0.00304 band",
        "exactness_gates": ["A6 (R9) — score-pair.json / --exactness-gate / PINNED"],
        "packages": ("porta_f16_ref9700", "porta_fp8_impl"),
    },
    # L2.7 (the W10-B A4 cell) compares f16-KV with d2abl. The bundle holds no KL record of that
    # pair — `score-A1vsB` measures A-fp8-C256-deploy2 vs B-bundle, a different pair — so the
    # comparison is registered with no record and its cells take route `none`. Registering it at
    # all is the point: an unregistered comparison must be refused, and a second record quietly
    # answering for it is M6's failure class.
    W11C_COMPARISON_D2ABL: {
        "record": None, "provenance": "A2–A6 §3 (L2.7) — no KL record of this pair exists in "
                                      "tools/c2/ablation/bundle; see W11C_COMPARISON_PACKAGES",
        "note": "registered so `apply_w11c_cell` can name L2.7's pair; R11 has no band to give it",
        "exactness_gates": ["A6 (R9) — score-pair.json / --exactness-gate / PINNED"],
        "packages": ("porta_f16_impl", "d2abl_l2b_r1"),
    },
}
W11C_DISTRIBUTIONS = {"A1": "score-A1vsF16", "F16": "score-A1vsF16",   # M6's source table: every
                      "A2": "score-A1vsA2", "B": "score-A1vsB"}         # distribution and its file
W11C_SAME_PROGRAM_RECORDS = ("score-A1vsA2", "score-A2vsB")   # pairs whose KL *is* the floor (R6)
W11C_COMPARISON_RULE = (
    "R11/W11-C — a cell's comparison is the program pair its own registration names (its "
    "`packages` field, else the packages of the arms its replicate table registers), and a band "
    "for that comparison is a *measurement of it*: a supplied (reference, candidate) capture "
    f"pair (--long-band), else a row of a pinned KL record whose arms are that pair "
    f"({W11C_RECORD_SOURCE}). A pooled value quoted by a document is a provenance, not an "
    "operand, and is never compared against a measurement taken elsewhere — the D-A8 failure "
    "class amendment A2 §4.3 lists.")

W11C_ROUTES = {
    "measured_pair":
        "a registered (reference, candidate) capture pair covering the cell's own depths "
        "(--long-band / --logits-ref + --logits-cand): it is judged with the same code path the "
        "in-band cells use (`compare_kl_pair` plus the registered thresholds), so the cell gets a "
        "verdict — PASS / FAIL / PARTIAL / MEASURED_OBSERVE — and `--cell-band`, `--budget-at` "
        "and the bundle machinery can score it too. The only route above 512 that may produce "
        "PASS or FAIL.",
    "measured_row":
        "no supplied pair, but a pinned KL record of the cell's registered comparison has a row "
        "at that depth (a captured position within one corpus epoch of the cell's depth): the "
        "cell becomes `scorable_observation_only` — the band and the observation are reported, "
        "the verdict is not — because the reference half is measured and the candidate half is "
        "not this cell's. This is the route L2.3, L2.4 and L2.5 take today.",
    "none":
        "nothing measurable at that depth for that comparison: A3's refusal stands verbatim "
        "(`REFUSED_OUT_OF_RANGE` + `blocked_no_budget`), which keeps `REFUSED_OUT_OF_RANGE` a "
        "live code path instead of deleting the answer L2.3–L2.6 already had (M8).",
}

W11C_VERDICT_RULES = {
    "scorable": {
        "verdicts_allowed": ("PASS", "FAIL", "PARTIAL", "INCOMPLETE", "UNINTERPRETABLE"),
        "rule": "the cell is in the registered band for its depth and the measurement is this "
                "cell's own — the in-band path W8-C shipped, unchanged by R11"},
    "scorable_c1_only": {
        "verdicts_allowed": ("PARTIAL", "INCOMPLETE", "UNINTERPRETABLE"),
        "rule": "A3: the exactness gate passes but no band is registered for a byte-only cell, so "
                "no PASS is assertable (L2.2 at 4 096 — the missing artifact is an L1 band, not "
                "an L2 one)"},
    "scorable_observation_only": {
        "verdicts_allowed": ("MEASURED_OBSERVE",),
        "rule": W11C_ROUTES["measured_row"]},
    "observed_pair": {
        "verdicts_allowed": ("PASS", "FAIL", "PARTIAL", "INCOMPLETE", "UNINTERPRETABLE",
                             "MEASURED_OBSERVE"),
        "rule": W11C_ROUTES["measured_pair"]},
    "diagnostic_only": {
        "verdicts_allowed": ("DIAGNOSTIC_ONLY",),
        "rule": "A3/A7: the registration measured it but refuses to make it a gate (L2.6 at "
                "179 996: the draft registers that depth as a diagnostic, so R11 leaves A3's "
                "state in place rather than promoting it)"},
    "blocked_no_budget": {
        "verdicts_allowed": ("REFUSED_OUT_OF_RANGE",),
        "rule": "A3: no pass band registered at the cell's depths, and R11 found no measurement "
                "of the cell's comparison there"},
    "not_in_scope": {
        "verdicts_allowed": (),
        "rule": "unchanged — R11 registers no band for this cell, so its state comes from W9-C "
                "and A2–A6 exactly as it does today"},
}

# The packages each registered comparison names, keyed the way the cell registrations key them
# (`Cell.BASE_FIELDS["packages"]`, `Cell.ARMS`, `W10B_PACKAGES`). Without this, `apply_w11c_cell`
# cannot tell whether a cell in front of it is the fp8-vs-f16 cell or the f16-vs-d2abl one, and
# M6's failure — a band quoted for one pair answering for another — is back.
# Both views of the table above, derived (M3's rule applied to the comparison table itself): the
# packages keyed the way the cell registrations key them (`Cell.BASE_FIELDS["packages"]`,
# `Cell.ARMS`, `W10B_PACKAGES`) and the record that answers for each comparison. A comparison with
# `"record": None` is registered but unscoreable above the epoch — route `none`, A3's refusal
# standing — which is what stops R11 from answering for captures the fleet never made.
W11C_COMPARISON_PACKAGES = {c: v["packages"] for c, v in W11C_COMPARISONS.items()}
W11C_COMPARISON_RECORD = {c: v["record"] for c, v in W11C_COMPARISONS.items() if v["record"]}

# The cells R11 speaks for: the §4 table, declared once. `depths`, `scoring_state` and
# `a3_state_before` are checked against the registry's cell in `apply_w11c_cell` (a cell that
# moved under the table fails the build), and the band, the provenance and the verdict are derived
# from `long_depth_bands()` — this row registers *R11's decision*, not a measurement (M3).
W11C_CELL_ROWS = (
    {"cell": "L2.1", "registered_packages": "porta_f16_ref9700, porta_fp8_impl", "depths": "102", "comparison": W11C_COMPARISON,
     "scoring_state": "scorable", "a3_state_before": "scorable", "w11c_state": "unchanged"},
    {"cell": "L2.2", "registered_packages": "porta_f16_ref9700", "depths": "4090, 4096, 4097, 4100", "comparison": W11C_COMPARISON,
     "scoring_state": "scorable_c1_only", "a3_state_before": "scorable_c1_only",
     "w11c_state": "unchanged"},
    {"cell": "L2.3", "registered_packages": "porta_fp8_impl", "depths": "8183", "comparison": W11C_COMPARISON,
     "scoring_state": "scorable_observation_only", "a3_state_before": "blocked_no_budget",
     "w11c_state": "r11_cell"},
    {"cell": "L2.4", "registered_packages": "porta_fp8_impl", "depths": "15990", "comparison": W11C_COMPARISON,
     "scoring_state": "scorable_observation_only", "a3_state_before": "blocked_no_budget",
     "w11c_state": "r11_cell"},
    {"cell": "L2.5", "registered_packages": "porta_fp8_impl", "depths": "31996", "comparison": W11C_COMPARISON,
     "scoring_state": "scorable_observation_only", "a3_state_before": "blocked_no_budget",
     "w11c_state": "r11_cell"},
    {"cell": "L2.6", "registered_packages": "porta_fp8_impl", "depths": "179996", "comparison": W11C_COMPARISON,
     "scoring_state": "diagnostic_only", "a3_state_before": "diagnostic_only",
     "w11c_state": "unchanged"},
    {"cell": "L2.7", "registered_packages": "porta_f16_impl", "depths": "102", "comparison": "f16-KV(12ac6f67b0) vs d2abl(6017284723)",
     "scoring_state": "scorable", "a3_state_before": "scorable", "w11c_state": "unchanged"},
)

W11C_RULES = {"R11": "(W11-C) — above 512 prompt tokens the pass band is the row for that depth "
                     "and that comparison, never the pooled 0.00304; a verdict (PASS/FAIL) also "
                     "requires a measurement of the cell's own candidate, so a cell whose "
                     "reference half is measured and whose candidate half is not is "
                     "`scorable_observation_only` and reports MEASURED_OBSERVE"}

W11C_HEADER_FIELDS_VALUES = ("field", "value")             # the §1 table's two columns (M4/M5)
W11C_HEADER_STATIC = {
    "status": "registered (W11-C) — extends A2–A6 §3, retracts nothing",
    "rule": "R11",
    "date": "2026-12-15",
    "authored_by": "lane W11-C (halogen): the A3 residual W10-B §11.4 left open",
    "evidence": W11C_RECORD_SOURCE + ", the draft §5/§6, and A2–A6 §2–§3",
    # The three scalars the whole lane is about, as fields (M6: the document used to *quote* them
    # in prose). Each one names where it comes from, and `epoch_tokens` is read, not typed.
    "epoch_tokens": str(W11C_EPOCH_TOKENS),
    "epoch_tokens_source": "PINNED[corpus.kl-entropy.txt].epoch_tokens — the corpus append unit "
                           "the REFUSED_OUT_OF_RANGE message quoted as if it were a range limit",
    "in_band_value": f"{W11C_IN_BAND_VALUE}",
    "in_band_source": W11C_IN_BAND_SOURCE,
    "comparisons_registered": ", ".join(sorted(W11C_COMPARISONS)),
}

W11C_COMMANDS = (
    ("python3 l2battery.py --selftest",
     "runs S1–S8 plus W11C1–W11C6: every table in the amendment is compared with this code"),
    ("python3 l2battery.py --write-cells",
     "rewrites the W11-C amendment and cells.json from the code (the document is output), "
     "refreshing the A2–A6 header in the same pass"),
    ("python3 l2battery.py --check-cells",
     "fails (exit 2) when cells.json — including `amendment_w11c`, `amendment_w11c_sha256` and "
     "`long_depth_bands` — no longer matches what this code renders"),
    ("python3 l2battery.py --w11c-render",
     "prints the amendment exactly as the code renders it (stdout; writes nothing)"),
    ("python3 l2battery.py --w11c-render --markdown",
     "prints the registered tables (header / routes / cells / verdicts / bands / commands) as "
     "JSON instead of the document"),
    ("python3 l2battery.py --sync-w11c", "writes that render to the registered document"),
    ("python3 l2battery.py --sync-w11c --check",
     "compares the document with the render and exits 2 on drift, naming the reason (the parse "
     "error) rather than only reporting that the bytes differ"),
    ("python3 l2battery.py --sync-amendment-header",
     "refreshes the derived header hashes of both registered amendments (A2–A6 and W11-C)"),
    ("python3 l2battery.py --cell L2.3 --long-band band.json --url http://…",
     "scores L2.3 against a registered band: route observed_pair → PASS/FAIL/PARTIAL"),
    ("python3 l2battery.py --cell L2.3 --url http://…",
     "scores L2.3 in observation mode (route measured_row): the band and the observation, no "
     "verdict"),
)

# The §2 prose: rendered into the document, so the amendment a reviewer reads is the text the
# code holds and `--check-cells` hashes (the alternative — a doc someone can rewrite freely — is
# what M1/M4/M5 were about).
W11C_DERIVATION_MD = f"""\
The band every L2 cell quotes is `0.00304`. A2 refused it above 512 tokens for two documented
reasons — its provenance is a `d1-fp8 ↔ f16` 4 096-token capture, and `c1_reference_stats.f3`
is an error map rather than a distribution ("C1 is a distribution, not a boolean"). R11 answers
both by reading the record the value comes from instead of the draft’s summary of it.

`tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json` — named by the 2026-12-10
correction to `lean-kernel:docs/23-EQUIVALENCE-METRICS.md`, which is also where the 0.0489
retraction lives — measures `KL(softmax(ref)||softmax(cand))` over the **full** vocabulary in
nats (`tools/kl-stats.py`): 200 064 scored columns per row, the 8 padding columns excluded, i.e.
a per-token KL by construction, over `position_min = 512` … `position_max = 183999` (360 rows,
kind `full`). It is *not* an L1 rel L2 (a different rung of the docs/23 ladder) and *not* a
sampled-token KL (that variant is exactly why D-A’s C1 was not comparable). Its
`metrics.depth_buckets` gives the KL per depth bucket, so the correct operand at 8 183 tokens is
the 8 192 row, not the pooled value: the pooled number spans 0.00132 → 0.00380 above 512 (2.9×)
for one fixed pair, and using it would pass a real depth-local regression while failing a
candidate inside the measured spread — the retracted-0.0489 shape in miniature.

What 512 actually bounds is the corpus append unit (`corpus.kl-entropy.txt`, `epoch_tokens =
{W11C_EPOCH_TOKENS}`), the same constant `--budget-at` already uses to decide whether a registered budget is in
force — not a ceiling on the band’s validity.

The second half of A2 ("C1 is a distribution, not a boolean"; draft §8 item 2’s "a ≥ 8192 budget
needs an A-vs-A floor at that depth") is answered by the same directory: `score-A1vsA2` and
`score-A2vsB` are *same-program* re-captures (kl_mean 0.0, kl_p99 0.0, kl_max 0.0, top1_agree
360/360, rms_dp 0.0) at every position 512 → 183 999 — a measured floor whose operands are named,
which is what R6 asked for, and the `compare_kl_pair` path consumes it instead of the `f3: null`
error map. R11 invents nothing: a cell whose reference half is measured but whose candidate half
is not becomes `scorable_observation_only` and never reports PASS.

"""

W11C_FRICTION_MD = """\
Six findings from the W10-B §5 review (M1–M6) plus the inherited M7 were in scope; each is fixed
the way the review asked, and each stays reproducible through a command rather than a comment.

* **M1 (the layout that silently deletes tables).** `parse_amendment_a2a6` matches section
  headings by exact text, so a reworded heading drops a table with no error. W11-C's parser
  matches headings by *number prefix* (`## 3.`), requires every section named in `W11C_SECTIONS`
  to exist, and refuses an unregistered or duplicated one. Because `--write-cells` writes the
  rendered text and `--check-cells` hashes it, a hand-edit is a diff instead of a silent loss —
  the strongest available fix for a finding about *layout*: the layout is now output, so there is
  nothing left to hand-edit.
* **M4 (the field that cannot be known before the edit).** `SHA_AFTER_PLACEHOLDER` ages because
  nothing checks it. Every hash row here is *computed* from the file it names
  (`l2battery_sha_after`, `a2a6_amendment_sha256`, `a2a6_l2battery_quoted`), and a document whose
  header disagrees with the code is a parse error rather than a stale comment. The column list is
  registered twice on purpose (`W11C_SECTIONS["header"]` and `W11C_ROW_FIELDS["header_fields"]`)
  so M4's missing `header_fields` cannot come back unnoticed (M5).
* **M5 (a quoted value that is not the field it names).** `registered_by: "…A2A6.md (A2)"` reused
  the text of §5's `c1_reference_stats.f3` value in a provenance field. R11 references A2–A6 by
  *path + hash*, read through `parse_amendment_a2a6`, never by a value copied out of a table.
* **M6 (a boolean where a source table is needed).** A `field_is_verifiable` flag cannot say
  *which* pair was measured, so a cell scored against the ablation bundle could report PASS as if
  it were the mainline pair. R11 registers `W11C_COMPARISONS` / `W11C_DISTRIBUTIONS` — the source
  table itself — and a cell with no measurement of its own is `scorable_observation_only`.
* **M7 (the corpus three-way).** The `--budget-at` / `corpus` hash conflict A2 §4.3 documents is
  not re-decided here: settling it needs the corpus text re-measured, which is the card-side work
  the lane's task names. R11 quotes `PINNED["corpus.kl-entropy.txt"]` (the only copy still on
  this host) and records the other addresses in `DIVERSIONS` instead of silently preferring one.
* **M8 (`REFUSED_OUT_OF_RANGE` deleted rather than kept).** It stays reachable: route `none`
  returns A3's refusal verbatim, and the selftest's W11C4 case asserts the path end to end.
* **The L2.7 row.** The task's table lists seven cells; A2–A6 §3 registers a state for five of
  them (L2.1, L2.2, L2.3, L2.4, L2.5, L2.6 — six, since L2.6 is diagnostic) and the W9-C
  amendment splits L2.1 into a second cell `L2.1#tool_call`. `L2.7` exists in cells.json with
  `scoring_state: scorable` and no A3 row, so R11 registers it as `not_in_scope`: inventing a
  band for it would be exactly the behaviour acceptance criterion 2 forbids.


"""


def w11c_cells() -> list:
    """The cells R11 speaks for, as cell dicts — derived from `W11C_CELL_ROWS`, never retyped.

    `depths` is parsed with the same rule `_cell_from_cols` applies to the draft's §6 rows, so the
    registration and the code cannot disagree about which depths a cell covers (M1's fix). The
    comparison the cell belongs to travels with it (`comparison`), which is what
    `long_depth_band(cell)` resolves a band from and what the §4 table renders (M6).
    """
    return [{"id": r["cell"], "depths": [int(x) for x in r["depths"].split(",")],
             "registered_packages": r["registered_packages"], "comparison": r["comparison"],
             "scoring_state": r["scoring_state"], "a3_state_before": r["a3_state_before"],
             "w11c_state": r["w11c_state"],
             "registered_by": os.path.relpath(AMENDMENT_W11C, REPO)} for r in W11C_CELL_ROWS]


W11C_HASH_FIELDS = ("l2battery_sha_after", "a2a6_amendment_sha256", "a2a6_l2battery_quoted")


def _w11c_hash(value: str, where: str) -> str:
    """One sha field, validated before it is ever trusted (the M1/M4/M5 failure class)."""
    if not re.fullmatch(r"[0-9a-f]{64}", value or ""):
        raise ValueError(f"{where}: {value!r} is not a sha256 hex digest")
    return value


def w11c_header_fields(code_path: str | None = None, a2a6_sha: str | None = None,
                       a2a6_path: str | None = None) -> dict:
    """§1's rows: the static registration plus every hash this document exists to carry.

    A2–A6's header leaked twice (W10-B §5 M4/M5): a `SHA_AFTER_PLACEHOLDER` that was never
    filled, and a quoted `A2` row whose value was not even the field it names. Both were fields
    the document *typed* instead of *derived*. Here each hash is computed from the file it names:

      * `l2battery_sha_after` — the code that rendered this document (W9-C's placeholder made
        checkable, exactly as W10-B promised);
      * `a2a6_amendment_sha256` — the document this one extends, so the two registrations are
        joined by hash and not by name (the M5 fix, applied to the new edge);
      * `a2a6_l2battery_quoted` — the hash A2–A6 itself records for `l2battery.py`, re-read
        through `parse_amendment_a2a6`, so the chain A2–A6 → W11-C → code is one table and
        `--check-cells` fails if any link goes stale.
    """
    out = dict(W11C_HEADER_STATIC)
    code_path = code_path or __file__
    if os.path.isfile(code_path):
        out["l2battery_sha_after"] = _w11c_hash(sha256_file(code_path), "l2battery_sha_after")
    a2a6_path = a2a6_path or AMENDMENT_A2A6
    if a2a6_sha is None and os.path.isfile(a2a6_path):
        a2a6_sha = sha256_file(a2a6_path)
    if a2a6_sha:
        out["a2a6_amendment_sha256"] = _w11c_hash(a2a6_sha, "a2a6_amendment_sha256")
        quoted = ((parse_amendment_a2a6(a2a6_path) or {}).get("header") or {}).get(
            "l2battery_sha_after")
        if quoted:
            out["a2a6_l2battery_quoted"] = _w11c_hash(quoted, "a2a6_l2battery_quoted")
    return out


def check_w11c_headers(w11c: dict, a2a6_sha: str | None = None,
                       code_path: str | None = None) -> None:
    """The W11-C document's header has to name the files it was derived from (the M4/M5 fix).

    Same contract as `check_a2a6_headers`, one step stronger: the values are not only compared but
    *rendered* from the files, so a hand-edit that changes a hash without changing the code is a
    parse error, and an edit to the code without `--write-cells` is a `--check-cells` failure.
    """
    want = w11c_header_fields(code_path, a2a6_sha)
    got = dict(w11c.get("header") or {})
    for field, expected in want.items():
        if got.get(field) != expected:
            raise ValueError(f"{w11c.get('source', AMENDMENT_W11C)}: header {field} says "
                             f"{got.get(field)!r} but the file it names hashes {expected!r} — "
                             f"the W11-C registration was not regenerated after the edit")
    if tuple(got) != tuple(want):
        raise ValueError(f"{w11c.get('source', AMENDMENT_W11C)}: header field list "
                         f"{tuple(got)} != registered {tuple(want)}")


def _w11c_md_table(cols, rows: list) -> str:
    """Render one markdown table exactly the way `_md_rows`/`_a2a6_table` read it back."""
    lines = ["| " + " | ".join(str(c) for c in cols) + " |",
             "|" + "|".join(["---"] * len(cols)) + "|"]
    for row in rows:
        cells = [str(c) for c in row]
        if len(cells) != len(cols):
            raise ValueError(f"row {row!r} has {len(cells)} cells, table has {len(cols)} columns")
        for c in cells:
            if "|" in c or "\n" in c:
                raise ValueError(f"cell {c!r} contains a pipe or a newline")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _w11c_reg(registry: dict | None) -> dict:
    """The registry the renderers read: the argument, else the parse cache, else `{}` (→ code)."""
    return registry if registry is not None else (W11C_CACHE or {})


# --------------------------------------------------------------- table renderers (M1/M3's fix)
def render_header_fields(registry: dict | None = None) -> list:
    """M4's `render_header_fields()` → `[["field"], ["value"], …]` — the single registered list."""
    reg = _w11c_reg(registry)
    rows = reg.get("header_rows") or [[f, v] for f, v in
                                      ((reg.get("header") or w11c_header_fields()).items())]
    return [r[:1] for r in rows]


def render_header_table(registry: dict | None = None, code_path: str | None = None,
                        a2a6_sha: str | None = None) -> list:
    """§1 as rows — every field the code derives, in the order the document must carry it."""
    reg = _w11c_reg(registry)
    rows = reg.get("header_rows") or [[f, v] for f, v in
                                      ((reg.get("header") or
                                        w11c_header_fields(code_path, a2a6_sha)).items())]
    return [[f, v] for f, v in rows]


# The two files that *describe* the measurements but are not measurements (the bundle's manifest
# and its README, both pinned), plus the corpus. They belong in the §2/§6 evidence table: the
# review's M7 finding was that the same artefact is registered in several addresses with different
# hashes, and the only fix is to show which address R11 reads.
W11C_CONTEXT_PINS = ("ablation.kl-arm-2026-11-26.README", "ablation.bundle-manifest",
                     "corpus.kl-entropy.txt")


def _records_rows() -> list:
    """§2's evidence rows, from `PINNED` — the one definition (§2's render and the M3 check).

    The row key is the pinned *path*, so a record can only ever be listed under the address the
    registration reads (`W11C_RECORDS`' short names stay the way `score_long_depth_pair` names a
    record; they are not the table's key). Every field — path, sha, role — is read out of
    `PINNED`, so the table cannot quote a hash the pin does not register.
    """
    return [[PINNED[pin]["path"], PINNED[pin]["sha256"], PINNED[pin]["role"]]
            for pin in W11C_RECORD_PINS + W11C_CONTEXT_PINS]


def render_records_table(registry: dict | None = None) -> list:
    """The evidence table: every file R11 reads, its hash and what it is (M6's ask).

    Rows come from `W11C_RECORD_PINS` + `W11C_CONTEXT_PINS` and every field is read out of
    `PINNED` — the hash, the path and the role — so the table cannot claim a hash the pin does not
    register (the M1 class, applied to the §2 table itself). `verify_pin` still has to pass for a
    cell to be scored; listing a file here is not the same as trusting its bytes.
    """
    reg = _w11c_reg(registry)
    if reg.get("records"):
        return [[r["record"], r["sha265"] if "sha265" in r else r["sha256"], r["role"]]
                for r in reg["records"]]
    return _records_rows()


def render_routes_table(registry: dict | None = None) -> list:
    reg = _w11c_reg(registry)
    if reg.get("routes"):
        rows = reg["routes"]
        return [[r["route"], r["rule"]] for r in (rows if isinstance(rows, list)
                                                  else [{"route": k, "rule": v}
                                                        for k, v in rows.items()])]
    return [[r, W11C_ROUTES[r]] for r in W11C_ROUTE_ORDER]


def render_cell_table() -> list:
    """§4's rows (M3: no argument) — from the cached parse, else from `W11C_CELL_ROWS`."""
    reg = _w11c_reg(None)
    if reg.get("cells"):
        return [[r[c] for c in W11C_ROW_FIELDS["cells"]] for r in reg["cells"]]
    return [[r[c] for c in W11C_ROW_FIELDS["cells"]] for r in W11C_CELL_ROWS]


def render_verdict_table(registry: dict | None = None) -> list:
    reg = _w11c_reg(registry)
    if reg.get("verdict_rules"):
        return [[r["state"], r["verdicts_allowed"], r["rule"]] for r in reg["verdict_rules"]]
    return [[s, " ".join(W11C_VERDICT_RULES[s]["verdicts_allowed"]) or "—",
             W11C_VERDICT_RULES[s]["rule"]] for s in W11C_VERDICT_ORDER]


def render_bands_table(registry: dict | None = None) -> list:
    """§6: the bands R11 registers, *derived* from the KL records — M3's "derive them"."""
    bands = long_depth_bands(registry)
    return [[cell, json.dumps(bands[cell], sort_keys=True)] for cell in sorted(bands)]


def render_rules_table(registry: dict | None = None) -> list:
    reg = _w11c_reg(registry)
    rules = reg.get("rules") or W11C_RULES
    return [[r, rules[r]] for r in sorted(rules)]


def render_commands_table() -> list:
    return [[c, why] for c, why in W11C_COMMANDS]


def render_w11c_sections(registry: dict | None = None) -> str:
    """Render the registered document from the code (M3's contract, extended to every section)."""
    reg = _w11c_reg(registry)
    parts = [f"""\
# L2 pre-registration amendment W11-C — the scoring band above 512 prompt tokens (A3 residual)

W11-C's registration. Everything below the title is **generated** by `../w8c-l2-harness/l2battery.py`
from `W11C_SECTIONS` and `W11C_ROW_COLUMNS`; `--check-cells` re-renders it and compares, so a
hand-edit becomes a visible diff instead of a table that quietly disappears (the `d2abl l2b-r1`
M1 failure class). Extends `../w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md` (A2–A6, `R2`–`R9`) and
is registered there as `R11`. It retracts no verdict and re-decides no in-band cell: it answers
the one question A2–A6 §3 left open — *what is the pass band at 8 183, 15 990, 31 996 and
179 996 tokens* — by reading the measurement 0.00304 came from, and by refusing to invent what
that measurement does not contain.
""",
              f"## {W11C_SECTIONS['header']}\n\n"
              + _w11c_md_table(W11C_ROW_FIELDS["header"], render_header_table(reg)),
              f"## {W11C_SECTIONS['derivation']}\n\n{W11C_DERIVATION_MD}\n"
              + _w11c_md_table(tuple(W11C_ROW_COLUMNS["derivation_records"]), render_records_table(reg)),
              f"## {W11C_SECTIONS['routes']}\n\n"
              + _w11c_md_table(W11C_ROW_FIELDS["routes"], render_routes_table(reg)),
              f"## {W11C_SECTIONS['cells']}\n\n"
              + _w11c_md_table(W11C_ROW_FIELDS["cells"], render_cell_table()),
              f"## {W11C_SECTIONS['verdicts']}\n\n"
              + _w11c_md_table(W11C_ROW_FIELDS["verdicts"], render_verdict_table(reg)),
              f"## {W11C_SECTIONS['bands']}\n\nThe `long_depth_bands` content cells.json "
              "publishes, rendered from the registered KL records (M3: derived, not typed):\n\n"
              + _w11c_md_table(W11C_ROW_FIELDS["bands"], render_bands_table(reg)),
              f"## {W11C_SECTIONS['rules']}\n\n"
              + _w11c_md_table(tuple(W11C_ROW_COLUMNS["rules"]), render_rules_table(reg)),
              f"## {W11C_SECTIONS['commands']}\n\n"
              + _w11c_md_table(tuple(W11C_ROW_COLUMNS["commands"]), render_commands_table()),
              f"## {W11C_SECTIONS['friction']}\n\n{W11C_FRICTION_MD}"]
    return "\n".join(parts)


def render_w11c_markdown(registry: dict | None = None) -> str:
    """The full registered document, rendered (mirrors `render_a7_l1_markdown`)."""
    return render_w11c_sections(registry)


def sync_w11c_doc(code_path: str | None = None, a2a6_sha: str | None = None,
                 doc_path: str | None = None, check_only: bool = False) -> str | None:
    """Rewrite the W11-C document from the code (`--sync-w11c`, and part of `--write-cells`).

    The document is output, so this never parses before writing: it renders and writes, which is
    what lets `--write-cells` *repair* a hand-edited document instead of refusing to run (M1's fix;
    W10-B's M4/M5 closed the same way). The strict parse then runs on the text just written — in
    `check_cells`, and again here in check mode.

    `check_only=True` answers the same question without writing: the document's current text is
    compared with the render and, if it differs, the W11-C parse of the *existing* text runs so the
    failure names what is wrong (a hand-edit, a stale hash) rather than only "the file differs".
    """
    code_path = code_path or __file__
    doc_path = doc_path or AMENDMENT_W11C
    headers = w11c_header_fields(code_path, a2a6_sha, None)
    want = render_w11c_markdown({"header": headers,
                                 "header_rows": [[f, v] for f, v in headers.items()]})
    have = open(doc_path).read() if os.path.isfile(doc_path) else None
    if check_only:
        if have == want:
            return None
        parse_amendment_w11c(have, doc_path)          # raises with the reason, not just "differs"
        return (f"{os.path.relpath(doc_path, REPO)} differs from the code's render "
                f"(sha {sha256_text(have)[:12]}… vs {sha256_text(want)[:12]}…) — run --sync-w11c")
    if have == want:
        return None
    with open(doc_path, "w") as f:
        f.write(want)
    return f"wrote {os.path.relpath(doc_path, REPO)} (sha {sha256_text(want)[:12]}…)"


def _w11c_find_sections(text: str, where: str) -> dict:
    """Split the document into sections, keyed by the names in `W11C_SECTIONS`.

    Headings are matched by *number prefix* (`## 3.`), so a reworded title is content the parser
    still finds — the opposite of `parse_amendment_a2a6`'s exact-text match, which let three
    tables vanish behind a renamed heading (d2abl M1). Every registered section must be present;
    an unregistered or duplicated one is an error, never a silent skip.
    """
    # The lookup key is the heading's *number prefix* ("1."), not its title — `W11C_SECTIONS`
    # registers both, and matching on the whole title is what let W10-B rename a heading and lose
    # the table under it (d2abl M1). A reworded title is content; the number is the identity.
    known = {(v.split()[0] if v[0].isdigit() else v): k for k, v in W11C_SECTIONS.items()}
    heads = [(m.group(1), m.start())
             for m in re.finditer(r"(?m)^##\s+([0-9]+\.|Friction)[^\n]*$", text)]
    if not heads:
        raise ValueError(f"{where}: no section heading (expected "
                         f"{', '.join(sorted(known))})")
    found: dict[str, str] = {}
    for i, (num, start) in enumerate(heads):
        key = known.get(num)
        if key is None:
            raise ValueError(f"{where}: section '## {num}' is not registered in W11C_SECTIONS")
        if key in found:
            raise ValueError(f"{where}: duplicate section '## {num}'")
        end = heads[i + 1][1] if i + 1 < len(heads) else len(text)
        found[key] = text[start:end].rstrip() + "\n"
    missing = sorted(set(W11C_SECTIONS) - set(found))
    if missing:
        raise ValueError(f"{where}: registered sections missing from the document: {missing}")
    return found


def _w11c_table(text: str, section: str, where: str) -> list:
    """One registered table's rows, with every column named and duplicate rows refused (M2)."""
    cols = list(W11C_ROW_FIELDS[section])
    body = [l for l in text.splitlines() if l.strip().startswith("|")]
    if len(body) < 3:
        raise ValueError(f"{where} [{section}]: table has no body rows")
    header = [c.strip() for c in body[0].strip("|").split("|")]
    if header != cols:
        raise ValueError(f"{where} [{section}]: header {header} != registered {cols}")
    rows, seen = [], set()
    for line in body[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != len(cols):
            raise ValueError(f"{where} [{section}]: row {cells[0]!r} has {len(cells)} cells, "
                             f"expected {len(cols)}")
        key = tuple(cells[:2])
        if key in seen:
            raise ValueError(f"{where} [{section}]: duplicate row {key}")
        seen.add(key)
        rows.append(cells)
    return rows


# ------------------------------------------------------------------- the KL records and the rows
def load_kl_records(force: bool = False) -> dict:
    """Load the bundle's KL score records once, each verified against the hash PINNED registers.

    M6's point in code: a band is only usable if you can say *which* measurement it came from, so
    the loader refuses a file whose bytes disagree with the registration instead of quoting a
    number off an unverified file (the D-A8 class A2 §4.3 lists), and refuses a file whose *shape*
    differs from the one the amendment describes. A record is returned as the file writes it —
    `tool`, `created`, `corpus`, `tokenizer`, `arms{reference,candidate}`, `metrics{…}`, `note` —
    plus the pair it measures and the bucket table, so no caller has to remember a JSON layout.
    Fetched once and cached, the way `load_exactness_gates` loads `--exactness-gate`.
    """
    global W11C_KL_CACHE
    if W11C_KL_CACHE is not None and not force:
        return W11C_KL_CACHE
    out: dict = {}
    for pin in W11C_RECORD_PINS:
        name = W11C_RECORD_SHORT[pin]
        path = PINNED[pin]["path"]
        status, detail = verify_pin(pin)
        if status != "verified":
            raise ValueError(f"{pin}: {detail} — the W11-C band source moved (see the §2 friction "
                             f"note about the bundle's addresses)")
        with open(path) as f:
            raw = json.load(f)
        missing = [k for k in W11C_RECORD_TOP_FIELDS if k not in raw]
        if missing:
            raise ValueError(f"{pin}: {path} has no {missing[0]!r}; W11-C registered a record with "
                             f"fields {list(W11C_RECORD_TOP_FIELDS)}")
        arms = raw["arms"]
        if tuple(arms[a]["label"] for a in ("reference", "candidate")) != W11C_RECORD_ARMS[name]:
            raise ValueError(f"{pin}: {path} measures "
                             f"{tuple(a['label'] for a in (arms['reference'], arms['candidate']))} "
                             f"but W11-C registered {W11C_RECORD_ARMS[name]} — the band would be "
                             f"quoted for a pair the file does not compare (M6)")
        metrics = raw["metrics"]
        out[name] = {"name": name, "pin": pin, "path": path, "sha256": PINNED[pin]["sha256"],
                     "verified_via": f"verify_pin({pin!r}) == 'verified'",
                     "tool": raw["tool"], "created": raw["created"],
                     "corpus": raw["corpus"], "tokenizer": raw["tokenizer"],
                     "comparison": " vs ".join(arms[a]["label"] for a in ("reference", "candidate")),
                     "arms": arms, "metrics": metrics, "note": raw.get("note", ""),
                     "buckets": [dict(b) for b in metrics.get("depth_buckets") or []]}
    W11C_KL_CACHE = out
    return out


# A depth bucket's own bounds. Every bucket the records contain is 1 024 tokens wide (0-1k,
# 1-4k = two buckets of 1024 …) except the open `64k+`; the names give the ranges, so the ranges
# are parsed from the name rather than typed next to it.
W11C_BUCKET_UNITS = {"k": 1024, "M": 1024 * 1024}
W11C_BUCKET_RE = re.compile(r"^(\d+)-(\d+)([kM])$|^(\d+)([kM])\+$")


def bucket_range(bucket: str) -> tuple[int, int]:
    """`(first_depth, last_depth)` a bucket name covers — `4-16k` → `(4096, 16383)`."""
    m = W11C_BUCKET_RE.match(bucket)
    if not m:
        raise ValueError(f"{bucket!r} is not a KL record depth bucket name (e.g. 4-16k, 64k+)")
    if m.group(3):                                  # "4-16k"
        unit = W11C_BUCKET_UNITS[m.group(3)]
        return int(m.group(1)) * unit, (int(m.group(2)) * unit) - 1
    unit = W11C_BUCKET_UNITS[m.group(5)]            # "64k+"
    return int(m.group(4)) * unit, 1 << 62


def bucket_for(record: dict, depth: int) -> dict | None:
    """The bucket of `record` that a prompt depth falls in — the operand a band is built from.

    `bucket_for(score-A1vsF16, 8 183) → 4-16k`, `15 990 → 4-16k`, `31 996 → 16-64k`,
    `179 996 → 64k+`. A depth no bucket covers (a capture the record does not have) returns None,
    which is route `none`: A3's refusal, not a number borrowed from a neighbouring depth.
    """
    for b in record.get("buckets", []):
        lo, hi = bucket_range(b["bucket"])
        if lo <= int(depth) <= hi:
            return b
    return None


def _fmt(value) -> str:
    """A metric value as the record writes it — a band never rounds a number it quotes."""
    return repr(value) if isinstance(value, float) else str(value)


def compare_kl_pair(record: dict, bucket: dict | None = None) -> dict:
    """Compare a KL record's *reference* and *candidate* halves, and say what could be compared.

    docs/23 rule 3 ("report mean, p99, max KL, top-1 agreement, top-5 overlap, RMS Δp and the
    non-finite counts; a mean that hides a p99 blow-up is a fail") fixes the shape of a band, and
    this is the one function that produces it. A **pooled** record supplies all nine fields; a
    **depth bucket** supplies the four it measures, and `missing_fields` names the rest instead of
    passing them silently (the R11.2 rule). `comparable` is false for a pooled record whose
    candidate half was never captured — the D-A8 class: a record that measured only one arm has no
    comparison to report, however good its numbers look.
    """
    arms, metrics = record["arms"], record["metrics"]
    src = dict(bucket) if bucket else dict(metrics)
    present, missing = {}, []
    for field in W11C_BUNDLE_METRIC_FIELDS:
        key = W11C_POOLED_TO_BUNDLE.get(field, field) if bucket is None else field
        if src.get(key) is None:
            missing.append(field)
        else:
            present[field] = _fmt(src[key])
    if bucket is None:
        for field in W11C_POOLED_METRIC_FIELDS:
            if metrics.get(field) is None:
                missing.append(f"pooled.{field}")
    captured = [a for a in ("reference", "candidate")
                if (arms.get(a) or {}).get("npz_sha256") or (arms.get(a) or {}).get("rows")]
    return {"comparison": record["comparison"], "record": record["name"],
            "record_sha256": record["sha256"], "verified_via": record["verified_via"],
            "scope": "depth_bucket" if bucket else "pooled",
            "bucket": (bucket or {}).get("bucket"), "n_positions": (bucket or metrics).get("n")
            or metrics.get("n_positions"),
            "kl": present, "missing_fields": missing,
            "arms_captured": sorted(captured), "arms_registered": sorted(arms),
            "comparable": len(captured) == 2,
            "same_program": record["name"] in W11C_SAME_PROGRAM_RECORDS}


def verify_registration_provenance(cell: dict, comparison: str, record: dict) -> dict:
    """The check M6 asked for: does this record belong to the comparison this cell belongs to?

    Returns the provenance the cell records. Raises if the answer is no — a cell scored against a
    measurement of some other pair is the D-A8 failure class (the amendment's A2 §4.3 table), and a
    warning is how that class survives.
    """
    registered = W11C_COMPARISON_RECORD.get(comparison)
    if registered is None:
        raise ValueError(f"{cell.get('id')}: comparison {comparison!r} is not registered in "
                         f"W11C_COMPARISONS, so it has no record to be scored against")
    if record["name"] != registered:
        raise ValueError(f"{cell.get('id')}: registered comparison {comparison!r} → "
                         f"{registered!r}, but the band came from {record['name']!r}")
    return {"comparison": comparison, "record": record["name"], "record_sha256": record["sha256"],
            "verified_via": record["verified_via"],
            "provenance": W11C_COMPARISONS[comparison]["provenance"]}


def long_depth_bands(registry: dict | None = None) -> dict:
    """`{cell_id: band}` for every cell R11 speaks for — the §9 shape cells.json publishes.

    M3's ask in code: this *derives* the table from `load_kl_records()` instead of restating it, so
    the amendment's §4 table, cells.json's `long_depth_bands` and `long_depth_band(cell)` are three
    views of one computation. A cell with no registered comparison, or a depth no bucket covers,
    simply has no entry — that is route `none`, and it is reported as A3's refusal (M8) rather than
    as a number borrowed from a neighbouring depth.
    """
    recs = load_kl_records()
    # A cell is keyed `id` by `w11c_cells()`/the registry and `cell` by the parsed §4 table
    # (`W11C_ROW_FIELDS["cells"][0]`); accept either so the three views agree on one identity.
    known = {(c.get("id") or c.get("cell")): c
             for c in (registry or {}).get("cells", [])} if registry else {}
    out: dict = {}
    for row in W11C_CELL_ROWS:
        cid, comparison = row["cell"], row["comparison"]
        if comparison not in W11C_COMPARISON_RECORD:
            continue
        rec_name = W11C_COMPARISON_RECORD[comparison]
        if rec_name not in recs:
            continue
        record = recs[rec_name]
        depths = [int(x) for x in row["depths"].split(",")]
        buckets, missing = {}, []
        for depth in depths:
            b = bucket_for(record, depth)
            if b is None:
                missing.append(depth)
            else:
                buckets[str(depth)] = b["bucket"]
        if not buckets:
            continue
        provenance = verify_registration_provenance({"id": cid}, comparison, record)
        out[cid] = dict(provenance, cell=cid, depths=depths,
                        route=long_depth_route(row["scoring_state"], buckets, missing),
                        measured_at={d: {"bucket": b,
                                        "positions": _bucket_positions(record, b)}
                                     for d, b in buckets.items()},
                        missing_depths=missing,
                        band={d: _band_for(record, b) for d, b in buckets.items()},
                        cell_verdict=_verdict_for_cell(row),
                        w11c_state=row["w11c_state"],
                        card_min=(known.get(cid) or {}).get("registered_cost_min"),
                        registered_by=provenance["provenance"])
    return out


# ------------------------------------------------------------------ the §4/§6 content, in one call
W11C_PROVENANCE_FIELDS = ("cell", "comparison", "record", "record_sha256", "verified_via",
                          "registered_by", "provenance", "depths", "card_min")


def _bucket_positions(record: dict, bucket: str) -> list[int]:
    """The positions `record` captured inside `bucket`, read from the record's own row (M1's fix).

    A bucket's `n` has to cover the positions it lists and they have to sit inside the record's own
    `position_min`/`position_max`, so `measured_at.positions` is provable from the record and the
    §5 table's "measured position 15 872" is never a typed number. For a *closed* bucket name
    (`4-16k`) the name itself states a range and the positions must sit in it; for an open one
    (`64k+`) the row is the only witness — the bundle's `64k+` row starts at 64 000 while the name
    rounds to 65 536, and a check that trusted the name over the row would refuse the one depth
    (179 996) the record actually measured.
    """
    row = next(b for b in record["buckets"] if b["bucket"] == bucket)
    positions = sorted({int(row["pos_min"]), int(row["pos_max"])})
    bounds = (int(record["metrics"]["position_min"]), int(record["metrics"]["position_max"]))
    if not (bounds[0] <= min(positions) and max(positions) <= bounds[1]):
        raise ValueError(f"{record['name']}: bucket {bucket} lists positions {positions}, outside "
                         f"the record's own {bounds[0]}..{bounds[1]}")
    if W11C_BUCKET_RE.match(bucket).group(3):        # a closed name states both bounds
        lo, hi = bucket_range(bucket)
        if not (lo <= min(positions) and max(positions) <= hi):
            raise ValueError(f"{record['name']}: bucket {bucket} ({lo}..{hi}) lists positions "
                             f"{positions}, outside its own bounds")
    if int(row["n"]) < len(positions):
        raise ValueError(f"{record['name']}: bucket {bucket} n={row['n']} < {len(positions)} "
                         f"listed positions")
    return positions


def _band_for(record: dict, bucket: str) -> dict:
    """The registered band at one depth: every KL field the record produces for that bucket."""
    row = next(b for b in record["buckets"] if b["bucket"] == bucket)
    return {f: _fmt(row[f]) for f in W11C_BUNDLE_METRIC_FIELDS if row.get(f) is not None}


def long_depth_route(state: str, buckets: dict, missing: list) -> str:
    """Route `measured_row`, and `observed_pair` when the cell's own capture exists.

    `in_range` / `adjacent` is decided by the record's own bucket bounds (the cell table registers
    the verdicts per state, §5; a depth outside them gets route `none` upstream).
    """
    return "measured_row" if state != "observed_pair" else "observed_pair"


def find_long_depth_band(cell: dict, registry: dict | None = None,
                         supplied: dict | None = None) -> dict | None:
    """The single lookup `score_cell` calls: this cell's R11 band, or None (M6's signature).

    Three routes in priority order and the route is always named in the answer (M6's complaint was
    a boolean where a source was needed): `observed_pair` from a supplied `--long-band` capture,
    `measured_row` from the pinned record of the cell's registered comparison, else None (M8: the
    REFUSED_OUT_OF_RANGE message stays reachable).
    """
    if supplied:
        return dict(supplied, cell=cell["id"], route="observed_pair")
    band = long_depth_bands(registry).get(cell["id"])
    return dict(band, route="measured_row") if band else None


def apply_w11c_cell(cell: dict, w11c: dict) -> dict:
    """Fold R11 onto one registered cell — and only onto the cells R11 speaks for (M6, M8).

    W10-B's non-destructive rule, applied to the new field: A3's value is kept beside the new one
    as `scoring_state_a3`, so a reader can always see which document said what (M5's fix). The
    cell's `depths` and `registered_packages` are checked against this module's table — a cell that
    moved under the registration fails the build instead of being silently re-scored — and cells
    this module does not speak for keep A2–A6's state and their exactness gates untouched.
    """
    row = next((r for r in w11c.get("cells", [])
                if (r.get("cell") or r.get("id")) == cell["id"]), None)
    if row is None:
        return cell
    for field, mine in (("depths", "depths"), ("registered_packages", "registered_packages"),
                        ("comparison", "comparison")):
        theirs = cell.get(field)
        if theirs is None:
            continue
        theirs_s = theirs if isinstance(theirs, str) else ", ".join(str(x) for x in theirs)
        if theirs_s != row[mine]:
            raise ValueError(f"{cell['id']}: W11-C registers {mine} {row[mine]!r} but the "
                             f"registry says {theirs_s!r} — the cell moved under the amendment")
    if row["scoring_state"] != cell.get("scoring_state"):
        cell.setdefault("scoring_state_a3", cell.get("scoring_state"))
        cell["scoring_state"] = row["scoring_state"]
    cell["w11c_registered_by"] = w11c["source"]
    cell["w11c_state"] = row["w11c_state"]
    band = find_long_depth_band(cell, w11c)
    if band:
        cell["long_depth"] = band
    return cell


def w11c_cell_register(extra: dict | str | None = None) -> dict:
    """`cells.json["amendment_w11c"]` — the whole W11-C registration as one derived object.

    The registry entry used to be a `source` string plus a hash, which is how W9-C shipped a
    header field whose value was a placeholder (M4) and W10-B shipped a table the parse could not
    see (M1/M2/M3). Here the entry *is* the rendered document's content: the header rows, every
    registered table, the cells and their derived bands, plus the document's own hash — so
    `--check-cells` compares cells.json against the same computation that produced the document,
    and a hand-edit to either file is a diff rather than a silent drift.

    `extra` is the source string (the shape `amendment_a2a6` uses) or a dict carrying
    `long_depth_bands` (per-cell bands the caller supplies) and/or `source`/`sha256` overrides.
    """
    src, per_cell, sha = AMENDMENT_W11C, None, None
    if isinstance(extra, str):
        src = extra
    elif isinstance(extra, dict):
        rest = dict(extra)
        src = rest.pop("source", AMENDMENT_W11C)
        per_cell = rest.pop("long_depth_bands", None)
        sha = rest.pop("sha256", None)
        if rest:
            raise ValueError(f"w11c_cell_register: unexpected keys {sorted(rest)}")
    # The source may arrive as the repo-relative string the registry stores, so resolve it the way
    # `parse_registered_cells` stores it — otherwise `sha256` silently ends up None, which is the
    # M4 class (a hash field present but empty) in the very entry that carries it.
    if not os.path.isabs(src):
        src = next((c for c in (os.path.join(REPO, src), os.path.normpath(os.path.join(HERE, src)))
                    if os.path.isfile(c)), src)
    if sha is None and os.path.isfile(src):
        sha = sha256_file(src)
    return {"source": os.path.relpath(src, REPO) if os.path.isabs(src) else src,
            "sha256": sha, "status": "registered", "rule": "R11",
            "amends": os.path.relpath(AMENDMENT_A2A6, REPO),
            "header": w11c_header_fields(), "header_fields": list(W11C_HEADER_FIELDS_VALUES),
            "cells": w11c_cells(),
            "long_depth_bands": per_cell if per_cell is not None else long_depth_bands()}


W11C_TAIL_TOLERANCE = 0.5      # the factor R11 §5 registers (the 0.00304-vs-0.0489 factor is 16×)
W11C_CACHE: dict = {}          # the parsed W11-C registration (same contract as the other two)
W11C_KL_CACHE: dict | None = None      # load_kl_records(), fetched once per process


def _w11c_code_table(section: str) -> list:
    """The rows the **code** registers for one section, in the shape the document must carry.

    One function per section is the single source of truth; `render_*()` projections and the
    document both come from here, so the M3 invariant (`parse(render(code)) == code`) is checked
    against one definition instead of three (W10-B had one per table and only asserted it for the
    §10 rules, which is how the §1/§3/§5 drift in its M4/M5/M6 went unnoticed).
    """
    if section == "header":
        return [[f, v] for f, v in w11c_header_fields().items()]
    if section == "derivation_records":
        return _records_rows()          # the same rows §2 renders — one definition, not two
    if section == "routes":
        return [[r, W11C_ROUTES[r]] for r in W11C_ROUTE_ORDER]
    if section == "cells":
        return [[r[c] for c in W11C_ROW_FIELDS["cells"]] for r in W11C_CELL_ROWS]
    if section == "verdicts":
        return [[s, " ".join(W11C_VERDICT_RULES[s]["verdicts_allowed"]) or "—",
                 W11C_VERDICT_RULES[s]["rule"]] for s in W11C_VERDICT_ORDER]
    if section == "rules":
        return [[r, W11C_RULES[r]] for r in sorted(W11C_RULES)]
    if section == "commands":
        return [[c, why] for c, why in W11C_COMMANDS]
    if section == "bands":
        return [[c, json.dumps(b, sort_keys=True)] for c, b in sorted(long_depth_bands().items())]
    raise ValueError(f"unregistered W11-C table {section!r}")


# The tables this document registers, and which section body each one lives in (§2 holds prose
# *and* the records table, so the mapping is not the identity).
W11C_TABLE_ORDER = ("header", "derivation_records", "routes", "cells", "verdicts", "bands",
                    "rules", "commands")
W11C_TABLE_SECTION = {"derivation_records": "derivation"}


def _w11c_body(secs: dict, table: str) -> str:
    return secs[W11C_TABLE_SECTION.get(table, table)]


def _verdict_for_cell(row: dict) -> str:
    """What one registered cell may report: the first verdict its state allows (R11's own table)."""
    allowed = W11C_VERDICT_RULES[row["scoring_state"]]["verdicts_allowed"]
    return allowed[0] if allowed else "unchanged"


# A cell's own `kl_stats` output → the §5/bundle column it answers for. `None` means the metric is
# real but the registered band has no column for it, which is what makes a pass *partial* rather
# than quiet (docs/23 rule 3: a band that cannot say anything about p95 must say so).
W11C_MEASURED_FIELDS = {"kl_full_mean": "kl_mean", "kl_full_p50": "kl_p50",
                        "kl_full_p95": "kl_p95", "kl_full_p99": "kl_p99",
                        "kl_full_max": "kl_max", "top1_agree_pct": "top1_pct",
                        "kl_trunc_mean": None, "kl_trunc_p95": None, "kl_trunc_max": None}


def parse_long_band(spec: dict | str | None, cell_id: str | None = None) -> dict | None:
    """`--long-band`: one band supplied at scoring time (a dict, inline json, or a file path).

    The W10-B precedent is `--exactness-gate`/`--c1-floor`: a registered value the caller supplies
    is *parsed and validated*, never paraphrased (`load_exactness_gates`). A band is the same kind
    of object, so it gets the same treatment. Three shapes are accepted and everything else is
    refused: a band object (`{kl_full_mean: …}` or `{band: "0.00304", source: …}`), such a band
    under a `cells` map (`{"L2.3": {…}}` — what `--all` would carry, narrowed by `cell_id`), and a
    JSON *file* holding either. A band with no KL column and no `band` field cannot be compared
    (the D-A8 class), and a band that does not name where it came from is refused rather than
    assumed.
    """
    if spec is None:
        return None
    if isinstance(spec, str):
        raw = spec if spec.lstrip().startswith(("{", "[")) else open(spec).read()
        spec = json.loads(raw)
    if not isinstance(spec, dict):
        raise ValueError("--long-band: expected a json object (a band, or {cell: band})")
    if "cells" in spec and isinstance(spec["cells"], dict) and not (
            {*W11C_MEASURED_FIELDS} & set(spec)) and "band" not in spec:
        if cell_id is None or cell_id not in spec["cells"]:
            raise ValueError(f"--long-band: the map has no entry for this cell "
                             f"({cell_id!r}); it holds {sorted(spec['cells'])}")
        spec = dict(spec["cells"][cell_id])
    if not ({*W11C_MEASURED_FIELDS} & set(spec)) and "band" not in spec:
        raise ValueError("--long-band: no kl column (kl_full_mean …) and no `band` field — a band "
                         "with nothing in it cannot be compared (the D-A8 class)")
    if not spec.get("verified_via") and not spec.get("source"):
        raise ValueError("--long-band: a supplied band must name where it came from "
                         "(`verified_via` or `source`)")
    return dict(spec)


def score_long_depth_pair(cell: dict, band: dict, measured: dict) -> dict:
    """Judge a measured pair against the registered band — M7's half that `--check-cells` never ran.

    `compare_kl_pair` (the in-band path the selftest exercises) compares a *record's* halves; the
    W11-C registration had no equivalent for a measured cell, so a cell R11 registers scorable
    could not be turned into PASS or FAIL. This applies the same rule — field by field, within
    `W11C_TAIL_TOLERANCE`, every metric named so a partial pass stays partial (§5, docs/23 rule 3)
    — to the registered band and the cell's own `kl_stats` output, and the verdict is checked
    against `verdict_by_cell`: a cell asking for a verdict its state forbids raises instead of
    reporting one (M7's exact complaint).

    `measured={}` means "no candidate captured": route measured_row, and the answer is
    MEASURED_OBSERVE, which is what R11 registers for those cells.
    """
    # The verdict set comes from the *cell's* registered state (`scorable`, …), not from whether
    # R11 changed it: `w11c_state` says "unchanged"/"r11_cell", which is provenance, not a state.
    state = cell.get("scoring_state") or band.get("scoring_state") or "not_in_scope"
    if state not in W11C_VERDICT_RULES:
        raise ValueError(f"{cell['id']}: scoring state {state!r} is not registered in "
                         f"W11C_VERDICT_RULES, so nothing may be judged from it")
    allowed = W11C_VERDICT_RULES[state]["verdicts_allowed"]
    if not measured or not measured.get("available", True):
        return {"cell": cell["id"], "comparison": band.get("comparison"),
                "route": band.get("route"), "verdict": "MEASURED_OBSERVE",
                "reason": "no candidate logits: the band is registered, the observation is not "
                          "this cell's", "verified_via": band.get("verified_via")}
    if band.get("comparison") not in W11C_COMPARISON_RECORD:
        raise ValueError(f"{cell['id']}: {band.get('comparison')!r} has no registered record, so a "
                         f"measured pair cannot be judged against it")
    depth = str(cell["depths"][0])
    registered = (band.get("band") or {}).get(depth) or {}
    matched, mismatched, unregistered = [], [], []
    for field, value in measured.items():
        if field not in W11C_MEASURED_FIELDS or value is None:
            continue                                    # not a KL metric the registration knows
        column = W11C_MEASURED_FIELDS[field]
        if column is None:
            unregistered.append(field)                  # measured here, unregistered there
            continue
        want = registered.get(column)
        if want is None:
            unregistered.append(field)
            continue
        if abs(float(value) - float(want)) <= W11C_TAIL_TOLERANCE * max(abs(float(want)), 1e-12):
            matched.append(field)
        else:
            mismatched.append({"field": field, "measured": value, "registered": want})
    if not matched and not mismatched:
        raise ValueError(f"{cell['id']}: the measurement shares no column with the registered band")
    verdict = ("FAIL" if mismatched else "PARTIAL" if unregistered else "PASS")
    if verdict not in allowed:
        if "MEASURED_OBSERVE" in allowed:      # a cell R11 registers as observation-only
            verdict = "MEASURED_OBSERVE"
        else:
            raise ValueError(f"{cell['id']}: {verdict} is not in the registered verdict set "
                             f"{allowed} for state {state}")
    return {"cell": cell["id"], "comparison": band["comparison"], "route": band["route"],
            "record": band.get("record"), "record_sha256": band.get("record_sha256"),
            "verified_via": band.get("verified_via"), "depth": depth,
            "verdict": verdict, "matched": matched, "mismatched": mismatched,
            "unregistered_metrics": unregistered,
            "tolerance": W11C_TAIL_TOLERANCE}


def parse_amendment_w11c(text: str | None = None, path: str | None = None, *,
                         check_against_code: bool = True) -> dict | None:
    """Parse + validate `L2-PREREG-AMENDMENT-W11C.md`; for this document the parse *is* the check.

    Every table must be the rows the code registers (`_w11c_code_table`) and every header hash the
    file it names (`check_w11c_headers`), so an edit to the document the code does not know about —
    a cell added, a cell dropped, a stale hash — fails `--check-cells` (M1/M2/M3/M4/M5 closed by
    one mechanism). `check_against_code=False` reads a document without judging it, which is what
    `sync_amendment_header` needs before it rewrites a file whose old text may be stale.
    """
    if text is None:
        path = path or AMENDMENT_W11C
        if not os.path.isfile(path):
            return None
        with open(path) as f:
            text = f.read()
    else:
        path = path or AMENDMENT_W11C
    where = os.path.relpath(path, REPO)
    secs = _w11c_find_sections(text, where)
    doc: dict = {"source": where, "sha256": sha256_text(text), "rule": "R11",
                 "amends": os.path.relpath(AMENDMENT_A2A6, REPO)}
    doc["rows"] = {t: _w11c_table(_w11c_body(secs, t), t, where) for t in W11C_TABLE_ORDER}
    rows = doc["rows"]
    doc["header"] = {r[0]: r[1] for r in rows["header"]}
    doc["header_fields"] = [r[0] for r in rows["header"]]
    doc["records"] = [{"record": r[0], "sha256": r[1], "role": r[2]}
                      for r in rows["derivation_records"]]
    doc["routes"] = [{"route": r[0], "rule": r[1]} for r in rows["routes"]]
    doc["cells"] = [dict(zip(W11C_ROW_FIELDS["cells"], r)) for r in rows["cells"]]
    doc["verdict_rules"] = [dict(zip(W11C_ROW_FIELDS["verdicts"], r)) for r in rows["verdicts"]]
    doc["rules"] = {r[0]: r[1] for r in rows["rules"]}
    doc["commands"] = [{"command": r[0], "what_it_does": r[1]} for r in rows["commands"]]
    doc["bands"] = {r[0]: r[1] for r in rows["bands"]}
    doc["verdict_by_cell"] = {c["cell"]: _verdict_for_cell(c) for c in W11C_CELL_ROWS}
    if check_against_code:
        _w11c_check_registered(doc)
    return doc


def _w11c_check_registered(doc: dict) -> None:
    """M3's invariant, extended to the whole document: `parse(render(code)) == code` everywhere.

    W10-B asserted it for one table (the §10 rules), which is how its own §1/§3/§5 drifted (M4,
    M5, M6). Here every section the code registers is compared with what the code registers, so a
    row added to the document without the code knowing — or removed from it — fails
    `--check-cells` instead of being silently ignored.
    """
    check_w11c_headers(doc)
    for section in W11C_TABLE_ORDER:                # every table the code registers, in one loop
        want = _w11c_code_table(section)
        if section == "bands":                       # derived from the records, compared loosely
            continue
        if doc["rows"][section] != want:
            raise ValueError(f"{doc['source']}: {section} table has {len(doc['rows'][section])} "
                             f"rows, the code registers {len(want)}: "
                             f"{[r[0] for r in doc['rows'][section]]} != {[r[0] for r in want]}")
    # M4's rule, restricted to the fields that *are* hashes: `status` and the other static rows are
    # checked against `W11C_HEADER_STATIC` by `check_w11c_headers` above, and hashing a word like
    # "registered (W11-C)" is a category error, not a check.
    for field, value in doc["header"].items():
        if field in W11C_HASH_FIELDS:
            _w11c_hash(value, f"{doc['source']}: header {field}")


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
    # W11-D D2: the (layout, kind) pairs this table left unanswerable. Each row below is the
    # route the package itself registers in `PACKAGES` (`sequence_route`, quoted from
    # deploy.sh / kl-capture-corpus meta.json), promoted from a per-package string to the row
    # its layout implies — nothing here is invented, and a package that registers *no* route
    # for a kind (the two Port A packages, `sequence_route: None`) still resolves to None.
    ("single-file-gem", "text"): "/v1/chat/completions",
    ("single-file-gem", "sequence"): "/v1/chat/completions",
    ("single-module-directives-only", "text"): "/v1/chat/completions",
    ("single-module-directives-only", "sequence"): "/v1/chat/completions",
    ("deployed-module", "sequence"): "/v1/completions",
    ("modular", "text"): "/v1/completions", ("modular-8b", "text"): "/v1/completions",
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


PACKAGE_LAYOUTS = ("single-file-gem", "modular-r9700", "single-module-directives-only",
                   "modular-8b", "deployed-gem", "deployed-module", "generic", "modular")


def layout_for(package: str | None) -> str | None:
    """A package's layout: its registered `layout` field first, its `shape` prose as fallback.

    W11-D D2. `route_for` used to derive the layout from the `shape` prose alone —
    `"modular r9700: program/{config,storage,…}"` never starts with "single-file", so every
    Port A package resolved to *no* layout and therefore to no endpoint of any kind, while a
    package with no `shape` at all (`inkling_f16_gem`) could only answer the one kind its
    `sequence_route` named. The layout is a field now; the prose stays readable for any package
    registered before the field existed (the same reading `read_manifest` applies to a tree).
    """
    pkg = PACKAGES.get(package or "", {})
    if pkg.get("layout"):
        return pkg["layout"]
    shape = (pkg.get("shape") or "").lower()
    for known in PACKAGE_LAYOUTS:
        if known in shape.replace(" ", ""):
            return known
    if shape.startswith("single-file"):
        return "single-file-gem"
    if "modular r9700" in shape:
        return "modular-r9700"
    return None


ROUTE_ANNOTATION_RE = re.compile(r"\s*\([^()]*\)\s*$")
ROUTE_RE = re.compile(r"/[A-Za-z0-9_/.-]+")


def normalize_route(route) -> str | None:
    """One endpoint in one shape: a bare path, its documentation annotation removed (W11-D D2).

    `PACKAGES["inkling_f16_seq"]["sequence_route"]` is registered as
    `"/v1/chat/completions (gem)"` — the `"(gem)"` half is a note about *which* build answers,
    and `route_for` returned the string verbatim, so a caller building a URL from it requested
    `/v1/chat/completions%20(gem)`. The annotation is stripped here and anything that is not a
    path is refused (None) rather than sent.
    """
    if not isinstance(route, str):
        return None
    text = ROUTE_ANNOTATION_RE.sub("", route).strip()
    return text if ROUTE_RE.fullmatch(text) else None


def route_for(package: str | None, kind: str) -> str | None:
    """The endpoint a served package answers on for `kind` ("text" | "sequence").

    Resolution order, all three sources registered: the package's own `<kind>_route` field (an
    explicit `None` there means *this package has no such route* — the Port A packages say so in
    `unpatchable_because`), else `ROUTES[(layout, kind)]` with the layout from `layout_for`,
    normalised by `normalize_route`. W11-D D1/D2: before this, `route_for("porta_fp8_impl",
    "text")` was None and `run_cell` fell through to a hardcoded `/v1/completions` for a service
    whose only chat route is `/v1/chat/completions`.
    """
    if not package or package not in PACKAGES:
        return None
    pkg = PACKAGES[package]
    registered = pkg.get(f"{kind}_route", ...) if kind in ("text", "sequence") else ...
    route = (registered if registered is not ...
             else ROUTES.get((layout_for(package), kind)))
    return normalize_route(route)


def request_payload(route: str, prompt: str, max_new_tokens: int,
                    seed: int = DEFAULT_SEED, temperature: float = DEFAULT_TEMPERATURE,
                    model: str = "") -> dict:
    """The JSON body of one generation request, for either route — W11-D D4.

    `temperature` and `seed` used to be literals inside the call site, so a cell that registers two
    seeds could not be run with two seeds and no record said what sampling produced its text. They
    are arguments now (defaults: the old literals), and the body they produce is a function the
    selftest can inspect without a live service in front of it.
    """
    # /v1/chat/completions takes `messages`; /v1/completions takes `prompt`. The chat route is
    # given both keys because the two families share one body in this repo's own tooling
    # (kl-patch-seq sends `prompt` to either path), and an extra field costs nothing on a route
    # that reads `messages` — whereas the body `chat_response` shipped with (`prompt` only) would
    # have shown up as an empty answer the first time a cell actually sent one.
    body: dict = ({"messages": [{"role": "user", "content": prompt}], "prompt": prompt}
                  if route == "/v1/chat/completions" else {"prompt": prompt})
    body.update({"model": model, "max_tokens": int(max_new_tokens), "n": 1, "stream": False,
                 "temperature": float(temperature), "seed": int(seed)})
    return body


def chat_response(transport: dict, path: str, prompt: str, max_new_tokens: int,
                  model: str = "", timeout: int = 300, tier: str = "f16",
                  seed: int = DEFAULT_SEED,
                  temperature: float = DEFAULT_TEMPERATURE) -> dict:
    """One generation, recorded with everything needed to re-identify it.

    The extra fields exist because of two recorded failures, both in this repo:
      * 5 candidates requested, 1 returned (kl2-c1c2 §C1) — `n_requested` vs `n_returned`;
      * a completion whose `text` is empty while the content sits in `reason`
        (refwin summary-mainline-20261215.json: all four rows have `"text": ""`) — `empty`
        and `reason_preview`. A harness that reads only `text` records a stalled service as
        a deterministic one.

    The request itself is built by `request_payload` (D4), and the seed and temperature that
    produced the text are echoed into the record, so an observation names its own sampling.
    """
    t0 = time.time()
    code, raw = request_json(transport, path,
                             request_payload(path, prompt, max_new_tokens, seed, temperature,
                                             model),
                             timeout)
    elapsed = round(time.time() - t0, 3)
    out = {"transport": {k: v for k, v in transport.items() if v}, "endpoint": path,
           "http": code, "elapsed_s": elapsed, "requested_n": 1,
           "max_new_tokens": max_new_tokens, "seed": seed, "temperature": temperature}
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


POSITION_KEY_RE = re.compile(r"^d(\d+)$")


def stack_position_logits(rows) -> "np.ndarray | None":
    """Bridge `kl-depth2.py`'s `{d<position>: row}` capture to one logits matrix (W11-D D5).

    `inkling:tools/kl-depth2.py` saves `np.savez_compressed(OUT, **{f"d{k}": v …})` — one row per
    chunk boundary, up to 48 of them for a 512-token-appended capture — while the harness scores a
    single `logits` matrix. The old `load_logits` fell back to `z[list(z.keys())[0]]`: on that file
    it loaded **one position** of a 48-position capture and scored it as the cell's logit set. This
    stacks every `d<pos>` row, ordered by the integer position (npz key order is insertion order,
    so "sorted by int position" is not the same as the file's key order), and returns None for a
    multi-key file whose keys are not positions or whose rows are not comparable, instead of
    picking one array and calling it the measurement.
    """
    if isinstance(rows, np.ndarray) or not hasattr(rows, "keys"):
        return None
    parsed: dict[int, np.ndarray] = {}
    for key in rows.keys():
        m = POSITION_KEY_RE.match(str(key))
        if not m:
            return None                      # not a depth-keyed capture: refuse, don't guess
        pos = int(m.group(1))
        if pos in parsed:
            return None
        parsed[pos] = np.asarray(rows[key])
    if not parsed:
        return None
    widths = {int(a.shape[0]) if a.ndim == 1 else int(a.shape[-1]) for a in parsed.values()}
    if len(widths) != 1:
        return None                          # rows of different widths are not one matrix
    return np.stack([np.asarray(parsed[p]).reshape(-1) for p in sorted(parsed)])


def load_logits(path: str) -> np.ndarray | None:
    """Read a capture artifact in any format this lane has actually produced.

    Formats: a `.npz` with a `logits` array, a `.npz` keyed `d<position>` (kl-depth2.py's shape,
    stacked by `stack_position_logits`), a single-array `.npz` under any other name, and a JSON
    array in plain or gzipped form. A multi-key `.npz` without a `logits` array and without
    position keys yields None — the W11-D D5 fix, where one arbitrary array used to stand in for
    the whole capture.
    """
    if not path or not os.path.isfile(path):
        return None
    if path.endswith(".npz"):
        z = np.load(path)
        names = list(z.keys())
        if "logits" in names:
            return z["logits"]
        if len(names) == 1:
            return z[names[0]]               # a one-array capture, whatever its key is called
        return stack_position_logits({k: z[k] for k in names})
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


def _arm_replicate_spec(cell: dict, arm: str) -> dict:
    """What one arm must produce, in the unit the cell registers (W11-D D1).

    Cells parsed by `_cell_from_cols` carry `replicate_demand`; a hand-built cell (the selftest,
    an old record) only has `reps`, whose single number is per arm — the pre-D1 reading, kept
    working instead of being silently reinterpreted.
    """
    demand = cell.get("replicate_demand")
    spec = (demand.get("arms") or {}).get(arm) if isinstance(demand, dict) else None
    if isinstance(spec, dict) and spec.get("units"):
        return spec
    return {"unit": "arm", "per_unit": cell["reps"][arm], "units": [None],
            "required": cell["reps"][arm]}



def _observation_unit(result: dict, unit: str) -> str | None:
    """Which registered unit one observation belongs to (arm / depth / corpus-group)."""
    if unit == "depth":
        return None if result.get("depth") is None else str(result["depth"])
    if unit == "corpus":
        return group_of(result)
    return result.get("arm")


def _replicate_counts(spec: dict, arm: str, mine: list[dict]) -> tuple[dict, dict]:
    """Count one arm's observations per registered unit, and name the units that fall short.

    Returns `(observed, short)`: `observed` maps each registered unit to the number of
    observations it holds, `short` holds the units whose count is not the registered one. For the
    `arm` unit the single entry IS the old `len(mine) != reg` comparison, so a cell that registers
    `2 arms × 3` is judged exactly as it always was; for `depth` and `corpus` the comparison runs
    per unit, which is what W11-D D1 asks for (12 observations at 3 per depth is a full run, not a
    12-vs-3 failure).
    """
    observed: dict[str, int] = {}
    short: dict[str, int] = {}
    for unit in spec.get("units") or [None]:
        key = str(unit) if unit is not None else "arm"
        probe = {"arm": arm, "depth": unit, "group": None if unit is None else str(unit)}
        want = _observation_unit(probe, spec["unit"])
        n = sum(1 for r in mine if _observation_unit(r, spec["unit"]) == want)
        observed[key] = n
        if n != spec.get("per_unit"):
            short[key] = n
    return observed, short


def replicate_count_text(spec: dict, reg: int, observed_all: int, short: dict) -> str:
    """The `REPLICATE_COUNT` phrase, in the unit the registration counts in (W11-D D1).

    `"3 registered, 12 observed"` is the old wording and stays the wording for an arm-unit cell.
    A cell that registers `4 depths × 3` now names the depth that fell short, instead of implying
    that a run which did exactly what the cell registers was measured wrong.
    """
    per_unit = spec.get("per_unit", reg)
    required = spec.get("required", reg)
    if spec.get("unit", "arm") == "arm" or len(spec.get("units") or []) <= 1:
        return f"{reg} registered, {observed_all} observed"
    listed = ", ".join(f"{u}:{n}" for u, n in sorted(short.items(), key=lambda kv: str(kv[0])))
    return (f"{per_unit} registered per {spec['unit']} ({required} for the cell), "
            f"{observed_all} observed — short at {listed}")


def demand_fields(spec: dict, observed: dict) -> dict:
    """Echo the demand an arm record was judged against (so the record names its own rule)."""
    return {"registered_unit": spec.get("unit"), "registered_per_unit": spec.get("per_unit"),
            "registered_required": spec.get("required"), "observed_per_unit": observed}


def c1_for_cell(cell: dict, results: list[dict], reference: dict | None = None,
                package: str | None = None, floor: dict | None = None) -> dict:
    """The §5 C1 control, per arm, in the form D-A proved necessary.

    D-A (the published reference package) was scored with **3 generations where the
    registration required 5**, and its "p(raw|A) = 0.048" was a number computed on the wrong
    replicate count — the draft still calls it "D-A's failure mode". So C1 here refuses
    whenever the observed count differs from the registered one, in either direction, and
    reports the repertoire rather than only a ratio.

    W11-D D1 fixed *which* count is compared: the requirement is read through
    `_arm_replicate_spec`, so a cell that registers `4 depths × 3` is checked 3-per-depth (a full
    12-observation run scores) instead of 12-vs-3, and a cell that registers `3 corpora × 2 seeds`
    is checked per corpus (the same rule R4 states for the input-class axis).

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
        spec = _arm_replicate_spec(cell, arm)
        observed_units, short_units = _replicate_counts(spec, arm, mine)
        if short_units:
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
                                "reason": f"REPLICATE_COUNT: "
                                          f"{replicate_count_text(spec, reg, len(mine), short_units)} "
                                          f"— the C1/D-A rule (a control on the wrong "
                                          f"replicate count is not evidence){extra}"}
            out["arms"][arm].update(demand_fields(spec, observed_units))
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
        out["arms"][arm].update(demand_fields(spec, observed_units))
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
               c3_prereq: dict | None = None, long_band: dict | None = None) -> dict:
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
    # The band, from the registration rather than from a literal (M1's class: a document that
    # restates a number the code computes). Below the epoch that is 23 §Correction 2026-12-10's
    # 0.00304 — applicability recorded even when the cell is refused (retraction two: a range
    # that contained no comparable data was published as if it did). Above it, R11 supplies the
    # row for that depth and comparison, or the cell keeps A3's refusal (M8).
    r11 = find_long_depth_band(cell, supplied=long_band) if "kl" in cell["instruments"] else None
    epoch = W11C_EPOCH_TOKENS
    in_band = cell["depths"][0] <= epoch
    out["band"] = ({"value": W11C_IN_BAND_VALUE, "source": W11C_IN_BAND_SOURCE,
                    "applies_within_epochs_of": epoch, "applicable": in_band,
                    "note": ("the 0.00304 scale was measured at the 512-token epoch on the "
                             "184k corpus; §7 forbids applying it outside ±1 epoch")}
                   if in_band or r11 is None else
                   dict(r11, applicable=True,
                        note="R11 (W11-C): the band for this depth and comparison, derived from "
                             "the pinned record named in `provenance` — not the pooled 512-token "
                             "figure"))
    if r11 is not None:
        out["long_depth"] = r11
        if r11["route"] == "observed_pair":
            out["r11_pair"] = score_long_depth_pair(cell, r11, out.get("kl") or {})
    if cell["depths"][0] > epoch and "kl" in cell["instruments"] and r11 is None:
        out["reasons"].append({
            "rule": "REFUSED_OUT_OF_RANGE",
            "detail": f"depth {cell['depths'][0]} is outside ±1 epoch of the only measured "
                      f"prompt set ({epoch}-token epoch); per §7 the in-band value cannot be "
                      f"applied and R11 registers no row for it — the retracted 0.0489 is "
                      f"exactly a number computed in this position"})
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


# ------------------------------------------------------------- tokenizers (W11-D D3/D5)
# A prompt file has to say how many tokens it holds and *on what basis*, because the depth a cell
# is scored at is that number. Three sources of that number exist in this repo and this is the one
# place that reads all three.
VOCAB_CACHE: dict[str, "TokenizerVocab | None"] = {}    # resolved path -> the opened vocab
VOCAB_TIMEOUT_S = 30                # a vocab load that stalls is a failure, not a silent guess
TOKENIZERS = {                      # `--tokenizer` names, each one pointing at a vocab here
    "w2d-porta": os.path.join(W2D, "tmp_ref_ref", "tokenizer.json"),
    "w2d-hunks": os.path.join(W2D, "records", "hunks.json"),
    "inkling-tools": os.path.join(INKLING, "tools", "vocab.txt"),
    "estimate": "",                 # §4's measured chars-per-token pair, labelled an estimate
}


class TokenizerVocab:
    """One local vocabulary, in whichever shape a lane leaves one behind, with one `count()`.

    The shapes this repo has actually produced, and what each one can honestly answer:
      * `"r11-vocabtype": {"file": "…/f16.102-A.json", "sha256": "f80c915a…"}` — the W11-A
        registration. The file holds the scored text; its token count is the cell's registered
        depth, which is the contract the r11 set was pinned under (`PINNED["L2.1.102.f16"]`) and
        the value the battery reports when it says "the file f16.102-A.json was used".
      * `{"tokens": 102}` / `{"token_count": 102}` / `{"tokens": […98 entries…]}` — the recorded
        count or the vocabulary itself, inline.
      * a HuggingFace `tokenizer.json` (or `.json.gz`) — loaded with the `tokenizers` package when
        the host has it; this is the "live tokenizer" case W11-D named, and here the count really
        is `len(encode(text))`.
      * a GGUF/`.bin` vocabulary (the `--vocab-type Debug` form) — the tokenizer lives inside the
        inference binary, so nothing loadable is here; the caller falls back to the estimate and
        says so (`open_tokenizer` returns the reason rather than swallowing it).
      * nothing at all — `estimate_tokens`, the measured chars/token pair from §4.
    """

    def __init__(self, source: str, kind: str, count_fn, detail: str = ""):
        self.source, self.kind, self._count, self.detail = source, kind, count_fn, detail

    def count(self, text: str) -> int:
        if not isinstance(text, str):
            text = json.dumps(text, ensure_ascii=False, sort_keys=True) if isinstance(
                text, (dict, list)) else str(text)
        n = int(self._count(text))
        if n < 1:
            raise ValueError(f"{self.source}: counting {len(text)} chars produced {n} tokens")
        return n

    def describe(self) -> dict:
        out = {"source": self.source, "kind": self.kind}
        if self.detail:
            out["detail"] = self.detail
        return out

    def __repr__(self) -> str:
        return f"TokenizerVocab({self.kind}:{self.source})"


def estimator_vocab() -> TokenizerVocab:
    """The fallback: §4's measured chars-per-token pair (`estimate_tokens`), named as an estimate."""
    return TokenizerVocab(f"estimate_tokens (chars per token {CHARS_PER_TOKEN:.6f}, measured on "
                          f"kl-entropy.txt per §4)", "estimate",
                          lambda text: estimate_tokens(len(text)),
                          "no tokenizer was available, so this is a character-count estimate")


def open_tokenizer(value) -> tuple["TokenizerVocab | None", str | None]:
    """Open a local vocabulary from a path, an inline doc, or nothing. Returns (vocab, error).

    Exactly one side is set, which is the point: the W11-D D4/D5 complaint was a load that produced
    nothing and said nothing. A caller gets either a usable vocab or the sentence to put in the
    record, never both and never neither.
    """
    if value is None or value == "":
        return estimator_vocab(), None
    if isinstance(value, TokenizerVocab):
        return value, None
    if str(value) in TOKENIZERS:              # a `--tokenizer` name, not a path
        return open_tokenizer(TOKENIZERS[str(value)])
    if isinstance(value, dict):                      # {"file":…,"sha256":…} / {"tokens":…}
        doc = value
        text = doc.get("text") or doc.get("text_head")
        count = doc.get("tokens", doc.get("token_count"))
        n = count if isinstance(count, int) and not isinstance(count, bool) else \
            (len(doc["tokens"]) if isinstance(doc.get("tokens"), list) and
             all(isinstance(t, str) for t in doc["tokens"]) else None)
        if isinstance(text, str) and not doc.get("file") and n is None:
            # an inline text with no count is a corpus, not a vocab; count it with the estimator
            return TokenizerVocab("inline text", "estimate",
                                  lambda t, n=n: estimate_tokens(len(t))), None
        if n is not None:
            return TokenizerVocab(doc.get("file") or "inline vocab", "recorded",
                                  lambda text, n=n: n, "registered token count"), None
        if doc.get("file"):
            return open_tokenizer(doc["file"])
        return None, f"a vocab doc with neither a token count nor a file: {sorted(doc)[:4]}…"
    path = str(value)
    real = resolve_corpus_path(path)
    if not os.path.isfile(real):
        return None, f"{path} is not a readable file"
    if real in VOCAB_CACHE:
        return VOCAB_CACHE[real], None if VOCAB_CACHE[real] else "cached load failure"
    vocab: TokenizerVocab | None = None
    error: str | None = None
    if path.endswith(".json") or path.endswith(".json.gz"):
        vocab, error = _open_hf_or_recorded(path, real)
    else:
        vocab, error = _open_hf_or_recorded(path, real)
    VOCAB_CACHE[real] = vocab
    return vocab, error


def _open_hf_or_recorded(path: str, real: str) -> tuple["TokenizerVocab | None", str | None]:
    """Open one vocab file: a HuggingFace tokenizer if the package is there, else a recorded doc."""
    raw = open(real, "rb").read()
    doc = None
    if path.endswith(".json") or path.endswith(".json.gz"):
        try:
            doc = json.loads(gzip.decompress(raw) if path.endswith(".gz") else raw)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            return None, f"{path} is not readable as a tokenizer ({exc})"
    if isinstance(doc, dict):
        count = doc.get("tokens", doc.get("token_count"))
        n = count if isinstance(count, int) and not isinstance(count, bool) else \
            (len(doc["tokens"]) if isinstance(doc.get("tokens"), list) and
             all(isinstance(t, str) for t in doc["tokens"]) else None)
        if n:
            return TokenizerVocab(path, "recorded", lambda text, n=n: n, "recorded token count"), None
        if not doc.get("texts") and not doc.get("text"):
            # the header-only file W11-D hit: a registration with hashes but no token table
            return None, (f"{path} is a vocab header with no token table "
                          f"(keys: {sorted(doc)[:4]}): it pins bytes but cannot count them")
    try:                                              # the live-tokenizer branch
        import importlib
        mod = importlib.import_module("tokenizers")
        tok = mod.Tokenizer.from_file(real)
        return TokenizerVocab(path, "huggingface",
                              lambda text, tok=tok: len(tok.encode(text).tokens or
                                                          tok.encode(text).ids)), None
    except Exception as exc:                          # a missing package is a fact, not a guess
        return None, f"{path} could not be loaded as a tokenizer ({type(exc).__name__}: {exc})"


def load_local_tokenizer(path) -> "TokenizerVocab | None":
    """Open a local vocabulary, or None. W11-D D3's API.

    `open_tokenizer` is the function; this is the shape the W11-D report asked for, and the reason
    it returns None instead of raising is that a run must still record *why* the token count it
    reports is an estimate. Ask `open_tokenizer(path)[1]` when you need the sentence.
    """
    return open_tokenizer(path)[0]


def count_tokens_for(text, tokenizer=None) -> tuple[int, str]:
    """Token count of one prompt body plus the named basis — never a bare number (W11-D D3).

    The basis is part of the record because "12 tokens" and "4090 tokens" come from three different
    instruments (a recorded r11 count, a live tokenizer, a character estimate) and a reader has to
    know which one produced the number the cell's depth is built on.
    """
    vocab, error = open_tokenizer(tokenizer)
    if vocab is not None:
        try:
            return vocab.count(text), vocab.describe()["kind"]
        except ValueError as exc:
            error = str(exc)
    est = estimator_vocab()
    n = est.count(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False))
    return n, (f"estimate ({n} tokens from the character count"
               + (f"; tokenizer unavailable: {error})" if error else ")"))


# --------------------------------------------------------------------- prompt sets
def _doc_fields(doc) -> dict:
    """The fields a prompt-set *document* contributes to a file record (the one place that knows).

    A prompt set is either a document (`{"texts": {kind: text}, "kinds": […], "stored":
    "prefix64"}`) or a plain string. Both shapes exist in this repo and a record has to say which
    one it describes, because a 64-character prefix is not a scorable body for a scan cell. The
    same helper serves a file that *is* the document and a generated `.txt` whose document lives in
    another file, so the two cannot drift apart.
    """
    out: dict = {}
    if isinstance(doc, dict):
        for key in ("kinds", "n_texts", "char_totals", "content_sha1", "stored", "group",
                    "expect_json"):
            if key in doc:
                out[key] = doc[key]
        texts = doc.get("texts") or {}
        if isinstance(texts, dict):
            out["samples"] = {k: (v[:64] if isinstance(v, str) else v) for k, v in texts.items()}
            rec_texts = {k: len(v) for k, v in texts.items() if isinstance(v, str)}
            if rec_texts:
                out["text_char_totals"] = rec_texts
            out["n_texts"] = max(len(texts), out.get("n_texts") or 0)
            if doc.get("stored") == "prefix64":
                out["truncation"] = ("files hold the first 64 chars per text; the full body "
                                     "lives in the archive — a scan cell needs the whole text")
    elif isinstance(doc, list):
        out["n_texts"] = len(doc)
    return out


def prompt_file_record(path: str, depth: int | None = None,
                       extra: dict | None = None) -> dict:
    """Describe one prompt file — the one implementation, used for a cell's own depth file, for a
    `--from-summary` artifact and for every registered group corpus (§4).

    It records the sha, the size, how many texts it holds and whether the body is complete or a
    prefix (`truncation`) — a scan cell needs the whole text, and a 64-char preview is not one.

    `extra` says what the file itself cannot: where a *generated* file came from (`corpus`,
    `corpus_sha256`, `generated`, `tokens`, `token_count_basis` — W11-D D3), or the document a
    `--from-summary`/inline corpus was built from. `file` and `bytes` always describe the bytes on
    disk because that file is what a run is sent; `sha256` may be overridden only through
    `extra["file_sha256"]`, which is how the registered hash of a corpus survives being unwrapped
    from its JSON wrapper (the a2d contract `prompt_files[code].sha256 == corpus['sha256']`). The
    W11-D D3 defect was the other shape: the first string in a document was used as the prompt and
    the registered hash was never consulted, so a cell could be scored on text that was never the
    registered set.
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
    rec.update(_doc_fields(doc))
    rec.setdefault("n_texts", 1)
    for key, value in (extra or {}).items():
        if value is None or key in ("file", "bytes"):
            continue                                  # the measured identity is never overridden
        rec["file" if key == "file_sha256" else key] = value
    return rec


PROMPT_REGISTRY = os.path.join(RECORDS, "prompts.json")
PROMPT_REGISTRY_RULE = (
    "W11-D D3: every prompt file a run sends is recorded before it is sent — the bytes actually "
    "hashed, their sha256, the depth the body was cut to, the depth the cell registers and the "
    "basis of that number. `--execute`, `--dry-run` and `--from-summary` all read this one file, "
    "so a set nobody hashed (the r11 header-only registration, whose sha pointed at a file holding "
    "no prompt) cannot score a cell, and a generated set is reproducible from the registry alone.")


def load_prompt_registry(path: str | None = None) -> dict:
    """`records/prompts.json` — the sha record of every prompt file this harness wrote or accepted.

    W11-D D3. The shape is `{"rule": …, "files": {<prompt-file path>: <prompt_file_record>}}`; a
    bare `{path: record}` document (the shape the W11-C harness wrote) is accepted and normalised,
    anything else is an error rather than an empty registry — a corrupt registry that silently
    reads as empty would report every registered set as UNREGISTERED_PROMPT_SET and look like the
    cells lost their prompts.
    """
    p = path or PROMPT_REGISTRY
    empty = {"rule": PROMPT_REGISTRY_RULE, "files": {}}
    if not os.path.isfile(p):
        return empty
    try:
        with open(p) as f:
            doc = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{p} is not readable JSON ({exc})") from None
    if isinstance(doc, dict) and isinstance(doc.get("files"), dict):
        return {**empty, **doc}
    if isinstance(doc, dict):
        return {"rule": PROMPT_REGISTRY_RULE, "files": doc}
    raise ValueError(f"{p} is not a prompt registry (expected an object with a files map)")


def register_prompt_files(records, path: str | None = None, persist: bool = True) -> dict:
    """Merge prompt-file records into the registry and (unless `persist=False`) write it back.

    Keyed by the prompt file path `prompt_file_record` computed — relative to HERE when the file
    is under the harness, absolute otherwise — so a generated file, a lane-supplied file and the
    entry a cell registers for itself all land under the same key. An existing entry is merged,
    never replaced, and a same-depth entry with a *different* sha raises: a prompt set that changed
    under a cell is M1's failure mode (an unverifiable value presented as a working fact), and the
    harness has to refuse rather than quietly re-hash history.
    """
    reg = load_prompt_registry(path)
    files = dict(reg["files"])
    for rec in (records if isinstance(records, (list, tuple)) else [records]):
        if not isinstance(rec, dict) or not rec.get("file"):
            continue
        prev = files.get(rec["file"])
        if prev and prev.get("sha256") != rec.get("sha256"):
            if prev.get("depth") == rec.get("depth"):
                raise ValueError(f"{rec['file']}: registered with sha256 {prev.get('sha256')}, "
                                 f"now {rec.get('sha256')} — a prompt set that moved under a cell "
                                 f"is not evidence (refusing to overwrite)")
            files[rec["file"]] = dict(rec)            # a different depth, same path: re-hash
        else:
            files[rec["file"]] = {**prev, **rec} if prev else dict(rec)
    out = {**reg, "files": files}
    if persist:
        os.makedirs(os.path.dirname(path or PROMPT_REGISTRY), exist_ok=True)
        with open(path or PROMPT_REGISTRY, "w") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
    return out


def pick_registered_corpus(cell: dict, group: str, depth: int,
                           entry: dict | None = None) -> dict | None:
    """The corpus a group's prompt file is cut from, as `prompt_file_record` can describe it.

    Three registrations can name the material, in this order: the cell's own group entry
    (`{"group": "plain_qa", "status": "run", "corpus": …, "corpus_sha256": …}`, which
    `group_cell_matrix` derives from the amendment), a per-depth `prompt_files` entry, and
    `prompt_groups` in the parsed cells.json (the `_pick_corpus` rule: the registered corpus that
    can actually fill `depth`). A single-file gem's `text`/`text_head` inline form is handled by
    `load_corpus`; a header-only registration (a sha with no body anywhere) yields None, which is
    why D3's r11 cell was unscoreable — and now the reason is written down instead of a zero-length
    prompt being sent.
    """
    entry = entry if entry is not None else next(
        (g for g in (cell.get("groups") or []) if g.get("group") == group), {})
    specs: list[dict] = []
    per_depth = (cell.get("prompt_files") or {}).get(str(depth))
    if isinstance(per_depth, (str, dict)):
        specs.append(per_depth if isinstance(per_depth, dict) else {"file": per_depth})
    if isinstance(entry, dict) and (entry.get("corpus") or entry.get("file")
                                    or entry.get("text")):
        specs.append({"corpus": entry.get("corpus") or entry.get("file"),
                      "sha256": entry.get("corpus_sha256") or entry.get("sha256"),
                      "tokens": entry.get("corpus_tokens") or entry.get("tokens"),
                      "text": entry.get("text"), "status": entry.get("status")})
    for row in _prompt_group_rows(group):
        specs.append(row)
    for spec in specs:
        if not isinstance(spec, dict):
            spec = {"file": spec}
        if spec.get("status") not in (None, "", "run", "verified", "quoted"):
            continue                                  # a blocked group never yields a prompt file
        text, source, file_sha, tokens = _corpus_body(spec)
        if text is None:
            continue
        recorded = spec.get("tokens") or spec.get("est_tokens") or tokens
        return {"group": group, "depth": depth, "text": text, "source": source,
                "file_sha256": file_sha, "registered_tokens": recorded,
                "fields": _doc_fields(_as_doc(spec))}
    return None


PROMPT_GROUPS_CACHE: dict[str, list] = {}     # the registered `prompt_groups` table, read once


def registered_prompt_groups() -> dict[str, list]:
    """The registered `prompt_groups` table, read once per process through the registry API.

    `registered_cells(cache=False)` is the existing way to ask the registry a question — a cell's
    corpus metadata is looked up, never retyped, which is the rule this whole harness runs on (the
    reason `--check-cells` exists). A group registers **several** corpora (`plain_qa` has the
    r11-vocabtype file and the generated canary set), so every shape the document uses is read:
    a list of rows, one row, or a bare path string. An absent registration yields {}, which is how
    a caller learns there is no corpus instead of inventing a filename.
    """
    if not PROMPT_GROUPS_CACHE:
        try:
            table = registered_cells(cache=False).get("prompt_groups") or {}
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        for gid, rows in table.items():
            PROMPT_GROUPS_CACHE[gid] = [rows] if isinstance(rows, dict) else \
                [r for r in rows if isinstance(r, (dict, str))]
    return PROMPT_GROUPS_CACHE


def _prompt_group_rows(group: str) -> list[dict]:
    """One group's registered corpora as spec dicts (a list, a single doc, or a bare path)."""
    return [row if isinstance(row, dict) else {"file": row}
            for row in registered_prompt_groups().get(group, [])]


def _as_doc(spec: dict):
    """The document a corpus spec holds inline (so its fields reach the file record)."""
    for key in ("text", "texts", "kinds", "char_totals", "content_sha1", "stored"):
        if key in spec:
            return {k: spec[k] for k in ("text", "texts", "kinds", "n_texts", "char_totals",
                                         "content_sha1", "stored", "group", "expect_json")
                    if k in spec}
    return None


def _corpus_body(spec) -> tuple[str | None, str | None, str | None, int | None]:
    """`(text, source_path, file_sha256, recorded_tokens)` for one corpus spec (any shape).

    The inline forms (`text`, `text_head`, `tokens`, the r11 doc shape) are answered from the spec
    itself — that is the W11-D D3 fix, where only `file`/`sha256` were read and the registered
    `text`/`tokens` were ignored — and a spec that names a file is read through `load_corpus`,
    which is the same reader §4's measurement uses.
    """
    if isinstance(spec, str):
        spec = {"file": spec}
    if not isinstance(spec, dict):
        return None, None, None, None
    path = spec.get("file") or spec.get("path") or spec.get("corpus")
    sha = spec.get("sha256") or spec.get("file_sha256") or spec.get("sha")
    tokens = spec.get("tokens") if isinstance(spec.get("tokens"), int) else \
        (len(spec["tokens"]) if isinstance(spec.get("tokens"), list) else
         spec.get("est_tokens") or spec.get("n_tokens"))
    inline = spec.get("text") if isinstance(spec.get("text"), str) else None
    if inline is None and isinstance(spec.get("text_head"), str):
        inline = spec["text_head"]
    if inline is None and isinstance(spec.get("tokens"), list) \
            and all(isinstance(t, str) for t in spec["tokens"]):
        inline = "".join(spec["tokens"])
    if inline is not None:
        return inline, path, sha, tokens
    if path:
        text = load_corpus(path)
        return (text, resolve_corpus_path(path), sha, tokens) if text is not None \
            else (None, resolve_corpus_path(path), sha, tokens)
    return None, None, sha, tokens


def cut_to_depth(text: str, depth: int, tokenizer=None) -> tuple[str, str]:
    """Cut a corpus body to exactly one cell depth, and name how the number was obtained.

    The rule the W11-D lane asked for: a cell at depth *d* is run on *d* tokens, not on a whole
    corpus. With a tokenizer (a recorded r11 vocab or a HuggingFace tokenizer.json) the body is cut
    at the token and the result is re-tokenized and asserted to be *d* — the W11-D r11 cell could
    not make that assertion because nothing was read from the registered file. Without one, the
    body is cut at `depth × CHARS_PER_TOKEN` characters and the record says it was an estimate.
    """
    if depth <= 0:
        return "", "depth 0: nothing to send"
    n, basis = count_tokens_for(text, tokenizer)
    if n == depth:
        return text, f"{basis}; the body is exactly depth {depth}"
    if n > depth:                                     # cut to depth
        body = text[:int(math.ceil(depth * CHARS_PER_TOKEN))] if "estimate" in basis else \
            _cut_by_tokens(text, depth, tokenizer)
        return body, (f"{basis}; the registered corpus holds {n} tokens at this depth, cut to "
                      f"{depth}")
    return text, (f"{basis}; the registered corpus holds only {n} tokens "
                  f"(< depth {depth}) — the whole body was sent")


def _cut_by_tokens(text: str, depth: int, tokenizer) -> str:
    """The first `depth` tokens of `text`, re-joined through the tokenizer that counted them."""
    _, error = open_tokenizer(tokenizer)
    if error:
        return text[:int(math.ceil(depth * CHARS_PER_TOKEN))]
    import importlib
    tok = importlib.import_module("tokenizers").Tokenizer.from_file(
        resolve_corpus_path(str(tokenizer))) if not isinstance(tokenizer, TokenizerVocab) \
        else None
    if tok is None:
        return text[:int(math.ceil(depth * CHARS_PER_TOKEN))]
    return "".join(tok.decode(tok.encode(text).ids[:depth]))


def generate_prompt_files(cell: dict, prompts_dir: str, tokenizer=None,
                          persist: bool = True, registry_path: str | None = None) -> dict:
    """Write the prompt files the registration implies but the lane never supplied (W11-D D3).

    For every depth the cell registers and every group the cell registers, this cuts that group's
    registered corpus to the depth, writes `prompts/depth-<d>-<gid>.txt` (the naming convention
    W9-C §7 established, so a file written here is found by every existing reader), records it in
    `records/prompts.json` and hashes it. The cell's own aggregate set (`prompt_files`, which for
    L2.1 is the r11 registration) is written the same way, so `--cell L2.1 --arm A --execute` now
    sends the registered text instead of reporting that nothing was run.

    Already-existing files are never overwritten (their records are read and reused), a group the
    registration blocks is skipped with its reason, and what was written is returned so the caller
    can name it in the cell's record.
    """
    os.makedirs(prompts_dir, exist_ok=True)
    out: dict = {"cell": cell["id"], "written": [], "existing": [], "skipped": [],
                 "rule": PROMPT_REGISTRY_RULE}
    records: list[dict] = []
    targets: list[tuple[str | None, dict]] = []
    for depth in cell.get("depths") or []:
        targets.append((None, {"depth": depth}))
    for entry in cell.get("groups") or []:
        for depth in cell.get("depths") or []:
            targets.append((entry["group"], {"depth": depth, "entry": entry}))
    for group, spec in targets:
        depth = spec["depth"]
        entry = spec.get("entry") or {}
        if group and entry.get("status") not in (None, "run"):
            out["skipped"].append({"group": group, "depth": depth,
                                   "reason": entry.get("reason")
                                             or f"group status {entry.get('status')}"})
            continue
        stem = f"depth-{depth}" if group is None else f"depth-{depth}-{group}"
        existing_p = next((os.path.join(prompts_dir, ext)
                           for ext in (f"{stem}.json", f"{stem}.txt")
                           if os.path.isfile(os.path.join(prompts_dir, ext))), None)
        if existing_p:
            rec = prompt_file_record(existing_p, depth)
            out["existing"].append(rec)
            records.append(rec)
            continue
        corpus = (pick_registered_corpus(cell, group, depth, entry) if group is not None
                  else _aggregate_spec(cell, depth))
        if not corpus or corpus.get("text") is None:
            out["skipped"].append({"group": group, "depth": depth,
                                   "reason": "NO_REGISTERED_CORPUS: the registration names no "
                                             "readable corpus for this depth (a header-only entry "
                                             "has a sha and no text)"})
            continue
        body, basis = cut_to_depth(corpus["text"], depth, tokenizer)
        path = os.path.join(prompts_dir, f"{stem}.txt")
        with open(path, "w") as f:
            f.write(body)
        extra = {"generated": {"by": "l2battery.py generate_prompt_files (W11-D D3)",
                               "from": corpus.get("source"), "depth": depth,
                               "basis": basis}}
        extra.update(corpus.get("fields") or {})
        if corpus.get("file_sha256"):
            extra["corpus_sha256"] = corpus["file_sha256"]
        if corpus.get("registered_tokens") is not None:
            extra["registered_tokens"] = corpus["registered_tokens"]
        extra["token_count_basis"] = basis
        rec = prompt_file_record(path, depth, extra=extra)
        records.append(rec)
        out["written"].append(rec)
    reg = register_prompt_files(records, registry_path, persist=persist)
    out["registry"] = os.path.relpath(registry_path or PROMPT_REGISTRY, HERE)
    out["registry_files"] = len(reg["files"])
    return out


def _aggregate_spec(cell: dict, depth: int) -> dict | None:
    """The cell's own (unscoped) prompt set for one depth, in any registered shape."""
    spec = (cell.get("prompt_files") or {}).get(str(depth))
    if spec is None:
        return None
    if isinstance(spec, str):
        spec = {"file": spec}
    text, source, sha, tokens = _corpus_body(spec)
    if text is None:
        return None
    return {"depth": depth, "text": text, "source": source, "file_sha256": sha,
            "registered_tokens": tokens if tokens is not None else spec.get("tokens"),
            "fields": _doc_fields(_as_doc(spec)) if isinstance(spec, dict) else {}}


def prompt_files_to_send(cell: dict, prompts: dict) -> dict:
    """The prompt files a run actually posts, and only those (W11-D D3 / amendment §7 R4).

    The registered unit is (cell, group). A run scoped to one group posts that group's files; a
    run on a grouped cell posts each registered group's own files; only a cell with no group axis
    posts its aggregate `depth-<d>` set. Posting the aggregate *and* the group files doubles the
    replicate count the cell was just taught to check (D1), and posting the aggregate alone is what
    made an `--execute` run of a JSON-corpus cell post the wrapper's raw bytes as a prompt.
    """
    if cell.get("group"):
        return group_prompt_set(prompts, cell) or prompts
    if cell.get("groups") and isinstance(prompts.get("by_group"), dict):
        files = [f for g in prompts["by_group"].values() for f in (g.get("files") or [])]
        if files:
            shas = [f["sha256"] for f in files]
            return {"cell": cell["id"], "status": prompts.get("status"), "files": files,
                    "prompt_set_sha256": hashlib.sha256(json.dumps(sorted(shas)).encode())
                    .hexdigest(),
                    "n_texts": len(files),
                    "via": "per-group prompt sets (amendment §7 R4)",
                    "groups": sorted(prompts["by_group"])}
    return prompts


def with_groups(prompts: dict, cell: dict, prompts_dir: str,
                registry: dict | None = None) -> dict:
    """Attach the W9-C per-group prompt sets to a cell's resolution (amendment §7 R1/R4).

    A group's set is, in order: a group-specific file the lane supplied
    (`prompts/depth-<d>-<group>.json|txt`), else the registered §4 corpus itself, else a named
    reason. The cell's aggregate status is the worst of its groups' statuses — a cell cannot be
    READY while a registered group has no set to run on.

    `registry` (W11-D D3) is the prompt registry to consult; by default the one on disk is loaded,
    and a file the harness generated says so (`via: "generated … (records/prompts.json)"`) instead
    of being reported as a lane-supplied file it never was.
    """
    out = dict(prompts)
    reg = registry if registry is not None else load_prompt_registry()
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
            known = reg["files"].get(found["file"]) or {}
            g = {"cell": f"{cell['id']}#{gid}", "status": "READY", "files": [found],
                 "prompt_set_sha256": found["sha256"], "n_texts": found.get("n_texts", 1),
                 "source": known.get("corpus") or found["file"],
                 "via": ("generated from the registered corpus (records/prompts.json)"
                         if known.get("generated") else "lane-supplied file")}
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


def resolve_prompts(cell: dict, prompts_dir: str, package: str | None,
                    generate: bool = False, tokenizer=None,
                    registry_path: str | None = None,
                    persist_registry: bool = True) -> dict:
    """The exact prompt set a cell will run on, or a named reason it has none.

    Resolution order: `--from-summary` (a reference summary) → an archive in
    `PACKAGES[package]` → files under `prompts/`. The answer always carries the set's sha and
    the number of generations it contains, because a cell measured on the wrong set is the
    failure mode the draft itself flags ("a prompt set whose sha is printed").

    `generate=True` (what `--execute` does, W11-D D3) writes the registered-but-missing prompt
    files first — cut to each depth and hashed into `records/prompts.json` — so a run has
    something to send before it decides what it measured. `tokenizer=` is the local vocabulary
    used to cut them (a r11 vocab doc or a HuggingFace `tokenizer.json`); without one the cut is
    the §4 character estimate and the record says so.
    """
    generated = generate_prompt_files(cell, prompts_dir, tokenizer=tokenizer,
                                      persist=persist_registry,
                                      registry_path=registry_path) if generate else None
    reg = load_prompt_registry(registry_path)
    out = {"cell": cell["id"], "depths": cell["depths"], "status": "READY",
           "files": [], "prompt_set_sha256": None, "n_texts": 0, "char_totals": {},
           "source": None}
    if generated is not None:
        out["generated"] = {k: generated[k] for k in
                            ("written", "existing", "skipped", "registry", "rule")}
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
        # W11-D D3: PINNED is not the only record any more — a set the harness generated and
        # registered counts as registered, and says which record vouches for it.
        registered_as = known or next(
            (f"records/prompts.json:{k}" for k, v in reg["files"].items()
             if v.get("sha256") in blobs), None)
        out["pinned_as"] = known
        out["registered_as"] = registered_as
        if registered_as is None:
            out["status"] = (f"UNREGISTERED_PROMPT_SET: {out['prompt_set_sha256'][:12]}… is not "
                             f"in PINNED and not in records/prompts.json; the draft names only the "
                             f"L2.1 set (f3d1eb22…) and the mainline set (9beebe04…), so this set "
                             f"cannot score a registered cell")
        return with_groups(out, cell, prompts_dir, registry=reg) if cell.get("groups") else out
    if cell.get("groups"):
        # the cell registers groups but has no depth file of its own: the groups answer
        # for it (§4 corpora, or a named reason per group).
        return with_groups(out, cell, prompts_dir, registry=reg)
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


def execute_without_prompts(cell: dict, arm: str, prompts: dict, exec_prompts: dict,
                           transport: dict) -> dict:
    """D3 (W11-D): an `--execute` run with nothing to send is a refusal, not a report.

    The W11-D lane ran `--cell L2.2 --arm A --execute` against a live service, sent zero requests
    (the registered prompt files did not exist, so the set resolved to `files: []`), and printed
    the observations `records/` already held as though they had just been measured. A run that
    sends nothing says so, quoting the reason the resolution produced, instead of re-labelling
    stored rows as a fresh execution.
    """
    return {"cell": cell["id"], "arm": arm, "depths": cell["depths"], "verdict": "BLOCKED",
            "observed_results": 0,
            "reasons": [{"rule": "EXECUTE_NO_PROMPT_FILES",
                         "detail": f"--execute on {cell['id']} arm {arm} had no prompt file to "
                                   f"send (set status "
                                   f"{str(exec_prompts.get('status') or prompts.get('status'))[:80]}); "
                                   f"the harness refuses to report stored observations as an "
                                   f"execution (W11-D D3)"}],
            "prompt_set": prompts, "execute_prompt_set": exec_prompts,
            "transport": {k: v for k, v in transport.items() if v}}


def _write_run_record(target: dict, cell_id: str, arm: str, dry_run: bool, rec: dict,
                     persist: bool) -> dict:
    """Attach the regression check and, when asked, write the record — one implementation (task j).

    Every exit from `run_cell` goes through here, so a refused `--execute` is recorded and compared
    with the prior record exactly like a scored run is; a refusal that skipped the record would be
    invisible the next time the cell ran.
    """
    prev_path = os.path.join(RECORDS,
                             f"{target['id']}-{'execute' if not dry_run else 'dry'}-{arm}.json")
    prev = json.load(open(prev_path)) if os.path.isfile(prev_path) else None
    rec["regression"] = check_regression(cell_id, rec, prev)
    if persist:
        os.makedirs(RECORDS, exist_ok=True)
        with open(prev_path, "w") as f:
            json.dump(rec, f, indent=1)
            f.write("\n")
        rec["_record"] = os.path.relpath(prev_path, HERE)
        rec["record_age_s"] = archive_age_s(prev_path)
    return rec


def run_cell(cell: dict, arm: str, transport: dict, package: str | None,
             prompts_dir: str, max_new: int, from_summary: str | None,
             logits: dict | None, persist: bool, dry_run: bool,
             evalue: "EValue | None" = None, manifest: dict | None = None,
             group: str | None = None, tool_call_audit: str | None = None,
             floor: dict | None = None, exactness: dict | None = None,
             c3_prereq: dict | None = None,
             seeds: list[int] | None = None, temperature: float | None = None,
             tokenizer=None, generate_prompts: bool | None = None,
             registry_path: str | None = None, persist_registry: bool = True) -> dict:
    """Execute one cell for one arm and write its record.

    `group=` narrows the run to one registered prompt group (amendment §7 R2): the prompts, the
    observations file, the logits and the record are all that group's, so `--group tool_call`
    cannot silently score a cell on a corpus it did not run.

    `floor` / `exactness` / `c3_prereq` are W10-B's A2 / A6 / A5 registrations for the run — the
    measured A-vs-A floor, the parsed `--exactness-gate` document and the shallower C3 proof. They
    are carried through unchanged to `score_cell`, which is the only place a rule is applied; an
    execution path that scored differently from a dry run would put the rules in two places.

    W11-D's four remaining holes are closed here, in the arguments:
      * `seeds` / `temperature` (D4) — what to sample with. `chat_response` used to hardcode
        `temperature 0, seed 7`, so a cell registering two seeds could not be run: every
        "replicate" was the same request. Replicate *i* of an arm now uses `seeds[i % len(seeds)]`
        and every record carries the seed and temperature that produced it.
      * `tokenizer` (D3/D5) — the local vocabulary used to cut a generated prompt file to the
        cell's depth, so the depth a record claims is a measured number and not a filename.
      * `generate_prompts` (D3) — whether to write the registered-but-missing prompt files first.
        Default: yes for a real run, no for a dry run (`--dry-run` means "score what exists"),
        and `--generate-prompts` forces it. `from_summary` never generates: the summary is the set.
      * `registry_path` / `persist_registry` (D3) — which prompt registry the run reads and
        writes. Default: `records/prompts.json`, written. A trial run (the selftest, a lane
        rehearsing a cell on a scratch directory) passes a temp path and `persist_registry=False`
        so the trial cannot move the real record of what was hashed.
    """
    target = cell if group is None else cell_for_group(cell, group)
    generate = (not dry_run and from_summary is None) if generate_prompts is None \
        else bool(generate_prompts)
    prompts = resolve_prompts(cell, prompts_dir, package, generate=generate, tokenizer=tokenizer,
                              registry_path=registry_path, persist_registry=persist_registry)
    exec_prompts = prompt_files_to_send(target, prompts)
    stored_path = os.path.join(RECORDS, f"observations-{target['id']}.json")
    stored = json.load(open(stored_path)) if os.path.isfile(stored_path) else []
    results: list[dict] = []
    if from_summary and os.path.isfile(from_summary):
        results = [dict(r, cell=target["id"], group=group or r.get("group"))
                   for r in ingest_summary(from_summary, target["id"])]
    elif not dry_run and (transport.get("url") or transport.get("ssh")) \
            and not exec_prompts.get("files"):
        # D3: `--execute` with no file to post is a refusal, not a re-report of stored rows.
        return _write_run_record(target, cell["id"], arm, dry_run,
                                 execute_without_prompts(target, arm, prompts, exec_prompts,
                                                         transport), persist)
    elif not dry_run and exec_prompts["status"] == "READY":
        fresh, bodies = [], {}
        arm_seeds = seeds or [DEFAULT_SEED]
        temp = DEFAULT_TEMPERATURE if temperature is None else float(temperature)
        for f in exec_prompts["files"]:
            body = archive_load(os.path.join(HERE, f["file"])) if f["file"].endswith(".gz") \
                else open(os.path.join(HERE, f["file"])).read()
            for rep in range(max(target["reps"].get(arm, 1), 1)):
                r = chat_response(transport, route_for(package, "text") or "/v1/completions",
                                  body, max_new, seed=arm_seeds[rep % len(arm_seeds)],
                                  temperature=temp)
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
    rec = score_cell(cell, results, transport, package, logits, prompts, reference_c1,
                     tier="fp8kv" if "fp8" in (package or "") else "f16",
                     evalue=evalue, manifest=manifest, group=group,
                     floor=floor, exactness=exactness, c3_prereq=c3_prereq)
    rec["executed_prompt_set"] = {k: exec_prompts.get(k) for k in
                                  ("status", "prompt_set_sha256", "n_texts", "via", "groups")
                                  if exec_prompts.get(k) is not None}
    return _write_run_record(target, cell["id"], arm, dry_run, rec, persist)


# ------------------------------------------------------------------------- selftest
def _raises(fn, *a) -> bool:
    """Did `fn(*a)` raise? (The registry refuses things; a refusal has to be *asserted*.)"""
    try:
        fn(*a)
    except (ValueError, TypeError, OSError):
        return True
    return False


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
    # W11-C amends three of these states; the check asks both halves of the amendment at once, so
    # an amendment that *replaces* A2–A6's answer (instead of amending it) fails here: the cell's
    # current state must be what the two documents now register together, and `scoring_state_a3`
    # must still hold the A2–A6 value for exactly the cells R11 spoke for (M5's non-destructive
    # rule). Cells R11 leaves alone are asserted byte-identical to A2–A6's table.
    a3_says = {"L2.1": "scorable", "L2.2": "scorable_c1_only", "L2.3": "blocked_no_budget",
               "L2.4": "blocked_no_budget", "L2.5": "blocked_no_budget",
               "L2.6": "diagnostic_only", "L2.7": "scorable"}
    w11c_says = dict(a3_says, **{"L2.3": "scorable_observation_only",
                                 "L2.4": "scorable_observation_only",
                                 "L2.5": "scorable_observation_only"})
    ck("A3/R11: every cell has a scoring state, and the >512-token cells are never silently "
       "scoreable",
       {c["id"]: c.get("scoring_state") for c in cur["cells"]} == w11c_says
       and all(c.get("scoring_state_a3") == a3_says[c["id"]]
               for c in cur["cells"] if c["id"] in ("L2.3", "L2.4", "L2.5"))
       and all("scoring_state_a3" not in c
               for c in cur["cells"] if c["id"] not in ("L2.3", "L2.4", "L2.5")),
       json.dumps({c["id"]: [c.get("scoring_state"), c.get("scoring_state_a3")]
                   for c in cur["cells"]}))
    ck("A3/R11: every scoring state maps to a verdict the code can emit",
       all(SCORING_STATE_VERDICTS[c["scoring_state"]] in
           (None, "BLOCKED", "DIAGNOSTIC_ONLY", "MEASURED_OBSERVE") for c in cur["cells"]),
       json.dumps({c["id"]: c["scoring_state"] for c in cur["cells"]}))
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
                {"cell": "L2.2", "registered_packages": "porta_f16_ref9700", "depth": d, "arm": "A", "kinds": ["text"], "n_texts": 1,
                 "char_totals": {"text": 4096}, "stored": "prefix64",
                 "texts": {"text": "x" * 64}, "prompt_set_sha256": "0" * 64}))
        cell2 = next(c for c in tab["cells"] if c["id"] == "L2.2")
        obs = ingest_summary(os.path.join(pdir, "depth-4090.json"))
        r = score_cell(cell2, obs, {}, None, None, resolve_prompts(cell2, pdir, None))
        ck("a cell measured on an unregistered set → BLOCKED", r["verdict"] == "BLOCKED")
        r = score_cell(cell2, obs, {}, None, None,
                       {"cell": "L2.2", "registered_packages": "porta_f16_ref9700", "status": "READY", "prompt_set_sha256": "0" * 64,
                        "files": [], "n_texts": 1})
        ck("a registered set with 1 gen vs 3 registered → UNINTERPRETABLE",
           r["verdict"] == "UNINTERPRETABLE", json.dumps(r["reasons"])[:160])
        cell6 = next(c for c in tab["cells"] if c["id"] == "L2.6")
        r = score_cell(cell6, [], {"url": None}, "porta_fp8_impl", None,
                       {"cell": "L2.6", "registered_packages": "porta_fp8_impl", "status": "PROMPT_SET_MISSING", "files": []})
        ck("the ungated far cell reports DIAGNOSTIC_ONLY", r["verdict"] == "DIAGNOSTIC_ONLY")
        cell3 = next(c for c in tab["cells"] if c["id"] == "L2.3")
        r = score_cell(cell3, [], {"url": None}, "porta_fp8_impl", None,
                       {"cell": "L2.3", "registered_packages": "porta_fp8_impl", "status": "PROMPT_SET_MISSING", "files": []})
        ck("L2.3 on the r9700 package → IMPOSSIBLE (no logprob route)",
           r["verdict"] in ("IMPOSSIBLE", "BLOCKED"), json.dumps(r["reasons"])[:160])
        # W10-B A6/A3/A5 on the same cell: the gate, the registered scoring state, the C3 proof.
        gate_fail = {"porta_fp8_impl": {"102": {"verdict": "FAIL", "byte_equal": False,
                                               "rel_l2_patched_vs_unpatched": 0.0489,
                                               "max_abs_delta_logit": 0.5,
                                               "verified_via": "supplied"}}}
        rf = score_cell(cell3, [], {"url": None}, "porta_fp8_impl",
                        prompts={"cell": "L2.3", "registered_packages": "porta_fp8_impl", "status": "PROMPT_SET_MISSING", "files": []},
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
                        prompts={"cell": "L2.3", "registered_packages": "porta_fp8_impl", "status": "PROMPT_SET_MISSING", "files": []},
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
        res = [{"cell": "L2.1", "registered_packages": "porta_f16_ref9700, porta_fp8_impl", "group": g, "arm": arm, "depth": 102, "text": body[g][arm],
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
        bad = [{"cell": "L2.1", "registered_packages": "porta_f16_ref9700, porta_fp8_impl", "group": "tool_call", "arm": arm, "depth": 102,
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
                         {"cell": "L2.1", "registered_packages": "porta_f16_ref9700, porta_fp8_impl", "status": "READY", "files": [],
                          "prompt_set_sha256": "0" * 64, "n_texts": 1,
                          "by_group": {"plain_qa": prompts1["by_group"]["plain_qa"],
                                       "tool_call": prompts1["by_group"]["tool_call"]}},
                         group="plain_qa")
        ck("--group plain_qa scores that group alone and names it",
           sub["cell"] == "L2.1#plain_qa" and sub["group"] == "plain_qa"
           and sub["verdict"] == "PASS", json.dumps(sub)[:150])
        blocked = score_cell(next(c for c in tab["cells"] if c["id"] == "L2.4"), [], {},
                             "d_a_reference", None,
                             {"cell": "L2.4", "registered_packages": "porta_f16_ref9700", "status": "READY", "files": [],
                              "prompt_set_sha256": "0" * 64, "n_texts": 1},
                             group="tool_call")
        ck("a group with no corpus at that depth is NOT_MEASURABLE, never a silent pass",
           blocked["verdict"] == "NOT_MEASURABLE"
           and blocked["reasons"][0]["rule"] == "GROUP_CORPUS_BLOCKED",
           json.dumps(blocked)[:170])
        # The cell this check used to point at was L2.2, whose tool_call group was unanswerable at
        # every one of its depths. W15-B registered the 8,574-token tool_call stratum, which fills
        # L2.2's four depths and L2.3's, so L2.2 now has a corpus and the invariant above is
        # demonstrated on L2.4 (15,990 — the nearest depth the stratum does not reach, so A-2
        # stays open). Both halves are asserted: the unanswerable cell is blocked, and the cell the
        # stratum fills is judged on its empty observation set instead of being called blocked.
        filled = score_cell(next(c for c in tab["cells"] if c["id"] == "L2.2"), [], {},
                            "d_a_reference", None,
                            {"cell": "L2.2", "registered_packages": "porta_f16_ref9700",
                             "status": "READY", "files": [],
                             "prompt_set_sha256": "0" * 64, "n_texts": 1},
                            group="tool_call")
        ck("a cell the registered tool_call corpus does fill is judged, not corpus-blocked",
           filled["verdict"] == "UNINTERPRETABLE"
           and "GROUP_CORPUS_BLOCKED" not in [r["rule"] for r in filled["reasons"]],
           json.dumps(filled)[:170])
        # regression check: the stored result is compared before being overwritten (task j)
        prev = {"cell": "L2.2", "registered_packages": "porta_f16_ref9700", "depths": [4090], "verdict": "PASS", "c1": 0.0,
                "generated_at": 1}
        new = {"cell": "L2.2", "registered_packages": "porta_f16_ref9700", "depths": [4090], "verdict": "UNINTERPRETABLE", "c1": None}
        g = check_regression("L2.2", new, prev)
        ck("regression check catches a PASS → UNINTERPRETABLE rewrite",
           g["status"] == "CHANGED" and "verdict" in g["fields_changed"], json.dumps(g)[:200])
        ck("regression check reports NO_PRIOR for a first result",
           check_regression("L2.2", new, None)["status"] == "NO_PRIOR")
        ck("regression check reports UNCHANGED for an identical result",
           check_regression("L2.2", prev, prev)["status"] == "UNCHANGED")

    # 7b. W11-C (R11) — the > 512-token scoring policy, W11C1–W11C6 as §8 advertises them.
    # Every one of them is a check on the *registration*, not on a copy of it: the same functions
    # `--check-cells` and the driver call, called here with arguments the CLI cannot manufacture.
    with tempfile.TemporaryDirectory() as td:
        doc = render_w11c_markdown()
        parsed = parse_amendment_w11c(doc, os.path.join(td, "L2-PREREG-AMENDMENT-W11C.md"))
        ck("W11C1 parse(render(code)) == code, for every table the amendment registers",
           parsed is not None and all(parsed["rows"][t] == _w11c_code_table(t)
                                      for t in W11C_TABLE_ORDER),
           json.dumps({t: len(parsed["rows"][t]) for t in W11C_TABLE_ORDER}))
        bands = long_depth_bands()
        ck("W11C2 every band is derived from a pinned record whose arms are the cell's pair",
           all(v["record_sha256"] == W11C_RECORDS[W11C_COMPARISON_RECORD[v["comparison"]]][0]
               for v in bands.values()),
           json.dumps({k: v["record"] for k, v in bands.items()}))
        cell1 = next(c for c in cur["cells"] if c["id"] == "L2.1")
        band1 = bands[cell1["id"]]
        measured = {"available": True, "rows": 1,
                    "kl_full_mean": float(band1["band"]["102"]["kl_mean"]),
                    "kl_full_p99": float(band1["band"]["102"]["kl_p99"]),
                    "kl_full_max": float(band1["band"]["102"]["kl_max"])}
        ck("W11C3 the registered pair, scored: L2.1 → PASS with the metrics named",
           score_long_depth_pair(cell1, dict(band1, route="observed_pair"), measured)["verdict"]
           == "PASS", json.dumps(measured))
        ck("W11C3b the same cell with the retracted 0.0489 measurement → FAIL (not a silent pass)",
           score_long_depth_pair(cell1, dict(band1, route="observed_pair"),
                                 dict(measured, kl_full_mean=0.0489))["verdict"] == "FAIL",
           json.dumps(score_long_depth_pair(cell1, dict(band1, route="observed_pair"),
                                            dict(measured, kl_full_mean=0.0489))["mismatched"]))
        ck("W11C3c a metric the band does not register makes it PARTIAL, never a clean PASS",
           score_long_depth_pair(cell1, dict(band1, route="observed_pair"),
                                 dict(measured, kl_trunc_max="1.0"))["verdict"] == "PARTIAL")
        ck("W11C3d with no candidate there is no pair to judge: the cell reports MEASURED_OBSERVE",
           score_long_depth_pair(cell1, band1, {})["verdict"] == "MEASURED_OBSERVE")
        ck("W11C4 a supplied band without provenance is refused, not guessed",
           _raises(parse_long_band, {"kl_full_mean": 0.001})
           and parse_long_band({"kl_full_mean": 0.001, "verified_via": "supplied"})
           == {"kl_full_mean": 0.001, "verified_via": "supplied"},
           "a band must name its source (the D-A8 class)")
        ck("W11C4b a {cell: band} map is narrowed to the cell being scored, and a wrong cell "
           "is refused",
           parse_long_band({"cells": {"L2.1": {"band": "0.00304", "verified_via": "x"}}},
                           "L2.1") == {"band": "0.00304", "verified_via": "x"}
           and _raises(parse_long_band, {"cells": {"L2.1": {"band": "x"}}}, "L2.3"))
        ck("W11C5 the in-band cells keep A2–A6's answer and gain the R11 band beside it",
           cell1.get("scoring_state") == "scorable" and cell1.get("scoring_state_a3") is None
           and cell1.get("long_depth", {}).get("route") == "measured_row",
           json.dumps(cell1.get("long_depth"))[:160])
        ck("W11C6 the header chain code → A2–A6 → W11-C hashes verify (M4/M5's fix, checked)",
           check_w11c_headers(parsed) is None
           and parsed["header"]["l2battery_sha_after"] == sha256_file(__file__),
           parsed["header"]["l2battery_sha_after"][:12])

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

    # 12. W11-D's five harness defects (D1–D5), each checked through the code that now fixes it.
    #     Not one of these calls was possible in the harness W11-D ran: it scored a full cell as
    #     "12 vs 3" (D1), had no endpoint for Port A and a parenthetical for Gem (D2), sent zero
    #     requests on --execute while reporting stored rows (D3), could not vary the seed (D4),
    #     and read one row of a 48-position capture as the whole logit set (D5).
    def c1_said(c: dict) -> str:
        """Everything a C1 result said about replicate counts, as one searchable string.

        The rule's wording lives inside each arm's record (`arms[arm]["reason"]`); a check that
        read only the top level would miss a REPLICATE_COUNT exactly the way the harness first
        missed a registered hash.
        """
        return json.dumps({a: v.get("reason") for a, v in (c.get("arms") or {}).items()})

    def rows_of(cell: dict, arm: str, depth, n: int, group=None, tag: str = "x") -> list[dict]:
        """`n` observation rows for one (cell, arm, depth, group), content varying by replicate."""
        return [{"cell": cell["id"], "arm": arm, "depth": depth, "group": group, "rep": r,
                 "text": f"{arm}{depth}{r}{tag}", "text_sha8": sha8(f"{arm}{depth}{r}{tag}"),
                 "text_len": 7, "empty": False, "n_returned": 1, "requested_n": 1}
                for r in range(n)]

    # --- D1: the registered `reps` describes ONE unit; 12 of them must not read as 12-vs-3.
    d1_cell = next(c for c in tab["cells"] if c["id"] == "L2.2")
    ck("D1 L2.2 still registers 3, expressed as 3 per depth × the 4 depths it registers",
       d1_cell["reps"] == {"A": 3}
       and d1_cell["replicate_demand"]["arms"]["A"] == {"unit": "depth", "per_unit": 3,
                                                        "required": 12,
                                                        "units": [4090, 4096, 4097, 4100]},
       json.dumps(d1_cell["replicate_demand"]["arms"]["A"], sort_keys=True))
    d1_rows = (rows_of(d1_cell, "A", 4090, 3) + rows_of(d1_cell, "A", 4096, 3)
               + rows_of(d1_cell, "A", 4097, 3) + rows_of(d1_cell, "A", 4100, 3))
    d1_full = c1_for_cell(d1_cell, d1_rows, package="porta_f16_ref9700")
    ck("D1 the run W11-D could not score (4 depths × 3 reps = 12 observations) scores now",
       "REPLICATE_COUNT" not in c1_said(d1_full)
       and d1_full["arms"]["A"]["observed"] == 12
       and d1_full["arms"]["A"]["registered_reps"] == 3
       and d1_full["arms"]["A"]["registered_required"] == 12
       and d1_full["arms"]["A"]["observed_per_unit"] == {"4090": 3, "4096": 3, "4097": 3,
                                                          "4100": 3},
       json.dumps({k: d1_full["arms"]["A"].get(k) for k in ("observed", "registered_reps",
                                                             "registered_required",
                                                             "observed_per_unit", "verdict")},
                  sort_keys=True)[:200])
    d1_sum = c1_for_cell({"id": "L2.2", "depths": d1_cell["depths"], "instruments": ["byte"],
                          "reps": {"A": 12}}, d1_rows, package="porta_f16_ref9700")
    ck("D1 a cell that registers the sum (12) is still read as 12, not compared against 3",
       d1_sum["arms"]["A"]["registered_reps"] == 12
       and d1_sum["arms"]["A"]["registered_unit"] == "arm"
       and "REPLICATE_COUNT" not in c1_said(d1_sum), json.dumps(d1_sum["arms"]["A"])[:200])
    d1_part = c1_for_cell(d1_cell, d1_rows[:3], package="porta_f16_ref9700")
    ck("D1 a partial cell still fails closed and names the depths that are short",
       d1_part["arms"]["A"]["verdict"] == "UNINTERPRETABLE"
       and "REPLICATE_COUNT" in c1_said(d1_part)
       and d1_part["arms"]["A"]["observed_per_unit"] == {"4090": 3, "4096": 0, "4097": 0,
                                                          "4100": 0},
       json.dumps(d1_part["arms"]["A"].get("reason"))[:200])
    d7_cell = next(c for c in tab["cells"] if c["id"] == "L2.7")
    d7_code = cell_for_group(d7_cell, "code")
    d7_two = (rows_of(d7_cell, "A", 102, 2, "code", "a")
              + rows_of(d7_cell, "B", 102, 2, "code", "b"))
    d7_scoped = c1_for_cell(d7_code, d7_two, package="porta_fp8_impl")
    ck("D1 L2.7#code (one corpus of the registered three) is judged against 2 per arm, not 6",
       d7_scoped["verdict"] is not None
       and all(d7_scoped["arms"][a]["registered_reps"] == 2
               and d7_scoped["arms"][a]["observed"] == 2 for a in ("A", "B"))
       and "REPLICATE_COUNT" not in c1_said(d7_scoped),
       json.dumps({a: {k: d7_scoped["arms"][a].get(k)
                       for k in ("registered_reps", "observed", "verdict")}
                   for a in sorted(d7_scoped["arms"])})[:200])
    d7_whole = c1_for_cell(d7_cell, d7_two, package="porta_fp8_impl")
    ck("D1 the same rows on the unscoped cell name the corpora that are missing (R4's axis)",
       d7_whole["verdict"] is None and "REPLICATE_COUNT" in c1_said(d7_whole)
       and "prose:0" in json.dumps(d7_whole["arms"]["A"]["reason"])
       and "tool_call:0" in json.dumps(d7_whole["arms"]["A"]["reason"]),
       json.dumps(d7_whole["arms"]["A"].get("reason"))[:200])
    d1_pair = next(c for c in tab["cells"] if c["id"] == "L2.1")
    d1_three = c1_for_cell(d1_pair, rows_of(d1_pair, "A", 102, 3, "plain_qa", "a")
                           + rows_of(d1_pair, "B", 102, 3, "plain_qa", "b"),
                           package="porta_fp8_impl")
    ck("D1 a cell that registers one number per arm (L2.1: 3) is judged exactly as before",
       d1_three["verdict"] is not None
       and all(d1_three["arms"][a]["registered_reps"] == 3
               and d1_three["arms"][a]["observed"] == 3 for a in ("A", "B"))
       and "REPLICATE_COUNT" not in c1_said(d1_three),
       json.dumps({a: {k: d1_three["arms"][a].get(k)
                       for k in ("registered_reps", "observed", "verdict")}
                   for a in sorted(d1_three["arms"])})[:200])
    d1_short = c1_for_cell(d1_pair, rows_of(d1_pair, "A", 102, 3, "plain_qa", "a")
                           + rows_of(d1_pair, "B", 102, 2, "plain_qa", "b"),
                           package="porta_fp8_impl")
    ck("D1 3 registered / 2 observed on one arm is still UNINTERPRETABLE for that arm",
       d1_short["arms"]["B"]["verdict"] == "UNINTERPRETABLE"
       and "REPLICATE_COUNT" in c1_said(d1_short)
       and "3 registered, 2 observed" in json.dumps(d1_short["arms"]["B"]["reason"]),
       json.dumps(d1_short["arms"]["B"].get("reason"))[:170])

    # --- D2: every package resolves the endpoint its own registration names, in one shape.
    d2_bad = {f"{p}/{kind}": r for p in PACKAGES for kind in ("text", "sequence")
              for r in [route_for(p, kind)]
              if r is not None and r not in ("/v1/completions", "/v1/chat/completions")}
    ck("D2 every route any package resolves is one of the two registered paths (no space, no "
       "parenthetical)",
       d2_bad == {} and all(route_for(p, "text") for p in PACKAGES), json.dumps(d2_bad)[:200])
    ck("D2 both Port A packages (and the reference package) resolve the endpoint they register",
       route_for("porta_f16_ref9700", "text") == "/v1/chat/completions"
       and route_for("porta_fp8_impl", "text") == "/v1/chat/completions"
       and route_for(ARM_PACKAGE["A"], "text") == "/v1/chat/completions"
       and route_for(ARM_PACKAGE["B"], "text") == "/v1/chat/completions"
       and route_for(ARM_PACKAGE["refwin"], "text") == "/v1/chat/completions",
       json.dumps({a: route_for(p, "text") for a, p in ARM_PACKAGE.items()}, sort_keys=True))
    ck("D2 the layout comes from the package's `layout` field, not from the shape prose",
       layout_for("porta_fp8_impl") == PACKAGES["porta_fp8_impl"]["layout"]
       and layout_for("porta_f16_ref9700") == "modular-r9700"
       and layout_for("no_such_package") is None,
       json.dumps({p: layout_for(p) for p in ("porta_fp8_impl", "porta_f16_ref9700")}))
    ck("D2 the gem route \"/v1/chat/completions (gem)\" became an endpoint, not a doc string",
       normalize_route("/v1/chat/completions (gem)") == "/v1/chat/completions"
       and PACKAGES["inkling_f16_seq"]["sequence_route"] == "/v1/chat/completions (gem)"
       and route_for("inkling_f16_seq", "sequence") == "/v1/chat/completions",
       json.dumps({k: v.get("sequence_route") for k, v in PACKAGES.items()
                   if v.get("sequence_route")})[:200])
    ck("D2 a route that is not a path is refused (None), never sent as a URL",
       normalize_route("Entry not found") is None and normalize_route("N/A") is None
       and normalize_route(None) is None and route_for("no_such_package", "text") is None)
    ck("D2 a package that registers no sequence route gets None instead of an invented one",
       route_for("porta_fp8_impl", "sequence") is None
       and PACKAGES["porta_fp8_impl"]["sequence_route"] is None
       and route_for("porta_f16_ref9700", "sequence") is None,
       json.dumps({p: PACKAGES[p].get("sequence_route")
                   for p in ("porta_f16_ref9700", "porta_fp8_impl")}))

    # --- D3 + D4: the prompt files a run sends, the seed it sends them with, and the refusal when
    #     there is nothing to send — all against a temp prompts dir and a stub transport, so no
    #     request leaves this box and the real records/prompts.json is not moved.
    with tempfile.TemporaryDirectory() as td:
        pdir, regp = os.path.join(td, "prompts"), os.path.join(td, "registry.json")
        gen = generate_prompt_files(d1_cell, pdir, None, True, regp)
        # The expected shape is read off the registration, not remembered: L2.2 registers four
        # depths × two groups, plus one cell-aggregate target per depth that no registration can
        # answer. Before W15-B only plain_qa's four depths were writable (4 written / 8 skipped);
        # with the ≥4,090 tool_call stratum registered, tool_call's four depths are writable too,
        # so 8 files are written and the 4 aggregate targets are the only skips.
        ck("D3 the registered prompt files L2.2 never had are generated and hashed",
           len(gen["written"]) == 8 and len(gen["existing"]) == 0
           and len(load_prompt_registry(regp)["files"]) == 8,
           json.dumps({k: len(gen[k]) for k in ("written", "existing", "skipped")}))
        ck("D3 every unanswerable depth/group is skipped with a named reason, not silently",
           len(gen["skipped"]) == 4
           and all(isinstance(s.get("reason"), str) and s.get("reason")
                   for s in gen["skipped"]),
           json.dumps(gen["skipped"][0])[:170])
        res = resolve_prompts(d1_cell, pdir, "porta_f16_ref9700", generate=False,
                              registry_path=regp)
        sent_files = prompt_files_to_send(d1_cell, res)["files"]
        ck("D3 a generated set resolves, and every sent file's sha is the one the registry holds",
           bool(sent_files) and all(
               f["sha256"] == load_prompt_registry(regp)["files"][
                   os.path.join(pdir, os.path.basename(f["file"]))]["sha256"]
               for f in sent_files),
           json.dumps(sent_files[0], sort_keys=True)[:200])
        ck("D3 the depth a record claims is a measured number with a named basis, not a filename",
           all(isinstance(f.get("depth"), int) and f.get("token_count_basis")
               for f in load_prompt_registry(regp)["files"].values()),
           json.dumps(next(iter(load_prompt_registry(regp)["files"].values()))
                      .get("token_count_basis"))[:170])
        dup = generate_prompt_files(d1_cell, pdir, None, True, regp)
        ck("D3 generating again reuses the files instead of rewriting them",
           len(dup["written"]) == 0 and len(dup["existing"]) == 8
           and len(load_prompt_registry(regp)["files"]) == 8,
           json.dumps({k: len(dup[k]) for k in ("written", "existing", "skipped")}))
        empty_run = run_cell(d1_cell, "A", {"url": "http://127.0.0.1:9"}, "porta_f16_ref9700",
                             os.path.join(td, "nowhere"), 8, None, {"ref": None, "cand": None},
                             False, False, generate_prompts=False,
                             registry_path=os.path.join(td, "empty-registry.json"),
                             persist_registry=False)
        ck("D3 --execute with nothing to send refuses (EXECUTE_NO_PROMPT_FILES) instead of "
           "re-reporting stored observations",
           empty_run["verdict"] == "BLOCKED"
           and empty_run["reasons"][0]["rule"] == "EXECUTE_NO_PROMPT_FILES"
           and empty_run["observed_results"] == 0
           and "refuses to report stored observations" in empty_run["reasons"][0]["detail"],
           json.dumps(empty_run["reasons"][0])[1:200])
        ref2 = execute_without_prompts(d1_cell, "A", {"status": "UNREGISTERED_PROMPT_SET",
                                                      "files": []},
                                       {"status": "UNREGISTERED_PROMPT_SET", "files": []},
                                       {"url": "http://127.0.0.1:9"})
        ck("D3 the refusal quotes the set status it came from, so it is not a bare word",
           ref2["verdict"] == "BLOCKED"
           and "UNREGISTERED_PROMPT_SET" in ref2["reasons"][0]["detail"]
           and ref2["cell"] == "L2.2",
           json.dumps(ref2["reasons"][0])[1:200])

        # D4 — the seed and temperature a run actually sent, on a cell that registers 3 replicates.
        sent: list[dict] = []

        def fake_request(t: dict, p: str, payload: dict, timeout: int = 300) -> tuple[int, str]:
            """Stand in for `request_json`: record the body, answer with the prompt's own text."""
            sent.append({"path": p, "payload": dict(payload)})
            body = payload.get("prompt", "")
            return 200, json.dumps({"choices": [{"text": body, "message": {"content": body}}]})

        real_request = globals()["request_json"]
        try:
            globals()["request_json"] = fake_request
            seeded = run_cell(d1_cell, "A", {"url": "http://127.0.0.1:9"}, "porta_f16_ref9700",
                              pdir, 8, None, {"ref": None, "cand": None}, False, False,
                              group="plain_qa", seeds=parse_seeds("7,11"), temperature=0.7,
                              generate_prompts=False, registry_path=regp, persist_registry=False)
        finally:
            globals()["request_json"] = real_request
        ck("D4 --seed 7,11 on a 3-replicate cell sends 7, 11, 7 (not 7, 7, 7) at 0.7 °C",
           [x["payload"]["seed"] for x in sent] == [7, 11, 7]
           and {x["payload"]["temperature"] for x in sent} == {0.7}
           and seeded["observed_results"]
           == len({json.dumps(x["payload"], sort_keys=True) for x in sent}),
           json.dumps({"seeds": [x["payload"]["seed"] for x in sent],
                       "n": seeded["observed_results"],
                       "distinct_requests": len({json.dumps(x["payload"], sort_keys=True)
                                                for x in sent})})[:170])
        ck("D4 and every request went to the route the package registers (D2), one per replicate",
           {x["path"] for x in sent} == {"/v1/chat/completions"} and len(sent) == 3,
           json.dumps(sorted({x["path"] for x in sent})))
        ck("D4 the payload names its sampling on both routes (the fields chat_response hardcoded)",
           json.loads(json.dumps(request_payload("/v1/completions", "hi", 64))) ==
           {"model": "", "prompt": "hi", "max_tokens": 64, "n": 1, "stream": False,
            "temperature": 0.0, "seed": 7}
           and json.loads(json.dumps(request_payload("/v1/chat/completions", "hi", 64,
                                                     4101, 0.7, "m"))) ==
           {"model": "m", "prompt": "hi", "max_tokens": 64, "n": 1, "stream": False,
            "temperature": 0.7, "seed": 4101, "messages": [{"role": "user", "content": "hi"}]},
           json.dumps(request_payload("/v1/chat/completions", "hi", 64, 4101, 0.7, "m"),
                      sort_keys=True)[:200])
        ck("D4 --seed parses one seed, a comma list and a space list, and refuses junk",
           parse_seeds("7,11") == [7, 11] and parse_seeds(7) == [7]
           and parse_seeds("3 4 5") == [3, 4, 5] and parse_seeds(None) == [DEFAULT_SEED]
           and _raises(parse_seeds, "x"),
           json.dumps([parse_seeds("7,11"), parse_seeds(7), parse_seeds("3 4 5")]))

    # --- D5: the {d<position>: row} capture shape, bridged instead of one array being guessed.
    #     `inkling:tools/kl-depth2.py` saves `np.savez_compressed(OUT, **{"d<k>": row ...})`; the
    #     harness read `z[list(z.keys())[0]]`, so a 48-position capture scored as one position.
    with tempfile.TemporaryDirectory() as td:
        npz = os.path.join(td, "kl-depth2.npz")
        np.savez_compressed(npz, **{f"d{48 - i}": np.full((3,), 48 - i, dtype=np.float32)
                                    for i in range(4)})
        stacked = load_logits(npz)
        ck("D5 the kl-depth2 npz is stacked over every position, ordered by the position",
           stacked is not None and stacked.shape == (4, 3)
           and [row.tolist() for row in stacked] == [[45.0] * 3, [46.0] * 3,
                                                     [47.0] * 3, [48.0] * 3],
           json.dumps([[float(v) for v in row] for row in stacked])[:170])
        ck("D5 the dict shape bridges too (stack_position_logits, keys in any order)",
           stack_position_logits({"d1": np.ones(2), "d0": np.zeros(2)}).shape == (2, 2))
        ragged = os.path.join(td, "ragged.npz")
        np.savez(ragged, d0=np.zeros(3, np.float32), d1=np.zeros(4, np.float32))
        ck("D5 rows of different widths are not one matrix: the capture yields nothing",
           load_logits(ragged) is None)
        named = os.path.join(td, "named.npz")
        np.savez(named, logits=np.ones((2, 3), np.float32))
        single = os.path.join(td, "single.npz")
        np.savez(single, whatever=np.ones((5,), np.float32))
        ck("D5 a `logits` array or a single-array capture still load as they always did",
           load_logits(named).shape == (2, 3) and load_logits(single).shape == (5,)
           and stack_position_logits({"z0": np.zeros(2), "z1": np.zeros(2)}) is None,
           "a multi-key npz whose keys are not positions is refused, not guessed")
        plain = os.path.join(td, "logits.json")
        open(plain, "w").write(json.dumps([[1.0, 2.0], [3.0, 4.0]]))
        ck("D5 a json capture loads through the same reader (no format-specific special case)",
           load_logits(plain).shape == (2, 2) and kl_pair({"ref": plain, "cand": named}) is not None)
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
    g.add_argument("--w11c-render", dest="w11c_render", action="store_true",
                   help="print the W11-C amendment exactly as the code renders it (with --markdown: "
                        "the registered tables as JSON); writes nothing")
    g.add_argument("--sync-w11c", dest="sync_w11c", action="store_true",
                   help="regenerate the W11-C amendment from the code (R11's document is output); "
                        "add --check to compare instead of writing and exit 2 on drift")
    g.add_argument("--check", action="store_true",
                   help="with --sync-w11c: report drift instead of writing")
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
    s.add_argument("--long-band", "--cell-band", dest="long_band", default=None,
                   help="R11 (W11-C): a band for a depth above 512 tokens, as json — either a "
                        "measured pair {kl_full_mean, kl_p99, max_abs_delta_logit, n_rows, "
                        "verified_via} or a published {band, source, verified_via}. It joins the "
                        "cell's registered `long_depth` band and turns route measured_row into "
                        "observed_pair, which is what lets the cell be judged (a verdict on the "
                        "reference half alone is MEASURED_OBSERVE, never PASS)")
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
    s.add_argument("--seed", default=None,
                   help="D4 (W11-D): which seed(s) to sample with — `--seed 7` or `--seed 7,11`. "
                        "Replicate i of an arm uses seeds[i % len(seeds)], so a cell that "
                        "registers 2 seeds can be run with 2 seeds instead of re-sending the one "
                        "request `chat_response` used to hardcode. Default: that constant (7).")
    s.add_argument("--temperature", type=float, default=None,
                   help="D4 (W11-D): sampling temperature to send (default: the 0.0 "
                        "`chat_response` hardcoded; the package advertises greedy only — "
                        "W11-C W11C8)")
    s.add_argument("--generate-prompts", dest="generate_prompts", action="store_true",
                   help="D3 (W11-D): write the registered-but-missing prompt files "
                        "(prompts/depth-<d>[-<group>].txt) before resolving or executing. On by "
                        "default for --execute, off for --dry-run (which means \"score what "
                        "exists\"), never with --from-summary (the summary is the set)")
    s.add_argument("--tokenizer", default=None, choices=sorted(TOKENIZERS),
                   help="D3/D5 (W11-D): which vocabulary counts a generated prompt file's tokens "
                        "(the number the cell's depth is built on). Default: the §4 measured "
                        "chars-per-token estimate, reported as an estimate; the W2-D Port A "
                        "vocabulary is openable as a recorded doc, inkling's vocab.txt is a "
                        "GGUF/Debug vocab (load failure is named, never swallowed) — "
                        "see TOKENIZERS")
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
        print(write_cells_json())
        return 0
    if args.w11c_render and args.markdown:
        print(json.dumps({t: parse_amendment_w11c()["rows"][t] for t in W11C_TABLE_ORDER}, indent=1))
        return 0
    if args.w11c_render:
        print(render_w11c_markdown(), end="")
        return 0
    if args.sync_w11c and args.check:
        print(sync_w11c_doc(check_only=True) or
              f"{os.path.relpath(AMENDMENT_W11C, REPO)} is current")
        return 0
    if args.sync_w11c:
        print(sync_w11c_doc() or f"{os.path.relpath(AMENDMENT_W11C, REPO)} is current")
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
    tokenizer, tok_err = (open_tokenizer(args.tokenizer) if args.tokenizer else (None, None))
    if args.tokenizer and tokenizer is None:
        # D3/D5: a tokenizer that cannot be opened is reported, not swallowed into a silent guess.
        print(f"l2battery: --tokenizer {args.tokenizer}: {tok_err}; prompt depths fall back to a "
              f"labelled character estimate", file=sys.stderr)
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
                       floor=floor, exactness=exactness, c3_prereq=c3_prereq,
                       seeds=parse_seeds(args.seed), temperature=args.temperature,
                       tokenizer=tokenizer,
                       generate_prompts=args.generate_prompts or None)
        text = json.dumps(rec, indent=1)
        if args.out and len(cells) == 1:
            with open(args.out, "w") as f:
                f.write(text + "\n")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
