#!/usr/bin/env python3
"""run_block.py — run one block of `reps` measurements of the pre-registered workload.

Workload (records/PREGISTER.md §6): `dec4x32@8k` — 4 concurrent sessions, ~8,192-token
prompt each, max_tokens=32, temperature 1.0 / seed 7, streaming, measured by
`work/harness/c4_ladder.py` (which owns the prefix-cache refusal and the sampler rule).

Each rep is written to `results/<block>_rep<i>.json` (c4_ladder's own summary) and appended
as one row to `results/rounds.jsonl` — the file `analyze.py` reads. A refused rep
(PREFIX_CACHE_REFUSED, transport failure, missing usage) is still recorded with ok=false so
the analyzer's validity rules can exclude it rather than lose it.

Usage: run_block.py <BLOCK> <reps> [--depth N] [--max-new N] [--out DIR] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(os.path.dirname(HERE))
LADDER = os.path.join(HERE, "c4_ladder.py")
DEFAULT_OUT = os.path.join(CAMPAIGN, "results")
LABEL = "dec4x32@8k"          # the name pre-registered in PREGISTER §6


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rows_from(summary):
    """Recompute per-row ms/token from the stored decode span and token count, so the
    number the analyzer uses is reproducible from the raw fields (tests check this)."""
    out = []
    for r in summary.get("rows", []):
        dec, tok = r.get("decode_s"), r.get("tokens")
        mspt = round(dec * 1000.0 / tok, 3) if dec and tok else None
        out.append({"session": r.get("session"), "prompt_tokens": r.get("prompt_tokens"),
                    "cached_tokens": r.get("cached_tokens"), "ttft_s": r.get("ttft"),
                    "decode_s": dec, "completion_tokens": tok, "tok_s": r.get("tok_s"),
                    "ms_per_token": mspt})
    return out


def one_rep(block, rep, depth, max_new, out_dir, base_url):
    out_file = os.path.join(out_dir, "%s_rep%d.json" % (block, rep))
    env = dict(os.environ, LOOM_BASE_URL=base_url)
    cmd = [sys.executable, LADDER, LABEL, str(depth), str(max_new), out_file,
           "--temperature", "1.0", "--seed", "7", "--nsess", "4"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, env=env)
        rc, err = p.returncode, (p.stderr or "").strip()
    except Exception as e:
        rc, err = 124, "%s: %s" % (type(e).__name__, e)
    summary = None
    if os.path.exists(out_file):
        try:
            summary = json.load(open(out_file))
        except json.JSONDecodeError as e:
            err = (err + " | unparseable summary: %s" % e).strip()
    row = {"block": block, "rep": rep, "arm": None, "ts": now(), "label": LABEL,
           "depth_target": depth, "max_new": max_new, "nsess": 4,
           "sampler": {"temperature": 1.0, "seed": 7},
           "exit_code": rc, "error": err or None,
           "ok": rc == 0 and summary is not None,
           "exit_code_meaning": ("ok" if rc == 0 else
                                 "PREFIX_CACHE_REFUSED" if "PREFIX_CACHE_REFUSED" in err
                                 else "failed")}
    if summary:
        row["salt"] = summary.get("salt")
        row["model_id"] = summary.get("model_id")
        row["aggregate_tok_s"] = summary.get("aggregate_tok_s")
        row["wall_s"] = summary.get("wall_s")
        row["rows"] = rows_from(summary)
        ms = [r["ms_per_token"] for r in row["rows"] if r["ms_per_token"]]
        row["ms_per_token_median"] = round(statistics.median(ms), 3) if ms else None
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("block")
    ap.add_argument("reps", type=int)
    ap.add_argument("--depth", type=int, default=8192)
    ap.add_argument("--max-new", type=int, default=32)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--base-url", default=os.environ.get("LOOM_BASE_URL",
                                                         "http://192.168.4.15:8402"))
    ap.add_argument("--arm")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    if args.dry_run:
        if args.reps < 1:
            raise SystemExit("REFUSE: reps must be >= 1")
        row = {"block": args.block, "rep": 1, "arm": args.arm or "dryrun", "ts": now(),
               "label": LABEL, "depth_target": args.depth, "max_new": args.max_new,
               "nsess": 4, "sampler": {"temperature": 1.0, "seed": 7}, "exit_code": 0,
               "error": None, "ok": True, "exit_code_meaning": "ok", "salt": "dryrun",
               "model_id": "dryrun", "aggregate_tok_s": 12.0, "wall_s": 3.0,
               "rows": [{"session": 0, "prompt_tokens": args.depth, "cached_tokens": 0,
                         "ttft_s": 1.0, "decode_s": 2.0, "completion_tokens":
                         args.max_new, "tok_s": round(args.max_new / 2.0, 3),
                         "ms_per_token": round(2000.0 / args.max_new, 3)}],
               "ms_per_token_median": round(2000.0 / args.max_new, 3), "dry_run": True}
        with open(os.path.join(args.out, "rounds.jsonl"), "a") as fh:
            fh.write(json.dumps(row) + "\n")
        print(json.dumps(row))
        return
    if args.reps < 1:
        raise SystemExit("REFUSE: reps must be >= 1")
    if not args.arm:
        raise SystemExit("REFUSE: a live block needs --arm (base|nt) — rows without an arm "
                         "cannot be paired")
    with open(os.path.join(args.out, "rounds.jsonl"), "a") as fh:
        for rep in range(1, args.reps + 1):
            row = one_rep(args.block, rep, args.depth, args.max_new, args.out, args.base_url)
            row["arm"] = args.arm
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            sys.stderr.write("[%s/%s rep%d] ok=%s ms/token=%s tok/s=%s %s\n"
                             % (args.arm, args.block, rep, row["ok"],
                                row.get("ms_per_token_median"),
                                row.get("aggregate_tok_s"), row.get("error") or ""))


if __name__ == "__main__":
    main()
