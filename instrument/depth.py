#!/usr/bin/env python3
"""depth.py — deterministic deep-context prompt builder for the outcome instrument.

The instrument measures *task completion at depth*: depth is the context length
the model must actually carry to find and complete the task. This tool writes a
ready-to-send prompt at a requested token depth.

Token estimate: chars/4. This is a coarse estimate (it is NOT a tokenizer
count); it is documented as such and every report prints it as an estimate.

The context is filled with content a reader must TRAVerse, not repetition:
a deterministic corpus of distinct function stubs and log lines (entropy
source is exactly random.Random(seed)). The task sits at the requested
placement:
  --variant tail    (default) task at the END; the instruction names the
              SNAPSHOT block where the code under test sits earlier in the
              context (for repair tasks the buggy module is embedded in the
              corpus as a labeled snapshot, ~40% down);
  --variant middle  task in the MIDDLE (the 124K tier: the variant under
              test placed mid-context, where position effects are strongest);
  --variant head    task at the START (only placement that survives a
              half-context truncation).

Determinism: same seed + same args -> byte-identical prompt. No time, no OS
entropy, no hash randomism.

Usage:
  python3 instrument/depth.py --task repair_07 --depth 32000 --out /tmp/p
  python3 instrument/depth.py --task lean_15 --depth 124000 --variant middle --out /tmp/p124
  python3 instrument/depth.py --selftest
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_DIR = HERE / "tasks"

DEFAULT_SEED = 1337
DEFAULT_PLACEMENT = "tail"
PLACEMENTS = ("head", "middle", "tail")
CHARS_PER_TOKEN = 4

PREAMBLE = (
    "CONTEXT BENCHMARK PROMPT (deterministic synthetic corpus; token estimate = chars/4).\n"
    "This context is a long corpus of synthetic module stubs and service log lines.\n"
    "It contains exactly one task (a block labelled '===== TASK <id> =====').\n"
    "Traverse the context, find the task, and complete it exactly as the task instructs."
)

VERBS = (
    "parse", "normalize", "validate", "merge", "split", "encode", "decode",
    "resolve", "schedule", "throttle", "cache", "flush", "bind", "mount",
    "probe", "audit", "route", "batch", "chunk", "index", "scan", "poll",
    "emit", "render", "fold", "sample", "rank", "prune", "dedupe", "align",
    "pack", "diff", "patch", "freeze", "seal", "sign", "verify", "clock",
    "drift", "sync", "hash", "salt", "mask", "crop", "tile", "spool",
    "queue", "lease", "grant", "renew", "revoke", "stamp", "tag", "label",
    "score", "filter", "match", "select", "project", "coerce", "cast",
    "wrap", "unwrap", "flatten", "nest", "anchor", "beacon", "mark",
)
NOUNS = (
    "payload", "header", "token", "record", "frame", "chunk", "entry",
    "row", "cell", "span", "slice", "block", "buffer", "queue", "stack",
    "pool", "shard", "lease", "epoch", "window", "cursor", "ticket",
    "claim", "quota", "budget", "wire", "socket", "channel", "stream",
    "pipe", "spool", "digest", "manifest", "ledger", "journal", "table",
    "view", "schema", "policy", "rule", "filter", "matcher", "selector",
    "router", "gateway", "bridge", "relay", "node", "cluster", "zone",
    "rack", "aisle", "pod", "blade", "tray", "fan", "pump", "valve",
    "sensor", "meter", "gauge", "dial", "switch", "breaker", "fuse",
    "bus", "rail", "lane", "slot", "port", "pin", "edge", "vertex",
    "pulse", "wave", "phase", "cycle", "tick", "beat", "stride",
    "offset", "delta", "ratio", "rate", "slope", "profile", "outline",
    "panel", "shelf", "bin", "vault", "archive", "snapshot",
    "checkpoint", "bookmark", "marker", "flag", "badge", "glyph",
    "word", "phrase", "clause", "section", "chapter", "volume",
    "branch", "twig", "root", "stem", "petal", "seed", "grain",
    "kernel", "core", "shell", "hull", "deck", "mast", "keel", "sail",
    "cask", "barrel", "drum", "coil", "spindle", "shaft", "gear",
    "lever", "cam", "crank", "pinion", "sprocket", "belt", "pulley",
    "flywheel", "gyro", "damper", "spring", "magnet", "flux", "field",
    "plasma", "spark", "ember", "ash", "smoke", "fog", "mist", "rain",
    "sleet", "frost", "ice",
)
COMPS = ("PDU-3", "PDU-7", "PDU-11", "PDU-15", "CRAC-2", "CRAC-5", "CRAC-9",
         "UPS-A", "UPS-B", "BS-2", "BS-4", "BS-9", "CL-1", "CL-4",
         "SR-7", "SR-12", "SR-19", "RP-2", "RP-6", "hall-a", "hall-b",
         "hall-c")
SERVICES = ("telemetry", "scheduler", "billing", "ingest", "router",
            "archive", "guard", "spooler", "indexer", "reaper")
LOG_MSGS = (
    "sampling nominal", "heartbeat ok", "retry scheduled", "buffer drained",
    "lease renewed", "quota within band", "probe acked",
    "drift within tolerance", "checksum ok", "window closed",
    "handover complete", "state synced", "no action required",
    "threshold crossed, holding", "reset deferred", "cache warm",
    "spool flushed", "ticket assigned", "claim granted", "epoch advanced",
)
DOC_NOTES = (
    "Synthetic corpus stub: present for context traversal only; not part of the task.",
    "Synthetic corpus stub: elided body; the real logic is not in this document.",
    "Synthetic corpus stub: signature only; body intentionally omitted.",
)

BASE_TIME = datetime(2026, 3, 1, 7, 41, 22, 481000)


# ---------------------------------------------------------------------------
# task loading / task block
# ---------------------------------------------------------------------------

def load_task(task_id: str) -> dict:
    p = TASKS_DIR / f"{task_id}.json"
    if not p.is_file():
        raise SystemExit(f"TASK_NOT_FOUND: no task file {p}")
    task = json.loads(p.read_text(encoding="utf-8"))
    if task.get("id") != task_id:
        raise SystemExit(f"TASK_SCHEMA_INVALID: id {task.get('id')!r} != {task_id!r}")
    return task


def task_function_names(task: dict) -> list[str]:
    """Top-level function names defined in a repair task's source_code."""
    import re
    if task.get("family") != "repair":
        return []
    return re.findall(r"^def\s+([A-Za-z_][A-Za-z0-9_]*)", task["source_code"], re.M)


def task_block(task: dict, snap_line: int | None, placement: str) -> str:
    """The task text placed at the requested position.

    For repair tasks an instruction line names where the code under test sits
    in the corpus (the SNAPSHOT block, with its line number and functions)."""
    tid = task["id"]
    fam = task["family"]
    head = f"===== TASK {tid} ====="
    if fam == "repair":
        where = {"tail": "earlier in this context",
                 "middle": "in the context around this block",
                 "head": "below, in this context"}[placement]
        fnames = ", ".join(f"`{n}`" for n in task_function_names(task)) or "the module"
        instr = (f"Context note: the module under test appears {where} as "
                 f"SNAPSHOT SNAP-0001 (file solution.py, defining {fnames}), "
                 f"starting at line {snap_line} of this context.")
        return f"{head}\n{instr}\n\n{task['prompt']}"
    if fam == "lean":
        return (f"{head}\n"
                "The harness supplies the header and the statement; they are repeated here "
                "for reference:\n"
                f"{task['header'].rstrip()}\n{task['goal']}\n\n"
                f"{task['prompt']}")
    # retrieval: the prompt already carries the document and the question
    return f"{head}\n{task['prompt']}"


# ---------------------------------------------------------------------------
# deterministic corpus
# ---------------------------------------------------------------------------

def make_stub(rng: random.Random, seq: int) -> str:
    verb = rng.choice(VERBS)
    noun = rng.choice(NOUNS)
    n = rng.randint(1, 3)
    args = []
    for j in range(n):
        a = f"arg{j+1}"
        t = rng.choice(("bytes", "str", "int", "float", "bool", "list", "dict", "bytes | None"))
        if rng.random() < 0.3:
            args.append(f"{a}: {t} = None" if t in ("bytes", "str") else f"{a}: {t} = 0")
        else:
            args.append(f"{a}: {t}")
    ret = rng.choice(("bytes", "str", "int", "float", "bool", "None", "list"))
    lines = [f"def {verb}_{noun}_{seq:04d}({', '.join(args)}) -> {ret}:"]
    lines.append(f'    """{rng.choice(DOC_NOTES)}')
    lines.append("")
    lines.append("    (signature only — synthetic; do not attempt to use this function.)")
    lines.append('    """')
    lines.append("    ...")
    return "\n".join(lines)


def make_log_line(rng: random.Random, t: datetime, seq: int) -> str:
    ts = t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"
    level = rng.choices(("INFO", "DEBUG", "WARN"), weights=(7, 2, 1))[0]
    return (f"{ts} {level} svc={rng.choice(SERVICES)} comp={rng.choice(COMPS)} "
            f"seq={seq} ms={rng.randint(1, 900)} msg=\"{rng.choice(LOG_MSGS)}\"")


class Corpus:
    """Deterministic block stream of stub modules and log windows.

    Blocks are size-capped (<= MAX_BLOCK_CHARS) so the final greedy assembly
    lands within a few lines of the requested char budget."""

    MAX_BLOCK_CHARS = 520

    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self._t = BASE_TIME
        self._seq = self.rng.randint(10000, 99999)
        self._block_no = 0

    def next_block(self) -> str:
        self._block_no += 1
        want_log = self.rng.random() < 0.5
        if want_log:
            return self._log_block()
        return self._stub_block()

    def _stub_block(self) -> str:
        no = self._block_no
        svc = self.rng.choice(SERVICES)
        k = self.rng.randint(1, 2)
        body = "\n\n".join(make_stub(self.rng, self._block_seq(i)) for i in range(k))
        blk = f"===== BLOCK {no:04d} | module: {svc}_stubs =====\n{body}"
        while len(blk) > self.MAX_BLOCK_CHARS and k > 1:
            k -= 1
            body = "\n\n".join(make_stub(self.rng, self._block_seq(i)) for i in range(k))
            blk = f"===== BLOCK {no:04d} | module: {svc}_stubs =====\n{body}"
        return blk

    def _block_seq(self, i: int) -> int:
        return self.rng.randint(0, 9999) + i

    def _log_block(self) -> str:
        no = self._block_no
        svc = self.rng.choice(SERVICES)
        start = self._seq
        lines = []
        for i in range(6):
            self._t += timedelta(seconds=self.rng.randint(2, 90),
                                 milliseconds=self.rng.randint(0, 999))
            lines.append(make_log_line(self.rng, self._t, start + i))
        self._seq += self.rng.randint(7, 40)
        blk = (f"===== BLOCK {no:04d} | log window svc={svc} "
               f"seq={start}-{start + 5} =====\n" + "\n".join(lines))
        while len(blk) > self.MAX_BLOCK_CHARS and len(lines) > 2:
            lines.pop()
            blk = (f"===== BLOCK {no:04d} | log window svc={svc} "
                   f"seq={start}-{start + len(lines) - 1} =====\n"
                   + "\n".join(lines))
        return blk

    def fill(self, budget: int) -> list[str]:
        """Generate blocks until the budget is filled (greedy, whole blocks)."""
        blocks: list[str] = []
        total = 0
        while True:
            blk = self.next_block()
            if blocks and total + len(blk) + 2 > budget:
                break
            blocks.append(blk)
            total += len(blk) + 2
            if total >= budget - self.MAX_BLOCK_CHARS:
                break
        # Final fit: a log block trimmed to land within one line of the budget.
        remaining = budget - total
        if remaining >= 140:
            blk = self.next_block()
            if blk.startswith("===== BLOCK") and "\n" in blk:
                header, _, rest = blk.partition("\n")
                lines = rest.split("\n")
                keep = 0
                cur = len(header) + 1
                for ln in lines:
                    if cur + len(ln) + 1 <= remaining:
                        keep += 1
                        cur += len(ln) + 1
                    else:
                        break
                if keep >= 2:
                    blk = header + "\n" + "\n".join(lines[:keep])
            blocks.append(blk)
            total += len(blk) + 2
        return blocks


def snapshot_block(task: dict) -> str:
    return ("===== SNAPSHOT SNAP-0001 | solution.py (module as deployed) =====\n"
            + task["source_code"].rstrip("\n")
            + "\n===== END SNAPSHOT SNAP-0001 =====")


# ---------------------------------------------------------------------------
# assembly
# ---------------------------------------------------------------------------

def build_prompt(task: dict, depth_tokens: int, placement: str = DEFAULT_PLACEMENT,
                 seed: int = DEFAULT_SEED) -> tuple[str, dict]:
    """Assemble the prompt. Returns (prompt_text, report_dict).

    Report keys: target_chars, chars, est_tokens, deviation_pct, task_chars,
    corpus_chars, snapshot_line (repair) / None, task_only (bool)."""
    if placement not in PLACEMENTS:
        raise SystemExit(f"INVALID_PLACEMENT: {placement!r} not in {PLACEMENTS}")
    target_chars = depth_tokens * CHARS_PER_TOKEN
    fam = task["family"]

    # Two-pass: the repair instruction cites the snapshot's line number, which
    # depends on the final layout; estimate it with a 4-digit placeholder, then
    # recompute after the corpus is sized (digit width is stable per target).
    def assemble(snap_line: int | None) -> tuple[str, dict]:
        block = task_block(task, snap_line, placement)
        tlen = len(block)
        plen = len(PREAMBLE)
        sep = len("\n\n")
        if fam == "repair":
            snaplen = len(snapshot_block(task)) + sep
        else:
            snaplen = 0
        corpus_budget = target_chars - plen - sep - tlen - (snaplen if fam == "repair" else 0)
        if corpus_budget < 600 or tlen + plen + sep >= target_chars:
            # Task alone is already at/above target depth: no padding is
            # possible; write the task (plus preamble) and say so.
            text = PREAMBLE + "\n\n" + block
            return text, {"target_chars": target_chars, "chars": len(text),
                          "est_tokens": len(text) / CHARS_PER_TOKEN,
                          "deviation_pct": (len(text) - target_chars) / target_chars * 100,
                          "task_chars": tlen, "corpus_chars": 0,
                          "snapshot_line": None, "task_only": True}

        corpus = Corpus(seed).fill(corpus_budget)
        if fam == "repair":
            # Snapshot goes ~40% down the corpus (the 'relevant code' location).
            cum = 0
            insert_at = len(corpus)
            for i, b in enumerate(corpus):
                cum += len(b) + sep
                insert_at = i
                if cum >= 0.40 * (sum(len(x) + sep for x in corpus)):
                    break
            corpus.insert(insert_at, snapshot_block(task))

        parts = [PREAMBLE]
        if placement == "head":
            parts.append(block)
            parts.extend(corpus)
        elif placement == "middle":
            half = 0
            cum = 0
            total_c = sum(len(x) + sep for x in corpus)
            for i, b in enumerate(corpus):
                half = i
                cum += len(b) + sep
                if cum >= total_c / 2:
                    break
            parts.extend(corpus[:half])
            parts.append(block)
            parts.extend(corpus[half:])
        else:  # tail
            parts.extend(corpus)
            parts.append(block)
        text = "\n\n".join(parts)

        report = {"target_chars": target_chars, "chars": len(text),
                  "est_tokens": len(text) / CHARS_PER_TOKEN,
                  "deviation_pct": (len(text) - target_chars) / target_chars * 100,
                  "task_chars": tlen, "corpus_chars": sum(len(x) for x in corpus),
                  "snapshot_line": None, "task_only": False}
        if fam == "repair":
            idx = text.find("===== SNAPSHOT SNAP-0001")
            report["snapshot_line"] = text.count("\n", 0, idx) + 1
        return text, report

    # Pass 1 with placeholder line (4 digits); pass 2 with the real line.
    _, rep1 = assemble("9999")
    snap_line = rep1.get("snapshot_line") or 1
    if fam == "repair" and not rep1["task_only"]:
        text, rep = assemble(str(snap_line))
    else:
        text, rep = assemble(None)
    return text, rep


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_report(task_id: str, depth: int, placement: str, seed: int,
                 rep: dict, out: str) -> None:
    fam_note = ""
    if rep.get("snapshot_line"):
        fam_note = (f" snapshot SNAP-0001 at line {rep['snapshot_line']} "
                    f"(solution.py)")
    print(f"depth.py: task={task_id} depth={depth} (estimate) placement={placement} "
          f"seed={seed}{fam_note}")
    print(f"prompt chars={rep['chars']} est_tokens={rep['est_tokens']:.0f} "
          f"(estimate = chars/4, not a tokenizer count) "
          f"target={rep['target_chars']} deviation={rep['deviation_pct']:+.2f}%")
    if rep.get("task_only"):
        print("NOTE: task text alone meets/exceeds the target depth; "
              "wrote a task-only prompt (no padding is possible).")
    print(f"wrote {out} ({rep['chars']} bytes)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Deterministic deep-context prompt builder (token estimate = chars/4).")
    ap.add_argument("--task", help="task id (e.g. repair_07)")
    ap.add_argument("--depth", type=int, help="target depth in estimated tokens")
    ap.add_argument("--variant", choices=PLACEMENTS, default=DEFAULT_PLACEMENT,
                    help="task placement in the context (default: tail)")
    ap.add_argument("--out", help="output file for the prompt")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED,
                    help=f"corpus seed (default {DEFAULT_SEED})")
    ap.add_argument("--selftest", action="store_true",
                    help="run built-in depth/determinism/placement checks and exit")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not (args.task and args.depth and args.out):
        ap.error("--task, --depth and --out are required (or use --selftest)")
    task = load_task(args.task)
    text, rep = build_prompt(task, args.depth, args.variant, args.seed)
    out = Path(args.out)
    if out.parent and str(out.parent) not in ("", "."):
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print_report(args.task, args.depth, args.variant, args.seed, rep, str(out))
    return 0


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------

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

    task = load_task("repair_01")  # small enough for the 8000-token tier

    # (a) depth accuracy within ±2% at the three tiers (default tail placement)
    for depth in (8000, 32000, 124000):
        text, rep = build_prompt(task, depth, "tail")
        check(f"depth {depth}: est tokens within ±2%",
              abs(rep["est_tokens"] - depth) <= 0.02 * depth,
              f"est={rep['est_tokens']:.0f} dev={rep['deviation_pct']:+.2f}%")
        check(f"depth {depth}: task text appears exactly once",
              text.count(task_block(task, rep["snapshot_line"], "tail")) == 1)
        check(f"depth {depth}: tail placement puts the task at the end",
              text.rstrip().endswith(task_block(task, rep["snapshot_line"], "tail")))

    # (b) placement variants: head task at the start, middle task mid-context
    depth = 32000
    t_head, rep_head = build_prompt(task, depth, "head")
    tb_head = task_block(task, rep_head["snapshot_line"], "head")
    check("head: task block appears exactly once", t_head.count(tb_head) == 1)
    check("head: task block near the start (<15% of length)",
          t_head.find(tb_head) < 0.15 * len(t_head),
          f"at {t_head.find(tb_head)} of {len(t_head)}")
    t_mid, rep_mid = build_prompt(task, depth, "middle")
    tb_mid = task_block(task, rep_mid["snapshot_line"], "middle")
    check("middle: task block appears exactly once", t_mid.count(tb_mid) == 1)
    c = t_mid.find(tb_mid) + len(tb_mid) / 2
    check("middle: task centre within [30%,70%] of length",
          0.30 * len(t_mid) <= c <= 0.70 * len(t_mid),
          f"centre {c} of {len(t_mid)}")

    # (c) trim-to-half: a head-placed prompt trimmed to half its length must
    # still contain the task — the generator does not rely on the padding
    # being counted (only head placement can survive a half-context window;
    # that is the point of the check).
    half = t_head[: len(t_head) // 2]
    check("head prompt trimmed to half still contains the task",
          tb_head in half)

    # (d) the fill is traversal content, not repetition: block headers, stub
    # def lines and log lines are all unique.
    text = t_head
    headers = [ln for ln in text.splitlines() if ln.startswith("===== BLOCK")]
    defs = [ln for ln in text.splitlines() if ln.startswith("def ")]
    logs = [ln for ln in text.splitlines() if ln[:4].isdigit() and "T" in ln[:20]
            and "Z " in ln]
    check("corpus: every block header is unique", len(headers) == len(set(headers)),
          f"{len(headers)} headers, {len(set(headers))} unique")
    check("corpus: every stub def line is unique", len(defs) == len(set(defs)),
          f"{len(defs)} defs, {len(set(defs))} unique")
    check("corpus: every log line is unique", len(logs) == len(set(logs)),
          f"{len(logs)} log lines, {len(set(logs))} unique")

    # (e) determinism: two full CLI runs with the same args -> byte-identical
    # files (verified with cmp on the real files).
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(prefix="depth_selftest_") as td:
        outs = []
        for i in range(2):
            out = Path(td) / f"p{i}.txt"
            cp = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()),
                 "--task", "repair_01", "--depth", "8000", "--out", str(out)],
                capture_output=True, text=True)
            if cp.returncode != 0:
                check(f"CLI run {i} exits 0", False, cp.stderr[:200])
                break
            outs.append(out)
        else:
            check("CLI runs exit 0", True)
            a, b = outs[0].read_bytes(), outs[1].read_bytes()
            check("two runs byte-identical (in-memory)", a == b,
                  f"lens {len(a)} vs {len(b)}")
            cmp = subprocess.run(["cmp", str(outs[0]), str(outs[1])],
                                 capture_output=True)
            check("two runs byte-identical (cmp)", cmp.returncode == 0,
                  cmp.stderr.decode()[:200])
            diff_seed = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()),
                 "--task", "repair_01", "--depth", "8000", "--seed", "42",
                 "--out", str(Path(td) / "p_seed42.txt")], capture_output=True)
            c3 = (Path(td) / "p_seed42.txt").read_bytes()
            check("different seed -> different corpus", c3 != a)

    print(f"selftest: {0 if failures == 0 else failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
