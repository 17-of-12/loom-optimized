#!/usr/bin/env python3
"""kv6 L1 claims + comparator-hygiene audit.

Read-only over 16 campaigns under tools/c2/. Produces records/audit.json:
  pins          - every pinned program/storage/HSACO/report sha re-hashed from disk
  hsaco_binding - every *.hsaco in a campaign bound to the fixed program's pinned
                  per-root HSACO table (kv6-apu-port-fix-20261219/records/l1-compile.json)
  verdict       - record verdict + AGENTS 7 vocabulary check
  comparator    - non-finite guard (kernel side / expected side), poison gate
                  (enforced vs recorded), tolerance form doc-vs-code
  neg_controls  - mechanism class (does it discriminate, or just rc!=0?) + recorded results
  scope         - scope/limits section present
  matrix        - fixed-program def coverage: tested_PASS / blocked / non-arena / not_attempted
  findings      - defects with evidence and a proposed exact fix

Nothing outside this directory is written. No card, no service, no commits.

Usage: python3 audit.py [--json records/audit.json] [--quiet]
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
FIX = "kv6-apu-port-fix-20261219"
ROOT_TABLE_RECORD = os.path.join(C2, FIX, "records/l1-compile.json")
PREFIX_PROGRAM = "kv6-apu-port-20261218/out/llm.int6g16.loom"

CLAIM_VOCAB = ["proved_symbolic", "proved_concrete", "tested", "refuted",
               "unsupported", "timeout", "not_attempted"]

# --------------------------------------------------------------------------
# pins, transcribed from each campaign's record/REPORT (the claim under audit)
# --------------------------------------------------------------------------
PINS = {
    "kv6-writer-l1-clean-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §Pins"),
        ("hsaco:g_ink_kv_prep_store",
         "kv6-writer-l1-clean-20261219/records/g_ink_kv_prep_store.gfx1151.hsaco",
         "d48b39c73e4d00d4e9122d11aeaaa7d91e3b0aa74a60ac71fda3f0284a0006e9", "REPORT §Pins"),
        ("hsaco:g_ink_kv_prep_store_lv",
         "kv6-writer-l1-clean-20261219/records/g_ink_kv_prep_store_lv.gfx1151.hsaco",
         "3dfad0438467a6a799eb30877f93a6ccb96795def768115937415491b06374c4", "REPORT §Pins"),
    ],
    "kv6-writer-w1-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §1"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §1"),
        ("hsaco:g_ink_sconv1_dyn_kv_prep_store",
         "kv6-writer-w1-20261219/out/g_ink_sconv1_dyn_kv_prep_store.gfx1151.hsaco",
         "7762ed141caae7128cbed905937eb5904e26169134bc70e59e6d350aac154102", "REPORT §1"),
        ("record:l1-writer-sconv1-6bit.json",
         "kv6-writer-w1-20261219/records/l1-writer-sconv1-6bit.json",
         "9e858dde7e13db5843c0102df0b9019b3dece074b2bb66aed71a12df1478f804", "REPORT header"),
    ],
    "kv6-reader-l1-20261219": [
        ("program", PREFIX_PROGRAM,
         "87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485", "REPORT §Pins"),
        ("hsaco:g_ink_attn_split",
         "kv6-reader-l1-20261219/compile/g_ink_attn_split.hsaco",
         "5b5ac745793f31e36eea7a6c81ab5786f8dbe85cdb17cc0c6c7530623f61c184", "REPORT §Pins"),
        ("report:g_ink_attn_split",
         "kv6-reader-l1-20261219/compile/g_ink_attn_split.report.json",
         "6649be508d4defa4877b4d31af613bf0a194b6c607dc338a86a9952d97f0b972", "REPORT §Pins"),
    ],
    "kv6-reader-q1-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("program:prefix", PREFIX_PROGRAM,
         "87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485", "REPORT §Pins"),
        ("hsaco:q1_fixed", "kv6-reader-q1-20261219/compile/q1_fixed.hsaco",
         "cb8424d2ecd832811924e111da01fb12d2a955548dd7baf10d358220ade6a2be", "REPORT §Pins"),
        ("hsaco:q1_old", "kv6-reader-q1-20261219/compile/q1_old.hsaco",
         "cb8424d2ecd832811924e111da01fb12d2a955548dd7baf10d358220ade6a2be", "REPORT §Pins"),
        ("record:l1-reader-q1-6bit.json",
         "kv6-reader-q1-20261219/records/l1-reader-q1-6bit.json",
         "9d9cfa564e0c3fae185fda9f6b1d50e8a0fc69afbb5c0e1e648e025a431b8417", "REPORT §Pins"),
    ],
    "kv6-reader-partial-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §1"),
        ("hsaco:g_ink_attention_flash2_partial",
         "kv6-reader-partial-20261219/compile/g_ink_attention_flash2_partial.hsaco",
         "b33a36b2855149e3ff60598ece650303606f0b89aacfdbb1ff5635763339031b", "REPORT §2"),
        ("report:g_ink_attention_flash2_partial",
         "kv6-reader-partial-20261219/compile/g_ink_attention_flash2_partial.report.json",
         "4dddfd085413be410bb7952ca374aa429a2e78e2f379b9c2bcb163d06a709f97", "REPORT §2"),
        ("body:kernel_body.gir", "kv6-reader-partial-20261219/kernel_body.gir",
         "bf9136733cbc264c0b2e65d38e0fe4d3d2440b844dca689339a8c2c3573216b1", "REPORT §1"),
        ("record:l1-reader-partial-6bit.json",
         "kv6-reader-partial-20261219/records/l1-reader-partial-6bit.json",
         "e1c351291e123a7541150eed4324f1a8622320f703d5cf68e428f19bd51d1b5c", "REPORT header"),
    ],
    "kv6-reader-ts2-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Identity"),
        ("hsaco:ts2_fixed", "kv6-reader-ts2-20261219/compile/ts2_fixed.hsaco",
         "7868e5c23cef6f4ba8116ec8f49d5d12aba96bb7196a12eb223d8e88158b04d0", "REPORT §Identity"),
    ],
    "kv6-reader-span-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §Pins"),
        ("hsaco:g_ink_attn_split_span",
         "kv6-reader-span-20261219/compile/g_ink_attn_split_span.hsaco",
         "ab2dd8107f7fb1565315b694ef7b86ac1bf45c2d06a5805e9ff9c081faff7836", "REPORT §Pins"),
        ("hsaco:g_ink_attn_split_swa_span",
         "kv6-reader-span-20261219/compile/g_ink_attn_split_swa_span.hsaco",
         "bda4854111ba8aafba72d232b77149be77189f15a805eb2a26f79781676f2e90", "REPORT §Pins"),
    ],
    "kv6-reader-listed-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("hsaco:g16_ink_attn_split_listed",
         "kv6-reader-listed-20261219/compile/g16_ink_attn_split_listed.hsaco",
         "ddddfabdcadb002e492067e4099212b073d37a9accc53bd764e29d0272faa0d3", "REPORT §Pins"),
        ("body:kernel_body.gir", "kv6-reader-listed-20261219/kernel_body.gir",
         "f15c41f13f175e0c093104207b44e044c31500c7f7f8f9da1fb4a7a4c21d6541", "REPORT §Pins"),
        ("record:l1-reader-listed-6bit.json",
         "kv6-reader-listed-20261219/records/l1-reader-listed-6bit.json",
         "254fbdb34647ea205dd6fb4f4cbcb4763ff9c48660551d1e962a0c43055100da", "REPORT header"),
    ],
    "kv6-reader-direct-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("hsaco:g_ink_attn_direct", "kv6-reader-direct-20261219/compile/g_ink_attn_direct.hsaco",
         "60260efae0285fa2eaf0891268a18783880b610efb83a7281ba08145dae85a73", "REPORT §Pins"),
        ("hsaco:g_ink_attn_combine", "kv6-reader-direct-20261219/compile/g_ink_attn_combine.hsaco",
         "bffb257440cb147faf94b273e28f27766aee2f3dcfa1d526c6f876dd72c75105", "REPORT §Pins"),
        ("record:l1-reader-direct-6bit.json",
         "kv6-reader-direct-20261219/records/l1-reader-direct-6bit.json",
         "a5e64666edb0d1d58582ad288c06e7b30260107ec0ba1df676452f05fe9a975f", "REPORT tail"),
    ],
    "kv6-reader-far2-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §What you did"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §What you did"),
        ("hsaco:far_fixed", "kv6-reader-far2-20261219/compile/far_fixed.hsaco",
         "c783fd0f24efb74dc884d633b181dbb50b40f0d20b19d4926948670c8cc70016", "REPORT §What you did"),
    ],
    "kv6-reader-dspfull-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §Pins"),
        ("hsaco:g_dsp_attn_split_full",
         "kv6-reader-dspfull-20261219/compile/g_dsp_attn_split_full.hsaco",
         "c7e8142f082c14558996c5e17a974a4822d3c34737e603e5887de6dfd817934c", "REPORT §Pins"),
        ("record:l1-reader-dspfull-6bit.json",
         "kv6-reader-dspfull-20261219/records/l1-reader-dspfull-6bit.json",
         "2bd3ecf779a852adf6f4d379e4e74088ff9aa8f88e78bdc60d4508d3345b9750", "REPORT §Claims"),
    ],
    "kv6-chain-writer-reader-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pasted evidence"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §Pasted evidence"),
        ("hsaco:g_ink_attn_split",
         "kv6-chain-writer-reader-20261219/records/g_ink_attn_split.gfx1151.hsaco",
         "5b5ac745793f31e36eea7a6c81ab5786f8dbe85cdb17cc0c6c7530623f61c184", "REPORT §Provenance"),
        ("hsaco:g_ink_kv_prep_store",
         "kv6-chain-writer-reader-20261219/records/g_ink_kv_prep_store.gfx1151.hsaco",
         "d48b39c73e4d00d4e9122d11aeaaa7d91e3b0aa74a60ac71fda3f0284a0006e9", "REPORT §Provenance"),
    ],
    "kv6-q1-safe-verify-20261219": [
        ("program:base", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("program:candidate", "kv6-q1-safe-verify-20261219/out/llm.int6q1safe.loom",
         "688e1038ccd449ff5b4ce60ef9f8e46fc7ab7045bd5f2605d46c7e84457cee8c", "REPORT §Pins"),
        ("hsaco:q1_candidate",
         "kv6-q1-safe-verify-20261219/candidate/compile-reports/g_ink_attn_split_span_q1.hsaco",
         "f4e47035531c9de5c554ef4343ed2f4c0be20ac0b333553298066af678b52fd7", "REPORT §Pins"),
        ("hsaco:q1_base",
         "kv6-q1-safe-verify-20261219/base/compile-reports/g_ink_attn_split_span_q1.hsaco",
         "cb8424d2ecd832811924e111da01fb12d2a955548dd7baf10d358220ade6a2be", "REPORT §Pins"),
        ("record:q1-safe-verify.json",
         "kv6-q1-safe-verify-20261219/records/q1-safe-verify.json",
         "f2f6d4cbbf950fbd44687eafe1d9e54f154a806ce67b8122878b9a139697a3fe", "REPORT header"),
    ],
    "kv6-q2q4-opt-20261219": [
        ("program:base", "kv6-q2q4-opt-20261219/work/base.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Key artifacts"),
        ("program:safe", "kv6-q2q4-opt-20261219/work/safe.loom",
         "dc4d7e5ccbb06cc9dc9d0d4687da6bce6081152ba67fe98fd2ba143a8ec9eae0", "REPORT §Key artifacts"),
        ("program:all", "kv6-q2q4-opt-20261219/work/all.loom",
         "50c84fc6df666cf9ef2d3e9c9949cc43328f9ea821f93d1ad8bb1a0e1667d967", "REPORT §Key artifacts"),
        ("hsaco:safe__q2", "kv6-q2q4-opt-20261219/work/compile-reports/safe__q2.hsaco",
         "1ea7b8ab", "REPORT §Key artifacts (prefix pin)"),
        ("hsaco:all__q2", "kv6-q2q4-opt-20261219/work/compile-reports/all__q2.hsaco",
         "ec14cec52486425376102f5134fb3561baa6160d06ff594a078442c01db0c88c", "REPORT §Determinism"),
        ("hsaco:all__q4", "kv6-q2q4-opt-20261219/work/compile-reports/all__q4.hsaco",
         "5810339041563906b819a3068e89a26e87917306e1c041760bae6c4c9fac67c0", "REPORT §What I measured"),
    ],
    "kv6-optimized-combine-20261219": [
        ("program:base", "kv6-optimized-combine-20261219/work/base.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT header"),
        ("program:candidate", "kv6-optimized-combine-20261219/out/llm.int6opt.loom",
         "e5cd3f4bb5f77e8ae9e3703c44c20e269f233a520ab685a4293c822870f38350", "REPORT header"),
        ("storage", "kv6-optimized-combine-20261219/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT header"),
        ("record:optimized-combine.json",
         "kv6-optimized-combine-20261219/records/optimized-combine.json",
         "ba6105339c24e42a8fd1291fb818965984994e4a8441ac467f3bda19b92e790e", "REPORT header"),
    ],
    "kv6-writer-census-20261219": [
        ("program", FIX + "/out/llm.int6g16.loom",
         "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5", "REPORT §Pins"),
        ("storage", FIX + "/out/storage.int6g16.loom",
         "3c4ec0f62a46cd417f01426448490fe3f457c19ee62b53916282377790798ceb", "REPORT §Pins"),
    ],
}

# --------------------------------------------------------------------------
# comparator / negative-control facts, each backed by a source marker the
# script must find (evidence lines are recorded in the JSON)
# --------------------------------------------------------------------------
COMPARATORS = {
    # campaign: (comparator path, tolerance rows, poison, neg mechanism/evidence)
    "kv6-reader-l1-20261219": dict(
        comparator="kv6-reader-l1-20261219/compare_l1.py",
        doc={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
             "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3 + 1e-3",
              "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["tol(kpl[:, :s_eff[t]], epl_t, 1e-3, 0.0, 1e-3)",
                       "bad = delta > bound"],
        guard=dict(kind="none", evidence=['bad = delta > bound']),
        poison_gate="enforced",
        poison_evidence=["poison += int(np.sum(gpm[t][:, :s_eff[t]] == SENT32))",
                         "oracle_ok = sent_ok and poison == 0 and n_over_all == 0"],
        neg_driver=None,
        neg_kind="absent",
        neg_evidence=["no neg_controls.* in campaign dir"],
        tolerance_doc_source="compare_l1.py docstring + records/l1-reader-split-6bit.json:tolerances",
    ),
    "kvint8-apu-port-20261217 (pre-registration source)": dict(
        comparator="kvint8-apu-port-20261217/work/l1-reader/compare_l1.py",
        doc={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
             "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
              "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["bound_pl = 1e-3 * np.maximum(1.0, np.abs(epl[:, :s_eff]))",
                       "bad = np.argwhere(delta > bound)"],
        guard=dict(kind="none", evidence=['bad = np.argwhere(delta > bound)']),
        poison_gate="enforced",
        poison_evidence=["SENT32" ],
        neg_driver=None,
        neg_kind="absent",
        neg_evidence=["roster campaign, not one of the 16 audited; cited because kv6 copies it"],
        tolerance_doc_source="docstring == code (this is the authority the kv6 copies cite)",
    ),
    "kv6-reader-q1-20261219": dict(
        comparator="kv6-reader-q1-20261219/compare_q1.py",
        doc={"pm": "1e-3", "pl": "1e-2 + 1e-3*abs(ref)", "po": "1e-2 + 1e-3*abs(ref)"},
        code={"pm": "1e-3", "pl": "1e-2 + 1e-3*abs(ref)", "po": "1e-2 + 1e-3*abs(ref)"},
        code_evidence=["TOL = {\"pm\": 1e-3, \"pl_rel\": 1e-3, \"pl_abs\": 1e-2,",
                       "over = delta > tol"],
        guard=dict(kind="none", evidence=['over = delta > tol']),
        poison_gate="enforced",
        poison_evidence=["if SENT in raw:", "sentinel_ok = False"],
        neg_driver="kv6-reader-q1-20261219/neg_controls.py",
        neg_kind="rc_only",
        neg_evidence=["failed = rc != 0"],
        tolerance_doc_source="compare_q1.py docstring + record:tolerances",
    ),
    "kv6-reader-partial-20261219": dict(
        comparator="kv6-reader-partial-20261219/compare_partial.py",
        doc={"out": "1e-2 + 1e-3*abs(ref)"},
        code={"out": "1e-2 + 1e-3*abs(ref)"},
        code_evidence=["over = ((delta > tol) | ~np.isfinite(delta)) & written"],
        guard=dict(kind="delta_or_both", evidence=['over = ((delta > tol) | ~np.isfinite(delta)) & written']),
        poison_gate="enforced",
        poison_evidence=["sentinel_dead_cells_exact", "rep[\"PASS\"] = bool(live_written_ok"],
        neg_driver="kv6-reader-partial-20261219/neg_controls.sh",
        neg_kind="rc_json",
        neg_evidence=["if [ $rc -eq 1 ]; then", "n_over=$(python3 -c"],
        tolerance_doc_source="compare_partial.py docstring (po class of q1)",
    ),
    "kv6-reader-ts2-20261219": dict(
        comparator="kv6-reader-ts2-20261219/compare_ts2.py",
        doc={"att": "1e-2 + 1e-3*abs(ref)"},
        code={"att": "1e-2 + 1e-3*abs(ref)"},
        code_evidence=["d = np.where(fin, d, np.inf)", "fin = np.isfinite(got)"],
        guard=dict(kind="delta_or_both", evidence=['fin = np.isfinite(got) & np.isfinite(expected.astype(np.float64))', 'd = np.where(fin, d, np.inf)']),
        poison_gate="enforced",
        poison_evidence=["info[\"sentinel_0x5a5a5a5a\"]"],
        neg_driver="kv6-reader-ts2-20261219/neg_controls.py",
        neg_kind="rc_only",
        neg_evidence=["verdict = \"FAIL\" if r.returncode != 0 else \"PASS\""],
        tolerance_doc_source="compare_ts2.py docstring",
    ),
    "kv6-reader-span-20261219": dict(
        comparator="kv6-reader-span-20261219/compare.py",
        doc={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
             "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
              "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["return 1e-3 * np.maximum(1.0, np.abs(ref))",
                       "bad = int((dsel > tol_array(name, ref[mask])).sum())"],
        guard=dict(kind="kernel_only", evidence=['fail |= bool(np.isnan(got).any())']),
        poison_gate="recorded_only",
        poison_evidence=["poison[name] = poison_cells(raws[name])"],
        neg_driver=None,
        neg_kind="absent",
        neg_evidence=["no neg_controls.* in campaign dir"],
        tolerance_doc_source="compare.py docstring == code",
    ),
    "kv6-reader-listed-20261219": dict(
        comparator="kv6-reader-listed-20261219/compare_listed.py",
        doc={"m": "1e-3 + 1e-4*abs(ref)", "l": "1e-3*max(1,abs(ref))",
             "acc": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"m": "1e-3 + 1e-4*abs(ref)", "l": "1e-3*max(1,abs(ref))",
              "acc": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["over_m = ((dm > bm) | ~np.isfinite(dm) | ~np.isfinite(em)) & wacc",
                       "over_a = ((da > ba) | ~np.isfinite(da) | ~np.isfinite(ea)) & wacc[:, :, :, None]"],
        guard=dict(kind="delta_or_both", evidence=['over_m = ((dm > bm) | ~np.isfinite(dm) | ~np.isfinite(em)) & wacc']),
        poison_gate="enforced",
        poison_evidence=["sentinel_inactive_split_exact", "sentinel_active_written"],
        neg_driver="kv6-reader-listed-20261219/neg_controls.sh",
        neg_kind="rc_json_n_over",
        neg_evidence=["c['oracle_cmp']['n_over'] > 0", "NOT A GENUINE FAIL"],
        tolerance_doc_source="compare_listed.py docstring == code",
    ),
    "kv6-reader-direct-20261219": dict(
        comparator="kv6-reader-direct-20261219/compare_direct.py",
        doc={"out": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"out": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["nonfinite = ~np.isfinite(delta) | ~np.isfinite(ref) | ~np.isfinite(got)",
                       "bad = nonfinite | (delta > bound)"],
        guard=dict(kind="delta_or_both", evidence=['nonfinite = ~np.isfinite(delta) | ~np.isfinite(ref) | ~np.isfinite(got)']),
        poison_gate="enforced",
        poison_evidence=["ok = poison == 0 and n_over_all == 0"],
        neg_driver="kv6-reader-direct-20261219/neg_controls.py",
        neg_kind="rc_only",
        neg_evidence=["failed = rc != 0"],
        tolerance_doc_source="compare_direct.py docstring",
    ),
    "kv6-reader-far2-20261219": dict(
        comparator="kv6-reader-far2-20261219/compare_far.py",
        doc={"att": "1e-2 + 1e-3*abs(ref)", "far_m": "1e-2 + 1e-3*abs(ref)"},
        code={"att": "1e-2 + 1e-3*abs(ref)", "far_m": "1e-2 + 1e-3*abs(ref)"},
        code_evidence=["d = np.where(cm & np.isfinite(got) & np.isfinite(expected.astype(np.float64)),",
                       "over = (d > tol) & cm"],
        guard=dict(kind="delta_or_both", evidence=['np.isfinite(expected.astype(np.float64))']),
        poison_gate="enforced",
        poison_evidence=["uncovered_sentinel_ok"],
        neg_driver="kv6-reader-far2-20261219/neg_controls.py",
        neg_kind="rc_json",
        neg_evidence=["verdict = \"FAIL_AS_DESIGNED\" if c.returncode != 0 else \"PASSED_BUG\""],
        tolerance_doc_source="compare_far.py docstring",
    ),
    "kv6-reader-dspfull-20261219": dict(
        comparator="kv6-reader-dspfull-20261219/compare_dspfull.py",
        doc={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
             "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
              "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["nonfinite = int((~np.isfinite(kpm)).sum() + (~np.isfinite(kpl)).sum()",
                       "np_ = int(((dp > bp) & act[ts]).sum())"],
        guard=dict(kind="kernel_only", evidence=['nonfinite = int((~np.isfinite(kpm)).sum() + (~np.isfinite(kpl)).sum()']),
        poison_gate="enforced",
        poison_evidence=["poison = int((gpm_u == SENT32).sum()"],
        neg_driver="kv6-reader-dspfull-20261219/neg_controls.py",
        neg_kind="rc_json",
        neg_evidence=["json.load(open(os.path.join(d, \"compare.json\")))"],
        tolerance_doc_source="compare_dspfull.py docstring == code",
    ),
    "kv6-chain-writer-reader-20261219": dict(
        comparator="kv6-chain-writer-reader-20261219/work/compare_l1.py",
        doc={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3*max(1,abs(ref))",
             "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code={"pm": "1e-3 + 1e-4*abs(ref)", "pl": "1e-3 + 1e-3",
              "po": "1e-3*max(1,abs(ref)) + 1e-5"},
        code_evidence=["tol(kpl[:, :s_eff[t]], epl_t, 1e-3, 0.0, 1e-3)",
                       "bad = delta > bound"],
        guard=dict(kind="none", evidence=['bad = delta > bound']),
        poison_gate="enforced",
        poison_evidence=["poison_active_cells"],
        neg_driver="kv6-chain-writer-reader-20261219/work/controls.py",
        neg_kind="json_verdict",
        neg_evidence=["expectation_differs", "records/controls.json"],
        tolerance_doc_source="REPORT §Verdict (verbatim copy of reader-l1 compare_l1.py)",
    ),
    "kv6-q2q4-opt-20261219": dict(
        comparator="kv6-q2q4-opt-20261219/compare_ab.py",
        doc={"bitwise": "0"}, code={"bitwise": "0"},
        code_evidence=["identical = db == dv", "if written == 0:"],
        guard=dict(kind="n/a_bitwise", evidence=['identical = db == dv']),
        poison_gate="degeneracy_only",
        poison_evidence=["if written == 0:  ok = False  # degenerate: nothing was written"],
        neg_driver="kv6-q2q4-opt-20261219/selftest.py",
        neg_kind="engine_selftest",
        neg_evidence=["negative anchors"],
        tolerance_doc_source="bitwise A/B, no numeric tolerance",
    ),
    "kv6-optimized-combine-20261219": dict(
        comparator="kv6-optimized-combine-20261219/l1/q1/base/compare_q1.py",
        doc={"pm": "1e-3", "pl": "1e-2 + 1e-3*abs(ref)", "po": "1e-2 + 1e-3*abs(ref)"},
        code={"pm": "1e-3", "pl": "1e-2 + 1e-3*abs(ref)", "po": "1e-2 + 1e-3*abs(ref)"},
        code_evidence=["over = delta > tol", "TOL = {\"pm\": 1e-3"],
        inherited_from="kv6-reader-q1-20261219/compare_q1.py",
        guard=dict(kind="inherited(delta_or_both)", evidence=['over = delta > tol']),
        poison_gate="inherited",
        poison_evidence=["l1/q1/{base,candidate} byte-identical copies of reader-q1"],
        neg_driver="kv6-optimized-combine-20261219/l1/q1/neg_controls.py",
        neg_kind="rc_only",
        neg_evidence=["copied upstream neg_controls.py"],
        tolerance_doc_source="inherited",
    ),
}

CAMPAIGNS = list(PINS)
REFERENCE_COMPARATORS = ["kvint8-apu-port-20261217 (pre-registration source)"]

CAMPAIGN_RECORDS = {
    "kv6-writer-l1-clean-20261219": ["records/l1-S_A_5A.json", "records/l1-S_B_A5.json",
                                     "records/pair-S_A_A5.json", "records/harness-selftest.json",
                                     "records/w1-audit-crosscheck.json"],
    "kv6-writer-w1-20261219": ["records/l1-writer-sconv1-6bit.json", "records/compile.json",
                               "records/source-contract.json"],
    "kv6-reader-l1-20261219": ["records/l1-reader-split-6bit.json"],
    "kv6-reader-q1-20261219": ["records/l1-reader-q1-6bit.json"],
    "kv6-reader-partial-20261219": ["records/l1-reader-partial-6bit.json"],
    "kv6-reader-ts2-20261219": ["records/l1-reader-ts2-6bit.json"],
    "kv6-reader-span-20261219": ["records/span_r1.json", "records/swa_span_r1.json"],
    "kv6-reader-listed-20261219": ["records/l1-reader-listed-6bit.json"],
    "kv6-reader-direct-20261219": ["records/l1-reader-direct-6bit.json"],
    "kv6-reader-far2-20261219": ["records/l1-reader-far-6bit.json"],
    "kv6-reader-dspfull-20261219": ["records/l1-reader-dspfull-6bit.json"],
    "kv6-chain-writer-reader-20261219": ["records/l1-chain-writer-reader.json", "records/controls.json"],
    "kv6-q1-safe-verify-20261219": ["records/q1-safe-verify.json"],
    "kv6-q2q4-opt-20261219": ["records/q2q4-opt.json"],
    "kv6-optimized-combine-20261219": ["records/optimized-combine.json"],
    "kv6-writer-census-20261219": ["records/writer-census.json"],
}

# fixed-program def coverage matrix (role/status per the campaign's own claim)
MATRIX = [
    # root, role, status, campaign, note
    ("g_ink_kv_prep_store", "writer", "tested_PASS", "kv6-writer-l1-clean-20261219",
     "6 arms/3 poison pairs; single-arm arms read `unsupported` by the W1 rule, PASS via twin"),
    ("g_ink_kv_prep_store_lv", "writer", "tested_PASS", "kv6-writer-l1-clean-20261219",
     "byte-identical arena to store on both poisons; 2 arms"),
    ("g_ink_sconv1_dyn_kv_prep_store", "writer", "tested_PASS", "kv6-writer-w1-20261219",
     "3 arms, 0 differing arena bytes, ring planes + poison policy asserted"),
    ("g_ink_attn_split", "reader", "tested_PASS", "kv6-reader-l1-20261219",
     "format-oracle PASS; comparator has no non-finite guard and a pl-form mismatch; no neg controls"),
    ("g_ink_attn_split", "reader(chain)", "tested_PASS", "kv6-chain-writer-reader-20261219",
     "reads the writer's own arena.out.raw; inherits reader-l1 comparator defect"),
    ("g_ink_attn_split_span", "reader", "tested_PASS", "kv6-reader-span-20261219",
     "PASS; poison count recorded but not gated; expected-side non-finite unguarded"),
    ("g_ink_attn_split_swa_span", "reader(f16 ring)", "tested_PASS_non_arena",
     "kv6-reader-span-20261219", "f16 SWA ring, not the 6-bit arena"),
    ("g_ink_attn_split_span_q1", "reader", "tested_PASS", "kv6-reader-q1-20261219",
     "5 arms + 6 controls (rc-only); q1-safe-verify re-ran candidate HSACO bit-identically"),
    ("g_ink_attn_split_span_q2", "reader", "bitwise_equivalence_only", "kv6-q2q4-opt-20261219",
     "no numeric oracle anywhere; compare_ab only proves variant == base"),
    ("g_ink_attn_split_span_q4", "reader", "bitwise_equivalence_only", "kv6-q2q4-opt-20261219",
     "as q2"),
    ("g16_ink_attn_split_listed", "reader", "tested_PASS", "kv6-reader-listed-20261219",
     "4 arms; strongest neg-control mechanism (rc + json + n_over>0)"),
    ("g_ink_attn_direct", "reader", "tested_PASS", "kv6-reader-direct-20261219",
     "2 plane arms; comparator fixed here after scb control exposed NaN blindness"),
    ("g_ink_attention_flash2_partial", "reader", "tested_PASS", "kv6-reader-partial-20261219",
     "3 arms, 3.73M cells; `rb` control fails by a single cell (thin)"),
    ("g_ink_attention_flash2_ts2", "reader", "tested_PASS", "kv6-reader-ts2-20261219",
     "3 arms; NaN guard present; neg driver is rc-only"),
    ("g_ink_attention_flash2_far", "reader", "blocked", "kv6-reader-far2-20261219",
     "every pre-registered mode FAILs; root cause two-head K read -> claim `unsupported`"),
    ("g_dsp_attn_split_full", "reader(f16, not launched)", "tested_PASS_non_arena",
     "kv6-reader-dspfull-20261219", "f16 arena contract; this def is never launched (line 109484 launches _v2)"),
    ("g_dsp_attn_split_full_v2", "reader(f16, launched)", "not_attempted", None,
     "the variant the program actually launches has no L1 at all"),
    ("g_ink_attn_combine", "non-arena (partials+Q8)", "non_arena_not_attempted",
     "kv6-reader-direct-20261219", "no arena buffer, zero KV-addresser calls; Q8 chain untested"),
    ("g16_ink_attn_combine_listed", "non-arena (partials)", "non_arena_not_attempted", None,
     "never exercised by any audited campaign"),
    ("g_ink_attn_split_swa", "reader(f16 ring SWA)", "not_attempted", None,
     "compiled in the 19-root matrix; no L1"),
    ("g_ink_far_zero", "state writer", "not_attempted", None,
     "compiled in the 19-root matrix; no L1"),
    ("g_dsp_kv_store_paged", "drafter f16 KV store", "non_arena_not_attempted", None,
     "f16 drafter path, outside the 6-bit surface"),
]

VARIANT_ROWS = [
    ("q1 `safe` (4 transforms)", "kv6-q1-safe-verify-20261219", "candidate_ready_for_window",
     "684 VGPR-free win: 148->92 VGPR, occ 56->100%; HSACO outputs bit-identical on 5 arms"),
    ("q2 `all` / q4 `all`", "kv6-q2q4-opt-20261219", "tested (bitwise equivalence)",
     "170->114/75%, 220->191/50%; dynamic -3.4%/-2.6% emulator wave-insns"),
    ("combined q1+q2+q4 (int6opt)", "kv6-optimized-combine-20261219", "candidate_ready_for_window",
     "HSACOs equal the verified parents byte-for-byte; 3 defs differ, 277 identical"),
]


def sha256(path, upto=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def abspath(relpath):
    return relpath if os.path.isabs(relpath) else os.path.join(C2, relpath)


def load_json(relpath):
    p = abspath(relpath)
    with open(p) as f:
        return json.load(f)


def extract_verdict(camp, records):
    """Pull (verdict, claim) out of the campaign's primary record."""
    out = {"verdict": None, "claim": None, "source": None}
    for rel in records:
        p = abspath(os.path.join(camp, rel))
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if isinstance(d, dict):
            for k in ("verdict", "verdict_matrix", "claim", "claims", "claim_vocabulary"):
                if k in d and d[k] is not None:
                    slot = "claim" if k in ("claim", "claims", "claim_vocabulary") else "verdict"
                    if out[slot] is None:
                        out[slot] = d[k]
                        out["source"] = os.path.join(camp, rel) + ":" + k
    for k in ("verdict", "claim"):
        v = out[k]
        if isinstance(v, dict):
            out[k] = {kk: vv for kk, vv in list(v.items())[:4]}
    return out


def words(text):
    return re.findall(r"[a-z_]+", (text if isinstance(text, str) else json.dumps(text)).lower())


def check_pins(camp):
    rows = []
    for kind, rel, claimed, where in PINS.get(camp, []):
        p = abspath(rel)
        row = {"kind": kind, "path": rel, "claimed_sha256": claimed, "claimed_in": where,
               "exists": os.path.exists(p), "actual_sha256": None, "match": None,
               "note": None}
        if not row["exists"]:
            row["note"] = "MISSING ON DISK"
        else:
            actual = sha256(p)
            row["actual_sha256"] = actual
            if len(claimed) < 64:                      # prefix pin
                row["match"] = actual.startswith(claimed)
                row["note"] = "prefix pin (%d hex)" % len(claimed)
            else:
                row["match"] = actual == claimed
        rows.append(row)
    return rows


def root_table():
    d = load_json(os.path.join(FIX, "records/l1-compile.json"))
    table = {}
    for key, val in d["results"].items():
        side, root = key.split(":", 1)
        table.setdefault(root, {})[side] = val["hsaco_sha256"]
    return d, table


def check_hsaco_binding(camp, table):
    """Bind every *.hsaco to the fixed program's pinned per-root HSACO table.

    `output`      = the sha the 6-bit patch compiles to  -> the program under test
    `both`        = a root the patch never touched (protected) -> input == output
    `input_only`  = the PRE-patch program's code object     -> wrong artifact, fail
    `unbound`     = candidate/variant code object (expected for optimized arms)
    """
    rows = []
    for p in sorted(glob.glob(os.path.join(C2, camp, "**", "*.hsaco"), recursive=True)):
        s = sha256(p)
        bound = [f"{root}:{side}" for root, sides in table.items()
                 for side, v in sides.items() if v == s]
        sides = {b.rsplit(":", 1)[1] for b in bound}
        if sides == {"input", "output"}:
            cls = "both"
        elif sides == {"output"}:
            cls = "output"
        elif sides == {"input"}:
            cls = "input_only"
        else:
            cls = "unbound"
        rows.append({"file": os.path.relpath(p, C2), "sha256": s, "bound": bound,
                     "class": cls, "fixed_program_pinned": cls in ("output", "both")})
    return rows


def binding_summary(rows):
    out = {"output": 0, "both": 0, "input_only": 0, "unbound": 0}
    for r in rows:
        out[r["class"]] += 1
    out["wrong_program_artifacts"] = out["input_only"]
    return out


def probe_tolerance(doc, code):
    """Evaluate documented vs implemented bound at probe |ref| values."""
    env = {"abs": abs, "max": max, "min": min}
    refs = [0.25, 0.5, 1.0, 1.5, 2.0, 5.0, 50.0, 1000.0]
    rows = []
    for name in doc:
        try:
            dv = [eval(doc[name], dict(env, ref=r)) for r in refs]
            cv = [eval(code[name], dict(env, ref=r)) for r in refs]
        except Exception as e:
            rows.append({"class": name, "error": str(e)})
            continue
        looser = [r for r, a, b in zip(refs, cv, dv) if a > b * (1 + 1e-12)]
        tighter = [r for r, a, b in zip(refs, cv, dv) if a < b * (1 - 1e-12)]
        rows.append({"class": name, "documented": doc[name], "implemented": code[name],
                     "match": not looser and not tighter,
                     "looser_than_doc_at_ref": looser,
                     "tighter_than_doc_at_ref": tighter,
                     "probe": [{"ref": r, "doc": a, "code": b} for r, a, b in zip(refs, dv, cv)]})
    return rows


def grep_evidence(relpath, markers):
    """Return file:line:text for the first match of each marker (or NOT FOUND)."""
    p = abspath(relpath)
    out = []
    if not os.path.exists(p):
        return [{"marker": m, "found": None, "note": "file missing"} for m in markers]
    text = open(p, errors="replace").read().splitlines()
    for m in markers:
        hit = None
        for i, line in enumerate(text, 1):
            if m in line:
                hit = {"marker": m, "line": i, "text": line.strip()[:200],
                       "file": relpath}
                break
        out.append(hit or {"marker": m, "found": None, "file": relpath})
    return out


def check_comparator(camp, spec):
    src = spec["comparator"]
    p = abspath(src)
    res = {"path": src, "exists": os.path.exists(p),
           "sha256": sha256(p) if os.path.exists(p) else None,
           "tolerance_doc_source": spec.get("tolerance_doc_source")}
    g = spec.get("guard", {})
    ev = grep_evidence(src, g.get("evidence", []))
    res["nonfinite"] = {"kind": g.get("kind"), "evidence": ev,
                        "evidence_all_found": all(e.get("line") for e in ev),
                        "generic_probe_isfinite_in_file": "isfinite" in open(p).read()
                        if os.path.exists(p) else None}
    res["code_evidence"] = grep_evidence(src, spec.get("code_evidence", []))
    res["poison"] = {"declared": spec.get("poison_gate"),
                     "evidence": grep_evidence(src, spec.get("poison_evidence", []))}
    res["tolerances"] = probe_tolerance(spec["doc"], spec["code"])
    if spec.get("inherited_from"):
        up = abspath(spec["inherited_from"])
        res["inherited_from"] = {
            "path": spec["inherited_from"],
            "sha256": sha256(up) if os.path.exists(up) else None,
            "byte_identical": (os.path.exists(up) and os.path.exists(p)
                               and sha256(up) == sha256(p)),
        }
    return res


N_OVER_KEYS = ("n_over", "n_over_total")


def find_n_over(obj):
    """Largest n_over-ish counter anywhere in a compare JSON.

    `max` and not `first`: comparators differ (q1 keeps one counter per output
    class and no total; span keeps per-region plus an 'all' total), so a
    per-class zero must not mask a failing class.
    """
    vals = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in N_OVER_KEYS and isinstance(v, (int, float)):
                    vals.append(int(v))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return max(vals) if vals else None


def verdict_of(obj):
    if isinstance(obj, dict):
        for k in ("PASS", "oracle_verdict", "verdict"):
            if k in obj:
                return obj[k]
    return None


def check_neg(camp, spec):
    res = {"driver": spec.get("neg_driver"), "kind": spec.get("neg_kind"),
           "evidence": grep_evidence(spec["neg_driver"], spec.get("neg_evidence", []))
           if spec.get("neg_driver") else [],
           "recorded": None, "artifacts": None}
    for rel in ("records/controls.json", "runs/neg_controls.json", "logs/neg_controls.json"):
        p = abspath(os.path.join(camp, rel))
        if not os.path.exists(p):
            continue
        d = json.load(open(p))
        cases = d.get("cases") or d.get("controls")
        if cases is None:                      # flat {case_name: {...}} shape (ts2)
            cases = {k: v for k, v in d.items() if isinstance(v, dict)}
        if isinstance(cases, dict):
            cases = list(cases.values())
        res["recorded"] = {
            "path": os.path.join(camp, rel),
            "n_cases": len(cases),
            "flag_all_as_designed": d.get("all_pass", d.get("all_failed_as_designed")),
            "cases_carrying_n_over": sum(1 for c in cases
                                         if isinstance(c, dict) and find_n_over(c) is not None),
        }
        break
    # independent read of the control artifacts themselves (not the driver's summary)
    files = (glob.glob(os.path.join(C2, camp, "runs/neg*", "compare*.json"))
             + glob.glob(os.path.join(C2, camp, "runs/neg*", "cmp*.json"))
             + glob.glob(os.path.join(C2, camp, "neg-controls", "*-cmp.json"))
             + glob.glob(os.path.join(C2, camp, "**", "runs", "neg*", "compare*.json"),
                        recursive=True))
    rows = []
    for f in sorted(set(files)):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        rows.append({"file": os.path.relpath(f, C2), "n_over": find_n_over(d),
                     "verdict": verdict_of(d)})
    if rows:
        res["artifacts"] = {
            "n_files": len(rows),
            "n_with_n_over_gt_0": sum(1 for r in rows if (r["n_over"] or 0) > 0),
            "n_with_n_over_0": sum(1 for r in rows if r["n_over"] == 0),
            "n_n_over_missing": sum(1 for r in rows if r["n_over"] is None),
            "n_verdict_FAIL": sum(1 for r in rows if r["verdict"] in ("FAIL", False)),
            "min_n_over": min([r["n_over"] for r in rows if r["n_over"] is not None], default=None),
            "controls": [{"file": r["file"], "max_n_over": r["n_over"],
                          "verdict": r["verdict"]} for r in rows],
        }
    return res


VOCAB_KEYS = ("claim", "claims", "claim_vocabulary", "verdict", "verdict_basis", "status")


def record_vocabulary(relpath):
    """Where (if anywhere) a §7 claim word appears inside a record."""
    p = abspath(relpath)
    if not os.path.exists(p):
        return {"path": relpath, "exists": False, "hits": [], "in_claim_field": []}
    try:
        d = json.load(open(p))
    except Exception as e:
        return {"path": relpath, "exists": True, "error": str(e), "hits": [], "in_claim_field": []}
    hits, in_claim = [], []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, path + "." + k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, path + "[%d]" % i)
        elif isinstance(o, str):
            found = [w for w in CLAIM_VOCAB if w in o.lower()]
            if found:
                top = re.sub(r"\[\d+\]", "", path).strip(".").split(".")[0]
                hits.append({"field": path.strip("."), "words": found})
                if top.split(".")[-1] in VOCAB_KEYS:
                    in_claim.append({"field": path.strip("."), "words": found})

    walk(d, "")
    return {"path": relpath, "exists": True, "n_hits": len(hits),
            "hits": hits[:6], "in_claim_field": in_claim[:6],
            "claim_word_present": bool(in_claim)}


def check_report(camp):
    p = os.path.join(C2, camp, "REPORT.md")
    if not os.path.exists(p):
        return {"path": None, "exists": False}
    text = open(p, errors="replace").read()
    low = text.lower()
    return {
        "path": os.path.join(camp, "REPORT.md"),
        "exists": True,
        "sha256": sha256(p),
        "lines": text.count("\n") + 1,
        "has_scope_section": bool(re.search(r"not verified|not_attempted|could not determine|"
                                            r"what this does not verify|scope limits|scope", low)),
        "claims_emulator_only": "emulator" in low,
        "vocabulary_words_in_report": [w for w in CLAIM_VOCAB if w in low],
        "claim_word_in_report": bool(re.search(
            r"claim[^.]{0,120}?(tested|refuted|unsupported|not_attempted|proved_symbolic|"
            r"proved_concrete)|\*\*(tested|refuted|unsupported|not_attempted)\*\*", low)),
        "has_friction": "## friction" in low,
        "has_preexisting_findings": "pre-existing findings" in low,
        "mentions_card_untouched": any(s in low for s in
                                       ("no card", "card untouched", "no hardware", "emulator-only")),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(HERE, "records/audit.json"))
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    root_record, table = root_table()
    audit = {
        "campaign": "kv6-l1-audit-20261219",
        "task": "independent evidence + comparator-hygiene audit of the kv6 6-bit L1 campaigns",
        "date": "2026-12-19",
        "tool": os.path.relpath(os.path.abspath(__file__), C2),
        "tool_sha256": sha256(os.path.abspath(__file__)),
        "claim_vocabulary": CLAIM_VOCAB,
        "reference": {
            "root_table_record": os.path.relpath(ROOT_TABLE_RECORD, C2),
            "root_table_sha256": sha256(ROOT_TABLE_RECORD),
            "n_roots": len(table),
            "program": root_record.get("roots_patched") or None,
        },
        "campaigns": {},
        "reference_comparators": {},
        "matrix": [],
        "variant_rows": [],
        "findings": [],
    }

    for camp in CAMPAIGNS:
        spec = COMPARATORS.get(camp)
        recs = CAMPAIGN_RECORDS.get(camp, [])
        entry = {
            "root": camp,
            "records": [{"path": os.path.join(camp, r),
                         "exists": os.path.exists(abspath(os.path.join(camp, r))),
                         "sha256": sha256(abspath(os.path.join(camp, r)))
                         if os.path.exists(abspath(os.path.join(camp, r))) else None}
                        for r in recs],
            "pins": check_pins(camp),
            "hsaco_binding": check_hsaco_binding(camp, table),
            "verdict": extract_verdict(camp, recs),
            "report": check_report(camp),
        }
        entry["hsaco_binding_summary"] = binding_summary(entry["hsaco_binding"])
        v = entry["verdict"]
        vocab_hits = [w for w in CLAIM_VOCAB if w in words(v.get("verdict"))]
        claim_hits = [w for w in CLAIM_VOCAB if w in words(v.get("claim"))]
        entry["verdict"]["verdict_in_vocabulary"] = bool(vocab_hits)
        entry["verdict"]["claim_in_vocabulary"] = bool(claim_hits)
        entry["verdict"]["vocabulary_words_found"] = {"verdict": vocab_hits, "claim": claim_hits}
        rv = entry["report"].get("vocabulary_words_in_report", [])
        entry["verdict"]["vocabulary_words_in_report"] = rv
        entry["verdict"]["record_vocabulary"] = [record_vocabulary(os.path.join(camp, r))
                                                for r in recs]
        entry["verdict"]["record_claim_word"] = any(
            r.get("claim_word_present") for r in entry["verdict"]["record_vocabulary"])
        entry["verdict"]["claim_vocabulary_ok"] = bool(
            entry["verdict"]["record_claim_word"]
            or entry["report"].get("claim_word_in_report"))
        if spec:
            entry["comparator"] = check_comparator(camp, spec)
            entry["neg_controls"] = check_neg(camp, spec)
        audit["campaigns"][camp] = entry

    # ---- matrix: bind each row to the pinned root table + the cited record ----
    # the int8 comparator every kv6 reader copy cites is audited too (hygiene baseline)
    for name in REFERENCE_COMPARATORS:
        audit["reference_comparators"][name] = check_comparator(name, COMPARATORS[name])

    for root, role, status, camp, note in MATRIX:
        sides = table.get(root, {})
        row = {"root": root, "role": role, "status": status, "campaign": camp,
               "note": note,
               "pinned_hsaco_output": sides.get("output"),
               "pinned_hsaco_input": sides.get("input"),
               "in_19_root_matrix": bool(sides)}
        if camp:
            found = [h for h in audit["campaigns"].get(camp, {})
                     .get("hsaco_binding", []) if h["sha256"] == sides.get("output")]
            row["campaign_hsaco_reproduces_pin"] = bool(found)
            row["campaign_hsaco_file"] = found[0]["file"] if found else None
        audit["matrix"].append(row)

    for name, camp, status, note in VARIANT_ROWS:
        audit["variant_rows"].append({"variant": name, "campaign": camp,
                                      "status": status, "note": note})

    # ---- findings ----
    F = audit["findings"]

    def add(fid, sev, title, where, evidence, fix):
        F.append({"id": fid, "severity": sev, "title": title, "where": where,
                  "evidence": evidence, "proposed_fix": fix})

    rl1 = audit["campaigns"]["kv6-reader-l1-20261219"]
    add("F1", "high",
        "reader-l1 comparator is NaN-blind and has no negative control, so its PASS is unguarded against a degenerate oracle",
        "kv6-reader-l1-20261219/compare_l1.py:bad = delta > bound; campaign has no neg_controls.*",
        ["%s:%s: %s" % (e.get("file"), e.get("line"), e.get("text"))
         for e in rl1["comparator"]["code_evidence"]]
        + ["independent re-run: baseline rc=0 PASS, one NaN expected cell rc=0 PASS "
           "(records/sanity.json cases.reader-l1.nan), while +1.0 on the same cell rc=1 FAIL -- "
           "so the comparator is blind to non-finite values specifically"],
        "compare_l1.py: `bad = (delta > bound) | ~np.isfinite(delta) | ~np.isfinite(ref)` "
        "(as kv6-reader-direct-20261219/compare_direct.py:76 does); port that campaign's "
        "neg_controls.py with --corrupt scb|vplane|group0|page|head + nibbleswap and re-run r1.")
    add("F2", "high",
        "reader-l1 `pl` bound in code is a flat 2e-3 (1e-3+1e-3), not the documented 1e-3*max(1,|ref|): looser for |ref|<2, tighter above",
        "kv6-reader-l1-20261219/compare_l1.py:tol(kpl, epl, 1e-3, 0.0, 1e-3)",
        json.dumps([r for r in rl1["comparator"]["tolerances"] if r.get("class") == "pl"]),
        "compare_l1.py: `n_pl = int(((np.abs(kpl[:, :s_eff[t]] - epl_t) > "
        "1e-3*np.maximum(1.0, np.abs(epl_t)))).sum())`, i.e. the int8 form at "
        "kvint8-apu-port-20261217/work/l1-reader/compare_l1.py:91-93; "
        "then re-issue records/l1-reader-split-6bit.json. The chain campaign runs a "
        "byte-identical copy (work/compare_l1.py sha 567ad7ce = reader-l1's) and its "
        "REPORT quotes the documented 1e-3*max(1,|ref|) form, so the same fix and a "
        "regenerated chain record are needed.")
    add("F3", "medium",
        "three negative-control drivers accept any non-zero rc as 'failed as designed' (a crash, argparse error or missing file counts as a discriminating control)",
        "kv6-reader-q1-20261219/neg_controls.py, kv6-reader-direct-20261219/neg_controls.py, "
        "kv6-reader-ts2-20261219/neg_controls.py",
        [e.get("text") for c in ("kv6-reader-q1-20261219", "kv6-reader-direct-20261219",
                                 "kv6-reader-ts2-20261219")
         for e in audit["campaigns"][c]["neg_controls"]["evidence"] if e.get("text")],
        "require rc==1 AND the compare JSON exists AND its n_over>0, exactly as "
        "kv6-reader-listed-20261219/neg_controls.sh:59-64 already does; add a deliberate "
        "crash case (missing expected.npz) that must be reported as BROKEN, not as designed. "
        "NOTE: the defect is latent, not realised -- reading the control artifacts "
        "themselves, every recorded control in q1 (6/6), ts2 (6/6), direct (6/6), dspfull "
        "(5/5), far2 (36/36) does carry a tolerance violation (min n_over 792 / 48111 / 846 "
        "/ 199302 / see logs), so no published verdict is vacuous today.")
    add("F4", "medium",
        "span comparator records the unwritten-cell (0x5a5a5a5a) count but never gates on it, though its docstring says an arm with any such cell `did not write what it should have`",
        "kv6-reader-span-20261219/compare.py:poison[name] = poison_cells(...) (no fail |=)",
        [e.get("text") for e in audit["campaigns"]["kv6-reader-span-20261219"]
         ["comparator"]["poison"]["evidence"] if e.get("text")],
        "compare.py after the poison loop: `fail |= any(poison.values())`, and add `poison` "
        "to the PASS predicate; re-run both arms (currently 0, so no verdict changes).")
    add("F5", "medium",
        "span and dspfull comparators guard non-finite kernel outputs but not the oracle expectation, so a NaN reference still scores inside tolerance",
        "kv6-reader-span-20261219/compare.py (nan_cells checks got only); "
        "kv6-reader-dspfull-20261219/compare_dspfull.py:nonfinite counted on kpm/kpl/kpo only",
        ["span: fail |= bool(np.isnan(got).any())  (expected side unchecked)",
         "dspfull: nonfinite = (~np.isfinite(kpm)).sum() + ... (kernels only)"],
        "both: add the expected side to the failure mask, e.g. span `bad = int((dsel > "
        "tol_array(...)) | ~np.isfinite(dsel) | ~np.isfinite(ref[mask])).sum()`; dspfull "
        "`nonfinite += (~np.isfinite(epm)).sum() + ...`; re-run the arms (0 non-finite today). "
        "Independently reproduced (records/sanity.json cases.span.nan / cases.dspfull.nan): "
        "NaN in one active expected cell -> rc=0 PASS, while +1.0 on the same cell -> rc=1.")
    add("F6", "medium",
        "q2/q4 have no numeric oracle: the only L1 is a bitwise A/B whose non-degeneracy test is `written > 0` per file, not 'all expected cells written'",
        "kv6-q2q4-opt-20261219/compare_ab.py:if written == 0: ok = False",
        ["compare_ab.py: `if written == 0: ok = False  # degenerate: nothing was written`",
         "reported 'all cells written' (q2 3072+393216, q4 6144+786432) is stricter than the code checks"],
        "either (a) add an oracle L1 for q2/q4 (the q1 oracle generalises: same arena, T=2/4 "
        "streams), or (b) tighten compare_ab to `written == n` and state in the record that "
        "the q2/q4 claim is equivalence-to-base only, never correctness.")
    add("F7", "low",
        "writer-census REPORT says '11 defs, 332 six-bit load sites'; the record contains 10 such defs and 332 sites",
        "kv6-writer-census-20261219/REPORT.md §Reader surface vs records/writer-census.json:defs",
        ["sum(n_sixbit_loads) over defs = 332; count(defs with n_sixbit_loads>0) = 10"],
        "REPORT: '10 defs, 332 sites' (or name the 11th if one is missing from the record).")
    add("F8", "low",
        "provenance sha in the q1 record/REPORT (compare_q1.py ae5e3bd3…) is the int8-era sha quoted inside the file, not the file's sha (9f43c537…)",
        "kv6-reader-q1-20261219/REPORT.md §Pins / records:l1-reader-q1-6bit.json:tolerances.provenance",
        ["int8 origin tools/c2/kvint8-apu-port-20261217/work/l1-reader/compare_q1.py = ae5e3bd3…",
         "this campaign's copy kv6-reader-q1-20261219/compare_q1.py = 9f43c537…"],
        "records/REPORT should carry both fields: `upstream_sha` (ae5e3bd3…) and "
        "`artifact_sha` (9f43c537…); the same distinction q1-safe-verify already made.")
    add("F9", "medium",
        "the launched f16 attention variant g_dsp_attn_split_full_v2 has no L1 anywhere; the L1'd g_dsp_attn_split_full is never launched",
        "kv6-apu-port-fix-20261219/out/llm.int6g16.loom:63155 (def) vs :109484 (launch of _v2)",
        ["kernel.def export(\"g_dsp_attn_split_full\") @63155",
         "kernel.launch @g_dsp_attn_split_full_v2 @109484",
         "dspfull REPORT §Not verified lists _v2 as untested"],
        "either dispatch an L1 for `g_dsp_attn_split_full_v2` (the dspfull harness is 90% "
        "reusable) or record in the matrix that the only f16 attention path the program "
        "launches is unmeasured.")
    add("F10", "low",
        "two verdict labels outside the AGENTS §7 vocabulary ('blocked', 'candidate_ready_for_window'); the claim fields do use sanctioned words",
        "kv6-reader-far2-20261219/records verdict=blocked; kv6-q1-safe-verify/... "
        "verdict=candidate_ready_for_window; kv6-optimized-combine the same",
        ["far2 record verdict 'blocked' + claim 'unsupported'",
         "q1-safe-verify record verdict 'candidate_ready_for_window' + claim_vocabulary 'tested'"],
        "keep the label but add a `claim` field carrying the §7 word (far2 already does); "
        "state the mapping in the record so a reader can sort rows without prose.")
    add("F11", "low",
        "reader-l1's own record states the documented pl bound while its code implements another (record/artefact divergence inside one campaign)",
        "records/l1-reader-split-6bit.json:tolerances.pl",
        ["record: \"pl\": \"1e-3*max(1,|ref|)\"",
         "code: bound = 1e-3 + 0.0*|ref| + 1e-3"],
        "regenerate the record from the comparator after F2, so the record cannot disagree "
        "with the code that produced it.")

    # ---- merge the independent re-run evidence, and cross-check it against
    # ---- the static comparator reading (a disagreement is itself a finding)
    sanity_path = os.path.join(HERE, "records/sanity.json")
    if os.path.exists(sanity_path):
        sn = json.load(open(sanity_path))
        blind = {k: v["blind_to_nan_expected"] for k, v in sn["cases"].items()}
        mag = {k: v["discriminates_magnitude"] for k, v in sn["cases"].items()}
        audit["sanity"] = {
            "path": os.path.relpath(sanity_path, C2),
            "sha256": sha256(sanity_path),
            "blind_to_nan_expected": blind,
            "discriminates_magnitude": mag,
            "poison_probe": sn["poison_probe"],
            "parent_hsacos": sn["parent_hsacos"],
            "parent_hsacos_all_identical": all(r["all_identical"] for r in sn["parent_hsacos"]),
        }
        # static-vs-dynamic agreement for the two comparators shared by several
        # campaigns: key by comparator sha, not by campaign name
        by_sha = {}
        for camp, entry in audit["campaigns"].items():
            cp = entry.get("comparator")
            if cp and cp.get("sha256"):
                by_sha.setdefault(cp["sha256"], []).append(camp)
        agreement = []
        for case, entry in sn["cases"].items():
            camp = entry["campaign"]
            cp = audit["campaigns"][camp].get("comparator")
            if not cp:
                continue
            kind = cp["nonfinite"]["kind"]
            expected = "none" if kind in ("none",) else (
                "kernel_only" if kind == "kernel_only" else "guarded")
            observed = "none" if blind[case] else "guarded"
            agreement.append({"case": case, "campaign": camp,
                              "static_guard_kind": kind, "static_expectation": expected,
                              "dynamic_blind_to_nan": blind[case],
                              "dynamic_discriminates_magnitude": mag[case],
                              "agree": (expected == observed) or
                                       (expected == "kernel_only" and observed == "none")})
        audit["sanity"]["static_vs_dynamic"] = agreement
        audit["sanity"]["all_agree"] = all(r["agree"] for r in agreement)

    no_rec = [c for c, e in audit["campaigns"].items()
              if not e["verdict"].get("record_claim_word")]
    no_rec_no_rep = [c for c in no_rec
                     if not audit["campaigns"][c]["report"].get("claim_word_in_report")]
    add("F13", "low",
        "AGENTS §7 asks for one of seven claim words with scope+artifact hash; %d/16 records carry none, and %d of those never state one in the REPORT either (a bare PASS label)"
        % (len(no_rec), len(no_rec_no_rep)),
        "no claim word in the record: " + ", ".join(no_rec)
        + "; also absent from the REPORT prose: " + ", ".join(no_rec_no_rep),
        [f"{c}: record verdict={str(audit['campaigns'][c]['verdict']['verdict'])[:44]!r} "
         f"record_claim_word={audit['campaigns'][c]['verdict'].get('record_claim_word')} "
         f"report_claim_word={audit['campaigns'][c]['report'].get('claim_word_in_report')}"
         for c in no_rec],
        "add `claim: tested|unsupported|...` + `scope` + `artifact_sha256` to each record "
        "(writer-w1, span, chain, q2q4-opt, writer-census); a PASS label can stay as a "
        "verdict but must be accompanied by the claim word, as far2 already does "
        "(verdict blocked + claims unsupported).")

    add("F12", "low",
        "reader-l1's `poison_active_cells` is the only guard against a kernel that never wrote an active cell, and it is exact-value based (a written NaN is not poison); the campaign's static census is the only independent check that the kernel's unpack arithmetic equals the format",
        "kv6-reader-l1-20261219/compare_l1.py poison counter + build_record.py code census",
        ["poison == int(#active cells still 0x5A5A5A5A) -- an unwritten cell is caught, "
         "a mis-written NaN cell is not (it is not poison and NaN > bound is False)",
         "code census: kernel_arith_match_truth 262144/262144 both planes (static, immune)"],
        "no code change needed for the pass; add `nonfinite == 0` to the PASS predicate "
        "alongside the F1 fix so a written non-finite cannot pass as 'written'.")

    if not a.quiet:
        print(json.dumps({"n_campaigns": len(audit["campaigns"]),
                          "n_findings": len(F),
                          "n_matrix_rows": len(audit["matrix"]),
                          "pins_ok": sum(1 for c in audit["campaigns"].values()
                                         for p in c["pins"] if p["match"]),
                          "pins_checked": sum(len(c["pins"]) for c in audit["campaigns"].values()),
                          "hsaco_files": sum(len(c["hsaco_binding"]) for c in audit["campaigns"].values()),
                          "hsaco_bound": sum(1 for c in audit["campaigns"].values()
                                             for h in c["hsaco_binding"] if h["fixed_program_pinned"]),
                          "hsaco_input_only_wrong_program": sum(c["hsaco_binding_summary"]["input_only"]
                                                                for c in audit["campaigns"].values()),
                          "hsaco_unbound_variant": sum(c["hsaco_binding_summary"]["unbound"]
                                                       for c in audit["campaigns"].values())},
                         indent=1))
    with open(a.json, "w") as f:
        json.dump(audit, f, indent=1)
        f.write("\n")
    print("-> " + a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())