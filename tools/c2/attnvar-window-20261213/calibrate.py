#!/usr/bin/env python3
"""calibrate.py — fix the prompt length for the attnvar window (2026-12-13).

Pre-registered calibration step (PLAN.md, "Calibration exception"): exactly
one request with max_tokens=1 to the CURRENT PRODUCTION service (no swap, no
arm) measures the prompt_tokens of the session-0 prompt at a given `reps`,
and either writes the final prompts.json (when the measurement lands inside
the interior gate [30100, 33900]) or suggests an adjusted reps (exit 3).
It produces no decision number.

The four prompts differ only in a ~6-token head, so one measured prompt
bounds all four inside the outer shape gate [30000, 34000] when the
measurement lands in the 100-token interior margin.

Usage: calibrate.py --model <id> --reps <n> [--out <prompts.json>]
Exit: 0 calibrated (prompts written if --out); 3 REPS_ADJUST (suggested reps
printed); 1 error.
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8402"
P_MIN, P_MAX = 30000, 34000
MARGIN = 100

FILLER = (
    "The maintenance log records routine inspection of the cooling loop, the "
    "pump duty cycle and the pressure differential across the filter bank. "
)
QUESTION = "In one word, what was inspected?"


def make_prompts(reps):
    heads = ["Report %d of four. " % k for k in range(4)]
    return [h + FILLER * reps + QUESTION for h in heads]


def one_shot(model, prompt):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 1,
        "temperature": 0.0,
        "seed": 7,
        "stream": False,
    }).encode()
    req = urllib.request.Request(
        BASE + "/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json", "X-Loom-Model": model})
    with urllib.request.urlopen(req, timeout=600) as r:
        ev = json.loads(r.read())
    return ev["usage"]


def main():
    model = None
    reps = None
    out = None
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--model":
            model = args[i + 1]; i += 2
        elif args[i] == "--reps":
            reps = int(args[i + 1]); i += 2
        elif args[i] == "--out":
            out = args[i + 1]; i += 2
        else:
            print("unknown arg %s" % args[i], file=sys.stderr)
            return 1
    if not model or not reps:
        print("usage: calibrate.py --model <id> --reps <n> [--out <prompts.json>]",
              file=sys.stderr)
        return 1
    prompts = make_prompts(reps)
    usage = one_shot(model, prompts[0])
    tokens = usage.get("prompt_tokens")
    details = (usage or {}).get("prompt_tokens_details") or {}
    print("[calibrate] model=%s reps=%d -> prompt_tokens=%s (cached_tokens=%s, "
          "completion_tokens=%s)" % (
              model, reps, tokens, details.get("cached_tokens", 0),
              usage.get("completion_tokens")))
    if not isinstance(tokens, int):
        print("[calibrate] ERROR: no prompt_tokens in usage: %r" % usage,
              file=sys.stderr)
        return 1
    if P_MIN + MARGIN <= tokens <= P_MAX - MARGIN:
        if out:
            with open(out, "w") as fh:
                json.dump(prompts, fh)
            import hashlib
            h = hashlib.sha256()
            with open(out, "rb") as f:
                for c in iter(lambda: f.read(1 << 20), b""):
                    h.update(c)
            print("[calibrate] PASS: prompts written to %s sha256=%s"
                  % (out, h.hexdigest()))
        else:
            print("[calibrate] PASS: reps %d lands at %d tokens (inside "
                  "[%d, %d])" % (reps, tokens, P_MIN + MARGIN, P_MAX - MARGIN))
        return 0
    suggested = max(1, int(round(reps * 32000 / tokens)))
    print("[calibrate] REPS_ADJUST: %d reps -> %d tokens (outside interior "
          "gate); suggested reps=%d" % (reps, tokens, suggested), file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
