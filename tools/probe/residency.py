"""Residency polling: HTTP 200 from /v1/models is NOT residency.

Failure mode prevented (tools/c2/capwin-20261129/NOTES.md): the first
capacity-window pass polled /v1/models "as soon as it answered HTTP 200" and
recorded ``models=0`` for all four variants -- four false negatives, because
the endpoint answers before the model is resident. A correct poll shows
residency in ~5 s.

``wait_resident()`` can only return after it has seen the model id inside
``data[]``. A 200 with an empty (or foreign-model) ``data[]`` is a "not
yet" and is retried until the deadline raises :class:`ModelNotResidentError`.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable, List

from tools.probe.session import ProbeRequestError


class ModelNotResidentError(Exception):
    """The model never appeared in /v1/models ``data[]`` before the timeout."""

    def __init__(self, model: str, base_url: str, timeout_s: float,
                 polls: int, last_data: List[Any]) -> None:
        super().__init__(
            "model %r not resident at %s after %.1f s (%d polls, last data=%r)"
            % (model, base_url, timeout_s, polls, last_data))
        self.model = model
        self.base_url = base_url
        self.timeout_s = timeout_s
        self.polls = polls
        self.last_data = last_data


def fetch_models(base_url: str, *, timeout_s: float = 10.0) -> List[Any]:
    """GET /v1/models and return the ``data[]`` list (possibly empty).

    An HTTP error is a transport failure (:class:`ProbeRequestError`); a 200
    with an empty or malformed ``data[]`` is a normal "not resident yet"
    observation, never a residency claim.
    """
    req = urllib.request.Request(base_url.rstrip("/") + "/v1/models")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise ProbeRequestError(
            "HTTP %s from /v1/models on %s" % (e.code, base_url),
            status=e.code) from e
    except urllib.error.URLError as e:
        raise ProbeRequestError(
            "no response from %s: %s" % (base_url, e.reason)) from e
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, list) else []


def wait_resident(base_url: str, model: str, *,
                  timeout_s: float = 300.0,
                  poll_interval_s: float = 1.0,
                  clock: Callable[[], float] = time.monotonic,
                  sleep: Callable[[float], None] = time.sleep) -> dict:
    """Poll /v1/models until ``model`` is PRESENT in ``data[]``.

    Returns the matching ``data[]`` entry. Never returns on HTTP 200 alone:
    an empty ``data[]`` or one without the model id is retried. Raises
    :class:`ModelNotResidentError` once the deadline passes. At least one
    poll always happens, even for ``timeout_s <= 0``.
    """
    deadline = clock() + max(0.0, float(timeout_s))
    polls = 0
    last_data: List[Any] = []
    while True:
        polls += 1
        last_data = fetch_models(base_url)
        for entry in last_data:
            if isinstance(entry, dict) and entry.get("id") == model:
                return entry
        if clock() >= deadline:
            break
        sleep(min(float(poll_interval_s), max(0.0, deadline - clock())))
    raise ModelNotResidentError(model, base_url, float(timeout_s), polls, last_data)
