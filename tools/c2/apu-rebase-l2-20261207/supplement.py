#!/usr/bin/env python3
"""supplement.py — execute the declared supplement (supplement.json) for the one cell
the closed gate could not decide (`180k/n`).

Additive by construction. The parent window's measurement lives in data/records.jsonl +
data/GATE.{txt,json} and gate.py's G-R1 checks every one of those records against
plan.json (`max_tokens == 1024`), so a 2048-token record must not be appended there — all
output of this script goes to data/supplement/. The parent's file shas are recorded before
and after the run (data/supplement/parent_shas_{before,after}.json) and a mismatch aborts.

Phases (everything is read from supplement.json; nothing is decided that it does not state):

  preflight                 the parent's own preflight, redirected into data/supplement/
  serve --what A|B|restore  serve_deck.sh + readback + non-empty /v1/models (delegated to
                            driver.phase_serve, the parent's serve route, with this
                            supplement's labels)
  run --arm A|B             the 3 declared reps of the declared cell, sequential, one
                            live-program-sha check immediately before each send
  assess                    apply decision_rule to data/supplement/records.jsonl and write
                            data/supplement/RESULT.{json,txt}
  all                       preflight → serve A → run A → serve B → run B → restore A →
                            assess, with an atexit restore backstop

The capture instrument (streaming request body, per-rep record fields, usage extraction) is
imported from the parent's driver.py, so the wire format and the recorded fields are the
closed window's; only max_tokens differs and it comes from supplement.json.
"""
from __future__ import annotations

import argparse
import atexit
import copy
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402
import driver  # noqa: E402
import gate  # noqa: E402  (brief / rep_diff — the parent's own cell instrument)

SUP_FILE = os.path.join(HERE, "supplement.json")
PLAN_FILE = os.path.join(HERE, "plan.json")
PARENT_DATA = os.path.join(HERE, "data")
SUP_DATA = os.path.join(HERE, "data", "supplement")


# --------------------------------------------------------------------- plan loading

def load() -> dict:
    """Load the supplement, verify the parent registration it hangs off, and point the
    parent driver at the supplement's data dir and the supplement's params."""
    with open(SUP_FILE) as fh:
        sup = json.load(fh)
    got = cb.sha256_file(PLAN_FILE)
    if got != sup["parent"]["plan_json_sha256"]:
        raise SystemExit("FATAL: plan.json sha %s != the parent plan registered in "
                         "supplement.json (%s)" % (got, sup["parent"]["plan_json_sha256"]))
    merged = copy.deepcopy(json.load(open(PLAN_FILE)))
    merged["params"].update(sup["protocol"]["params"])  # max_tokens 2048, everything else equal
    driver.PLAN = merged
    driver.DATA = SUP_DATA
    return sup


def arm_sha(sup, arm):
    return sup["protocol"]["arms"][arm]["program_sha256"]


def cell_row(sup):
    """The declared prompt row, sha-gated the way the parent gates the whole set."""
    row = next((r for r in driver.rows_for(sup["cell"]["depth"])
                if r["key"] == sup["cell"]["key"]), None)
    if row is None:
        raise SystemExit("FATAL: %s/%s not in l2prompts.json"
                         % (sup["cell"]["depth"], sup["cell"]["key"]))
    if row["sha256"] != sup["cell"]["prompt_sha256"]:
        raise SystemExit("FATAL: %s/%s row sha %s != declared %s"
                         % (sup["cell"]["depth"], sup["cell"]["key"], row["sha256"],
                            sup["cell"]["prompt_sha256"]))
    return row


def tag_for(sup, arm, rep):
    return "sup-%s-%s-%s-r%d" % (arm.lower(), sup["cell"]["depth"], sup["cell"]["key"], rep)


def reps_by_tag(sup, arm, records):
    """The newest ok record for each declared rep of the cell (falls back to the newest
    record), mirroring gate.rep_records for the parent window."""
    out = []
    for rep in range(1, sup["protocol"]["reps_per_arm"] + 1):
        tag = tag_for(sup, arm, rep)
        cands = sorted([r for r in records if r.get("tag") == tag], key=lambda r: r.get("utc") or "")
        ok = [r for r in cands if r.get("ok")]
        out.append(ok[-1] if ok else (cands[-1] if cands else None))
    return out


def guard():
    """Refuse to run while the parent window (or another supplement) is driving the box;
    serve_deck.sh's flock is the backstop, this is the polite version."""
    for pat in (os.path.join(HERE, "supplement.py"), os.path.join(HERE, "driver.py")):
        pids = [p for p in subprocess.run(["pgrep", "-f", "python3 %s" % pat],
                                          capture_output=True, text=True).stdout.split()
                if p != str(os.getpid())]
        if pids:
            raise SystemExit("refusing: python3 %s already running (pid %s)"
                             % (pat, " ".join(pids)))


# --------------------------------------------------------------------- phases

def phase_preflight(sup):
    """The parent's own preflight (host, units, the single-serve invariant, the live
    readback, both arm packages, both decks, the request-set sha, dmesg baseline), writing
    into data/supplement/preflight.json instead of the parent's data/."""
    return driver.phase_preflight(None)


def phase_serve(sup, what):
    return driver.phase_serve(what, label=sup["protocol"]["serve_labels"][what])


def send(sup, arm, row, rep):
    """One graded send: the per-send live-identity check, the parent's capture instrument,
    one retry on transport failure (the parent's behaviour), and the record."""
    tag = tag_for(sup, arm, rep)
    live = driver.live_sha()
    if live != arm_sha(sup, arm):
        cb.record({"rec": "refusal", "why": "live program sha mismatch", "arm": arm,
                   "tag": tag, "live": live, "want": arm_sha(sup, arm), "utc": cb.now_utc()},
                  SUP_DATA)
        raise SystemExit("FATAL: live program %s != arm %s registered %s"
                         % (live[:12], arm, arm_sha(sup, arm)[:12]))
    res = driver.chat(arm, row["text"], tag)
    if not res["ok"]:
        time.sleep(sup["protocol"]["params"]["gap_s"])
        res = driver.chat(arm, row["text"], tag)
    rec = {"rec": "graded", "window": "supplement", "tag": tag, "arm": arm,
           "depth": sup["cell"]["depth"], "key": sup["cell"]["key"], "kind": row["kind"],
           "rep": rep, "max_tokens": sup["protocol"]["params"]["max_tokens"],
           "temperature": sup["protocol"]["params"]["temperature"],
           "prompt_sha256": row["sha256"], "fitted_tokens": row["tokens"],
           "live_sha256": live, "registered_prompt_tokens": row["tokens"], "utc": cb.now_utc()}
    rec.update(res)
    rec.update(driver.usage_of(res["usage_raw"]))
    rec["prompt_tokens_delta_vs_fitted"] = (None if rec["prompt_tokens"] is None
                                            else rec["prompt_tokens"] - row["tokens"])
    cb.record(rec, SUP_DATA)
    cb.log("graded %s ok=%s finish=%s pt=%s ct=%s ws=%s wall=%.0fs"
           % (tag, res["ok"], res["finish_reason"], rec["prompt_tokens"],
              rec["completion_tokens"], res["content_sha_ws"][:12], res["wall_ms"] / 1000.0))
    return rec


def phase_run(sup, arm):
    """The declared reps of the declared cell, one at a time (resume-safe)."""
    row = cell_row(sup)
    have = reps_by_tag(sup, arm, cb.load_records(SUP_DATA))
    for rep in range(1, sup["protocol"]["reps_per_arm"] + 1):
        existing = have[rep - 1]
        if existing is not None and existing.get("ok"):
            cb.log("skip %s (already recorded)" % existing.get("tag"))
            continue
        send(sup, arm, row, rep)
        time.sleep(sup["protocol"]["params"]["gap_s"])
    return 0


# --------------------------------------------------------------------- assessment

def assess(sup):
    """Apply the declared decision_rule (cap check first, then equality) and write it out."""
    records = cb.load_records(SUP_DATA)
    n = sup["protocol"]["reps_per_arm"]
    sel = {arm: reps_by_tag(sup, arm, records) for arm in ("A", "B")}
    flat = [r for r in sel["A"] + sel["B"] if r]

    table = []
    for r in flat:
        entry = gate.brief(r, sup["cell"]["registered_answer"])
        entry.update({"arm": r.get("arm"), "rep": r.get("rep"), "tag": r.get("tag"),
                      "content_sha256": r.get("content_sha256"),
                      "full_sha256": r.get("full_sha256"),
                      "wall_ms": r.get("wall_ms"), "ttft_ms": r.get("ttft_ms"),
                      "live_sha256": r.get("live_sha256"), "utc": r.get("utc"),
                      "ok": r.get("ok")})
        table.append(entry)

    result = {"utc": cb.now_utc(), "id": sup["id"], "cell": sup["cell"],
              "params": sup["protocol"]["params"],
              "parent_cell_evidence": sup["parent_cell_evidence"], "reps": table}
    restore = [r for r in records if r.get("rec") == "restore-check"]
    if restore:
        result["restore_check"] = restore[-1]

    complete = all(len([r for r in sel[a] if r and r.get("ok")]) == n for a in ("A", "B"))
    if not complete:
        result["verdict"] = "INCOMPLETE"
        result["reason"] = "missing graded reps: %s" % json.dumps(
            {a: [r.get("tag") if r else None for r in sel[a]] for a in ("A", "B")})
    else:
        capped = [r for r in sel["A"] + sel["B"] if r.get("finish_reason") == "length"]
        if capped:
            worst = max(int(r.get("completion_tokens") or 0) for r in capped)
            nxt = 1
            while nxt < 2 * worst:
                nxt *= 2
            result["verdict"] = "STILL-INCONCLUSIVE"
            result["reason"] = "rep(s) still hitting the cap: %s" % ", ".join(
                "%s r%d (%s tok)" % (r["arm"], r["rep"], r.get("completion_tokens"))
                for r in capped)
            result["escalation"] = {
                "max_capped_completion_tokens": worst,
                "next_max_tokens": min(nxt, sup["cell"]["max_tokens_ceiling"]),
                "ceiling": sup["cell"]["max_tokens_ceiling"],
                "rule": sup["decision_rule"]["escalation_if_still_inconclusive"]}
        else:
            shas = {r.get("content_sha_ws") for r in sel["A"] + sel["B"]}
            sa = {r.get("content_sha_ws") for r in sel["A"]}
            sb = {r.get("content_sha_ws") for r in sel["B"]}
            if len(shas) == 1:
                sha = shas.pop()
                result["verdict"] = ("EQUAL" if sha == sup["cell"]["registered_answer_sha_ws"]
                                     else "EQUAL-NOT-REGISTERED-ANSWER")
                result["reason"] = "all %d reps answered with content_sha_ws %s" % (len(table), sha)
            elif len(sa) > 1 or len(sb) > 1:
                result["verdict"] = "UNSTABLE-WITHIN-ARM"
                result["reason"] = "an arm's own reps differ: A=%d B=%d distinct shas" % (
                    len(sa), len(sb))
                result["diff"] = [gate.rep_diff(a, b) for a, b in zip(sel["A"], sel["B"])]
            else:
                result["verdict"] = "MISMATCH"
                result["reason"] = "both arms answered, consistently within each arm, differently across arms"
                result["diff"] = [gate.rep_diff(a, b) for a, b in zip(sel["A"], sel["B"])]

    driver.jdump("RESULT.json", result)
    lines = ["# apu-rebase-l2-20261207 supplement (%s) — %s" % (sup["id"], result["verdict"]),
             "generated %s · %s" % (result["utc"], result["reason"]), "",
             "arm rep tag                    finish  ct    pt      cached   ws(content_sha_ws)   content"]
    for e in table:
        lines.append("%-3s %-3s %-22s %-7s %-5s %-7s %-8s %-21s %s"
                     % (e["arm"], e["rep"], e["tag"], e["finish"], e["completion_tokens"],
                        e["prompt_tokens"], e["cached_tokens"], (e["content_sha_ws"] or "")[:21],
                        repr((e.get("content") or "")[:40])))
    if "escalation" in result:
        lines += ["", "escalation: %s" % json.dumps(result["escalation"])]
    with open(os.path.join(SUP_DATA, "RESULT.txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    for line in lines:
        print(line, flush=True)
    return result


# --------------------------------------------------------------------- parent immutability

def parent_shas(sup, name):
    """Record (and on the before-side, enforce) that the closed window's files did not move."""
    doc = {"utc": cb.now_utc(), "declared": {
        "records.jsonl": sup["parent"]["records_jsonl_sha256"],
        "GATE.json": sup["parent"]["gate_json_sha256"]}, "actual": {}}
    for f in ("records.jsonl", "GATE.json", "GATE.txt"):
        p = os.path.join(PARENT_DATA, f)
        doc["actual"][f] = cb.sha256_file(p) if os.path.exists(p) else None
    with open(os.path.join(SUP_DATA, "parent_shas_%s.json" % name), "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    for f, want in doc["declared"].items():
        if doc["actual"].get(f) != want:
            raise SystemExit("FATAL: parent %s sha %s != registered %s (the closed window's "
                             "measurement moved)" % (f, doc["actual"].get(f), want))


# --------------------------------------------------------------------- orchestration

def phase_all(sup):
    guard()
    state = {"restored": False, "done": False}

    def backstop():
        if state["done"] or state["restored"]:
            return
        state["restored"] = True
        try:
            phase_serve(sup, "restore")
        except Exception as exc:  # last resort: recorded, not raised
            driver.jdump("finalize-error.json", {"error": repr(exc), "utc": cb.now_utc()})

    atexit.register(backstop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))

    os.makedirs(SUP_DATA, exist_ok=True)
    parent_shas(sup, "before")
    phase_preflight(sup)
    phase_serve(sup, "A")
    phase_run(sup, "A")
    phase_serve(sup, "B")
    phase_run(sup, "B")
    state["done"] = True
    phase_serve(sup, "restore")
    res = assess(sup)
    with open(os.path.join(SUP_DATA, "RESULT.json")) as fh:
        assert json.load(fh)["verdict"] == res["verdict"]
    parent_shas(sup, "after")
    return 0 if res["verdict"] != "INCOMPLETE" else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["A", "B", "restore"])
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True, choices=["A", "B"])
    sub.add_parser("preflight")
    sub.add_parser("assess")
    sub.add_parser("all")
    args = ap.parse_args()

    sup = load()
    if args.phase == "preflight":
        return phase_preflight(sup)
    if args.phase == "serve":
        return phase_serve(sup, args.what)
    if args.phase == "run":
        return phase_run(sup, args.arm)
    if args.phase == "assess":
        return 0 if assess(sup)["verdict"] != "INCOMPLETE" else 1
    if args.phase == "all":
        return phase_all(sup)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
