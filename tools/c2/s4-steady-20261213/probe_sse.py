"""Probe: does one SSE event carry exactly one token? Are deltas index-labelled?
Run on strix-play against the live service. This informs the instrument design (PLAN.md):
if a delta event carries more than one token, per-chunk timestamps under-count and the
definition of "tokens counted in-window" must come from `usage` instead.
"""
import collections
import json
import time
import urllib.request

URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64-d3-rebased"


def stream(prompt, max_tokens, tag, max_capture=12):
    body = {"model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 1.0, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    t0 = time.time()
    events, keys = [], collections.Counter()
    idxs, lens = collections.Counter(), collections.Counter()
    usage, finish, nlines = None, set(), 0
    with urllib.request.urlopen(req, timeout=600) as r:
        for raw in r:
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            nlines += 1
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            d = json.loads(pl)
            for ch in d.get("choices") or []:
                dl = ch.get("delta") or {}
                if dl.get("content"):
                    lens[len(dl["content"].split())] += 1
                idxs[ch.get("index")] += 1
                keys.update(dl.keys())
                if ch.get("finish_reason"):
                    finish.add(str(ch["finish_reason"]))
            usage = d.get("usage") or usage
            if len(events) < max_capture:
                events.append((round(time.time() - t0, 3), pl[:220]))
    return {"tag": tag, "sse_data_lines": nlines, "delta_keys_seen": dict(keys),
            "choice_index_values": {str(k): v for k, v in idxs.items()},
            "content_word_count_hist": {str(k): v for k, v in lens.items()},
            "finish_reasons": sorted(finish), "usage": usage,
            "first_events": events[:6]}


if __name__ == "__main__":
    print(json.dumps(stream("What is 17 x 23? Reply with only the number.", 8, "tiny"),
                     indent=1)[:3000])
