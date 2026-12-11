#!/usr/bin/env python3
"""preregister.py — write Job B's preregistration.json BEFORE the window runs.

Every field the task names is fixed here and hashed: the metric (decode ms/token per
row + aggregate tok/s), the workload (4 rows x 32 tokens, the probe spec byte and its
hash), the number of pairs (16 adjacent pairs, order inside each round alternated),
the analysis script that computes the per-round paired median ratio (hashed, so the
code cannot be edited after the data exists), the 2.5 % noise floor, and the decision
rule (KEEP iff the paired median improvement is >= +2 % with sign agreement >= 12/16).

Run order matters and is enforced: window.sh refuses to start without this file, and
this file refuses to be written while the analysis script or the variant program is
missing. Re-running after the window changes only `revision` fields (the file records
its own sha on overwrite) — the numbers themselves come from analyze_paired.py.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))       # tools/c2/apu-night-20261210
C2 = os.path.abspath(os.path.join(REPO, ".."))               # tools/c2


def sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main() -> int:
    def need(rel: str) -> str:
        p = os.path.normpath(os.path.join(HERE, rel))
        if not os.path.exists(p):
            sys.exit(f"preregister: missing {p} — everything must exist before pre-registration")
        return p

    probe_py = need("probe.py")
    probe_spec = need("probe-spec.json")
    analyze = need("analyze_paired.py")
    window = need("window.sh")
    gen = need("make_ctrl_par.py")
    variant_prog = need("llm_ctrl_par.loom")
    base_prog = os.path.join(C2, "apu-kv-fp4b-patch-20261208", "work", "llm.base.loom")
    if sha(base_prog) != "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3":
        sys.exit("preregister: llm.base.loom is not the program of record")

    spec = json.load(open(probe_spec))
    out = {
        "campaign": "tools/c2/apu-night-20261210",
        "job": "B — measure the parallel loop_ctrl fusion (loop-ctrl-par-20261210) on the card",
        "date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "worktree": {"path": "/home/austinsr/wt/bench2", "branch": "bench2/apu-night-20261210"},

        "baseline": {
            "package": "/home/austinsr/models/Inkling-attnv2-pool64",
            "program_sha": sha(base_prog),
            "storage_sha": "5133094f (paired, unmodified — the variant is a program-only "
                           "edit of c8ab834b, so the pair cannot go mismatched under trap 46)",
            "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
            "served_model_id": "inkling-apu-pool64-d3-rebased",
            "unit": "loom-serve-apu",
            "guard_unit": "loom-pool-guard-apu",
            "memory_bytes": "64gib",
            "listen": ":8402",
        },

        "variant": {
            "name": "ctrlpar",
            "program_file": os.path.relpath(variant_prog, C2),
            "program_sha": sha(variant_prog),
            "derived_by": {
                "generator": os.path.relpath(gen, C2),
                "generator_sha": sha(gen),
                "from_program_sha": sha(base_prog),
                "kernel_source": os.path.relpath(
                    os.path.join(C2, "loop-ctrl-par-20261210", "work", "kernels",
                                 "ctrl_par.kern.loom")),
                "kernel_source_sha": sha(os.path.join(
                    C2, "loop-ctrl-par-20261210", "work", "kernels", "ctrl_par.kern.loom")),
                "rewrite": "48 non-gemm branches: S1 concat_rms x3 + S2 mv x3 -> "
                           "g_ink_ctrl_par x3; S3 apply/apply_lv kept verbatim (144 par "
                           "launches, 144+72 apply sites untouched, 144+144+144 "
                           "concat/mv sites removed)",
            },
            "compile": {
                "sdk": "hrx_loom 0.3.0 (/home/austinsr/loom-0.3.0/.venv/bin/loom-compile)",
                "target": "amdgpu:gfx1151",
                "hsaco": "compile/ctrlpar-gfx1151.hsaco",
                "hsaco_sha": sha(os.path.join(HERE, "compile", "ctrlpar-gfx1151.hsaco")),
                "status": "OK (0 errors) — the whole program parses and the changed kernel "
                          "compiles; the serve itself is the end-to-end registration proof",
            },
            "l1": {
                "record": os.path.relpath(os.path.join(C2, "loop-ctrl-par-20261210",
                                                       "records", "l1-gate.json"), C2),
                "tolerance": 1e-05,
                "measured": {"t1_max_abs_delta_z": 4.291534423828125e-06,
                             "t16_max_abs_delta_z": 8.1097412109375e-06,
                             "t1_max_abs_delta_out": 3.159046173095703e-06,
                             "cat_byte_identical": True, "apply_byte_identical": True,
                             "negative_controls": "NC1 (w_down byte flip) and NC2 (pure cur, "
                                                  "no zeroed block) both bit in the record"},
                "identity": "the g_ink_ctrl_par block in this program is byte-identical to "
                            "the source that record measured (the generator verifies it and "
                            "prints the block sha); a fresh bridge re-run was traded against "
                            "card-window time — see NOTES.md",
            },
        },

        "metric": {
            "primary": "decode ms/token per row = (wall_s - ttft_s) / completion_tokens, one "
                       "value per row; the pair statistic is the mean over the 4 rows, and all "
                       "row-level paired ratios are also reported",
            "secondary": "aggregate tok/s for the whole 4-row window (total completion tokens "
                         "/ window_s)",
            "why": "wall_s alone lets prefill move the verdict (the apu-bench-20261210 partB "
                   "lesson), so decode-only is derived from the streamed ttft",
        },
        "workload": {
            "rows": spec["rows"],
            "depth_tokens_per_row": spec["depth_tokens_per_row"],
            "prompt_sha": sha(probe_spec),
            "prompt": spec["prompt"],
            "temperature": spec["temperature"],
            "seed_base": spec["seed"],
            "shape": "4 concurrent streaming requests released together behind a thread "
                     "barrier — the deck's own shape (max_sessions 4, draft_depth 3); the "
                     "row prompts differ by a [rN] prefix so no row is served from another "
                     "row's prefix cache",
            "budget_check": "32 tokens x 4 rows = 128 tokens per measurement; a full window "
                            "(16 pairs x 2 arms) is ~32 serve cycles + 32 probes inside the "
                            "60-minute card limit (measured cycle cost in Job A: stop 1 s, "
                            "start+health 12-16 s)",
        },
        "protocol": {
            "pairs_per_variant": 16,
            "pairing": "adjacent — the two arms are measured back-to-back inside one round",
            "order": "alternated: odd rounds base-first, even rounds variant-first (order is "
                     "recorded per round so the analyzer can show any order effect)",
            "per_switch_verify": "every cycle re-reads the package program sha, the unit "
                                 "state, the health latency and the guard unit state before "
                                 "probing, and refuses to touch an unregistered program",
            "card_time_limit_min": 60,
            "remote_stage": "/home/austinsr/loom-night-20261210",
            "rounds_file_remote": "/home/austinsr/loom-night-20261210/jobB-window/rounds.jsonl",
            "rounds_file_local": "rounds.jsonl",
        },
        "decision_rule": {
            "floor": 0.025,
            "floor_source": "trap 21: within-session repeatability ~2.5 % (the task fixes the "
                            "floor at 2.5 %)",
            "keep_min_paired_improvement": 0.02,
            "sign_agreement_min_pairs": 12,
            "text": "paired median improvement >= +2 % AND >= 12/16 rounds in the same "
                    "direction (exact two-sided binomial p reported) -> KEEP; |median| <= "
                    "floor -> INCONCLUSIVE; otherwise the sign is reported with its p. A null "
                    "is a result, not a re-run.",
        },
        "analysis": {
            "script": os.path.relpath(analyze, C2),
            "script_sha": sha(analyze),
            "computes": ["per-round paired ratio (primary metric, mean of 4 rows) and every "
                         "row-level ratio", "median/quartiles/min/max of the paired ratios",
                         "sign counts + exact two-sided binomial p", "within-arm spread",
                         "dropped-pair reasons (sha mismatch, unequal completion_tokens, "
                         "failed arm)"],
        },
        "job_a_cross_reference": {
            "summary": "Job A (the fp4 pool_arg divisor fix) ran first in this session: "
                       "work/jobA/fp4-arm-night (registration ready at t=16 s, one real "
                       "completion on the arm, restore verified). It is a different package and "
                       "does not share a card with this window's arms beyond the same host.",
            "records": os.path.relpath(os.path.join(REPO, "work", "jobA"), C2),
        },
    }
    txt = json.dumps(out, indent=1, sort_keys=True)
    dest = os.path.join(HERE, "preregistration.json")
    if os.path.exists(dest):
        prev = json.load(open(dest))
        prev.pop("self_sha", None)
        was = json.dumps(prev, indent=1, sort_keys=True)
        if was != txt:
            sys.exit(f"preregister: {dest} exists and differs — the pre-registration is "
                     "immutable once written; edit the file by hand and re-hash instead")
    out["self_sha"] = hashlib.sha256(txt.encode()).hexdigest()
    txt = json.dumps(out, indent=1, sort_keys=True)
    open(dest, "w").write(txt + "\n")
    print(f"preregister: wrote {dest} ({len(txt)} B), self_sha {out['self_sha']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
