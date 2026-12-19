#!/usr/bin/env python3
"""Replay the Loom text prefix cache over the session's prompt lengths.

Model, all from /home/austinsr/prefix-src/hrx/loom/src/loom/serve/service/text/:

  service.c:620-670  loom_serve_text_capture_prefix()
      - a capture is offered per retired PREFILL epoch, with
        count = input.origin + input.offset   (a chunk boundary)
      - skipped when the request phase is no longer PREFILL, so the FINAL
        prefill epoch (the one that flips to DECODE) is never captured
      - window        = chunk_size * continuation_epochs
      - input_count   = input.origin + input.count        (whole turn prompt)
      - extension_start = input_count - min(input_count, window)
  prefix_cache.c:120-145  loom_serve_text_prefix_cache_submit()
      - ancestor = longest retained record that is a strict token prefix
      - SKIP when ancestor && (count == capacity || count < extension_start
                               || ancestor->count >= extension_start)
      - otherwise take a free slot, else evict the least recently touched
  prefix_cache.c:52-66   find(): entry->count < requested count (strict)
  cache_policy.c:16-30   checkpoint endpoints = explicit + prefix
                                              + (session + 1)

The only inputs are the per-turn prompt totals measured in the session JSONL
(input + cacheRead) and the deck's prefill_capacity / prefix_cache_capacity.
The prediction is compared against the observed cached_tokens per turn.

    python3 simulate_cache.py <session.jsonl> [--capacity N] [--merge RECORD]
"""

import json
import os
import sys

CHUNK = 4096  # prefill_capacity of the chat-1m preset


def load_turns(path):
    turns = []
    for line in open(path, "r", encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if obj.get("type") != "message":
            continue
        msg = obj["message"]
        if msg["role"] != "assistant":
            continue
        usage = msg.get("usage") or {}
        turns.append({
            "turn": len(turns) + 1,
            "prompt_total": usage.get("input", 0) + usage.get("cacheRead", 0),
            "observed_cache_read": usage.get("cacheRead", 0),
        })
    return turns


def replay(turns, capacity, chunk=CHUNK):
    records = []  # list of dicts, index == slot; serial for LRU
    serial = 0
    out = []
    for turn in turns:
        total = turn["prompt_total"]
        matching = [r for r in records if r["count"] < total]
        served = max(matching, key=lambda r: r["count"])["count"] \
            if matching else 0
        extension_start = max(0, total - chunk)
        captures = []
        pos = served
        while pos + chunk < total:      # non-final chunk boundaries only
            pos += chunk
            count = pos
            if count < extension_start:
                continue
            ancestor = None
            for rec in records:
                if rec["count"] <= count and (ancestor is None or
                                              rec["count"] > ancestor["count"]):
                    ancestor = rec
            if ancestor and (len(records) == capacity or
                             ancestor["count"] >= extension_start):
                continue
            if len(records) == capacity:
                victim = min(records, key=lambda r: r["serial"])
                records.remove(victim)
            serial += 1
            rec = {"count": count, "serial": serial}
            records.append(rec)
            captures.append(count)
        # LRU touch of the record a later turn serves (find() does not touch,
        # but submit evicts by serial; touching only on capture is what the
        # source does, so leave serial alone here).
        out.append({
            "turn": turn["turn"],
            "prompt_total": total,
            "observed_cache_read": turn["observed_cache_read"],
            "predicted_served": served,
            "match": served == turn["observed_cache_read"],
            "extension_start": extension_start,
            "captures": captures,
            "records_after": len(records),
            "depths_after": sorted(r["count"] for r in records),
        })
    return out


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    path = os.path.abspath(argv[1])
    capacity = 16
    if "--capacity" in argv:
        capacity = int(argv[argv.index("--capacity") + 1])
    merge = None
    if "--merge" in argv:
        merge = os.path.abspath(argv[argv.index("--merge") + 1])

    turns = load_turns(path)
    unbounded = capacity == 0          # 0 = "no record limit" counterfactual
    if unbounded:
        capacity = 10 ** 9
    sim = replay(turns, capacity)
    matched = sum(1 for s in sim if s["match"])
    first_mismatch = next((s for s in sim if not s["match"]), None)
    print(f"capacity {capacity}, {len(turns)} turns, "
          f"{matched}/{len(turns)} served depths predicted exactly")
    if first_mismatch:
        print(f"first mismatch turn {first_mismatch['turn']}: observed "
              f"{first_mismatch['observed_cache_read']} predicted "
              f"{first_mismatch['predicted_served']} "
              f"(prompt {first_mismatch['prompt_total']})")
    for row in sim:
        if row["turn"] <= 16 or not row["match"]:
            print(f"  t{row['turn']:2d} prompt {row['prompt_total']:7d} "
                  f"served obs {row['observed_cache_read']:7d} "
                  f"pred {row['predicted_served']:7d} "
                  f"records {row['records_after']:2d} "
                  f"captures {row['captures']}")

    summary = {
        "capacity": ("unbounded" if unbounded else capacity),
        "chunk_size": CHUNK,
        "turns": len(turns),
        "turns_predicted_exactly": matched,
        "first_mismatch_turn": first_mismatch["turn"] if first_mismatch else None,
        "plateau_predicted": max(s["predicted_served"] for s in sim),
        "plateau_observed": max(s["observed_cache_read"] for s in sim),
        "turns_at_full_table": sum(1 for s in sim if s["records_after"] == capacity),
        "prefill_tokens_predicted": sum(s["prompt_total"] - s["predicted_served"]
                                       for s in sim),
        "prefill_tokens_observed": sum(s["prompt_total"]
                                       - s["observed_cache_read"] for s in sim),
        "per_turn": sim,
    }
    print(f"prefill tokens: predicted {summary['prefill_tokens_predicted']} "
          f"observed {summary['prefill_tokens_observed']}")
    if merge:
        with open(merge, "r", encoding="utf-8") as handle:
            record = json.load(handle)
        key = "cache_simulation_unbounded" if unbounded else \
            f"cache_simulation_capacity_{capacity}"
        record[key] = summary
        with open(merge, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=1)
            handle.write("\n")
        print(f"merged cache_simulation into {merge}")


if __name__ == "__main__":
    main(sys.argv)