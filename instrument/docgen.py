#!/usr/bin/env python3
"""Deterministic long-document generator for the retrieval instrument tasks.

generate_document(seed, target_chars, fact_sentence, distractors) -> str

Entropy source is exactly random.Random(seed); no time, no OS entropy, no
hash randomism. The document is a plausible facility-operations reference of
~target_chars built from fixed templates, with the one fact sentence and each
distractor sentence (sibling components, different values) embedded exactly
once, asserted on every call.

The fact is buried around document mid-depth, with the distractors adjacent
(1-2 blocks around it) so retrieval actually has to disambiguate.

Usage:
  python3 instrument/docgen.py --build     # materialise instrument/tasks/retrieval_0{1..12}.json
  python3 instrument/docgen.py --selftest  # determinism + occurrence + length checks
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from decimal import Decimal
from pathlib import Path

INSTRUMENT_DIR = Path(__file__).resolve().parent
TASKS_DIR = INSTRUMENT_DIR / "tasks"
TARGET_CHARS = 60000

TOPICS = [
    "Scope and conventions",
    "Power distribution",
    "Cooling plant",
    "Monitoring and telemetry",
    "Maintenance and inspection",
    "Battery systems",
    "Access and safety",
    "Incident response",
    "Load management",
    "Documentation and audit",
]

COMPS = [
    "PDU-3", "PDU-7", "PDU-11", "PDU-15",
    "CRAC-2", "CRAC-5", "CRAC-9",
    "UPS-A", "UPS-B",
    "BS-2", "BS-4", "BS-9",
    "CL-1", "CL-4",
    "SR-7", "SR-12", "SR-19",
    "RP-2", "RP-6",
    "row-3", "row-4", "hall-a", "hall-b", "hall-c",
]
METS = ["voltage", "current", "temperature", "humidity", "airflow",
        "load factor", "vibration", "insulation resistance"]
UNITS = ["V", "A", "C", "kW", "kPa", "percent"]
CODE_LETTERS = "ABCDEFGH"
SHIFTS = ["day", "evening", "night"]
SAMPLE_MS = [50, 100, 250, 500, 1000]


def _value(rng: random.Random) -> str:
    return f"{round(rng.uniform(1.0, 99.0), 1)} {rng.choice(UNITS)}"


def _sent(rng: random.Random) -> str:
    comp = rng.choice(COMPS)
    met = rng.choice(METS)
    code = rng.choice(CODE_LETTERS)
    num = rng.randint(10, 99)
    t = rng.randint(0, 9)
    if t == 0:
        return f"The {comp} is inspected every {rng.randint(2, 96)} hours during the scheduled maintenance window."
    if t == 1:
        return (f"Alert code {code}-{num} is raised when the {met} reading from the {comp} "
                f"crosses the {_value(rng)} alarm threshold for more than {rng.randint(5, 60)} minutes.")
    if t == 2:
        return (f"Operators record the {met} of the {comp} in log sheet {rng.choice(CODE_LETTERS)}{rng.randint(100, 999)} "
                f"before each shift changeover.")
    if t == 3:
        return (f"The {met} at the {comp} is sampled at a nominal period of {rng.choice(SAMPLE_MS)} "
                f"milliseconds by the telemetry service.")
    lo, hi = sorted((round(rng.uniform(1.0, 40.0), 1), round(rng.uniform(41.0, 99.0), 1)))
    if t == 4:
        return (f"If the {met} of the {comp} falls outside the {lo} to {hi} band, "
                f"the on-call engineer files an incident under code {code}-{num}.")
    if t == 5:
        return f"The {comp} belongs to zone {rng.randint(1, 12)} and is covered by the quarterly audit checklist."
    if t == 6:
        return (f"Replacement of the {comp} requires a signed work order and a two-person "
                f"verification of the isolation state.")
    if t == 7:
        return f"The {met} trend for the {comp} is reviewed at the weekly operations board meeting."
    if t == 8:
        return f"Last calibration of the {comp} was logged at reading {_value(rng)} on shift {rng.randint(1, 3)}."
    return (f"Access to the {comp} is restricted to badge level {rng.randint(1, 4)} "
            f"personnel during the {rng.choice(SHIFTS)} shift.")


def _section(rng: random.Random, sec_no: int) -> tuple[str, str]:
    header = f"{sec_no}. {TOPICS[(sec_no - 1) % len(TOPICS)]}"
    n_paras = rng.randint(2, 4)
    paras = []
    for _ in range(n_paras):
        n_sents = rng.randint(4, 7)
        paras.append(" ".join(_sent(rng) for _ in range(n_sents)))
    return header, "\n\n".join(paras)


def generate_document(seed: int, target_chars: int, fact_sentence: str,
                      distractors: list[str]) -> str:
    """Build a deterministic ~target_chars document embedding fact_sentence and
    each distractor exactly once, clustered near mid-depth."""
    distractors = list(distractors)
    if not 0 <= len(distractors) <= 3:
        raise ValueError("between 0 and 3 distractors supported")
    rng = random.Random(seed)

    title = f"FACILITY OPERATIONS REFERENCE, HALL {rng.randint(1, 8)}"
    rev = f"Revision {rng.randint(1, 30)}.{rng.randint(0, 9)} - internal document."

    blocks: list[tuple[str, str]] = []
    total = len(title) + len(rev)
    sec_no = 0
    # Pad with headroom so the special sentences keep the length at target.
    while total < target_chars + 2000:
        sec_no += 1
        header, text = _section(rng, sec_no)
        blocks.append((header, text))
        total += len(header) + len(text)

    # Burial position: mid-document depth.
    cum = 0
    insert = 0
    for i, (h, p) in enumerate(blocks):
        cum += len(h) + len(p)
        insert = i
        if cum >= 0.5 * total:
            break

    # Distractor offsets around the fact (before, then after).
    offsets = {1: (-1,), 2: (-2, 1), 3: (-2, 1, 2)}[len(distractors)]
    items: list[tuple[float, int, str]] = []
    for i, (h, p) in enumerate(blocks):
        items.append((float(i), 1, f"{h}\n\n{p}"))
    items.append((float(insert), 0, fact_sentence))
    for j, (d, off) in enumerate(zip(distractors, offsets)):
        pos = max(0, min(len(blocks) - 1, insert + off))
        items.append((float(pos), 0, d))
    items.sort(key=lambda t: (t[0], t[1], t[2]))
    body = "\n\n".join(text for _, _, text in items)
    doc = f"{title}\n\n{rev}\n\n{body}\n"

    if doc.count(fact_sentence) != 1:
        raise AssertionError(f"fact sentence occurs {doc.count(fact_sentence)} times, expected 1")
    for d in distractors:
        if doc.count(d) != 1:
            raise AssertionError(f"distractor occurs {doc.count(d)} times, expected 1: {d!r}")
    if not target_chars <= len(doc) < target_chars + 6000:
        raise AssertionError(f"document length {len(doc)} outside [{target_chars}, {target_chars + 6000})")
    return doc


# ---------------------------------------------------------------------------
# the retrieval task specs
# ---------------------------------------------------------------------------

def _task_spec(task_id: str, seed: int, fact: str, distractors: list[str],
               fact_value: str, op: str, operand: str, question: str,
               chain_head: str) -> dict:
    expected = Decimal(fact_value)
    if op == "*":
        expected = expected * Decimal(operand)
    elif op == "/":
        expected = expected / Decimal(operand)
    else:
        raise ValueError(op)
    value = str(expected)
    chain = [
        chain_head,
        f"Compute {fact_value} {op} {operand} = {value}.",
        f"Write {value} to answer.txt.",
    ]
    return {
        "task_id": task_id, "seed": seed, "fact": fact, "distractors": distractors,
        "value": value, "question": question, "answer_chain": chain,
    }


def task_specs() -> list[dict]:
    return [
        _task_spec(
            "retrieval_01", 101,
            "The north-rack PDU-7 bus is rated at 42.5 V.",
            ["The north-rack PDU-3 bus is rated at 38.0 V.",
             "The north-rack PDU-11 bus is rated at 40.2 V."],
            "42.5", "*", "12",
            "The document states a single voltage at which the north-rack PDU-7 bus is rated. "
            "The site audit multiplies that voltage by 12 (one feed per cabinet in the new hall). "
            "What is the resulting number?",
            "Locate the single sentence naming the voltage at which the north-rack PDU-7 bus is rated: 42.5 V.",
        ),
        _task_spec(
            "retrieval_02", 202,
            "The SR-12 sensor ring reference signal is 0.031 A.",
            ["The SR-7 sensor ring reference signal is 0.027 A.",
             "The SR-19 sensor ring reference signal is 0.034 A."],
            "0.031", "*", "47",
            "The document states a single reference signal current for the SR-12 sensor ring. "
            "The integration test sums that current over 47 identical ring segments. "
            "What is the resulting number?",
            "Locate the single sentence naming the SR-12 sensor ring reference signal: 0.031 A.",
        ),
        _task_spec(
            "retrieval_03", 303,
            "The hall-b row lighting circuit draws 7.4 kW at full load.",
            ["The hall-a row lighting circuit draws 6.1 kW at full load.",
             "The hall-c row lighting circuit draws 8.8 kW at full load."],
            "7.4", "*", "8.5",
            "The document states a single full-load draw for the hall-b row lighting circuit. "
            "The capacity plan multiplies that draw by 8.5 (the derating factor for the new ballasts). "
            "What is the resulting number?",
            "Locate the single sentence naming the full-load draw of the hall-b row lighting circuit: 7.4 kW.",
        ),
        _task_spec(
            "retrieval_04", 404,
            "The BS-4 battery string charge limit is 1532 W.",
            ["The BS-2 battery string charge limit is 1410 W.",
             "The BS-9 battery string charge limit is 1688 W."],
            "1532", "/", "4",
            "The document states a single charge limit for the BS-4 battery string. "
            "The rebalance procedure divides that limit across 4 parallel chargers. "
            "What is the per-charger number?",
            "Locate the single sentence naming the BS-4 battery string charge limit: 1532 W.",
        ),
        _task_spec(
            "retrieval_05", 505,
            "The hall-b CRAC-5 supply-air temperature setpoint is 12.8 C.",
            ["The hall-b CRAC-2 supply-air temperature setpoint is 11.5 C.",
             "The hall-b CRAC-9 supply-air temperature setpoint is 14.2 C."],
            "12.8", "*", "9",
            "The document states a single supply-air temperature setpoint for the hall-b CRAC-5 unit. "
            "The comfort model sums that setpoint across the 9 cabinets in the hall. "
            "What is the resulting number?",
            "Locate the single sentence naming the hall-b CRAC-5 supply-air temperature setpoint: 12.8 C.",
        ),
        _task_spec(
            "retrieval_06", 606,
            "The RP-6 redundancy panel failover budget is 4.5 s.",
            ["The RP-2 redundancy panel failover budget is 3.8 s."],
            "4.5", "/", "4",
            "The document states a single failover budget for the RP-6 redundancy panel. "
            "The migration runbook divides that budget across 4 sequential failover steps. "
            "What is the per-step number of seconds?",
            "Locate the single sentence naming the RP-6 redundancy panel failover budget: 4.5 s.",
        ),
        _task_spec(
            "retrieval_07", 707,
            "The CL-4 cooling loop nominal flow is 1850 L/min.",
            ["The CL-1 cooling loop nominal flow is 1720 L/min."],
            "1850", "*", "0.5",
            "The document states a single nominal flow for the CL-4 cooling loop. "
            "The maintenance plan assumes half the nominal flow for single-sided operation. "
            "What is the resulting number?",
            "Locate the single sentence naming the CL-4 cooling loop nominal flow: 1850 L/min.",
        ),
        _task_spec(
            "retrieval_08", 808,
            "The PDU-15 neutral bus current under audit load is 6.8 A.",
            ["The PDU-3 neutral bus current under audit load is 5.9 A.",
             "The PDU-7 neutral bus current under audit load is 7.6 A.",
             "The PDU-11 neutral bus current under audit load is 4.9 A."],
            "6.8", "*", "12",
            "The document states a single neutral bus current for the PDU-15 under audit load. "
            "The audit multiplies that current by 12 (one feed per cabinet in the new hall). "
            "What is the resulting number?",
            "Locate the single sentence naming the PDU-15 neutral bus current under audit load: 6.8 A.",
        ),
        _task_spec(
            "retrieval_09", 909,
            "The BS-9 battery string per-cell internal resistance is 2.4 mOhm.",
            ["The BS-2 battery string per-cell internal resistance is 2.1 mOhm.",
             "The BS-4 battery string per-cell internal resistance is 2.7 mOhm."],
            "2.4", "*", "40",
            "The document states a single per-cell internal resistance for the BS-9 battery string. "
            "The acceptance test sums that resistance across the 40 cells of one string. "
            "What is the resulting number?",
            "Locate the single sentence naming the BS-9 battery string per-cell internal resistance: 2.4 mOhm.",
        ),
        _task_spec(
            "retrieval_10", 1010,
            "The SR-19 sensor ring segment resistance is 1530 ohm.",
            ["The SR-7 sensor ring segment resistance is 1480 ohm.",
             "The SR-12 sensor ring segment resistance is 1585 ohm."],
            "1530", "/", "3",
            "The document states a single segment resistance for the SR-19 sensor ring. "
            "The calibration routine divides that resistance across 3 matched segments. "
            "What is the per-segment number?",
            "Locate the single sentence naming the SR-19 sensor ring segment resistance: 1530 ohm.",
        ),
        _task_spec(
            "retrieval_11", 1111,
            "The hall-a CRAC-2 vibration limit is 4.2 mm/s.",
            ["The hall-a CRAC-5 vibration limit is 4.8 mm/s.",
             "The hall-a CRAC-9 vibration limit is 3.9 mm/s."],
            "4.2", "*", "10",
            "The document states a single vibration limit for the hall-a CRAC-2 unit. "
            "The trend report scales that limit by 10 for display on the operations board. "
            "What is the resulting number?",
            "Locate the single sentence naming the hall-a CRAC-2 vibration limit: 4.2 mm/s.",
        ),
        _task_spec(
            "retrieval_12", 1212,
            "The UPS-A static switch transfer window is 0.25 ms.",
            ["The UPS-B static switch transfer window is 0.30 ms."],
            "0.25", "/", "2",
            "The document states a single transfer window for the UPS-A static switch. "
            "The diagnostic halves that window to set the trip threshold. "
            "What is the resulting number?",
            "Locate the single sentence naming the UPS-A static switch transfer window: 0.25 ms.",
        ),
    ]


def build_tasks(tasks_dir: Path, references_dir: Path) -> tuple[list[Path], list[Path]]:
    """Materialise the four retrieval task JSON files plus their references
    (deterministic, idempotent). Layout matches the sibling repair/lean tasks:
    task defs in tasks_dir, references/<id>.json maps artifact filename -> content."""
    tasks_dir = Path(tasks_dir)
    references_dir = Path(references_dir)
    tasks_dir.mkdir(parents=True, exist_ok=True)
    references_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    refs_written: list[Path] = []
    for spec in task_specs():
        doc = generate_document(spec["seed"], TARGET_CHARS, spec["fact"], spec["distractors"])
        prompt = (
            doc
            + "\n\n"
            + spec["question"]
            + "\n\nWrite the exact numeric answer to answer.txt as a single line with no units."
        )
        task = {
            "id": spec["task_id"],
            "family": "retrieval",
            "difficulty": 2,
            "source": f"generated by instrument/docgen.py (seed {spec['seed']}, target {TARGET_CHARS} chars)",
            "prompt": prompt,
            "timeout_s": 60,
            "expected": {"type": "exact_number", "value": spec["value"]},
            "document_text": doc,
            "question": spec["question"],
            "answer_chain": spec["answer_chain"],
            "generator_seed": spec["seed"],
            "target_chars": TARGET_CHARS,
            "artifact": "answer.txt",
            "fact_sentence": spec["fact"],
            "distractors": spec["distractors"],
        }
        p = tasks_dir / f"{spec['task_id']}.json"
        p.write_text(json.dumps(task, indent=2) + "\n", encoding="utf-8")
        written.append(p)
        ref = {"answer.txt": spec["value"]}
        rp = references_dir / f"{spec['task_id']}.json"
        rp.write_text(json.dumps(ref, indent=2) + "\n", encoding="utf-8")
        refs_written.append(rp)
    return written, refs_written


def _selftest() -> int:
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        line = f"{'PASS' if ok else 'FAIL'} {name}"
        if detail and not ok:
            line += f" ({detail})"
        print(line)

    fact = "The north-rack PDU-7 bus is rated at 42.5 V."
    dist = ["The north-rack PDU-3 bus is rated at 38.0 V.",
            "The north-rack PDU-11 bus is rated at 40.2 V."]
    d1 = generate_document(101, TARGET_CHARS, fact, dist)
    d2 = generate_document(101, TARGET_CHARS, fact, dist)
    check("deterministic: same seed -> identical document", d1 == d2)
    check("fact occurs exactly once", d1.count(fact) == 1, f"count={d1.count(fact)}")
    check("each distractor occurs exactly once",
          all(d1.count(x) == 1 for x in dist))
    check(f"length within target band ({TARGET_CHARS}..{TARGET_CHARS + 6000})",
          TARGET_CHARS <= len(d1) < TARGET_CHARS + 6000, f"len={len(d1)}")
    check("no timestamp/entropy leakage: two independent calls agree",
          d1 == generate_document(101, TARGET_CHARS, fact, dist))
    for spec in task_specs():
        doc = generate_document(spec["seed"], TARGET_CHARS, spec["fact"], spec["distractors"])
        ok = doc.count(spec["fact"]) == 1 and all(doc.count(x) == 1 for x in spec["distractors"])
        check(f"{spec['task_id']}: fact+distractors embedded once, len={len(doc)}", ok)
    print(f"selftest: {0 if failures == 0 else failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic document generator for retrieval tasks.")
    ap.add_argument("--build", action="store_true",
                    help=f"materialise the twelve retrieval task JSON files in {TASKS_DIR}")
    ap.add_argument("--selftest", action="store_true",
                    help="run determinism, occurrence, and length checks")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if args.build:
        written, refs_written = build_tasks(TASKS_DIR, INSTRUMENT_DIR / "references")
        for p in written + refs_written:
            print(f"wrote {p} ({p.stat().st_size} bytes)")
        return 0
    ap.error("nothing to do: use --build or --selftest")
    return 2


if __name__ == "__main__":
    sys.exit(main())
