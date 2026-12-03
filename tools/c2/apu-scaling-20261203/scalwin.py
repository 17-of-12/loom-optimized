#!/usr/bin/env python3
"""scalwin.py — the driver for the apu-scaling-20261203 window on strix-play.

Window: `tools/c2/apu-scaling-20261203/`. It runs the rounds `plan.json` announces (written and
committed before any request was sent) and writes the jsonl `gatescal.py` grades. The measurement
primitives are not re-implemented here — they are imported from the driver of the window this one
continues (`tools/c2/apu-4x192k-bench-20261203/bench4x192k.py`, committed as `c0fa74b`/`bd93ea9a`):
`Measurer` (prompt sizing through POST /tokenize, sha256 of every string kept), `chat` (streaming
completion -> TTFT, decode rate, usage, finish_reason, the project SAMPLING block), `Sampler`
(/proc/meminfo + the GPU counters + the four pool component classes every --sample-interval s),
`save_status` (the full /v1/status body plus its annotated sidecar) and `run_round` (which wires
the PeakTrigger: the status body captured the instant the LAST row of a round emits its first
token, i.e. while all M rows are generating — the capture this window needs at M=2 and M=3, which
no previous window ever took).

What it adds:
  * plan-driven rounds — `--experiment E1` runs every round that experiment announces, so M=1..4
    at 192K, M=1/M=4 at 96K and the p2048 arm are the same code path that the smoke round uses;
  * one `deck` record per round, read off the box rather than asserted: the live
    `loom-serve-apu.service` ExecStart (so `--model` and `--memory_bytes` are what the service
    actually runs), the sha256 of the deck file it points at, and that file's `definition`.
    `gatescal.py` G8 uses these to prove the E2 A/B differs in prefill_capacity and nothing else;
  * `--record-refusal` to record a round the plan allows to be refused (the p2048 deck could be
    compile-rejected the way 8192/16384 are) instead of aborting the window.

Paths recorded in the jsonl are scrubbed to $HOME (AGENTS.md: the repositories carry no
host-specific paths; `/home/austinsr` on strix-play becomes `$HOME`).

Usage (on strix-play)
  python3 -u scalwin.py --plan plan.json --experiment S0 --outdir $HOME/apu-scaling-20261203
  python3 -u scalwin.py --plan plan.json --experiment E1 --outdir ...
  python3 -u scalwin.py --plan plan.json --experiment E2 --outdir ...   # after the p2048 deploy
  python3 -u scalwin.py --plan plan.json --experiment E2P2048M4 --record-refusal \
      --detail "registration failed, error.code 3" --outdir ...
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")

# The measurement primitives come from the window this one continues (no copy-paste): first a
# local copy (the box layout, where the whole repo is not checked out), then the repo layout.
BENCH_CANDIDATES = (
    os.path.join(HERE, "bench4x192k.py"),
    os.path.normpath(os.path.join(HERE, "..", "apu-4x192k-bench-20261203", "bench4x192k.py")),
)


def load_bench(path=None):
    """Import bench4x192k.py as a module (Measurer, chat, Sampler, save_status, run_round)."""
    candidates = [path] if path else list(BENCH_CANDIDATES)
    for cand in candidates:
        if cand and os.path.exists(cand):
            spec = importlib.util.spec_from_file_location("bench4x192k", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod, cand
    raise SystemExit("scalwin: cannot find bench4x192k.py (looked in %s); pass --bench PATH"
                     % ", ".join(str(c) for c in candidates))


def S(path):
    """Scrub a host path to the $HOME form the repositories carry (deploy/README.md hygiene rule:
    decks and records never carry host-specific paths)."""
    if not isinstance(path, str) or not HOME:
        return path
    return path.replace(HOME, "$HOME")


def scrub_text(text):
    return text.replace(HOME, "$HOME") if isinstance(text, str) and HOME else text


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log(msg):
    print("%s scalwin %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


# ------------------------------------------------------------------ which deck is live
def unit_execstart(unit):
    """The live ExecStart line of a systemd unit, readable without sudo on strix-play."""
    for argv in (["systemctl", "show", unit, "--property=ExecStart"],
                 ["sudo", "-n", "systemctl", "show", unit, "--property=ExecStart"]):
        try:
            out = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        except Exception:                                          # noqa: BLE001
            continue
        line = (out.stdout or "").strip()
        if out.returncode == 0 and line.startswith("ExecStart="):
            return line
    return None


def deck_from_unit(unit):
    """Parse the served deck path and --memory_bytes out of a live ExecStart line."""
    execstart = unit_execstart(unit)
    if not execstart:
        return None
    fields = {"execstart": scrub_text(execstart)}
    for token in execstart.split():
        for arg in ("--model", "--memory_bytes", "--pool_backing", "--listen"):
            if token.startswith(arg + "="):
                value = token.split("=", 1)[1]
                fields[{"--model": "model_path"}.get(arg, arg.lstrip("-").replace("_", ""))] = \
                    S(value) if arg == "--model" else value
    return fields


def deck_record(round_name, unit, deck_file, exec_fields):
    """One `deck` jsonl record: what the service is serving for this round, proven from the box."""
    real = deck_file.replace("$HOME", HOME) if deck_file else None
    rec = {"rec": "deck", "round": round_name, "unit": unit}
    if exec_fields:
        rec["execstart"] = exec_fields.get("execstart")
        rec["memory_bytes"] = exec_fields.get("memorybytes")
        if not real and exec_fields.get("model_path"):
            real = exec_fields["model_path"].replace("$HOME", HOME)
    if deck_file:
        rec["path"] = S(deck_file) if deck_file.startswith("$HOME") or deck_file.startswith(HOME) \
            else deck_file
    if real and os.path.exists(real):
        rec["sha256"] = sha256_file(real)
        try:
            with open(real) as fh:
                deck = json.load(fh)
            rec["name"] = deck.get("name")
            rec["definition"] = deck.get("definition") or {}
            rec["model_path"] = S((deck.get("model") or {}).get("path"))
        except (OSError, ValueError) as exc:                        # a deck we cannot read is a bug
            rec["deck_read_error"] = repr(exc)[:200]
    rec["source"] = "systemctl show %s -p ExecStart" % unit if exec_fields else "--deck-file"
    return rec


# ------------------------------------------------------------------ prompt sets
def measurer(bench, url, model, cache):
    """One Measurer per served model id, reused so every /tokenize probe is recorded once."""
    key = "measurer:" + model
    if key not in cache:
        cache[key] = bench.Measurer(url, model)
    return cache[key]


def fit_prompt(bench, url, model, prompt_for, seed, target, max_tokens, context, floor, cache):
    """(text, measured_tokens) for one seed, fitted once per (model, seed) and then reused.

    `Measurer.fit` keeps the best probe's size while `text()` returns the last probe's text, so
    the pair is re-derived here: the builder is deterministic, the string is regenerated from the
    record's own `chars`, and its sha256 is checked against the recorded hash before it is ever
    sent (fail closed rather than sending a string nobody measured).
    """
    key = (model, seed)
    if key in cache:
        return cache[key]
    meas = measurer(bench, url, model, cache)
    rec = meas.fit(lambda chars: prompt_for(chars, seed), "s%d" % seed, target, max_tokens,
                   context, floor=floor)
    text = prompt_for(rec["chars"], seed)
    if hashlib.sha256(text.encode()).hexdigest() != rec["sha256"]:
        raise SystemExit("scalwin: prompt s%d rebuilt from the measured record does not hash to "
                         "the recorded sha256 (%s) - refusing to send an unverified string"
                         % (seed, rec["sha256"][:16]))
    cache[key] = (text, rec["tokens"])
    return cache[key]


def fit_round_prompts(bench, url, model, spec, max_tokens, context, cache):
    """[(session, key, text, measured_tokens)] for one round - the strings it will send.

    Every string is sized through POST /tokenize BEFORE the round runs (the previous window's
    rule: a sizing failure aborts the window instead of aborting a round mid-flight), and rounds
    inside one experiment share their fits, so E1M1's prompt is byte-identical to the s11 row of
    E1M4: the M-curve compares the same content at different concurrency instead of comparing two
    different prompts.
    """
    prompt_for = cache["prompt_for"]
    floor = (spec.get("token_band") or [0, 10 ** 9])[0]
    out = []
    for seed in spec.get("seeds", []):
        text, tokens = fit_prompt(bench, url, model, prompt_for, seed, spec.get("prompt_tokens"),
                                  max_tokens, context, floor, cache)
        out.append(("%s-s%d" % (spec["round"], seed), "s%d" % seed, text, tokens))
    return out


# ------------------------------------------------------------------ the runner
def resolve_rounds(plan, wanted):
    """[(exp, spec)] in plan order for every wanted token (an experiment id or a round id).

    A `reuse` round announces no data of its own (gatescal.py resolves it to the round it names),
    so it is never run - E2's 4096 arm IS E1M4, and plan.json says so in one place.
    """
    out = []
    for exp in plan.get("experiments", []):
        for spec in exp.get("rounds", []):
            if spec.get("reuse"):
                continue
            if exp.get("id") in wanted or spec.get("round") in wanted:
                out.append((exp, spec))
    return out


def run_experiment(args):
    bench, _bench_path = load_bench(args.bench)
    with open(args.plan) as fh:
        plan = json.load(fh)
    os.makedirs(args.outdir, exist_ok=True)
    jsonl_path = args.jsonl or os.path.join(args.outdir, "requests.jsonl")
    unit = (plan.get("service") or {}).get("unit", "loom-serve-apu.service")
    url = args.url or (plan.get("service") or {}).get("url", "http://127.0.0.1:8402")

    wanted = [x.strip() for x in args.experiment.split(",") if x.strip()]
    rounds = resolve_rounds(plan, wanted)
    if not rounds:
        raise SystemExit("scalwin: %s matches no runnable round in %s"
                         % (args.experiment, args.plan))
    cache = {"prompt_for": bench.load_prompt_for(args.driver or
                                                 os.path.join(HOME, "apuprof", "driver.py"))}
    for exp, spec in rounds:
        run_one_round(args, bench, plan, exp, spec, unit, url, jsonl_path, cache,
                      args.max_tokens or None)


def run_one_round(args, bench, plan, exp, spec, unit, url, jsonl_path, cache, max_tokens_override):
    """One round: deck record -> prompt fit -> restart -> the M requests -> the artifacts."""
    measurement = plan.get("measurement", {})
    service = plan.get("service") or {}
    model = (spec.get("model") or exp.get("model") or service.get("model")
             or service.get("production_model"))
    if not model:
        raise SystemExit("scalwin: round %s has no model id and no experiment default"
                         % spec["round"])
    max_tokens = max_tokens_override or exp.get("max_tokens") or measurement.get("max_tokens")
    m = int(spec["m"])

    # the deck this round runs on: what the plan/deck spec names, corrected against what the
    # unit actually serves (both are recorded; a disagreement is logged, not silently resolved)
    deck_file = spec.get("deck") or exp.get("deck") or service.get("production_deck")
    exec_fields = deck_from_unit(unit) or {}
    if deck_file and exec_fields.get("model_path") and S(deck_file) != exec_fields["model_path"]:
        log("WARNING %s: plan names %s but %s serves %s"
            % (spec["round"], S(deck_file), unit, exec_fields["model_path"]))
    deck = deck_record(spec["round"], unit, deck_file, exec_fields)
    with open(jsonl_path, "a") as fh:
        fh.write(json.dumps(deck, sort_keys=True) + "\n")

    # the context capacity the prompts are sized against: stated by the round, else by the deck
    context = (spec.get("context_capacity") or exp.get("context_capacity")
               or (deck.get("definition") or {}).get("context_capacity"))
    if context is None:
        raise SystemExit("scalwin: round %s has no context_capacity and the served deck states "
                         "none either" % spec["round"])
    if max_tokens and (spec.get("prompt_tokens") or 0) + max_tokens > context:
        raise SystemExit("scalwin: %s prompt %s + max_tokens %s > context %s"
                         % (spec["round"], spec.get("prompt_tokens"), max_tokens, context))
    log("round %s: model=%s deck=%s m=%d max_tokens=%s context=%s"
        % (spec["round"], model, exec_fields.get("model_path") or S(deck_file or ""), m,
           max_tokens, context))

    prompt_set = fit_round_prompts(bench, url, model, spec, max_tokens, context, cache)
    args_namespace = build_args(plan, url, model, max_tokens,
                                os.path.dirname(os.path.abspath(jsonl_path)))
    args_namespace.jsonl = jsonl_path
    rnd = bench.run_round(args_namespace, prompt_set, spec["round"], exp["id"],
                          restart_cmd=spec.get("restart_cmd", measurement.get("restart_cmd")))
    write_prompt_table(args, plan, jsonl_path)
    return rnd


def build_args(plan, url, model, max_tokens, outdir):
    """The namespace bench.run_round expects, taken from plan.json (not from argv defaults)."""
    measurement = plan.get("measurement", {})
    ns = argparse.Namespace()
    ns.url = url
    ns.model = model
    ns.outdir = outdir
    ns.max_tokens = max_tokens
    ns.sample_interval = measurement.get("sample_interval_s", 5.0)
    ns.restart_wait = measurement.get("restart_wait_s", 900)
    ns.lock = threading.Lock()
    ns.pending_peak = {}
    ns.prompt_for = None
    return ns


def write_prompt_table(args, plan, jsonl_path):
    """prompts.json = every `prompt` record in the jsonl, grouped by round (always regenerated)."""
    table = {}
    with open(jsonl_path) as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("rec") == "prompt":
                table.setdefault(rec["round"], []).append(rec)
    for rows in table.values():
        rows.sort(key=lambda r: r["key"])
    path = os.path.join(os.path.dirname(os.path.abspath(jsonl_path)), "prompts.json")
    with open(path, "w") as fh:
        json.dump({"plan": os.path.basename(args.plan), "rounds": dict(sorted(table.items()))},
                  fh, indent=1)


def record_refusal(args, plan):
    """Write a `refusal` record for a round the plan allows to be refused (no requests sent)."""
    with open(args.plan) as fh:
        plan = json.load(fh)
    known = {r.get("round") for e in plan.get("experiments", []) for r in e.get("rounds", [])}
    target = args.record_refusal
    if target not in known:
        raise SystemExit("scalwin: %s is not a round in %s" % (target, args.plan))
    os.makedirs(args.outdir, exist_ok=True)
    jsonl_path = args.jsonl or os.path.join(args.outdir, "requests.jsonl")
    unit = (plan.get("service") or {}).get("unit", "loom-serve-apu.service")
    exec_fields = deck_from_unit(unit)
    rec = {"rec": "refusal", "round": target, "detail": args.detail or "not specified",
           "registration": args.registration, "at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                      time.gmtime()),
           "served_deck": (exec_fields or {}).get("model_path"),
           "served_memory_bytes": (exec_fields or {}).get("memorybytes")}
    with open(jsonl_path, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    log("recorded refusal for %s: %s" % (target, rec["detail"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--experiment", help="experiment id (E1, E2, E3, S0) - runs every round it "
                                         "announces that is not a `reuse`")
    ap.add_argument("--outdir", help="defaults to <plan dir>/data")
    ap.add_argument("--jsonl", help="defaults to <outdir>/requests.jsonl (what gatescal.py reads)")
    ap.add_argument("--url", default=None, help="default: plan.json service.url")
    ap.add_argument("--bench", default=None, help="path to bench4x192k.py (the primitives module)")
    ap.add_argument("--driver", default=None,
                    help="prompt generator to import ($HOME/apuprof/driver.py by default)")
    ap.add_argument("--max-tokens", type=int, default=None,
                    help="override the experiment's max_tokens")
    ap.add_argument("--record-refusal", metavar="ROUND",
                    help="record ROUND as refused (with --detail/--registration) and exit")
    ap.add_argument("--detail", default=None)
    ap.add_argument("--registration", default=None)
    args = ap.parse_args()

    if not args.outdir:
        args.outdir = os.path.join(os.path.dirname(os.path.abspath(args.plan)), "data")
    if args.record_refusal:
        with open(args.plan) as fh:
            plan = json.load(fh)
        record_refusal(args, plan)
        return
    if not args.experiment:
        ap.error("--experiment is required unless --record-refusal is given")
    run_experiment(args)


if __name__ == "__main__":
    main()
