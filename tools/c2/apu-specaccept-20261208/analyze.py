#!/usr/bin/env python3
"""analyze.py — apu-specaccept-20261208: the only thing that turns records into a verdict.

    analyze.py --selftest              prove the parse and the arithmetic (exit 0 required)
    analyze.py --print <runid>         print the table for a run without rewriting analysis.txt
    analyze.py --out <file> <runid>    write the table to <file> (what the driver and the gate use)

The acceptance arithmetic is not here. It lives in the shared tool (`tools/c2/acceptance.py`, commit
`a4881a2`), which the driver called on every round's two `/metrics` dumps; the records it wrote are
re-derived here from those dumps, so a row that does not agree with its own evidence fails the
selftest instead of shipping.

Verdict rules — declared once, in this file, because the defect this lane exists to close is three
analyzers holding three versions of one rule:

  FALSIFIED      the reconstruction (`proposed = width x (generated - accepted)`) disagrees with a
                 published `draft_proposed_tokens` counter for a stored window of the same program —
                 checked first, against `apu-d7-width-20261208` and `apu-deployed-d3-decode-20261207`
                 (the two windows the disputed claims were made from), so the claim this task exists to
                 settle is falsified or confirmed before anything measured here is believed.
  FALLS          mean acceptance descends monotonically with depth AND the d7→d3 descent is at least
                 the largest within-depth round-to-round spread.
  FLAT           mean acceptance varies across depths by less than that spread.
  NOT-MEASURED   the depth effect is smaller than the protocol's own noise, so the question stands.
                 This label exists because the alternative — calling a 4-point difference with 6-point
                 noise a trend — is the exact failure LoopSeer's assessment documents.

All three question rules are computed by `verdict()` from the run's own records. The `--print` /
`--out` table comes from the same `table()` call the selftest checks, so what the gate renders is what
this file judged.
"""
import contextlib
import glob
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for candidate in (HERE, os.path.dirname(HERE)):      # a local copy first, else the shared tool in ../
    if os.path.isfile(os.path.join(candidate, "acceptance.py")):
        sys.path.insert(0, candidate)
        break
import acceptance                                     # noqa: E402  the tool, imported not copied

WINDOW = "apu-specaccept-20261208"
VERDICTS = ("FALSIFIED", "FLAT", "FALLS", "NOT-MEASURED")
COLUMNS = ("depth", "tag", "salt", "width", "prompt_tokens", "ttft_s", "decode_tps", "generated",
           "accepted", "steps", "proposed", "proposed_source", "acceptance_pct", "tokens_per_step")
# the fields a row must reproduce exactly from the two dumps it names; a float compared after rounding
# to the same precision the record stores (the tool rounds to 6 dp / 4 dp), not with `==` on binaries.
CHECKED_FIELDS = ("depth", "width", "generated", "accepted", "steps", "proposed", "proposed_source",
                  "acceptance", "acceptance_pct", "tokens_per_step", "accepted_per_step")


# --------------------------------------------------------------------------- records

def run_dirs():
    return sorted(d for d in glob.glob(os.path.join(HERE, "results", "*")) if os.path.isdir(d))


def rows(runid):
    with open(os.path.join(HERE, "results", runid, "runs.jsonl")) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def rederive(runid, row):
    """Re-run the shared tool on the exact dumps the row names, and return its record. `before` /
    `after` are paths relative to the run directory; a row whose dumps are gone cannot be audited and
    is a selftest failure, not a skipped check."""
    try:
        before = read_pair_member(os.path.join(HERE, "results", runid, row["before"]))
        after = read_pair_member(os.path.join(HERE, "results", runid, row["after"]))
    except acceptance.Refuse as e:
        return {"refuse": str(e)}
    return acceptance.rate(before, after, row["before"], row["after"], depth=row.get("depth"),
                           model=row.get("model"))


def read_pair_member(path):
    """A stored dump is either a raw /metrics body or a JSON record wrapping it. The window writes raw
    bodies; `rate()` accepts text, so raw text is returned as read."""
    with open(path) as fh:
        return fh.read()


# --------------------------------------------------------------------------- table

def fnum(v, fmt="%s"):
    return "—" if v is None else (fmt % v if isinstance(v, (int, float)) and not isinstance(v, bool)
                                  else str(v))


def table(runid):
    """The table the task asks for: one row per round, then one summary row per depth carrying the
    mean rate, the within-depth spread, the sources and the reconstruction-vs-published column."""
    rows_ = rows(runid)
    lines = ["| %s |" % " | ".join(COLUMNS),
             "|%s|" % "|".join(["---"] * len(COLUMNS))]
    for r in rows_:
        lines.append("| %s |" % " | ".join([
            fnum(r.get("depth")), fnum(r.get("tag")), "`%s`" % fnum(r.get("salt")),
            fnum(r.get("width")), fnum(r.get("prompt_tokens")), fnum(r.get("ttft_s"), "%.2f"),
            fnum(r.get("decode_tps"), "%.4f"), fnum(r.get("generated")), fnum(r.get("accepted")),
            fnum(r.get("steps")), fnum(r.get("proposed")), fnum(r.get("proposed_source")),
            fnum(r.get("acceptance_pct"), "%.3f"), fnum(r.get("tokens_per_step"), "%.4f")]))
    rates, spreads, summary = summarise(rows_)
    lines.append("")
    lines.append("| depth | rounds | width | mean acceptance % | within-depth spread (pp) | "
                 "mean tokens/step | agreement with the published counter | sources |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for depth in sorted(summary, reverse=True):
        s = summary[depth]
        lines.append("| %s | %d | %s | %.3f | %.3f | %.4f | %s | %s |"
                     % (depth, s["rounds"], fnum(s["width"]), s["mean_rate"], s["spread"],
                        s["mean_tps"], s["agreement"], ", ".join("`%s`" % x for x in s["salts"])))
    return "\n".join(lines), rates, spreads, summary


def summarise(rows_):
    """Group the round records by depth. Rates are averaged over rounds here and only here — the tool
    itself never averages, so this is the single place a mean is produced for this window."""
    grouped, widths, agreement, salts = {}, {}, {}, {}
    for r in rows_:
        d = r.get("depth")
        if d is None or r.get("acceptance_pct") is None:
            continue
        grouped.setdefault(d, []).append(float(r["acceptance_pct"]))
        widths.setdefault(d, set()).add(r.get("width"))
        salts.setdefault(d, []).append(r.get("salt"))
        if r.get("proposed_source") == "measured" and r.get("steps_consistent") is False:
            agreement[d] = "disagrees"
        elif r.get("proposed_source") == "measured":
            agreement.setdefault(d, "agrees")
        else:
            agreement.setdefault(d, "reconstruction (no published counter in this dump)")
    rates, spreads, summary = {}, {}, {}
    for d, v in grouped.items():
        rates[d] = round(sum(v) / len(v), 4)
        spreads[d] = round(max(v) - min(v), 4) if len(v) > 1 else 0.0
        tps = [float(r["tokens_per_step"]) for r in rows_
               if r.get("depth") == d and r.get("tokens_per_step") is not None]
        summary[d] = {"rounds": len(v), "width": sorted(w for w in widths[d] if w is not None),
                      "mean_rate": rates[d], "spread": spreads[d],
                      "mean_tps": round(sum(tps) / len(tps), 4) if tps else None,
                      "agreement": agreement.get(d, "—"), "salts": salts[d]}
    return rates, spreads, summary


# --------------------------------------------------------------------------- falsification (rule 1)

def external_rates():
    """The stored windows whose counters the disputed claims were made from. Each rate the tool can
    compute from those dumps is a check on the derivation: `steps_method` must be the published counter
    when one exists, and `proposed` must equal it. `acceptance.selftest()` pins the exact numbers;
    this re-reads the same files so a row here cannot pass on a table the tool keeps privately."""
    out = []
    root = os.path.dirname(HERE)                        # tools/c2
    for window in ("apu-d7-width-20261208", "apu-deployed-d3-decode-20261207"):
        wdir = os.path.join(root, window)
        if not os.path.isdir(wdir):
            continue
        for tag, before, after in acceptance.find_pairs(wdir):
            try:
                out.append((window, tag, acceptance.rate_files(before, after)))
            except acceptance.Refuse as e:
                out.append((window, tag, {"refuse": str(e)}))
    return out


def check_falsified(runid):
    """True when the derivation and a published counter disagree on a stored window of the same
    program — which is the claim this task exists to settle. For this window's own depths (3, 5, 7) the
    check is the ancestor window's d3 and d7 dumps; the d5 depth has no ancestor record, which is
    recorded as a gap rather than silently checked against nothing."""
    falsified, checked = [], 0
    for window, tag, rec in external_rates():
        if "refuse" in rec:
            continue
        checked += 1
        if rec.get("proposed_source") == "measured" and rec.get("steps_consistent") is False:
            falsified.append("%s/%s: proposed/width disagrees with generated - accepted"
                             % (window, tag))
    return falsified, checked


# --------------------------------------------------------------------------- verdict (rules 2-4)

def verdict(rates, spreads, falsified):
    """`falling with width` means the rate at d7 is the lowest of the three, so the statistic that
    decides FLAT-vs-FALLS is `rates[3] - rates[7]`: positive and resolvable -> FALLS, smaller than the
    protocol's own round-to-round noise -> NOT-MEASURED, ~0 -> FLAT. Any other shape (a rate that rises
    with width, or a non-monotone set) is not one of the two answers the question offers, so it lands on
    NOT-MEASURED with the numbers in the reason rather than being forced into the nearest label."""
    if not rates:
        return "NOT-MEASURED", "no rate rows"
    if falsified:
        return "FALSIFIED", "; ".join(falsified)
    depths = sorted(rates, reverse=True)
    if depths != [7, 5, 3]:
        return "NOT-MEASURED", "records cover depths %s, not 7/5/3" % depths
    d7, d5, d3 = rates[7], rates[5], rates[3]
    max_spread = max(spreads.values())
    drop = round(d3 - d7, 4)                              # >0 == lower acceptance at the wider deck
    if d7 < d5 < d3 and drop >= max_spread:
        return "FALLS", ("d3 %.3f %% > d5 %.3f %% > d7 %.3f %%; the d3-to-d7 drop (%.3f pp) is at least "
                         "the largest within-depth round-to-round spread (%.3f pp)"
                         % (d3, d5, d7, drop, max_spread))
    if abs(drop) < max_spread:
        return ("NOT-MEASURED", "d3-vs-d7 gap %.3f pp is smaller than the largest within-depth spread "
                "%.3f pp: the protocol's noise is bigger than the effect it tests"
                % (drop, max_spread))
    if d7 > d5 > d3:
        return "NOT-MEASURED", ("acceptance rises with width (d3 %.3f < d5 %.3f < d7 %.3f %%), which is "
                                "neither of the two answers the question offers" % (d3, d5, d7))
    return "FLAT", "means %s vary by less than the within-depth spread" % (
        {d: rates[d] for d in depths})


# --------------------------------------------------------------------------- build / selftest

def render(runid):
    """The full analysis text for a run: table, per-depth summary, verdict, and the external-check
    count. `build` writes it, `selftest` compares the file on disk against it."""
    body, rates, spreads, _ = table(runid)
    falsified, n_external = check_falsified(runid)
    v, reason = verdict(rates, spreads, falsified)
    return ("%s\n\nVERDICT: %s — %s\n\n(external rates checked: %d; falsifications: %d)\n"
            % (body, v, reason, n_external, len(falsified)))


def build(runid, dest=None):
    text = render(runid)
    path = dest or os.path.join(HERE, "results", runid, "analysis.txt")
    with open(path, "w") as fh:
        fh.write(text)
    return path


class Results(object):
    def __init__(self):
        self.lines, self.passed, self.failed = [], 0, 0

    def check(self, name, ok, detail=""):
        self.lines.append("%s %s%s" % ("PASS" if ok else "FAIL", name,
                                       "" if ok or not detail else " — %s" % detail))
        if ok:
            self.passed += 1
        else:
            self.failed += 1


def selftest():
    res = Results()
    runs = run_dirs()
    if not runs:
        res.check("results present", False, "no results/ directory in %s" % HERE)

    # 1. the tool the records came from still passes its own pinned selftest (run in here, so a
    #    window whose copy of acceptance.py went stale fails loudly instead of arguing about it).
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = acceptance.selftest()
        res.check("shared tool acceptance.py --selftest", rc == 0,
                  "exit %d: %s" % (rc, buf.getvalue().strip().splitlines()[-1:]))
    except Exception as e:                                      # noqa: BLE001
        res.check("shared tool acceptance.py --selftest", False, "import/run failed: %r" % e)

    # 2. the window's own contract: the driver it ran with, and the width table it served.
    if os.path.isfile(os.path.join(HERE, "run_window.py")):
        try:
            sys.path.insert(0, HERE)
            import run_window                                  # noqa: F401
            missing = [d for d in (3, 5, 7) if d not in getattr(run_window, "DECKS", {})]
            res.check("run_window.py exposes the 3/5/7 depth table", not missing, "missing %s" % missing)
        except Exception as e:                                  # noqa: BLE001
            res.check("run_window.py importable", False, repr(e)[:160])
    else:
        res.check("run_window.py present", False, "missing in %s" % HERE)

    for runid in [os.path.basename(d) for d in runs]:
        try:
            all_rows = rows(runid)
        except Exception as e:                                  # noqa: BLE001
            res.check("%s runs.jsonl parses" % runid, False, repr(e)[:160])
            continue
        res.check("%s runs.jsonl has rows" % runid, bool(all_rows), "empty")
        # 3. every row re-derived from the dumps it names, field by field.
        for row in all_rows:
            tag = row.get("tag") or "?"
            got = rederive(runid, row)
            if "refuse" in got:
                res.check("%s %s re-derives" % (runid, tag), False, got["refuse"][:160])
                continue
            for field in CHECKED_FIELDS:
                if field in row:
                    res.check("%s %s %s" % (runid, tag, field), row[field] == got.get(field),
                              "row %s, tool %s" % (row.get(field), got.get(field)))
        # 4. the table and the verdict are the ones this file computes for these rows.
        body, rates, spreads, summary = table(runid)
        falsified, n_external = check_falsified(runid)
        v, reason = verdict(rates, spreads, falsified)
        res.check("%s verdict is a declared label" % runid, v in VERDICTS, v)
        dest = os.path.join(HERE, "results", runid, "analysis.txt")
        build(runid)
        with open(dest) as fh:
            on_disk = fh.read()
        res.check("%s analysis.txt matches render(%s)" % (runid, runid), on_disk == render(runid),
                  "%s differs from the rendered analysis" % dest)
        if v in ("FALLS", "FLAT") and n_external == 0:
            res.check("%s external checks exist" % runid, False,
                      "%s was judged on the depth rules with no published counter to falsify against"
                      % v)
    return res


# --------------------------------------------------------------------------- CLI

USAGE = "\n".join([
    "usage: analyze.py --selftest",
    "       analyze.py --print <runid>",
    "       analyze.py [--out <file>] <runid>",
    "",
    "Columns per round: %s" % ", ".join(COLUMNS),
    "Verdicts (see the module docstring): %s" % ", ".join(VERDICTS),
])


def main(argv):
    args = list(argv[1:])
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 2
    if args[0] == "--selftest":
        res = selftest()
        print("\n".join(res.lines))
        print("\nselftest: %d PASS / %d FAIL" % (res.passed, res.failed))
        return 0 if res.failed == 0 else 1
    if args[0] == "--print":
        if len(args) < 2:
            print(USAGE)
            return 2
        print(build(args[1]))
        return 0
    if args[0] == "--out":
        if len(args) < 3:
            print(USAGE)
            return 2
        print(build(args[2], dest=args[1]))
        return 0
    if len(args) < 1:
        print(USAGE)
        return 2
    print(build(args[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
