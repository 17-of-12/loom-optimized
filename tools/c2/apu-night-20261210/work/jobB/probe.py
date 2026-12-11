#!/usr/bin/env python3
"""probe.py SPEC BASE_URL — one ROWS-row concurrent decode measurement against loom-serve.

Job B of tools/c2/apu-night-20261210 (the `loop_ctrl-par` card measurement). The
pre-registered metric is decode ms/token PER ROW and aggregate tok/s for a fixed
workload of ROWS concurrent sessions x DEPTH tokens, measured with one request per
row fired together (the shape the deck is built for: max_sessions 4, draft_depth 3).

Shape follows the fresh precedent tools/c2/apu-bench-20261210/work/partB/probe.py:
  * temperature 0 + fixed seed + fixed prompt text per row  -> within a round the only
    variable is the program file the unit booted;
  * streaming with include_usage, so ttft is observed rather than assumed, and the
    analyzer derives decode-only cost as (wall_s - ttft_s) / completion_tokens, which
    is what keeps a prefill difference from moving the verdict (the partB lesson: the
    gemm arm's win was invisible while wall-clock was the metric).
  * one JSON line per row plus one summary line, so a single failed row cannot be
    silently dropped (the record carries every row's own numbers).

Row prompts differ by a one-token prefix (`[r1]`..`[rN]`) so the prefix cache cannot
serve three of the four rows from the first row's prefill; the difference is the same
in both arms, so it cannot bias the pair.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import threading
import time
import urllib.request

DEFAULT_ROWS = 4
DEFAULT_DEPTH = 32


def row_prompt(spec: dict, idx: int) -> str:
    """The spec prompt with a per-row tag, so rows do not share a prefix."""
    return f"[r{idx + 1}] {spec['prompt']}"


def stream_probe(base: str, body: dict, timeout: float = 300.0) -> dict:
    """One streaming chat completion -> {wall_s, ttft_s, completion_tokens, usage, finish}."""
    t0 = time.time()
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{base}/v1/chat/completions", data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    ttft, finish, usage, chars = None, None, None, 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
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
    return {
        "ok": ttft is not None and (bool(usage) or chars > 0),
        "start_s": round(t0, 6),
        "end_s": round(time.time(), 6),
        "wall_s": round(wall, 4),
        "ttft_s": round(ttft, 4) if ttft is not None else None,
        "usage": usage,
        "stream_chars": chars,
        "finish_reason": finish,
    }


def measure(spec_path: str, base: str, rows: int = DEFAULT_ROWS) -> dict:
    spec = json.load(open(spec_path))
    base = base.rstrip("/")
    spec_sha = hashlib.sha256(open(spec_path, "rb").read()).hexdigest()
    models = json.loads(urllib.request.urlopen(f"{base}/v1/models", timeout=10).read())
    ids = [m.get("id") or m.get("model_id") for m in (models.get("data") or [])]
    if len(ids) != 1:
        raise SystemExit(f"probe: v1/models returned {ids}; expected exactly one served model")
    model_id = ids[0]

    results: list = [None] * rows
    barrier = threading.Barrier(rows)

    def one(i: int) -> None:
        body = {
            "model": model_id,
            "messages": [{"role": "user", "content": row_prompt(spec, i)}],
            "max_tokens": spec["max_tokens"],
            "temperature": spec["temperature"],
            "seed": int(spec["seed"]) + i,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        barrier.wait()                      # all rows leave together -> a real concurrent round
        try:
            results[i] = stream_probe(base, body)
        except Exception as exc:            # a dead row is recorded, never swallowed
            results[i] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    threads = [threading.Thread(target=one, args=(i,)) for i in range(rows)]
    window_t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=600)
    window_s = time.time() - window_t0

    rows_out, toks = [], 0
    for i, r in enumerate(results):
        r = dict(r or {"ok": False, "error": "no result"})
        r["row"] = i + 1
        u = r.get("usage") or {}
        ct = u.get("completion_tokens")
        r["completion_tokens"] = ct
        r["decode_ms_per_token"] = (round((r["wall_s"] - r["ttft_s"]) * 1000.0 / ct, 4)
                                    if r.get("ok") and ct and r.get("ttft_s") is not None
                                    else None)
        if r.get("ok") and ct:
            toks += ct
        rows_out.append(r)
    ok_rows = sum(1 for r in rows_out if r.get("ok"))
    return {
        "model_id": model_id,
        "spec_sha": spec_sha,
        "ok": ok_rows == rows,
        "rows_requested": rows,
        "rows_ok": ok_rows,
        "rows": rows_out,
        "window_s": round(window_s, 4),
        "total_completion_tokens": toks,
        "agg_tok_per_s": round(toks / window_s, 4) if ok_rows and window_s > 0 else None,
        "per_row_decode_ms_per_token": [r["decode_ms_per_token"] for r in rows_out],
    }


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    spec_path, base = sys.argv[1], sys.argv[2]
    rows = int(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_ROWS
    print(json.dumps(measure(spec_path, base, rows), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
