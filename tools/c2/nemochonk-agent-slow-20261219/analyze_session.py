#!/usr/bin/env python3
"""Decompose a pi subagent session JSONL into prefill / decode / overhead.

Read-only over the JSONL. Writes nothing; the caller redirects stdout.

    python3 analyze_session.py <session.jsonl> [--json out.json]

Model fitted (documented in REPORT.md):
    duration_ms(turn) = a * uncached_input_tokens + b * output_tokens + c
where `a` is 1/prefill_tok_s, `b` is 1/decode_tok_s, `c` a per-turn constant.
`usage.input` in a pi session on an openai-completions endpoint that reports
prompt caching is the UNCACHED prompt remainder; `usage.cacheRead` is the
cached prefix. Total prompt = input + cacheRead (checked, not assumed).
"""

import hashlib
import json
import os
import statistics
import sys

TOOL_CONTENT_CAP = 10 ** 9


def load(path):
    objs = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                objs.append(json.loads(line))
    return objs


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def lsq(rows, columns):
    """Ordinary least squares via normal equations (columns are lists)."""
    k = len(columns)
    # A^T A and A^T y
    ata = [[0.0] * k for _ in range(k)]
    aty = [0.0] * k
    for r in rows:
        for i in range(k):
            aty[i] += columns[i](r) * r["duration_s"]
            for j in range(k):
                ata[i][j] += columns[i](r) * columns[j](r)
    # Solve with Gaussian elimination (k <= 3).
    matrix = [ata[i][:] + [aty[i]] for i in range(k)]
    for col in range(k):
        pivot = max(range(col, k), key=lambda r: abs(matrix[r][col]))
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        if abs(matrix[col][col]) < 1e-12:
            raise SystemExit("singular least-squares system")
        for row in range(k):
            if row == col:
                continue
            factor = matrix[row][col] / matrix[col][col]
            for c in range(col, k + 1):
                matrix[row][c] -= factor * matrix[col][c]
    return [matrix[i][k] / matrix[i][i] for i in range(k)]


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    path = os.path.abspath(argv[1])
    json_out = None
    if "--json" in argv:
        json_out = os.path.abspath(argv[argv.index("--json") + 1])

    objs = load(path)
    session = next(o for o in objs if o.get("type") == "session")
    model_change = next(o for o in objs if o.get("type") == "model_change")
    thinking_change = next(
        (o for o in objs if o.get("type") == "thinking_level_change"), None)

    turns = []
    tool_calls = []
    tool_results = []
    for obj in objs:
        if obj.get("type") != "message":
            continue
        msg = obj["message"]
        role = msg["role"]
        if role == "assistant":
            usage = msg.get("usage") or {}
            content = msg.get("content") or []
            thinking = sum(
                len(c.get("thinking") or "") for c in content
                if isinstance(c, dict) and c.get("type") == "thinking")
            text = sum(
                len(c.get("text") or "") for c in content
                if isinstance(c, dict) and c.get("type") == "text")
            calls = [c for c in content
                     if isinstance(c, dict) and c.get("type") in
                     ("toolCall", "tool_use", "tool_call")]
            for call in calls:
                name = call.get("name") or call.get("toolName") or "?"
                tool_calls.append({"turn": len(turns) + 1, "name": name})
            turns.append({
                "turn": len(turns) + 1,
                "timestamp": obj.get("timestamp"),
                "duration_s": (msg.get("durationMs") or 0) / 1000.0,
                "input": usage.get("input", 0),
                "cache_read": usage.get("cacheRead", 0),
                "output": usage.get("output", 0),
                "reasoning": usage.get("reasoning", 0),
                "thinking_chars": thinking,
                "text_chars": text,
                "tool_calls": len(calls),
                "stop_reason": msg.get("stopReason"),
                "thinking_level": msg.get("thinkingLevel"),
            })
        elif role == "toolResult":
            tool_results.append({
                "tool": msg.get("toolName"),
                "duration_s": (msg.get("durationMs") or 0) / 1000.0,
                "is_error": bool(msg.get("isError")),
                "chars": sum(len(c.get("text") or "")
                             for c in (msg.get("content") or [])
                             if isinstance(c, dict)),
            })

    for turn in turns:
        turn["prompt_total"] = turn["input"] + turn["cache_read"]
    # New prompt content contributed since the previous turn = growth of the
    # total prompt (the only tokens a perfect cache would still have to prefill).
    for i, turn in enumerate(turns):
        prev = turns[i - 1]["prompt_total"] if i else 0
        turn["new_tokens"] = turn["prompt_total"] - prev
        # Re-prefilled tokens a cache retaining the full conversation would skip.
        turn["reprefill"] = max(0, turn["input"] - max(0, turn["new_tokens"]))
        turn["output_tok_per_s"] = (turn["output"] / turn["duration_s"]
                                    if turn["duration_s"] else 0.0)

    wall_s = (objs[-1].get("timestamp") and 0) or 0.0
    stamps = [o["timestamp"] for o in objs if o.get("timestamp")]
    # timestamps are ISO-8601 UTC with a trailing Z
    def parse(ts):
        from datetime import datetime
        return datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")
    t0, t1 = parse(stamps[0]), parse(stamps[-1])
    wall_s = (t1 - t0).total_seconds()

    sum_duration = sum(t["duration_s"] for t in turns)
    total_input = sum(t["input"] for t in turns)
    total_cache = sum(t["cache_read"] for t in turns)
    total_output = sum(t["output"] for t in turns)
    total_thinking = sum(t["thinking_chars"] for t in turns)
    total_text = sum(t["text_chars"] for t in turns)

    # Plateau: last turn whose cache_read stops increasing.
    plateau = None
    plateau_from = None
    max_cache = max(t["cache_read"] for t in turns)
    for i, turn in enumerate(turns):
        if turn["cache_read"] == max_cache and plateau is None:
            plateau = turn["cache_read"]
            plateau_from = turn["turn"]
    # Confirm every turn at/after plateau_from sits at the plateau.
    plateau_holds = all(t["cache_read"] == plateau
                        for t in turns[plateau_from - 1:])

    # Fit 1: duration = a*input + b*output (no intercept).
    f1 = lsq(turns, [lambda r: r["input"], lambda r: r["output"]])
    # Fit 2: + intercept.
    f2 = lsq(turns, [lambda r: r["input"], lambda r: r["output"],
                     lambda r: 1.0])
    # Fit 3: + tool wall time in the same turn (tool work is outside the model
    # call, so this should be ~0 if durationMs excludes it).
    tool_by_turn = {}
    for result in tool_results:
        pass  # tool results carry no turn index; skip in fit 3

    def r2(coef, cols):
        ss_res = 0.0
        ss_tot = 0.0
        mean = statistics.fmean(r["duration_s"] for r in turns)
        for r in turns:
            pred = sum(c * f(r) for c, f in zip(coef, cols))
            ss_res += (r["duration_s"] - pred) ** 2
            ss_tot += (r["duration_s"] - mean) ** 2
        return 1.0 - ss_res / ss_tot, ss_res

    r2_1, ssres_1 = r2(f1, [lambda r: r["input"], lambda r: r["output"]])
    r2_2, ssres_2 = r2(f2, [lambda r: r["input"], lambda r: r["output"],
                            lambda r: 1.0])

    # Empirical rates from turns whose output is too small to hide prefill.
    quiet = [t for t in turns if t["output"] <= 80]
    quiet_rate = statistics.median(
        t["input"] / t["duration_s"] for t in quiet if t["input"] > 0) \
        if quiet else None

    # Per-turn predicted split using the 2-term fit (no intercept).
    for turn in turns:
        turn["fit_prefill_s"] = f1[0] * turn["input"]
        turn["fit_decode_s"] = f1[1] * turn["output"]
        turn["fit_residual_s"] = turn["duration_s"] - turn["fit_prefill_s"] \
            - turn["fit_decode_s"]
    ranked = sorted(turns, key=lambda t: -abs(t["fit_residual_s"]))

    post = [t for t in turns if t["turn"] >= plateau_from]
    pre = [t for t in turns if t["turn"] < plateau_from]
    post_input = sum(t["input"] for t in post)
    post_duration = sum(t["duration_s"] for t in post)
    post_new = sum(t["new_tokens"] for t in post)
    post_reprefill = sum(t["reprefill"] for t in post)
    wasted_service_s = post_reprefill * f1[0]

    tool_names = {}
    for call in tool_calls:
        tool_names[call["name"]] = tool_names.get(call["name"], 0) + 1
    tool_wall = sum(r["duration_s"] for r in tool_results)

    blocks = plateau // 4096 if plateau else None

    record = {
        "session_file": path,
        "session_sha256": sha256(path),
        "session_bytes": os.path.getsize(path),
        "session_id": session.get("id"),
        "session_start": session.get("timestamp"),
        "provider": model_change.get("provider"),
        "model": model_change.get("modelId"),
        "thinking_level": (thinking_change or {}).get("thinkingLevel"),
        "assistant_turns": len(turns),
        "tool_results": len(tool_results),
        "tool_calls": len(tool_calls),
        "tool_calls_by_name": tool_names,
        "tool_wall_s": tool_wall,
        "wall_s": wall_s,
        "sum_model_duration_s": sum_duration,
        "wall_minus_model_s": wall_s - sum_duration,
        "turn_duration_s": {
            "median": statistics.median(t["duration_s"] for t in turns),
            "max": max(t["duration_s"] for t in turns),
            "min": min(t["duration_s"] for t in turns),
            "total": sum_duration,
        },
        "totals": {
            "uncached_input_tokens": total_input,
            "cache_read_tokens": total_cache,
            "prompt_tokens": total_input + total_cache,
            "output_tokens": total_output,
            "thinking_chars": total_thinking,
            "text_chars": total_text,
            "output_chars_per_token_ratio": ((total_thinking + total_text)
                                             / total_output),
        },
        "cache_plateau": {
            "value_tokens": plateau,
            "multiple_of_4096": blocks,
            "first_turn_at_plateau": plateau_from,
            "holds_for_every_later_turn": plateau_holds,
            "turns_at_plateau": len(post),
            "deepest_cache_read_before_plateau": max(
                (t["cache_read"] for t in pre), default=0),
        },
        "fit_no_intercept": {
            "form": "duration_s = a*uncached_input + b*output",
            "a_s_per_token": f1[0],
            "b_s_per_token": f1[1],
            "implied_prefill_tok_s": 1.0 / f1[0],
            "implied_decode_tok_s": 1.0 / f1[1],
            "r2": r2_1,
            "ss_res": ssres_1,
            "residual_rms_s": (ssres_1 / len(turns)) ** 0.5,
            "sum_prefill_s": sum(t["fit_prefill_s"] for t in turns),
            "sum_decode_s": sum(t["fit_decode_s"] for t in turns),
            "sum_residual_s": sum(t["fit_residual_s"] for t in turns),
        },
        "fit_with_intercept": {
            "form": "duration_s = a*uncached_input + b*output + c",
            "a_s_per_token": f2[0],
            "b_s_per_token": f2[1],
            "c_s": f2[2],
            "implied_prefill_tok_s": 1.0 / f2[0],
            "implied_decode_tok_s": 1.0 / f2[1],
            "r2": r2_2,
            "ss_res": ssres_2,
        },
        "empirical_pure_prefill_tok_s": quiet_rate,
        "empirical_pure_prefill_turns": [
            {"turn": t["turn"], "input": t["input"],
             "duration_s": t["duration_s"], "output": t["output"],
             "rate_tok_s": t["input"] / t["duration_s"]}
            for t in quiet],
        "post_plateau_attribution": {
            "turns": len(post),
            "uncached_input_tokens": post_input,
            "share_of_total_uncached_input": post_input / total_input,
            "new_tokens_contributed": post_new,
            "reprefilled_tokens": post_reprefill,
            "duration_s": post_duration,
            "share_of_model_duration": post_duration / sum_duration,
            "estimated_prefill_s_on_reprefill": wasted_service_s,
            "share_of_model_duration_estimated": wasted_service_s
                                                 / sum_duration,
            "uncached_input_per_turn_first_last": [post[0]["input"],
                                                   post[-1]["input"]],
        },
        "turns": [{k: (round(v, 4) if isinstance(v, float) else v)
                   for k, v in t.items()} for t in turns],
        "largest_residuals": [
            {"turn": t["turn"], "duration_s": t["duration_s"],
             "residual_s": round(t["fit_residual_s"], 2),
             "input": t["input"], "output": t["output"],
             "thinking_chars": t["thinking_chars"],
             "output_tok_per_s": round(t["output_tok_per_s"], 2)}
            for t in ranked[:8]],
    }

    if json_out:
        with open(json_out, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=1, sort_keys=False)
            handle.write("\n")

    # Human summary.
    print(f"session        {record['session_id']}  {record['provider']}/"
          f"{record['model']}  thinking={record['thinking_level']}")
    print(f"sha256         {record['session_sha256']}  {record['session_bytes']} B")
    print(f"turns          {len(turns)} assistant, {len(tool_calls)} tool calls, "
          f"{len(tool_results)} tool results")
    print(f"wall           {wall_s:.1f} s   sum model durationMs {sum_duration:.1f} s"
          f"   delta {wall_s - sum_duration:.1f} s   tool wall {tool_wall:.1f} s")
    print(f"tokens         input {total_input}  cacheRead {total_cache}  "
          f"output {total_output}  thinking {total_thinking} ch  text {total_text} ch")
    print(f"turn time      median {record['turn_duration_s']['median']:.1f} s  "
          f"max {record['turn_duration_s']['max']:.1f} s")
    print(f"plateau        cacheRead {plateau} = {blocks} x 4096 from turn "
          f"{plateau_from} ({'holds' if plateau_holds else 'DOES NOT HOLD'})")
    print(f"fit (no c)     a={f1[0]*1e6:.3f} us/tok  b={f1[1]*1e6:.3f} us/tok  "
          f"=> prefill {1/f1[0]:.0f} tok/s, decode {1/f1[1]:.1f} tok/s  "
          f"R2={r2_1:.3f} rms={record['fit_no_intercept']['residual_rms_s']:.1f} s")
    print(f"fit (+c)       a={f2[0]*1e6:.3f}  b={f2[1]*1e6:.3f}  c={f2[2]:.2f} s  "
          f"=> {1/f2[0]:.0f} prefill, {1/f2[1]:.1f} decode  R2={r2_2:.3f}")
    print(f"split          prefill {record['fit_no_intercept']['sum_prefill_s']:.0f} s"
          f"  decode {record['fit_no_intercept']['sum_decode_s']:.0f} s"
          f"  residual {record['fit_no_intercept']['sum_residual_s']:.0f} s")
    print(f"quiet turns    {len(quiet)} turns with output<=80: median pure prefill "
          f"{quiet_rate:.0f} tok/s")
    print(f"post-plateau   {len(post)} turns, input {post_input} "
          f"({100*post_input/total_input:.1f}% of all uncached input), "
          f"{post_duration:.0f} s ({100*post_duration/sum_duration:.1f}% of model time)")
    print(f"re-prefill     {post_reprefill} tokens re-prefilled past the plateau "
          f"=> {wasted_service_s:.0f} s of prefill "
          f"({100*wasted_service_s/sum_duration:.1f}% of model time)")
    print("worst residuals:")
    for row in record["largest_residuals"][:6]:
        print(f"  turn {row['turn']:2d} dur {row['duration_s']:7.1f} s "
              f"resid {row['residual_s']:+7.1f} s in {row['input']:7d} "
              f"out {row['output']:5d} think {row['thinking_chars']:6d} ch")


if __name__ == "__main__":
    main(sys.argv)