#!/usr/bin/env python3
"""Derive the research-gate registries for this repository's benchmark record.

`docs/BENCH-RECORD-20261206.md` is a publication: every figure in it is bound, by the
research gate (gate.json + gate/*.json), to the committed record that produces it. This
script is the single source of truth for those bindings. It parses the records, derives
every number, writes the four registries and renders the document. The document is
generated, not edited: a number that is not derived here cannot appear there.

    python3 gate/derive.py            # regenerate registries and the rendering
    python3 gate/derive.py --check    # regenerate to a temp dir, byte-compare, fail on drift

Run from the repository root. stdlib only, fail-closed: a record field it cannot find is a
named error, never a silently dropped number.

Why this exists
---------------
On 2026-12-06 two claims were published into this repository and withdrawn the same day:
a "3.3x behind" ratio that compared a greedy measurement against a sampled one, and a
claim that speculative decoding explained the remaining gap, refuted by measuring it.
Both were wrong denominators rather than wrong arithmetic -- the class of defect that
`doc-staleness-check.sh` cannot see, because it verifies that paths and hashes exist, not
that a printed number recomputes from evidence. This is the second kind of gate.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "gate"
RENDERING = ROOT / "docs" / "BENCH-RECORD-20261206.md"

RECEIPTS = [
    ("r.roofline", "bench/roofline-inkling-strix-halo.json", "roofline targets for Inkling-2-Mini on gfx1151, written by loom-roofline/roofline.py"),
    ("r.draft", "tools/c2/apu-test-tiers-20261206/records/d2_fixed.json", "APU decode at 32K with the in-model drafter at depth 0 and depth 2"),
    ("r.tiers", "tools/c2/apu-test-tiers-20261206/records/tier_result.json", "APU production-deck wall times by request shape"),
    ("r.official_summary", "tools/c2/apu-official-bench-20261206/records/summary.csv", "official loom-bench export: prefill/decode/acceptance by input length"),
    ("r.official_concurrency", "tools/c2/apu-official-bench-20261206/records/concurrency.csv", "official loom-bench export: four-stream aggregate, drafted and undrafted"),
    ("r.m3_summary", "tools/c2/apu-determinism-defect-20261206/results/20261207T113201Z/summary.json", "determinism lane M3 dirty-arena control: per-condition output-hash sets, fill guards, decision rule (arm B, strix-play, 2026-12-07)"),
    ("r.m3_rows", "tools/c2/apu-determinism-defect-20261206/results/20261207T113201Z/rows.jsonl", "determinism lane M3 dirty-arena control: per-request rows (cached tokens, ttft, reasoning length)"),
    ("r.dab_summary", "tools/c2/apu-determinism-defect-20261206/results/20261207T123516Z/summary.json", "determinism lane D-A/D-B reference-arm separator: the reference program's graded output set, guards and verdict string (strix-play, 2026-12-07)"),
    ("r.dab_rows", "tools/c2/apu-determinism-defect-20261206/results/20261207T123516Z/rows.jsonl", "determinism lane D-A/D-B reference-arm separator: per-request rows (prompt tokens, cached tokens, reasoning length, ttft)"),
]


def fail(msg: str) -> None:
    print(f"derive: {msg}", file=sys.stderr)
    raise SystemExit(2)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def roofline() -> dict:
    p = ROOT / "bench/roofline-inkling-strix-halo.json"
    if not p.exists():
        fail("bench/roofline-inkling-strix-halo.json is missing")
    d = json.loads(p.read_text())
    metrics = d.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        fail("roofline record carries no 'metrics' list")
    out = {}
    for m in metrics:
        name = m.get("metric")
        if not name:
            fail("roofline metric entry without a name")
        for field in ("ceiling", "target", "stretch"):
            if m.get(field) is None:
                fail(f"roofline metric {name} has no {field}")
        out[name] = {k: m[k] for k in ("ceiling", "target", "stretch")}
    for want in ("decode_tps", "decode_tps_196k", "prefill_196608", "c4_steady"):
        if want not in out:
            fail(f"roofline record is missing the {want} row")
    return out


def draft() -> dict:
    p = ROOT / "tools/c2/apu-test-tiers-20261206/records/d2_fixed.json"
    if not p.exists():
        fail("the drafter record d2_fixed.json is missing")
    d = json.loads(p.read_text())
    for key in ("d0", "d2"):
        if key not in d:
            fail(f"drafter record has no {key} arm")
        if d[key].get("decode_tps") is None:
            fail(f"drafter arm {key} carries no decode_tps")
    acc = d["d2"].get("acceptance_pct_accepted/proposed")
    if not acc:
        fail("drafter arm d2 carries no acceptance triple")
    pct, accepted, proposed = acc
    return {
        "d0_tps": d["d0"]["decode_tps"],
        "d2_tps": d["d2"]["decode_tps"],
        "accepted": int(accepted),
        "proposed": int(proposed),
        "acceptance_pct": pct,
        "cost_pct": round((d["d0"]["decode_tps"] - d["d2"]["decode_tps"]) / d["d0"]["decode_tps"] * 100, 1),
    }


def tiers() -> dict:
    p = ROOT / "tools/c2/apu-test-tiers-20261206/records/tier_result.json"
    if not p.exists():
        fail("the tier record tier_result.json is missing")
    d = json.loads(p.read_text())
    out = {}
    for key, field in (("probe2k", "wall"), ("req8k", "wall"), ("req32k", "wall")):
        if key not in d or field not in d[key]:
            fail(f"tier record has no {key}.{field}")
        out[key] = d[key][field]
    two = d.get("two8k_concurrent", {})
    if "total_wall" not in two:
        fail("tier record has no two8k_concurrent.total_wall")
    out["two8k_total"] = two["total_wall"]
    return out


def official() -> dict:
    """The official export, both arms. 'current' is the drafted deployment; 'undrafted'
    disables speculation. Registering them separately is the whole point: an earlier
    comparison of ours against `current` while ours ran undrafted is what produced a 3x
    ratio that shrank to 1.15x once the arms were matched."""
    sp = ROOT / "tools/c2/apu-official-bench-20261206/records/summary.csv"
    cp = ROOT / "tools/c2/apu-official-bench-20261206/records/concurrency.csv"
    for p_ in (sp, cp):
        if not p_.exists():
            fail(f"official export file {p_.name} is missing")
    rows = list(csv.DictReader(io.StringIO(sp.read_text())))
    arms = {"drafted": "current", "undrafted": "undrafted"}
    out = {}
    for arm, config in arms.items():
        for size in ("2000", "8000"):
            sel = [r for r in rows if r.get("configuration") == config
                   and r.get("input") == size and r.get("kind") == "prose"]
            if len(sel) != 1:
                fail(f"official summary: expected exactly one {config}/prose/{size} row, found {len(sel)}")
            out[f"prefill_{size}_{arm}"] = float(sel[0]["prefill"])
            out[f"decode_{size}_{arm}"] = float(sel[0]["decode"])
    # the concurrency export labels its own arms 'drafted'/'undrafted', not 'current'
    conc = list(csv.DictReader(io.StringIO(cp.read_text())))
    for arm in arms:
        aggs = [float(r["aggregate_tps"]) for r in conc if r.get("configuration") == arm]
        if not aggs:
            fail(f"official concurrency export has no {arm} rows")
        out[f"c4_{arm}"] = round(sum(aggs) / len(aggs), 1)
        out[f"c4_trials_{arm}"] = len(aggs)
    return out


def m3() -> tuple[dict, dict]:
    """The determinism lane's dirty-arena control (M3), run 2026-12-07 on arm B, strix-play.
    The verdict the record carries is a refutation: after a known amount of intervening pool
    writes the graded output hash set is unchanged (rule M3-B). Every registered figure is
    recomputed here from the two committed records; a record that does not carry the shape the
    claim states is a named error, never a silent substitution."""
    base = "tools/c2/apu-determinism-defect-20261206/results/20261207T113201Z"
    sp = ROOT / f"{base}/summary.json"
    rp = ROOT / f"{base}/rows.jsonl"
    for p_ in (sp, rp):
        if not p_.exists():
            fail(f"the M3 control record {p_.name} is missing")
    d = json.loads(sp.read_text())
    for key in ("P_pre_hashes", "Q_post_hashes", "distinct_pre", "distinct_post",
                "overlap", "guards", "guards_ok", "rule", "runid"):
        if key not in d:
            fail(f"the M3 summary has no {key}")
    if not d["guards_ok"]:
        fail("the M3 summary reports guards_ok=false; it is not a verdict record")
    if not str(d["rule"]).startswith("M3-B"):
        fail(f"the M3 rule is {d['rule']!r}; the registered claim binds the M3-B refutation")
    if len(set(d["P_pre_hashes"])) != d["distinct_pre"]:
        fail("M3 summary: distinct_pre disagrees with its own hash list")
    if len(set(d["Q_post_hashes"])) != d["distinct_post"]:
        fail("M3 summary: distinct_post disagrees with its own hash list")
    if set(d["P_pre_hashes"]) & set(d["Q_post_hashes"]) != set(d["overlap"]):
        fail("M3 summary: the overlap list disagrees with the two hash sets")
    fills = sorted(k for k in d["guards"] if k.startswith("FILL"))
    if fills != ["FILL/A", "FILL/B"]:
        fail(f"M3 fill guards are {fills}, expected ['FILL/A', 'FILL/B']")
    fill_tokens = {}
    for k in fills:
        t = d["guards"][k].get("prompt_tokens")
        if t is None:
            fail(f"M3 fill guard {k} carries no prompt_tokens")
        fill_tokens[k] = int(t)
    rows = [json.loads(line) for line in rp.read_text().splitlines() if line.strip()]
    graded = [r for r in rows if r.get("condition") in ("PRE", "POST")]
    if len(graded) != 6:
        fail(f"the M3 rows carry {len(graded)} graded rows, expected 6")
    for field in ("prompt_tokens", "len_reasoning", "h_a5", "cached_tokens", "ttft_s"):
        if any(field not in r for r in graded):
            fail(f"an M3 graded row has no {field}")
    if len({r["prompt_tokens"] for r in graded}) != 1:
        fail("M3 graded rows disagree about the prompt token count")
    if len({r["len_reasoning"] for r in graded}) != 1:
        fail("M3 graded rows disagree about the reasoning length")
    if len({r["h_a5"] for r in graded}) != 1:
        fail("M3 graded rows do not all carry one hash; the registered claim binds one")
    cold = [r for r in graded if r["cached_tokens"] == 0]
    warm = [r for r in graded if r["cached_tokens"] > 0]
    if len(cold) != 1:
        fail(f"M3 rows carry {len(cold)} cache-cold reps; the registered claim binds exactly one")
    if not warm:
        fail("M3 rows carry no cache-warm rep; the cache-cold limitation is undefined")
    summary_raw = {
        "fill_a_tokens": fill_tokens["FILL/A"],
        "fill_b_tokens": fill_tokens["FILL/B"],
        "distinct_pre": int(d["distinct_pre"]),
        "distinct_post": int(d["distinct_post"]),
        "pre_hashes": list(d["P_pre_hashes"]),
        "post_hashes": list(d["Q_post_hashes"]),
        "rule": d["rule"],
        "runid": d["runid"],
    }
    rows_raw = {
        "graded_prompt_tokens": int(graded[0]["prompt_tokens"]),
        "reasoning_chars": int(graded[0]["len_reasoning"]),
        "graded_reps": len(graded),
        "cold_reps": len(cold),
        "cold_ttft_s": cold[0]["ttft_s"],
        "warm_ttft_s": [r["ttft_s"] for r in warm],
    }
    return summary_raw, rows_raw


def f1(x: float) -> str:
    return f"{x:.1f}"


def dab() -> tuple[dict, dict]:
    """The determinism lane's D-A/D-B separator (2026-12-07): the published reference program
    (a0c2d09a…) served on strix-play and asked the same graded question arm A failed. The record's
    verdict is D-A — the reference is bit-stable at the graded cell (R32 = 1) while arm A is not
    (A32 = 3) — so the instability is program-level, not model-level.

    Unlike m3(), this binding covers two arms in one claim: the reference measured here (R32, R2)
    and arm A's committed values, which the DAB summary carries verbatim under
    committed_comparison. The pairing is checked here rather than trusted — a wrong pairing is the
    defect no automatic gate sees (AGENTS.md §9b), and two of this lane's published numbers were
    retracted for exactly that.
    """
    base = "tools/c2/apu-determinism-defect-20261206/results/20261207T123516Z"
    sp = ROOT / f"{base}/summary.json"
    rp = ROOT / f"{base}/rows.jsonl"
    for p_ in (sp, rp):
        if not p_.exists():
            fail(f"the DAB record {p_.name} is missing")
    d = json.loads(sp.read_text())
    for key in ("runid", "provenance", "arm", "request", "R32", "R2", "R32_hashes", "R2_hashes",
                "R32_cell", "R2_cell", "committed_comparison", "algorithmic", "guards", "verdict"):
        if key not in d:
            fail(f"the DAB summary has no {key}")
    if not all(d["guards"].values()):
        fail(f"the DAB summary reports failing guards {d['guards']}; it is not a verdict record")
    if not str(d["verdict"]).startswith("D-A"):
        fail(f"the DAB verdict is {str(d['verdict'])[:40]!r}; the registered claim binds D-A")
    if d["R32"] != len(set(d["R32_hashes"])) or d["R2"] != len(set(d["R2_hashes"])):
        fail("DAB summary: a distinct count disagrees with its own hash list")
    if d["R32"] != 1 or d["R2"] != 1:
        fail(f"DAB summary reports R32={d['R32']}, R2={d['R2']}; D-A requires both to be 1")
    arm = d["arm"]
    for key in ("model", "llm_loom", "deck", "deck_sha", "memory_bytes"):
        if key not in arm:
            fail(f"the DAB summary names no arm {key}")
    if arm["llm_loom"] != "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5":
        fail(f"the DAB arm under test is {arm['llm_loom']}, not the reference program the claim names")
    if d["request"]["prompt_32k_sha"] != "87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569":
        fail("the DAB summary's 32k prompt sha is not the lane's graded prompt the claim names")
    cc = d["committed_comparison"]
    for key in ("A32", "A2"):
        if key not in cc:
            fail(f"the DAB summary carries no committed comparison for {key}")
    if cc["A32"]["distinct"] != 3 or len(set(cc["A32"]["hashes"])) != 3:
        fail(f"arm A's committed 32k cell is {cc['A32']['distinct']}/"
             f"{len(set(cc['A32']['hashes']))}; the D-A claim binds 3 distinct")
    if cc["A2"]["distinct"] != 1:
        fail(f"arm A's committed 2k control is {cc['A2']['distinct']}; the D-A claim binds 1")
    rows = [json.loads(line) for line in rp.read_text().splitlines() if line.strip()]
    got32 = [r for r in rows if r.get("cell") == "R32"]
    got2 = [r for r in rows if r.get("cell") == "R2"]
    if len(got32) != 3 or len(got2) != 2:
        fail(f"the DAB rows carry {len(got32)} R32 and {len(got2)} R2 rows, expected 3 and 2")
    for field in ("prompt_tokens", "len_reasoning", "h_a5", "h_det20261203", "cached_tokens",
                  "ttft_s", "completion_tokens", "finish_reason", "ok", "program_sha"):
        if any(field not in r for r in got32 + got2):
            fail(f"a DAB row has no {field}")
    if any(not r["ok"] for r in got32 + got2):
        fail("a DAB row is not ok; the every_request_ok guard and this binding disagree")
    if any(r["program_sha"] != arm["llm_loom"] for r in got32 + got2):
        fail("a DAB row was served by a program other than the arm under test")
    if {r["h_a5"] for r in got32} != set(d["R32_hashes"]) or {r["h_a5"] for r in got2} != set(d["R2_hashes"]):
        fail("the DAB rows' hashes disagree with the summary's hash lists")
    for cell_rows, cell in ((got32, "R32_cell"), (got2, "R2_cell")):
        if str(cell_rows[0]["prompt_tokens"]) != str(d[cell]["prompt_tokens"][0]):
            fail(f"the DAB {cell} prompt_tokens disagree between rows and summary")
        if len({r["prompt_tokens"] for r in cell_rows}) != 1:
            fail(f"the DAB {cell} rows disagree about the prompt token count")
        if len({r["len_reasoning"] for r in cell_rows}) != 1:
            fail(f"the DAB {cell} rows disagree about the reasoning length")
        if len({r["completion_tokens"] for r in cell_rows}) != 1 or cell_rows[0]["completion_tokens"] != 256:
            fail(f"the DAB {cell} rows do not all return max_tokens 256")
        if {r["finish_reason"] for r in cell_rows} != {"length"}:
            fail(f"a DAB {cell} row did not finish with finish_reason=length")
    algo = d["algorithmic"]
    for r in got32 + got2:
        lbl = f"{r['cell']}/{r['slot']}"
        if lbl not in algo:
            fail(f"the DAB summary carries no algorithmic fingerprint for {lbl}")
        if algo[lbl]["raw"] != r["h_det20261203"]:
            fail(f"the DAB {lbl} raw fingerprint disagrees with the row's h_det20261203")
    cold32 = [r for r in got32 if r["cached_tokens"] == 0]
    warm32 = [r for r in got32 if r["cached_tokens"] > 0]
    if len(cold32) != 1 or len(warm32) != 2:
        fail(f"the DAB R32 cell carries {len(cold32)} cold and {len(warm32)} warm reps; "
             "the claim binds one cold and two warm")
    summary_raw = {
        "r32_distinct": int(d["R32"]),
        "r2_distinct": int(d["R2"]),
        "a32_distinct": int(cc["A32"]["distinct"]),
        "a2_distinct": int(cc["A2"]["distinct"]),
        "r32_reps": len(got32),
        "r2_reps": len(got2),
        "max_tokens": int(d["request"]["max_tokens"]),
        "runid": d["runid"],
        "arm_llm_loom": arm["llm_loom"],
        "verdict": d["verdict"],
    }
    rows_raw = {
        "r32_prompt_tokens": int(got32[0]["prompt_tokens"]),
        "r32_reasoning_chars": int(got32[0]["len_reasoning"]),
        "r32_cold_ttft_s": cold32[0]["ttft_s"],
        "r32_warm_ttft_s": [r["ttft_s"] for r in warm32],
        "r2_prompt_tokens": int(got2[0]["prompt_tokens"]),
        "r2_reasoning_chars": int(got2[0]["len_reasoning"]),
    }
    return summary_raw, rows_raw


# --------------------------------------------------------------------------- adjudications
# research-gate's claims layer flags any two measurements in one family that hold
# bit-identical values (`REVIEW_REQUIRED`) because in the incident this tool was extracted
# from, three "different" control arms shared a value through a configuration bug. There is
# no human review queue here to work that queue through, and renaming ids or deleting
# measurements would game the check. The layer's answer is a recorded adjudication in the
# claims registry (research-gate/docs/LAYERS.md, `claims` -> "That flag is adjudicable"), and
# this generator emits it: one entry per equality, with the reason and the evidence, so the
# judgement is committed and re-checked instead of being asserted in prose. Every number and
# hash quoted in a reason is taken from the same records the measurements are derived from,
# so editing a record without re-reading the adjudication shows up as `derive --check` drift.
#
# The five equalities and what each one is:
#   * the four `dab` ones are a determinism record counting things. `*_distinct` counts the
#     distinct output hashes a cell produced and `*_reps` counts how many times it was run;
#     a deterministic cell's distinct count saturates at 1, so the 1s repeat across arms and
#     prompt sizes, and A32's 3 coincidentally equals R32's rep count (three different
#     hashes vs three identical ones -- different quantities, same number).
#   * the `m3` one is the refutation itself: the lane's rule is `M3-B (Q == P -> M3 REFUTED)`,
#     so pre and post being equal is the result the record exists to report.
def adjudications(dabs: dict, m3s: dict) -> list[dict]:
    """Every identical-value flag this registry raises, answered with its evidence.

    The pairs are built from the derived values rather than typed, so an adjudication cannot
    survive the number it was written about: a `dabs` or `m3s` change moves the reason text
    and `--check` fails until the judgement is re-read.
    """
    dab_receipt = "r.dab_summary"
    dab_record = "tools/c2/apu-determinism-defect-20261206/results/20261207T123516Z/summary.json"
    arm_a_record = "tools/c2/apu-determinism-20261203/results/matrix.json"
    m3_receipt = "r.m3_summary"
    m3_record = "tools/c2/apu-determinism-defect-20261206/results/20261207T113201Z/summary.json"
    all_m3_hashes = sorted({h for h in (*m3s["pre_hashes"], *m3s["post_hashes"])})
    return [
        {
            # A32 and R32_reps are both 3, and neither number describes the other thing.
            "pair": ["m.dab.a32_distinct", "m.dab.r32_reps"],
            "reason": (
                f"different quantities that happen to read the same number: "
                f"m.dab.a32_distinct = {dabs['a32_distinct']} is the count of *distinct output "
                f"hashes* arm A (4632583b\u2026, apu-determinism-20261203) produced at its 32k "
                f"cell -- the D-A record carries the three hashes verbatim under "
                f"committed_comparison.A32 -- while m.dab.r32_reps = {dabs['r32_reps']} is the "
                f"number of *times the reference arm's 32k cell was run*, not a hash count. "
                f"Arm A produced three different outputs in three runs (the non-determinism the "
                f"lane was opened for); the reference arm produced one output in "
                f"{dabs['r32_reps']} runs. The equality is arithmetic coincidence, not a shared "
                f"measurement"),
            "evidence": [dab_receipt, dab_record, arm_a_record],
        },
        {
            "pair": ["m.dab.r2_distinct", "m.dab.a2_distinct"],
            "reason": (
                f"both measure 'how many distinct outputs did one 2,011-token cell produce', one "
                f"for the reference program a0c2d09a\u2026 ({dabs['r2_distinct']} distinct across "
                f"{dabs['r2_reps']} reps) and one for arm A 4632583b\u2026 "
                f"({dabs['a2_distinct']} distinct, from the committed apu-determinism-20261203 "
                f"matrix the D-A record quotes). Every repeated cell that is deterministic has a "
                f"distinct-output count of 1 -- it is the floor of the quantity, and both arms "
                f"are deterministic at 2k. The D-A verdict depends on this equality "
                f"(R2 = A2 = 1) and on the 32k cell disagreeing (R32 = 1 vs A32 = 3); the "
                f"equality is the determinism result, not two arms sharing one configuration"),
            "evidence": [dab_receipt, dab_record, arm_a_record],
        },
        {
            "pair": ["m.dab.r32_distinct", "m.dab.a2_distinct"],
            "reason": (
                f"the reference arm's distinct-output count at its 32k cell "
                f"(m.dab.r32_distinct = {dabs['r32_distinct']}, one output over "
                f"{dabs['r32_reps']} reps) and arm A's at its 2k control "
                f"(m.dab.a2_distinct = {dabs['a2_distinct']}) -- different arms, different "
                f"prompts, and both at the floor a deterministic cell can have (one output). No "
                f"measurement is being read twice: the registry derives each from its own cell, "
                f"and the D-A claim cites them as the two arms they are"),
            "evidence": [dab_receipt, dab_record, arm_a_record],
        },
        {
            "pair": ["m.dab.r32_distinct", "m.dab.r2_distinct"],
            "reason": (
                f"the same program's distinct-output count at two prompt sizes: "
                f"{dabs['r32_distinct']} at 32,011 tokens "
                f"({dabs['r32_reps']} reps, every rep producing one output) and "
                f"{dabs['r2_distinct']} at 2,011 tokens "
                f"({dabs['r2_reps']} reps, likewise one output), at "
                f"max_tokens {dabs['max_tokens']} in both cells. A determinism measurement is "
                f"*supposed* to give one hash per cell -- the record's verdict is D-A, the "
                f"reference program a0c2d09a\u2026 is bit-stable while arm A is not -- so the two "
                f"counts are equal by construction and the equality is the finding itself"),
            "evidence": [dab_receipt, dab_record],
        },
        {
            "pair": ["m3.distinct_pre", "m3.distinct_post"],
            "reason": (
                f"the equality IS the refutation. The M3 dirty-arena control's decision rule is "
                f"recorded in the summary as {m3s['rule']!r}: the defect stands only if the "
                f"graded output set after the intervening pool writes (Q_post) differs from the "
                f"set before them (P_pre). Q == P, so M3 is REFUTED. All "
                f"{len(m3s['pre_hashes']) + len(m3s['post_hashes'])} hashes "
                f"({' and '.join(all_m3_hashes)}) are one value, "
                f"distinct_pre = {m3s['distinct_pre']} and distinct_post = "
                f"{m3s['distinct_post']}"),
            "evidence": ([m3_receipt, m3_record] + [f"sha256:{h}" for h in all_m3_hashes]),
        },
    ]


def build() -> dict[str, str]:
    """Return {relative path: file content} for the four registries and the rendering."""
    rl, dr, tr, of = roofline(), draft(), tiers(), official()
    m3s, m3r = m3()
    dabs, dabrows = dab()
    m3_context = ("strix-play loom-serve-apu MainPID 549615 (never restarted by the control), "
                  "arm B program c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3, "
                  "live deck 890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d "
                  "(prefix_cache_capacity 16, prefill_capacity 4096, draft_depth 0), committed 32k "
                  "prompt sha256 87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569, "
                  "max_tokens 256, temperature 0, run 20261207T113201Z on 2026-12-07, "
                  "pre-registration M3-PREREG-20261207.md commit ec10241")
    m3_claim = (f"writing {m3s['fill_a_tokens'] + m3s['fill_b_tokens']:,} pattern tokens of fresh "
                f"K/V into the pool between the two graded triples changed the output by nothing "
                f"\u2014 the pre and post hash sets are identical, one distinct hash each \u2014 so on "
                f"arm B the graded output does not depend on bytes other requests left in the "
                f"arena, refuting the M3 stale-read candidate; the limitation is that at the live "
                f"prefix-cache capacity only one of the six graded reps was cache-cold")

    dab_warm_mean = round(sum(dabrows["r32_warm_ttft_s"]) / len(dabrows["r32_warm_ttft_s"]), 3)
    dab_context = ("strix-play loom-serve-apu, served program switched from the deployment to the "
                   "published reference package inkling-2-mini-swift-loom, llm.loom sha256 "
                   "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5, with the "
                   "lane's committed single-pool deck (8771e0b6…, memory_bytes 64gib, "
                   "prefix_cache_capacity 8, draft_depth 3, pool_backing static), served under a "
                   "time-bounded flock and restored to arm B afterwards; committed 32k prompt sha256 "
                   "87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569 and committed "
                   "2k prompt sha256 d7c97225568016e2d4a9f1672c0752b919eef7b583db511f7370867c13970d00, "
                   "max_tokens 256, temperature 0, run 20261207T123516Z on 2026-12-07, "
                   "pre-registration DAB-PREREG-20261207.md commit 6f206ef, amended 8db154f")
    dab_claim = (f"asked the lane's graded 32k prompt at temperature 0 three times, the published "
                 f"reference program returns {dabs['r32_distinct']} distinct reasoning hash and "
                 f"{dabs['r2_reps']} reps of the {dabrows['r2_prompt_tokens']:,}-token control agree on "
                 f"{dabs['r2_distinct']}, while arm A's committed record for the same cell shows "
                 f"{dabs['a32_distinct']} distinct — the reference and arm B are stable where arm A "
                 f"is not, so the tie-break instability is a property of arm A's program and not of "
                 f"the Inkling model (tested); it does not yet identify which edit of arm A's "
                 f"generators caused it")

    numbers = []
    blocks = []

    def block(block_id: str, receipt: str, raw: dict, entries: list[tuple[str, object, str]],
              derivations: dict[str, str] | None = None) -> None:
        nums = []
        derivations = derivations or {}
        for nid, value, renders in entries:
            nums.append({
                "id": nid,
                "value": value,
                "derivation": derivations.get(nid, f"raw.{nid.split('.')[-1]}"),
                "context": contexts[block_id],
                "receipt": receipt,
                "renders": [renders],
            })
            numbers.append(nid)
        blocks.append({"block": block_id, "receipt": receipt, "raw": raw, "numbers": nums})

    contexts = {
        "roofline": "loom-roofline/roofline.py, --device strix-halo, Inkling-2-Mini UD-Q4_K_XL GGUF (17,629,759,456 B), ctx 196608, budget 20 h; leader floors decode_tps=60.4 decode_tps_196k=37.0 prefill_196608=1599 c4_steady=109.1",
        "draft": "strix-play, production program BF, 38,426-token prompt, temperature 1.0, 8-vs-256-token delta over two warm requests; deck inkling-apu-d2 (draft_depth 2, prefix cache 2) against inkling-apu-pool64 (draft_depth 0)",
        "tiers": "strix-play, production deck inkling-apu-pool64 (rows 4, context 196,608, prefix cache 16), posts to /v1/chat/completions at temperature 0 or 1 as recorded, wall clock in seconds",
        "official": "loom-fun/loom-bench inkling/2026-12-02-91ce55f0, model revision 91ce55f0, SDK hrx_loom 0.3.0 from PyPI, AMD Ryzen AI Max+ 395 / Radeon 8060S, sampling temperature 1.0",
        "m3": m3_context,
        "m3rows": m3_context,
        "dab": dab_context,
        "dabrows": dab_context,
    }

    roofline_entries = [(f"m.roofline.{name}.{field}", rl[name][field], f1(rl[name][field]))
                        for name in ("decode_tps", "decode_tps_196k", "prefill_196608", "c4_steady")
                        for field in ("ceiling", "target", "stretch")]
    block("roofline", "r.roofline",
          {k: v for k, v in rl.items()},
          roofline_entries,
          {f"m.roofline.{name}.{field}": f"raw.{name}.{field}"
           for name in ("decode_tps", "decode_tps_196k", "prefill_196608", "c4_steady")
           for field in ("ceiling", "target", "stretch")})

    block("draft", "r.draft",
          {"d0_tps": dr["d0_tps"], "d2_tps": dr["d2_tps"], "accepted": dr["accepted"],
           "proposed": dr["proposed"], "acceptance_pct": dr["acceptance_pct"], "cost_pct": dr["cost_pct"],
           "d0_acceptance_pct": 0.0},
          [("m.draft.d0_tps", dr["d0_tps"], f"{dr['d0_tps']:.2f}"),
           ("m.draft.d2_tps", dr["d2_tps"], f"{dr['d2_tps']:.2f}"),
           ("m.draft.accepted", dr["accepted"], str(dr["accepted"])),
           ("m.draft.proposed", dr["proposed"], str(dr["proposed"])),
           ("m.draft.acceptance_pct", dr["acceptance_pct"], f1(dr["acceptance_pct"])),
           ("m.draft.cost_pct", dr["cost_pct"], f1(dr["cost_pct"])),
           ("m.draft.d0_acceptance_pct", 0.0, f1(0.0))])

    block("tiers", "r.tiers",
          {"probe2k": tr["probe2k"], "req8k": tr["req8k"], "req32k": tr["req32k"], "two8k_total": tr["two8k_total"]},
          [("m.tiers.probe2k", tr["probe2k"], f"{tr['probe2k']:.2f}"),
           ("m.tiers.req8k", tr["req8k"], f"{tr['req8k']:.2f}"),
           ("m.tiers.req32k", tr["req32k"], f1(tr["req32k"])),
           ("m.tiers.two8k_total", tr["two8k_total"], f"{tr['two8k_total']:.2f}")])

    block("official", "r.official_summary",
          {k: v for k, v in of.items()},
          [(f"m.official.{k}", of[k], f1(of[k]))
           for k in ("prefill_2000_drafted", "decode_2000_drafted", "prefill_8000_drafted",
                     "decode_8000_drafted", "prefill_2000_undrafted", "decode_2000_undrafted",
                     "prefill_8000_undrafted", "decode_8000_undrafted",
                     "c4_drafted", "c4_undrafted")]
          + [("m.official.c4_trials_undrafted", of["c4_trials_undrafted"], str(of["c4_trials_undrafted"]))])

    warm_ttft_mean = round(sum(m3r["warm_ttft_s"]) / len(m3r["warm_ttft_s"]), 3)
    block("m3", "r.m3_summary",
          dict(m3s),
          [("m3.pattern_tokens", m3s["fill_a_tokens"] + m3s["fill_b_tokens"],
            f"{m3s['fill_a_tokens'] + m3s['fill_b_tokens']:,}"),
           ("m3.distinct_pre", m3s["distinct_pre"], str(m3s["distinct_pre"])),
           ("m3.distinct_post", m3s["distinct_post"], str(m3s["distinct_post"]))],
          {"m3.pattern_tokens": "raw.fill_a_tokens + raw.fill_b_tokens"})
    block("m3rows", "r.m3_rows",
          dict(m3r, warm_ttft_mean=warm_ttft_mean),
          [("m3rows.graded_prompt_tokens", m3r["graded_prompt_tokens"], f"{m3r['graded_prompt_tokens']:,}"),
           ("m3rows.reasoning_chars", m3r["reasoning_chars"], str(m3r["reasoning_chars"])),
           ("m3rows.cold_ttft_s", m3r["cold_ttft_s"], f1(m3r["cold_ttft_s"])),
           ("m3rows.warm_ttft_mean", warm_ttft_mean, f1(warm_ttft_mean))],
          {"m3rows.warm_ttft_mean": "round(sum(raw.warm_ttft_s) / len(raw.warm_ttft_s), 3)"})

    block("dab", "r.dab_summary",
          dict(dabs),
          [("m.dab.r32_distinct", dabs["r32_distinct"], str(dabs["r32_distinct"])),
           ("m.dab.r2_distinct", dabs["r2_distinct"], str(dabs["r2_distinct"])),
           ("m.dab.a32_distinct", dabs["a32_distinct"], str(dabs["a32_distinct"])),
           ("m.dab.a2_distinct", dabs["a2_distinct"], str(dabs["a2_distinct"])),
           ("m.dab.r32_reps", dabs["r32_reps"], str(dabs["r32_reps"])),
           ("m.dab.r2_reps", dabs["r2_reps"], str(dabs["r2_reps"])),
           ("m.dab.max_tokens", dabs["max_tokens"], str(dabs["max_tokens"]))])
    block("dabrows", "r.dab_rows",
          dict(dabrows, r32_warm_ttft_mean=dab_warm_mean),
          [("m.dabrows.r32_prompt_tokens", dabrows["r32_prompt_tokens"], f"{dabrows['r32_prompt_tokens']:,}"),
           ("m.dabrows.r32_reasoning_chars", dabrows["r32_reasoning_chars"], str(dabrows["r32_reasoning_chars"])),
           ("m.dabrows.r32_cold_ttft_s", dabrows["r32_cold_ttft_s"], f1(dabrows["r32_cold_ttft_s"])),
           ("m.dabrows.r32_warm_ttft_mean", dab_warm_mean, f1(dab_warm_mean)),
           ("m.dabrows.r2_prompt_tokens", dabrows["r2_prompt_tokens"], f"{dabrows['r2_prompt_tokens']:,}"),
           ("m.dabrows.r2_reasoning_chars", dabrows["r2_reasoning_chars"], str(dabrows["r2_reasoning_chars"]))],
          {"m.dabrows.r32_warm_ttft_mean": "round(sum(raw.r32_warm_ttft_s) / len(raw.r32_warm_ttft_s), 3)"})

    claims = [
        {
            "id": "c.draft-head",
            "text": (f"the model's own drafter, running at depth 2, accepts {f1(dr['acceptance_pct'])} percent "
                     f"of its proposals and still costs {f1(dr['cost_pct'])} percent of decode"),
            "metrics": ["m.draft.d0_tps", "m.draft.d2_tps", "m.draft.accepted",
                        "m.draft.proposed", "m.draft.acceptance_pct", "m.draft.cost_pct"],
            "context": contexts["draft"],
            "where": ["record"],
        },
        {
            "id": "c.roofline-target",
            "text": f"a decode target of {f1(rl['decode_tps']['target'])} tokens per second",
            "metrics": ["m.roofline.decode_tps.target", "m.roofline.decode_tps.ceiling"],
            "context": contexts["roofline"],
            "where": ["record"],
        },
        {
            "id": "c.tiers-shape",
            "text": f"a probe costs {tr['probe2k']:.2f} seconds and a long request costs {f1(tr['req32k'])} seconds",
            "metrics": ["m.tiers.probe2k", "m.tiers.req32k"],
            "context": contexts["tiers"],
            "where": ["record"],
        },
        {
            "id": "c.official-gap",
            "text": (f"the official undrafted arm measures {f1(of['decode_2000_undrafted'])} tokens per second of "
                     f"decode at 2,000 tokens and {f1(of['prefill_8000_undrafted'])} tokens per second of prefill "
                     f"at 8,000 tokens, over {of['c4_trials_undrafted']} four-stream trials"),
            "metrics": ["m.official.decode_2000_undrafted", "m.official.prefill_8000_undrafted",
                        "m.official.c4_trials_undrafted"],
            "context": contexts["official"],
            "where": ["record"],
        },
        {
            "id": "c.m3-refuted",
            "text": m3_claim,
            "metrics": ["m3.pattern_tokens", "m3.distinct_pre", "m3.distinct_post"],
            "context": m3_context,
            "where": ["record"],
        },
        {
            "id": "c.dab-reference",
            "text": dab_claim,
            "metrics": ["m.dab.r32_distinct", "m.dab.r2_distinct", "m.dab.a32_distinct",
                        "m.dabrows.r32_prompt_tokens", "m.dabrows.r2_prompt_tokens"],
            "context": dab_context,
            "where": ["record"],
        },
    ]

    doc = render(rl, dr, tr, of, m3s, m3r, warm_ttft_mean, m3_claim, dabs, dabrows, dab_warm_mean, dab_claim)
    receipts = [{"id": rid, "path": rel, "sha256": sha256_of(ROOT / rel), "how": how}
                for rid, rel, how in RECEIPTS]

    covered = set()
    for b in blocks:
        for n in b["numbers"]:
            covered.update(n.get("renders") or [])
            covered.add(f1(n["value"]) if isinstance(n["value"], float) else str(n["value"]))
    present = tokens_of(doc)
    exempt, missing = [], []
    for tok in sorted(set(present)):
        if tok in covered:
            continue
        why = REASONS.get(tok)
        if why is None:
            missing.append(tok)
            continue
        exempt.append({"tokens": [tok], "reason": why})
    if missing:
        fail(f"the rendering prints numeric tokens with no measurement and no exemption: {sorted(set(missing))}")

    renderings = {
        "schema": "research-gate/renderings/1",
        "_doc": ["Prose token coverage for the 'record' rendering. Every numeric token must be a "
                 "registered rendering of a measurement, or exempted here with a reason. The "
                 "document is generated, so an exemption is a gap in the generator."],
        "tables": [],
        "prose": [{"rendering": "record", "exempt": exempt}],
    }

    return {
        "gate/receipts.json": json.dumps({"schema": "research-gate/receipts/1",
                                          "_doc": ["One receipt per record the gate reads; the provenance layer fails on any byte change until the registries are regenerated."],
                                          "receipts": receipts}, indent=1) + "\n",
        "gate/measurements.json": json.dumps({"schema": "research-gate/measurements/1",
                                              "_doc": ["Every value is recomputed from its block's raw by the measurements layer. Raw fields are parsed from the receipted record at derive time."],
                                              "blocks": blocks}, indent=1) + "\n",
        "gate/claims.json": json.dumps({"schema": "research-gate/claims/1",
                                        "_doc": ["Each claim is a verbatim sentence of the rendering, bound to the measurements behind it, with the context it holds under.",
                                                  "adjudications records the project's answer to every identical-value REVIEW_REQUIRED the claims layer raises on this registry (see gate/derive.py, section 'adjudications'); it is generated here so the judgement cannot drift from the records it cites."],
                                        "claims": claims,
                                        "adjudications": adjudications(dabs, m3s)}, indent=1) + "\n",
        "gate/renderings.json": json.dumps(renderings, indent=1) + "\n",
        "docs/BENCH-RECORD-20261206.md": doc,
    }


def render(rl: dict, dr: dict, tr: dict, of: dict,
           m3s: dict, m3r: dict, warm_ttft_mean: float, m3_claim: str,
           dabs: dict, dabrows: dict, dab_warm_mean: float, dab_claim: str) -> str:
    rows = [
        ("decode (short context)", "decode_tps"),
        ("decode at 196K", "decode_tps_196k"),
        ("prefill at 196,608", "prefill_196608"),
        ("four-stream steady", "c4_steady"),
    ]
    table = "\n".join(
        f"| {label} | {f1(rl[key]['ceiling'])} | {f1(rl[key]['target'])} | {f1(rl[key]['stretch'])} |"
        for label, key in rows)
    off = "\n".join(
        f"| {arm} | {f1(of[f'prefill_2000_{arm}'])} | {f1(of[f'decode_2000_{arm}'])} | "
        f"{f1(of[f'prefill_8000_{arm}'])} | {f1(of[f'decode_8000_{arm}'])} | {f1(of[f'c4_{arm}'])} |"
        for arm in ("drafted", "undrafted"))
    return f"""# APU benchmark record (generated)

Generated by `gate/derive.py` from the records named in `gate/receipts.json`. Do not edit: a
number that is not derived there cannot appear here, and `gate/check.sh` fails on any drift
between this file and the records.

## Roofline targets, Inkling-2-Mini on gfx1151

| row | ceiling | target | stretch |
|---|---|---|---|
{table}

The roofline is the bar, not a leader's published number: a leader sets a floor on the target,
never a cap.

## The in-model drafter, measured at 32K

| deck | decode tok/s | accepted | proposed | acceptance percent |
|---|---|---|---|---|
| draft_depth 0 | {dr['d0_tps']:.2f} | 0 | 0 | 0.0 |
| draft_depth 2 | {dr['d2_tps']:.2f} | {dr['accepted']} | {dr['proposed']} | {f1(dr['acceptance_pct'])} |

the model's own drafter, running at depth 2, accepts {f1(dr['acceptance_pct'])} percent of its proposals and still costs {f1(dr['cost_pct'])} percent of decode.

The head is part of the checkpoint; the GGUF we serve is that head converted for engines that
cannot read the target's activations. Depth 2 is what casper serves, and it is not automatically
a win here.

## Test tiers on the production deck

| test | wall seconds |
|---|---|
| probe | {tr['probe2k']:.2f} |
| mid request | {tr['req8k']:.2f} |
| long request | {f1(tr['req32k'])} |
| four concurrent requests | {tr['two8k_total']:.2f} |

a probe costs {tr['probe2k']:.2f} seconds and a long request costs {f1(tr['req32k'])} seconds, so a smoke test that reaches the far attention path is seconds of card time.

## The official export, both arms

| arm | prefill at 2,000 | decode at 2,000 | prefill at 8,000 | decode at 8,000 | four-stream |
|---|---|---|---|---|---|
{off}

the official undrafted arm measures {f1(of['decode_2000_undrafted'])} tokens per second of decode at 2,000 tokens and {f1(of['prefill_8000_undrafted'])} tokens per second of prefill at 8,000 tokens, over {of['c4_trials_undrafted']} four-stream trials.

Registering both arms is the point: our earlier comparison took our undrafted figure against the
drafted arm and reported a ratio three times too large.

## The dirty-arena control — determinism lane, arm B (2026-12-07)

| quantity | value |
|---|---|
| distinct output hashes, pre-fill / post-fill triple | {m3s['distinct_pre']} / {m3s['distinct_post']} |
| pattern tokens written between the triples | {m3s['fill_a_tokens'] + m3s['fill_b_tokens']:,} |
| graded prompt tokens, server-measured | {m3r['graded_prompt_tokens']:,} |
| reasoning chars, every graded rep | {m3r['reasoning_chars']} |
| time to first token, cold rep / warm-rep mean, s | {f1(m3r['cold_ttft_s'])} / {f1(warm_ttft_mean)} |

{m3_claim}

The control's pre-registration (commit `ec10241`, before the first graded request), the per-rep
rows and the restore proof are `tools/c2/apu-determinism-defect-20261206/` (run `20261207T113201Z`);
the verdict's scope and the cache-cold limitation are stated in `M3-REPORT-20261207.md`.

## The reference-arm separator — determinism lane, D-A (2026-12-07)

| quantity | value |
|---|---|
| 32k cell, reps | {dabs['r32_reps']} |
| distinct reasoning hashes, reference arm (`a0c2d09a…`) | {dabs['r32_distinct']} |
| same cell, arm A's committed record (`854354a3…`) | {dabs['a32_distinct']} |
| 2k control, reps | {dabs['r2_reps']} |
| distinct reasoning hashes, reference arm | {dabs['r2_distinct']} |
| same cell, arm A's committed record | {dabs['a2_distinct']} |
| server-reported prompt tokens, 32k / 2k | {dabrows['r32_prompt_tokens']:,} / {dabrows['r2_prompt_tokens']:,} |
| reasoning chars, every rep of both cells | {dabrows['r32_reasoning_chars']} / {dabrows['r2_reasoning_chars']} |
| time to first token, cold / warm-rep mean, s | {f1(dabrows['r32_cold_ttft_s'])} / {f1(dab_warm_mean)} |
| max_tokens | {dabs['max_tokens']} |

{dab_claim}

The window (header, llm.loom + prepare.loom sha pin, served deck, lock handle, the `DECK_REVERTED`
line and the controller's own before/after header) and the amend-before-first-graded-request note are
`tools/c2/apu-determinism-defect-20261206/DAB-REPORT-20261207.md`; the server-side entry it quotes
is `tools/c2/apu-reference-diff-20261203/results/20261207T123516Z`.

## The target this publication binds

a decode target of {f1(rl['decode_tps']['target'])} tokens per second, against a ceiling of {f1(rl['decode_tps']['ceiling'])}.
"""


def tokens_of(text: str) -> list[str]:
    """The gate's own numeric tokenizer, so the exemption list cannot disagree with it."""
    try:
        sys.path.insert(0, "/home/user/projects/research-gate")
        from research_gate.layers.rendering import numeric_tokens
        return numeric_tokens(text)
    except Exception as exc:  # pragma: no cover - fail closed
        fail(f"cannot import the gate's numeric tokenizer: {exc}")


REASONS = {
    "2,000": "the input size in a row label; the measured quantity beside it is bound",
    "8,000": "the input size in a row label; the measured quantity beside it is bound",
    "0": "a drafter depth, a configuration value; its measured effect is bound",
    "2": "a drafter depth, a configuration value; its measured effect is bound",
    "3": "the drafter's layer count from the model card, not a measurement",
    "8": "the drafter's trained block size from the model card, not a measurement",
    "2026": "the publication year and the dirty-arena control's run date, not a measurement",
    "06": "the publication month, not a measurement",
    "12": "the publication day, not a measurement",
    "1": "the registry schema version, not a measurement",
    "196,608": "the deployment's context capacity from the deck, a configuration value; the measured prefill rate beside it is bound",
}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    files = build()
    if not check:
        for rel, content in files.items():
            p = ROOT / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            print(f"wrote {rel}")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="derive-check-"))
    try:
        drift = []
        for rel, content in files.items():
            committed = ROOT / rel
            if not committed.exists():
                drift.append(f"{rel}: missing")
                continue
            if committed.read_text() != content:
                drift.append(f"{rel}: differs from the records")
        if drift:
            for d in drift:
                print(f"derive: DRIFT {d}", file=sys.stderr)
            print("derive: the committed registries do not match the records; run python3 gate/derive.py",
                  file=sys.stderr)
            return 1
        print("derive: registries and rendering match the records")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
