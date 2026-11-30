"""Tests for tools.probe.session -- headers, TTFT, cache_hit."""
from __future__ import annotations

import pytest

from tools.probe.session import (
    ProbeRequestError,
    ProbeResult,
    SessionClient,
    stable_session_id,
)

FIRST_CHUNK_DELAY_S = 0.05


def _sse_route(cached_tokens):
    """SSE route: one delayed content chunk, then a final usage chunk.

    cached_tokens: int -> prompt_tokens_details.cached_tokens = value;
                    None -> usage without prompt_tokens_details.
    """
    def route(method, body, headers):
        events = [(FIRST_CHUNK_DELAY_S,
                   {"choices": [{"delta": {"content": "ok"}}]})]
        usage = {"prompt_tokens": 123, "completion_tokens": 1}
        if cached_tokens is not None:
            usage["prompt_tokens_details"] = {
                "cached_tokens": cached_tokens}
        events.append((0.0, {"choices": [], "usage": usage}))
        return (200, events)
    return route


def test_always_sends_session_and_model_headers(make_server):
    srv = make_server({"/v1/chat/completions": _sse_route(0)})
    client = SessionClient(srv.base_url, "agent-1", "model-x")
    result = client.complete("hello", max_tokens=2)
    req = srv.requests[0]
    assert req["method"] == "POST"
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["x-loom-session"] == "agent-1"
    assert req["headers"]["x-loom-model"] == "model-x"
    assert req["body"]["stream"] is True
    assert result.session == "agent-1"
    assert result.model == "model-x"


@pytest.mark.parametrize("bad_session", ["", "   ", None])
def test_rejects_missing_session(make_server, bad_session):
    with pytest.raises(ValueError, match="X-Loom-Session"):
        SessionClient("http://127.0.0.1:1", bad_session, "model-x")


def test_rejects_missing_model(make_server):
    with pytest.raises(ValueError, match="X-Loom-Model"):
        SessionClient("http://127.0.0.1:1", "agent-1", "  ")


def test_ttft_measured_from_stream(make_server):
    srv = make_server({"/v1/chat/completions": _sse_route(0)})
    client = SessionClient(srv.base_url, "agent-1", "model-x")
    result = client.complete("hello")
    assert result.ttft_s is not None
    # the stub delays the first chunk by FIRST_CHUNK_DELAY_S, so TTFT
    # must be at least that (minus no clock skew: sleep happens after t0)
    assert result.ttft_s >= FIRST_CHUNK_DELAY_S - 0.005
    assert 0 < result.ttft_s <= result.wall_s
    assert result.prompt_tokens == 123
    assert result.completion_tokens == 1


def test_cache_hit_true_when_cached_tokens_positive(make_server):
    srv = make_server({"/v1/chat/completions": _sse_route(64)})
    result = SessionClient(srv.base_url, "a", "m").complete("hello")
    assert result.cached_tokens == 64
    assert result.cache_hit is True


def test_cache_hit_false_when_cached_tokens_zero(make_server):
    srv = make_server({"/v1/chat/completions": _sse_route(0)})
    result = SessionClient(srv.base_url, "a", "m").complete("hello")
    assert result.cached_tokens == 0
    assert result.cache_hit is False


def test_cache_hit_none_when_details_absent(make_server):
    srv = make_server({"/v1/chat/completions": _sse_route(None)})
    result = SessionClient(srv.base_url, "a", "m").complete("hello")
    assert result.cached_tokens is None
    assert result.cache_hit is None  # no usage detail -> no claim


def test_http_error_raises_probe_request_error(make_server):
    srv = make_server({"/v1/chat/completions":
                       lambda m, b, h: (503, {"error": "busy"})})
    client = SessionClient(srv.base_url, "a", "m")
    with pytest.raises(ProbeRequestError) as ei:
        client.complete("hello")
    assert ei.value.status == 503


def test_probe_result_to_dict_shape():
    r = ProbeResult(session="s", model="m", ttft_s=1.0, prompt_tokens=5,
                    cached_tokens=0, cache_hit=False, completion_tokens=1,
                    wall_s=2.0)
    d = r.to_dict()
    assert d["cache_hit"] is False
    assert d["ttft_s"] == 1.0
    assert d["usage_present"] is False


@pytest.mark.parametrize("agent, expected", [
    ("My Agent", "probe-my-agent"),
    ("worker 7", "probe-worker-7"),
])
def test_stable_session_id_deterministic(agent, expected):
    assert stable_session_id(agent) == expected
    assert stable_session_id(agent) == expected  # stable across calls
    assert stable_session_id(agent, "run-1") == expected + "-run-1"


def test_stable_session_id_rejects_empty():
    with pytest.raises(ValueError):
        stable_session_id("   ")
