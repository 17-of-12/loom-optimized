"""Warm-vs-cold separation: the core rule from the 2026-11-29 capwin notes.

A probe must have a *separation* it can demonstrate, not a threshold it
assumes. The 48 K case: the "warm (<15 s)" test reported 4/4 hits because
the *cold* prefill was itself 12.6 s -- the threshold could not tell a hit
from a miss.

``demonstrate_separation()`` therefore:

* takes ONE prompt and uses it byte-identical for all three requests (the
  distinct-prefix failure of the "concurrent" requests is unrepresentable),
* measures TTFT of a cold request, an immediate repeat, and an idle-gap
  repeat,
* returns a :class:`SeparationVerdict` that ALWAYS carries the observed
  absolute numbers, the observed spread, and the thresholds used. No
  verdict path can omit the spread.

Verdicts
--------
SEPARATED      the best repeat is at least ``speedup_required`` (default 3)
               x faster than cold -- the separation is demonstrated.
NOT_SEPARATED  all three TTFTs are within ``rel_spread <= max_rel_spread``
               (default 0.25) -- a fixed "warm" threshold could not tell a
               hit from a cold prefill; the verdict reports the absolute
               numbers and refuses to call it a hit.
INCONCLUSIVE   everything else (variance too high to claim either way), or
               any missing/non-positive TTFT measurement.

``rel_spread = (max - min) / median`` over the three observed TTFTs.
"""
from __future__ import annotations

import hashlib
import statistics
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from tools.probe.session import ProbeResult

SEPARATED = "SEPARATED"
NOT_SEPARATED = "NOT_SEPARATED"
INCONCLUSIVE = "INCONCLUSIVE"
VERDICTS = (SEPARATED, NOT_SEPARATED, INCONCLUSIVE)

DEFAULT_SPEEDUP_REQUIRED = 3.0
DEFAULT_MAX_REL_SPREAD = 0.25
DEFAULT_GAP_S = 30.0


@dataclass(frozen=True)
class SeparationVerdict:
    """A separation protocol result. The thresholds and the observed
    absolute numbers + spread are always present, on every verdict path."""

    verdict: str
    cold: ProbeResult
    immediate: ProbeResult
    gap: ProbeResult
    speedup_required: float
    max_rel_spread: float
    gap_s: float
    speedup: Optional[float]          # cold.ttft / best-repeat.ttft
    best_repeat: Optional[str]        # "immediate" | "gap"
    rel_spread: Optional[float]       # (max-min)/median over all three
    prompt_sha256: str                # one prompt for all three requests
    reasons: List[str] = field(default_factory=list)

    @property
    def ttfts(self) -> Dict[str, Optional[float]]:
        return {
            "cold": self.cold.ttft_s,
            "immediate": self.immediate.ttft_s,
            "gap": self.gap.ttft_s,
        }

    def to_dict(self) -> Dict:
        return {
            "verdict": self.verdict,
            "ttfts": self.ttfts,
            "speedup": self.speedup,
            "best_repeat": self.best_repeat,
            "rel_spread": self.rel_spread,
            "thresholds": {
                "speedup_required": self.speedup_required,
                "max_rel_spread": self.max_rel_spread,
                "gap_s": self.gap_s,
            },
            "prompt_sha256": self.prompt_sha256,
            "reasons": list(self.reasons),
            "requests": {
                "cold": self.cold.to_dict(),
                "immediate": self.immediate.to_dict(),
                "gap": self.gap.to_dict(),
            },
        }


def demonstrate_separation(ask: Callable[[str], ProbeResult], prompt: str, *,
                           gap_s: float = DEFAULT_GAP_S,
                           speedup_required: float = DEFAULT_SPEEDUP_REQUIRED,
                           max_rel_spread: float = DEFAULT_MAX_REL_SPREAD,
                           sleep: Callable[[float], None] = time.sleep) -> SeparationVerdict:
    """Run the cold / immediate-repeat / idle-gap-repeat protocol.

    ``ask(prompt)`` must return a :class:`ProbeResult` (e.g.
    ``SessionClient.complete`` bound to one session and model). The same
    ``prompt`` string is passed to all three calls; the prompt's SHA-256 is
    recorded in the verdict so the identity of the three requests is
    verifiable in the output.

    ``gap_s`` is the idle gap before the third request (0 = back-to-back).
    ``sleep`` is injectable for tests.
    """
    if not isinstance(prompt, str) or not prompt:
        raise ValueError(
            "prompt must be a non-empty string, used byte-identical for all "
            "three requests")
    if speedup_required <= 1.0:
        raise ValueError("speedup_required must be > 1.0")
    if max_rel_spread < 0.0:
        raise ValueError("max_rel_spread must be >= 0.0")
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    cold = ask(prompt)
    immediate = ask(prompt)
    if gap_s > 0:
        sleep(float(gap_s))
    gap = ask(prompt)

    ttfts = [cold.ttft_s, immediate.ttft_s, gap.ttft_s]
    if any(t is None or t <= 0 for t in ttfts):
        return SeparationVerdict(
            INCONCLUSIVE, cold, immediate, gap,
            speedup_required, max_rel_spread, gap_s,
            None, None, None, digest,
            ["missing or non-positive ttft measurement(s): %r" % (ttfts,)])

    vals = list(ttfts)
    med = statistics.median(vals)
    rel_spread = (max(vals) - min(vals)) / med
    repeats = {"immediate": immediate.ttft_s, "gap": gap.ttft_s}
    best_repeat = min(repeats, key=repeats.get)
    speedup = cold.ttft_s / repeats[best_repeat]

    if speedup >= speedup_required:
        return SeparationVerdict(
            SEPARATED, cold, immediate, gap,
            speedup_required, max_rel_spread, gap_s,
            speedup, best_repeat, rel_spread, digest,
            ["best repeat %r is %.2fx faster than cold (%.3fs vs %.3fs); "
             "required >= %.1fx -- separation demonstrated"
             % (best_repeat, speedup, repeats[best_repeat], cold.ttft_s,
                speedup_required)])
    if rel_spread <= max_rel_spread:
        return SeparationVerdict(
            NOT_SEPARATED, cold, immediate, gap,
            speedup_required, max_rel_spread, gap_s,
            speedup, best_repeat, rel_spread, digest,
            ["all three ttfts within rel_spread %.4f <= %.2f "
             "(cold=%.3fs, immediate=%.3fs, gap=%.3fs): a fixed 'warm' "
             "threshold could not tell a hit from a cold prefill; refusing "
             "to call it a hit"
             % (rel_spread, max_rel_spread, ttfts[0], ttfts[1], ttfts[2])])
    return SeparationVerdict(
        INCONCLUSIVE, cold, immediate, gap,
        speedup_required, max_rel_spread, gap_s,
        speedup, best_repeat, rel_spread, digest,
        ["variance too high to claim either way: best speedup %.2fx < %.1fx "
         "and rel_spread %.4f > %.2f"
         % (speedup, speedup_required, rel_spread, max_rel_spread)])
