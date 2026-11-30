"""Tests for tools.probe.residency -- 200-with-empty-data is NOT residency."""
from __future__ import annotations

import pytest

from tools.probe.residency import (
    ModelNotResidentError,
    fetch_models,
    wait_resident,
)
from tools.probe.session import ProbeRequestError


def test_http_200_with_empty_data_is_never_resident(make_server):
    """The capwin failure: the endpoint answers 200 before the model is
    resident. The waiter must NOT return on that; it must keep polling and
    time out with the named error."""
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200, {"data": []})})
    with pytest.raises(ModelNotResidentError) as ei:
        wait_resident(srv.base_url, "model-x",
                      timeout_s=0.4, poll_interval_s=0.05)
    # every poll got HTTP 200 with empty data[] -- none of them returned
    assert all(r["path"] == "/v1/models" for r in srv.requests)
    assert len(srv.requests) >= 3  # it retried instead of returning
    assert ei.value.model == "model-x"
    assert ei.value.last_data == []
    assert ei.value.polls == len(srv.requests)
    assert ei.value.polls >= 3


def test_foreign_model_in_data_is_never_our_residency(make_server):
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200,
                                        {"data": [{"id": "some-other-model"}]})})
    with pytest.raises(ModelNotResidentError):
        wait_resident(srv.base_url, "model-x",
                      timeout_s=0.3, poll_interval_s=0.05)


def test_returns_entry_when_model_present(make_server):
    entry = {"id": "model-x", "context_capacity": 196608}
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200,
                                        {"data": [{"id": "other"}, entry]})})
    got = wait_resident(srv.base_url, "model-x",
                        timeout_s=5.0, poll_interval_s=0.05)
    assert got == entry
    assert len(srv.requests) == 1  # found on first poll, no wasted polls


def test_empty_then_present_returns_after_residency(make_server):
    """The capwin shape: empty for a while, resident ~5 s later."""
    calls = {"n": 0}

    def models_route(method, body, headers):
        calls["n"] += 1
        if calls["n"] < 3:
            return (200, {"data": []})
        return (200, {"data": [{"id": "model-x", "ctx": 99}]})

    srv = make_server({"/v1/models": models_route})
    entry = wait_resident(srv.base_url, "model-x",
                          timeout_s=5.0, poll_interval_s=0.02)
    assert entry == {"id": "model-x", "ctx": 99}
    assert calls["n"] == 3


def test_timeout_zero_still_polls_once(make_server):
    srv = make_server({"/v1/models": lambda m, b, h: (200, {"data": []})})
    with pytest.raises(ModelNotResidentError) as ei:
        wait_resident(srv.base_url, "model-x",
                      timeout_s=0, poll_interval_s=0.05)
    assert ei.value.polls == 1


def test_http_failure_is_a_probe_request_error(make_server):
    srv = make_server({"/v1/models": lambda m, b, h: (500, {"error": "boom"})})
    with pytest.raises(ProbeRequestError):
        wait_resident(srv.base_url, "model-x", timeout_s=1.0)


def test_malformed_data_field_counts_as_not_resident(make_server):
    """A 200 whose body lacks a usable data[] list must not count."""
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200, {"models": [{"id": "model-x"}]})})
    with pytest.raises(ModelNotResidentError):
        wait_resident(srv.base_url, "model-x",
                      timeout_s=0.3, poll_interval_s=0.05)


def test_fetch_models_returns_list(make_server):
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200, {"data": [{"id": "a"}]})})
    assert fetch_models(srv.base_url) == [{"id": "a"}]
