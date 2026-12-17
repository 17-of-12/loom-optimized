#!/usr/bin/env python3
"""w28b-correlate.py — venus-side joiner for W28-B (no card access).

Inputs (per arm): a scan directory of round summary JSONs (x4_1025_<r>.json from
w28b_conc.py / w28b_stag.py) and a logz directory with the SSE captures
(<label>.sse) + clock receipts (clock-<label>-before.txt / -after.txt).

Per round it produces:
  - server prepared records: request, session, row, queue_rank,
    overtake_budget, appended_tokens, queue_ns, time_ns
  - server admit records (W29-C D2, 2026-12-17: in this build the prepared
    tuple (session, overtake_budget, queue_ns, queue_rank) is a 0-placeholder
    in every record of every arm; the admit records carry the real values):
    request, session, row, queue_rank, overtake_budget, overtakes, prepare_ns,
    queue_ns, time_ns
  - client->server link via CLOCK_MONOTONIC pairing (sorted sends vs sorted
    request_begin accepts; unambiguous iff both-side min gaps >= 5 ms and the
    per-pair offset spread <= 5 ms), else link=ambiguous
  - truncated session (per-session modal text sha across the arm; deviator =
    truncated), and whether the truncated session == predicted rank given the
    observed overtake_budget (budget 0: max rank; budget>0 W27-A rotation: rank 0)
  - epoch/span events: text_activity epoch_spans/epoch_tokens transitions

Outputs: w28b-admit-map.json + w28b-admit-map.md (paths given as args).
Exit 0 on success; nonzero with a named error on missing/unparseable input.
"""
import glob
import json
import os
import re
import sys

MIN_GAP_NS = 5_000_000      # 5 ms: both-side separation for a unique pairing
OFFSET_SPREAD_NS = 5_000_000  # 5 ms: per-pair offset consistency


def parse_sse(path):
    """Accepts both raw JSONL (one-shot GET /logz, W28-B amendment A1) and SSE
    framing ('data: {...}' lines from /logz/stream)."""
    events = []
    with open(path) as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("data:"):
                line = line[5:].strip()
            if not line.startswith("{"):
                continue
            try:
                events.append(json.loads(line))
            except Exception:
                continue
    return events


def sha12(s):
    return s[:12]


def modal_deviators(rounds):
    """rounds: list of {session: sha}. Returns (modes, deviators) where
    deviators[r] = set of sessions whose sha != modal sha for that session."""
    per_sess = {}
    for r in rounds:
        for k, s in r.items():
            per_sess.setdefault(k, []).append(s)
    modes = {}
    for k, vals in per_sess.items():
        counts = {}
        for v in vals:
            counts[v] = counts.get(v, 0) + 1
        modes[k] = max(counts.items(), key=lambda kv: (kv[1], -list(counts).index(kv[0])))[0]
    deviators = []
    for r in rounds:
        deviators.append({k for k, s in r.items() if s != modes.get(k)})
    return modes, deviators


def pair_clocks(sends, accepts):
    """sends/accepts: lists of (key, time_ns). Sorted pairing; returns
    (pairs, unambiguous, detail)."""
    s_sorted = sorted(sends, key=lambda x: x[1])
    a_sorted = sorted(accepts, key=lambda x: x[1])
    if len(s_sorted) != len(a_sorted):
        return [], False, "count_mismatch sends=%d accepts=%d" % (len(s_sorted), len(a_sorted))
    pairs = [(s[0], a[0], a[1] - s[1]) for s, a in zip(s_sorted, a_sorted)]
    s_gaps = [s_sorted[i + 1][1] - s_sorted[i][1] for i in range(len(s_sorted) - 1)]
    a_gaps = [a_sorted[i + 1][1] - a_sorted[i][1] for i in range(len(a_sorted) - 1)]
    offsets = [p[2] for p in pairs]
    spread = max(offsets) - min(offsets)
    ok = (min(s_gaps) >= MIN_GAP_NS and min(a_gaps) >= MIN_GAP_NS
          and spread <= OFFSET_SPREAD_NS)
    detail = {"send_gaps_ms": [round(g / 1e6, 3) for g in s_gaps],
              "accept_gaps_ms": [round(g / 1e6, 3) for g in a_gaps],
              "offsets_ms": [round(o / 1e6, 3) for o in offsets],
              "offset_spread_ms": round(spread / 1e6, 3)}
    return pairs, ok, detail


def analyze_arm(arm, scan_dir, logz_dir):
    round_files = sorted(glob.glob(os.path.join(scan_dir, "x4_1025_*.json")),
                         key=lambda p: int(re.search(r"_(\d+)\.json$", p).group(1)))
    if not round_files:
        sys.exit("NO_ROUND_FILES arm=%s dir=%s" % (arm, scan_dir))
    rounds_raw = []
    for p in round_files:
        rounds_raw.append((p, json.load(open(p))))
    sha_map = [{row["session"]: row["text_sha256"] for row in j["rows"]}
               for _, j in rounds_raw]
    modes, deviators = modal_deviators(sha_map)

    out = {"arm": arm, "rounds": [], "per_session_modal_sha":
           {str(k): v for k, v in sorted(modes.items())}, "n_rounds": len(round_files)}
    pred_hits = pred_total = 0
    budget_values = set()
    admit_budget_values = set()
    admit_overtakes = set()
    for (path, j), shas, dev in zip(rounds_raw, sha_map, deviators):
        label = os.path.basename(path)[:-5]
        sse = os.path.join(logz_dir, label + ".stream")
        if not os.path.exists(sse):
            sse = os.path.join(logz_dir, label + ".jsonl")
        if not os.path.exists(sse):
            sse = os.path.join(logz_dir, label + ".sse")
        entry = {"label": label, "round_file": path}
        if not os.path.exists(sse):
            entry["status"] = "SSE_CAPTURE_MISSING"
            out["rounds"].append(entry)
            continue
        events = parse_sse(sse)
        post_clock = os.path.join(logz_dir, "clock-" + label + "-post.txt")
        if os.path.exists(post_clock):
            try:
                entry["capture_post_mono_ns"] = int(open(post_clock).read().strip())
            except Exception:
                pass
        prepared = [e for e in events if e.get("event") == "prepared"]
        begins = [e for e in events if e.get("event") == "request_begin"]
        stream = next((e for e in events if e.get("event") == "stream"), None)
        tacts = [e for e in events if e.get("event") == "text_activity"]
        epoch_steps = []
        prev = None
        for e in tacts:
            cur = (e.get("epoch_spans"), e.get("epoch_tokens"), e.get("phase"))
            if prev is not None and cur != prev:
                epoch_steps.append({"epoch_spans": cur[0], "epoch_tokens": cur[1],
                                    "phase": cur[2], "time_ns": e.get("time_ns")})
            prev = cur
        phases = sorted({e.get("phase") for e in events
                         if e.get("event") == "snapshot" and e.get("phase")})
        entry["stream_identity"] = (stream or {}).get("identity")
        entry["n_prepared"] = len(prepared)
        entry["n_request_begin"] = len(begins)
        entry["phases_seen"] = phases
        entry["epoch_steps"] = epoch_steps
        entry["prepared_records"] = [
            {"request": e.get("request"), "session": e.get("session"),
             "row": e.get("row"), "queue_rank": e.get("queue_rank"),
             "overtake_budget": e.get("overtake_budget"),
             "appended_tokens": e.get("appended_tokens"),
             "queue_ns": e.get("queue_ns"), "time_ns": e.get("time_ns")}
            for e in sorted(prepared, key=lambda e: e.get("time_ns", 0))]
        # span records (deployed build emits them; W27-C design-B target already
        # live): per-row granted tokens — the truncation shape, server-side
        spans = [e for e in events if e.get("event") == "span"]
        prefill_spans = [e for e in spans if e.get("kind") == "prefill"]
        entry["prefill_spans"] = [
            {"request": e.get("request"), "session": e.get("session"),
             "row": e.get("row"), "tokens": e.get("tokens"),
             "position": e.get("position"), "time_ns": e.get("time_ns")}
            for e in sorted(prefill_spans, key=lambda e: e.get("time_ns", 0))]
        sess_rows = sorted({(e.get("session"), e.get("row")) for e in spans})
        entry["server_session_to_row"] = {str(s): r for s, r in sess_rows}
        entry["n_span_records"] = len(spans)
        epochs = [e for e in events if e.get("event") == "epoch"
                  and (e.get("prefill_tokens") or 0) > 0]
        entry["prefill_epochs"] = [
            {"epoch": e.get("epoch"), "spans": e.get("spans"),
             "scheduled_tokens": e.get("scheduled_tokens"),
             "prefill_tokens": e.get("prefill_tokens"),
             "decode_tokens": e.get("decode_tokens"),
             "continued_prefill_tokens": e.get("continued_prefill_tokens"),
             "time_ns": e.get("time_ns")}
            for e in sorted(epochs, key=lambda e: e.get("time_ns", 0))]
        for e in prepared:
            budget_values.add(e.get("overtake_budget"))
        # admit records (W29-C D2, 2026-12-17): the real admission data. In
        # this build the prepared tuple (session, overtake_budget, queue_ns,
        # queue_rank) reads (0,0,0,0) in all 72 records of all four arms;
        # admit carries the real session (1-4 per round), the real
        # overtake_budget (0 in 40/40 live-deck records, 4 in 32/32
        # key-absent-variant records) and a populated queue_ns. admit.overtakes
        # reads 0 in 72/72 and admit.queue_rank reads 0 in 72/72, so no
        # published behavioural number moves.
        admits = [e for e in events if e.get("event") == "admit"]
        entry["n_admit"] = len(admits)
        entry["admit_records"] = [
            {"request": e.get("request"), "session": e.get("session"),
             "row": e.get("row"), "queue_rank": e.get("queue_rank"),
             "overtake_budget": e.get("overtake_budget"),
             "overtakes": e.get("overtakes"),
             "prepare_ns": e.get("prepare_ns"),
             "queue_ns": e.get("queue_ns"),
             "time_ns": e.get("time_ns")}
            for e in sorted(admits, key=lambda e: e.get("time_ns", 0))]
        for e in admits:
            admit_budget_values.add(e.get("overtake_budget"))
            admit_overtakes.add(e.get("overtakes"))
        # clock pairing
        sends = [(row["session"], row.get("t_send_mono_ns"))
                 for row in j["rows"] if row.get("t_send_mono_ns")]
        accepts = [(e.get("request"), e.get("time_ns")) for e in begins
                   if e.get("time_ns")]
        if not begins and prepared:
            accepts = [(e.get("request"), e.get("time_ns")) for e in prepared
                       if e.get("time_ns")]
            entry["accept_source"] = "prepared (no request_begin captured)"
        else:
            entry["accept_source"] = "request_begin"
        pairs, unambiguous, detail = pair_clocks(sends, accepts)
        entry["clock_detail"] = detail
        # span-evidence truncated request/row (server-side, PRIMARY):
        # the request whose prefill span granted < 1025 tokens, or that owns a
        # row with a continuation prefill span (n>1 prefill spans on one row).
        # NOTE (W28-B observation): in this build the literal `queue_rank` and
        # `session` fields of prepared records are placeholders (0 for every
        # record of a concurrent round); the informative fields are `request`
        # (accept order), `row`, `time_ns`, `overtake_budget`.
        first_tok = {}
        nspans = {}
        row_first_req = {}
        for s in entry["prefill_spans"]:
            r = s["row"]
            nspans[r] = nspans.get(r, 0) + 1
            if r not in first_tok or s["time_ns"] < first_tok[r][0]:
                first_tok[r] = (s["time_ns"], s["tokens"], s.get("request"))
            row_first_req.setdefault(r, s.get("request"))
        trunc_req = None
        for s in entry["prefill_spans"]:
            if s["tokens"] < 1025:
                trunc_req = s.get("request")
                break
        if trunc_req is None:
            rep = [r for r in nspans if nspans[r] > 1]
            if len(rep) == 1:
                trunc_req = row_first_req.get(rep[0])
        entry["truncated_request"] = trunc_req
        prep_sorted = sorted(entry["prepared_records"], key=lambda p: p["time_ns"])
        accept_rank = {p["request"]: i for i, p in enumerate(prep_sorted)}
        entry["accept_rank_by_request"] = {str(k): v for k, v in sorted(accept_rank.items())}
        entry["row_by_request"] = {str(p["request"]): p["row"] for p in prep_sorted}
        row_to_rank = {p["row"]: accept_rank.get(p["request"]) for p in prep_sorted}
        budgets = sorted({p["overtake_budget"] for p in entry["prepared_records"]})
        if trunc_req is not None and trunc_req in accept_rank:
            entry["truncated_accept_rank"] = accept_rank[trunc_req]
            entry["truncated_row"] = next((p["row"] for p in prep_sorted
                                           if p["request"] == trunc_req), None)
            entry["truncated_row_first_span_tokens"] = first_tok.get(
                entry["truncated_row"], (0, None, None))[1]
            if len(budgets) == 1:
                b = budgets[0]
                ranks = [v for v in accept_rank.values()]
                predicted_rank = max(ranks) if b == 0 else min(ranks)
                entry["predicted_rank"] = predicted_rank
                entry["rank_prediction_hit"] = (entry["truncated_accept_rank"] == predicted_rank)
        if unambiguous:
            by_req = {e.get("request"): e for e in prepared}
            link = {}
            for sess_k, req, off in pairs:
                p = by_req.get(req)
                if p is None:
                    link[str(sess_k)] = None
                    continue
                link[str(sess_k)] = {"request": req, "row": p.get("row"),
                                     "queue_rank": p.get("queue_rank"),
                                     "overtake_budget": p.get("overtake_budget")}
            entry["link"] = "unambiguous"
            entry["session_to_admit"] = link
            entry["truncated_sessions"] = sorted(dev)
            # client-level cross-check: fp-deviating session == linked client
            # session whose request the span evidence truncates?
            if entry.get("truncated_request") is not None and len(dev) == 1:
                client_of_req = {v["request"]: k for k, v in link.items()
                                 if v is not None}
                entry["client_cross_check"] = (
                    str(sorted(dev)[0]) == client_of_req.get(entry["truncated_request"]))
            # secondary prediction (fingerprint-deviator vs accept-rank rule)
            if len(dev) == 1 and len(link) == 4 and all(v for v in link.values()):
                aranks = {k: accept_rank.get(v["request"]) for k, v in link.items()}
                budget = next(iter(v["overtake_budget"] for v in link.values()))
                if budget == 0:
                    predicted = max(aranks, key=lambda k: aranks[k])
                else:
                    predicted = min(aranks, key=lambda k: aranks[k])
                entry["predicted_truncated"] = predicted
                entry["prediction_hit"] = (predicted in dev)
                pred_total += 1
                pred_hits += int(predicted in dev)
            else:
                entry["prediction_hit"] = None
        else:
            entry["link"] = "ambiguous"
            entry["pair_detail_reason"] = detail
            entry["truncated_sessions"] = sorted(dev)
        entry["session_shas"] = {str(k): sha12(v) for k, v in sorted(shas.items())}
        # capture-after-round sanity: post-clock must be after every first token
        tfirst = [row.get("t_first_mono_ns") for row in j["rows"]
                  if row.get("t_first_mono_ns")]
        if entry.get("capture_post_mono_ns") and tfirst:
            entry["capture_after_round"] = entry["capture_post_mono_ns"] > max(tfirst)
        out["rounds"].append(entry)
    out["overtake_budget_values_observed"] = sorted(str(b) for b in budget_values)
    out["overtake_budget_values_admit"] = sorted(str(b) for b in admit_budget_values)
    out["admit_overtakes_observed"] = sorted(str(b) for b in admit_overtakes)
    out["n_admit_records"] = sum(e.get("n_admit", 0) for e in out["rounds"])
    p2 = {"rank_hits": 0, "rank_total": 0, "client_hits": 0, "client_total": 0}
    for e in out["rounds"]:
        if e.get("rank_prediction_hit") is not None:
            p2["rank_total"] += 1
            p2["rank_hits"] += int(e["rank_prediction_hit"])
        if e.get("client_cross_check") is not None:
            p2["client_total"] += 1
            p2["client_hits"] += int(e["client_cross_check"])
    out["prediction"] = {"hits": pred_hits, "total_unambiguous": pred_total,
                         "rate": (pred_hits / pred_total) if pred_total else None}
    out["prediction_span_and_client"] = p2
    return out


def render_md(res_all):
    lines = ["# W28-B ADMIT map (auto-generated by w28b-correlate.py)", ""]
    for res in res_all:
        lines.append("## arm %s (%d rounds)" % (res["arm"], res["n_rounds"]))
        lines.append("- overtake_budget values (prepared): %s" % res["overtake_budget_values_observed"])
        lines.append("- overtake_budget values (admit, n=%d): %s; overtakes observed: %s" %
                     (res.get("n_admit_records", 0), res.get("overtake_budget_values_admit", []),
                      res.get("admit_overtakes_observed", [])))
        lines.append("- per-session modal sha: %s" % res["per_session_modal_sha"])
        p = res["prediction"]
        lines.append("- prediction (fp-deviator == predicted rank): %s/%s" %
                     (p["hits"], p["total_unambiguous"]))
        p2 = res.get("prediction_span_and_client", {})
        lines.append("- rank prediction (span-evidence trunc row's rank): %s/%s; "
                     "client cross-check (fp deviator == linked occupant): %s/%s" %
                     (p2.get("rank_hits"), p2.get("rank_total"),
                      p2.get("client_hits"), p2.get("client_total")))
        lines.append("")
        lines.append("| round | link | budgets(prepared) | budgets(admit) | rank->row | trunc-row(span) | rank | trunc-sess(fp) | rank-hit | client-xcheck |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for e in res["rounds"]:
            if e.get("status") == "SSE_CAPTURE_MISSING":
                lines.append("| %s | MISSING_CAPTURE | | | | | | | | |" % e["label"])
                continue
            bset = sorted({str(r["overtake_budget"]) for r in e["prepared_records"]})
            abset = sorted({str(r["overtake_budget"]) for r in e.get("admit_records", [])})
            arb = e.get("accept_rank_by_request", {})
            rbr = e.get("row_by_request", {})
            if e["link"] == "unambiguous" and e.get("session_to_admit"):
                rr = ", ".join("acc%s->r%s(s%s)" % (arb.get(str(v["request"]), "?"),
                                                    v["row"], k)
                               for k, v in sorted(e["session_to_admit"].items(),
                                                  key=lambda kv: arb.get(str(kv[1]["request"]), 0)
                                                  if kv[1] else 0))
            else:
                rr = "(ambiguous link; server acc->row: %s)" % (", ".join(
                    "acc%s->r%s" % (arb.get(str(r["request"]), "?"), r["row"])
                    for r in sorted(e["prepared_records"], key=lambda r: r["time_ns"]))
                    if e["prepared_records"] else "-")
            trunc = ",".join("s%s" % s for s in e.get("truncated_sessions", [])) or "-"
            tro = e.get("truncated_row")
            trt = e.get("truncated_row_first_span_tokens")
            trr = e.get("truncated_accept_rank")
            rhit = e.get("rank_prediction_hit")
            cxc = e.get("client_cross_check")
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                e["label"], e["link"], "/".join(bset),
                "/".join(abset) if abset else "-", rr,
                ("r%s(%s tok)" % (tro, trt)) if tro is not None else "-",
                trr if trr is not None else "-", trunc,
                {True: "Y", False: "N", None: "-"}[rhit],
                {True: "Y", False: "N", None: "-"}[cxc]))
            if e.get("prefill_spans"):
                ps = ", ".join("r%s:%s" % (s["row"], s["tokens"])
                               for s in e["prefill_spans"])
                lines.append("  - prefill spans (row:tokens): %s" % ps)
            if e.get("prefill_epochs"):
                pe = e["prefill_epochs"][0]
                lines.append("  - prefill epoch: spans=%s scheduled=%s prefill_tokens=%s continued=%s" % (
                    pe["spans"], pe["scheduled_tokens"], pe["prefill_tokens"],
                    pe["continued_prefill_tokens"]))
        lines.append("")
    return "\n".join(lines)


def main():
    if len(sys.argv) < 2:
        print("usage: w28b-correlate.py <records-dir> <out.json> <out.md>",
              file=sys.stderr)
        return 2
    rec = sys.argv[1]
    arms = [("A", "scanA"), ("C", "scanC"), ("B1", "scanB1"), ("B2", "scanB2")]
    res_all = []
    for arm, sub in arms:
        scan_dir = os.path.join(rec, sub)
        logz_dir = os.path.join(scan_dir, "logz")
        if not os.path.isdir(scan_dir):
            continue
        res_all.append(analyze_arm(arm, scan_dir, logz_dir))
    if not res_all:
        sys.exit("NO_ARMS_FOUND under %s" % rec)
    json.dump({"arms": res_all}, open(sys.argv[2], "w"), indent=1)
    open(sys.argv[3], "w").write(render_md(res_all) + "\n")
    print("wrote %s and %s (%d arms)" % (sys.argv[2], sys.argv[3], len(res_all)))
    return 0


if __name__ == "__main__":
    sys.exit(main())