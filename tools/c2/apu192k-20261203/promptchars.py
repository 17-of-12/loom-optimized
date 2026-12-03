#!/usr/bin/env python3
"""promptchars.py <url> <model> <target_tokens> [max_tokens] [guess_chars]
Find the `chars` value that makes the harness driver's prompt_for(chars) measure exactly
<target_tokens> tokens on the SERVER'S OWN POST /tokenize, by bisection, and record it.

Why this exists: the deck fixes context_capacity 196,608 and the spec fixes max_tokens 512, so
the prompt must be measured, not estimated ("the server refuses input + max_tokens >
context_capacity"). The spec's seed is 528,930 chars at 2.7547 chars/token; we start there and
bisect on measured token counts, then assert tokens + max_tokens <= context_capacity.

prompt_for is imported from the harness driver itself (~/apuprof/driver.py), so the string that is
measured is byte-identical to the string every arm sends.

Writes prompt<target>.json next to the script (or --out) and prints it.
"""
import importlib.util
import json
import os
import sys
import urllib.request

DRIVER = os.environ.get("DRIVER", "/home/austinsr/apuprof/driver.py")


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def tokenize(url, model, text, timeout=900):
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return len(json.load(r)["tokens"])


def main():
    args = sys.argv[1:]
    url, model, target = args[0], args[1], int(args[2])
    max_tokens = int(args[3]) if len(args) > 3 else 512
    context_capacity = int(args[4]) if len(args) > 4 else 196608
    out = args[5] if len(args) > 5 else os.path.join(os.getcwd(), "prompt%d.json" % target)
    prompt_for = load_prompt_for(DRIVER)

    def measure(chars):
        return tokenize(url, model, prompt_for(chars))

    # bisection window around the spec's seed: 192,000 x 2.7547 chars/token
    lo, hi = int(target * 2.7547) - 40000, int(target * 2.7547) + 40000
    t_lo, t_hi = measure(lo), measure(hi)
    probes = [(lo, t_lo), (hi, t_hi)]
    assert t_lo <= t_hi, "tokenize is not monotone in chars (%d,%d)" % (t_lo, t_hi)
    best = lo if t_lo <= target else None
    # largest chars whose measured token count is <= target
    if t_lo > target:
        sys.exit("seed too large: %d chars -> %d tokens (target %d)" % (lo, t_lo, target))
    while hi - lo > 1:
        mid = (lo + hi) // 2
        t = measure(mid)
        probes.append((mid, t))
        if t <= target:
            lo, best = mid, mid
        else:
            hi = mid
    chosen = best
    tokens = measure(chosen)
    rec = {"url": url, "model": model, "target_tokens": target,
           "seed_chars_guess": int(target * 2.7547),
           "search_window": [int(target * 2.7547) - 40000, int(target * 2.7547) + 40000],
           "probes": [{"chars": c, "tokens": t} for c, t in probes],
           "chosen_chars": chosen, "measured_tokens": tokens,
           "chars_per_token": round(chosen / float(tokens), 4),
           "max_tokens": max_tokens, "context_capacity": context_capacity,
           "fits": tokens + max_tokens <= context_capacity,
           "prompt_sha256": __import__("hashlib").sha256(prompt_for(chosen).encode()).hexdigest()}
    assert rec["fits"], "%d + %d > %d" % (tokens, max_tokens, context_capacity)
    with open(out, "w") as fh:
        json.dump(rec, fh, indent=1)
    print(json.dumps({k: v for k, v in rec.items() if k != "probes"}, indent=1))
    print("probes: %s" % json.dumps(rec["probes"]))


if __name__ == "__main__":
    main()
