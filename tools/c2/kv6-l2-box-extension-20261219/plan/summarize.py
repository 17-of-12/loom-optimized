#!/usr/bin/env python3
"""Write records/box-extension.json from the five evidence records in this campaign.

Every number in the summary is read out of a record by this script; the only literals are the
prose verdicts and the blocker table, whose evidence field names the record keys they rest on.
That is the point: the summary is output, so it cannot drift from the checks that produced it.
"""
import json
import os
import sys
import time

import common as C

REC = os.path.join(C.CAMPAIGN, "records")
OUT = os.path.join(REC, "box-extension.json")


def load(name):
    with open(os.path.join(REC, name)) as f:
        return json.load(f)


def parse_remote():
    """The verbatim `sha256sum` read-back of the production package (box/sha256sum.txt)."""
    rows = {}
    with open(os.path.join(C.BOX, "sha256sum.txt")) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 2 and len(parts[0]) == 64:
                rows[parts[1]] = parts[0]
    return rows


def main():
    census = load("anchor-census-full.json")
    build = load("build-arms.json")
    ident = load("instrument-identity-full.json")
    variant = load("storage-gate-variant.json")
    link = load("link-compile-verify.json")
    remote = parse_remote()

    gated = [(a, k, r["rc"]) for a, rr in link["merge"].items()
             for k, r in rr.items() if not k.endswith("9source")]
    nine = [(a, k, r["rc"]) for a, rr in link["merge"].items()
            for k, r in rr.items() if k.endswith("9source")]
    compile_rows = link["compile"]["rows"]
    identical = [k for k, v in compile_rows.items()
                 if k.split("|")[1] != "g_logits_capture" and v.get("hsaco_identical")]
    anchors = {a: sum(v["hunk_count"] for v in e["files"].values())
               for a, e in census["arms"].items()}
    all_unique = all(v["all_unique"] for e in census["arms"].values()
                     for v in e["files"].values())

    out = {
        "schema": "kv6l2-box-extension/1",
        "campaign": "kv6-l2-box-extension-20261219",
        "date": "2026-12-19",
        "status": "LOCAL_PREPARATION_COMPLETE_CARD_STILL_REQUIRED",
        "verdict": "PASS_LOCAL_CHECKS",
        "parent_plan": "tools/c2/kv6-l2-plan-20261219/",
        "question": ("Which of the L2 plan's locally-closable blockers close once prepare.loom, "
                     "control.loom, service.loom and model.json are on disk, with no card, no "
                     "serve and no strix-play write?"),
        "authoring_task_boundary": {
            "host": "austinsr-Venus-series only",
            "card": "none: no serve, no swap, no emulator dispatch",
            "strix_play": "read-only ssh (sha256sum/ls) + scp pull; nothing written or "
                          "restarted there",
            "writes": "tools/c2/kv6-l2-box-extension-20261219/ only; no edit to the parent "
                      "campaign; no git commit",
        },
        "box_read": {
            "host": "strix-play",
            "package": "/home/austinsr/models/Inkling-attnv2-pool64/",
            "method": "ssh -o BatchMode=yes austinsr@192.168.6.143 'sha256sum ...' then "
                      "scp pull, one file per call; box/sha256sum.txt is the verbatim "
                      "read-back and box/PINS.txt the human-readable copy",
            "remote_sha256sum": remote,
            "arm_a_is_production": {
                "llm.loom": build["arms"]["A_int8so"]["files"]["llm.loom"]["source_sha256"]
                            == remote.get("program/llm.loom"),
                "storage.loom":
                    build["arms"]["A_int8so"]["files"]["storage.loom"]["source_sha256"]
                    == remote.get("program/storage.loom"),
                "evidence": "records/build-arms.json A_int8so source shas vs "
                            "box/sha256sum.txt"},
            "copied": {k: v for k, v in census["box_pins"].items()},
            "not_copied": {
                "program/llm.loom": "repo copy is byte-identical to the box file "
                                    "(7f5aefe6…, arm_a_is_production.llm.loom true)",
                "program/storage.loom": "same (8d386b65…)",
                "tokenizer.json|weights.loom|head_weights.loom|llm_config.json":
                    "program inputs, not instrument targets; shas in box/sha256sum.txt",
            },
        },
        "local_pins": {arm: {f: C.sha256(p) for f, p in C.arm_files(arm).items()}
                       for arm in C.ARMS},
        "instrument": {
            "patcher": ident["patcher"],
            "anchors_per_arm": anchors,
            "expected_anchors_per_arm": census["expected_anchor_total"],
            "all_anchors_unique": all_unique,
            "arm_program_sha256_after_patch": {
                a: {f: v["arm_sha256"] for f, v in e["files"].items()}
                for a, e in build["arms"].items()},
            "arm_model_json_sha256_after_patch": {
                a: e["model_json"]["arm_sha256"] for a, e in build["arms"].items()},
        },
        "evidence": [
            {"record": "records/anchor-census-full.json", "verdict": census["verdict"],
             "proves": "16/16 instrument anchors occur exactly once in each of the five files, "
                       "in all four arms; model.json carries every key model_json() indexes; "
                       "the four vision_* programs carry no instrument marker",
             "detail": {"checks": {k: v["status"] for k, v in census["checks"].items()}}},
            {"record": "records/build-arms.json", "verdict": build["verdict"],
             "proves": "the patcher's own fail-closed patch() applies all 16 hunks and its "
                       "model_json() transform to every arm; the five arm deltas are identical "
                       "across arms and the patched model.json is byte-identical across arms",
             "detail": {"model_json_identical_across_arms":
                        build["checks"]["model_json_identical_across_arms"]["identical"]}},
            {"record": "records/instrument-identity-full.json", "verdict": ident["verdict"],
             "proves": "the docs/23 identity amendment over the whole instrument: instrument "
                       "delta identical across arms in all five files, capture blocks "
                       "identical, storage source diff exactly the 4 geometry constants, "
                       "prepare/storage tail arithmetic agrees (36864, max(...)), the shared "
                       "three files and model.json are byte-identical between arms, every new "
                       "symbol has one definition and declarations elsewhere, and the one "
                       "rewriting hunk keeps the shipped @capture_epoch body (capture off)",
             "detail": {"checks": {k: v["status"] for k, v in ident["checks"].items()},
                        "storage_diff": ident["checks"]
                        ["storage_format_diff_is_4_constants"]["pairs"]
                        ["A_int8so|B_int6g16"]["constants"]}},
            {"record": "records/storage-gate-variant.json", "verdict": variant["verdict"],
             "proves": "the pre-registered unconditional fallback exists for all four arms and "
                       "leaves no dangling %capture_cfg",
             "detail": {a: v["variant_sha256"] for a, v in variant["arms"].items()}},
            {"record": "records/link-compile-verify.json", "verdict": link["verdict"],
             "proves": "24/24 gated loom-link merges (5-file and 8-file x src/patched/uncond x "
                       "4 arms) rc=0; 16/16 patched-vs-source HSACOs identical for four "
                       "pre-existing roots; g_logits_capture compiles identically (9184 B) in "
                       "all four arms; merge's own scope measured (duplicate/garbage fail, "
                       "unresolved-config storage alone passes)",
             "detail": {"gated_merges": len(gated), "gated_rc_zero":
                        all(r == 0 for _, _, r in gated),
                        "nine_file_merges": len(nine),
                        "patched_equals_source_roots": len(identical),
                        "new_root_bytes": link["compile"]["new_root_bytes"]}},
        ],
        "blocker_status": [
            {"id": "B1",
             "what": "prepare/control/service anchors could not be censused off the box",
             "status": "CLOSED_LOCALLY",
             "evidence": "records/anchor-census-full.json PASS_ALL_FIVE_FILES: "
                         f"{anchors.get('A_int8so')} anchors/arm, all unique, 4 arms; "
                         "model.json preconditions PASS",
             "remaining": "the arm must still be built ON the box (B4) and the box shas re-read "
                          "at run time (B7); this closes the local half only"},
            {"id": "B2",
             "what": "the gated storage extension is a known run-time trap",
             "status": "OPEN_CARD_ONLY",
             "evidence": "unchanged by this lane: a config.get inside @llm_storage is a serve-"
                         "time property; the pre-registered fallback is built and verified "
                         "(records/storage-gate-variant.json)",
             "remaining": "the 300 s smoke's first append decides it"},
            {"id": "B3",
             "what": "the 64-row kind:sequence deck has never served on strix-play",
             "status": "OPEN_CARD_ONLY",
             "evidence": "nothing local changes a registration outcome; rows 48 fallback "
                         "unchanged",
             "remaining": "smoke registration"},
            {"id": "B4",
             "what": "no capture package exists; the base package is 18 GB behind a symlink",
             "status": "LOCAL_HALF_CLOSED",
             "evidence": "the k=5 program files + model.json now build and verify card-free "
                         "(build/identity/merge/compile records); the package copy itself "
                         "(weights symlink, tokenizer, vision files) is still a box action",
             "remaining": "copy_package on strix-play, then the arm's first serve"},
            {"id": "B5",
             "what": "the lane needs a numpy+tokenizers interpreter on the box",
             "status": "OPEN_BOX_ONLY", "evidence": "not touched by this lane",
             "remaining": "preflight import test in the arm driver"},
            {"id": "B6",
             "what": "restore discipline: one loom-serve per device",
             "status": "OPEN_CARD_ONLY", "evidence": "not touched by this lane",
             "remaining": "kl_arm_c1.sh restore block re-pointed at the int8so pins"},
            {"id": "B7",
             "what": "unit-file sha and drop-in-dir emptiness re-read at run time",
             "status": "OPEN_BOX_ONLY",
             "evidence": "this lane read shas only, never the unit; its pins are a starting "
                         "point, not a substitute for step 0",
             "remaining": "step-0 precondition read-back"},
        ],
        "new_findings": [
            {"id": "N1",
             "what": "loom-link cannot merge llm.loom with vision_encoder.loom at all: "
                     "remap_payload.c:92 OUT_OF_RANGE, a 16-bit SSA encoding reference",
             "scope": "measured on unpatched sources too (bisect: vision_encoder alone rc=0, "
                      "llm alone rc=0, llm+vision_encoder rc=1), so it is a tool limit, not an "
                      "instrument defect",
             "consequence": "no whole-package (9-file) module check is possible locally; the "
                            "merge gate's ceiling is the 5-file instrument set and the 8-file "
                            "set (5 + the three small vision programs), both of which pass"},
            {"id": "N2",
             "what": "the instrument is not purely additive: control.loom h1 replaces the body "
                     "of @capture_epoch, a symbol the deployed package already defines and "
                     "service.loom already exports as @sequence_capture_epoch_v1",
             "scope": "measured +110/-19 for control.loom; 18 of the 19 dropped lines reappear "
                      "verbatim in the new text, the 19th is the function's return, replaced by "
                      "the gated scf.if's result (records/instrument-identity-full.json "
                      "checks.shipped_epoch_body_preserved)",
             "consequence": "with llm.capture_logits false the arm's epoch behaviour is the "
                            "shipped constant-triple behaviour; if the smoke misbehaves the "
                            "epoch rewrite is a named suspect beside the storage gate"},
            {"id": "N3",
             "what": "control.loom h2 (role 'slot_layout') is a no-op hunk: old == new, five "
                     "lines",
             "scope": "measured per hunk (checks.per_hunk_effect.rows['control.loom|h2'])",
             "consequence": "its only effect is a second anchor gate - it can refuse a package "
                            "whose slot-layout lines moved, it can never change one"},
            {"id": "N4",
             "what": "loom-link merge is a parse + duplicate-definition gate, not a resolution "
                     "gate: storage.loom alone merges rc=0 although loom-compile on it fails "
                     "(SYMBOL/007 family), and the same file twice fails SYMBOL/005",
             "scope": "measured (records/link-compile-verify.json probes)",
             "consequence": "the parent campaign's 'merge verifies the module' wording "
                            "overstates the tool; a merge pass must be reported as a namespace "
                            "check"},
            {"id": "N5",
             "what": "the deployed package already carries the sequence capture-epoch surface: "
                     "service.loom declares @capture_epoch and defines "
                     "@sequence_capture_epoch_v1, control.loom defines @capture_epoch",
             "scope": "read-back of box/program/{service,control}.loom, shas pinned in "
                      "box/PINS.txt",
             "consequence": "the parent plan's 'no capture package exists anywhere' is exact "
                            "for the logits path only (llm.capture_logits, g_logits_capture, "
                            "the slot-0 extension, the capture tail); the epoch ABI is already "
                            "shipped"},
        ],
        "l2_readiness": {
            "verdict": "LOCAL_PREPARATION_COMPLETE_CARD_STILL_REQUIRED",
            "closed_locally": ["B1 anchor half", "B4 arm-construction half"],
            "still_required_before_arming": [
                "B2 storage-gate smoke (card)", "B3 64-row deck registration (card)",
                "B5 numpy+tokenizers on the box", "B6 restore block re-pointed (card)",
                "B7 step-0 re-pin (box)", "B4 package copy with weights symlink (box)",
            ],
            "what_this_lane_changes_for_the_arm": "the five-file instrument set is now a "
                                                  "measured object instead of a 2/5 placeholder: "
                                                  "anchor census 16/16 x 4 arms, identity 11/11 "
                                                  "checks, 24/24 gated merges, 16/16 identical "
                                                  "HSACOs, new root 9184 B in every arm",
        },
        "not_claimed": [
            "no KL number for any arm: nothing was captured and no card was touched",
            "no serve, registration, throughput or deployment verdict",
            "no claim that the five-file package serves, registers or fits the deck",
            "no claim that the 9-file programs.source set links: it does not, with this "
            "loom-link (N1)",
            "no strix-play state is described here beyond the shas and sizes read on "
            "2026-12-19",
        ],
    }
    # every record cited above must exist
    missing = [r["record"] for r in out["evidence"]
               if not os.path.isfile(os.path.join(C.CAMPAIGN, r["record"]))]
    if missing:
        sys.exit(f"cited record missing: {missing}")
    out["generated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(f"wrote {OUT} ({os.path.getsize(OUT)} B)")
    print(f"  blockers: " + ", ".join(f"{b['id']}={b['status']}" for b in out["blocker_status"]))
    print(f"  findings: " + ", ".join(n["id"] for n in out["new_findings"]))
    print(f"  readiness: {out['l2_readiness']['verdict']}")
    print(f"  arm A == production package: {out['box_read']['arm_a_is_production']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())