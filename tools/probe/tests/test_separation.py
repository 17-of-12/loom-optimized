"""Tests for tools.probe.separation -- the demonstrate-don't-assume rule.

Numbers mirror tools/c2/capwin-20261129/NOTES.md:
* 43.2 / 0.6 / 6.7  -> the working 124 K single-head case (SEPARATED)
* 12.5 / 12.6 / 12.6 -> the 48 K case the <15 s threshold misread as 4/4 hits
  (NOT_SEPARATED: refuse to call it a hit)
"""
from __future__ import annotations

import pytest

from tools.probe import separation
from tools.probe.separation import (
    INCONCLUSIVE,
    NOT_SEPARATED,
    SEPARATED,
    demonstrate_separation,
)
from tools.probe.session import ProbeResult

PROMPT = "same prompt for all three requests"


def R(ttft) -> ProbeResult:
    return ProbeResult(session="agent-1", model="m", ttft_s=ttft,
                       prompt_tokens=100, cached_tokens=None,
                       cache_hit=None, completion_tokens=1,
                       wall_s=(ttft if ttft is not None else 0.1))


def ask_sequence(ttfts, prompt_log, sleeps):
    def ask(prompt):
        prompt_log.append(prompt)
        return R(ttfts.pop(0))
    return ask


def test_separated_on_124k_shape():
    log, sleeps = [], []
    v = demonstrate_separation(
        ask_sequence([43.2, 0.6, 6.7], log, sleeps), PROMPT,
        gap_s=30.0, sleep=sleeps.append)
    assert v.verdict == SEPARATED
    assert v.best_repeat == "immediate"
    assert v.speedup == pytest.approx(43.2 / 0.6)
    # the idle-gap repeat is what the plan relies on: it must have slept
    assert sleeps == [30.0]
    # one prompt, byte-identical, three times
    assert log == [PROMPT, PROMPT, PROMPT]
    assert v.prompt_sha256 == __import__("hashlib").sha256(
        PROMPT.encode()).hexdigest()
    # no threshold without the observed spread
    assert v.rel_spread is not None
    assert v.speedup_required == 3.0
    assert v.max_rel_spread == 0.25
    assert v.reasons


def test_gap_repeat_can_carry_the_separation():
    v = demonstrate_separation(
        ask_sequence([48.7, 45.0, 6.7], [], []), PROMPT, gap_s=0,
        sleep=lambda s: None)
    assert v.verdict == SEPARATED
    assert v.best_repeat == "gap"


def test_not_separated_on_48k_shape_refuses_to_call_it_a_hit():
    """The capwin failure: cold prefill 12.6 s, repeat 12.6 s. A 'warm <15 s'
    threshold reported 4/4 hits; the correct verdict is NOT_SEPARATED with
    the absolute numbers reported."""
    v = demonstrate_separation(
        ask_sequence([12.5, 12.6, 12.6], [], []), PROMPT, gap_s=0,
        sleep=lambda s: None)
    assert v.verdict == NOT_SEPARATED
    assert v.verdict != SEPARATED  # refused: no demonstrated separation
    assert v.ttfts == {"cold": 12.5, "immediate": 12.6, "gap": 12.6}
    assert v.rel_spread == pytest.approx((12.6 - 12.5) / 12.6)
    assert "refusing to call it a hit" in " ".join(v.reasons)
    d = v.to_dict()
    assert d["thresholds"] == {"speedup_required": 3.0,
                               "max_rel_spread": 0.25, "gap_s": 0.0}
    assert d["ttfts"]["cold"] == 12.5  # absolutes always reported


def test_inconclusive_when_variance_too_high():
    """2.88x is not 3x, and the three values are not similar either:
    neither claim is demonstrated."""
    v = demonstrate_separation(
        ask_sequence([43.2, 15.0, 15.0], [], []), PROMPT, gap_s=0,
        sleep=lambda s: None)
    assert v.verdict == INCONCLUSIVE
    assert v.speedup == pytest.approx(43.2 / 15.0)
    assert v.rel_spread == pytest.approx((43.2 - 15.0) / 15.0)
    assert v.rel_spread > v.max_rel_spread  # why it is not NOT_SEPARATED


def test_inconclusive_when_ttft_missing():
    v = demonstrate_separation(
        ask_sequence([None, 0.6, 6.7], [], []), PROMPT, gap_s=0,
        sleep=lambda s: None)
    assert v.verdict == INCONCLUSIVE
    assert v.speedup is None
    assert v.rel_spread is None
    assert any("missing" in r for r in v.reasons)


def test_inconclusive_when_ttft_zero():
    v = demonstrate_separation(
        ask_sequence([0.0, 0.6, 6.7], [], []), PROMPT, gap_s=0,
        sleep=lambda s: None)
    assert v.verdict == INCONCLUSIVE


def test_spread_and_thresholds_present_on_every_verdict_path():
    for ttfts in (
        [43.2, 0.6, 6.7],   # SEPARATED
        [12.5, 12.6, 12.6], # NOT_SEPARATED
        [43.2, 15.0, 15.0], # INCONCLUSIVE
        [None, 0.6, 6.7],   # INCONCLUSIVE (missing)
    ):
        v = demonstrate_separation(ask_sequence(list(ttfts), [], []),
                                   PROMPT, gap_s=0, sleep=lambda s: None)
        assert v.speedup_required == 3.0
        assert v.max_rel_spread == 0.25
        assert v.gap_s == 0.0
        assert len(v.reasons) >= 1
        d = v.to_dict()
        assert "thresholds" in d and "rel_spread" in d and "ttfts" in d


def test_no_gap_sleep_when_gap_s_zero():
    sleeps = []
    demonstrate_separation(ask_sequence([10.0, 10.0, 10.0], [], []),
                           PROMPT, gap_s=0, sleep=sleeps.append)
    assert sleeps == []


def test_rejects_empty_prompt():
    with pytest.raises(ValueError):
        demonstrate_separation(lambda p: R(1.0), "", gap_s=0)


def test_rejects_bad_thresholds():
    with pytest.raises(ValueError):
        demonstrate_separation(lambda p: R(1.0), PROMPT, gap_s=0,
                               speedup_required=1.0)
    with pytest.raises(ValueError):
        demonstrate_separation(lambda p: R(1.0), PROMPT, gap_s=0,
                               max_rel_spread=-0.1)


def test_verdict_constants():
    assert separation.VERDICTS == (SEPARATED, NOT_SEPARATED, INCONCLUSIVE)
