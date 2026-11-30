"""Client wrapper for loom-serve's OpenAI-compatible endpoint.

Failure mode prevented (tools/c2/capwin-20261129/NOTES.md): the prefix-reuse
probe issued four "concurrent" requests that carried different prefixes, so
none could hit, and nothing tied the requests to a stable logical identity.
Here:

* every request ALWAYS carries ``X-Loom-Session`` (stable per logical agent:
  one ``SessionClient`` instance holds one session name for its whole
  lifetime) and ``X-Loom-Model``. The client cannot be constructed without
  both, so a probe request missing either header is unrepresentable.
* TTFT is measured from the monotonic clock at request start to the first
  non-empty content/reasoning delta of the stream.
* ``cache_hit`` is derived from the response's
  ``usage.prompt_tokens_details.cached_tokens`` when present, else ``None``.
  Absence of usage means "no claim", not "no hit".
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

DEFAULT_BASE_URL = "http://127.0.0.1:8402"


class ProbeRequestError(RuntimeError):
    """HTTP/transport failure while probing."""

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ProbeResult:
    """One streaming completion, measured."""

    session: str
    model: str
    ttft_s: Optional[float]
    prompt_tokens: Optional[int]
    cached_tokens: Optional[int]
    cache_hit: Optional[bool]
    completion_tokens: Optional[int]
    wall_s: float
    usage: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session": self.session,
            "model": self.model,
            "ttft_s": self.ttft_s,
            "prompt_tokens": self.prompt_tokens,
            "cached_tokens": self.cached_tokens,
            "cache_hit": self.cache_hit,
            "completion_tokens": self.completion_tokens,
            "wall_s": self.wall_s,
            "usage_present": self.usage is not None,
        }


def stable_session_id(agent: str, suffix: str = "") -> str:
    """Deterministic ``X-Loom-Session`` value for a logical agent name.

    The same agent name always yields the same session id, so a logical
    agent's requests are stable across runs and restarts.
    """
    if not agent or not str(agent).strip():
        raise ValueError("agent name must be a non-empty string")
    slug = re.sub(r"[^a-z0-9]+", "-", str(agent).lower()).strip("-")
    if not slug:
        raise ValueError("agent name %r has no usable characters" % agent)
    return "probe-" + slug + ("-" + suffix if suffix else "")


class SessionClient:
    """Streaming probe client. ``X-Loom-Session`` and ``X-Loom-Model`` are
    always sent on every request from an instance."""

    def __init__(self, base_url: str, session: str, model: str,
                 *, timeout_s: float = 600.0) -> None:
        if not session or not str(session).strip():
            raise ValueError(
                "session is required: every request must carry X-Loom-Session "
                "(stable per logical agent)")
        if not model or not str(model).strip():
            raise ValueError(
                "model is required: every request must carry X-Loom-Model")
        if not base_url:
            raise ValueError("base_url is required")
        self.base_url = str(base_url).rstrip("/")
        self.session = str(session)
        self.model = str(model)
        self.timeout_s = float(timeout_s)

    def headers(self) -> Dict[str, str]:
        """The exact identity headers on every request from this client."""
        return {
            "X-Loom-Session": self.session,
            "X-Loom-Model": self.model,
            "Content-Type": "application/json",
        }

    def complete(self, content: Union[str, List[Dict[str, str]]],
                 *, max_tokens: int = 8,
                 temperature: float = 0.0,
                 seed: int = 7) -> ProbeResult:
        """Issue one streaming completion and measure time-to-first-token.

        ``content`` is a user message string or an OpenAI message list.
        Returns a :class:`ProbeResult`; raises :class:`ProbeRequestError` on
        transport/HTTP failure.
        """
        if isinstance(content, str):
            messages = [{"role": "user", "content": content}]
        else:
            messages = list(content)
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "seed": int(seed),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        req = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers=self.headers(),
            method="POST",
        )
        t0 = time.monotonic()
        first: Optional[float] = None
        usage: Optional[Dict[str, Any]] = None
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        ev = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    if ev.get("usage"):
                        usage = ev["usage"]
                    for ch in ev.get("choices") or []:
                        d = (ch or {}).get("delta") or {}
                        piece = d.get("content") or d.get("reasoning_content") or ""
                        if piece and first is None:
                            first = time.monotonic()
        except urllib.error.HTTPError as e:
            raise ProbeRequestError(
                "HTTP %s from %s/v1/chat/completions" % (e.code, self.base_url),
                status=e.code) from e
        except urllib.error.URLError as e:
            raise ProbeRequestError(
                "no response from %s: %s" % (self.base_url, e.reason)) from e
        end = time.monotonic()
        details = {}
        if isinstance(usage, dict):
            details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens")
        cache_hit: Optional[bool] = None if cached is None else bool(cached > 0)
        return ProbeResult(
            session=self.session,
            model=self.model,
            ttft_s=None if first is None else round(first - t0, 6),
            prompt_tokens=usage.get("prompt_tokens") if usage else None,
            cached_tokens=cached,
            cache_hit=cache_hit,
            completion_tokens=usage.get("completion_tokens") if usage else None,
            wall_s=round(end - t0, 6),
            usage=usage,
        )
