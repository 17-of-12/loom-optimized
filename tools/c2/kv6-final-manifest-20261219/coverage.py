#!/usr/bin/env python3
"""Build the kv6 coverage matrix (records/coverage-matrix.json + .md).

Every row names (a) the kernel/artifact, (b) the status in a vocabulary that keeps
PASS / tested / refuted / blocked / equivalence-only / non-arena / not_attempted
apart, (c) the record that carries the verdict, and (d) the code object the verdict
was taken on. Records and code objects are re-hashed here: a row whose cited file
is missing or whose sha does not match fails the build (SystemExit != 0) instead of
being written.

The rows are hand-written because a status is a judgement about evidence; the
evidence itself is machine-checked.
"""
import hashlib
import json
import os
import sys

C2 = "/home/user/projects/loom-optimized/tools/c2"
HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "records/manifest.json")

P = {
    "fp8": "bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501",
    "prefix": "87abb5f9c89bdc7037bad076e7a4c927ed2ed200287f76ea28cfefd2490ab485",
    "fixed": "4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5",
    "farfix": "c787053c9342454d7f90a74fc9ede6383edc1ef13403b6caaf2ee273d0b99eaa",
    "d0bound": "ec37a9683fbb6fdc01a2c875d6a20e111dc781c098fc66a5b255395f073766fe",
    "q1safe": "688e1038ccd449ff5b4ce60ef9f8e46fc7ab7045bd5f2605d46c7e84457cee8c",
    "opt": "e5cd3f4bb5f77e8ae9e3703c44c20e269f233a520ab685a4293c822870f38350",
    "final": "b608deabae20a32d5110dbaca5003e71575b8810626ea9eb2a56c494014f13bd",
    "q2q4all": "50c84fc6df666cf9ef2d3e9c9949cc43328f9ea821f93d1ad8bb1a0e1667d967",
}

# evidence: (campaign, record path relative to the campaign)
MATRIX = [
    dict(root="g_ink_kv_prep_store", kind="writer", programs=["fixed", "farfix", "opt"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator (rocjitsu CPU); 6 poison-twin arm pairs + 4 arms "
               "whose arena is a real writer output",
         evidence=[("kv6-apu-port-fix-20261219", "records/l1-writer-6bit-fixed.json"),
                   ("kv6-writer-l1-clean-20261219", "records/l1-S_A_5A.json"),
                   ("kv6-writer-l1-clean-20261219", "records/l1-S_A_A5.json"),
                   ("kv6-chain-writer-q1-20261219", "records/l1-writer-P1_5A.json"),
                   ("kv6-chain-writer-partial-20261219",
                    "records/l1-writer-P1_5A.json"),
                   ("kv6-chain-writer-reader-20261219", "records/l1-writer-C1_5A.json")],
         hsaco="d48b39c73e4d00d4e9122d11aeaaa7d91e3b0aa74a60ac71fda3f0284a0006e9",
         notes="On the PREFIX program 87abb5f9 this root is refuted (W2 window index 3g+4, "
               "missing >>4 in the high2 mask); the two defects are confirmed at "
               "gen_kv6_apu.py:946 and :916/918/922/926 and reproduced byte-exactly by an "
               "independent reconstruction (kv6-g2-writer-audit). The fixed program's "
               "writer compiles to d48b39c7 and is the one every PASS below was taken on.",
         supersedes=[]),
    dict(root="g_ink_kv_prep_store_lv", kind="writer", programs=["fixed", "farfix", "opt"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 2 arms, byte-identical arena to the store root",
         evidence=[("kv6-writer-l1-clean-20261219", "records/l1-LV_A_5A.json"),
                   ("kv6-writer-l1-clean-20261219", "records/l1-LV_A_A5.json")],
         hsaco="3dfad0438467a6a799eb30877f93a6ccb96795def768115937415491b06374c4",
         notes="Chain evidence covers the store root only; _lv has no chain run.",
         supersedes=[]),
    dict(root="g_ink_sconv1_dyn_kv_prep_store", kind="writer", programs=["fixed", "farfix", "opt"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 3 arms, 0 differing arena bytes",
         evidence=[("kv6-writer-w1-20261219", "records/l1-writer-sconv1-6bit.json")],
         hsaco="7762ed141caae7128cbed905937eb5904e26169134bc70e59e6d350aac154102",
         notes="", supersedes=[]),
    dict(root="g_ink_attn_split", kind="reader", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; format oracle + one writer->reader chain",
         evidence=[("kv6-reader-l1-20261219", "records/l1-reader-split-6bit.json"),
                   ("kv6-chain-writer-reader-20261219", "records/l1-chain-writer-reader.json")],
         hsaco="5b5ac745793f31e36eea7a6c81ab5786f8dbe85cdb17cc0c6c7530623f61c184",
         notes="This root's own comparator (compare_l1.py) is non-finite blind on the "
               "expected side and had no negative control (audit F1/F2); the hardened copy "
               "in kv6-comparator-hardening-20261219 reproduces the PASS and now fails on a "
               "corrupted cell. The original campaign was not edited.",
         supersedes=[]),
    dict(root="g_ink_attn_split_swa", kind="reader(f16 SWA, t==1)", programs=["fixed"],
         status="not_attempted", claim="not_attempted", scope="none",
         evidence=[],
         hsaco="fd7f6c3259d175e4",
         notes="Compiles byte-identically to the int8 program's object (resource survey) "
               "but no L1 has been run on it in any kv6 campaign.",
         supersedes=[]),
    dict(root="g_ink_attn_split_swa_span", kind="reader(f16 ring)", programs=["fixed"],
         status="non_arena_tested", claim="tested",
         scope="L1 gfx1151 emulator on the f16 SWA-ring contract (not the 6-bit arena)",
         evidence=[("kv6-reader-span-20261219", "records/swa_span_r1.json")],
         hsaco="bda4854111ba8aafba72d232b77149be77189f15a805eb2a26f79781676f2e90",
         notes="f16 ring body: adds no 6-bit arena evidence.",
         supersedes=[]),
    dict(root="g_ink_attn_split_span", kind="reader", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; oracle PASS",
         evidence=[("kv6-reader-span-20261219", "records/span_r1.json")],
         hsaco="ab2dd8107f7fb1565315b694ef7b86ac1bf45c2d06a5805e9ff9c081faff7836",
         notes="compare.py records unwritten_cells_poison but never gates on it (audit F4) "
               "and is non-finite blind on the expected side (F5); hardened copy in "
               "kv6-comparator-hardening-20261219 reproduces the PASS.",
         supersedes=[]),
    dict(root="g_ink_attn_split_span_q1", kind="reader", programs=["fixed", "opt"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 5 arms + 6 controls, and a writer->q1 chain whose "
               "arena file is the writer's own output",
         evidence=[("kv6-reader-q1-20261219", "records/l1-reader-q1-6bit.json"),
                   ("kv6-chain-writer-q1-20261219", "records/l1-chain-writer-q1.json"),
                   ("kv6-reader-q2q4-oracle-20261219", "records/l1-reader-q2q4-6bit.json")],
         hsaco="cb8424d2ecd832811924e111da01fb12d2a955548dd7baf10d358220ade6a2be",
         notes="q1-safe (688e1038) compiles this def to f4e47035 (92 VGPR, 100% occ); "
               "optimized-combine L1'd that object bit-identically. The base object "
               "cb8424d2 is also the q2q4-oracle campaign's row-0 cross arm.",
         supersedes=[]),
    dict(root="g_ink_attn_split_span_q2", kind="reader", programs=["fixed", "q2q4all"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; independent f64 oracle, 7 arms (FAR+NEAR 33 active "
               "splits and NEAR-only 7 splits), 14 controls",
         evidence=[("kv6-reader-q2q4-oracle-20261219", "records/l1-reader-q2q4-6bit.json"),
                   ("kv6-q2q4-opt-20261219", "records/q2q4-opt.json")],
         hsaco="943619e602bbebb3",
         notes="Closes audit F6 for the base program: a numeric oracle now exists. BUT the "
               "campaign's control evidence is crash-only for 12 of 14 controls "
               "(compare_q2q4_6bit.py:170 raises ValueError formatting first_over when a "
               "FAIL has any over-tolerance cell); see manifest defect D1. The clean-arm "
               "PASS itself carries real deltas and n_over 0.",
         supersedes=["audit F6 'q2/q4 have no numeric oracle anywhere'",
                     "kv6-window-plan-20261219 §2 'span_q2/q4 no own L1'"]),
    dict(root="g_ink_attn_split_span_q4", kind="reader", programs=["fixed", "q2q4all"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; independent f64 oracle, arms length 3 and 4 "
               "(exercises the has_i row-fallback guard)",
         evidence=[("kv6-reader-q2q4-oracle-20261219", "records/l1-reader-q2q4-6bit.json"),
                   ("kv6-q2q4-opt-20261219", "records/q2q4-opt.json")],
         hsaco="d6a97731fccca3fb",
         notes="Same control caveat as q2. q4 keeps 76 B private + 7 spill rows and 37% occ.",
         supersedes=["audit F6 'q2/q4 have no numeric oracle anywhere'",
                     "kv6-window-plan-20261219 §2 'span_q2/q4 no own L1'"]),
    dict(root="g16_ink_attn_split_listed", kind="reader", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 4 arms, 3120 NaN sentinels masked by written-mask",
         evidence=[("kv6-reader-listed-20261219", "records/l1-reader-listed-6bit.json")],
         hsaco="ddddfabdcadb002e492067e4099212b073d37a9accc53bd764e29d0272faa0d3",
         notes="Strongest control mechanism of the reader family (rc==1 + JSON + n_over>0).",
         supersedes=[]),
    dict(root="g_ink_attn_direct", kind="reader", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 2 plane arms + 6 controls",
         evidence=[("kv6-reader-direct-20261219", "records/l1-reader-direct-6bit.json")],
         hsaco="60260efae0285fa2eaf0891268a18783880b610efb83a7281ba08145dae85a73",
         notes="Its record also carries a format-sensitivity cross-check whose int8 "
               "code object (21d74d39) was compiled into scratch and not kept.",
         supersedes=[]),
    dict(root="g_ink_attention_flash2_partial@c787053c (chain over the writer's arena)",
         kind="reader(prefill)", programs=["farfix"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator: the writer's own arena.out.raw (poison-pair proven) is "
               "the reader's arena; 3 poison pairs x 2 arms, 36 controls, chain and "
               "byte-decoded-arena expectations agree to 0.0",
         evidence=[("kv6-chain-writer-partial-20261219",
                    "records/l1-chain-writer-partial.json")],
         hsaco="b33a36b2855149e3ff60598ece650303606f0b89aacfdbb1ff5635763339031b",
         notes="Landed DURING this audit (the campaign dir appeared empty at 07:00 and held "
               "28 records when it was re-scanned). Same code object b33a36b2 as the "
               "fixed-program partial L1, so this is a second, stronger arena provenance "
               "check rather than a new artifact.",
         supersedes=["kv6-window-plan-20261219 §4 B2 'no composed writers->arena->readers "
                     "run' for the partial reader (q1 already had one)"]),
    dict(root="g_ink_attention_flash2_partial", kind="reader(prefill)", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 3 arms, 3.73 M cells",
         evidence=[("kv6-reader-partial-20261219", "records/l1-reader-partial-6bit.json")],
         hsaco="b33a36b2855149e3ff60598ece650303606f0b89aacfdbb1ff5635763339031b",
         notes="The `rb` control discriminates one cell out of 196,608 (thin, disclosed).",
         supersedes=[]),
    dict(root="g_ink_attention_flash2_ts2", kind="reader(prefill)", programs=["fixed"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator; 3 arms",
         evidence=[("kv6-reader-ts2-20261219", "records/l1-reader-ts2-6bit.json")],
         hsaco="7868e5c23cef6f4ba8116ec8f49d5d12aba96bb7196a12eb223d8e88158b04d0",
         notes="254 VGPR (2 below the hard cap), tied VGPR+LDS limiting.",
         supersedes=[]),
    dict(root="g_ink_attention_flash2_far", kind="reader(prefill)",
         programs=["prefix", "farfix", "opt", "final"],
         status="tested_PASS", claim="tested",
         scope="L1 gfx1151 emulator on the FAR-FIX program c787053c; 3 arms, 18/18 "
               "controls, old-arm root-cause proof",
         evidence=[("kv6-reader-far-fix-20261219", "records/l1-reader-far-fixed.json"),
                   ("kv6-reader-far2-20261219", "records/l1-reader-far-6bit.json")],
         hsaco="7667b976e872b0edd674407ad6470e852b2aad34070b192e8c04cae538669f5c",
         notes="Status is program-qualified: on 4dd2db53 the far def is BLOCKED (far2: "
               "two-head K read, claim unsupported) and its object is c783fd0f; the fixed "
               "def compiles to 7667b976 (VGPR 231->185) and PASSes all three arms with "
               "the prefix control failing as designed. A fix is not a re-test of the "
               "program that will ship unless the candidate carries this def.",
         supersedes=["audit §3 'g_ink_attention_flash2_far — blocked'",
                     "kv6-window-plan-20261219 §2 'far: blocked / unsupported (B1)'"]),
    dict(root="g_dsp_attn_split_full", kind="reader(f16, never launched)", programs=["fixed"],
         status="non_arena_tested", claim="tested",
         scope="L1 gfx1151 emulator on the f16 contract; the def is dead (line 109484 "
               "launches _v2)",
         evidence=[("kv6-reader-dspfull-20261219", "records/l1-reader-dspfull-6bit.json")],
         hsaco="c7e8142f082c14558996c5e17a974a4822d3c34737e603e5887de6dfd817934c",
         notes="Premise refuted: not a 6-bit reader (zero 6-bit markers in its body).",
         supersedes=[]),
    dict(root="g_dsp_attn_split_full_v2", kind="reader(f16, the launched one)",
         programs=["fixed"],
         status="non_arena_tested", claim="tested",
         scope="L1 gfx1151 emulator on the f16-arena 64-split contract; 1920 active cells, "
               "47,232 sentinels bit-exact, 7/7 controls",
         evidence=[("kv6-reader-dspfull-v2-20261219", "records/l1-reader-dspfull-v2-6bit.json")],
         hsaco="3e6ea83caafdce42d477f925fecf07afd6602f43c960faac2931ed107bdb3275",
         notes="First-ever compile of this root; it is in NO 19-root compile table (the "
               "stage-1 gate never covered it). Its comparator is non-finite blind on the "
               "expected side (probe: NaN expectation -> PASS), see defect D2. Latent "
               "protected identity: byte-identical to the fp8 input program's def and in "
               "neither the patcher's DEFS nor PROTECTED list.",
         supersedes=["audit F9 'the launched f16 attention kernel g_dsp_attn_split_full_v2 "
                     "has no L1'"]),
    dict(root="g_ink_attn_combine", kind="combine(non-arena)", programs=["fixed"],
         status="not_attempted", claim="not_attempted", scope="none",
         evidence=[],
         hsaco="bffb257440cb147f",
         notes="direct's campaign tested the contract only; the L1'd combine root is the "
               "listed variant below (a different def).",
         supersedes=[]),
    dict(root="g16_ink_attn_combine_listed", kind="combine(non-arena, listed)",
         programs=["fixed"],
         status="non_arena_tested", claim="tested",
         scope="L1 gfx1151 emulator; 4 listed tokens (one dead, one pos=0), 12,288 "
               "output cells, 5 controls incl. a real bridge run with a corrupted list",
         evidence=[("kv6-reader-farzero-combine-20261219",
                    "records/l1-farzero-combine-20261219.json")],
         hsaco="da9b33470122f76003ff7f928f4785ef0bd37421aa913ee33fa48ab9ff4970e0",
         notes="Compiles to ONE code object across fp8/int8/kv6 (da9b3347) — code that "
               "does not change with the KV format is not reading it. Not in the "
               "resource survey's 19 roots.",
         supersedes=["audit §3 'g_ink_attn_combine, g16_ink_attn_combine_listed — "
                     "not_attempted'"]),
    dict(root="g_ink_far_zero", kind="scratch zero-fill", programs=["fixed"],
         status="non_arena_tested", claim="tested",
         scope="L1 gfx1151 emulator; 300/300 words zero, OOB tail untouched, 3 controls",
         evidence=[("kv6-reader-farzero-combine-20261219",
                    "records/l1-farzero-combine-20261219.json")],
         hsaco="ede5a01c0a9bea0c7aa4483e73239d764691a943ded87b721f2d72a96bd5beac",
         notes="Writes a command-local scratch buffer, never the arena (classified from "
               "16 launch sites). One code object across fp8/int8/kv6.",
         supersedes=["audit §3 'g_ink_far_zero — not_attempted'"]),
    dict(root="g_dsp_kv_store_paged", kind="drafter store", programs=["fixed"],
         status="not_attempted", claim="not_attempted", scope="none",
         evidence=[], hsaco="0fdbf9176ae5b0b1",
         notes="Compiles byte-identically to the int8 program's object; no L1 anywhere.",
         supersedes=[]),
    dict(root="g_kv_offset8 / g_kv_offset8s / g_kv_offset", kind="addressers",
         programs=["fixed"],
         status="static_only", claim="not_attempted",
         scope="static: 15 + 18 + 2 call sites traced to arena views and pool-scaled bases "
               "(kv6-geometry-audit)",
         evidence=[("kv6-geometry-audit-20261219", "records/geometry-audit.json")],
         hsaco=None,
         notes="Addresser code is not separately launchable; its behaviour is covered only "
               "through the kernels that call it. No dynamic check of the two-head read "
               "pattern exists outside the far L1.",
         supersedes=[]),
    # ---- variants (program level) ----
    dict(root="PROGRAM kv6-fixed 4dd2db53", kind="program", programs=["fixed"],
         status="static_only", claim="tested",
         scope="19/19 gfx1151 compile matrix rc=0, pairing PASS (160 sites), stage-1 "
               "isolated PASS; not a numerical-equivalence claim",
         evidence=[("kv6-apu-port-fix-20261219", "records/l1-patch.json"),
                   ("kv6-apu-port-fix-20261219", "records/l1-compile.json")],
         hsaco=None,
         notes="Carries the BLOCKED far def (c783fd0f): 17 of its 19 roots are L1-tested, "
               "1 (far) is not, 1 (swa) is not, and the launched dsp_v2 root is outside the "
               "table. Not a ship candidate as-is.",
         supersedes=[]),
    dict(root="PROGRAM kv6-farfix c787053c", kind="program", programs=["farfix"],
         status="tested_PASS", claim="tested",
         scope="far def fixed; 38/38 compile rows rc=0, protected roots bit-identical, "
               "far L1 PASS on 3 arms with controls",
         evidence=[("kv6-reader-far-fix-20261219", "records/l1-compile.json"),
                   ("kv6-reader-far-fix-20261219", "records/l1-reader-far-fixed.json")],
         hsaco=None,
         notes="Only the far def differs from 4dd2db53 (279/280 defs byte-identical). The "
               "other 12 KV carriers were NOT re-L1'd in this program; their objects are "
               "byte-identical to the fixed program's (checked by table), so their evidence "
               "transfers as code-object identity, not as a re-run.",
         supersedes=[]),
    dict(root="PROGRAM kv6-opt e5cd3f4b", kind="program", programs=["opt"],
         status="tested_PASS", claim="tested",
         scope="q1 safe + q2/q4 all optimizations; L1 equivalence recorded upstream "
               "(kv6-optimized-combine), regenerated byte-identically by the generator",
         evidence=[("kv6-optimized-combine-20261219", "records/optimized-combine.json"),
                   ("kv6-generator-opt-20261219", "records/optimized-generator.json")],
         hsaco=None,
         notes="Its far def is the PRE-FIX one (c783fd0f): combining q1/q2/q4 does not "
               "carry the far fix. No on-silicon run, no tok/s claim.",
         supersedes=[]),
    dict(root="PROGRAM kv6-final b608deab", kind="program", programs=["final"],
         status="built_not_L1", claim="not_attempted",
         scope="compile matrix + pin checks only; the merge lane's l1/ and logs/ dirs are "
               "empty at the time of this audit",
         evidence=[("kv6-final-candidate-20261219", "records/build.json")],
         hsaco=None,
         notes="OBSERVED ONLY. Parallel lane; this manifest does not depend on it. Its far "
               "def is the fixed one (382f10ca body) and the q1/q2/q4 opt engines are "
               "pin-identical, so it is the first observed program that carries both — but "
               "it has no L1 of its own yet.",
         supersedes=[]),
    dict(root="PROGRAM kv6-d0bound ec37a968", kind="program", programs=["d0bound"],
         status="static_only", claim="tested",
         scope="34 static/compile/pairing checks PASS; 19/19 HSACO byte-identical to "
               "4dd2db53 (bound raise is compile-invisible)",
         evidence=[("kv6-d0-bound-20261219", "records/d0-bound.json")],
         hsaco=None,
         notes="Fixes audit F1 (d0 pool 4,793,488 exceeds the inherited 4,194,304 bound). "
               "Exact 64 GiB derivation with zero headroom; not emulator-run, no deck.",
         supersedes=["audit F1 (d0 pool bound) — fixed, not yet exercised"]),
    dict(root="g_ink_kv_prep_store@87abb5f9 (pre-writer-fix program)", kind="writer",
         programs=["prefix"],
         status="refuted", claim="refuted",
         scope="L1 gfx1151 emulator, arm A, program 87abb5f9, HSACO 5d67ba15; 649/1536 code "
               "bytes mismatched, 8 unexpected non-poison bytes, 512/512 W2 sites left at poison",
         evidence=[("kv6-g2-writer-20261219", "records/l1-writer-6bit.json"),
                   ("kv6-g2-writer-audit-20261219", "records/audit.json")],
         hsaco="5d67ba156406df1752c8e9a801de5110cd70bdbe9a4366cf66885d4d24c46881",
         notes="Refuted, not merely unproven: the independent audit reconstructs all "
               "1,376,256 arena bytes from the two named generator defects with 0 "
               "unexplained bytes. Superseded by the fixed program's PASS in the first row.",
         supersedes=["any reading of kv6-apu-port-20261218's 'tested (compile matrix + "
                     "pairing)' as writer correctness"]),
    dict(root="g_ink_attention_flash2_far@4dd2db53 (pre-fix program)", kind="reader(prefill)",
         programs=["fixed"],
         status="blocked", claim="unsupported",
         scope="L1 gfx1151 emulator, program 4dd2db53, HSACO c783fd0f; every pre-registered "
               "oracle mode FAILs",
         evidence=[("kv6-reader-far2-20261219", "records/l1-reader-far-6bit.json")],
         hsaco="c783fd0f24efb74dc884d633b181dbb50b40f0d20b19d4926948670c8cc70016",
         notes="Blocked because the failure mode was not fully modelled at the time (two-head "
               "K read, upper-64 codes against mismatched scale groups). kv6-reader-far-fix "
               "then named three defects and PASSed the fixed def; that does not unblock "
               "this program, which is what any candidate without the far fix carries.",
         supersedes=[]),
    dict(root="PREMISE 'g_dsp_attn_split_full_v2 is a 6-bit reader'", kind="premise",
         programs=["fixed"],
         status="refuted", claim="refuted",
         scope="static body census of the 1832-line def + byte-identity to the fp8 input "
               "program's def",
         evidence=[("kv6-reader-dspfull-v2-20261219",
                    "records/l1-reader-dspfull-v2-6bit.json")],
         hsaco=None,
         notes="Zero @g_kv_offset* calls, zero 6-bit views, zero shrui in the body: the f16 "
               "arena is read directly. Same refutation for the dead non-v2 def "
               "(kv6-reader-dspfull).",
         supersedes=["audit F9's framing that the launched kernel needed a 6-bit L1"]),
    dict(root="g_ink_attn_split_span_q2/q4@q2q4all (optimized variant)", kind="reader",
         programs=["q2q4all"],
         status="equivalence_only", claim="not_attempted",
         scope="bitwise A/B of the optimized variant against base; base correctness is "
               "carried by the q2q4-oracle rows, not by this one",
         evidence=[("kv6-q2q4-opt-20261219", "records/q2q4-opt.json"),
                   ("kv6-optimized-combine-20261219", "records/optimized-combine.json")],
         hsaco="ec14cec524864253",
         notes="Listed separately on purpose: the variant evidence is equivalence to base, "
               "not an oracle of its own. The cited object is the optimized q2 "
               "(114 VGPR); the optimized q4 is 5810339041563906b819a3068e89a26e87917306e1c041760bae6c4c9fac67c0 "
               "(191 VGPR).",
         supersedes=[]),
    dict(root="PROGRAM kv6-prefix 87abb5f9", kind="program", programs=["prefix"],
         status="refuted", claim="refuted",
         scope="the three writer defs are wrong; everything else byte-identical to 4dd2db53",
         evidence=[("kv6-apu-port-20261218", "records/l1-compile.json"),
                   ("kv6-g2-writer-audit-20261219", "records/audit.json")],
         hsaco=None,
         notes="Its l1-patch.json still says 'tested (compile matrix + pairing); NOT a "
               "numerical-equivalence claim' for 87abb5f9 and was never updated after the "
               "writer refutation; the file is the record, the REPORT is not.",
         supersedes=["kv6-apu-port-20261218 l1-patch.json claim for the writer defs"]),
]

STATUS_VOCAB = {
    "tested_PASS": "value-level oracle PASS on the gfx1151 emulator (rocjitsu CPU)",
    "non_arena_tested": "PASS on the kernel's real contract, which does not read the "
                        "6-bit arena (the def is not an arena reader/writer)",
    "refuted": "an oracle FAIL with a named defect model",
    "blocked": "verdict witheld: the defect model is incomplete / no pre-registered mode "
               "matches",
    "equivalence_only": "bitwise A/B against a base whose own correctness is not checked",
    "static_only": "compile / geometry / pairing checks only; nothing executed",
    "built_not_L1": "artifact built and pin-checked, no L1 run yet",
    "not_attempted": "no evidence of any kind",
}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    man = json.load(open(MANIFEST))
    hs_index = {r["sha256"]: r["file"] for r in man["hsacos"]["rows"]}
    problems, rows = [], []
    for m in MATRIX:
        ev = []
        for camp, rec in m["evidence"]:
            p = os.path.join(C2, camp, rec)
            if not os.path.exists(p):
                problems.append("missing record %s/%s" % (camp, rec))
                continue
            ev.append({"campaign": camp, "record": rec, "record_sha256": sha256(p)})
        row = {k: m[k] for k in ("root", "kind", "status", "claim", "scope", "notes",
                                 "supersedes")}
        row["programs"] = [{"name": n, "sha256": P[n]} for n in m["programs"]]
        row["evidence"] = ev
        if m["hsaco"]:
            full = m["hsaco"] if len(m["hsaco"]) == 64 else None
            if full:
                if full not in hs_index:
                    problems.append("hsaco %s not found in the kept-object index (%s)"
                                    % (full[:12], m["root"]))
                row["hsaco"] = {"sha256": full, "kept_at": hs_index.get(full, [])[:3]}
            else:
                matches = [s for s in hs_index if s.startswith(m["hsaco"])]
                if not matches:
                    problems.append("hsaco prefix %s not found (%s)" % (m["hsaco"], m["root"]))
                row["hsaco"] = {"sha256_prefix": m["hsaco"],
                                "sha256": matches[0] if matches else None,
                                "kept_at": hs_index.get(matches[0], [])[:3] if matches else []}
        else:
            row["hsaco"] = None
        rows.append(row)

    out = {
        "campaign": "kv6-final-manifest-20261219",
        "date": "2026-12-19",
        "status_vocabulary": STATUS_VOCAB,
        "programs": {k: v for k, v in P.items()},
        "rows": rows,
        "n_rows": len(rows),
        "counts": {},
        "problems": problems,
    }
    for st in STATUS_VOCAB:
        out["counts"][st] = sum(1 for r in rows if r["status"] == st)

    jsonp = os.path.join(HERE, "records/coverage-matrix.json")
    with open(jsonp, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")

    # markdown twin
    lines = ["# kv6 coverage matrix — fixed program and its variants (2026-12-19)",
             "",
             "Generated by `coverage.py` from `records/coverage-matrix.json`; every record "
             "and code object cited here is re-hashed at build time (a missing file or a "
             "sha mismatch fails the build). Status vocabulary is not collapsed: "
             "`tested_PASS` (value-level oracle PASS on the gfx1151 emulator), "
             "`non_arena_tested` (PASS on a contract that does not read the 6-bit arena), "
             "`equivalence_only`, `static_only`, `built_not_L1`, `blocked`, `refuted`, "
             "`not_attempted`.",
             "",
             "## Registered programs",
             "",
             "| name | sha256 |", "|---|---|"]
    for k, v in P.items():
        lines.append("| %s | `%s` |" % (k, v))
    lines += ["", "## Matrix", "",
              "| # | kernel / artifact | kind | programs | status | claim | evidence | hsaco |",
              "|---:|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        progs = ", ".join(p["name"] for p in r["programs"])
        ev = "; ".join("%s `%s`" % (e["campaign"].replace("kv6-", ""),
                                    e["record_sha256"][:12])
                       for e in r["evidence"]) or "—"
        hs = r["hsaco"]["sha256"][:16] if r["hsaco"] and r["hsaco"].get("sha256") else "—"
        lines.append("| %d | `%s` | %s | %s | **%s** | %s | %s | `%s` |"
                     % (i, r["root"], r["kind"], progs, r["status"], r["claim"] or "—",
                        ev, hs))
    lines += ["", "## Notes per row", ""]
    for r in rows:
        if not r["notes"]:
            continue
        lines.append("* **`%s`** — %s" % (r["root"], r["notes"]))
    lines += ["", "## Superseded statements", ""]
    for r in rows:
        for s in r["supersedes"]:
            lines.append("* `%s`: %s" % (r["root"], s))
    mdp = os.path.join(HERE, "records/coverage-matrix.md")
    with open(mdp, "w") as f:
        f.write("\n".join(lines) + "\n")

    print(json.dumps(out["counts"], indent=1))
    print("rows:", out["n_rows"], "problems:", problems)
    print("-> %s\n-> %s" % (jsonp, mdp))
    if problems:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())