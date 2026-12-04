#!/usr/bin/env python3
"""Counter-verification subrun (2026-12-04).

The main run (requests.jsonl, 2026-12-04 01:06Z-02:54Z) measured all
performance numbers cleanly, but its driver had a metrics_observations
model-filter bug (re.Match compared to a string) so every
counters_before/counters_after/counters_delta was empty. The d3
incarnations that produced the main-run data are gone (each deploy
restarts the process), so the per-round acceptance deltas are
unrecoverable from that run. This subrun deploys arm B once and performs
exactly one short round, one long warm round, and one long scored round;
each round's record now carries the correctly parsed observation
counters (draft_proposed_tokens / draft_accepted_inputs deltas), giving
the per-round draft acceptance at both shapes.

No performance numbers from this subrun are used in the report except to
confirm the main-run rates reproduce.

Sequence: plan prompts -> deploy B (d3) -> short round -> long warm round
(max_tokens 8, uncounted) -> long scored round (256) -> restore
production (verified 391 + registration + /dev/kfd holders).
"""
import argparse
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("D", os.path.join(HERE, "driver.py"))
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    w = D.W(args.outdir)
    failed = {"msg": None}

    def finish():
        with open(os.path.join(w.outdir, "DONE"), "w") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n" +
                     (failed["msg"] or "completed clean") + "\n")

    try:
        w.emit({"rec": "subrun_note",
                "note": "acceptance-counter verification; main-run performance data "
                        "in ../requests.jsonl is authoritative for tok/ms numbers"})
        plan = D.plan_prompts(w)
        ok, _out = D.serve_deck(w, "B", "c1")
        if not ok:
            raise SystemExit("arm B deploy failed in counter subrun")
        w.emit({"rec": "post_deploy_counters",
                "counters": D.metrics_observations(D.URL, D.MODEL_B),
                "note": "counters after registration + serve_deck 391 probe"})
        D.run_short_round(w, "B", "c1-short", plan["short"]["text"],
                          "short-s%d" % D.SHORT_SEED)
        warm = [("cs-B-c1-warm-s%d" % s, "long-s%d" % s,
                 plan["long-s%d" % s]["text"], plan["long-s%d" % s]["tokens"])
                for s in D.LONG_SEEDS]
        D.run_long_round(w, "B", "c1-warm", warm, max_tokens=8, warm=True)
        scored = [("cs-B-c1-scored-s%d" % s, "long-s%d" % s,
                   plan["long-s%d" % s]["text"], plan["long-s%d" % s]["tokens"])
                  for s in D.LONG_SEEDS]
        D.run_long_round(w, "B", "c1-scored", scored, max_tokens=D.LONG_MAX)
    except BaseException as exc:                                   # noqa: BLE001
        failed["msg"] = failed["msg"] or "%s: %s" % (type(exc).__name__, str(exc)[:300])
        D.log("SUBRUN FAILURE: %s" % failed["msg"])
    finally:
        D.restore_production(w, "completed — counter subrun restore")
        finish()


if __name__ == "__main__":
    sys.exit(main())
