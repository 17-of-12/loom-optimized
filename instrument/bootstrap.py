#!/usr/bin/env python3
"""Paired bootstrap test of a task pass-rate difference (arm A vs arm B).

Self-contained, stdlib only. Implements the "paired, not pooled" statistic
from docs/INSTRUMENT.md ("The design that makes it decisive"): the same tasks,
same order, resampled together; the 95% CI of the paired difference must
exclude zero, and the pre-registered margin must be met, before a difference
counts as a result.

Usage:
  python3 instrument/bootstrap.py --a A.json --b B.json
      [--margin 0.20] [--seed 1712] [--resamples 10000]
  python3 instrument/bootstrap.py --selftest

Inputs: each file is either a JSON array of 0/1 values (one per task) or a
JSON object {task_id: 0/1}. Arms are paired: equal length (arrays) or
identical key sets (objects) are required.

diff = mean(A) - mean(B). The CI resamples task indices with replacement
(seeded), drawing the same index set for both arms each replicate.

Output: one compact JSON line, then a human line:
  n=.. diff=.. ci95=[..,..] excludes_zero=.. margin=0.20 margin_met=true
margin_met is |diff| >= margin.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import subprocess
import sys
import tempfile
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

DEFAULT_MARGIN = 0.20
DEFAULT_SEED = 1712
DEFAULT_RESAMPLES = 10000


def load_outcomes(path: str) -> dict[str, int]:
    """Load a 0/1 outcome map from a JSON array or {task_id: 0/1} object."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = [("_t%06d" % i, v) for i, v in enumerate(raw)]
    else:
        raise ValueError(f"{path}: expected a JSON array or object, got {type(raw).__name__}")
    out: dict[str, int] = {}
    for key, v in items:
        if isinstance(v, bool):
            v = int(v)
        if not isinstance(v, (int, float)) or v not in (0, 1):
            raise ValueError(f"{path}: outcome for {key!r} must be 0 or 1, got {v!r}")
        out[str(key)] = int(v)
    return out


def pair_arms(a: dict[str, int], b: dict[str, int]) -> list[str]:
    """Require the two arms to be paired; return the shared key order."""
    if set(a) != set(b):
        only_a = sorted(set(a) - set(b))[:5]
        only_b = sorted(set(b) - set(a))[:5]
        raise ValueError(
            f"arms are not paired: {len(set(a) - set(b))} keys only in A (e.g. {only_a}), "
            f"{len(set(b) - set(a))} keys only in B (e.g. {only_b})"
        )
    keys = sorted(a)
    if not keys:
        raise ValueError("arms are empty; nothing to compare")
    return keys


def percentile(sorted_vals: list[float], p: float) -> float:
    """Linear-interpolation percentile (numpy 'linear' method) on sorted input."""
    if not sorted_vals:
        raise ValueError("percentile of empty list")
    k = (len(sorted_vals) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def bootstrap_ci(diffs: list[int], resamples: int, seed: int) -> tuple[float, float]:
    """95% CI of the paired difference by resampling task indices with replacement."""
    n = len(diffs)
    if resamples < 2:
        raise ValueError("resamples must be >= 2")
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(resamples):
        s = 0
        for i in rng.choices(range(n), k=n):
            s += diffs[i]
        draws.append(s / n)
    draws.sort()
    return percentile(draws, 0.025), percentile(draws, 0.975)


def run(a_path: str, b_path: str, margin: float, seed: int, resamples: int) -> dict:
    a = load_outcomes(a_path)
    b = load_outcomes(b_path)
    keys = pair_arms(a, b)
    n = len(keys)
    av = [a[k] for k in keys]
    bv = [b[k] for k in keys]
    diffs = [x - y for x, y in zip(av, bv)]
    mean_a = sum(av) / n
    mean_b = sum(bv) / n
    diff = mean_a - mean_b
    lo, hi = bootstrap_ci(diffs, resamples, seed)
    # Exact rational comparison for the margin gate: outcomes are integers, so
    # the difference is (sum(A)-sum(B))/n and the CLI margin is a decimal that
    # round-trips through str(). Float diff (0.7-0.5=0.19999...) would lose.
    margin_met = (abs(Fraction(sum(av) - sum(bv), n))
                  >= Fraction(Decimal(str(margin))))
    return {
        "n": n,
        "mean_a": round(mean_a, 6),
        "mean_b": round(mean_b, 6),
        "diff": round(diff, 6),
        "ci95": [round(lo, 6), round(hi, 6)],
        "excludes_zero": bool(lo > 0.0 or hi < 0.0),
        "margin": margin,
        "margin_met": margin_met,
        "seed": seed,
        "resamples": resamples,
    }


def format_human(r: dict) -> str:
    return (
        f"n={r['n']} diff={r['diff']:.4f} ci95=[{r['ci95'][0]:.4f},{r['ci95'][1]:.4f}] "
        f"excludes_zero={'true' if r['excludes_zero'] else 'false'} "
        f"margin={r['margin']:.2f} margin_met={'true' if r['margin_met'] else 'false'}"
    )


def emit(r: dict) -> str:
    return json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" + format_human(r) + "\n"


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj), encoding="utf-8")


def _selftest() -> int:
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        tag = "PASS" if ok else "FAIL"
        if not ok:
            failures += 1
        line = f"{tag} {name}"
        if detail and not ok:
            line += f" ({detail})"
        print(line)

    here = Path(__file__).resolve()

    with tempfile.TemporaryDirectory(prefix="bootstrap_selftest_") as td:
        td = Path(td)

        # (a) n=50, A passes 0-34, B passes 0-24: diff 0.20, CI excludes 0, margin met.
        a_path = td / "a.json"
        b_path = td / "b.json"
        a = {str(i): (1 if i <= 34 else 0) for i in range(50)}
        b = {str(i): (1 if i <= 24 else 0) for i in range(50)}
        _write_json(a_path, a)
        _write_json(b_path, b)
        r = run(str(a_path), str(b_path), DEFAULT_MARGIN, DEFAULT_SEED, DEFAULT_RESAMPLES)
        check(
            "a: diff is 0.20",
            abs(r["diff"] - 0.20) < 1e-9,
            f"diff={r['diff']}",
        )
        check(
            "a: ci95 excludes 0",
            r["excludes_zero"] is True,
            f"ci95={r['ci95']}",
        )
        check("a: margin_met true", r["margin_met"] is True, f"margin_met={r['margin_met']}")

        # (b) n=50, A passes 0-29, B passes 0-28: diff 0.02, CI includes 0, no margin.
        a2 = {str(i): (1 if i <= 29 else 0) for i in range(50)}
        b2 = {str(i): (1 if i <= 28 else 0) for i in range(50)}
        a_path2 = td / "a2.json"
        b_path2 = td / "b2.json"
        _write_json(a_path2, a2)
        _write_json(b_path2, b2)
        r2 = run(str(a_path2), str(b_path2), DEFAULT_MARGIN, DEFAULT_SEED, DEFAULT_RESAMPLES)
        check(
            "b: ci95 includes 0",
            r2["excludes_zero"] is False,
            f"ci95={r2['ci95']}",
        )
        check("b: margin_met false", r2["margin_met"] is False, f"margin_met={r2['margin_met']}")

        # (c) determinism: two CLI runs on identical input produce byte-identical output.
        outs = []
        for _ in range(2):
            cp = subprocess.run(
                [sys.executable, str(here), "--a", str(a_path), "--b", str(b_path),
                 "--seed", str(DEFAULT_SEED), "--resamples", str(DEFAULT_RESAMPLES)],
                capture_output=True,
            )
            if cp.returncode != 0:
                check("c: CLI runs exit 0", False, f"rc={cp.returncode} stderr={cp.stderr.decode()[:200]}")
                break
            outs.append(cp.stdout)
        else:
            check("c: CLI runs exit 0", True)
            check(
                "c: two runs byte-identical",
                outs[0] == outs[1],
                f"len0={len(outs[0])} len1={len(outs[1])}",
            )

    print(f"selftest: {0 if failures == 0 else failures} failure(s)")
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Paired bootstrap test of arm A vs arm B pass rates.")
    ap.add_argument("--a", help="JSON outcomes for arm A (array of 0/1 or {task_id: 0/1})")
    ap.add_argument("--b", help="JSON outcomes for arm B (array of 0/1 or {task_id: 0/1})")
    ap.add_argument("--margin", type=float, default=DEFAULT_MARGIN,
                    help="pre-registered minimum |diff| worth acting on (default 0.20)")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED, help="RNG seed (default 1712)")
    ap.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES,
                    help="bootstrap replicates (default 10000)")
    ap.add_argument("--selftest", action="store_true", help="run built-in checks and exit")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not (args.a and args.b):
        ap.error("--a and --b are required (or use --selftest)")

    try:
        r = run(args.a, args.b, args.margin, args.seed, args.resamples)
    except (ValueError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(emit(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
