"""CLI for the probe library.

    python3 -m tools.probe.cli --base-url URL --model ID --session NAME \
        --mode {residency,separation,sweep} [--dry-run]

``--dry-run`` prints the plan (every step and every threshold named) and
makes no network calls, so it is testable without a server.

Live separation/sweep runs first prove residency via
``wait_resident`` -- a completion probe is never issued at a service that
has not demonstrated the model is present in /v1/models data[].

Exit codes: 0 ok (a NOT_SEPARATED verdict is a valid, demonstrated result,
not a failure), 2 residency timeout / missing required argument / bad
argument, 3 request or probe error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from typing import Any, Dict, List, Optional

from tools.probe import separation
from tools.probe.residency import ModelNotResidentError, wait_resident
from tools.probe.session import ProbeRequestError, SessionClient

FILLER_WORDS = (
    "The maintenance log records routine inspection of the cooling loop, the "
    "pump duty cycle and the pressure differential across the filter bank."
).split()
TOKENS_PER_WORD = 1.3  # approximation; real prompt_tokens is reported from usage


def make_probe_prompt(target_tokens: int, salt: str) -> str:
    """A filler document of ~target_tokens tokens.

    ``salt`` (fresh per run) makes the prompt unique across runs so a
    repeat run cannot inherit an earlier run's cache entry; within one run
    the same prompt is used byte-identical for every request of the
    protocol.
    """
    reps = max(1, int(target_tokens / (len(FILLER_WORDS) * TOKENS_PER_WORD)))
    head = "Probe document salt=%s target_depth=%d. " % (salt, target_tokens)
    tail = " End of document. Reply with the single word ok."
    return head + " ".join(FILLER_WORDS * reps) + tail


def _prompt_info(prompt: str) -> Dict[str, Any]:
    return {
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "prompt_chars": len(prompt),
    }


def _separation_plan(base_url: Optional[str], model: Optional[str],
                     session: Optional[str], depth: int, salt: str,
                     gap_s: float, speedup_required: float,
                     max_rel_spread: float) -> Dict[str, Any]:
    prompt = make_probe_prompt(depth, salt)
    return {
        "mode": "separation",
        "base_url": base_url,
        "model": model,
        "session_salt": salt,
        "headers": {
            "X-Loom-Session": session,
            "X-Loom-Model": model,
        },
        "prompt": _prompt_info(prompt) | {
            "note": "one prompt, byte-identical across requests 2, 3, 5 "
                    "(distinct prefixes impossible by construction)"
        },
        "steps": [
            "1. residency: poll GET /v1/models until a data[] entry has id == model "
            "(HTTP 200 alone is never residency); abort on ModelNotResidentError",
            "2. cold: streaming completion; TTFT = request start -> first content delta",
            "3. immediate: same prompt, same X-Loom-Session/X-Loom-Model, no gap",
            "4. idle gap: sleep gap_s=%s" % gap_s,
            "5. gap: same prompt, same session",
            "6. verdict from observed numbers; thresholds always reported alongside "
            "the observed spread",
        ],
        "rule": {
            separation.SEPARATED: "best repeat ttft <= cold ttft / speedup_required",
            separation.NOT_SEPARATED: ("all three ttfts within rel_spread <= "
                                       "max_rel_spread; refuse to call it a hit, "
                                       "report the absolute numbers"),
            separation.INCONCLUSIVE: "otherwise, incl. any missing/non-positive ttft",
        },
        "thresholds": {
            "speedup_required": speedup_required,
            "max_rel_spread": max_rel_spread,
            "gap_s": gap_s,
        },
    }


def _residency_plan(base_url: Optional[str], model: Optional[str],
                    timeout_s: float) -> Dict[str, Any]:
    return {
        "mode": "residency",
        "base_url": base_url,
        "model": model,
        "steps": [
            "1. GET /v1/models",
            "2. if a data[] entry has id == model: return it (resident)",
            "3. else sleep poll_interval and repeat; HTTP 200 with an empty or "
            "foreign-model data[] is never residency",
            "4. after timeout_s=%s: raise ModelNotResidentError" % timeout_s,
        ],
        "rule": "residency == model id present in data[]; HTTP 200 alone is "
                "never residency",
        "thresholds": {"timeout_s": timeout_s},
    }


def build_plan(args: argparse.Namespace) -> Dict[str, Any]:
    """Pure plan builder: no network, no side effects beyond a salt."""
    salt = uuid.uuid4().hex[:8]
    if args.mode == "residency":
        return _residency_plan(args.base_url, args.model, args.timeout_s)
    if args.mode == "separation":
        return _separation_plan(args.base_url, args.model, args.session,
                                args.depth, salt, args.gap_s, args.speedup,
                                args.max_rel_spread)
    depths = []
    for part in args.depths.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            depths.append(int(part))
        except ValueError:
            raise ValueError("--depths must be a comma list of integers")
    if not depths:
        raise ValueError("--depths must name at least one depth")
    return {
        "mode": "sweep",
        "base_url": args.base_url,
        "model": args.model,
        "note": "separation protocol per depth; one fresh salt for the run, "
                "distinct prompts per depth, each protocol self-contained",
        "depths": depths,
        "per_depth": [
            _separation_plan(args.base_url, args.model, args.session,
                             d, salt, args.gap_s, args.speedup,
                             args.max_rel_spread)
            for d in depths
        ],
    }


def _run_separation_protocol(client: SessionClient, prompt: str,
                             max_new: int, gap_s: float,
                             speedup_required: float,
                             max_rel_spread: float) -> separation.SeparationVerdict:
    ask = lambda p: client.complete(p, max_tokens=max_new)
    return separation.demonstrate_separation(
        ask, prompt, gap_s=gap_s,
        speedup_required=speedup_required,
        max_rel_spread=max_rel_spread)


def run_live(args: argparse.Namespace, plan: Dict[str, Any]) -> int:
    client = None
    if args.mode != "residency":
        client = SessionClient(args.base_url, args.session, args.model)
    if args.mode == "residency":
        entry = wait_resident(args.base_url, args.model,
                              timeout_s=args.timeout_s)
        print(json.dumps({"resident": True, "model": args.model,
                          "entry": entry}, indent=2))
        return 0
    # separation / sweep: prove residency before any completion probe.
    entry = wait_resident(args.base_url, args.model, timeout_s=args.timeout_s)
    print(json.dumps({"resident": True, "model": args.model,
                      "entry": entry}, indent=2), file=sys.stderr)
    if args.mode == "separation":
        prompt = make_probe_prompt(args.depth, plan["session_salt"])
        verdict = _run_separation_protocol(
            client, prompt, args.max_new, args.gap_s, args.speedup,
            args.max_rel_spread)
        print(json.dumps(verdict.to_dict(), indent=2))
        return 0
    results = []
    for d in plan["depths"]:
        prompt = make_probe_prompt(d, plan["session_salt"])
        verdict = _run_separation_protocol(
            client, prompt, args.max_new, args.gap_s, args.speedup,
            args.max_rel_spread)
        results.append({"depth": d} | verdict.to_dict())
    print(json.dumps({"mode": "sweep", "results": results}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tools.probe.cli",
        description="Residency / warm-cold-separation probes for loom-serve. "
                    "--dry-run prints the plan without network calls.")
    p.add_argument("--base-url", default=None,
                   help="loom-serve base URL (e.g. http://127.0.0.1:8402)")
    p.add_argument("--model", default=None, help="model id as in /v1/models")
    p.add_argument("--session", default=None,
                   help="X-Loom-Session value, stable per logical agent")
    p.add_argument("--mode", required=True,
                   choices=("residency", "separation", "sweep"))
    p.add_argument("--dry-run", action="store_true",
                   help="print the plan; make no network calls")
    p.add_argument("--timeout-s", type=float, default=300.0,
                   help="residency wait budget (default 300)")
    p.add_argument("--depth", type=int, default=4096,
                   help="target prompt tokens for separation mode (default 4096)")
    p.add_argument("--depths", default="2048,4096,8192",
                   help="comma list of target prompt tokens for sweep mode")
    p.add_argument("--gap-s", type=float, default=separation.DEFAULT_GAP_S,
                   help="idle gap before the third request (default 30)")
    p.add_argument("--speedup", type=float,
                   default=separation.DEFAULT_SPEEDUP_REQUIRED,
                   help="speedup over cold required for SEPARATED (default 3.0)")
    p.add_argument("--max-rel-spread", type=float,
                   default=separation.DEFAULT_MAX_REL_SPREAD,
                   help="rel_spread at or below which the three are 'similar' "
                        "(default 0.25)")
    p.add_argument("--max-new", type=int, default=8,
                   help="max completion tokens per probe request (default 8)")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        plan = build_plan(args)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    if args.dry_run:
        print("[dry-run] plan only -- no network calls", file=sys.stderr)
        print(json.dumps(plan, indent=2))
        return 0
    missing = []
    if not args.base_url:
        missing.append("--base-url")
    if not args.model:
        missing.append("--model")
    if args.mode != "residency" and not args.session:
        missing.append("--session")
    if missing:
        print("error: %s required for a live run" % ", ".join(missing),
              file=sys.stderr)
        return 2
    try:
        return run_live(args, plan)
    except ModelNotResidentError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    except ProbeRequestError as e:
        print("error: %s" % e, file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
