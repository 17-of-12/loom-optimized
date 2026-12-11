#!/usr/bin/env python3
"""probe.py SPEC_URL_DIR URL — one decode measurement against a running loom-serve.

Prints a single JSON line describing the completion. Used by window.sh as the measured
quantity of a Part B round; the spec (prompt/max_tokens/temperature/seed/stream) is
work/partB/probe-spec.json, whose hash is part of the pre-registration.

Metric bookkeeping follows apu-ggu-lds-20261209/analyze.py: `wall_s` is the whole request,
`ttft_s` the time to the first content token, and the analyzer derives the decode-only cost
from (wall - ttft) / completion_tokens so the prefill term cannot move the verdict.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request


def http(url: str, body=None, timeout: float = 30.0):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}


def main() -> int:
    spec_path, base = sys.argv[1], sys.argv[2].rstrip("/")
    spec = json.load(open(spec_path))
    model_id = sys.argv[3] if len(sys.argv) > 3 else None
    if model_id is None:
        models = http(f"{base}/v1/models")
        ids = [m.get("id") or m.get("model_id") for m in (models.get("data") or [])]
        if len(ids) != 1:
            print(json.dumps({"ok": False, "error": f"v1/models ids={ids}"}))
            return 1
        model_id = ids[0]

    body = {
        "model": model_id,
        "messages": [{"role": "user", "content": spec["prompt"]}],
        "max_tokens": spec["max_tokens"],
        "temperature": spec["temperature"],
        "seed": spec["seed"],
        "stream": bool(spec.get("stream", True)),
    }
    spec_sha = hashlib.sha256(open(spec_path, "rb").read()).hexdigest()
    out = {"model_id": model_id, "ok": False, "spec_sha": spec_sha}
    t0 = time.time()
    if body["stream"]:
        body["stream_options"] = {"include_usage": True}
        data = json.dumps(body).encode()
        req = urllib.request.Request(
            f"{base}/v1/chat/completions", data=data,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
        ttft, finish, usage, chars = None, None, None, 0
        with urllib.request.urlopen(req, timeout=180) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload in ("", "[DONE]"):
                    continue
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if chunk.get("usage"):
                    usage = chunk["usage"]
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    piece = (delta.get("content") or "") + (delta.get("reasoning_content") or "")
                    if piece and ttft is None:
                        ttft = time.time() - t0
                    chars += len(piece)
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
        wall = time.time() - t0
        # A server that withholds usage on stream: fall back to a non-streaming double check
        # would change the measurement, so we only record what we saw and let the analyzer
        # mark the pair invalid (preregistration.validity requires completion_tokens).
        out.update({
            "ok": ttft is not None and (bool(usage) or chars > 0),
            "wall_s": round(wall, 4),
            "ttft_s": round(ttft, 4) if ttft is not None else None,
            "usage": usage,
            "stream_chars": chars,
            "finish_reason": finish,
        })
    else:
        r = http(f"{base}/v1/chat/completions", body, timeout=180)
        wall = time.time() - t0
        ch = (r.get("choices") or [{}])[0]
        out.update({
            "ok": bool(r.get("choices")),
            "wall_s": round(wall, 4),
            "ttft_s": round(wall, 4),
            "usage": r.get("usage"),
            "finish_reason": ch.get("finish_reason"),
        })
    print(json.dumps(out, sort_keys=True))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
