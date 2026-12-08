#!/usr/bin/env python3
"""analyze.py — the pre-registered statistic for `apu-d7-width-20261208`.

Question (task): is the speculation gain of the deployed APU program **width**, or is it branching? The
window is deck-only — the SAME `llm.loom` (`c8ab834b…`) served at `draft_depth 3` (arm A, the live
production deck) versus the SAME program at `draft_depth 7` (arm B, this window's render). Nothing else
on the host is touched.

This file is the ONE home of the rule set: the arm table, the depth table, the prompt builder, the MDE,
the pool abort margin, the verdict rules and the renderer. `window.py` imports it and adds only the SSH
probes, so a rule cannot exist in the driver that the registration does not carry (the ancestor
`apu-d3-accounting-20261208` states the same rule; the ancestor before it, `apu-deployed-d3-decode-20260
707`,
is where the decode statistic and the MDE come from). Per `lean-kernel/AGENTS.md` trap 20 the decision is
computed HERE and the report pastes this script's output — never a mean of means.

    analyze.py <runs.jsonl>            # render the window's results (the thing the REPORT pastes)
    analyze.py <runs.jsonl> --json     # also write summary.json next to it
    analyze.py --selftest              # off-box fixtures for both verdict directions, then exit

Record format (one JSON object per line, as written by window.py — one record per depth per block):

    {"block": 1, "arm": "A", "depth": "D32", "metric": "decode_tps", "value": 35.98,
     "prompt_tokens": 38450, "cached_tokens": 36864, "ct_8": 8, "ct_256": 135, "new_tokens": 127,
     "wall_8": 1.23, "wall_256": 4.76, "ttft_s": 1.23, "leg_walls": [...], "leg_errors": [...],
     "leg_finish_reasons": [...], "prompt_sha256": "...", "salt": "7a4704b35727",
     "ts": "2026-12-08T20:00:00Z", "void_reason": null,
     "acceptance": {"proposed": null, "accepted": 70},          # /metrics delta; see ACCEPTANCE_NOTE
     "pool": {"before_gib": 3.16, "after_gib": 3.16, "committed_before_gib": 23.97,
              "committed_after_gib": 23.97, "workspace_free_before_bytes": ...,
              "workspace_free_after_bytes": ..., "registration_before": "ready",
              "registration_after": "ready", "limit_gib": 64.0, "peak_after_gib": 30.2},
     "vram": {"used_bytes": ..., "total_bytes": ...},
     "dmesg_gpu_events": 0, "guard_actions": {"trim": 0, "pin": 0, "restart": 0}}
"""
import hashlib
import json
import math
import os
import re
import statistics
import sys

WINDOW = "apu-d7-width-20261208"

# ------------------------------------------------------------------ arms, program, serve route (§2)

# ONE program, two decks — the program identity IS the window (deck-only, task boundary).
PROGRAM_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
PACKAGE = "/home/austinsr/models/Inkling-attnv2-pool64"
SERVE_TOOL = "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh"
SERVE_TOOL_SHA = "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10"
MEMORY_BYTES = "64gib"
HOST_SSH = "austinsr@192.168.6.143"
HOST_NAME = "strix-play"
URL = "http://192.168.6.143:8402"

ARMS_META = {
    "A": {"label": "deployed Inkling-attnv2-pool64 @ draft_depth 3  (live service at window start)",
          "short": "d3", "draft_depth": 3, "width": 4, "pkg": PACKAGE,
          "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
          "deck_sha": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
          "model": "inkling-apu-pool64-d3-rebased", "llm_sha": PROGRAM_SHA,
          "probe_timeout_s": 900},
    "B": {"label": "deployed Inkling-attnv2-pool64 @ draft_depth 7  (this window's deck render)",
          "short": "d7", "draft_depth": 7, "width": 8, "pkg": PACKAGE,
          "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d7-rebased.json",
          "deck_sha": "f1491be605889fbb9020b3df8f6ba2f9c35297c5a18067d0b72cb38587272b15",
          "model": "inkling-apu-pool64-d7-rebased", "llm_sha": PROGRAM_SHA,
          "probe_timeout_s": 2400},
}
ARMS = ("A", "B")

# The workspace copies of the two deck texts, and their hashes. The window serves the ON-BOX decks
# (`ARMS_META[arm]["deck"]`) but the bytes it serves must be reproducible from the repo: the d3 text is
# the archived source the d7 text was rendered from (`mkdeck.py`), and the d7 text is `mkdeck.py render`
# output. `stage.sh` refuses to stage a file whose sha is not the one registered here, and
# `mkdeck.py verify` re-derives it from the d3 source rather than trusting the file.
WORKSPACE_DECKS = {
    "A": "deck-inkling-apu-pool64-d3-rebased-arm-A.json",
    "B": "deck-inkling-apu-pool64-d7-rebased.json",
}

# ------------------------------------------------------------------ the registered document set (§3)
# Every document the registration cites, with the sha256 of the file that carries it. `window.py
# --prereg-check` verifies this table against PREREGISTRATION.md AND against the files, so the document
# cannot register a value the code does not have — the ancestor's CAUSE6 defect (a registered deriver
# hash its own generator did not produce) is the failure this table exists to make impossible.
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))      # .../loom-optimized (tools/c2/<win> -> repo root)
DOCUMENTS = {
    # the server document this window's arm A is drawn from (the d3-only registration, committed)
    "documents.source_server_doc": "docs/dspark-draft8-verdict.md",
    # the ancestor window the statistic, the MDE and the block plan come from
    "documents.ancestor_window_dir": "tools/c2/apu-deployed-d3-decode-20261207",
    "documents.ancestor_analyzer": "tools/c2/apu-deployed-d3-decode-20261207/analyze.py",
    "documents.ancestor_protocol": "tools/c2/apu-deployed-d3-decode-20261207/PROTOCOL.md",
    "documents.ancestor_report": "tools/c2/apu-deployed-d3-decode-20261207/REPORT.md",
    "documents.ancestor_run": "tools/c2/apu-deployed-d3-decode-20261207/results/20261207T180901Z",
    # the generator the arm-B text is rendered by, and this window's own three files
    "documents.generator": "tools/c2/apu-d7-width-20261208/mkdeck.py",
    "documents.prereg": "tools/c2/apu-d7-width-20261208/PREREGISTRATION.md",
    "documents.analyzer": "tools/c2/apu-d7-width-20261208/analyze.py",
    "documents.executor": "tools/c2/apu-d7-width-20261208/window.py",
    "documents.stager": "tools/c2/apu-d7-width-20261208/stage.sh",
}

# Hashes the registration carries that no local file can be recomputed from: the program and the serve
# tool live on strix-play, and the arm-B deck's on-box hash is asserted before the deck is staged.
FIXED_SHA256 = {
    "package.llm.loom_sha256": PROGRAM_SHA,
    "package.llm.loom_md5": "27379ad1643cdfa0f655391afabfc464",
    "package.prepare.loom_sha256": "3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb",
    "package.prepare.loom_md5": "0257874e0572d339f3382bcfca59a262",
    "serve_tool_sha256": SERVE_TOOL_SHA,
    "served_binary": "/home/austinsr/loom03/bin/loom-serve",   # read from the live unit's ExecStart
}


# Values an earlier draft of PREREGISTRATION.md registered and this one replaces. They are kept here (and
# therefore in the block) so the replacement is checkable rather than prose: `check_prereg` accepts a hash
# only if the code registers it. The ancestor's `CAUSE6` was a registered deriver hash its own generator
# did not produce; listing the superseded values is how this window says so without deleting the record.
SUPERSEDED = {
    "superseded.server_doc.serve_tool_md5": "94622784a91a029c9a5aa0165ec9c075",   # /opt/loom/venv03/...
    "superseded.server_doc.arm_B_deck_sha":
        "87c4c8ebb162299368d41f59857975c5021927a0c95d0438317f6a64b4544da5",       # -> arms.B.deck_sha
    "superseded.server_doc.deriver_md5": "668f0a411f32794e0f5a584621dc76d8",       # -> documents.generator
    "superseded.server_doc.D132_expected_prompt_tokens": "132378",                 # -> 132026
}


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def md5_file(path):
    with open(path, "rb") as fh:
        return hashlib.md5(fh.read()).hexdigest()


def reg():
    """The flat key:value registration `--render-registration` prints and `--prereg-check` compares the
    document against. Every value is either a constant in this file or a hash computed from a file in the
    repo — the ancestor's CAUSE6 defect (a registered deriver hash its own generator did not produce) is
    the failure this makes impossible. `documents.prereg` names the document but never its own hash
    (a file cannot contain its own digest), so the document's hash is printed by the CLI, not embedded."""
    out = {
        "window": WINDOW,
        "host.ssh": HOST_SSH, "host.name": HOST_NAME, "host.url": URL,
        "package": PACKAGE, "serve_tool": SERVE_TOOL, "memory_bytes": MEMORY_BYTES,
        "mde.depth": repr(MDE_DEPTH), "mde.composite": repr(MDE_COMPOSITE),
        "pool.abort_committed_gib": repr(POOL_ABORT_COMMITTED_GIB),
        "pool.limit_gib": repr(POOL_LIMIT_GIB),
        "pool.stop_cached_gib": repr(POOL_STOP_CACHED_GIB),
        "block_plan.A": str(BLOCK_PLAN["A"]), "block_plan.B": str(BLOCK_PLAN["B"]),
    }
    out.update(FIXED_SHA256)
    out.update(SUPERSEDED)
    for arm, a in ARMS_META.items():
        for k in ("label", "short", "draft_depth", "width", "pkg", "deck", "deck_sha", "model",
                  "llm_sha", "probe_timeout_s"):
            out["arms.%s.%s" % (arm, k)] = str(a[k])
    for depth in DEPTHS:
        reps, expected, tier, budget = DEPTH_SPEC[depth]
        out["depths.%s.reps" % depth] = str(reps)
        out["depths.%s.expected_prompt_tokens" % depth] = str(expected)
        out["depths.%s.tier_s" % depth] = repr(tier)
        out["depths.%s.budget_s" % depth] = str(budget)
        out["depths.%s.metric" % depth] = METRIC[depth]
        out["depths.%s.builder" % depth] = "analyze.py:prompt_for"
    for arm, name in WORKSPACE_DECKS.items():
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            out["workspace_decks.%s" % arm] = name
            out["workspace_decks.%s.sha256" % arm] = sha256_file(p)
            out["workspace_decks.%s.md5" % arm] = md5_file(p)
    for key, rel in DOCUMENTS.items():
        out[key] = rel
        p = os.path.join(REPO, rel)
        if key == "documents.prereg":
            continue          # a file cannot carry its own digest; check_prereg prints it instead
        if os.path.isfile(p):
            out["%s.sha256" % key] = sha256_file(p)
            out["%s.md5" % key] = md5_file(p)
    return out


def render_registration():
    """The machine-readable registration: the `key: value` block `PREREGISTRATION.md` embeds verbatim
    between the markers, and the thing `--prereg-check` diffs the document against. Everything in it is a
    constant in this file or a hash computed from a repo file, so the document and the code cannot disagree
    the way the ancestor's prose and code did. `documents.prereg` names the document but never carries its
    own hash (a file cannot contain its own digest); `--prereg-check` prints that hash."""
    return ("<!-- REGISTERED-BEGIN -->\n%s\n<!-- REGISTERED-END -->"
            % "\n".join("%s: %s" % (k, v) for k, v in sorted(reg().items())))


def check_prereg(path):
    """Verify PREREGISTRATION.md against `reg()`: the embedded block must match key for key, and every
    40-hex sha the document mentions must be one the code knows. A single drift is a named FAIL."""
    text = open(path).read()
    ok, notes = True, []
    m = re.search(r"<!-- REGISTERED-BEGIN -->\n(.*?)\n<!-- REGISTERED-END -->", text, re.S)
    if not m:
        return False, ["PREREG has no <!-- REGISTERED-BEGIN --> block"]
    want = reg()
    have = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            have[k.strip()] = v.strip()
    known = set(want.values())
    for value in re.findall(r'"([0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64})"', m.group(1)):
        known.add(value)
    for k in sorted(set(want) - set(have)):
        ok = False
        notes.append("MISSING from PREREG: %s = %s" % (k, want[k]))
    for k in sorted(set(have) - set(want)):
        ok = False
        notes.append("UNKNOWN key in PREREG: %s = %s" % (k, have[k]))
    for k in sorted(set(have) & set(want)):
        if have[k] != want[k]:
            ok = False
            notes.append("MISMATCH %s: PREREG says %r, analyze.py registers %r" % (k, have[k], want[k]))
    for sha in set(re.findall(r"(?<![0-9a-f])([0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64})(?![0-9a-f])", text)):
        if sha not in known:
            ok = False
            notes.append("PREREG cites %s which analyze.py does not register" % sha[:48])
    return ok, notes

# ------------------------------------------------------------------ the width contract (§3, the finding)
# Every line here was read off the two program files the live service loads, on strix-play
# (/home/austinsr/models/Inkling-attnv2-pool64/program/, prepare.loom sha
# 3450779e6f3517edbaa01927edea53a9581d3ac2c75e68adfa48dd6f08dc1cfb), and is quoted verbatim so the
# report's claim about the maximum depth is a read-back and not an argument.
WIDTH_CONTRACT = [
    ("prepare.loom:95", "%depth_ok = scalar.cmpi ule, %draft_depth, %c7_i32 : i32",
     "the validator: draft_depth must be <= 7 (the task quotes this as `@require draft_depth <= 7`; "
     "the executed form on the APU package is the cmpi feeding %mode_ok at :96)"),
    ("prepare.loom:136", "%width = scalar.addi %depth64, %c1_w : i64",
     "the mapping the task asks for: width = draft_depth + 1 (%depth64 is %draft_depth extended at :134)"),
    ("prepare.loom:139,211,234,265", "%width_key = global.load @width_key  ->  "
     "@config_i64(%pstage|@vstage|@gvstage, %width_key, %width)",
     "that width is what the propose/verify/gated-verify stages are configured with, so the kernel's "
     "width argument and the deck's draft_depth are not independent"),
    ("prepare.loom:293,309", "@config_i64(%pstage_d1, %width_key, %c2_a64)",
     "the depth-1 fast path passes width = 2 for draft_depth 1 — the same depth+1 rule, spelled out"),
    ("llm.loom:86992", "config.decl @llm.width : %value: index where [range(%value, 2, 8)]",
     "the declaration the value above is checked against: width in [2,8], so depth 7 -> width 8 is the "
     "largest legal pairing and depth 8 would need width 9"),
    ("llm.loom:58103", "%length_b = scalar.assume %length32 [range(%length32, 1, 8)] : i32",
     "g_spec_accept's own contract on the span length it walks (r..r+width-1, kernel at :58043) — the "
     "same closed interval, max 8"),
    ("llm.loom:58097-58098", "scf.for %w = [%c2 to %c10 step %c1] { %wb = index.assume %w "
     "[range(%w, 2, 9)] : index",
     "the syntax proof the task's `[1,8)` reading needs: this loop enumerates 2..9 (scf.for's upper bound "
     "is exclusive) and its assume is range(%w, 2, 9) — an over-tensor index assume covering 2..9 "
     "proves range(low, high) is INCLUSIVE of high. An exclusive range(2,9) would exclude the index 9 "
     "the loop body stores at"),
    ("llm.loom:86994 + prepare.loom:142", "config.decl @llm.gated : %value: index where "
     "[range(%value, 0, 1)]  /  %gated_on = scalar.constant 1 : i64",
     "the second inclusivity proof, independent of the first: a boolean config declared range(0,1) whose "
     "value the SDK sets to 1, so the high bound cannot be exclusive"),
]
WIDTH_CONTRACT_VERDICT = (
    "width = draft_depth + 1 (prepare.loom:136); the kernel's own contract is width in [1,8] "
    "(llm.loom:58103) and the config it feeds is declared [2,8] (llm.loom:86992); the validator caps "
    "draft_depth at 7 (prepare.loom:95). The three agree: the MAXIMUM LEGAL DEPTH IS 7 and 7 does NOT "
    "place width outside the kernel's assume (7+1 = 8 = the assume's upper bound). The task brief's "
    "`[1,8)`, i.e. width <= 7, misreads Loom's range syntax — Loom's range(low, high) is inclusive "
    "(proved twice above), which is why the brief's own recommended arm (d7) is nevertheless correct.")

# ------------------------------------------------------------------ depths, MDE, pool margin (§4, §5)

DEPTHS = ("D32", "D132")
METRIC = {"D32": "decode_tps", "D132": "decode_tps"}
FILLER = "The quick brown fox jumps over the lazy dog. "          # 45 B == 12 tokens
FILLER_OFFSETS = [0, 4, 11, 17, 21, 27, 32, 36, 40]              # word rotations (gate 3's rule)
INSTRUCTION = "Reply with a short sentence about foxes."
DEPTH_SPEC = {
    # id: (reps of FILLER, expected prompt_tokens, tier wall s, abort budget s = 3x tier)
    "D32": (3202, 38426, 30.0, 90),
    "D132": (11002, 132026, 114.0, 345),
}
EXPECTED_TOKENS = {k: v[1] for k, v in DEPTH_SPEC.items()}
TIER_S = {k: v[2] for k, v in DEPTH_SPEC.items()}
BUDGET_S = {k: v[3] for k, v in DEPTH_SPEC.items()}
TOKEN_TOL = 0.01                     # trap 44: a run >1 % off its registered token count is void

# §5 MDE — carried from apu-deployed-d3-decode-20261207/analyze.py:44-45, which derived it from
# AGENTS trap 21 (within-session repeatability sigma ~= 2.5 %) with n = 2 pairs per depth:
# sigma/sqrt(n) * 2-sided ~ 1.96 * 2.5 / sqrt(2) = 3.5 % composite, 7 % per depth.
MDE_DEPTH = 0.07
MDE_COMPOSITE = 0.035

# §6 the pool abort margin the task registers: abort and restore above this `committed`.
# The live d3 service reads committed 23.97 GiB / cached 3.16 GiB against a 64.0 GiB limit at the
# window's preflight (the task quotes 34.72 GiB; the guard trims it between rounds, so both numbers are
# real at different instants — the registered ceiling is a fixed 44.0 GiB, 20 GiB below the limit, and
# trap 45's 21.4 GiB `cached` signature is an order of magnitude below the ceiling it killed).
POOL_ABORT_COMMITTED_GIB = 44.0
POOL_LIMIT_GIB = 64.0
# The ancestor's cached-based stop rule is kept as a second, independent trip (trap 45's own signature).
POOL_STOP_CACHED_GIB = 10.0

# §7 the acceptance note the task requires (`docs/50 row 34`: /metrics omits draft_proposed_tokens).
ACCEPTANCE_NOTE = (
    "acceptance RATE is unobtainable at depth > 0: /metrics schema 2 exports `draft_accepted_inputs` "
    "without `draft_proposed_tokens` (docs/50 row 34; the same asymmetry the d3 window recorded in its "
    "Amend 2). What is recorded is the accepted counter delta per probe, and the reconstruction the "
    "LoopSeer doc used: tokens/step = generated / (generated - accepted), labelled as a reconstruction, "
    "never printed as a measured acceptance rate.")

# §8 block plan — the ancestor's rule: the arm live at window start takes blocks 1 and 4, block 4 being
# its post-restore measurement; the other arm takes 2 and 3. The live arm here is d3 = A, so A B B A.
BLOCK_PLAN = {"A": (1, 4), "B": (2, 3)}
BLOCK_ORDER = sorted([(b, a) for a, bs in BLOCK_PLAN.items() for b in bs])   # [(1,A),(2,B),(3,B),(4,A)]

# §5b registered context — every figure the report quotes about OTHER windows lives here (AGENTS §9b:
# derive or cite, never type).
PRIOR_RECORDS = {
    "d3_vs_d0": {
        "source": "apu-deployed-d3-decode-20261207 results/20261207T180901Z/analysis.txt (VERDICT SHIP)",
        "D32": {"A": [35.98, 35.98], "B": [45.86, 40.34], "ratio": 1.1979, "delta_pct": 19.79},
        "D132": {"A": [25.91, 25.76], "B": [34.77, 35.20], "ratio": 1.3542, "delta_pct": 35.42},
        "composite": 1.2737,
        "note": "the arm-A half of that window IS this window's arm A: the same deck, the same program, "
                "and this window re-measures it in blocks 1 and 4"},
    "d3_tokens_per_step": {
        "source": "docs/LOOPSEER-ASSESSMENT-20261208.md:234 (derived from the same run: 211 accepted "
                  "draft_accepted_inputs 29->240 against 454 generated tokens on the d3 arms)",
        "value": 1.87, "paper_table1": 3.58, "paper_table2_r3": 3.27,
        "note": "this window re-derives the number at depth 7 and compares both"},
    "loopseer_decomposition": {
        "source": "docs/LOOPSEER-ASSESSMENT-20261208.md (arXiv:2612.10513 read against our program; the "
                  "doc's own retraction of the 2.37x cell: ours is 2.09x Table 1, 2.20-2.31x Table 22)",
        "chain_w8_tps": 296.0, "paper_tps": 315.0, "ar_tps": None, "share_of_gain_pct": 88.0,
        "note": "'an aligned linear chain at W=8 already reaches 296.0 of the paper's 315.0 tok/s — 88 % "
                "of the gain over autoregressive is width, not branching'. Our drafter already reads "
                "target features (@llm_dflash_warm fuses taps [5,23,41,48], the paper's R=3 layout), so "
                "mechanisms (a) and (c) are worth ~0 for us and W=8 is the only lever left"},
    "live_pool_preflight": {
        "source": "read on strix-play before the window (server.resources.pools[0].memory.retained, "
                  "64 GiB limit): committed 23.972061 GiB, cached 3.155777, peak 30.222061, "
                  "released 9.765285, models [inkling-apu-pool64-d3-rebased], registration ready",
        "committed_gib": 23.972061, "cached_gib": 3.155777,
        "note": "the task quotes 34.72 GiB committed; loom-pool-guard-apu trims every ~20 s "
                "(journal action=trim http=200 committed=23.97->cached=3.16), so the steady-state read is "
                "the one recorded here and the task's figure is quoted alongside it"},
}

VERDICTS = ("SHIP-width", "REJECT-width", "IND")


# ------------------------------------------------------------------ the registered prompt builder

def salt_for(runid, block, arm):
    """The registered salt rule: sha256('<window>:<runid>:<block><arm>')[:12]."""
    return hashlib.sha256(("%s:%s:%d%s" % (WINDOW, runid, block, arm)).encode()).hexdigest()[:12]


def prompt_for(runid, block, arm, depth):
    """The ONE prompt builder the driver uses and the analyzer re-derives (gate 3's rule, reused: the
    salt goes in FRONT of the filler so the prefix cache cannot serve a previous round, and the filler is
    rotated by four hex characters of the salt — two characters spread over nine offsets collide)."""
    reps, expected, _tier, _budget = DEPTH_SPEC[depth]
    salt = salt_for(runid, block, arm)
    off = FILLER_OFFSETS[int(salt[0:4], 16) % len(FILLER_OFFSETS)]
    rotated = FILLER[off:] + FILLER[:off]
    text = ("[%s run %s block %d arm %s salt %s]\n" % (WINDOW, runid, block, arm, salt)) + rotated * reps
    return text, salt, expected


def prompt_sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


# ------------------------------------------------------------------ schema gate

REQUIRED = ("block", "arm", "depth", "metric", "value", "prompt_sha256", "salt")


def validate(r):
    """Refuse a record by name rather than crash later; the same gate for disk-loaded and inline runs."""
    for k in REQUIRED:
        if k not in r:
            raise SystemExit("analyze: record missing key %r: %s" % (k, json.dumps(r)[:200]))
    if r["depth"] not in DEPTHS:
        raise SystemExit("analyze: unknown depth %r" % r["depth"])
    if r["arm"] not in ARMS:
        raise SystemExit("analyze: unknown arm %r" % r["arm"])
    if r["metric"] != METRIC[r["depth"]]:
        raise SystemExit("analyze: depth %s wants metric %s, got %s"
                         % (r["depth"], METRIC[r["depth"]], r["metric"]))
    return r


def load_runs(path):
    with open(path) as fh:
        text = fh.read().strip()
    if not text:
        raise SystemExit("analyze: %s is empty" % path)
    try:
        doc = json.loads(text)
        runs = doc["runs"] if isinstance(doc, dict) and "runs" in doc else [doc]
    except ValueError:
        runs = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(runs, dict):
        runs = [runs]
    return [validate(r) for r in runs]


# ------------------------------------------------------------------ per-record checks

def classify_token_count(rec):
    """trap 44: the depth is defined by the prompt's byte count, so the API-reported token count is
    checked against the registered expectation before the record is usable."""
    if rec.get("prompt_tokens") is None:
        return "void", None
    exp, got = EXPECTED_TOKENS[rec["depth"]], rec["prompt_tokens"]
    dev = abs(got - exp) / float(exp) if exp else 1.0
    return ("ok" if dev <= TOKEN_TOL else "void"), round(dev * 100, 3)


def classify_prompt(rec, runid):
    """Gate 3's lesson: a record must carry the prompt the registered rule produces, not a prompt that
    merely looks right. Returns (ok, detail) — a mismatch is a harness defect, reported as void."""
    if not runid:
        return True, "no runid supplied: prompt re-derivation skipped"
    want, salt, _ = prompt_for(runid, rec["block"], rec["arm"], rec["depth"])
    if rec.get("salt") != salt:
        return False, "salt %s != the registered %s" % (rec.get("salt"), salt)
    if rec.get("prompt_sha256") != prompt_sha(want):
        return False, "prompt sha %s != the sha the registered builder produces" % \
                      str(rec.get("prompt_sha256"))[:12]
    return True, "ok"


def acceptance_pct(acceptance):
    """accepted/proposed when the SDK exports both; None when it exports only the numerator (d0 arms and
    every arm at depth > 0 on this SDK — see ACCEPTANCE_NOTE)."""
    if not acceptance:
        return None
    proposed, accepted = acceptance.get("proposed"), acceptance.get("accepted")
    if not proposed or accepted is None:
        return None
    return round(100.0 * accepted / proposed, 2)


def tokens_per_step(rec):
    """The LoopSeer reconstruction (docs/LOOPSEER-ASSESSMENT-20261208.md:295):
    tokens/step = generated / (generated - accepted). Labelled a reconstruction, never a measurement:
    the denominator is inferred, because /metrics carries no draft_proposed_tokens."""
    gen, acc = rec.get("new_tokens"), (rec.get("acceptance") or {}).get("accepted")
    if gen is None or acc is None or gen - acc <= 0:
        return None
    return round(gen / float(gen - acc), 3)


def _raises_systemexit(fn):
    """True when fn() refuses the way the analyzer is supposed to refuse: by name, via SystemExit."""
    try:
        fn()
    except SystemExit:
        return True
    return False


def collect(runs, runid=None):
    by, notes = {}, []
    for r in runs:
        validate(r)
        ok_p, detail_p = classify_prompt(r, runid)
        status, dev = classify_token_count(r)
        if r.get("void_reason"):
            notes.append("VOID block=%s arm=%s depth=%s: %s"
                         % (r["block"], r["arm"], r["depth"], r["void_reason"]))
            continue
        if status == "void":
            notes.append("VOID block=%s arm=%s depth=%s prompt_tokens=%s (expected %s, %.3f%% off)"
                         % (r["block"], r["arm"], r["depth"], r.get("prompt_tokens"),
                            EXPECTED_TOKENS[r["depth"]], dev))
            continue
        if not ok_p:
            notes.append("VOID block=%s arm=%s depth=%s prompt: %s"
                         % (r["block"], r["arm"], r["depth"], detail_p))
            continue
        key = (r["depth"], r["block"])
        if key in by:
            raise SystemExit("analyze: duplicate record for depth %s block %s" % key)
        by[key] = r
    return by, notes


# ------------------------------------------------------------------ the decision

def analyze(runs, runid=None):
    by, notes = collect(runs, runid)
    rows = []
    for depth in DEPTHS:
        cells = {}
        for arm in ARMS:
            vals = []
            for blk in sorted(BLOCK_PLAN[arm]):
                if (depth, blk) not in by:
                    raise SystemExit("analyze: no usable record for depth %s block %s (arm %s) — the "
                                     "window is incomplete, not smaller" % (depth, blk, arm))
                vals.append(by[(depth, blk)]["value"])
            cells[arm] = vals
        if 0 in cells["A"]:
            raise SystemExit("analyze: zero metric for depth %s arm A" % depth)
        pair_ratios = [cells["B"][i] / cells["A"][i] for i in range(2)]      # (B2,A1), (B3,A4)
        ratio = statistics.median(pair_ratios)                                # n=2 -> the mean, said plainly
        verdict = ("WIN" if ratio >= 1 + MDE_DEPTH else
                   "LOSS" if ratio <= 1 - MDE_DEPTH else "IND")
        spread = abs(pair_ratios[0] - pair_ratios[1]) / pair_ratios[1] * 100 if pair_ratios[1] else 0.0
        rows.append({"depth": depth, "metric": METRIC[depth], "verdict": verdict,
                     "ratio": round(ratio, 4), "delta_pct": round((ratio - 1) * 100, 2),
                     "pair_ratios": [round(x, 4) for x in pair_ratios],
                     "pair_spread_pct": round(spread, 3),
                     "A": cells["A"], "B": cells["B"],
                     "prior_d3_window_same_program": PRIOR_RECORDS["d3_vs_d0"][depth]})

    composite = math.exp(sum(math.log(r["ratio"]) for r in rows) / len(rows))
    losses = [r["depth"] for r in rows if r["verdict"] == "LOSS"]
    wins = [r["depth"] for r in rows if r["verdict"] == "WIN"]
    # The verdict rule the LoopSeer doc pre-registered for E2 (docs/LOOPSEER-ASSESSMENT-20261208.md,
    # the E2 row): SHIP-width iff composite >= 1.035 with no depth LOSS; REJECT-width iff any depth LOSS
    # or composite < 1.0; otherwise IND and the line closes. Checked in that order.
    if losses:
        verdict, rule = "REJECT-width", ("rule 1: depth(s) %s are a LOSS beyond the per-depth MDE -> "
                                         "width past 3 hurts" % ",".join(losses))
    elif composite >= 1 + MDE_COMPOSITE:
        verdict, rule = "SHIP-width", ("rule 2: composite %.4f >= %.3f and no depth LOSS -> width past "
                                       "3 buys more of the paper's gain" % (composite, 1 + MDE_COMPOSITE))
    elif composite < 1.0:
        verdict, rule = "REJECT-width", "rule 3: composite %.4f < 1.0" % composite
    else:
        verdict, rule = "IND", ("rule 4: composite %.4f is inside the +/-%.1f%% floor -> width past 3 "
                                "neither helps nor hurts within the MDE; the line closes here"
                                % (composite, MDE_COMPOSITE * 100))

    per_run = []
    for blk, arm in BLOCK_ORDER:
        for depth in DEPTHS:
            if (depth, blk) not in by:
                continue
            r = by[(depth, blk)]
            p = r.get("pool") or {}
            per_run.append({
                "block": blk, "arm": arm, "depth": depth, "value": r["value"],
                "salt": r.get("salt"), "prompt_tokens": r.get("prompt_tokens"),
                "cached_tokens": r.get("cached_tokens"), "ttft_s": r.get("ttft_s"),
                "ct_8": r.get("ct_8"), "ct_256": r.get("ct_256"), "new_tokens": r.get("new_tokens"),
                "wall_8": r.get("wall_8"), "wall_256": r.get("wall_256"),
                "finish_reasons": r.get("leg_finish_reasons"),
                "acceptance": r.get("acceptance"),
                "acceptance_pct": acceptance_pct(r.get("acceptance")),
                "tokens_per_step_recon": tokens_per_step(r),
                "pool": r.get("pool"), "vram": r.get("vram"),
                "dmesg_gpu_events": r.get("dmesg_gpu_events"),
                "guard_actions": r.get("guard_actions"),
                "void_reason": r.get("void_reason"), "ts": r.get("ts")})

    committed_after = [p["pool"].get("committed_after_gib") for p in per_run
                       if p.get("pool") and p["pool"].get("committed_after_gib") is not None]
    cached_after = [p["pool"].get("after_gib") for p in per_run
                    if p.get("pool") and p["pool"].get("after_gib") is not None]
    over = [c for c in committed_after if c > POOL_ABORT_COMMITTED_GIB]
    cached_over = [c for c in cached_after if c > POOL_STOP_CACHED_GIB]
    return {
        "window": WINDOW, "depths": rows, "composite_ratio": round(composite, 4),
        "mde": {"depth": MDE_DEPTH, "composite": MDE_COMPOSITE},
        "arms": {k: ARMS_META[k] for k in ARMS}, "block_plan": BLOCK_PLAN,
        "verdict": verdict, "rule": rule, "wins": wins, "losses": losses,
        "width_contract": {"lines": WIDTH_CONTRACT, "verdict": WIDTH_CONTRACT_VERDICT},
        "acceptance_note": ACCEPTANCE_NOTE, "prior_records": PRIOR_RECORDS,
        "per_run": per_run,
        "pool": {"abort_committed_gib": POOL_ABORT_COMMITTED_GIB,
                 "stop_cached_gib": POOL_STOP_CACHED_GIB,
                 "limit_gib": POOL_LIMIT_GIB,
                 "max_committed_after_gib": round(max(committed_after), 6) if committed_after else None,
                 "max_cached_after_gib": round(max(cached_after), 6) if cached_after else None,
                 "committed_breaches": len(over), "cached_breaches": len(cached_over)},
        "void_notes": notes,
    }


# ------------------------------------------------------------------ rendering

def _columns():
    vals = ["%s(b%d)" % (arm, blk) for arm in ARMS for blk in sorted(BLOCK_PLAN[arm])]
    pairs = ["r(B%d,A%d)" % (BLOCK_PLAN["B"][i], BLOCK_PLAN["A"][i]) for i in range(2)]
    return vals, pairs


def _num(v, fmt="%.2f"):
    return "—" if v is None else (fmt % v if isinstance(v, float) else str(v))


def _fmt_acc(p):
    acc = p.get("acceptance")
    if not acc:
        return "—"
    if p.get("acceptance_pct") is not None:
        return "%.2f%% %s/%s" % (p["acceptance_pct"], acc.get("accepted"), acc.get("proposed"))
    if acc.get("accepted") is not None and acc.get("proposed") is None:
        return "%s accepted, proposed absent" % acc["accepted"]
    return "—"


def render(s):
    L = [s["window"] + " — analyzer output (%d depth rows, decode only, arms A=d3 B=d7)"
         % len(s["depths"])]
    L.append("arms: A=%s" % ARMS_META["A"]["label"])
    L.append("      B=%s" % ARMS_META["B"]["label"])
    L.append("      one program, both arms: llm.loom %s  (%s)" % (PROGRAM_SHA[:16], PACKAGE))
    vals, pairs = _columns()
    L.append("blocks: %s  pairs=%s  ratio = metric_B / metric_A (r>1 => d7 faster than d3)"
             % (" ".join("%d=%s" % (b, a) for a, bs in BLOCK_PLAN.items() for b in sorted(bs)),
                ",".join(pairs)))
    L.append("")
    hdr = ("%-5s %-12s" % ("depth", "metric") + "".join(" %8s" % v for v in vals)
           + "".join(" %9s" % p for p in pairs) + " %8s %-6s" % ("median", "verdict"))
    L.append(hdr)
    L.append("-" * len(hdr))
    for r in s["depths"]:
        cells = [r["A"][0], r["A"][1], r["B"][0], r["B"][1]]
        L.append("%-5s %-12s" % (r["depth"], r["metric"])
                 + "".join(" %8.2f" % v for v in cells)
                 + "".join(" %9.4f" % x for x in r["pair_ratios"])
                 + " %8.4f %-6s" % (r["ratio"], r["verdict"]))
    L.append("")
    L.append("per-pair spread (raw repeatability, %, registered sigma 2.5 per AGENTS trap 21): "
             + ", ".join("%s=%.3f" % (r["depth"], r["pair_spread_pct"]) for r in s["depths"]))
    L.append("composite (geometric mean over depths): %.4f   [MDE depth %.3f / composite %.3f]"
             % (s["composite_ratio"], s["mde"]["depth"], s["mde"]["composite"]))
    L.append("VERDICT: %s  (%s)" % (s["verdict"], s["rule"]))
    L.append("")
    L.append("width contract (read off the program the service loads; the whole file:line evidence set):")
    for loc, line, why in s["width_contract"]["lines"]:
        L.append("  %-28s %s" % (loc, line.replace("\n", " ")))
        L.append("  %-28s -> %s" % ("", why))
    L.append("  %s" % s["width_contract"]["verdict"])
    L.append("")
    L.append("the round table (block arm depth value decode_tps | salt | cached | ttft | tokens/step"
             " [recon] | pool committed->after / cached->after | vram | dmesg | guard)")
    for p in s["per_run"]:
        pool = p.get("pool") or {}
        vram = p.get("vram") or {}
        guard = p.get("guard_actions") or {}
        L.append("  b%s %s %-4s value=%8.2f salt=%s cached=%s ttft=%s tps=%s tps_step=%s "
                 "pool=%s->%s comm=%s->%s vram=%s dmesg=%s guard=%s%s"
                 % (p["block"], p["arm"], p["depth"], p["value"], str(p.get("salt"))[:12],
                    _num(p.get("cached_tokens"), "%.0f") if p.get("cached_tokens") is not None else "—",
                    _num(p.get("ttft_s")), _num(p.get("new_tokens")),
                    _num(p.get("tokens_per_step_recon")),
                    _num(pool.get("before_gib"), "%.3f"), _num(pool.get("after_gib"), "%.3f"),
                    _num(pool.get("committed_before_gib"), "%.3f"),
                    _num(pool.get("committed_after_gib"), "%.3f"),
                    _num(vram.get("used_bytes")), _num(p.get("dmesg_gpu_events")),
                    json.dumps(guard, sort_keys=True) if guard else "{}",
                    "" if not p.get("void_reason") else "  VOID: %s" % p["void_reason"]))
    L.append("")
    L.append("acceptance: %s" % s["acceptance_note"])
    L.append("")
    L.append("pool margins (registered: abort above %.1f GiB committed, stop above %.1f GiB cached, "
             "limit %.1f GiB): max committed after a round %s (%d breaches), max cached after a round %s "
             "(%d breaches)"
             % (s["pool"]["abort_committed_gib"], s["pool"]["stop_cached_gib"], s["pool"]["limit_gib"],
                _num(s["pool"]["max_committed_after_gib"], "%.4f"), s["pool"]["committed_breaches"],
                _num(s["pool"]["max_cached_after_gib"], "%.4f"), s["pool"]["cached_breaches"]))
    L.append("")
    L.append("registered context (every figure cited, none typed):")
    d3 = s["prior_records"]["d3_vs_d0"]
    L.append("  the d3 window (same arm A, %s): D32 A=%s B=%s r=%.4f; D132 A=%s B=%s r=%.4f; composite "
             "%.4f; VERDICT SHIP"
             % (d3["source"], d3["D32"]["A"], d3["D32"]["B"], d3["D32"]["ratio"],
                d3["D132"]["A"], d3["D132"]["B"], d3["D132"]["ratio"], d3["composite"]))
    tps = s["prior_records"]["d3_tokens_per_step"]
    L.append("  tokens/step at d3 measured there: %.2f (paper Table 1 %.2f, Table 2 R=3 %.2f) — %s"
             % (tps["value"], tps["paper_table1"], tps["paper_table2_r3"], tps["source"]))
    ls = s["prior_records"]["loopseer_decomposition"]
    L.append("  the paper decomposition under test: W=8 chain %.1f of %.1f tok/s (%.0f %% of the gain is "
             "width) — %s"
             % (ls["chain_w8_tps"], ls["paper_tps"], ls["share_of_gain_pct"], ls["source"]))
    live = s["prior_records"]["live_pool_preflight"]
    L.append("  live pool at registration: committed %.6f GiB / cached %.6f GiB (limit %.1f) — %s"
             % (live["committed_gib"], live["cached_gib"], s["pool"]["limit_gib"], live["source"]))
    if s["void_notes"]:
        L.append("void records:")
        L.extend("  " + n for n in s["void_notes"])
    return "\n".join(L)


# ------------------------------------------------------------------ selftest (off-box fixtures)

def _rec(block, arm, depth, value, runid, acc=None, pool=None, extra=None):
    text, salt, _ = prompt_for(runid, block, arm, depth)
    r = {"block": block, "arm": arm, "depth": depth, "metric": METRIC[depth], "value": round(value, 4),
         "prompt_tokens": EXPECTED_TOKENS[depth], "cached_tokens": EXPECTED_TOKENS[depth] // 32 * 32,
         "ct_8": 8, "ct_256": 135, "new_tokens": 127, "wall_8": 1.23, "wall_256": 4.76,
         "ttft_s": 1.23, "leg_walls": [1.2, 1.2, 1.23, 4.76], "leg_errors": [None] * 4,
         "leg_finish_reasons": ["length", "length", "length", "stop"],
         "prompt_sha256": prompt_sha(text), "salt": salt,
         "ts": "2026-12-08T00:00:00Z", "void_reason": None, "acceptance": acc,
         "pool": pool or {"before_gib": 3.16, "after_gib": 3.16, "committed_before_gib": 23.97,
                          "committed_after_gib": 23.97, "workspace_free_before_bytes": 1,
                          "workspace_free_after_bytes": 1, "registration_before": "ready",
                          "registration_after": "ready", "limit_gib": 64.0, "peak_after_gib": 30.2},
         "vram": {"used_bytes": 558641152, "total_bytes": 1073741824},
         "dmesg_gpu_events": 0, "guard_actions": {"trim": 1, "pin": 0, "restart": 0}}
    if extra:
        r.update(extra)
    return r


def _dataset(runid, factors=None, overrides=None):
    """Eight records: arm A at blocks 1,4 and arm B at 2,3, both depths. `factors` scales arm B's values
    at each depth (arm A's value is the registered denominator, so a factor of 1.08 is exactly r=1.08);
    `overrides` replaces whole records keyed (block, depth)."""
    factors = factors or {}
    overrides = overrides or {}
    out = []
    for blk, arm in BLOCK_ORDER:
        for depth in DEPTHS:
            if (blk, depth) in overrides:
                out.append(overrides[(blk, depth)])
                continue
            f = factors.get(depth, 1.0) if arm == "B" else 1.0
            out.append(_rec(blk, arm, depth, BASE_VALUE[depth] * f, runid))
    return out


# arm A's fixture values: the same program's measured d3 rates carried from
# PRIOR_RECORDS["d3_vs_d0"], so the fixtures are scaled real numbers, not numbers the test invented.
BASE_VALUE = {"D32": 35.98, "D132": 25.9}

CASES = [
    # (name, factors, expected window verdict, expected per-depth verdicts)
    ("win both depths (+8 %)", {"D32": 1.08, "D132": 1.08}, "SHIP-width", {"D32": "WIN", "D132": "WIN"}),
    ("inside the floor (+1 %)", {"D32": 1.01, "D132": 1.01}, "IND", {"D32": "IND", "D132": "IND"}),
    ("one depth LOSS", {"D32": 0.9, "D132": 1.01}, "REJECT-width",
     {"D32": "LOSS", "D132": "IND"}),
    ("composite below 1.0, no per-depth LOSS", {"D32": 0.95, "D132": 0.95}, "REJECT-width",
     {"D32": "IND", "D132": "IND"}),          # 0.95 > 1-0.070 is no LOSS, but < 1.0 fires rule 3
    ("regression everywhere", {"D32": 0.8, "D132": 0.8}, "REJECT-width",
     {"D32": "LOSS", "D132": "LOSS"}),
]


def selftest():
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS %-60s %s" % (name, detail)) if cond else ("FAIL %-60s %s" % (name, detail)))
        ok = ok and bool(cond)

    runid = "20261208T000000Z"
    # 1. the arms differ only in draft_depth/width and share the program (the window's whole claim)
    check("both arms name the one program sha", ARMS_META["A"]["llm_sha"] == ARMS_META["B"]["llm_sha"]
          == PROGRAM_SHA, PROGRAM_SHA[:16])
    check("the arms' widths follow the registered width = depth + 1 rule",
          all(ARMS_META[a]["width"] == ARMS_META[a]["draft_depth"] + 1 for a in ARMS),
          "A d3/w4, B d7/w8")
    check("arm B's depth is the maximum the width contract allows (7)",
          ARMS_META["B"]["draft_depth"] == 7, "d7 is the contract ceiling")
    check("the block order is A B B A, derived from BLOCK_PLAN",
          BLOCK_ORDER == [(1, "A"), (2, "B"), (3, "B"), (4, "A")], str(BLOCK_ORDER))
    # 2. the width contract lines are present and cite the two program files
    joined = " ".join(l for l, _, _ in WIDTH_CONTRACT)
    check("the width contract cites prepare.loom:136 and llm.loom:58103 and llm.loom:86992",
          all(x in joined for x in ("prepare.loom:136", "llm.loom:58103", "llm.loom:86992")), "")
    check("the contract states the inclusivity proof (range(low, high) includes high)",
          "inclusive" in WIDTH_CONTRACT_VERDICT and "7+1 = 8" in WIDTH_CONTRACT_VERDICT,
          WIDTH_CONTRACT_VERDICT[:60] + "...")
    # 3. the prompt builder is deterministic and the salt rule is the registered one
    t1, s1, _ = prompt_for(runid, 2, "B", "D32")
    t2, s2, _ = prompt_for(runid, 2, "B", "D32")
    check("prompt_for is deterministic", t1 == t2 and s1 == s2, s1)
    check("the salt is sha256('<window>:<runid>:<block><arm>')[:12]",
          s1 == hashlib.sha256(("%s:%s:2B" % (WINDOW, runid)).encode()).hexdigest()[:12], s1)
    check("the salt sits in FRONT of the filler (no prefix-cache reuse across rounds)",
          t1.startswith("[" + WINDOW) and FILLER[:20] in t1[len(s1):], t1[:40])
    check("the two depths' prompts differ in length by their registered reps",
          t1.count(FILLER[:20]) == DEPTH_SPEC["D32"][0], "reps=%d" % DEPTH_SPEC["D32"][0])
    # 4. the verdict table, both directions
    for name, factors, want, want_depths in CASES:
        s = analyze(_dataset(runid, factors), runid)
        check("case: %s" % name, s["verdict"] == want and
              {r["depth"]: r["verdict"] for r in s["depths"]} == want_depths,
              "%s %s" % (s["verdict"], {r["depth"]: r["verdict"] for r in s["depths"]}))
    # 5. a tampered prompt voids the record rather than being trusted (gate 3's lesson). collect() is
    #    the void layer; analyze() then refuses the window as incomplete rather than trusting it.
    bad = _dataset(runid)
    bad[2] = dict(bad[2], prompt_sha256="0" * 64)
    _by, vnotes = collect(bad, runid)
    check("a record whose prompt_sha256 is not the registered builder's is voided",
          any("prompt" in n for n in vnotes), vnotes[0][:70] if vnotes else "no note")
    check("a voided record makes the window incomplete rather than smaller (analyze refuses it)",
          _raises_systemexit(lambda: analyze(bad, runid)), "SystemExit raised")
    # 6. a >1 % token-count deviation voids (trap 44)
    bad = _dataset(runid)
    bad[0] = dict(bad[0], prompt_tokens=EXPECTED_TOKENS["D32"] + 500)
    _by, vnotes = collect(bad, runid)
    check("a record 1.3 % off its registered token count is voided",
          any("prompt_tokens" in n for n in vnotes), vnotes[0][:70] if vnotes else "no note")
    # 7. the pool breach accounting (the task's abort margin)
    bad = _dataset(runid)
    bad[2] = dict(bad[2], pool=dict(bad[2]["pool"], committed_after_gib=44.5))
    s = analyze(bad, runid)
    check("a committed reading above the registered 44 GiB margin is reported as a breach",
          s["pool"]["committed_breaches"] == 1 and
          s["pool"]["max_committed_after_gib"] == 44.5, json.dumps(s["pool"])[:120])
    # 8. the reconstruction: generated/(generated-accepted) and the absent-denominator case
    acc = {"proposed": None, "accepted": 70}
    r = _rec(2, "B", "D32", 40.0, runid, acc=acc)
    check("tokens/step reconstruction 127/(127-70) = 2.228 and no acceptance rate is claimed",
          tokens_per_step(r) == round(127 / (127 - 70), 3) == 2.228 and acceptance_pct(acc) is None,
          "%s / %s" % (tokens_per_step(r), acceptance_pct(acc)))
    r2 = _rec(1, "A", "D32", 35.98, runid, acc={"proposed": 134, "accepted": 62})
    check("a complete counter pair renders as a rate (62/134 -> 46.27 %)",
          acceptance_pct(r2["acceptance"]) == 46.27, "46.27")
    # 9. no mean of means (trap 20): the only aggregation allowed is the documented median of the two
    #    adjacent pair ratios and the geometric mean over depths.
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyze.py")).read()
    body = src.split("def analyze(")[1].split("# ------------------------------------------------------------------ rendering")[0]
    banned = [w for w in ("mean(", "average", "statistics.mean") if w in body]
    check("analyze() computes no mean/average (trap 20); median of 2 pairs + geometric mean only",
          not banned and "statistics.median" in body and "math.exp" in body, str(banned))
    # 10. the renderer runs on a real summary and names every column the task asks for
    text = render(s)
    need = ["salt=", "cached=", "ttft=", "tps_step=", "vram=", "dmesg=", "guard=", "VERDICT:",
            "width contract", "acceptance:", "pool margins"]
    check("render() emits every column the task's acceptance list names",
          all(n in text for n in need), ",".join(n for n in need if n not in text) or "all present")
    print("selftest:", "OK" if ok else "FAILED")
    return 0 if ok else 1


def embed_registration(path=None):
    """Rewrite PREREGISTRATION.md's registered block in place, then verify the file we just wrote — in the
    same process. Doing the write and the check in separate invocations is what let a stale block from an
    earlier draft survive the rewrite and keep the check red; every existing block is removed here, and the
    write is fsynced before it is read back (NFS close-to-open)."""
    path = path or os.path.join(HERE, "PREREGISTRATION.md")
    with open(path) as fh:
        text = fh.read()
    text = re.sub(r"\n?<!-- REGISTERED-BEGIN -->.*?<!-- REGISTERED-END -->\n?", "\n", text,
                  flags=re.S).rstrip("\n")
    with open(path, "w") as fh:
        fh.write(text + "\n\n" + render_registration() + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return check_prereg(path)


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if "--render-registration" in argv:
        print(render_registration())
        return 0
    if "--prereg-check" in argv or "--embed-registration" in argv:
        ok, notes = embed_registration() if "--embed-registration" in argv \
            else check_prereg(os.path.join(HERE, "PREREGISTRATION.md"))
        for n in notes:
            print("  " + n)
        print("prereg-check: %s (%s)" % ("OK" if ok else "FAIL", os.path.join(HERE, "PREREGISTRATION.md")))
        return 0 if ok else 1
    if len(argv) < 2:
        print(__doc__)
        return 2
    path = argv[1]
    runs = load_runs(path)
    # the runid is the directory name when reading results/<runid>/runs.jsonl (the builder needs it)
    parent = os.path.basename(os.path.dirname(os.path.abspath(path)))
    runid = parent if parent.startswith("20") else None
    s = analyze(runs, runid)
    print(render(s))
    if "--json" in argv:
        with open(os.path.join(os.path.dirname(os.path.abspath(path)), "summary.json"), "w") as fh:
            json.dump(s, fh, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
