#!/usr/bin/env python3
"""make_plan_rev.py — derive work/window_rev/plan.json from work/window2/plan.json.

Window kvint8so-rev-20261218 is the reversed-order counterbalance of window2
(kvint8so-20261218): the SAME two arms with the service order reversed (serve B then
round B, serve A then round A) and the same 127K prompt, 8 adjacent pairs.

Arm mapping is swapped relative to window2:
  window2:  A = old int8 5ade575f (control),  B = scale_out 7f5aefe6 (treatment)
  rev:      A = production scale_out 7f5aefe6, B = old int8 5ade575f

Every artifact hash in the new plan was read back from strix-play read-only on
2026-12-18 before this script ran (see the PROBE/BOX READBACK block below and the
records the window itself writes). The transformation only changes the fields listed
in CHANGED; everything else is inherited byte-identical from the window2 plan so the
schema, gates, validity rules and statistic stay the pre-registered ones.
"""
import json
import os
import sys
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

HERE = os.path.dirname(os.path.abspath(__file__))
W2_PLAN = os.path.join(os.path.dirname(HERE), "window2", "plan.json")
OUT = os.path.join(HERE, "plan.json")

# ---------------------------------------------------------------- box read-back 2026-12-18
# Read-only ssh sha256sum to austinsr@192.168.6.143 before this window was authored:
#   7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe  .../Inkling-attnv2-pool64/program/llm.loom
#   5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59  .../Inkling-attnv2-pool64-kvint8/program/llm.loom
#   8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce  (storage.loom, BOTH packages)
#   6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07  deck inkling-apu-pool64-d3-rebased.json
#   4081293080fe716d471a2d770fc29cec5fd8b3508f0212a310726cba9af748bf  deck inkling-apu-pool64-kvint8.json
#   7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5  /etc/systemd/system/loom-serve-apu.service
#   f874e066d64ee873667e8dc1fdca775374f6f4be9fb66b24272d15d1c9b9a136  /etc/systemd/system/loom-pool-guard-apu.service
#   units active/active; /v1/status: [('inkling-apu-pool64-d3-rebased', 'ready')]; dmesg fault lines 15
#   package files identical between the two packages except program/llm.loom (read back per file)
SHA_A = "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"   # scale_out, CURRENT PRODUCTION
SHA_B = "5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59"   # old int8, former production
STORAGE = "8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce"
DECK_A = "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json"
DECK_A_SHA = "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07"
DECK_B = "/home/austinsr/loom-decks/inkling-apu-pool64-kvint8.json"
DECK_B_SHA = "4081293080fe716d471a2d770fc29cec5fd8b3508f0212a310726cba9af748bf"
UNIT_NOW = "7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5"
GUARD_SHA = "f874e066d64ee873667e8dc1fdca775374f6f4be9fb66b24272d15d1c9b9a136"
MODEL_JSON = "9d53380e47f2d26cb11efdd03064a9111531c74c5536b3b95edb2492d7211411"
LLM_CONFIG = "26279f6d51a7053cdcea6a8a98baf061cd05b8e14a2a9b180e591e237e626077"
HEAD_W = "746132fc59c158cd5d6b43a57275b023280675d97c1c477e1ec3b41ed7f66ded"
WEIGHTS = "9f1aa250572ffb5dd047e0d3b3209d008c2c85d2aec9f9fc394f758b2fb215e0"
TOKENIZER = "440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be"
CONTROL = "ce2133116d7b9d18f9af5e620522cc310ab327d316a59e88ba1639935b3d9ebd"
PREPARE = "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb"
SERVICE = "5dcd083b26d98f39b3215f9f47b9acfaa08e62df406718cdb92aa0684323f7db"

ORDER = ["B", "A"]          # the field cmd_pair actually reads is top-level arms_order;
                            # measurement.pairing.arms_order is what request_manifest /
                            # order_source / cmd_abort_test read. BOTH are set.


def pkg_files(prog_sha):
    return {
        "model.json": MODEL_JSON,
        "llm_config.json": LLM_CONFIG,
        "head_weights.loom": HEAD_W,
        "weights.loom": WEIGHTS,
        "tokenizer.json": TOKENIZER,
        "program/llm.loom": prog_sha,
        "program/storage.loom": STORAGE,
        "program/control.loom": CONTROL,
        "program/prepare.loom": PREPARE,
        "program/service.loom": SERVICE,
    }


def main():
    with open(W2_PLAN) as fh:
        p = json.load(fh)

    p["window"] = "kvint8so-rev-20261218"
    p["plan_version"] = "prereg-v1-rev"
    p["status"] = ("pre-registered (probe-only B pending); measurement pending — "
                   "reversed-order counterbalance of kvint8so-20261218")
    p["amendments"] = []
    p["card_action"] = ("card window on strix-play: probe-only serve of arm B, then 8 adjacent "
                        "pairs B-then-A at 127K single-row, then restore production (arm A)")
    p["date"] = "2026-12-18"
    p["lineage"] = {
        "replaces": None,
        "supersedes": None,
        "follows": ("work/window2 (kvint8so-20261218: A=old int8 5ade575f vs B=scale_out 7f5aefe6, "
                    "A-then-B, CONFIRMED +8.032% 16/16) and work/window3 (kvint8p1-20261218: "
                    "NULL, production stays 7f5aefe6). This window repeats the window2 comparison "
                    "with the arm mapping swapped (A=production 7f5aefe6, B=old 5ade575f) AND the "
                    "service order reversed (B served and rounded first, then A): the cheapest "
                    "falsifier of an order/thermal bias in every window measured so far, in which "
                    "every pair was A-then-B."),
    }
    p["prediction"] = {
        "statement": ("Direction check (counterbalance), not a new performance claim. Window2 measured "
                      "A=old int8 5ade575f served first vs B=scale_out 7f5aefe6 served second, 16/16 "
                      "positive, +8.032% at 127K single-row; every pair in every window so far was "
                      "A-then-B. This window serves B (old 5ade575f) then rounds B, then A (new "
                      "7f5aefe6) then rounds A, same 127K prompt, 8 adjacent pairs. Expected analyzer "
                      "gain 1-B/A NEGATIVE if scale_out is intrinsically faster (A=new 7f ~21.4 ms/tok "
                      "vs B=old 5ade ~23.4 ms/tok => expected ratio B/A ~1.08-1.09, i.e. analyzer gain "
                      "~ -8%, sign_pos 0/8). Pre-registered counterbalance acceptance: the scale_out "
                      "improvement is REAL if median(A_ms) * 1.04 < median(B_ms) (new at least 4% "
                      "faster than old) AND at least 7 of 8 pairs have A_ms < B_ms."),
        "falsifier": ("ratio median(B)/median(A) < 1.04 OR <= 4/8 pairs with A_ms < B_ms => order/"
                      "thermal bias suspected: window2's +8.032% cannot be attributed to scale_out "
                      "alone. Record the exact pair table either way."),
        "verdict_rule": ("records/REVERSAL-STATS.json (reversal_stats.py, committed): verdict REAL if "
                         "median(B_ms)/median(A_ms) > 1.04 AND a_wins (pairs with A_ms < B_ms) >= 7; "
                         "else ORDER-SUSPECT. The analyzer's own prereg verdict is NOT this window's "
                         "acceptance criterion (see statistic.direction_check_note)."),
        "order_source_rule": ("EXPLICIT reversed order by design (counterbalance of window2), set in "
                              "plan arms_order.order and measurement.pairing.arms_order.order — the "
                              "field cmd_pair reads is the TOP-LEVEL arms_order dict. Not a hash draw: "
                              "the window2 hash rule sha256(window|A|B) (0->A first, 1->B first) is "
                              "recomputed by driver.py --order-source and recorded for completeness; "
                              "for this window name it independently yields B-first (first hex digit "
                              "3, odd)."),
        "band_pct": [-15.0, 50.0],
        "band_anchors": [
            {"anchor": "B/A ~1.08-1.09 expected (analyzer gain ~ -8%)", "class": "prediction",
             "source": "window2 records: A(5ade) median 23.369, B(7f5a) median 21.482 ms/tok"},
            {"anchor": "4% minimum (median(B)/median(A) > 1.04) + 7/8 pairs", "class": "pre-registered counterbalance acceptance",
             "source": "this plan, pre-registered before any measured round"},
            {"anchor": "2.5% measured noise floor", "class": "anchor",
             "source": "lean-kernel AGENTS trap 21"},
        ],
        "derivation": {"note": ("if the +8% were an order/thermal artifact of A-then-B, reversing the "
                                "order should erase or invert it; a REAL verdict here means the "
                                "direction survived reversal, an ORDER-SUSPECT verdict means window2's "
                                "gain is not attributable to the program change")},
    }

    # ---- arms: A = current production scale_out 7f5aefe6; B = old int8 5ade575f
    p["arms"] = {
        "A": {
            "label": "A",
            "role": "control = CURRENT LIVE PRODUCTION scale_out int8 7f5aefe6 (served SECOND this window)",
            "model": "inkling-apu-pool64-d3-rebased",
            "model_id": "inkling-apu-pool64-d3-rebased",
            "deck": DECK_A,
            "deck_path": DECK_A,
            "deck_sha256": DECK_A_SHA,
            "package": "models/Inkling-attnv2-pool64",
            "package_dir": "/home/austinsr/models/Inkling-attnv2-pool64",
            "program": "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom",
            "box_program": "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom",
            "program_sha256": SHA_A,
            "program_repo": "tools/c2/kvint8-apu-port-20261217/out/llm.int8so.loom (deployed to production 2026-12-18; ledger row 25)",
            "program_bytes": 8077502,
            "model_json_sha256": MODEL_JSON,
            "tokenizer_sha256": TOKENIZER,
            "storage_sha256": STORAGE,
            "control_sha256": CONTROL,
            "memory_bytes": "64gib",
            "served_arguments": {
                "pool_backing": "elastic",
                "parameter_idle_ms": "0",
                "memory_bytes": "64gib",
                "completion_spin_ns": "max",
                "device_profiling_flag_present": False,
            },
            "artifacts": {
                "provider": "directory",
                "root": "/home/austinsr/models/Inkling-attnv2-pool64",
                "verified": ("2026-12-18 read-only ssh sha256sum before this window (this task); "
                             "production restored and verified here after window3 closeout "
                             "(work/window3/REPORT.md)"),
                "files": pkg_files(SHA_A),
            },
            "provenance": [
                {"doc": "strix-play read-only sha256sum 2026-12-18 (this task)",
                 "quote": "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom"},
                {"doc": "work/window3/REPORT.md closeout + lean-kernel docs/34 ledger row 25",
                 "quote": "production remains 7f5aefe6 (scale_out int8, window2 CONFIRMED +8.032%); verify-live PASS 7f5aefe6f9d1, probe 391"},
            ],
            "sha_source": "live production read-back on strix-play 2026-12-18 (read-only sha256sum, this task)",
        },
        "B": {
            "label": "B",
            "role": "treatment-reversal = OLD deployed int8 5ade575f (former production; served FIRST this window)",
            "status": "STAGED (package on box since window1; read back 2026-12-18)",
            "parametrised": False,
            "model": "inkling-apu-pool64-kvint8",
            "model_id": "inkling-apu-pool64-kvint8",
            "deck": DECK_B,
            "deck_path": DECK_B,
            "deck_sha256": DECK_B_SHA,
            "package": "models/Inkling-attnv2-pool64-kvint8",
            "package_dir": "/home/austinsr/models/Inkling-attnv2-pool64-kvint8",
            "program": "/home/austinsr/models/Inkling-attnv2-pool64-kvint8/program/llm.loom",
            "box_program": "/home/austinsr/models/Inkling-attnv2-pool64-kvint8/program/llm.loom",
            "program_sha256": SHA_B,
            "program_repo": "tools/c2/kvint8-apu-port-20261217/out/llm.int8.loom (deployed 2026-12-18 08:11 UTC; ledger row 24; superseded in production by row 25)",
            "program_bytes": 8073742,
            "model_json_sha256": MODEL_JSON,
            "tokenizer_sha256": TOKENIZER,
            "storage_sha256": STORAGE,
            "control_sha256": CONTROL,
            "memory_bytes": "64gib",
            "served_arguments": {
                "pool_backing": "elastic",
                "parameter_idle_ms": "0",
                "memory_bytes": "64gib",
                "completion_spin_ns": "max",
                "device_profiling_flag_present": False,
            },
            "artifacts": {
                "provider": "directory",
                "root": "/home/austinsr/models/Inkling-attnv2-pool64-kvint8",
                "verified": ("2026-12-18 read-only ssh sha256sum before this window (this task); "
                             "probe-only serve of this exact package is re-verified in THIS window "
                             "before pre-registration (records/serve-correctness-B-5ade575f*.json); "
                             "window1 (kvint8apu-20261218) served the same package 16 pairs"),
                "files": pkg_files(SHA_B),
            },
            "provenance": [
                {"doc": "strix-play read-only sha256sum 2026-12-18 (this task)",
                 "quote": "5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59  /home/austinsr/models/Inkling-attnv2-pool64-kvint8/program/llm.loom"},
                {"doc": "work/window/plan.json arms.B (window1 kvint8apu-20261218)",
                 "quote": "deck inkling-apu-pool64-kvint8.json sha 4081293080fe... program 5ade575f... CONFIRMED +8.084% vs fp8 bad80905, 16/16"},
            ],
            "sha_source": "live read-back on strix-play 2026-12-18 (read-only sha256sum, this task) + window1 plan pin",
        },
    }

    # ---- order: BOTH fields the driver reads, set to the explicit reversed order
    order_block = {
        "drawn_utc": _now(),
        "drawn_before_any_request": True,
        "source": ("EXPLICIT reversed order by design — counterbalance of window2 (every pair in "
                   "every window so far was A-then-B). NOT a hash draw; the window2 hash rule is "
                   "recomputed by driver.py --order-source and recorded: sha256('kvint8so-rev-"
                   "20261218|A|B') = 34cc27d3b573af47... first hex digit 3 (odd) -> that rule also "
                   "yields B-first for this window name."),
        "order": ORDER,
        "alternate_every": "pair (strict B-then-A adjacency within each pair; no arm block longer than one round)",
        "script_prohibited": "no date%2, no first-seen order, no hash of the current time",
        "field_note": ("driver.py cmd_pair iterates the TOP-LEVEL plan['arms_order']['order'] when it "
                       "is a dict (driver.py:1141); measurement.pairing.arms_order.order is what "
                       "request_manifest/order_source/cmd_abort_test read. Both carry ['B','A']."),
    }
    p["arms_order"] = dict(order_block)
    p["measurement"]["pairing"]["arms_order"] = dict(order_block)
    p["measurement"]["pairing"]["rule"] = (
        "a pair is (round B_i, round A_i) written by ONE pair transaction at the same pair_index "
        "(REVERSED vs window2: B is served, warmed and rounded first, then A); only pairs whose both "
        "sides are valid enter the statistic (s52: 2026-12-12 21:24). A round invalid on the arm "
        "whose serve failed tears the pair; it is recorded and never silently dropped (G2 lists "
        "orphan indices with the reason). NOTE: cmd_pair's pair_abort record fires only on arm-A "
        "round failure (driver.py:1152); with the reversed order an invalid B round is recorded "
        "invalid and leaves the index an orphan, which G2 catches — the fail-closed path is the "
        "analyzer, not the pair loop.")

    # ---- series: same prompt, same validity rules, 8 pairs
    s1 = p["measurement"]["series"]["S1"]
    s1["role"] = "decision (reversed-order counterbalance)"
    s1["shape"] = ("single-row 127K decode (385,000 chars -> 139,761 tokens, max_tokens 256): warm "
                   "prefix then measured decode; A=production scale_out 7f5aefe6 vs B=old int8 "
                   "5ade575f, 8 adjacent pairs, B served and rounded FIRST then A (reversed vs window2)")
    s1["pairs_required"] = 8
    s1["pairs_max"] = 8
    s1["phase1_pairs"] = 4
    s1["collect_max_minutes"] = 60
    s1["gate"] = ("counterbalance acceptance (pre-registered): REAL if median(B)/median(A) > 1.04 and "
                  "a_wins >= 7/8; else ORDER-SUSPECT; exact pair table recorded either way "
                  "(records/REVERSAL-STATS.json)")
    p["measurement"]["series"] = {"S1": s1}
    p["measurement"]["schedule"] = ("one stage of 8 pairs (MASTER-PLAN G8: stages of at most 8 pairs, "
                                    "each ending in a committed JSONL + restore point); run.sh --pairs 8")
    p["measurement"]["budget_minutes_total"] = 60
    p["measurement"]["requests_max_estimate"] = 40
    p["measurement_total_requests"] = {
        "S1": 32, "S2": 0, "S3": 0, "quality": 0, "probe_only_B": 1, "restore_probes": 2,
        "total": 35,
        "note": ("8 pairs x 2 arms x 2 rounds (warm+measured) = 32 requests; +1 probe-only serve of B "
                 "(its internal completion probe) + restore verify probes; no quality battery in this "
                 "window (same as window2/window3)"),
    }

    # ---- gates: keep window2's set; G4 text updated to this window's production pin
    p["gates"]["G4_RESTORE"] = (
        "restore: a rec=restore + rec=verify-live pair exists after the last measured round of the "
        "window, reading back program sha 7f5aefe6... (CURRENT PRODUCTION, = arm A) through the "
        "production deck inkling-apu-pool64-d3-rebased.json, /v1/models listing "
        "inkling-apu-pool64-d3-rebased, one real completion (17 x 23 -> 391), both units active, "
        "dmesg fault-line count <= the captured baseline; the EXIT trap produces the same evidence "
        "on every exit path. Because arm A IS production, the driver's final rollback (which "
        "restores arms.A) restores production by construction.")
    p["gates"]["G6_SERVE_CORRECTNESS"] = (
        "a PASSING serve-correctness record exists for EVERY sha the window serves (windowlib/"
        "verify_pre_registration.py contract C0). In this window: B=5ade575f is probe-only served "
        "BEFORE pre-registration (records/serve-correctness-B-5ade575f*.json); A=7f5aefe6 is the "
        "live production deck and gets a fresh probe on the first pair-1 serve-A swap "
        "(records/serve-correctness-A-7f5aefe6*.json); historical records: window2 "
        "serve-correctness-A-5ade575f / serve-correctness-B-7f5aefe6, window3 "
        "serve-correctness-A-7f5aefe6.")

    # ---- falsifiers: window2's a-f plus the two counterbalance falsifiers
    p["falsifiers"] = dict(p.get("falsifiers") or {})
    p["falsifiers"]["g_order_bias"] = (
        "COUNTERBALANCE falsifier (this window's reason to exist): median(B_ms)/median(A_ms) < 1.04 "
        "OR <= 4/8 pairs with A_ms < B_ms => order/thermal bias suspected — window2's +8.032% is not "
        "attributable to scale_out alone; record the exact pair table and the verdict "
        "ORDER-SUSPECT")
    p["falsifiers"]["h_direction"] = (
        "if the analyzer gain 1-B/A is NOT negative (B does not lose to A at the reversed order), "
        "the reversal did not reverse what window2 measured — re-check pairing/G1/arm identity "
        "before any interpretation")
    if isinstance(p["falsifiers"].get("a_null"), str):
        p["falsifiers"]["a_null"] = {"rule": p["falsifiers"]["a_null"]}
    p["falsifiers"]["a_null"]["note"] = ("in this window the analyzer's NULL/NO-SIGN verdicts are NOT "
                                         "the acceptance criterion; see statistic."
                                         "direction_check_note and prediction.verdict_rule")

    # ---- statistic: keep, add the direction-check note
    st = p["statistic"]
    st["direction_check_note"] = (
        "DIRECTION CHECK: analyze.py is the byte-identical s52 analyzer (sha e8dfc412...) and its "
        "prereg verdict assumes A=control-slower, B=treatment-faster. This window swaps the arm "
        "mapping (A=production 7f5aefe6, the FASTER program; B=old 5ade575f), so the expected "
        "analyzer output is gain ~ -8%, sign_pos 0/8, VERDICT NO-SIGN — the expected signature of a "
        "successful reversal, NOT a failure. The window's acceptance criterion is the pre-registered "
        "counterbalance rule computed by reversal_stats.py into records/REVERSAL-STATS.json: REAL if "
        "median(B_ms)/median(A_ms) > 1.04 AND a_wins >= 7, else ORDER-SUSPECT. The gates G1/G2/G4 "
        "and the bar (0.01) are unchanged from window2.")

    # ---- frozen: record the CURRENT unit shas (the file moved with window3's restore renders)
    p["frozen"]["live_unit"] = {
        "path": "/etc/systemd/system/loom-serve-apu.service",
        "pinned_utc": "2026-12-18T12:10:00Z",
        "pinned_once": True,
        "frozen_by": "this task (read-only ssh before pre-registration)",
        "verified_by": "driver.py preflight (read-only)",
        "note": ("the unit file legitimately moves whenever serve_deck.sh re-renders it (window2's "
                 "restore, window3's restore, window3's deploy each left a different render). The "
                 "driver accepts the set below (_frozen_unit_shas: sha256/pinned/current keys); "
                 "history: 11b75094... (controller v1) -> 99c5e674... (window2 controller pin) -> "
                 "d0f8e82b... (window2-era capture) -> 7f0f25a9... (window3 closeout render, read "
                 "back 2026-12-18 by this task). A production render is a fixed point of the "
                 "serve_deck.sh rewrite, so the final rollback should land back on 7f0f25a9...; "
                 "anything else fails closed."),
        "current": UNIT_NOW,
        "current_captured_utc": "2026-12-18T12:10:00Z",
        "current_source": "read-only ssh sha256sum /etc/systemd/system/loom-serve-apu.service (this task)",
        "pinned": "99c5e6743d39660a7e8a9626c7379e06e3962165cfcb611fae25dfe694e1a8ec",
        "pinned_note": "window2's controller pin, kept for history",
        "guard_sha256": GUARD_SHA,
    }
    p["frozen"]["live_status"] = {
        "url": "http://127.0.0.1:8402/v1/status",
        "captured_utc": "2026-12-18T12:10:00Z",
        "model_id": "inkling-apu-pool64-d3-rebased",
        "registration": "ready",
        "frozen_by": "this task (read-only, before pre-registration)",
        "note": ("read back 2026-12-18: exactly one model listed, "
                 "inkling-apu-pool64-d3-rebased, registration ready, dmesg fault lines 15 "
                 "(= window2/window3 baseline)"),
    }

    # ---- budget / assignment / stop-condition text for an 8-pair window
    p["budget"] = {
        "max_wallclock_hours": 4,
        "estimate_hours": {"probe_only_B": 0.15, "S1_pairs_8": 0.75, "serves_and_restores": 0.1,
                           "total": 1.0},
        "estimate_source": ("window2/window3 measured cadence: ~2.6 min/pair (serve 16-20 s x2 + "
                            "cold warm round ~100 s x2 + measured ~7 s x2 + gap 10 s); 8 pairs ~21-35 "
                            "min; probe-only B ~36 s serve + restore (window3 probe log)"),
        "note": ("measured per-pair wall time is recorded in every round record (wall_s), so a wrong "
                 "estimate is visible in the records"),
        "max_requests": 128,
        "estimate_requests": 35,
        "per_request_timeout_seconds": 900,
        "abort_test_max_minutes": 12,
    }
    p["assignment"] = {
        "schema": "assignment/1",
        "rule": ("every acceptance criterion names the artifact that carries its claim; nothing is "
                 "satisfied by prose alone"),
        "criteria": {
            "eight-valid-pairs": {
                "answer": "records/GATE.txt G2: 8 complete valid pairs, 0 orphans",
                "produced_by": "python3 analyze.py --records records/records.jsonl --plan plan.json",
                "record": "records/GATE.txt",
            },
            "sixteen-valid-measured-rounds": {
                "answer": "records/GATE.txt G1: 16 round records (8 A + 8 B), every program_sha256 "
                          "read-back equals the arm pin (A 7f5aefe6..., B 5ade575f...), 0 rounds "
                          "predate the precommit anchor",
                "produced_by": "same", "record": "records/GATE.txt + records/plan_commit.json",
            },
            "gates": {
                "answer": "G1_SHA / G2_PAIRING / G4_RESTORE PASS (G3 passes on absence as in window2/3)",
                "produced_by": "same", "record": "records/GATE.txt",
            },
            "restore": {
                "answer": "final rollback + verify-live: program 7f5aefe6..., deck 6db07d0a..., probe "
                          "391, units active, dmesg <= baseline 15",
                "produced_by": "python3 driver.py rollback && python3 driver.py restore-check",
                "record": "records/records.jsonl (rec=restore / rec=verify-live)",
            },
            "reversal-verdict": {
                "answer": "REAL or ORDER-SUSPECT with the exact pair table",
                "produced_by": "python3 reversal_stats.py",
                "record": "records/REVERSAL-STATS.json",
            },
        },
    }
    sc = p.get("stop_conditions") or {}
    if isinstance(sc.get("abort_test"), dict):
        sc["abort_test"]["phases"] = ["init", "capture", "serve B (the arm this window serves FIRST)",
                                      "abort before any measured round", "restore A (= production)",
                                      "verify", "analyze"]
    p["stop_conditions"] = sc

    # ---- references / reuse / copied_records: keep, append this window's
    refs = p.get("references") or {}
    refs["reference_windows"] = (refs.get("reference_windows") or []) + [
        {"window": "tools/c2/kvint8-apu-port-20261217/work/window2",
         "use": ("the window being counterbalanced: A=5ade575f vs B=7f5aefe6, A-then-B, CONFIRMED "
                 "+8.032% 16/16; its scripts are this window's byte-copies")},
        {"window": "tools/c2/kvint8-apu-port-20261217/work/window3",
         "use": "the closeout that left production at 7f5aefe6; its probe log is the cadence reference"},
    ]
    p["references"] = refs
    reuse = p.get("reuse") or {}
    reuse["invented"] = dict(reuse.get("invented") or {})
    reuse["invented"]["reversal_stats.py"] = {
        "from": "INVENTED for this window (task step 4)",
        "adaptation": ("computes records/REVERSAL-STATS.json from records.jsonl using analyze.py's own "
                       "round_valid/build_pairs/round_value (same pair set as GATE.txt): per-pair "
                       "A_ms/B_ms, medians, median ratio B/A, median gain 1-B/A, sign counts, exact "
                       "one-sided binomial p for A<B (math.comb), pre-registered verdict REAL / "
                       "ORDER-SUSPECT"),
    }
    p["reuse"] = reuse
    cr = p.get("copied_records") or {}
    cr["prompts/k127.json"] = {"source": "work/window2/prompts/k127.json (byte-copy; itself the "
                                     "apu192k-20261203 prompt_for(385000) text)",
                               "sha256": s1["prompts_sha256"], "classification": "copied byte-for-byte"}
    p["copied_records"] = cr

    # ---- determinism policy text: arm swap noted
    dp = p.get("determinism_policy") or {}
    dp["reason"] = ("this window serves both arms unmodified through their own registered decks; the "
                    "two packages differ in EXACTLY ONE file (program/llm.loom: 7f5aefe6 vs "
                    "5ade575f — verified per-file read-back 2026-12-18, storage.loom identical "
                    "8d386b65 in both), which is a stronger form of the window2 condition. "
                    "Rep 1 of any same-prompt round is prefix-cache-cold and the measured round is "
                    "warm; identical bytes across arms would prove output determinism, divergence is "
                    "reported per rep.")
    p["determinism_policy"] = dp

    p["written_utc"] = _now()
    p["created_utc"] = _now()
    p["authored_before_any_request_in_this_window"] = True

    with open(OUT, "w") as fh:
        json.dump(p, fh, indent=1, sort_keys=False)
        fh.write("\n")
    print("wrote %s (%d bytes)" % (OUT, os.path.getsize(OUT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())